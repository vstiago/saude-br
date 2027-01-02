/**
 * Localizador offline da rede pública SUS (CNES/DataSUS) por UF, habilitações especializadas
 * e raio aproximado Zero-PII (0,01°).
 * Paridade com src/saude_br/cnes/engine.py e src/saude_br/cnes/models.py.
 */

import {
  assertZeroPii,
  computeSha256Hex,
  decompressGzipJson,
  foldText,
  validateSafeDataBaseUrl,
} from "./core.js";

const CNES_SHARD_CACHE = "saude-br-cnes-shards-v1";
const CNES_SAFE_FILENAME_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*$/;
const CNES_SHA256_RE = /^[0-9a-f]{64}$/;
const CNES_IBGE_RE = /^\d{6,7}$/;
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
  12: "servico_habilitado",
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

// Hemocentro (tp_unidade == "69") é derivado do CNES base mesmo sem rlEstabSipac/rlEstabServClass.
const EXTERNAL_HABILITACOES_MASK =
  HABILITACAO_BIT_BY_NAME.cacon_unacon |
  HABILITACAO_BIT_BY_NAME.cer |
  HABILITACAO_BIT_BY_NAME.crie;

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
  "servico_habilitado",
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
      "Relação pública de UBS, UPA 24h, CAPS, CEO, Farmácia SUS, Policlínicas, Hospitais, Hemocentros, clínicas especializadas e serviços habilitados.",
  }),
  Object.freeze({
    norma: "Lei nº 12.732/2012",
    dispositivo: "Atenção oncológica no SUS (CACON/UNACON — prazo de 60 dias para tratamento)",
    url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2012/lei/l12732.htm",
    resumo: "Prazo máximo de 60 dias após laudo para início do tratamento oncológico no SUS.",
  }),
  Object.freeze({
    norma: "Lei nº 13.896/2019",
    dispositivo: "Diagnóstico oncológico no SUS (prazo de 30 dias em suspeita de neoplasia)",
    url_oficial: "https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2019/lei/l13896.htm",
    resumo: "Altera a Lei nº 12.732/2012 para garantir exames diagnósticos em até 30 dias.",
  }),
  Object.freeze({
    norma: "PRC GM/MS nº 3/2017",
    dispositivo:
      "Rede de Cuidados à Pessoa com Deficiência (CER II-IV multiprofissional e habilitação distinta 2211 — Oficina Ortopédica)",
    url_oficial:
      "https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/s/saude-da-pessoa-com-deficiencia",
    resumo:
      "Reabilitação CER II-IV (2208-2210) e Oficina Ortopédica (2211) sob a flag `cer`; modalidades únicas (2201-2207) ficam fora deste escopo.",
  }),
  Object.freeze({
    norma: "Hemorrede Nacional / PRC GM/MS nº 5/2017",
    dispositivo: "Política Nacional de Sangue, Componentes e Hemoderivados",
    url_oficial: "https://www.gov.br/saude/pt-br/composicao/saes/dmac/hemorrede",
    resumo: "Organização dos hemocentros e serviços de hemoterapia/hematologia (tipo 69).",
  }),
  Object.freeze({
    norma: "PNI / Ministério da Saúde",
    dispositivo: "Centros de Referência para Imunobiológicos Especiais (CRIE)",
    url_oficial: "https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/c/crie",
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

function parseStrictCoordNumber(value, label, minVal, maxVal) {
  if (typeof value !== "number") {
    throw new TypeError(`'${label}' deve ser numérico (sem booleanos ou strings).`);
  }
  if (!Number.isFinite(value)) {
    throw new RangeError(`'${label}' deve ser número finito.`);
  }
  const normalized = value === 0 ? 0 : value;
  if (normalized < minVal || normalized > maxVal) {
    throw new RangeError(`'${label}' deve estar entre ${minVal} e ${maxVal}.`);
  }
  return normalized;
}

function parseStrictRowCoord(value, label) {
  if (value === null || value === undefined) return null;
  if (typeof value !== "number" || !Number.isFinite(value)) {
    throw new TypeError(`Coordenada '${label}' inválida no shard CNES.`);
  }
  return value === 0 ? 0 : value;
}

function parseStrictRowNonNegInt(value, label) {
  if (typeof value !== "number" || Object.is(value, -0) || !Number.isSafeInteger(value) || value < 0) {
    throw new RangeError(`Índice inválido de '${label}' no shard CNES.`);
  }
  return value;
}

function parseStrictHabilitacoesMask(raw) {
  return parseStrictSafeInt(raw, "habilitacoes_mask", 0, MAX_HABILITACOES_MASK);
}

/**
 * Arredondamento decimal exato para 2 casas usando ROUND_HALF_UP (away from zero),
 * em paridade com `Decimal(str(x)).quantize(Decimal("0.01"), ROUND_HALF_UP)` do Python.
 */
function roundHalfUp2Str(num) {
  if (num === 0) return "0.00";
  let raw = String(num);
  if (raw.includes("e") || raw.includes("E")) {
    raw = num.toFixed(20);
  }
  const neg = raw.startsWith("-");
  const unsigned = neg ? raw.slice(1) : raw;
  const [intPart = "0", fracPart = ""] = unsigned.split(".");
  const padded = `${fracPart}000`;
  let scaled = BigInt(`${intPart}${padded.slice(0, 2)}`);
  if (padded.charCodeAt(2) >= 53) {
    scaled += 1n;
  }
  if (scaled === 0n) return "0.00";
  const digits = scaled.toString().padStart(3, "0");
  const outInt = digits.slice(0, -2);
  const outFrac = digits.slice(-2);
  return `${neg ? "-" : ""}${outInt}.${outFrac}`;
}

function decodeHabilitacoes(mask) {
  const out = [];
  for (const [bit, label] of HABILITACAO_FLAG_ORDER) {
    if ((mask & bit) !== 0) out.push(label);
  }
  return out;
}

// Link de mapa: só dados PÚBLICOS do estabelecimento (coordenadas/endereço do CNES) entram na
// URL; a localização do usuário nunca é enviada (Zero-PII). Nenhuma requisição é feita aqui:
// o mapa só abre quando a pessoa clica. Paridade exata com `build_mapa_url` (engine.py).
export const MAPA_SEARCH_BASE_URL = "https://www.google.com/maps/search/?api=1&query=";
// Espaços explícitos (não `\s`/`trim()`) para paridade byte a byte com o Python.
const ADDR_WS_RE = /[ \t\n\r\f\v\u00a0]+/g;

function cleanAddrPart(value) {
  if (typeof value !== "string") return "";
  return value.replace(ADDR_WS_RE, " ").replace(/^ | $/g, "");
}

/** CEP no formato `00000-000`; vazio quando não há exatamente 8 dígitos (ou só zeros). */
export function formatarCepCnes(raw) {
  const digits = typeof raw === "string" ? raw.replace(/[^0-9]/g, "") : "";
  if (digits.length !== 8 || digits === "00000000") return "";
  return `${digits.slice(0, 5)}-${digits.slice(5)}`;
}

function municipioUf(municipio, uf) {
  const mun = cleanAddrPart(municipio);
  const ufC = cleanAddrPart(uf);
  if (mun && ufC) return `${mun} - ${ufC}`;
  return mun || ufC;
}

/**
 * Endereço legível: `logradouro, nº, bairro, município - UF, CEP 00000-000`.
 * Campos vazios são omitidos; sem logradouro, bairro, município e CEP devolve "".
 */
export function montarEnderecoCompleto(unidade) {
  const u = isStrictPlainObject(unidade) ? unidade : {};
  const logradouro = cleanAddrPart(u.endereco);
  const bairro = cleanAddrPart(u.bairro);
  const municipio = cleanAddrPart(u.municipio);
  const cep = formatarCepCnes(u.cep_unidade);
  if (!(logradouro || bairro || municipio || cep)) return "";
  return [logradouro, bairro, municipioUf(municipio, u.uf), cep ? `CEP ${cep}` : ""]
    .filter(Boolean)
    .join(", ");
}

function expandExponentNotation(text) {
  const m = /^(-?)(\d+)(?:\.(\d+))?e([+-]\d+)$/i.exec(text);
  if (!m) return text;
  const [, sign, intPart, fracPart = "", expRaw] = m;
  const digits = `${intPart}${fracPart}`;
  const point = intPart.length + Number(expRaw);
  if (point <= 0) return `${sign}0.${"0".repeat(-point)}${digits}`;
  if (point >= digits.length) return `${sign}${digits}${"0".repeat(point - digits.length)}`;
  return `${sign}${digits.slice(0, point)}.${digits.slice(point)}`;
}

/** Decimal mínimo de ida e volta sem expoente (igual a `repr` do Python, sem `e-07`). */
function formatCoordForUrl(value) {
  if (value === 0) return "0";
  let text = expandExponentNotation(String(value));
  if (text.includes(".")) text = text.replace(/0+$/, "").replace(/\.$/, "");
  return text;
}

/**
 * Link "Ver no mapa" (Google Maps Search API) da unidade.
 * - Com coordenadas: `query=<lat>,<lon>`.
 * - Sem coordenadas: `query=` com `nome, endereço, bairro, município - UF, CEP` (URL-encoded).
 * - Sem coordenadas e sem endereço (logradouro e CEP válido ausentes): `null`.
 */
export function buildMapaUrl(unidade) {
  const u = isStrictPlainObject(unidade) ? unidade : {};
  const lat = u.latitude;
  const lon = u.longitude;
  if (
    typeof lat === "number" &&
    typeof lon === "number" &&
    Number.isFinite(lat) &&
    Number.isFinite(lon)
  ) {
    return `${MAPA_SEARCH_BASE_URL}${formatCoordForUrl(lat)},${formatCoordForUrl(lon)}`;
  }
  const logradouro = cleanAddrPart(u.endereco);
  const cep = formatarCepCnes(u.cep_unidade);
  if (!logradouro && !cep) return null;
  const query = [
    cleanAddrPart(u.nome_fantasia),
    logradouro,
    cleanAddrPart(u.bairro),
    municipioUf(u.municipio, u.uf),
    cep,
  ]
    .filter(Boolean)
    .join(", ");
  return `${MAPA_SEARCH_BASE_URL}${encodeURIComponent(query)}`;
}

// 67 DDDs oficiais atribuídos pela ANATEL (Plano Nacional de Numeração).
const VALID_DDDS_ANATEL = new Set([
  "11", "12", "13", "14", "15", "16", "17", "18", "19",
  "21", "22", "24", "27", "28",
  "31", "32", "33", "34", "35", "37", "38",
  "41", "42", "43", "44", "45", "46", "47", "48", "49",
  "51", "53", "54", "55",
  "61", "62", "63", "64", "65", "66", "67", "68", "69",
  "71", "73", "74", "75", "77", "79",
  "81", "82", "83", "84", "85", "86", "87", "88", "89",
  "91", "92", "93", "94", "95", "96", "97", "98", "99",
]);

function isValidDdd(ddd) {
  return VALID_DDDS_ANATEL.has(ddd);
}

function isRepeatedDigits(digits) {
  return digits.length >= 4 && /^(\d)\1+$/.test(digits);
}

/**
 * Valida se a URL de mapa é exatamente `https://www.google.com/maps/search/?api=1&query=...`
 * sem caracteres de controle (crus ou percent-encoded), fragmentos ou parâmetros extras.
 */
export function sanitizeMapaUrl(raw) {
  if (typeof raw !== "string") return "";
  if (
    raw !== raw.trim() ||
    /[\x00-\x1f\x7f]/.test(raw) ||
    /%(?:0[0-9a-f]|1[0-9a-f]|7f)/i.test(raw) ||
    raw.includes("#") ||
    !raw.startsWith(MAPA_SEARCH_BASE_URL)
  ) {
    return "";
  }
  const afterQuery = raw.slice(MAPA_SEARCH_BASE_URL.length);
  if (!afterQuery || afterQuery.includes("&")) return "";
  try {
    const parsed = new URL(raw);
    if (
      parsed.protocol !== "https:" ||
      parsed.hostname !== "www.google.com" ||
      parsed.pathname !== "/maps/search/" ||
      parsed.username !== "" ||
      parsed.password !== "" ||
      parsed.port !== "" ||
      parsed.hash !== "" ||
      parsed.searchParams.get("api") !== "1" ||
      !parsed.searchParams.get("query")?.trim()
    ) {
      return "";
    }
    const keys = [...parsed.searchParams.keys()];
    if (keys.length !== 2 || !keys.includes("api") || !keys.includes("query")) return "";
  } catch {
    return "";
  }
  return raw;
}

/**
 * Normaliza o telefone do CNES SÓ para exibição (formatos variados, DDD ausente).
 * Devolve `{ texto, tel }`; `tel` (URI `tel:`) só existe quando o número é discável com DDD.
 * Valor não reconhecido volta como texto puro, sem `tel:`.
 */
export function formatTelefoneCnes(raw) {
  const texto = cleanAddrPart(typeof raw === "string" ? raw : "");
  if (!texto) return { texto: "", tel: null };
  // Rejeita prefixo `+` não-Brasil e `+55` combinado com números gratuitos/especiais (0800 etc.).
  if (texto.startsWith("+")) {
    if (!/^\+55(?:[\s().-]|$)/.test(texto)) return { texto, tel: null };
    const afterCc = texto.replace(/^\+55/, "").replace(/[^0-9]/g, "");
    if (/^0(?:800|300|500|900)/.test(afterCc)) return { texto, tel: null };
  }
  // Rejeita hífen pendente no início/fim, letras, separadores de ramal/múltiplos números
  // ("R 12", "/01", ",", ";", " - 01", "3322-3000-01") antes de extrair dígitos.
  // Permite apenas espaçamento real do CNES ao redor do hífen principal final ("\d{4,5} - \d{4}$").
  const textoForHyphenCheck = texto.replace(/(\d{4,5})\s+-\s+(\d{4})$/, "$1-$2");
  if (
    texto.startsWith("-") ||
    texto.endsWith("-") ||
    !/^\+?[0-9\s().-]+$/.test(texto) ||
    /\s+-|-\s+|--/.test(textoForHyphenCheck) ||
    /(?:^|[^\d])\d{4,5}\s*-\s*\d{4}\s*-+\s*\d{1,4}$/.test(textoForHyphenCheck)
  ) {
    return { texto, tel: null };
  }
  let d = texto.replace(/[^0-9]/g, "");
  if (isRepeatedDigits(d)) return { texto, tel: null };
  if (d.length === 11 && /^0(?:800|300|500|900)/.test(d)) {
    if (isRepeatedDigits(d.slice(4))) return { texto, tel: null };
    return { texto: `${d.slice(0, 4)} ${d.slice(4, 7)} ${d.slice(7)}`, tel: `tel:${d}` };
  }
  if ((d.length === 12 || d.length === 13 || d.length === 14) && d.startsWith("55")) {
    d = d.slice(2);
    if (/^0(?:800|300|500|900)/.test(d)) return { texto, tel: null };
  }
  if ((d.length === 11 || d.length === 12) && d.startsWith("0")) d = d.slice(1);
  if (d.length === 10 && isValidDdd(d.slice(0, 2)) && /^[2-8]/.test(d.slice(2))) {
    if (isRepeatedDigits(d.slice(2))) return { texto, tel: null };
    return {
      texto: `(${d.slice(0, 2)}) ${d.slice(2, 6)}-${d.slice(6)}`,
      tel: `tel:+55${d}`,
    };
  }
  if (d.length === 11 && isValidDdd(d.slice(0, 2)) && d[2] === "9") {
    if (isRepeatedDigits(d.slice(2)) || isRepeatedDigits(d.slice(3))) return { texto, tel: null };
    return {
      texto: `(${d.slice(0, 2)}) ${d.slice(2, 7)}-${d.slice(7)}`,
      tel: `tel:+55${d}`,
    };
  }
  if (d.length === 8 && /^[2-8]/.test(d)) {
    if (isRepeatedDigits(d)) return { texto, tel: null };
    return { texto: `${d.slice(0, 4)}-${d.slice(4)}`, tel: null };
  }
  if (d.length === 9 && d.startsWith("9")) {
    if (isRepeatedDigits(d) || isRepeatedDigits(d.slice(1))) return { texto, tel: null };
    return { texto: `${d.slice(0, 5)}-${d.slice(5)}`, tel: null };
  }
  return { texto, tel: null };
}

/** Linha de texto da unidade para "Copiar resumo" (endereço, telefone e link do mapa). */
export function formatCnesUnidadeResumo(unidade, { tipoLabel = "" } = {}) {
  const u = isStrictPlainObject(unidade) ? unidade : {};
  const nome = cleanAddrPart(u.nome_fantasia) || "Unidade sem nome";
  const tipo = cleanAddrPart(tipoLabel) || cleanAddrPart(u.descricao_tipo);
  // Campos já derivados pela engine têm precedência (inclusive `null`); só recalcula se ausentes.
  const endereco = Object.hasOwn(u, "endereco_completo")
    ? cleanAddrPart(u.endereco_completo)
    : montarEnderecoCompleto(u);
  const tel = formatTelefoneCnes(u.telefone_unidade).texto;
  const mapa = Object.hasOwn(u, "link_mapa")
    ? sanitizeMapaUrl(u.link_mapa)
    : sanitizeMapaUrl(buildMapaUrl(u));
  return [
    tipo ? `${nome} (${tipo})` : nome,
    endereco,
    tel ? `Tel.: ${tel}` : "",
    mapa ? `Mapa: ${mapa}` : "",
    cleanAddrPart(u.co_cnes) ? `CNES ${cleanAddrPart(u.co_cnes)}` : "",
  ]
    .filter(Boolean)
    .join(" — ");
}

function compareCodepoint(a, b) {
  return a < b ? -1 : a > b ? 1 : 0;
}

function validateCnesBaseUrl(rawUrl) {
  return validateSafeDataBaseUrl(rawUrl, { trailingSlash: false });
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
  if (
    typeof rawFname !== "string" ||
    !rawFname ||
    rawFname.includes("..") ||
    !CNES_SAFE_FILENAME_RE.test(rawFname)
  ) {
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
    if (typeof rawInput.codigo_ibge !== "string") {
      throw new TypeError("`codigo_ibge` deve ser string.");
    }
    const ibgeTrim = rawInput.codigo_ibge.trim();
    if (!CNES_IBGE_RE.test(ibgeTrim)) {
      throw new Error("`codigo_ibge` inválido: esperado string com 6 ou 7 dígitos.");
    }
    ibgePrefix = ibgeTrim.slice(0, 6);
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
    const munTrim = rawInput.municipio.trim();
    if (munTrim.length < 2 || munTrim.length > 80) {
      throw new RangeError("`municipio` deve ter entre 2 e 80 caracteres.");
    }
    munFilter = foldText(munTrim);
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
    const nomeTrim = rawInput.busca_nome.trim();
    if (nomeTrim.length < 2 || nomeTrim.length > 80) {
      throw new RangeError("`busca_nome` deve ter entre 2 e 80 caracteres.");
    }
    nomeFilter = foldText(nomeTrim);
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
    const latNum = parseStrictCoordNumber(rawInput.latitude, "latitude", -34.5, 6.0);
    const lonNum = parseStrictCoordNumber(rawInput.longitude, "longitude", -74.5, -32.0);
    const rLat = Number(roundHalfUp2Str(latNum));
    const rLon = Number(roundHalfUp2Str(lonNum));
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
  const rawShardUf = shardData && Object.hasOwn(shardData, "uf") ? shardData.uf : null;
  const uf =
    typeof rawShardUf === "string" && rawShardUf.trim()
      ? rawShardUf.trim().toUpperCase()
      : ufInput || "";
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
  const hasRows = rows.length > 0;
  let hasExternalHab = false;
  const out = [];

  for (const r of rows) {
    if (!Array.isArray(r) || r.length < 13) {
      throw new Error(
        `Linha de shard CNES inválida: esperado >= 13 elementos, recebido ${Array.isArray(r) ? r.length : typeof r}.`,
      );
    }
    const mask = r.length >= 14 ? parseStrictHabilitacoesMask(r[13]) : 0;
    if ((mask & EXTERNAL_HABILITACOES_MASK) !== 0) hasExternalHab = true;
    const catCode = parseStrictSafeInt(r[2], "categoria_code", 1, Number.MAX_SAFE_INTEGER);
    const tipoIdx = parseStrictRowNonNegInt(r[4], "tipo");
    const munIdx = parseStrictRowNonNegInt(r[6], "municipio");
    const bairroIdx = parseStrictRowNonNegInt(r[7], "bairro");
    const lat = parseStrictRowCoord(r[11], "latitude");
    const lon = parseStrictRowCoord(r[12], "longitude");

    if (reqBit !== 0 && (mask & reqBit) === 0) continue;

    const cat = Object.hasOwn(CODE_TO_CATEGORY, catCode) ? CODE_TO_CATEGORY[catCode] : "ubs";
    if (categoria !== "todas" && cat !== categoria) continue;
    const codigoIbge = String(r[5]);
    if (ibgePrefix && codigoIbge !== ibgePrefix) continue;
    const munName = munIdx < municipios.length ? municipios[munIdx] : "";
    if (munFilter && !foldText(munName).includes(munFilter)) continue;
    const nomeFantasia = String(r[1]);
    if (nomeFilter && !foldText(nomeFantasia).includes(nomeFilter)) continue;

    let distStr = null;
    if (hasGeo) {
      if (lat === null || lon === null) continue;
      const dist = haversineKm(qLat, qLon, lat, lon);
      if (dist > raioKm) continue;
      distStr = roundHalfUp2Str(dist);
    }

    const unidade = {
      co_cnes: String(r[0]),
      nome_fantasia: nomeFantasia,
      categoria: cat,
      tp_unidade: String(r[3]),
      descricao_tipo: tipoIdx < tipos.length ? tipos[tipoIdx] : "",
      uf,
      codigo_ibge: codigoIbge,
      municipio: munName,
      bairro: bairroIdx < bairros.length ? bairros[bairroIdx] : "",
      endereco: String(r[8]),
      cep_unidade: String(r[9]),
      telefone_unidade: String(r[10]),
      latitude: lat,
      longitude: lon,
      distancia_km: distStr,
      habilitacoes: decodeHabilitacoes(mask),
      endereco_completo: "",
      link_mapa: null,
    };
    unidade.endereco_completo = montarEnderecoCompleto(unidade);
    unidade.link_mapa = buildMapaUrl(unidade);
    out.push(unidade);
  }

  if (hasGeo) {
    out.sort((a, b) => {
      const da = a.distancia_km !== null ? Number(a.distancia_km) : 99999;
      const db = b.distancia_km !== null ? Number(b.distancia_km) : 99999;
      if (da !== db) return da - db;
      const byName = compareCodepoint(a.nome_fantasia, b.nome_fantasia);
      if (byName !== 0) return byName;
      return compareCodepoint(a.co_cnes, b.co_cnes);
    });
  } else {
    out.sort((a, b) => {
      const byMun = compareCodepoint(a.municipio, b.municipio);
      if (byMun !== 0) return byMun;
      const byName = compareCodepoint(a.nome_fantasia, b.nome_fantasia);
      if (byName !== 0) return byName;
      return compareCodepoint(a.co_cnes, b.co_cnes);
    });
  }

  const limited = out.slice(0, limite);
  const alertaEmergencia =
    categoria === "caps"
      ? "Em crise de saúde mental ou risco imediato, ligue CVV 188 (24h, gratuito e sigiloso) ou SAMU 192."
      : "Em emergência médica ou risco de vida, acione imediatamente o SAMU 192 ou Bombeiros 193.";

  const hasExplicitHabFlag =
    Boolean(shardData) &&
    Object.hasOwn(shardData, "has_habilitacoes") &&
    typeof shardData.has_habilitacoes === "boolean";
  const habilitacoesLayerMissing = hasExplicitHabFlag
    ? !shardData.has_habilitacoes
    : hasRows && !hasExternalHab;

  let resumo;
  if (out.length > 0) {
    resumo =
      habilitacao === "todas"
        ? `${out.length} unidade(s) SUS encontrada(s) (exibindo ${limited.length}, categoria '${categoria}').`
        : `${out.length} unidade(s) SUS encontrada(s) (exibindo ${limited.length}, categoria '${categoria}', habilitação '${habilitacao}').`;
  } else if (
    habilitacao !== "todas" &&
    (reqBit & EXTERNAL_HABILITACOES_MASK) !== 0 &&
    hasRows &&
    habilitacoesLayerMissing
  ) {
    resumo = `Nenhuma unidade SUS localizada com habilitação '${habilitacao}': este snapshot CNES não inclui a camada opcional de habilitações/serviços (rlEstabSipac / rlEstabServClass — CACON/UNACON, CER e CRIE; Hemocentros tipo 69 seguem disponíveis). Tente buscar com habilitação 'todas', 'hemocentro' ou filtrar por categoria/nome.`;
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
