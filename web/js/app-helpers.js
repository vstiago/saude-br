// @ts-check
/**
 * Helpers puros e testáveis diretamente em Node para a camada de UI do saude-br.
 * Sem acesso a DOM, rede ou armazenamento local.
 */

import { parseDecimalParts } from "./core.js";

/**
 * @typedef {object} CmedAuditAmounts
 * @property {number} precoNum
 * @property {number | null} tetoNum
 */

/**
 * @typedef {object} ScrubLegacyOptions
 * @property {((key: string) => boolean) | null} [isAllowedField]
 */

/**
 * @typedef {object} FormatCnesResumoOptions
 * @property {(text: string) => string} [formatPacienteText]
 * @property {(group: string, key: string) => string} [formatEnumLabel]
 */

export const LEGACY_REDIRECT_CLINICAL_FIELDS = Object.freeze(
  new Set([
    "ans-inad-internado",
    "ans-descred-internado",
    "pac-etapa",
    "pac-sedacao",
    "raps-publico",
    "raps-modalidade",
    "raps-horas",
    "raps-mp-comunicado",
    "lme-pcdt-slug",
  ]),
);

/** @type {ReadonlyArray<readonly [string, string]>} */
const NORMATIVE_NOTE_TAGS = Object.freeze([
  ["[projeto_de_lei_em_tramitacao]", "Projeto de lei em tramitação"],
  ["[em_transicao]", "Em transição"],
  ["[consulta_publica_nao_vigente]", "Consulta pública (não vigente)"],
]);

/**
 * Valida preço cobrado e teto manual opcional na auditoria CMED.
 * @param {string | number | null | undefined} precoParsed
 * @param {string | number | null | undefined} [tetoRaw]
 * @returns {CmedAuditAmounts}
 */
export function validateCmedAuditAmounts(precoParsed, tetoRaw = "") {
  if (!precoParsed) {
    throw new Error("Informe o preço cobrado (R$) para auditar.");
  }
  const precoNum = Number(precoParsed);
  if (!Number.isFinite(precoNum) || precoNum <= 0) {
    throw new Error("Preço cobrado deve ser maior que R$ 0,00.");
  }
  if (tetoRaw) {
    const tetoNum = Number(tetoRaw);
    if (!Number.isFinite(tetoNum) || tetoNum <= 0) {
      throw new Error("Teto CMED deve ser maior que R$ 0,00.");
    }
  }
  return { precoNum, tetoNum: tetoRaw ? Number(tetoRaw) : null };
}

/**
 * Remove campos clínicos/sensíveis e chaves não permitidas no redirecionamento de links legados.
 * @param {Record<string, unknown> | null | undefined} rawFields
 * @param {ScrubLegacyOptions} [options]
 * @returns {Record<string, unknown>}
 */
export function scrubLegacyRedirectFields(rawFields, { isAllowedField = null } = {}) {
  /** @type {Record<string, unknown>} */
  const safe = Object.create(null);
  if (!rawFields || typeof rawFields !== "object") return safe;
  for (const [k, v] of Object.entries(rawFields)) {
    if (LEGACY_REDIRECT_CLINICAL_FIELDS.has(k)) continue;
    if (typeof isAllowedField === "function" && !isAllowedField(k)) continue;
    safe[k] = v;
  }
  return safe;
}

/**
 * Formata o resumo textual do buscador CNES para linguagem cidadã sem jargão técnico.
 * @param {unknown} cnesResumo
 * @param {FormatCnesResumoOptions} [options]
 * @returns {string}
 */
export function formatCnesResumoUi(
  cnesResumo,
  { formatPacienteText = (s) => s, formatEnumLabel = (_group, key) => key } = {},
) {
  const raw = String(cnesResumo ?? "");
  if (raw.includes("rlEstab")) {
    return 'Nenhuma unidade SUS localizada com essa habilitação neste pacote local. Tente filtrar por "Todas as habilitações", "Hemocentro / Hemorrede" ou por categoria/nome.';
  }
  return formatPacienteText(
    raw
      .replace(/\bo shard da UF\b/gi, (m) => (m[0] === "O" ? "A base da UF" : "a base da UF"))
      .replace(/\bshard da UF\b/gi, "base da UF")
      .replace(/'(cacon_unacon|cer|hemocentro|crie)'/g, (_m, k) =>
        formatEnumLabel("cnes_habilitacao", k),
      )
      .replace(/categoria '([^']+)'/g, (_m, k) =>
        k === "todas"
          ? "todas as categorias"
          : `categoria ${formatEnumLabel("cnes_categoria", k)}`,
      ),
  );
}

/**
 * Compara dois valores decimais em escala arbitrária (BigInt), evitando arredondamento para centavos.
 * Retorna -1, 0, 1 ou null se algum valor for inválido.
 * @param {string | number | bigint | null | undefined} aRaw
 * @param {string | number | bigint | null | undefined} bRaw
 * @returns {-1 | 0 | 1 | null}
 */
export function compareDecimalStrings(aRaw, bRaw) {
  let pa;
  let pb;
  try {
    pa = parseDecimalParts(aRaw);
    pb = parseDecimalParts(bRaw);
  } catch {
    return null;
  }
  if (!pa || !pb) return null;
  const maxScale = Math.max(pa.scale, pb.scale);
  const scaleA = maxScale - pa.scale;
  const scaleB = maxScale - pb.scale;
  const valA = scaleA > 0 ? pa.intVal * 10n ** BigInt(scaleA) : pa.intVal;
  const valB = scaleB > 0 ? pb.intVal * 10n ** BigInt(scaleB) : pb.intVal;
  if (valA < valB) return -1;
  if (valA > valB) return 1;
  return 0;
}

/**
 * Humaniza tags normativas internas e evita duplicação quando o texto já inclui o rótulo.
 * @param {unknown} text
 * @returns {string}
 */
export function formatNormativeNoteText(text) {
  if (typeof text !== "string" || !text.trim()) return "";
  const display = text.trim();
  for (const [rawTag, label] of NORMATIVE_NOTE_TAGS) {
    if (!display.startsWith(rawTag)) continue;
    const rest = display.slice(rawTag.length).trim();
    if (!rest) return label;
    const restNorm = rest.toLocaleLowerCase("pt-BR");
    const labelNorm = label.toLocaleLowerCase("pt-BR");
    if (restNorm.includes(labelNorm)) return rest;
    return `${label} · ${rest}`;
  }
  return display;
}
