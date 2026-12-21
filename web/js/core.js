/**
 * Núcleo compartilhado JS do saude-br:
 * - Normalização textual ASCII (`foldText`)
 * - Aritmética monetária exata com BigInt em centavos (zero float)
 * - Guardrails Zero-PII (LGPD by design)
 * - Resolução de parâmetros normativos versionados
 * - SHA-256 e descompressão gzip (Browser Web Crypto/DecompressionStream + Node fallback)
 */

export const FORBIDDEN_PII_KEYS = new Set([
  "cpf",
  "cns",
  "cartao_sus",
  "numero_cns",
  "numero_carteirinha",
  "carteirinha",
  "prontuario",
  "cid",
  "cid10",
  "cid11",
  "numero_receita",
  "numero_lme",
  "crm",
  "cro",
  "coren",
  "nome",
  "nome_completo",
  "nome_paciente",
  "name",
  "full_name",
  "primeiro_nome",
  "sobrenome",
  "mae",
  "nome_mae",
  "pai",
  "nome_pai",
  "rg",
  "nis",
  "pis",
  "pasep",
  "nit",
  "telefone",
  "celular",
  "phone",
  "email",
  "endereco",
  "address",
  "logradouro",
  "cep",
  "data_nascimento",
  "birth_date",
  "numero_protocolo",
  "numero_contrato",
  "laudo_numero",
  "senha",
  "token",
]);

const PII_PATTERNS = [
  ["CPF formatado", /\b\d{3}\.\d{3}\.\d{3}-\d{2}\b/],
  ["CNS (15 dígitos)", /\b\d{3}\s?\d{4}\s?\d{4}\s?\d{4}\b/],
  ["CPF numérico (11 dígitos)", /\b\d{11}\b/],
  ["NIS/PIS formatado", /\b\d{3}\.\d{5}\.\d{2}-\d\b/],
  ["RG formatado", /\b\d{1,2}\.\d{3}\.\d{3}-[\dxX]\b/],
  ["e-mail", /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/],
  ["telefone/celular", /\b(?:\+?55\s?)?\(?\d{2}\)?\s?9?\d{4}[-\s]?\d{4}\b/],
  ["código CID", /\bCID[-_\s]?(?:10|11)?\s*:?\s*[A-Z]\d{2}(?:\.\d{1,2})?\b/i],
];

export function foldText(value) {
  return String(value ?? "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toUpperCase()
    .trim()
    .replace(/\s+/g, " ");
}

export function assertZeroPii(payload, path = "entrada", seen = new Set()) {
  if (typeof payload === "string") {
    for (const [label, re] of PII_PATTERNS) {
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
      assertZeroPii(payload[i], `${path}[${i}]`, seen);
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
      assertZeroPii(k, `${path}.<key>`, seen);
      assertZeroPii(v, `${path}.${String(k)}`, seen);
    }
    return;
  }
  for (const [k, v] of Object.entries(payload)) {
    const norm = String(k).trim().toLowerCase().replace(/[-\s.]+/g, "_");
    const collapsed = norm.replaceAll("_", "");
    if (
      FORBIDDEN_PII_KEYS.has(norm) ||
      FORBIDDEN_PII_KEYS.has(collapsed) ||
      /^(cpf_|cns_|cid_|rg_|prontuario_|carteirinha_)/.test(norm)
    ) {
      throw new Error(
        `Campo de dado pessoal (PII) rejeitado pela política Zero-PII: '${k}'.`,
      );
    }
    assertZeroPii(v, `${path}.${k}`, seen);
  }
}

export function divHalfUpBigInt(numerator, denominator) {
  if (denominator <= 0n) {
    throw new Error("Divisor deve ser positivo.");
  }
  if (numerator === 0n) return 0n;
  const negative = numerator < 0n;
  const absNum = negative ? -numerator : numerator;
  const q = absNum / denominator;
  const r = absNum % denominator;
  const rounded = r * 2n >= denominator ? q + 1n : q;
  return negative ? -rounded : rounded;
}

export function parseDecimalParts(raw) {
  const text = String(raw).trim();
  const match = /^([+-]?)(\d+)(?:\.(\d+))?$/.exec(text);
  if (!match) {
    throw new Error(`Valor decimal inválido: '${raw}'`);
  }
  const sign = match[1] === "-" ? -1n : 1n;
  const whole = match[2];
  const frac = match[3] || "";
  return {
    intVal: sign * BigInt(whole + frac),
    scale: frac.length,
  };
}

export function toCents(value) {
  if (typeof value === "boolean") {
    throw new Error("Valor booleano não é aceito como quantia monetária.");
  }
  const text = String(value).trim();
  const { intVal, scale } = parseDecimalParts(text);
  if (scale <= 2) {
    return intVal * 10n ** BigInt(2 - scale);
  }
  return divHalfUpBigInt(intVal, 10n ** BigInt(scale - 2));
}

export function fromCents(cents) {
  const c = BigInt(cents);
  const neg = c < 0n;
  const abs = neg ? -c : c;
  const whole = abs / 100n;
  const frac = String(abs % 100n).padStart(2, "0");
  return `${neg ? "-" : ""}${whole}.${frac}`;
}

export function formatBrlFromCents(cents) {
  const c = BigInt(cents);
  const neg = c < 0n;
  const abs = neg ? -c : c;
  const wholeStr = String(abs / 100n).replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const fracStr = String(abs % 100n).padStart(2, "0");
  return `${neg ? "-" : ""}R$ ${wholeStr},${fracStr}`;
}

export function mulCentsByDecimalToCents(baseCents, rawDecimal) {
  const dec = parseDecimalParts(rawDecimal);
  const denom = 10n ** BigInt(dec.scale);
  return divHalfUpBigInt(BigInt(baseCents) * dec.intVal, denom);
}

export function addDaysIso(isoDate, deltaDays) {
  const [y, m, d] = isoDate.split("-").map((part) => Number(part));
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays));
  const yy = String(dt.getUTCFullYear()).padStart(4, "0");
  const mm = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(dt.getUTCDate()).padStart(2, "0");
  return `${yy}-${mm}-${dd}`;
}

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

export async function computeSha256Hex(uint8Bytes) {
  if (globalThis.crypto?.subtle) {
    const digest = await globalThis.crypto.subtle.digest("SHA-256", uint8Bytes);
    return Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, "0"))
      .join("");
  }
  throw new Error("Web Crypto SubtleCrypto indisponível para verificação SHA-256.");
}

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
