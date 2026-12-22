/**
 * Localizador offline da rede pública SUS (CNES/DataSUS) por UF e raio aproximado Zero-PII.
 * Paridade com src/saude_br/cnes/engine.py.
 */

import { assertZeroPii, computeSha256Hex, decompressGzipJson, foldText } from "./core.js";

const CNES_SHARD_CACHE = "saude-br-cnes-shards-v1";
const CNES_SAFE_FILENAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const CNES_SHA256_RE = /^[0-9a-f]{64}$/;
const _cnesMemCache = new Map();

export const CODE_TO_CATEGORY = {
  1: "ubs",
  2: "upa",
  3: "caps",
  4: "ceo",
  5: "farmacia_sus",
  6: "policlinica",
  7: "hospital",
  8: "pronto_socorro",
  9: "unidade_mista",
};

export function haversineKm(lat1, lon1, lat2, lon2) {
  const r = 6371.0;
  const toRad = (deg) => (deg * Math.PI) / 180;
  const p1 = toRad(lat1);
  const p2 = toRad(lat2);
  const dp = toRad(lat2 - lat1);
  const dl = toRad(lon2 - lon1);
  const a =
    Math.sin(dp / 2) ** 2 + Math.cos(p1) * Math.cos(p2) * Math.sin(dl / 2) ** 2;
  return 2 * r * Math.asin(Math.min(1, Math.sqrt(a)));
}

export async function loadCnesUf(uf, manifest, options = {}) {
  const ufCode = String(uf || "").trim().toUpperCase();
  const entry = manifest?.ufs?.[ufCode];
  if (!entry) {
    throw new Error(`UF '${ufCode}' não encontrada no manifesto CNES.`);
  }
  const fname = String(entry.filename || "");
  if (!fname || fname.includes("..") || !CNES_SAFE_FILENAME_RE.test(fname)) {
    throw new Error(`Nome de shard CNES inválido no manifesto: '${entry.filename}'.`);
  }
  const expectedSha = String(entry.sha256 || "").trim().toLowerCase();
  if (!CNES_SHA256_RE.test(expectedSha)) {
    throw new Error(`Hash SHA-256 inválido para shard CNES '${fname}'.`);
  }
  const memKey = `${ufCode}:${expectedSha}`;
  if (_cnesMemCache.has(memKey)) return _cnesMemCache.get(memKey);

  const base = options.baseUrl ? String(options.baseUrl).replace(/\/+$/, "") : "./data/cnes";
  const cacheName = options.cacheName || CNES_SHARD_CACHE;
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
          _cnesMemCache.set(memKey, parsed);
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
    throw new Error(`Falha ao baixar shard CNES ${fname}: HTTP ${resp.status}`);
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
      // ignora quota
    }
  }
  const parsed = await decompressGzipJson(bytes);
  _cnesMemCache.set(memKey, parsed);
  return parsed;
}

export function buscarUnidadesSusCnes(rawInput, shardData, paramsBundle = {}) {
  assertZeroPii(rawInput);
  const categoria = rawInput.categoria || "todas";
  const uf = String(shardData?.uf || rawInput.uf || "").toUpperCase();
  const ibgePrefix = rawInput.codigo_ibge ? String(rawInput.codigo_ibge).slice(0, 6) : "";
  const munFilter = rawInput.municipio ? foldText(rawInput.municipio) : "";
  const nomeFilter = rawInput.busca_nome ? foldText(rawInput.busca_nome) : "";
  const hasGeo =
    rawInput.latitude !== undefined &&
    rawInput.latitude !== null &&
    rawInput.longitude !== undefined &&
    rawInput.longitude !== null;
  const qLat = hasGeo ? Math.round(Number(rawInput.latitude) * 100) / 100 : null;
  const qLon = hasGeo ? Math.round(Number(rawInput.longitude) * 100) / 100 : null;
  const raioKm = Number(rawInput.raio_km ?? 10);
  const limite = Math.min(50, Math.max(1, Number(rawInput.limite ?? 15)));

  const municipios = shardData?.municipios || [];
  const bairros = shardData?.bairros || [];
  const tipos = shardData?.tipos || [];
  const out = [];

  for (const r of shardData?.rows || []) {
    const cat = CODE_TO_CATEGORY[Number(r[2])] || "ubs";
    if (categoria !== "todas" && cat !== categoria) continue;
    const codigoIbge = String(r[5]);
    if (ibgePrefix && codigoIbge !== ibgePrefix) continue;
    const munName = municipios[Number(r[6])] || "";
    if (munFilter && !foldText(munName).includes(munFilter)) continue;
    const nomeFantasia = String(r[1]);
    if (nomeFilter && !foldText(nomeFantasia).includes(nomeFilter)) continue;

    const lat = r[11] !== null && r[11] !== undefined ? Number(r[11]) : null;
    const lon = r[12] !== null && r[12] !== undefined ? Number(r[12]) : null;
    let distKm = null;
    if (hasGeo) {
      if (lat === null || lon === null) continue;
      const dist = haversineKm(qLat, qLon, lat, lon);
      if (dist > raioKm) continue;
      distKm = Math.round(dist * 100) / 100;
    }

    out.push({
      co_cnes: String(r[0]),
      nome_fantasia: nomeFantasia,
      categoria: cat,
      tp_unidade: String(r[3]),
      descricao_tipo: tipos[Number(r[4])] || "",
      uf,
      codigo_ibge: codigoIbge,
      municipio: munName,
      bairro: bairros[Number(r[7])] || "",
      endereco: String(r[8]),
      cep_unidade: String(r[9]),
      telefone_unidade: String(r[10]),
      latitude: lat,
      longitude: lon,
      distancia_km: distKm !== null ? distKm.toFixed(2) : null,
    });
  }

  if (hasGeo) {
    out.sort((a, b) => {
      const da = a.distancia_km !== null ? Number(a.distancia_km) : 99999;
      const db = b.distancia_km !== null ? Number(b.distancia_km) : 99999;
      if (da !== db) return da - db;
      return a.nome_fantasia.localeCompare(b.nome_fantasia);
    });
  } else {
    out.sort((a, b) =>
      a.municipio !== b.municipio
        ? a.municipio.localeCompare(b.municipio)
        : a.nome_fantasia.localeCompare(b.nome_fantasia),
    );
  }

  const limited = out.slice(0, limite);
  const alertaEmergencia =
    categoria === "caps"
      ? "Em crise de saúde mental ou risco imediato, ligue CVV 188 (24h, gratuito e sigiloso) ou SAMU 192."
      : "Em emergência médica ou risco de vida, acione imediatamente o SAMU 192 ou Bombeiros 193.";

  return {
    unidades: limited,
    total_encontradas: out.length,
    categoria_filtrada: categoria,
    uf_filtrada: uf || null,
    codigo_ibge_filtrado: ibgePrefix || null,
    precisao_coordenadas: hasGeo ? "0.01 grau (~1,1 km) — localização aproximada sem dados pessoais" : null,
    alerta_emergencia: alertaEmergencia,
    resumo:
      out.length > 0
        ? `${out.length} unidade(s) SUS encontrada(s) (exibindo ${limited.length}, categoria '${categoria}').`
        : "Nenhuma unidade SUS localizada para os filtros informados.",
    canais_emergencia: paramsBundle.canais_emergencia || [],
    aviso_legal: paramsBundle.aviso_legal || "",
  };
}
