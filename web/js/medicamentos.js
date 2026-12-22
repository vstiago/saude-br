/**
 * Motor determinístico offline para Medicamentos em 1 Busca (ANVISA + CMED + RENAME + PFPB)
 * e auditoria de sobrepreço CMED (paridade com src/saude_br/medicamentos/engine.py).
 */

import {
  assertZeroPii,
  computeSha256Hex,
  decompressGzipJson,
  divHalfUpBigInt,
  foldText,
  formatBrlFromCents,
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
