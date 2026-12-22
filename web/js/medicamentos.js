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
  "max_dias_tratamento_c1",
  "max_dias_tratamento_anticonvulsivante_c1",
  "max_dias_tratamento_antimicrobiano_continuo",
];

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
      "Define validade de 30 dias, retenção de via e limites máximos de quantidade (5 ampolas para injetáveis) para Lista A (arts. 41 e 43: 30 dias), Lista B1/B2 (arts. 45 e 46: 60 dias; B2 sujeita à RDC ANVISA nº 58/2007, 30 dias), retinoides C2 (art. 50: 30 dias e termo de consentimento) e controle especial C1 (art. 52, § 1º e art. 59: 60 dias ou até 6 meses para anticonvulsivantes/antiparkinsonianos).",
  },
  {
    norma: "RDC ANVISA nº 471/2021",
    dispositivo: "Arts. 6º e 8º (receita de antimicrobianos)",
    url_oficial: RECEITA_URL_RDC_471,
    resumo:
      "Fixa validade de 10 dias com retenção de via (art. 6º) e prevê tratamento prolongado de até 90 dias com dispensação parcial por período de 30 dias (art. 8º, § 1º).",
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
    dispositivo: "Assinaturas eletrônicas em prescrições e atos de saúde",
    url_oficial: RECEITA_URL_LEI_14063,
    resumo:
      "Disciplina o uso de assinatura eletrônica qualificada (ICP-Brasil) em receitas digitais de medicamentos controlados e antimicrobianos.",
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

function parseStrictIntRangeReceita(value, fieldName, min, max, fallback) {
  if (value === undefined) return fallback;
  if (typeof value !== "number") {
    throw new TypeError(
      `'${fieldName}' deve ser inteiro seguro (recebido: ${value === null ? "null" : typeof value}).`,
    );
  }
  if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
    throw new RangeError(`'${fieldName}' deve ser inteiro seguro (recebido: ${value}).`);
  }
  if (value < min || value > max) {
    throw new RangeError(`'${fieldName}' deve estar entre ${min} e ${max} (recebido: ${value}).`);
  }
  return value;
}

function parseStrictOptionalIsoDateReceita(value, fieldName) {
  if (value === undefined || value === null) return null;
  if (typeof value !== "string") {
    throw new TypeError(
      `'${fieldName}' deve ser string ISO AAAA-MM-DD (recebido: ${typeof value}).`,
    );
  }
  const s = value.trim();
  if (!s) {
    throw new Error(`'${fieldName}' inválido: string vazia.`);
  }
  // Valida formato e existência no calendário gregoriano (UTC-safe).
  return addDaysIso(s, 0);
}

function upperFirst(text) {
  if (!text) return "";
  return text.slice(0, 1).toUpperCase() + text.slice(1);
}

function validateReceitasParams(params) {
  if (!params || typeof params !== "object" || Array.isArray(params)) {
    throw new TypeError(
      "Parâmetros inválidos em validarReceitaAdministrativa: objeto 'params' ausente.",
    );
  }
  const rp = params.receitas;
  if (!rp || typeof rp !== "object" || Array.isArray(rp)) {
    throw new TypeError("Parâmetros de receitas ausentes ou inválidos em 'params.receitas'.");
  }
  const validated = {};
  for (const field of RECEITA_REQUIRED_INT_PARAMS) {
    const val = rp[field];
    if (typeof val !== "number" || !Number.isSafeInteger(val) || val <= 0) {
      const shown = typeof val === "symbol" ? "symbol" : String(val);
      throw new RangeError(
        `'params.receitas.${field}' deve ser inteiro seguro > 0 (recebido: ${shown}).`,
      );
    }
    validated[field] = val;
  }
  return validated;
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
  for (const key of Object.keys(rawInput)) {
    if (!RECEITA_ALLOWED_KEYS.has(key)) {
      throw new Error(`Campo desconhecido em validarReceitaAdministrativa: '${key}'.`);
    }
  }
  if (
    !paramsBundle ||
    typeof paramsBundle !== "object" ||
    Array.isArray(paramsBundle) ||
    !paramsBundle.parametros ||
    typeof paramsBundle.parametros !== "object" ||
    Array.isArray(paramsBundle.parametros)
  ) {
    throw new TypeError(
      "Pacote de parâmetros normativos inválido em validarReceitaAdministrativa.",
    );
  }

  const tipoReceita = parseStrictEnumReceita(
    rawInput.tipo_receita,
    "tipo_receita",
    RECEITA_TIPOS,
    "simples",
  );
  const dataEmissaoIso = parseStrictOptionalIsoDateReceita(rawInput.data_emissao, "data_emissao");
  const diasDesdeEmissao = parseStrictIntRangeReceita(
    rawInput.dias_desde_emissao,
    "dias_desde_emissao",
    0,
    3650,
    0,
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

  const { params } = resolveParams(paramsBundle, competencia, refDateIso);
  const rp = validateReceitasParams(params);

  let validadeDias = null;
  let quantidadeMaxTratamentoDias = null;
  let retencaoViaObrigatoria = false;
  let exigeAssinaturaIcpBrasil = false;
  const validadeNacionalOutraUf = true;

  const criterios = [];
  const alertas = [];
  const pendencias = [];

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
        `Uso prolongado sinalizado: até ${quantidadeMaxTratamentoDias} dias de tratamento por receita, com possibilidade de dispensação parcial a cada 30 dias (RDC ANVISA nº 471/2021, art. 8º, § 1º).`,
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
    quantidadeMaxTratamentoDias = rp.max_dias_tratamento_lista_b;
    criterios.push(
      `Notificação de Receita B1/B2 (azul) com retenção obrigatória, validade de ${validadeDias} dias (Portaria SVS/MS nº 344/1998, art. 45) e limite geral de até ${quantidadeMaxTratamentoDias} dias de tratamento ou 5 ampolas (Portaria SVS/MS nº 344/1998, art. 46).`,
    );
    alertas.push(
      "Atenção para Lista B2 (anorexígenos): aplicam-se regras específicas e limite administrativo de até 30 dias conforme RDC ANVISA nº 58/2007.",
    );
  } else if (tipoReceita === "notificacao_a_amarela") {
    validadeDias = rp.validade_notificacao_a_dias;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    quantidadeMaxTratamentoDias = rp.max_dias_tratamento_lista_a;
    criterios.push(
      `Notificação de Receita A (amarela) com retenção obrigatória, validade de ${validadeDias} dias (Portaria SVS/MS nº 344/1998, art. 41) e limite máximo de até ${quantidadeMaxTratamentoDias} dias de tratamento ou 5 ampolas (Portaria SVS/MS nº 344/1998, art. 43).`,
    );
  } else if (tipoReceita === "retinoide_c2") {
    validadeDias = rp.validade_retinoide_c2_dias;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    quantidadeMaxTratamentoDias = rp.max_dias_tratamento_retinoide_c2;
    criterios.push(
      `Notificação de Receita Especial para retinoides (Lista C2) com retenção obrigatória, validade de ${validadeDias} dias e limite de até ${quantidadeMaxTratamentoDias} dias de tratamento ou 5 ampolas (Portaria SVS/MS nº 344/1998, art. 50).`,
    );
    alertas.push(
      "Documento administrativo adicional: retinoides da Lista C2 exigem termo de consentimento pós-informação previsto na Portaria SVS/MS nº 344/1998.",
    );
  } else if (tipoReceita === "farmacia_popular_geral") {
    validadeDias = rp.validade_farmacia_popular_geral_dias;
    retencaoViaObrigatoria = false;
    exigeAssinaturaIcpBrasil = true;
    criterios.push(
      `Receita para Programa Farmácia Popular (geral) com validade de ${validadeDias} dias, sem retenção da via original (apresentação e cópia/registro no PFPB).`,
    );
  } else {
    validadeDias = rp.validade_farmacia_popular_anticoncepcional_dias;
    retencaoViaObrigatoria = false;
    exigeAssinaturaIcpBrasil = true;
    criterios.push(
      `Receita para Programa Farmácia Popular (anticoncepcionais) com validade de ${validadeDias} dias, sem retenção da via original (apresentação e cópia/registro no PFPB).`,
    );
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
    if (dataEmissaoIso !== null) {
      dataLimiteIso = addDaysIso(dataEmissaoIso, validadeDias);
    }
    diasRestantesOuVencidos = validadeDias - diasDesdeEmissao;
    if (diasDesdeEmissao > validadeDias) {
      vencida = true;
      const diasAtraso = -diasRestantesOuVencidos;
      pendencias.push(
        `Receita vencida há ${diasAtraso} dia(s): decorridos ${diasDesdeEmissao} dia(s) frente ao limite legal de ${validadeDias} dia(s).`,
      );
    } else {
      criterios.push(
        `Dentro do prazo legal de validade (${diasDesdeEmissao} de ${validadeDias} dia(s); restam ${diasRestantesOuVencidos} dia(s)).`,
      );
    }
  }

  let formatoInvalido = false;
  if (formatoReceita === "digital_sem_icp_brasil") {
    if (exigeAssinaturaIcpBrasil || retencaoViaObrigatoria) {
      formatoInvalido = true;
      pendencias.push(
        "Formato digital sem assinatura qualificada ICP-Brasil inválido para este tipo de receita (Lei nº 14.063/2020). Solicite nova via assinada com certificado ICP-Brasil (verificável em validar.iti.gov.br) ou receita física válida.",
      );
    } else {
      alertas.push(
        "Receita digital sem assinatura ICP-Brasil pode ser recusada por alguns estabelecimentos, pelo SUS ou pelo Farmácia Popular; recomenda-se assinatura qualificada verificável em validar.iti.gov.br.",
      );
    }
  } else if (formatoReceita === "digital_icp_brasil") {
    criterios.push(
      "Formato digital com assinatura qualificada ICP-Brasil informado (Lei nº 14.063/2020; validação em validar.iti.gov.br).",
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
    criterios.push(
      "Validade nacional garantida pela Lei nº 13.732/2018 em todo o território nacional, inclusive para medicamentos sujeitos a controle sanitário especial e notificações de receita.",
    );
    alertas.push(
      "Uso em outra UF: confirme previamente os procedimentos locais de escrituração e conferência na farmácia dispensadora (Lei nº 13.732/2018).",
    );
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
    resumo = `${label} com FORMATO INVÁLIDO${extraVencida}: exige assinatura digital ICP-Brasil ou via física conforme Lei nº 14.063/2020.`;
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

  let passosPraticos;
  if (status === "formato_invalido") {
    const acaoP1 = `Solicite nova receita ao profissional prescritor em formato físico válido ou digital com assinatura qualificada ICP-Brasil${vencida ? " (a via atual também está vencida)." : "."}`;
    passosPraticos = [
      {
        ordem: 1,
        canal: "Profissional Prescritor / Unidade de Saúde",
        acao: acaoP1,
        documentos_sugeridos: ["Documento oficial de identificação"],
        url_oficial: null,
      },
      {
        ordem: 2,
        canal: "Validador de Assinaturas Digitais ITI",
        acao: "Ao receber uma nova receita digital, confira a validade criptográfica da assinatura qualificada ICP-Brasil antes de se deslocar à farmácia.",
        documentos_sugeridos: ["Arquivo PDF original da prescrição digital"],
        url_oficial: RECEITA_URL_VALIDAR_ITI,
      },
      {
        ordem: 3,
        canal: "Ouvidoria-Geral do SUS (Disque 136) / Vigilância Sanitária local",
        acao: "Para dúvidas administrativas sobre exigências de validade e aceitação de receitas (inclusive de outra UF conforme Lei nº 13.732/2018), consulte a Vigilância Sanitária municipal/estadual ou o OuvSUS 136.",
        documentos_sugeridos: ["Descrição administrativa do tipo de receituário"],
        url_oficial: RECEITA_URL_OUVSUS,
      },
      {
        ordem: 4,
        canal: "ANVISA — Canais de Atendimento",
        acao: "Consulte orientações regulatórias atualizadas sobre talonários, notificações de receita e integração ao SNCR.",
        documentos_sugeridos: [],
        url_oficial: RECEITA_URL_ANVISA_ATENDIMENTO,
      },
    ];
  } else if (status === "vencida") {
    passosPraticos = [
      {
        ordem: 1,
        canal: "Profissional Prescritor / Unidade de Saúde",
        acao: "A receita está vencida; solicite nova prescrição ou renovação administrativa antes de se deslocar à farmácia ou unidade SUS.",
        documentos_sugeridos: [
          "Documento oficial de identificação",
          "Receita anterior apenas para consulta presencial",
        ],
        url_oficial: null,
      },
      {
        ordem: 2,
        canal: "Validador de Assinaturas Digitais ITI",
        acao: "Se a nova receita for digital, confira a validade criptográfica da assinatura qualificada ICP-Brasil antes de se deslocar à farmácia.",
        documentos_sugeridos: ["Arquivo PDF original da prescrição digital"],
        url_oficial: RECEITA_URL_VALIDAR_ITI,
      },
      {
        ordem: 3,
        canal: "Ouvidoria-Geral do SUS (Disque 136) / Vigilância Sanitária local",
        acao: "Para dúvidas administrativas sobre exigências de validade e aceitação de receitas (inclusive de outra UF conforme Lei nº 13.732/2018), consulte a Vigilância Sanitária municipal/estadual ou o OuvSUS 136.",
        documentos_sugeridos: ["Descrição administrativa do tipo de receituário"],
        url_oficial: RECEITA_URL_OUVSUS,
      },
      {
        ordem: 4,
        canal: "ANVISA — Canais de Atendimento",
        acao: "Consulte orientações regulatórias atualizadas sobre talonários, notificações de receita e integração ao SNCR.",
        documentos_sugeridos: [],
        url_oficial: RECEITA_URL_ANVISA_ATENDIMENTO,
      },
    ];
  } else {
    passosPraticos = [
      {
        ordem: 1,
        canal: "Farmácia / Drogaria ou Unidade Dispensadora SUS",
        acao: "Apresente a receita completa na farmácia ou unidade SUS para conferência administrativa de validade, retenção de via e regras locais de escrituração.",
        documentos_sugeridos: [
          "Receita médica (física ou arquivo digital original)",
          "Documento oficial de identificação",
        ],
        url_oficial: null,
      },
      {
        ordem: 2,
        canal: "Validador de Assinaturas Digitais ITI",
        acao: "Se a receita for digital, confira a validade criptográfica da assinatura qualificada ICP-Brasil antes de se deslocar à farmácia.",
        documentos_sugeridos: ["Arquivo PDF original da prescrição digital"],
        url_oficial: RECEITA_URL_VALIDAR_ITI,
      },
      {
        ordem: 3,
        canal: "Ouvidoria-Geral do SUS (Disque 136) / Vigilância Sanitária local",
        acao: "Em caso de recusa administrativa indevida de receita válida (por exemplo, emitida em outra UF conforme Lei nº 13.732/2018), registre manifestação na Vigilância Sanitária municipal/estadual ou no OuvSUS 136.",
        documentos_sugeridos: [
          "Registro da data e local da recusa",
          "Cópia ou descrição administrativa do tipo de receituário",
        ],
        url_oficial: RECEITA_URL_OUVSUS,
      },
      {
        ordem: 4,
        canal: "ANVISA — Canais de Atendimento",
        acao: "Consulte orientações regulatórias atualizadas sobre talonários, notificações de receita e integração ao SNCR.",
        documentos_sugeridos: [],
        url_oficial: RECEITA_URL_ANVISA_ATENDIMENTO,
      },
    ];
  }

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
    citacoes: RECEITAS_CITATIONS.map((c) => ({ ...c })),
    versao_parametros: params.meta.version,
    provisional: Boolean(params.meta.provisional),
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}
