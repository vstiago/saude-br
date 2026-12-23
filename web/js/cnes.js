/**
 * Localizador offline da rede pública SUS (CNES/DataSUS) por UF, habilitações especializadas
 * e raio aproximado Zero-PII (0,01°).
 * Paridade com src/saude_br/cnes/engine.py e src/saude_br/cnes/models.py.
 */

import { assertZeroPii, computeSha256Hex, decompressGzipJson, foldText } from "./core.js";

const CNES_SHARD_CACHE = "saude-br-cnes-shards-v1";
const CNES_SAFE_FILENAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const CNES_SHA256_RE = /^[0-9a-f]{64}$/;
const CNES_IBGE_RE = /^\d{6,7}$/;
const CNES_CTRL_CHAR_RE = /[\u0000-\u001f\u007f]/;
const CNES_SCHEME_RE = /^[A-Za-z][A-Za-z0-9+.-]*:/;
const _cnesMemCache = new Map();

export const CODE_TO_CATEGORY = Object.freeze({
  1: "ubs",
  2: "upa",
  3: "caps",
  4: "ceo",
  5: "farmacia_sus",
  6: "policlinica",
  7: "hospital",
  8: "pronto_socorro",
  9: "unidade_mista",
  10: "hemocentro",
  11: "clinica_especializada",
});

export const HABILITACAO_FLAGS = Object.freeze({
  1: "cacon_unacon",
  2: "cer",
  4: "hemocentro",
  8: "crie",
});

const HABILITACAO_FLAG_ORDER = Object.freeze([
  [1, "cacon_unacon"],
  [2, "cer"],
  [4, "hemocentro"],
  [8, "crie"],
]);

const HABILITACAO_BIT_BY_NAME = Object.freeze({
  cacon_unacon: 1,
  cer: 2,
  hemocentro: 4,
  crie: 8,
});

export const VALID_HABILITACOES = Object.freeze([
  "todas",
  "cacon_unacon",
  "cer",
  "hemocentro",
  "crie",
]);
const VALID_HABILITACOES_SET = new Set(VALID_HABILITACOES);

export const VALID_CATEGORIAS = Object.freeze([
  "todas",
  "ubs",
  "upa",
  "caps",
  "ceo",
  "farmacia_sus",
  "policlinica",
  "hospital",
  "pronto_socorro",
  "unidade_mista",
  "hemocentro",
  "clinica_especializada",
]);
const VALID_CATEGORIAS_SET = new Set(VALID_CATEGORIAS);

const VALID_UFS = new Set([
  "AC",
  "AL",
  "AM",
  "AP",
  "BA",
  "CE",
  "DF",
  "ES",
  "GO",
  "MA",
  "MG",
  "MS",
  "MT",
  "PA",
  "PB",
  "PE",
  "PI",
  "PR",
  "RJ",
  "RN",
  "RO",
  "RR",
  "RS",
  "SC",
  "SE",
  "SP",
  "TO",
]);

const CNES_ALLOWED_INPUT_KEYS = new Set([
  "uf",
  "codigo_ibge",
  "municipio",
  "categoria",
  "habilitacao",
  "busca_nome",
  "latitude",
  "longitude",
  "raio_km",
  "limite",
]);
const CNES_ALLOWED_LOAD_OPTS_KEYS = new Set(["baseUrl", "cacheName"]);

const MAX_HABILITACOES_MASK = 15;

const CNES_CITATIONS = Object.freeze([
  Object.freeze({
    norma: "CNES / DataSUS — Ministério da Saúde",
    dispositivo: "Cadastro Nacional de Estabelecimentos de Saúde (SUS)",
    url_oficial: "https://cnes.datasus.gov.br/",
    resumo:
      "Relação pública de UBS, UPA 24h, CAPS, CEO, Farmácia SUS, Policlínicas, Hospitais, Hemocentros e clínicas especializadas habilitadas.",
  }),
  Object.freeze({
    norma: "Leis nº 12.732/2012 e nº 13.896/2019",
    dispositivo: "Atenção oncológica no SUS (CACON/UNACON — prazos de 30 e 60 dias)",
    url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2012/lei/l12732.htm",
    resumo: "Base legal para diagnóstico e início do tratamento oncológico na rede habilitada.",
  }),
  Object.freeze({
    norma: "PRC GM/MS nº 3/2017",
    dispositivo: "Rede de Cuidados à Pessoa com Deficiência (CER II-IV e Oficina Ortopédica)",
    url_oficial: "https://www.gov.br/saude/pt-br",
    resumo: "Consolidação das normas sobre redes de atenção, incluindo reabilitação CER.",
  }),
  Object.freeze({
    norma: "Hemorrede Nacional / PRC GM/MS nº 5/2017",
    dispositivo: "Política Nacional de Sangue, Componentes e Hemoderivados",
    url_oficial: "https://www.gov.br/saude/pt-br",
    resumo: "Organização dos hemocentros e serviços de hemoterapia/hematologia (tipo 69).",
  }),
  Object.freeze({
    norma: "PNI / Ministério da Saúde",
    dispositivo: "Centros de Referência para Imunobiológicos Especiais (CRIE)",
    url_oficial: "https://www.gov.br/saude/pt-br",
    resumo:
      "Rede pública de imunobiológicos especiais vinculada ao Programa Nacional de Imunizações.",
  }),
]);

function isStrictPlainObject(value) {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    Object.getPrototypeOf(value) === Object.prototype
  );
}

function assertAllowedKeys(obj, allowedSet, label) {
  for (const key of Reflect.ownKeys(obj)) {
    if (typeof key === "symbol") {
      throw new TypeError(`Campo Symbol não permitido em ${label}: ${String(key)}.`);
    }
    if (!allowedSet.has(key)) {
      throw new Error(`Campo desconhecido em ${label}: '${key}'.`);
    }
  }
}

function parseStrictSafeInt(value, label, minVal, maxVal) {
  if (typeof value !== "number") {
    throw new TypeError(`'${label}' deve ser inteiro estrito.`);
  }
  if (Object.is(value, -0)) {
    throw new RangeError(`'${label}' não aceita -0.`);
  }
  if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
    throw new RangeError(`'${label}' deve ser inteiro seguro.`);
  }
  if (value < minVal || value > maxVal) {
    throw new RangeError(`'${label}' deve estar entre ${minVal} e ${maxVal}.`);
  }
  return value;
}

function parseStrictFiniteNumber(value, label, minVal, maxVal, strictMin = false) {
  if (typeof value !== "number") {
    throw new TypeError(`'${label}' deve ser numérico (sem booleanos ou strings).`);
  }
  if (Object.is(value, -0)) {
    throw new RangeError(`'${label}' não aceita -0.`);
  }
  if (!Number.isFinite(value)) {
    throw new RangeError(`'${label}' deve ser número finito.`);
  }
  if (strictMin ? value <= minVal : value < minVal) {
    throw new RangeError(
      strictMin
        ? `'${label}' deve ser maior que ${minVal}.`
        : `'${label}' deve ser >= ${minVal}.`,
    );
  }
  if (value > maxVal) {
    throw new RangeError(`'${label}' deve ser <= ${maxVal}.`);
  }
  return value;
}

function parseStrictHabilitacoesMask(raw) {
  return parseStrictSafeInt(raw, "habilitacoes_mask", 0, MAX_HABILITACOES_MASK);
}

function decodeHabilitacoes(mask) {
  const out = [];
  for (const [bit, label] of HABILITACAO_FLAG_ORDER) {
    if ((mask & bit) !== 0) out.push(label);
  }
  return out;
}

function validateCnesBaseUrl(rawUrl) {
  if (typeof rawUrl !== "string" || rawUrl.trim() === "") {
    throw new TypeError("'baseUrl' deve ser string não vazia.");
  }
  if (CNES_CTRL_CHAR_RE.test(rawUrl)) {
    throw new Error("'baseUrl' não pode conter caracteres de controle.");
  }
  const trimmed = rawUrl.trim();
  if (CNES_SCHEME_RE.test(trimmed)) {
    if (!trimmed.toLowerCase().startsWith("https://")) {
      throw new Error(`'baseUrl' deve usar exclusivamente HTTPS (recebido: '${trimmed}').`);
    }
  } else if (trimmed.startsWith("//")) {
    throw new Error("'baseUrl' protocol-relative não é permitido; use HTTPS ou caminho relativo.");
  }
  return trimmed.replace(/\/+$/, "");
}

function cloneCitations() {
  return CNES_CITATIONS.map((c) => ({ ...c }));
}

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
  if (typeof uf !== "string") {
    throw new TypeError("UF inválida: esperado string de 2 letras.");
  }
  if (!isStrictPlainObject(manifest)) {
    throw new TypeError("Manifesto CNES inválido: objeto simples esperado.");
  }
  if (!isStrictPlainObject(options)) {
    throw new TypeError("Opções de loadCnesUf inválidas: objeto simples esperado.");
  }
  assertAllowedKeys(options, CNES_ALLOWED_LOAD_OPTS_KEYS, "loadCnesUf options");

  const ufCode = uf.trim().toUpperCase();
  if (!Object.hasOwn(manifest, "ufs") || !isStrictPlainObject(manifest.ufs)) {
    throw new Error(`UF '${ufCode}' não encontrada no manifesto CNES.`);
  }
  const entry = Object.hasOwn(manifest.ufs, ufCode) ? manifest.ufs[ufCode] : null;
  if (!isStrictPlainObject(entry)) {
    throw new Error(`UF '${ufCode}' não encontrada no manifesto CNES.`);
  }
  const rawFname = Object.hasOwn(entry, "filename") ? entry.filename : "";
  if (typeof rawFname !== "string" || !rawFname || rawFname.includes("..") || !CNES_SAFE_FILENAME_RE.test(rawFname)) {
    throw new Error(`Nome de shard CNES inválido no manifesto: '${rawFname}'.`);
  }
  const fname = rawFname;
  const rawSha = Object.hasOwn(entry, "sha256") ? entry.sha256 : "";
  const expectedSha = typeof rawSha === "string" ? rawSha.trim().toLowerCase() : "";
  if (!CNES_SHA256_RE.test(expectedSha)) {
    throw new Error(`Hash SHA-256 inválido para shard CNES '${fname}'.`);
  }

  const base =
    Object.hasOwn(options, "baseUrl") && options.baseUrl !== undefined
      ? validateCnesBaseUrl(options.baseUrl)
      : "./data/cnes";
  const memKey = `${base}:${ufCode}:${expectedSha}`;
  if (_cnesMemCache.has(memKey)) return _cnesMemCache.get(memKey);

  let cacheName = CNES_SHARD_CACHE;
  if (Object.hasOwn(options, "cacheName") && options.cacheName !== undefined) {
    if (typeof options.cacheName !== "string" || options.cacheName.trim() === "") {
      throw new TypeError("'cacheName' deve ser string não vazia.");
    }
    cacheName = options.cacheName;
  }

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
  if (!isStrictPlainObject(rawInput)) {
    throw new TypeError("Entrada CNES inválida: objeto simples esperado.");
  }
  assertZeroPii(rawInput);
  assertAllowedKeys(rawInput, CNES_ALLOWED_INPUT_KEYS, "entrada CNES");

  if (!isStrictPlainObject(paramsBundle)) {
    throw new TypeError("Pacote de parâmetros CNES inválido: objeto simples esperado.");
  }
  if (shardData !== null && shardData !== undefined && !isStrictPlainObject(shardData)) {
    throw new TypeError("Shard CNES inválido: objeto simples esperado.");
  }

  let ufInput = null;
  if (Object.hasOwn(rawInput, "uf") && rawInput.uf !== undefined && rawInput.uf !== null) {
    if (typeof rawInput.uf !== "string") {
      throw new TypeError(`UF inválida: '${rawInput.uf}'. Informe sigla brasileira em texto.`);
    }
    const normUf = rawInput.uf.trim().toUpperCase();
    if (normUf) {
      if (!VALID_UFS.has(normUf)) {
        throw new Error(`UF inválida: '${rawInput.uf}'. Informe sigla brasileira válida.`);
      }
      ufInput = normUf;
    }
  }

  let ibgePrefix = "";
  if (
    Object.hasOwn(rawInput, "codigo_ibge") &&
    rawInput.codigo_ibge !== undefined &&
    rawInput.codigo_ibge !== null
  ) {
    if (typeof rawInput.codigo_ibge !== "string" || !CNES_IBGE_RE.test(rawInput.codigo_ibge)) {
      throw new Error("`codigo_ibge` inválido: esperado string com 6 ou 7 dígitos.");
    }
    ibgePrefix = rawInput.codigo_ibge.slice(0, 6);
  }

  let munFilter = "";
  if (
    Object.hasOwn(rawInput, "municipio") &&
    rawInput.municipio !== undefined &&
    rawInput.municipio !== null
  ) {
    if (typeof rawInput.municipio !== "string") {
      throw new TypeError("`municipio` deve ser string.");
    }
    if (rawInput.municipio.length < 2 || rawInput.municipio.length > 80) {
      throw new RangeError("`municipio` deve ter entre 2 e 80 caracteres.");
    }
    munFilter = foldText(rawInput.municipio);
  }

  let nomeFilter = "";
  if (
    Object.hasOwn(rawInput, "busca_nome") &&
    rawInput.busca_nome !== undefined &&
    rawInput.busca_nome !== null
  ) {
    if (typeof rawInput.busca_nome !== "string") {
      throw new TypeError("`busca_nome` deve ser string.");
    }
    if (rawInput.busca_nome.length < 2 || rawInput.busca_nome.length > 80) {
      throw new RangeError("`busca_nome` deve ter entre 2 e 80 caracteres.");
    }
    nomeFilter = foldText(rawInput.busca_nome);
  }

  let categoria = "todas";
  if (Object.hasOwn(rawInput, "categoria") && rawInput.categoria !== undefined) {
    if (typeof rawInput.categoria !== "string" || !VALID_CATEGORIAS_SET.has(rawInput.categoria)) {
      throw new Error(`Categoria CNES inválida: '${rawInput.categoria}'.`);
    }
    categoria = rawInput.categoria;
  }

  let habilitacao = "todas";
  if (Object.hasOwn(rawInput, "habilitacao") && rawInput.habilitacao !== undefined) {
    if (
      typeof rawInput.habilitacao !== "string" ||
      !VALID_HABILITACOES_SET.has(rawInput.habilitacao)
    ) {
      throw new Error(`Habilitação CNES inválida: '${rawInput.habilitacao}'.`);
    }
    habilitacao = rawInput.habilitacao;
  }

  const hasLat =
    Object.hasOwn(rawInput, "latitude") &&
    rawInput.latitude !== undefined &&
    rawInput.latitude !== null;
  const hasLon =
    Object.hasOwn(rawInput, "longitude") &&
    rawInput.longitude !== undefined &&
    rawInput.longitude !== null;
  if (hasLat !== hasLon) {
    throw new Error("Informe `latitude` e `longitude` juntas, ou omita ambas.");
  }
  if (!ufInput && !ibgePrefix && !hasLat) {
    throw new Error(
      "Informe ao menos `uf`, `codigo_ibge` ou o par aproximado (`latitude`, `longitude`).",
    );
  }

  let qLat = null;
  let qLon = null;
  if (hasLat && hasLon) {
    const latNum = parseStrictFiniteNumber(rawInput.latitude, "latitude", -34.5, 6.0);
    const lonNum = parseStrictFiniteNumber(rawInput.longitude, "longitude", -74.5, -32.0);
    const rLat = Math.round(latNum * 100) / 100;
    const rLon = Math.round(lonNum * 100) / 100;
    qLat = rLat === 0 ? 0 : rLat;
    qLon = rLon === 0 ? 0 : rLon;
  }

  const raioKm =
    Object.hasOwn(rawInput, "raio_km") && rawInput.raio_km !== undefined
      ? parseStrictFiniteNumber(rawInput.raio_km, "raio_km", 0.0, 100.0, true)
      : 10.0;
  const limite =
    Object.hasOwn(rawInput, "limite") && rawInput.limite !== undefined
      ? parseStrictSafeInt(rawInput.limite, "limite", 1, 50)
      : 15;

  const hasGeo = qLat !== null && qLon !== null;
  const uf = String(
    (shardData && Object.hasOwn(shardData, "uf") ? shardData.uf : null) || ufInput || "",
  ).toUpperCase();
  const municipios =
    shardData && Object.hasOwn(shardData, "municipios") && Array.isArray(shardData.municipios)
      ? shardData.municipios
      : [];
  const bairros =
    shardData && Object.hasOwn(shardData, "bairros") && Array.isArray(shardData.bairros)
      ? shardData.bairros
      : [];
  const tipos =
    shardData && Object.hasOwn(shardData, "tipos") && Array.isArray(shardData.tipos)
      ? shardData.tipos
      : [];
  const rows =
    shardData && Object.hasOwn(shardData, "rows") && Array.isArray(shardData.rows)
      ? shardData.rows
      : [];

  const reqBit = Object.hasOwn(HABILITACAO_BIT_BY_NAME, habilitacao)
    ? HABILITACAO_BIT_BY_NAME[habilitacao]
    : 0;
  const out = [];

  for (const r of rows) {
    if (!Array.isArray(r) || r.length < 13) {
      throw new Error(
        `Linha de shard CNES inválida: esperado >= 13 elementos, recebido ${Array.isArray(r) ? r.length : typeof r}.`,
      );
    }
    const mask = r.length >= 14 ? parseStrictHabilitacoesMask(r[13]) : 0;
    if (reqBit !== 0 && (mask & reqBit) === 0) continue;

    const cat = Object.hasOwn(CODE_TO_CATEGORY, r[2]) ? CODE_TO_CATEGORY[r[2]] : "ubs";
    if (categoria !== "todas" && cat !== categoria) continue;
    const codigoIbge = String(r[5]);
    if (ibgePrefix && codigoIbge !== ibgePrefix) continue;
    const munIdx = Number(r[6]);
    const munName = munIdx >= 0 && munIdx < municipios.length ? municipios[munIdx] : "";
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
      const rounded = Math.round(dist * 100) / 100;
      distKm = rounded === 0 ? 0 : rounded;
    }

    const bairroIdx = Number(r[7]);
    const tipoIdx = Number(r[4]);
    out.push({
      co_cnes: String(r[0]),
      nome_fantasia: nomeFantasia,
      categoria: cat,
      tp_unidade: String(r[3]),
      descricao_tipo: tipoIdx >= 0 && tipoIdx < tipos.length ? tipos[tipoIdx] : "",
      uf,
      codigo_ibge: codigoIbge,
      municipio: munName,
      bairro: bairroIdx >= 0 && bairroIdx < bairros.length ? bairros[bairroIdx] : "",
      endereco: String(r[8]),
      cep_unidade: String(r[9]),
      telefone_unidade: String(r[10]),
      latitude: lat,
      longitude: lon,
      distancia_km: distKm !== null ? distKm.toFixed(2) : null,
      habilitacoes: decodeHabilitacoes(mask),
    });
  }

  if (hasGeo) {
    out.sort((a, b) => {
      const da = a.distancia_km !== null ? Number(a.distancia_km) : 99999;
      const db = b.distancia_km !== null ? Number(b.distancia_km) : 99999;
      if (da !== db) return da - db;
      if (a.nome_fantasia !== b.nome_fantasia) {
        return a.nome_fantasia.localeCompare(b.nome_fantasia);
      }
      return a.co_cnes.localeCompare(b.co_cnes);
    });
  } else {
    out.sort((a, b) => {
      if (a.municipio !== b.municipio) return a.municipio.localeCompare(b.municipio);
      if (a.nome_fantasia !== b.nome_fantasia) {
        return a.nome_fantasia.localeCompare(b.nome_fantasia);
      }
      return a.co_cnes.localeCompare(b.co_cnes);
    });
  }

  const limited = out.slice(0, limite);
  const alertaEmergencia =
    categoria === "caps"
      ? "Em crise de saúde mental ou risco imediato, ligue CVV 188 (24h, gratuito e sigiloso) ou SAMU 192."
      : "Em emergência médica ou risco de vida, acione imediatamente o SAMU 192 ou Bombeiros 193.";

  let resumo;
  if (out.length > 0) {
    resumo =
      habilitacao === "todas"
        ? `${out.length} unidade(s) SUS encontrada(s) (exibindo ${limited.length}, categoria '${categoria}').`
        : `${out.length} unidade(s) SUS encontrada(s) (exibindo ${limited.length}, categoria '${categoria}', habilitação '${habilitacao}').`;
  } else {
    resumo =
      "Nenhuma unidade SUS localizada para os filtros informados (verifique se o shard da UF ou catálogo offline CNES está carregado).";
  }

  return {
    unidades: limited,
    total_encontradas: out.length,
    categoria_filtrada: categoria,
    habilitacao_filtrada: habilitacao,
    uf_filtrada: ufInput,
    codigo_ibge_filtrado: ibgePrefix || null,
    precisao_coordenadas: hasGeo
      ? "0.01 grau (~1,1 km) — localização aproximada sem dados pessoais"
      : null,
    alerta_emergencia: alertaEmergencia,
    resumo,
    citacoes: cloneCitations(),
    canais_emergencia:
      Object.hasOwn(paramsBundle, "canais_emergencia") &&
      Array.isArray(paramsBundle.canais_emergencia)
        ? paramsBundle.canais_emergencia
        : [],
    aviso_legal:
      Object.hasOwn(paramsBundle, "aviso_legal") && typeof paramsBundle.aviso_legal === "string"
        ? paramsBundle.aviso_legal
        : "",
  };
}
