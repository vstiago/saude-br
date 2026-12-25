// @ts-check
/**
 * Núcleo compartilhado JS do saude-br (camada fina sobre `web/vendor/ecobr/`):
 * - Normalização textual exata (`foldText` em paridade com Python `_fold`)
 * - Aritmética decimal exata BigInt delegada a `decimal-math.js`
 * - Guardrails Zero-PII delegados a `pii-guard.js` + extensões clínicas de saúde
 * - Resolução de parâmetros normativos versionados
 * - SHA-256 e descompressão gzip (Web Crypto / DecompressionStream)
 */

import {
  divHalfUpBigInt,
  formatBrlFromCents as ecobrFormatBrlFromCents,
  fromCents as ecobrFromCents,
  mulDecimalHalfUp,
  parseDecimalParts,
  toCents as ecobrToCents,
} from "../vendor/ecobr/decimal-math.js";
import {
  FORBIDDEN_PII_KEYS as ECO_FORBIDDEN_PII_KEYS,
  containsPiiInInput as ecobrContainsPiiInInput,
} from "../vendor/ecobr/pii-guard.js";

/** @typedef {string | number | bigint | null | undefined} DecimalInput */
/** @typedef {{ meta: { effective_from: string }, [key: string]: unknown }} SaudeParamsVersionLike */
/** @typedef {{ default_competencia?: string, parametros: Record<string, SaudeParamsVersionLike> }} SaudeParamsBundleLike */
/**
 * @typedef {object} MonitoramentoVigente
 * @property {string} norma
 * @property {string} status
 * @property {string} vigencia_inicio
 * @property {string} resumo
 */
/**
 * @typedef {object} MonitoramentoItem
 * @property {string} norma
 * @property {string} status
 * @property {string} resumo
 * @property {string | null} data_ato
 * @property {string | null} publicacao_dou
 * @property {string | null} periodo_contribuicoes
 */
/** @typedef {"cp_anvisa_1439_2026" | "portaria_gm_ms_11685_2026" | "pl_5875_2013" | "pl_1936_2024"} MonitoramentoNormativoKey */
/** @typedef {{ rn_ans_659_2025: MonitoramentoVigente } & Record<string, MonitoramentoVigente | MonitoramentoItem>} MonitoramentoNormativoMap */

const HEALTH_EXTRA_PII_KEYS = Object.freeze(["cro", "coren", "nome_paciente"]);
export const ALLOWED_NON_PII_KEYS = Object.freeze(["cpf_regular"]);
const ALLOWED_NON_PII_KEY_SET = new Set(ALLOWED_NON_PII_KEYS);

export const FORBIDDEN_PII_KEYS = new Set([...ECO_FORBIDDEN_PII_KEYS, ...HEALTH_EXTRA_PII_KEYS]);

// Padrões adicionais além dos cobertos por `vendor/ecobr/pii-guard.js`.
/** @type {ReadonlyArray<readonly [string, RegExp]>} */
const HEALTH_EXTRA_PATTERNS = Object.freeze([
  ["CNS (15 dígitos)", /\b\d{3}\s?\d{4}\s?\d{4}\s?\d{4}\b/],
  ["telefone/celular", /\b(?:\+?55\s?)?\(?\d{2}\)?[-\s]{0,3}9?\d{4}[-\s]?\d{4}\b/],
  ["código CID", /\bCID[-_\s]?(?:10|11)?\s*:?\s*[A-Z]\d{2}(?:\.\d{1,2})?\b/i],
]);

const FORBIDDEN_KEY_PREFIX_RE = /^(?:cpf_|cns_|cid_|rg_|prontuario_|carteirinha_)/;

export { divHalfUpBigInt, mulDecimalHalfUp, parseDecimalParts };

/**
 * @param {unknown} value
 * @returns {string}
 */
export function foldText(value) {
  return String(value ?? "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toUpperCase()
    .trim()
    .replace(/\s+/g, " ");
}

/**
 * @param {unknown} rawKey
 * @returns {boolean}
 */
function isForbiddenKey(rawKey) {
  const norm = String(rawKey).trim().toLowerCase().replace(/[-\s.]+/g, "_");
  if (ALLOWED_NON_PII_KEY_SET.has(norm)) return false;
  const collapsed = norm.replaceAll("_", "");
  return (
    FORBIDDEN_PII_KEYS.has(norm) ||
    FORBIDDEN_PII_KEYS.has(collapsed) ||
    FORBIDDEN_KEY_PREFIX_RE.test(norm)
  );
}

/**
 * @param {unknown} payload
 * @param {string} [path]
 * @param {Set<object>} [seen]
 * @returns {void}
 */
function scanHealthExtras(payload, path = "entrada", seen = new Set()) {
  if (typeof payload === "string") {
    for (const [label, re] of HEALTH_EXTRA_PATTERNS) {
      if (re.test(payload)) {
        throw new Error(
          `Possível dado pessoal (${label}) detectado no campo '${path}' e rejeitado pela política Zero-PII.`,
        );
      }
    }
    return;
  }
  if (!payload || typeof payload !== "object") return;
  if (seen.has(payload)) return;
  seen.add(payload);

  if (Array.isArray(payload)) {
    for (let i = 0; i < payload.length; i += 1) {
      scanHealthExtras(payload[i], `${path}[${i}]`, seen);
    }
    return;
  }
  if (payload instanceof Set) {
    let idx = 0;
    for (const item of payload) {
      assertZeroPii(item, `${path}[${idx}]`, seen);
      idx += 1;
    }
    return;
  }
  if (payload instanceof Map) {
    for (const [k, v] of payload.entries()) {
      if (typeof k === "string" && isForbiddenKey(k)) {
        throw new Error(`Campo de dado pessoal (PII) rejeitado pela política Zero-PII: '${k}'.`);
      }
      assertZeroPii(k, `${path}.<key>`, seen);
      assertZeroPii(v, `${path}.${String(k)}`, seen);
    }
    return;
  }
  for (const [k, v] of Object.entries(payload)) {
    if (isForbiddenKey(k)) {
      throw new Error(`Campo de dado pessoal (PII) rejeitado pela política Zero-PII: '${k}'.`);
    }
    scanHealthExtras(v, `${path}.${k}`, seen);
  }
}

/**
 * @param {unknown} payload
 * @param {string} [path]
 * @param {Set<object>} [seen]
 * @returns {void}
 */
export function assertZeroPii(payload, path = "entrada", seen = new Set()) {
  // Delega detecção padrão (CPF/CNPJ/CEP/e-mail/RG/NIS/etc.) ao `pii-guard.js` do ecobr-kit.
  const coreReason = ecobrContainsPiiInInput(payload, new Set(), {
    extraForbiddenKeys: HEALTH_EXTRA_PII_KEYS,
    allowedKeys: ALLOWED_NON_PII_KEYS,
    rejectEmptyForbiddenKeys: true,
  });
  if (coreReason) {
    throw new Error(`${coreReason} (campo '${path}', política Zero-PII).`);
  }
  // Complementa com normalização de separadores, prefixos, Set/Map e 3 padrões clínicos extras.
  scanHealthExtras(payload, path, seen);
}

/**
 * @param {DecimalInput | boolean} value
 * @returns {bigint}
 */
export function toCents(value) {
  if (typeof value === "boolean") {
    throw new Error("Valor booleano não é aceito como quantia monetária.");
  }
  if (value === null || value === undefined || String(value).trim() === "") {
    throw new Error(`Valor decimal inválido: '${value}'.`);
  }
  if (typeof value === "number" && (!Number.isFinite(value) || !Number.isInteger(value))) {
    throw new Error("Valor float/não finito não é aceito como quantia monetária; use string.");
  }
  return ecobrToCents(value);
}

/**
 * @param {bigint | number | string | boolean} cents
 * @returns {string}
 */
export function fromCents(cents) {
  if (typeof cents === "boolean") {
    throw new Error("Valor booleano não é aceito como centavos.");
  }
  return ecobrFromCents(BigInt(cents));
}

/**
 * @param {bigint | number | string | boolean} cents
 * @returns {string}
 */
export function formatBrlFromCents(cents) {
  if (typeof cents === "boolean") {
    throw new Error("Valor booleano não é aceito como centavos.");
  }
  // Normaliza "R$ -1,86" (ecobr-kit) para "-R$ 1,86" (paridade exata com Python `format_brl`).
  return ecobrFormatBrlFromCents(BigInt(cents)).replace(/^R\$ -/, "-R$ ");
}

/**
 * @param {bigint | number | string} baseCents
 * @param {DecimalInput} rawDecimal
 * @returns {bigint}
 */
export function mulCentsByDecimalToCents(baseCents, rawDecimal) {
  return mulDecimalHalfUp(fromCents(baseCents), rawDecimal, 2);
}

/**
 * @param {string} isoDate
 * @param {number} deltaDays
 * @returns {string}
 */
export function addDaysIso(isoDate, deltaDays) {
  const s = String(isoDate ?? "").trim();
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (!match) {
    throw new Error(`Data ISO inválida: '${isoDate}'. Use AAAA-MM-DD.`);
  }
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  const check = new Date(Date.UTC(y, m - 1, d));
  if (
    check.getUTCFullYear() !== y ||
    check.getUTCMonth() + 1 !== m ||
    check.getUTCDate() !== d
  ) {
    throw new Error(`Data inexistente no calendário: '${isoDate}'.`);
  }
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays));
  const yy = String(dt.getUTCFullYear()).padStart(4, "0");
  const mm = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(dt.getUTCDate()).padStart(2, "0");
  return `${yy}-${mm}-${dd}`;
}

/**
 * @param {unknown} raw
 * @returns {string}
 */
export function parseBrDateToIso(raw) {
  const s = String(raw ?? "").trim();
  if (!s) return "";
  let y;
  let m;
  let d;
  const brMatch = /^(\d{2})([/-])(\d{2})\2(\d{4})$/.exec(s);
  const isoMatch = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (brMatch) {
    d = Number(brMatch[1]);
    m = Number(brMatch[3]);
    y = Number(brMatch[4]);
  } else if (isoMatch) {
    y = Number(isoMatch[1]);
    m = Number(isoMatch[2]);
    d = Number(isoMatch[3]);
  } else {
    throw new Error("Data inválida. Use dd/mm/aaaa (ex.: 15/10/2026).");
  }
  const check = new Date(Date.UTC(y, m - 1, d));
  if (
    check.getUTCFullYear() !== y ||
    check.getUTCMonth() + 1 !== m ||
    check.getUTCDate() !== d
  ) {
    throw new Error("Data inválida. Use dd/mm/aaaa (ex.: 15/10/2026).");
  }
  return `${String(y).padStart(4, "0")}-${String(m).padStart(2, "0")}-${String(d).padStart(2, "0")}`;
}

/**
 * @param {unknown} isoDate
 * @returns {string}
 */
export function formatIsoToBrDate(isoDate) {
  const s = String(isoDate ?? "").trim();
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s);
  if (!match) return s;
  return `${match[3]}/${match[2]}/${match[1]}`;
}

/**
 * @param {SaudeParamsBundleLike | null | undefined} paramsBundle
 * @param {string | null} [competencia]
 * @param {string | null} [referenceDateIso]
 * @returns {{ params: SaudeParamsVersionLike, refDate: string }}
 */
export function resolveParams(paramsBundle, competencia = null, referenceDateIso = null) {
  const map = paramsBundle?.parametros;
  if (!map || typeof map !== "object") {
    throw new Error("Pacote de parâmetros normativos inválido.");
  }
  const versions = Object.keys(map).sort();
  if (competencia && map[competencia]) {
    return {
      params: map[competencia],
      refDate: referenceDateIso || map[competencia].meta.effective_from,
    };
  }
  if (referenceDateIso) {
    let selected = null;
    for (const ver of versions) {
      const candidate = map[ver];
      if (candidate.meta.effective_from <= referenceDateIso) {
        selected = candidate;
      }
    }
    const chosen = selected || map[versions[0]];
    return { params: chosen, refDate: referenceDateIso };
  }
  const def = paramsBundle.default_competencia || versions[0];
  return { params: map[def], refDate: map[def].meta.effective_from };
}

/** @type {Readonly<Record<string, string>>} */
const MONITORAMENTO_EXPECTED_STATUS = Object.freeze({
  rn_ans_659_2025: "vigente",
  cp_anvisa_1439_2026: "consulta_publica_nao_vigente",
  portaria_gm_ms_11685_2026: "em_transicao",
  pl_5875_2013: "projeto_de_lei_em_tramitacao",
  pl_1936_2024: "projeto_de_lei_em_tramitacao",
});
const MONITORAMENTO_SECTION_KEYS = new Set(Object.keys(MONITORAMENTO_EXPECTED_STATUS));
const MONITORAMENTO_VIGENTE_KEYS = new Set(["norma", "status", "vigencia_inicio", "resumo"]);
const MONITORAMENTO_ITEM_REQUIRED_KEYS = Object.freeze(["norma", "status", "resumo"]);
const MONITORAMENTO_ITEM_OPTIONAL_KEYS = Object.freeze([
  "data_ato",
  "publicacao_dou",
  "periodo_contribuicoes",
]);
const MONITORAMENTO_ITEM_ALLOWED_KEYS = new Set([
  ...MONITORAMENTO_ITEM_REQUIRED_KEYS,
  ...MONITORAMENTO_ITEM_OPTIONAL_KEYS,
]);
const MONITORAMENTO_STRICT_ISO_DATE_RE = /^(\d{4})-(\d{2})-(\d{2})$/;

/**
 * @param {unknown} value
 * @returns {value is Record<string, unknown>}
 */
function isStrictPlainObjMon(value) {
  if (value === null || typeof value !== "object" || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

/**
 * @param {Record<string, unknown>} obj
 * @param {string} label
 * @returns {void}
 */
function assertNoSymbolsMon(obj, label) {
  for (const key of Reflect.ownKeys(obj)) {
    if (typeof key === "symbol") {
      throw new TypeError(`Chave Symbol não permitida em '${label}'.`);
    }
  }
}

/**
 * @param {Record<string, unknown>} obj
 * @param {ReadonlySet<string>} allowedSet
 * @param {readonly string[]} requiredKeys
 * @param {string} label
 * @returns {void}
 */
function assertExactKeysMon(obj, allowedSet, requiredKeys, label) {
  assertNoSymbolsMon(obj, label);
  const ownKeys = Object.keys(obj);
  for (const k of ownKeys) {
    if (!allowedSet.has(k)) {
      throw new TypeError(`Chave desconhecida '${k}' em '${label}'.`);
    }
  }
  for (const req of requiredKeys) {
    if (!Object.hasOwn(obj, req)) {
      throw new TypeError(`Chave obrigatória '${req}' ausente em '${label}'.`);
    }
  }
}

/**
 * @param {Record<string, unknown>} obj
 * @param {string} key
 * @param {string} label
 * @returns {string}
 */
function parseNonBlankStrMon(obj, key, label) {
  const val = obj[key];
  if (!Object.hasOwn(obj, key) || typeof val !== "string" || !val.trim()) {
    throw new TypeError(`Campo '${label}.${key}' deve ser string não vazia.`);
  }
  return val;
}

/**
 * @param {Record<string, unknown>} obj
 * @param {string} key
 * @param {string} label
 * @returns {string | null}
 */
function parseOptionalNonBlankStrMon(obj, key, label) {
  const val = obj[key];
  if (!Object.hasOwn(obj, key) || val === null) return null;
  if (typeof val !== "string" || !val.trim()) {
    throw new TypeError(`Campo opcional '${label}.${key}' deve ser null ou string não vazia.`);
  }
  return val;
}

/**
 * @param {unknown} value
 * @param {string} label
 * @returns {string}
 */
function parseStrictIsoDateMon(value, label) {
  if (typeof value !== "string") {
    throw new TypeError(`Campo '${label}' deve ser string ISO AAAA-MM-DD.`);
  }
  const match = MONITORAMENTO_STRICT_ISO_DATE_RE.exec(value);
  if (!match) {
    throw new RangeError(`Campo '${label}' deve seguir formato ISO estrito AAAA-MM-DD.`);
  }
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  const dt = new Date(Date.UTC(y, m - 1, d));
  if (dt.getUTCFullYear() !== y || dt.getUTCMonth() + 1 !== m || dt.getUTCDate() !== d) {
    throw new RangeError(`Data inexistente no calendário em '${label}': '${value}'.`);
  }
  return value;
}

/**
 * @param {unknown} params
 * @returns {MonitoramentoNormativoMap}
 */
export function validateMonitoramentoNormativo(params) {
  if (!isStrictPlainObjMon(params)) {
    throw new TypeError("Parâmetros inválidos: esperado objeto simples.");
  }
  if (!Object.hasOwn(params, "monitoramento_normativo")) {
    throw new TypeError("Seção 'monitoramento_normativo' ausente.");
  }
  const mn = params.monitoramento_normativo;
  if (!isStrictPlainObjMon(mn)) {
    throw new TypeError("Seção 'monitoramento_normativo' deve ser objeto simples.");
  }
  assertExactKeysMon(
    mn,
    MONITORAMENTO_SECTION_KEYS,
    Object.keys(MONITORAMENTO_EXPECTED_STATUS),
    "monitoramento_normativo",
  );

  // rn_ans_659_2025 (norma vigente com vigencia_inicio ISO real)
  const rn = mn.rn_ans_659_2025;
  if (!isStrictPlainObjMon(rn)) {
    throw new TypeError("'monitoramento_normativo.rn_ans_659_2025' deve ser objeto simples.");
  }
  assertExactKeysMon(
    rn,
    MONITORAMENTO_VIGENTE_KEYS,
    Array.from(MONITORAMENTO_VIGENTE_KEYS),
    "monitoramento_normativo.rn_ans_659_2025",
  );
  const rnNorma = parseNonBlankStrMon(rn, "norma", "monitoramento_normativo.rn_ans_659_2025");
  const rnStatus = parseNonBlankStrMon(rn, "status", "monitoramento_normativo.rn_ans_659_2025");
  if (rnStatus !== MONITORAMENTO_EXPECTED_STATUS.rn_ans_659_2025) {
    throw new RangeError(
      `Status inválido para 'rn_ans_659_2025': esperado '${MONITORAMENTO_EXPECTED_STATUS.rn_ans_659_2025}', recebido '${rnStatus}'.`,
    );
  }
  const rnVigencia = parseStrictIsoDateMon(
    rn.vigencia_inicio,
    "monitoramento_normativo.rn_ans_659_2025.vigencia_inicio",
  );
  const rnResumo = parseNonBlankStrMon(rn, "resumo", "monitoramento_normativo.rn_ans_659_2025");

  /** @type {MonitoramentoNormativoMap} */
  const out = {
    rn_ans_659_2025: {
      norma: rnNorma,
      status: rnStatus,
      vigencia_inicio: rnVigencia,
      resumo: rnResumo,
    },
  };

  for (const key of Object.keys(MONITORAMENTO_EXPECTED_STATUS)) {
    if (key === "rn_ans_659_2025") continue;
    const lbl = `monitoramento_normativo.${key}`;
    const item = mn[key];
    if (!isStrictPlainObjMon(item)) {
      throw new TypeError(`'${lbl}' deve ser objeto simples.`);
    }
    assertExactKeysMon(item, MONITORAMENTO_ITEM_ALLOWED_KEYS, MONITORAMENTO_ITEM_REQUIRED_KEYS, lbl);
    const norma = parseNonBlankStrMon(item, "norma", lbl);
    const status = parseNonBlankStrMon(item, "status", lbl);
    const expectedStatus = MONITORAMENTO_EXPECTED_STATUS[key];
    if (status !== expectedStatus) {
      throw new RangeError(
        `Status inválido para '${key}': esperado '${expectedStatus}', recebido '${status}'.`,
      );
    }
    const resumo = parseNonBlankStrMon(item, "resumo", lbl);
    const dataAto = parseOptionalNonBlankStrMon(item, "data_ato", lbl);
    const pubDou = parseOptionalNonBlankStrMon(item, "publicacao_dou", lbl);
    const periodo = parseOptionalNonBlankStrMon(item, "periodo_contribuicoes", lbl);
    out[key] = {
      norma,
      status,
      resumo,
      data_ato: dataAto,
      publicacao_dou: pubDou,
      periodo_contribuicoes: periodo,
    };
  }
  return out;
}

/**
 * @param {unknown} params
 * @returns {string}
 */
export function formatNotaFiscalizacaoAns(params) {
  const mn = validateMonitoramentoNormativo(params);
  const rn = mn.rn_ans_659_2025;
  return `${rn.norma}: ${rn.resumo}`;
}

/**
 * @param {unknown} params
 * @param {MonitoramentoNormativoKey | string} key
 * @returns {string}
 */
export function formatNotaMonitoramento(params, key) {
  if (typeof key !== "string" || key === "rn_ans_659_2025" || !Object.hasOwn(MONITORAMENTO_EXPECTED_STATUS, key)) {
    throw new TypeError(`Chave de monitoramento não vigente inválida: '${String(key)}'.`);
  }
  const mn = validateMonitoramentoNormativo(params);
  const item = mn[key];
  return `[${item.status}] ${item.norma} — ${item.resumo}`;
}

/**
 * @param {BufferSource} uint8Bytes
 * @returns {Promise<string>}
 */
export async function computeSha256Hex(uint8Bytes) {
  if (globalThis.crypto?.subtle) {
    const digest = await globalThis.crypto.subtle.digest(
      "SHA-256",
      /** @type {BufferSource} */ (uint8Bytes),
    );
    return Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
  }
  throw new Error("Web Crypto SubtleCrypto indisponível para verificação SHA-256.");
}

/**
 * @param {Uint8Array} uint8Bytes
 * @returns {Promise<unknown>}
 */
export async function decompressGzipJson(uint8Bytes) {
  if (typeof DecompressionStream === "undefined") {
    throw new Error("DecompressionStream indisponível neste ambiente.");
  }
  const ds = new DecompressionStream("gzip");
  const writer = ds.writable.getWriter();
  const abPromise = new Response(ds.readable).arrayBuffer();
  await writer.write(uint8Bytes);
  await writer.close();
  const ab = await abPromise;
  return JSON.parse(new TextDecoder("utf-8").decode(ab));
}

const DATA_URL_CTRL_CHAR_RE = /[\u0000-\u001f\u007f-\u009f\u200b\ufeff]/;
const DATA_URL_SCHEME_RE = /^[A-Za-z][A-Za-z0-9+.-]*:/;
const DATA_URL_PARENT_SEG_RE = /(?:^|\/)\.\.(?:\/|$)/;
const DATA_URL_DOT_SEG_RE = /(?:^|\/)\.\.?(?:\/|$)/;

/**
 * Decodifica percent-encoding iterativamente com limite fixo de passadas,
 * falhando fechado em sequências inválidas ou aninhamento excessivo.
 * @param {string} raw
 * @param {string} [label]
 * @param {number} [maxPasses]
 * @returns {string}
 */
export function decodeUrlIteratively(raw, label = "baseUrl", maxPasses = 5) {
  let current = raw;
  for (let pass = 0; pass < maxPasses; pass += 1) {
    let next;
    try {
      next = decodeURIComponent(current);
    } catch {
      throw new Error(`'${label}' contém codificação percentual inválida: '${raw}'.`);
    }
    if (next === current) {
      return current;
    }
    current = next;
  }
  throw new Error(`'${label}' contém codificação percentual aninhada excessiva.`);
}

/**
 * Valida `baseUrl` para datasets offline (HTTPS, HTTP de mesma origem ou caminho relativo seguro).
 * Bloqueia HTTP cross-origin (ou sem origem), protocol-relative (`//`), traversal (`.`/`..`),
 * esquemas inseguros, backslashes, credenciais embutidas, query/fragment, caracteres de controle e
 * variantes percent-encoded (inclusive duplamente codificadas).
 * @param {string} rawUrl
 * @param {{ trailingSlash?: boolean }} [options]
 * @returns {string}
 */
export function validateSafeDataBaseUrl(rawUrl, { trailingSlash = false } = {}) {
  if (typeof rawUrl !== "string" || rawUrl.trim() === "") {
    throw new TypeError("'baseUrl' deve ser string não vazia.");
  }
  if (DATA_URL_CTRL_CHAR_RE.test(rawUrl)) {
    throw new Error("'baseUrl' não pode conter caracteres de controle.");
  }
  const trimmed = rawUrl.trim();
  if (trimmed !== rawUrl) {
    throw new Error("'baseUrl' não pode conter espaços nas extremidades.");
  }
  if (trimmed.includes("\\")) {
    throw new Error("'baseUrl' não pode conter barra invertida ('\\').");
  }
  if (trimmed.includes("?") || trimmed.includes("#")) {
    throw new Error("'baseUrl' não pode conter query string ('?') ou fragmento ('#').");
  }
  const decoded = decodeUrlIteratively(trimmed, "baseUrl");
  if (
    decoded.includes("\\") ||
    decoded.includes("?") ||
    decoded.includes("#") ||
    DATA_URL_CTRL_CHAR_RE.test(decoded) ||
    decoded !== decoded.trim()
  ) {
    throw new Error("'baseUrl' contém sequência de caminho insegura.");
  }

  if (DATA_URL_SCHEME_RE.test(trimmed) || DATA_URL_SCHEME_RE.test(decoded)) {
    const lowerTrimmed = trimmed.toLowerCase();
    const isHttps = lowerTrimmed.startsWith("https://");
    const isHttp = lowerTrimmed.startsWith("http://");
    if (!isHttps && !isHttp) {
      throw new Error(
        `'baseUrl' deve usar HTTPS, HTTP de mesma origem ou caminho relativo seguro (recebido: '${trimmed}').`,
      );
    }
    const schemeLen = isHttps ? "https://".length : "http://".length;
    const rawAuthority = trimmed.slice(schemeLen).split(/[/?#]/, 1)[0];
    if (!rawAuthority || rawAuthority.includes("@")) {
      throw new Error("'baseUrl' não pode conter credenciais embutidas.");
    }
    const decodedAuthority = decodeUrlIteratively(rawAuthority, "baseUrl");
    if (decodedAuthority.includes("@")) {
      throw new Error("'baseUrl' não pode conter credenciais embutidas.");
    }
    const rawPortMatch = /:(\d+)$/.exec(rawAuthority);
    const decodedPortMatch = /:(\d+)$/.exec(decodedAuthority);
    if (
      (rawPortMatch && rawPortMatch[1].startsWith("0")) ||
      (decodedPortMatch && decodedPortMatch[1].startsWith("0"))
    ) {
      throw new Error("'baseUrl' absoluta não pode conter porta com zero à esquerda.");
    }
    let parsed;
    try {
      parsed = new URL(trimmed);
    } catch {
      throw new Error(`'baseUrl' absoluta inválida: '${trimmed}'.`);
    }
    if (!parsed.hostname) {
      throw new Error(`'baseUrl' absoluta inválida (host ausente): '${trimmed}'.`);
    }
    if (isHttp) {
      const currentOrigin =
        typeof globalThis.location?.origin === "string" ? globalThis.location.origin : "";
      if (
        !currentOrigin ||
        currentOrigin === "null" ||
        parsed.protocol !== "http:" ||
        parsed.origin !== currentOrigin
      ) {
        throw new Error(
          `'baseUrl' HTTP só é permitida na mesma origem (use HTTPS para origens externas; recebido: '${trimmed}').`,
        );
      }
    } else if (parsed.protocol !== "https:") {
      throw new Error(`'baseUrl' HTTPS inválida: '${trimmed}'.`);
    }
    if (parsed.username || parsed.password) {
      throw new Error("'baseUrl' não pode conter credenciais embutidas.");
    }
    const rawPathPart = trimmed.slice(schemeLen).split("/").slice(1).join("/");
    const decodedPathPart = decodeUrlIteratively(rawPathPart, "baseUrl");
    if (
      DATA_URL_DOT_SEG_RE.test(rawPathPart) ||
      DATA_URL_DOT_SEG_RE.test(parsed.pathname) ||
      DATA_URL_DOT_SEG_RE.test(decodedPathPart)
    ) {
      throw new Error("'baseUrl' não pode conter segmento '.' ou '..'.");
    }
  } else {
    if (trimmed.startsWith("//") || decoded.startsWith("//")) {
      throw new Error("'baseUrl' protocol-relative não é permitido; use HTTPS ou caminho relativo.");
    }
    if (DATA_URL_PARENT_SEG_RE.test(trimmed) || DATA_URL_PARENT_SEG_RE.test(decoded)) {
      throw new Error("'baseUrl' relativa não pode conter segmento '..'.");
    }
    // Permite apenas um prefixo literal "./" no início; demais segmentos "." (ou "%2e") são rejeitados.
    const rawRest = trimmed.startsWith("./") ? trimmed.slice(2) : trimmed;
    const decodedRest = decodeUrlIteratively(rawRest, "baseUrl");
    if (DATA_URL_DOT_SEG_RE.test(rawRest) || DATA_URL_DOT_SEG_RE.test(decodedRest)) {
      throw new Error("'baseUrl' relativa não pode conter segmento '.' ou '..'.");
    }
  }
  const normalized = trimmed.replace(/\/+$/, "");
  if (normalized === "" || normalized === ".") {
    throw new Error(`'baseUrl' relativa degenerada não é permitida: '${rawUrl}'.`);
  }
  return trailingSlash ? `${normalized}/` : normalized;
}

