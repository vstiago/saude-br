/**
 * Motor determinístico offline para Medicamentos em 1 Busca (ANVISA + CMED + RENAME + PFPB)
 * e auditoria de sobrepreço CMED (paridade com src/saude_br/medicamentos/engine.py).
 */

import {
  addDaysIso,
  assertZeroPii,
  computeSha256Hex,
  decompressGzipJson,
  divHalfUpBigInt,
  foldText,
  formatBrlFromCents,
  resolveParams,
  toCents,
} from "./core.js";

export const FLAG_FARMACIA_POPULAR = 1;
export const FLAG_RENAME_CBAF = 2;
export const FLAG_RENAME_CESAF = 4;
export const FLAG_RENAME_CEAF = 8;
export const FLAG_TEM_GENERICO = 16;
export const FLAG_TEM_PRECO_CMED = 32;

const MEDS_SHARD_CACHE = "saude-br-meds-shards-v1";
const MEDS_SAFE_FILENAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const MEDS_SHA256_RE = /^[0-9a-f]{64}$/;
const _medsMemCache = new Map();
const _medsIndexPromises = new WeakMap();

function trigrams(text) {
  const padded = `  ${text}  `;
  const out = new Set();
  if (padded.length < 3) {
    out.add(padded);
    return out;
  }
  for (let i = 0; i <= padded.length - 3; i += 1) {
    out.add(padded.slice(i, i + 3));
  }
  return out;
}

function scoreCandidate(queryNorm, paNorm, aliases) {
  const cands = [paNorm, ...(aliases || [])];
  let best = 0;
  const qTokens = queryNorm.split(" ").filter(Boolean);
  const qTri = trigrams(queryNorm);

  for (const rawCand of cands) {
    const cand = String(rawCand || "");
    if (!cand) continue;
    if (cand === queryNorm) return 100;
    if (cand.startsWith(queryNorm)) {
      best = Math.max(best, 92);
      continue;
    }
    if (cand.includes(queryNorm)) {
      best = Math.max(best, 84);
      continue;
    }
    const cTokens = new Set(cand.split(" ").filter(Boolean));
    if (qTokens.length > 0 && qTokens.every((t) => cTokens.has(t))) {
      best = Math.max(best, 78);
      continue;
    }
    const cTri = trigrams(cand);
    let inter = 0;
    for (const t of qTri) {
      if (cTri.has(t)) inter += 1;
    }
    const union = qTri.size + cTri.size - inter;
    if (union > 0) {
      const jaccard = Math.round((inter / union) * 100);
      if (jaccard >= 25) {
        best = Math.max(best, Math.min(75, jaccard));
      }
    }
  }
  return best;
}

export function searchMedsIndex(consulta, indexItems, limite = 10) {
  const qNorm = foldText(consulta);
  if (qNorm.length < 2) return [];
  const scored = [];
  for (const entry of indexItems || []) {
    const paNorm = String(entry[0]);
    const aliases = Array.isArray(entry[2]) ? entry[2] : [];
    const score = scoreCandidate(qNorm, paNorm, aliases);
    if (score > 0) scored.push([score, entry]);
  }
  scored.sort((a, b) => {
    if (b[0] !== a[0]) return b[0] - a[0];
    return String(a[1][0]) < String(b[1][0]) ? -1 : String(a[1][0]) > String(b[1][0]) ? 1 : 0;
  });
  return scored.slice(0, limite);
}

export function resolvePmcForUf(pmcByIcmsCents, uf, paramsBundle) {
  if (!pmcByIcmsCents || typeof pmcByIcmsCents !== "object") {
    return { cents: null, aliquota: null };
  }
  const keys = Object.keys(pmcByIcmsCents);
  if (keys.length === 0) return { cents: null, aliquota: null };
  const ufCode = String(uf || "SP").trim().toUpperCase();
  const icmsEntry = paramsBundle?.icms_uf?.ufs?.[ufCode];
  if (!icmsEntry) {
    throw new Error(`UF inválida: '${uf}'.`);
  }
  const targetKey = String(icmsEntry.cmed_aliquota_coluna);
  if (Object.hasOwn(pmcByIcmsCents, targetKey)) {
    return { cents: BigInt(pmcByIcmsCents[targetKey]), aliquota: targetKey };
  }
  const targetNum = Number(targetKey);
  keys.sort((a, b) => {
    const da = Math.abs(Number(a) - targetNum);
    const db = Math.abs(Number(b) - targetNum);
    return da !== db ? da - db : Number(a) - Number(b);
  });
  return { cents: BigInt(pmcByIcmsCents[keys[0]]), aliquota: keys[0] };
}

export async function loadMedsShard(shardKey, manifest, options = {}) {
  const shards = manifest?.shards;
  const hasShard = Boolean(shards && Object.hasOwn(shards, shardKey));
  const entry = hasShard
    ? shards[shardKey]
    : shardKey === "index"
      ? manifest?.index
      : undefined;
  if (!entry) {
    throw new Error(`Shard de medicamentos '${shardKey}' ausente no manifesto.`);
  }
  const fname = String(entry.filename || "");
  if (!fname || fname.includes("..") || !MEDS_SAFE_FILENAME_RE.test(fname)) {
    throw new Error(`Nome de shard inválido no manifesto: '${entry.filename}'.`);
  }
  const expectedSha = String(entry.sha256 || "").trim().toLowerCase();
  if (!MEDS_SHA256_RE.test(expectedSha)) {
    throw new Error(`Hash SHA-256 inválido para shard '${fname}'.`);
  }
  const memKey = `${shardKey}:${expectedSha}`;
  if (_medsMemCache.has(memKey)) return _medsMemCache.get(memKey);

  const base = options.baseUrl ? String(options.baseUrl).replace(/\/+$/, "") : "./data/meds";
  const cacheName = options.cacheName || MEDS_SHARD_CACHE;
  const cacheKeyUrl = `${base}/${fname}?sha=${expectedSha}`;
  let cacheHandle = null;
  if (typeof caches !== "undefined") {
    try {
      cacheHandle = await caches.open(cacheName);
      const hit = await cacheHandle.match(cacheKeyUrl);
      if (hit) {
        const bytes = new Uint8Array(await hit.arrayBuffer());
        if ((await computeSha256Hex(bytes)) === expectedSha) {
          const parsed = await decompressGzipJson(bytes);
          _medsMemCache.set(memKey, parsed);
          return parsed;
        }
        await cacheHandle.delete(cacheKeyUrl);
      }
    } catch {
      cacheHandle = null;
    }
  }

  const resp = await fetch(`${base}/${fname}`);
  if (!resp.ok) {
    throw new Error(`Falha ao baixar shard ${fname}: HTTP ${resp.status}`);
  }
  const bytes = new Uint8Array(await resp.arrayBuffer());
  const actualSha = await computeSha256Hex(bytes);
  if (actualSha !== expectedSha) {
    throw new Error(`Integridade SHA-256 inválida para ${fname}.`);
  }
  if (cacheHandle) {
    try {
      await cacheHandle.put(cacheKeyUrl, new Response(bytes));
    } catch {
      // ignora quota de cache
    }
  }
  const parsed = await decompressGzipJson(bytes);
  _medsMemCache.set(memKey, parsed);
  return parsed;
}

export async function ensureMedsIndex(runtime) {
  if (!runtime?.medsManifest) return runtime?.medsIndex || [];
  if (Array.isArray(runtime.medsIndex) && runtime.medsIndex.length > 0) {
    return runtime.medsIndex;
  }
  let inFlight = _medsIndexPromises.get(runtime);
  if (!inFlight) {
    inFlight = (async () => {
      const idxShard = await loadMedsShard("index", runtime.medsManifest, {
        baseUrl: runtime.medsBaseUrl || "./data/meds",
      });
      if (Array.isArray(idxShard?.items)) runtime.medsIndex = idxShard.items;
    })().finally(() => {
      _medsIndexPromises.delete(runtime);
    });
    _medsIndexPromises.set(runtime, inFlight);
  }
  await inFlight;
  return runtime.medsIndex || [];
}

export async function ensureMedsShardsForQuery(runtime, consulta, limite = 10) {
  await ensureMedsIndex(runtime);
  if (!runtime?.medsManifest || !Array.isArray(runtime.medsIndex) || runtime.medsIndex.length === 0) {
    return;
  }
  if (!runtime.medsShards || typeof runtime.medsShards !== "object") {
    runtime.medsShards = {};
  }
  const hits = searchMedsIndex(consulta, runtime.medsIndex, limite);
  const neededKeys = new Set(hits.map((entry) => entry[1]?.[3]).filter(Boolean));
  const missingKeys = [...neededKeys].filter((key) => !runtime.medsShards[key]);
  await Promise.all(
    missingKeys.map(async (key) => {
      try {
        runtime.medsShards[key] = await loadMedsShard(key, runtime.medsManifest, {
          baseUrl: runtime.medsBaseUrl || "./data/meds",
        });
      } catch {
        // segue sem detalhe caso shard esteja indisponível offline
      }
    }),
  );
}

export function consultarMedicamentoUnificado(
  rawInput,
  paramsBundle,
  indexItems,
  shardByKey = {},
) {
  assertZeroPii(rawInput);
  const uf = String(rawInput.uf || "SP").trim().toUpperCase();
  const icmsInfo = paramsBundle?.icms_uf?.ufs?.[uf];
  if (!icmsInfo) {
    throw new Error(`UF inválida: '${uf}'.`);
  }
  const qNorm = foldText(rawInput.consulta);
  const limite = Math.min(30, Math.max(1, Number(rawInput.limite ?? 10)));
  const matches = searchMedsIndex(rawInput.consulta, indexItems, limite);

  const resultados = matches.map(([score, entry]) => {
    const paNorm = String(entry[0]);
    const paLabel = String(entry[1]);
    const shardKey = String(entry[3]);
    const flags = Number(entry[4]);
    const detail = shardByKey?.[shardKey]?.items?.[paNorm] || null;

    const genericos = [];
    const similares = [];
    let pmcUfBrl = null;
    let pmcAliq = null;
    let pmvg0Brl = null;
    let renameComps = [];

    if (detail) {
      for (const a of detail.a || []) {
        const catNorm = foldText(a[1]);
        if (catNorm.includes("GENERIC") && genericos.length < 8) genericos.push(String(a[0]));
        else if (catNorm.includes("SIMILAR") && similares.length < 8) similares.push(String(a[0]));
      }
      if (Array.isArray(detail.c) && detail.c.length > 0) {
        const { cents, aliquota } = resolvePmcForUf(detail.c[0][5], uf, paramsBundle);
        if (cents !== null) {
          pmcUfBrl = formatBrlFromCents(cents);
          pmcAliq = `${aliquota}%`;
        }
        if (detail.c[0][6] !== null && detail.c[0][6] !== undefined) {
          pmvg0Brl = formatBrlFromCents(BigInt(detail.c[0][6]));
        }
      }
      const rSet = new Set((detail.r || []).map((r) => String(r[0])));
      renameComps = Array.from(rSet).sort();
    }

    return {
      principio_ativo: paLabel,
      principio_ativo_norm: paNorm,
      shard_key: shardKey,
      score,
      farmacia_popular_gratuito: Boolean(flags & FLAG_FARMACIA_POPULAR),
      rename_cbaf: Boolean(flags & FLAG_RENAME_CBAF),
      rename_cesaf: Boolean(flags & FLAG_RENAME_CESAF),
      rename_ceaf: Boolean(flags & FLAG_RENAME_CEAF),
      tem_generico: Boolean(flags & FLAG_TEM_GENERICO),
      tem_preco_cmed: Boolean(flags & FLAG_TEM_PRECO_CMED),
      genericos_amostra: genericos,
      similares_amostra: similares,
      pmc_uf_brl: pmcUfBrl,
      pmc_aliquota_usada: pmcAliq,
      pmvg_0_brl: pmvg0Brl,
      rename_componentes: renameComps,
    };
  });

  return {
    consulta_normalizada: qNorm,
    uf,
    icms_uf_pct: String(icmsInfo.aliquota_pct),
    resultados,
    total_encontrados: resultados.length,
    resumo:
      resultados.length > 0
        ? `${resultados.length} resultado(s) encontrado(s) para '${qNorm}' (UF ${uf}, ICMS modal ${icmsInfo.aliquota_pct}%).`
        : `Nenhum princípio ativo ou marca encontrada para '${qNorm}'.`,
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

export function auditarPrecoCmed(rawInput, paramsBundle, indexItems, shardByKey = {}) {
  assertZeroPii(rawInput);
  const uf = String(rawInput.uf || "SP").trim().toUpperCase();
  const icmsInfo = paramsBundle?.icms_uf?.ufs?.[uf];
  if (!icmsInfo) {
    throw new Error(`UF inválida: '${uf}'.`);
  }
  const qNorm = foldText(rawInput.consulta);
  const cobradoCents = toCents(rawInput.preco_cobrado);
  const compraPublica = Boolean(rawInput.compra_publica_pmvg);
  const tipoTeto = compraPublica ? "PMVG" : "PMC";

  let tetoCents = null;
  let aliquotaUsada = null;

  const hasOverride =
    rawInput.pmc_teto_override !== undefined &&
    rawInput.pmc_teto_override !== null &&
    String(rawInput.pmc_teto_override).trim() !== "";
  if (hasOverride) {
    tetoCents = toCents(rawInput.pmc_teto_override);
    aliquotaUsada = `${icmsInfo.cmed_aliquota_coluna}%`;
  } else {
    const res = consultarMedicamentoUnificado(
      { consulta: rawInput.consulta, uf, limite: 1 },
      paramsBundle,
      indexItems,
      shardByKey,
    );
    if (res.resultados.length > 0) {
      const top = res.resultados[0];
      const brlStr = compraPublica ? top.pmvg_0_brl : top.pmc_uf_brl;
      if (brlStr) {
        const clean = brlStr.replace("R$", "").trim().replace(/\./g, "").replace(",", ".");
        tetoCents = toCents(clean);
        aliquotaUsada = compraPublica ? "0%" : top.pmc_aliquota_usada;
      }
    }
  }

  if (tetoCents === null) {
    return {
      status: "sem_referencia_cmed",
      consulta_normalizada: qNorm,
      uf,
      tipo_teto: tipoTeto,
      aliquota_icms_usada: null,
      preco_cobrado_brl: formatBrlFromCents(cobradoCents),
      teto_cmed_brl: null,
      diferenca_brl: null,
      percentual_acima: null,
      resumo: `Não foi localizada referência de ${tipoTeto} CMED no catálogo local para '${qNorm}'.`,
      canais_emergencia: paramsBundle.canais_emergencia || [],
      aviso_legal: paramsBundle.aviso_legal || "",
    };
  }

  const diffCents = cobradoCents - tetoCents;
  if (diffCents > 0n) {
    const pctBasisPoints = divHalfUpBigInt(diffCents * 10000n, tetoCents);
    const whole = pctBasisPoints / 100n;
    const frac = String(pctBasisPoints % 100n).padStart(2, "0");
    const pctStr = `${whole}.${frac}`;
    return {
      status: "acima_do_teto",
      consulta_normalizada: qNorm,
      uf,
      tipo_teto: tipoTeto,
      aliquota_icms_usada: aliquotaUsada,
      preco_cobrado_brl: formatBrlFromCents(cobradoCents),
      teto_cmed_brl: formatBrlFromCents(tetoCents),
      diferenca_brl: formatBrlFromCents(diffCents),
      percentual_acima: pctStr,
      resumo: `Preço cobrado (${formatBrlFromCents(cobradoCents)}) está ${formatBrlFromCents(diffCents)} (${pctStr}%) ACIMA do teto ${tipoTeto} (${formatBrlFromCents(tetoCents)}) para UF ${uf}.`,
      canais_emergencia: paramsBundle.canais_emergencia || [],
      aviso_legal: paramsBundle.aviso_legal || "",
    };
  }

  return {
    status: "dentro_do_teto",
    consulta_normalizada: qNorm,
    uf,
    tipo_teto: tipoTeto,
    aliquota_icms_usada: aliquotaUsada,
    preco_cobrado_brl: formatBrlFromCents(cobradoCents),
    teto_cmed_brl: formatBrlFromCents(tetoCents),
    diferenca_brl: formatBrlFromCents(diffCents),
    percentual_acima: "0.00",
    resumo: `Preço cobrado (${formatBrlFromCents(cobradoCents)}) está DENTRO do teto ${tipoTeto} (${formatBrlFromCents(tetoCents)}) para UF ${uf}.`,
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}

const RECEITA_TIPOS = new Set([
  "simples",
  "antimicrobiano",
  "controle_especial_c1",
  "notificacao_b1_b2_azul",
  "notificacao_a_amarela",
  "retinoide_c2",
  "farmacia_popular_geral",
  "farmacia_popular_anticoncepcional",
]);

const RECEITA_FORMATOS = new Set(["fisica", "digital_icp_brasil", "digital_sem_icp_brasil"]);

const RECEITA_NOTIFICACOES_NUMERADAS = new Set([
  "notificacao_a_amarela",
  "notificacao_b1_b2_azul",
  "retinoide_c2",
]);

const RECEITA_TIPOS_COM_USO_PROLONGADO = new Set(["antimicrobiano", "controle_especial_c1"]);

const RECEITA_ALLOWED_KEYS = new Set([
  "tipo_receita",
  "data_emissao",
  "dias_desde_emissao",
  "formato_receita",
  "uso_em_outra_uf",
  "uso_prolongado_ou_anticonvulsivante",
]);

const RECEITA_REQUIRED_INT_PARAMS = [
  "validade_antimicrobiano_dias",
  "validade_controle_especial_c1_dias",
  "validade_notificacao_b_dias",
  "validade_notificacao_a_dias",
  "validade_retinoide_c2_dias",
  "validade_farmacia_popular_geral_dias",
  "validade_farmacia_popular_anticoncepcional_dias",
  "max_dias_tratamento_lista_a",
  "max_dias_tratamento_retinoide_c2",
  "max_dias_tratamento_lista_b",
  "max_dias_tratamento_lista_b2",
  "max_dias_tratamento_c1",
  "max_dias_tratamento_anticonvulsivante_c1",
  "max_dias_tratamento_antimicrobiano_continuo",
];

const RECEITA_STRICT_ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;
const RECEITA_MIN_SAFE_YEAR = 1900;
const RECEITA_MAX_SAFE_YEAR = 9998;
const RECEITA_MS_PER_DAY = 86400000;

const RECEITA_LABELS = {
  simples: "receita simples",
  antimicrobiano: "receita de antimicrobiano",
  controle_especial_c1: "receita de controle especial (Lista C1)",
  notificacao_b1_b2_azul: "notificação de receita B1/B2 (azul)",
  notificacao_a_amarela: "notificação de receita A (amarela)",
  retinoide_c2: "notificação de receita especial para retinoides (Lista C2)",
  farmacia_popular_geral: "receita para Farmácia Popular (geral)",
  farmacia_popular_anticoncepcional: "receita para Farmácia Popular (anticoncepcional)",
};

const RECEITA_URL_PORTARIA_344 =
  "https://bvsms.saude.gov.br/bvs/saudelegis/svs/1998/prt0344_12_05_1998_rep.html";
const RECEITA_URL_RDC_471 = "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/controlados";
const RECEITA_URL_RDC_58_689 =
  "https://www.gov.br/anvisa/pt-br/assuntos/noticias-anvisa/2022/anvisa-regulamenta-validade-dos-receituarios-de-anorexigenos";
const RECEITA_URL_PFPB_LEG =
  "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular/legislacao";
const RECEITA_URL_LEI_13732 =
  "https://www.planalto.gov.br/ccivil_03/_ato2015-2018/2018/lei/L13732.htm";
const RECEITA_URL_LEI_14063 =
  "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2020/lei/L14063.htm";
const RECEITA_URL_VALIDAR_ITI = "https://validar.iti.gov.br";
const RECEITA_URL_OUVSUS =
  "https://www.gov.br/pt-br/servicos/cadastrar-manifestacao-na-ouvidoria-geral-do-sus-ouvsus";
const RECEITA_URL_ANVISA_ATENDIMENTO = "https://www.gov.br/anvisa/pt-br/canais_atendimento";

const RECEITAS_CITATIONS = Object.freeze([
  {
    norma: "Portaria SVS/MS nº 344/1998",
    dispositivo: "Arts. 41, 43, 45, 46, 50, 52 (§ 1º) e 59 (notificações e controle especial)",
    url_oficial: RECEITA_URL_PORTARIA_344,
    resumo:
      "Define validade de 30 dias, retenção de via e limites máximos de quantidade (5 ampolas para injetáveis) para Lista A (arts. 41 e 43: 30 dias; em outra UF exige receita médica com justificativa do uso), Lista B1/B2 (arts. 45 e 46: 60 dias para B1; B2 sujeita à RDC ANVISA nº 58/2007, 30 dias), retinoides C2 (art. 50: notificação especial branca, 30 dias, 5 ampolas e termo de consentimento pós-informação) e controle especial C1 (art. 52, § 1º e art. 59: 60 dias ou até 6 meses para anticonvulsivantes/antiparkinsonianos).",
  },
  {
    norma: "RDC ANVISA nº 471/2021",
    dispositivo: "Arts. 6º e 9º (receita de antimicrobianos)",
    url_oficial: RECEITA_URL_RDC_471,
    resumo:
      "Fixa validade de 10 dias com retenção de via (art. 6º) e prevê tratamento prolongado de até 90 dias com indicação de uso contínuo e dispensação para cada 30 dias (art. 9º, § 1º).",
  },
  {
    norma: "Lei nº 13.732/2018",
    dispositivo: "Art. 1º (altera Lei nº 5.991/1973, art. 35, parágrafo único)",
    url_oficial: RECEITA_URL_LEI_13732,
    resumo:
      "Estabelece validade em todo o território nacional das receitas de medicamentos, inclusive sujeitos a controle sanitário especial.",
  },
  {
    norma: "Lei nº 14.063/2020",
    dispositivo: "Arts. 13, 14 e 15 (altera Lei nº 5.991/1973, art. 35, §§ 1º a 3º)",
    url_oficial: RECEITA_URL_LEI_14063,
    resumo:
      "Exige assinatura eletrônica qualificada (ICP-Brasil) em prescrições de medicamentos sujeitos a controle especial em meio eletrônico (art. 13) e disciplina assinaturas eletrônicas avançada/qualificada nos demais documentos de saúde (art. 14).",
  },
]);

function parseStrictBoolReceita(value, fieldName, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "boolean") {
    throw new TypeError(
      `'${fieldName}' deve ser booleano (recebido: ${value === null ? "null" : typeof value}).`,
    );
  }
  return value;
}

function parseStrictEnumReceita(value, fieldName, allowed, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "string") {
    throw new TypeError(
      `'${fieldName}' deve ser string (recebido: ${value === null ? "null" : typeof value}).`,
    );
  }
  if (!allowed.has(value)) {
    throw new Error(`'${fieldName}' inválido: '${value}'.`);
  }
  return value;
}

function parseStrictOptionalIntRangeReceita(value, fieldName, min, max) {
  if (value === undefined || value === null) return null;
  if (typeof value !== "number") {
    throw new TypeError(`'${fieldName}' deve ser inteiro seguro (recebido: ${typeof value}).`);
  }
  if (Object.is(value, -0)) {
    throw new RangeError(`'${fieldName}' não aceita -0.`);
  }
  if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
    throw new RangeError(`'${fieldName}' deve ser inteiro seguro (recebido: ${value}).`);
  }
  if (value < min || value > max) {
    throw new RangeError(`'${fieldName}' deve estar entre ${min} e ${max} (recebido: ${value}).`);
  }
  return value;
}

function parseStrictIsoDateReceita(value, fieldName) {
  if (typeof value !== "string") {
    throw new TypeError(
      `'${fieldName}' deve ser string ISO AAAA-MM-DD (recebido: ${value === null ? "null" : typeof value}).`,
    );
  }
  const m = RECEITA_STRICT_ISO_DATE_RE.exec(value);
  if (!m) {
    throw new RangeError(
      `'${fieldName}' deve seguir formato ISO estrito AAAA-MM-DD sem espaços extras (recebido: '${value}').`,
    );
  }
  const y = Number(m[1]);
  const mo = Number(m[2]);
  const d = Number(m[3]);
  if (y < RECEITA_MIN_SAFE_YEAR || y > RECEITA_MAX_SAFE_YEAR) {
    throw new RangeError(
      `'${fieldName}' deve estar entre os anos ${RECEITA_MIN_SAFE_YEAR} e ${RECEITA_MAX_SAFE_YEAR} (recebido: '${value}').`,
    );
  }
  const check = new Date(Date.UTC(y, mo - 1, d));
  if (check.getUTCFullYear() !== y || check.getUTCMonth() + 1 !== mo || check.getUTCDate() !== d) {
    throw new RangeError(`Data inexistente no calendário em '${fieldName}': '${value}'.`);
  }
  return { iso: value, utcMs: check.getTime() };
}

function parseStrictOptionalIsoDateReceita(value, fieldName) {
  if (value === undefined || value === null) return null;
  return parseStrictIsoDateReceita(value, fieldName);
}

function diffIsoDaysUtc(fromParsed, toParsed) {
  return Math.round((toParsed.utcMs - fromParsed.utcMs) / RECEITA_MS_PER_DAY);
}

function upperFirst(text) {
  if (!text) return "";
  return text.slice(0, 1).toUpperCase() + text.slice(1);
}

function validateReceitasBundleAndParams(paramsBundle, competencia, refDateIso) {
  if (!paramsBundle || typeof paramsBundle !== "object" || Array.isArray(paramsBundle)) {
    throw new TypeError(
      "Pacote de parâmetros normativos inválido em validarReceitaAdministrativa.",
    );
  }
  if (
    !Object.hasOwn(paramsBundle, "parametros") ||
    !paramsBundle.parametros ||
    typeof paramsBundle.parametros !== "object" ||
    Array.isArray(paramsBundle.parametros)
  ) {
    throw new TypeError(
      "Pacote de parâmetros normativos inválido: 'parametros' ausente ou inválido.",
    );
  }
  const paramMap = paramsBundle.parametros;
  if (Object.keys(paramMap).length === 0) {
    throw new TypeError("Pacote de parâmetros normativos vazio em validarReceitaAdministrativa.");
  }

  if (
    Object.hasOwn(paramsBundle, "meta") &&
    paramsBundle.meta !== undefined &&
    (!paramsBundle.meta || typeof paramsBundle.meta !== "object" || Array.isArray(paramsBundle.meta))
  ) {
    throw new TypeError("Metadados inválidos em 'paramsBundle.meta'.");
  }
  if (
    Object.hasOwn(paramsBundle, "default_competencia") &&
    paramsBundle.default_competencia !== undefined &&
    paramsBundle.default_competencia !== null
  ) {
    if (
      typeof paramsBundle.default_competencia !== "string" ||
      !paramsBundle.default_competencia.length
    ) {
      throw new TypeError("'paramsBundle.default_competencia' deve ser string não vazia.");
    }
    if (!Object.hasOwn(paramMap, paramsBundle.default_competencia)) {
      throw new RangeError(
        `Competência padrão desconhecida em 'paramsBundle.default_competencia': '${paramsBundle.default_competencia}'.`,
      );
    }
  }

  let compArg = null;
  if (competencia !== undefined && competencia !== null) {
    if (typeof competencia !== "string" || !competencia.length) {
      throw new TypeError(
        `'competencia' deve ser string não vazia (recebido: ${typeof competencia}).`,
      );
    }
    if (!Object.hasOwn(paramMap, competencia)) {
      throw new RangeError(`Competência normativa desconhecida: '${competencia}'.`);
    }
    compArg = competencia;
  }

  let refDateParsedExplicit = null;
  if (refDateIso !== undefined && refDateIso !== null) {
    refDateParsedExplicit = parseStrictIsoDateReceita(refDateIso, "refDateIso");
  }

  const { params } = resolveParams(
    paramsBundle,
    compArg,
    refDateParsedExplicit ? refDateParsedExplicit.iso : null,
  );
  if (!params || typeof params !== "object" || Array.isArray(params)) {
    throw new TypeError(
      "Parâmetros inválidos em validarReceitaAdministrativa: objeto 'params' ausente.",
    );
  }

  if (
    !Object.hasOwn(params, "meta") ||
    !params.meta ||
    typeof params.meta !== "object" ||
    Array.isArray(params.meta)
  ) {
    throw new TypeError("Metadados ausentes ou inválidos em 'params.meta'.");
  }
  const meta = params.meta;
  if (!Object.hasOwn(meta, "version") || typeof meta.version !== "string" || !meta.version.trim()) {
    throw new TypeError("'params.meta.version' deve ser string não vazia.");
  }
  if (!Object.hasOwn(meta, "provisional") || typeof meta.provisional !== "boolean") {
    throw new TypeError("'params.meta.provisional' deve ser booleano.");
  }
  if (!Object.hasOwn(meta, "effective_from")) {
    throw new TypeError("'params.meta.effective_from' ausente.");
  }
  parseStrictIsoDateReceita(meta.effective_from, "params.meta.effective_from");

  const refDateParsed = refDateParsedExplicit;

  if (
    !Object.hasOwn(params, "receitas") ||
    !params.receitas ||
    typeof params.receitas !== "object" ||
    Array.isArray(params.receitas)
  ) {
    throw new TypeError("Parâmetros de receitas ausentes ou inválidos em 'params.receitas'.");
  }
  const rpRaw = params.receitas;
  const rp = {};
  for (const field of RECEITA_REQUIRED_INT_PARAMS) {
    if (!Object.hasOwn(rpRaw, field)) {
      throw new RangeError(`'params.receitas.${field}' ausente (inteiro seguro > 0 obrigatório).`);
    }
    const val = rpRaw[field];
    if (
      typeof val !== "number" ||
      Object.is(val, -0) ||
      !Number.isSafeInteger(val) ||
      val <= 0
    ) {
      const shown = typeof val === "symbol" ? "symbol" : String(val);
      throw new RangeError(
        `'params.receitas.${field}' deve ser inteiro seguro > 0 (recebido: ${shown}).`,
      );
    }
    rp[field] = val;
  }

  if (
    !Object.hasOwn(params, "falta_sus") ||
    !params.falta_sus ||
    typeof params.falta_sus !== "object" ||
    Array.isArray(params.falta_sus)
  ) {
    throw new TypeError("Parâmetros 'params.falta_sus' ausentes ou inválidos.");
  }
  const fsRaw = params.falta_sus;
  if (
    !Object.hasOwn(fsRaw, "ouvidoria_sus_telefone") ||
    typeof fsRaw.ouvidoria_sus_telefone !== "string" ||
    !fsRaw.ouvidoria_sus_telefone.trim()
  ) {
    throw new TypeError("'params.falta_sus.ouvidoria_sus_telefone' deve ser string não vazia.");
  }

  return {
    meta,
    rp,
    ouvidoriaTel: fsRaw.ouvidoria_sus_telefone.trim(),
    refDateParsed,
  };
}

export function validarReceitaAdministrativa(
  rawInput,
  paramsBundle,
  competencia = null,
  refDateIso = null,
) {
  assertZeroPii(rawInput);
  if (!rawInput || typeof rawInput !== "object" || Array.isArray(rawInput)) {
    throw new TypeError("Entrada inválida para validarReceitaAdministrativa.");
  }
  for (const key of Reflect.ownKeys(rawInput)) {
    if (typeof key === "symbol") {
      throw new TypeError(
        `Campo Symbol não permitido em validarReceitaAdministrativa: ${String(key)}.`,
      );
    }
    if (!RECEITA_ALLOWED_KEYS.has(key)) {
      throw new Error(`Campo desconhecido em validarReceitaAdministrativa: '${key}'.`);
    }
  }

  const { meta, rp, ouvidoriaTel, refDateParsed } = validateReceitasBundleAndParams(
    paramsBundle,
    competencia,
    refDateIso,
  );

  const tipoReceita = parseStrictEnumReceita(
    rawInput.tipo_receita,
    "tipo_receita",
    RECEITA_TIPOS,
    "simples",
  );
  const dataEmissaoParsed = parseStrictOptionalIsoDateReceita(
    rawInput.data_emissao,
    "data_emissao",
  );
  const diasInformado = parseStrictOptionalIntRangeReceita(
    rawInput.dias_desde_emissao,
    "dias_desde_emissao",
    0,
    3650,
  );
  const formatoReceita = parseStrictEnumReceita(
    rawInput.formato_receita,
    "formato_receita",
    RECEITA_FORMATOS,
    "fisica",
  );
  const usoEmOutraUf = parseStrictBoolReceita(
    rawInput.uso_em_outra_uf,
    "uso_em_outra_uf",
    false,
  );
  const usoProlongado = parseStrictBoolReceita(
    rawInput.uso_prolongado_ou_anticonvulsivante,
    "uso_prolongado_ou_anticonvulsivante",
    false,
  );

  let diasEfetivos;
  if (dataEmissaoParsed === null) {
    diasEfetivos = diasInformado === null ? 0 : diasInformado;
  } else if (diasInformado === null) {
    if (refDateParsed === null) {
      throw new RangeError(
        "Informe 'refDateIso' ou 'dias_desde_emissao' ao fornecer 'data_emissao'.",
      );
    }
    const diffDays = diffIsoDaysUtc(dataEmissaoParsed, refDateParsed);
    if (diffDays < 0) {
      throw new RangeError(
        `data_emissao (${dataEmissaoParsed.iso}) não pode ser futura em relação à data de referência (${refDateParsed.iso}).`,
      );
    }
    if (diffDays > 3650) {
      throw new RangeError(
        `data_emissao (${dataEmissaoParsed.iso}) excede o limite de 3650 dias em relação à data de referência (${refDateParsed.iso}).`,
      );
    }
    diasEfetivos = diffDays;
  } else if (refDateParsed !== null) {
    const diffDays = diffIsoDaysUtc(dataEmissaoParsed, refDateParsed);
    if (diffDays < 0) {
      throw new RangeError(
        `data_emissao (${dataEmissaoParsed.iso}) não pode ser futura em relação à data de referência (${refDateParsed.iso}).`,
      );
    }
    if (diasInformado !== diffDays) {
      throw new RangeError(
        `Inconsistência entre 'data_emissao' (${dataEmissaoParsed.iso}) e 'dias_desde_emissao' (${diasInformado}): diferença até ${refDateParsed.iso} é de ${diffDays} dia(s).`,
      );
    }
    diasEfetivos = diffDays;
  } else {
    diasEfetivos = diasInformado;
  }

  let validadeDias = null;
  let quantidadeMaxTratamentoDias = null;
  let retencaoViaObrigatoria = false;
  let exigeAssinaturaIcpBrasil = false;
  const validadeNacionalOutraUf = true;

  const criterios = [];
  const alertas = [];
  const pendencias = [];
  const citacoes = RECEITAS_CITATIONS.map((c) => ({ ...c }));

  if (tipoReceita === "simples") {
    validadeDias = null;
    retencaoViaObrigatoria = false;
    exigeAssinaturaIcpBrasil = false;
    criterios.push(
      `Receita simples sem prazo fixo federal único de validade; para Farmácia Popular aplica-se limite de ${rp.validade_farmacia_popular_geral_dias} dias e no SUS devem ser observadas as regras locais da unidade dispensadora.`,
    );
  } else if (tipoReceita === "antimicrobiano") {
    validadeDias = rp.validade_antimicrobiano_dias;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    criterios.push(
      `Antimicrobiano sujeito a retenção de via e validade de ${validadeDias} dias a partir da emissão (RDC ANVISA nº 471/2021, art. 6º).`,
    );
    if (usoProlongado) {
      quantidadeMaxTratamentoDias = rp.max_dias_tratamento_antimicrobiano_continuo;
      criterios.push(
        `Uso prolongado sinalizado: até ${quantidadeMaxTratamentoDias} dias de tratamento por receita, com indicação de uso contínuo e dispensação parcial para cada 30 dias (RDC ANVISA nº 471/2021, art. 9º, § 1º).`,
      );
    }
  } else if (tipoReceita === "controle_especial_c1") {
    validadeDias = rp.validade_controle_especial_c1_dias;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    quantidadeMaxTratamentoDias = usoProlongado
      ? rp.max_dias_tratamento_anticonvulsivante_c1
      : rp.max_dias_tratamento_c1;
    criterios.push(
      `Receita de controle especial (Lista C1) emitida em 2 vias com retenção e validade de ${validadeDias} dias em todo o território nacional (Portaria SVS/MS nº 344/1998, art. 52, § 1º).`,
    );
    if (usoProlongado) {
      criterios.push(
        `Tratamento anticonvulsivante/antiparkinsoniano sinalizado: limite administrativo ampliado para até ${quantidadeMaxTratamentoDias} dias (Portaria SVS/MS nº 344/1998, art. 59).`,
      );
    } else {
      criterios.push(
        `Limite administrativo padrão de até ${quantidadeMaxTratamentoDias} dias de tratamento (Portaria SVS/MS nº 344/1998, art. 59).`,
      );
    }
  } else if (tipoReceita === "notificacao_b1_b2_azul") {
    validadeDias = rp.validade_notificacao_b_dias;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    quantidadeMaxTratamentoDias = null;
    criterios.push(
      `Notificação de Receita B1/B2 (azul) com retenção obrigatória e validade de ${validadeDias} dias (Portaria SVS/MS nº 344/1998, art. 45). Limite de quantidade: Lista B1 até ${rp.max_dias_tratamento_lista_b} dias ou 5 ampolas (Portaria SVS/MS nº 344/1998, art. 46); Lista B2 (anorexígenos) até ${rp.max_dias_tratamento_lista_b2} dias (RDC ANVISA nº 58/2007, art. 1º, § 2º, com redação da RDC ANVISA nº 689/2022).`,
    );
    alertas.push(
      `Atenção para Lista B2 (anorexígenos): limite administrativo de até ${rp.max_dias_tratamento_lista_b2} dias e regras específicas conforme RDC ANVISA nº 58/2007 (alterada pela RDC ANVISA nº 689/2022).`,
    );
    citacoes.push({
      norma: "RDC ANVISA nº 58/2007 (alterada pela RDC ANVISA nº 689/2022)",
      dispositivo: "Art. 1º, § 2º (receituários de anorexígenos — Lista B2)",
      url_oficial: RECEITA_URL_RDC_58_689,
      resumo: `Dispõe sobre o controle de medicamentos anorexígenos (Lista B2), com limite administrativo de até ${rp.max_dias_tratamento_lista_b2} dias de tratamento por Notificação de Receita B2.`,
    });
  } else if (tipoReceita === "notificacao_a_amarela") {
    validadeDias = rp.validade_notificacao_a_dias;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    quantidadeMaxTratamentoDias = rp.max_dias_tratamento_lista_a;
    criterios.push(
      `Notificação de Receita A (amarela) com retenção obrigatória, validade de ${validadeDias} dias (Portaria SVS/MS nº 344/1998, art. 41; aquisição em outra UF exige receita médica com justificativa do uso) e limite máximo de até ${quantidadeMaxTratamentoDias} dias de tratamento ou 5 ampolas (Portaria SVS/MS nº 344/1998, art. 43).`,
    );
  } else if (tipoReceita === "retinoide_c2") {
    validadeDias = rp.validade_retinoide_c2_dias;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    quantidadeMaxTratamentoDias = rp.max_dias_tratamento_retinoide_c2;
    criterios.push(
      `Notificação de Receita Especial branca para retinoides (Lista C2) com retenção obrigatória, validade de ${validadeDias} dias e limite de até ${quantidadeMaxTratamentoDias} dias de tratamento ou 5 ampolas (Portaria SVS/MS nº 344/1998, art. 50).`,
    );
    alertas.push(
      "Documento administrativo adicional: retinoides da Lista C2 exigem termo de consentimento pós-informação previsto na Portaria SVS/MS nº 344/1998 (art. 50).",
    );
  } else if (tipoReceita === "farmacia_popular_geral") {
    validadeDias = rp.validade_farmacia_popular_geral_dias;
    retencaoViaObrigatoria = false;
    exigeAssinaturaIcpBrasil = true;
    criterios.push(
      `Receita para Programa Farmácia Popular (geral) com validade de ${validadeDias} dias, sem retenção da via original (apresentação e cópia/registro no PFPB).`,
    );
    citacoes.push({
      norma: "Programa Farmácia Popular do Brasil (PFPB)",
      dispositivo:
        "PRC GM/MS nº 5/2017, Anexo LXXVII-A (Portarias GM/MS nº 6.613/2025 e nº 12.091/2026)",
      url_oficial: RECEITA_URL_PFPB_LEG,
      resumo: `Estabelece prazos administrativos de validade das receitas no PFPB (${rp.validade_farmacia_popular_geral_dias} dias para uso geral e ${rp.validade_farmacia_popular_anticoncepcional_dias} dias para anticoncepcionais).`,
    });
  } else {
    validadeDias = rp.validade_farmacia_popular_anticoncepcional_dias;
    retencaoViaObrigatoria = false;
    exigeAssinaturaIcpBrasil = true;
    criterios.push(
      `Receita para Programa Farmácia Popular (anticoncepcionais) com validade de ${validadeDias} dias, sem retenção da via original (apresentação e cópia/registro no PFPB).`,
    );
    citacoes.push({
      norma: "Programa Farmácia Popular do Brasil (PFPB)",
      dispositivo:
        "PRC GM/MS nº 5/2017, Anexo LXXVII-A (Portarias GM/MS nº 6.613/2025 e nº 12.091/2026)",
      url_oficial: RECEITA_URL_PFPB_LEG,
      resumo: `Estabelece prazos administrativos de validade das receitas no PFPB (${rp.validade_farmacia_popular_geral_dias} dias para uso geral e ${rp.validade_farmacia_popular_anticoncepcional_dias} dias para anticoncepcionais).`,
    });
  }

  if (usoProlongado && !RECEITA_TIPOS_COM_USO_PROLONGADO.has(tipoReceita)) {
    alertas.push(
      "Observação: a opção de uso prolongado/anticonvulsivante não altera o prazo de validade ou o limite administrativo para este tipo de receita (aplica-se apenas a antimicrobianos e controle especial Lista C1).",
    );
  }

  let dataLimiteIso = null;
  let diasRestantesOuVencidos = null;
  let vencida = false;

  if (validadeDias !== null) {
    if (dataEmissaoParsed !== null) {
      dataLimiteIso = addDaysIso(dataEmissaoParsed.iso, validadeDias);
    }
    diasRestantesOuVencidos = validadeDias - diasEfetivos;
    if (diasEfetivos > validadeDias) {
      vencida = true;
      const diasAtraso = -diasRestantesOuVencidos;
      pendencias.push(
        `Receita vencida há ${diasAtraso} dia(s): decorridos ${diasEfetivos} dia(s) frente ao limite legal de ${validadeDias} dia(s).`,
      );
    } else {
      criterios.push(
        `Dentro do prazo legal de validade (${diasEfetivos} de ${validadeDias} dia(s); restam ${diasRestantesOuVencidos} dia(s)).`,
      );
    }
  }

  let formatoInvalido = false;
  if (formatoReceita === "digital_sem_icp_brasil") {
    if (exigeAssinaturaIcpBrasil || retencaoViaObrigatoria) {
      formatoInvalido = true;
      let pendenciaFmt =
        "Formato digital sem assinatura qualificada ICP-Brasil inválido para este tipo de receita (Lei nº 14.063/2020, arts. 13 e 14). Solicite nova via assinada com certificado ICP-Brasil (verificável em validar.iti.gov.br) ou receita física válida.";
      if (RECEITA_NOTIFICACOES_NUMERADAS.has(tipoReceita)) {
        pendenciaFmt +=
          " Ressalva para notificações numeradas (listas A, B1/B2 e retinoide C2): há exigências específicas de talonário físico/numeração SNCR conforme normas vigentes da ANVISA; confirme previamente a aceitação da via digital.";
      }
      pendencias.push(pendenciaFmt);
    } else {
      alertas.push(
        "Receita digital sem assinatura ICP-Brasil pode ser recusada por alguns estabelecimentos, pelo SUS ou pelo Farmácia Popular; recomenda-se assinatura qualificada verificável em validar.iti.gov.br.",
      );
    }
  } else if (formatoReceita === "digital_icp_brasil") {
    criterios.push(
      "Formato digital com assinatura qualificada ICP-Brasil informado (Lei nº 14.063/2020, arts. 13 e 14; validação em validar.iti.gov.br).",
    );
    if (RECEITA_NOTIFICACOES_NUMERADAS.has(tipoReceita)) {
      alertas.push(
        "Atenção: notificações numeradas (listas A, B1/B2 e retinoide C2) possuem exigências específicas de talonário físico/numeração SNCR conforme normas vigentes da ANVISA. Confirme previamente a aceitação da via digital na farmácia antes da compra ou viagem.",
      );
    }
  } else {
    criterios.push("Formato físico informado.");
  }

  if (usoEmOutraUf) {
    if (vencida || formatoInvalido) {
      criterios.push(
        "Uma vez regularizada com nova receita válida, aplica-se a abrangência nacional garantida pela Lei nº 13.732/2018 em todo o território nacional, inclusive para medicamentos sujeitos a controle sanitário especial e notificações de receita.",
      );
      alertas.push(
        "Uso em outra UF: somente após regularizar com nova receita válida, confirme previamente os procedimentos locais de escrituração na farmácia dispensadora (Lei nº 13.732/2018).",
      );
    } else {
      criterios.push(
        "Validade nacional garantida pela Lei nº 13.732/2018 em todo o território nacional, inclusive para medicamentos sujeitos a controle sanitário especial e notificações de receita.",
      );
      alertas.push(
        "Uso em outra UF: confirme previamente os procedimentos locais de escrituração e conferência na farmácia dispensadora (Lei nº 13.732/2018).",
      );
    }
    if (tipoReceita === "notificacao_a_amarela") {
      alertas.push(
        "Notificação de Receita A (amarela) em outra UF: conforme Portaria SVS/MS nº 344/1998, art. 41, a aquisição exige receita médica com justificativa do uso.",
      );
    }
  }

  let status;
  let receitaValida;
  if (formatoInvalido) {
    status = "formato_invalido";
    receitaValida = false;
  } else if (vencida) {
    status = "vencida";
    receitaValida = false;
  } else if (alertas.length > 0) {
    status = "regular_com_ressalvas";
    receitaValida = true;
  } else {
    status = "valida";
    receitaValida = true;
  }

  const label = upperFirst(RECEITA_LABELS[tipoReceita]);
  let resumo;
  if (status === "formato_invalido") {
    const extraVencida =
      vencida && diasRestantesOuVencidos !== null
        ? ` e também VENCIDA há ${-diasRestantesOuVencidos} dia(s)`
        : "";
    const extraSncr = RECEITA_NOTIFICACOES_NUMERADAS.has(tipoReceita)
      ? " (além das exigências de talonário físico/numeração SNCR da ANVISA)"
      : "";
    resumo = `${label} com FORMATO INVÁLIDO${extraVencida}: exige assinatura digital ICP-Brasil ou via física conforme Lei nº 14.063/2020${extraSncr}.`;
  } else if (status === "vencida") {
    resumo = `${label} VENCIDA há ${-diasRestantesOuVencidos} dia(s) (prazo legal: ${validadeDias} dias).`;
  } else if (status === "regular_com_ressalvas") {
    const prazoTxt =
      validadeDias !== null ? `prazo de ${validadeDias} dias` : "sem prazo fixo federal";
    resumo = `${label} REGULAR COM RESSALVAS (${prazoTxt}): ${alertas.length} alerta(s) administrativo(s) a conferir antes da dispensação.`;
  } else {
    const prazoTxt =
      validadeDias !== null
        ? `dentro da validade de ${validadeDias} dias`
        : "sem prazo fixo federal único";
    resumo = `${label} VÁLIDA (${prazoTxt}).`;
  }

  const passosRaw = [];
  if (status === "formato_invalido") {
    const extraP1Sncr = RECEITA_NOTIFICACOES_NUMERADAS.has(tipoReceita)
      ? " Para notificações numeradas, confirme exigências de talonário físico/numeração SNCR na farmácia."
      : "";
    const acaoP1 = `Solicite nova receita ao profissional prescritor em formato físico válido ou digital com assinatura qualificada ICP-Brasil${vencida ? " (a via atual também está vencida)." : "."}${extraP1Sncr}`;
    passosRaw.push([
      "Profissional Prescritor / Unidade de Saúde",
      acaoP1,
      ["Documento oficial de identificação"],
      null,
    ]);
    passosRaw.push([
      "Validador de Assinaturas Digitais ITI",
      "Ao receber uma nova receita digital, confira a validade criptográfica da assinatura qualificada ICP-Brasil antes de se deslocar à farmácia.",
      ["Arquivo PDF original da prescrição digital"],
      RECEITA_URL_VALIDAR_ITI,
    ]);
    passosRaw.push([
      `Ouvidoria-Geral do SUS (Disque ${ouvidoriaTel}) / Vigilância Sanitária local`,
      `Para dúvidas administrativas sobre exigências de validade e aceitação de receitas (inclusive de outra UF conforme Lei nº 13.732/2018), consulte a Vigilância Sanitária municipal/estadual ou o OuvSUS ${ouvidoriaTel}.`,
      ["Descrição administrativa do tipo de receituário"],
      RECEITA_URL_OUVSUS,
    ]);
  } else if (status === "vencida") {
    passosRaw.push([
      "Profissional Prescritor / Unidade de Saúde",
      "A receita está vencida; solicite nova prescrição ou renovação administrativa antes de se deslocar à farmácia ou unidade SUS.",
      [
        "Documento oficial de identificação",
        "Receita anterior apenas para consulta presencial",
      ],
      null,
    ]);
    if (formatoReceita !== "fisica") {
      passosRaw.push([
        "Validador de Assinaturas Digitais ITI",
        "Se a nova receita for digital, confira a validade criptográfica da assinatura qualificada ICP-Brasil antes de se deslocar à farmácia.",
        ["Arquivo PDF original da prescrição digital"],
        RECEITA_URL_VALIDAR_ITI,
      ]);
    }
    passosRaw.push([
      `Ouvidoria-Geral do SUS (Disque ${ouvidoriaTel}) / Vigilância Sanitária local`,
      `Para dúvidas administrativas sobre exigências de validade e aceitação de receitas (inclusive de outra UF conforme Lei nº 13.732/2018), consulte a Vigilância Sanitária municipal/estadual ou o OuvSUS ${ouvidoriaTel}.`,
      ["Descrição administrativa do tipo de receituário"],
      RECEITA_URL_OUVSUS,
    ]);
  } else {
    passosRaw.push([
      "Farmácia / Drogaria ou Unidade Dispensadora SUS",
      "Apresente a receita completa na farmácia ou unidade SUS para conferência administrativa de validade, retenção de via e regras locais de escrituração.",
      [
        "Receita médica (física ou arquivo digital original)",
        "Documento oficial de identificação",
      ],
      null,
    ]);
    if (formatoReceita !== "fisica") {
      passosRaw.push([
        "Validador de Assinaturas Digitais ITI",
        "Confira a validade criptográfica da assinatura qualificada ICP-Brasil antes de se deslocar à farmácia.",
        ["Arquivo PDF original da prescrição digital"],
        RECEITA_URL_VALIDAR_ITI,
      ]);
    }
    passosRaw.push([
      `Ouvidoria-Geral do SUS (Disque ${ouvidoriaTel}) / Vigilância Sanitária local`,
      `Em caso de recusa administrativa indevida de receita válida (por exemplo, emitida em outra UF conforme Lei nº 13.732/2018), registre manifestação na Vigilância Sanitária municipal/estadual ou no OuvSUS ${ouvidoriaTel}.`,
      [
        "Registro da data e local da recusa",
        "Cópia ou descrição administrativa do tipo de receituário",
      ],
      RECEITA_URL_OUVSUS,
    ]);
  }

  passosRaw.push([
    "ANVISA — Canais de Atendimento",
    "Consulte orientações regulatórias atualizadas sobre talonários, notificações de receita e integração ao SNCR.",
    [],
    RECEITA_URL_ANVISA_ATENDIMENTO,
  ]);

  const passosPraticos = passosRaw.map(([canal, acao, docs, url], idx) => ({
    ordem: idx + 1,
    canal,
    acao,
    documentos_sugeridos: docs,
    url_oficial: url,
  }));

  return {
    status,
    tipo_receita: tipoReceita,
    receita_valida: receitaValida,
    validade_dias: validadeDias,
    dias_restantes_ou_vencidos: diasRestantesOuVencidos,
    data_limite_iso: dataLimiteIso,
    quantidade_maxima_tratamento_dias: quantidadeMaxTratamentoDias,
    retencao_via_obrigatoria: retencaoViaObrigatoria,
    validade_nacional_outra_uf: validadeNacionalOutraUf,
    exige_assinatura_icp_brasil: exigeAssinaturaIcpBrasil,
    criterios_atendidos: criterios,
    alertas,
    pendencias,
    resumo,
    passos_praticos: passosPraticos,
    citacoes,
    versao_parametros: meta.version,
    provisional: meta.provisional,
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}
