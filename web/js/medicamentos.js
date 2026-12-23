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
  formatNotaMonitoramento,
  resolveParams,
  toCents,
} from "./core.js";

export const FLAG_FARMACIA_POPULAR = 1;
export const FLAG_RENAME_CBAF = 2;
export const FLAG_RENAME_CESAF = 4;
export const FLAG_RENAME_CEAF = 8;
export const FLAG_TEM_GENERICO = 16;
export const FLAG_TEM_PRECO_CMED = 32;

export const FLAG_CONTROLADO_LISTA_A = 64;
export const FLAG_CONTROLADO_LISTA_B1 = 128;
export const FLAG_CONTROLADO_LISTA_B2 = 256;
export const FLAG_CONTROLADO_LISTA_C1 = 512;
export const FLAG_CONTROLADO_LISTA_C2 = 1024;
export const FLAG_CONTROLADO_LISTA_C3 = 2048;
export const FLAG_CONTROLADO_LISTA_C5 = 4096;
export const FLAG_ANTIMICROBIANO = 8192;
export const FLAG_RETENCAO_GLP1 = 16384;
export const CONTROLADOS_FLAGS_MASK =
  FLAG_CONTROLADO_LISTA_A |
  FLAG_CONTROLADO_LISTA_B1 |
  FLAG_CONTROLADO_LISTA_B2 |
  FLAG_CONTROLADO_LISTA_C1 |
  FLAG_CONTROLADO_LISTA_C2 |
  FLAG_CONTROLADO_LISTA_C3 |
  FLAG_CONTROLADO_LISTA_C5 |
  FLAG_ANTIMICROBIANO |
  FLAG_RETENCAO_GLP1;
export const CONTROLADOS_FLAGS_VERSION = 1;
export const MAX_VALID_FLAGS_INT = 0x7fff;
const ROTA_VALIDADOR_RECEITAS = "/validador-receitas/";

const EXPECTED_CONTROLADOS_FLAG_BITS = Object.freeze({
  lista_a: FLAG_CONTROLADO_LISTA_A,
  lista_b1: FLAG_CONTROLADO_LISTA_B1,
  lista_b2: FLAG_CONTROLADO_LISTA_B2,
  lista_c1: FLAG_CONTROLADO_LISTA_C1,
  lista_c2: FLAG_CONTROLADO_LISTA_C2,
  lista_c3: FLAG_CONTROLADO_LISTA_C3,
  lista_c5: FLAG_CONTROLADO_LISTA_C5,
  antimicrobiano: FLAG_ANTIMICROBIANO,
  retencao_glp1: FLAG_RETENCAO_GLP1,
  isento_ou_simples: 0,
});
const ALL_CONTROLADOS_CLASSES = Object.freeze(Object.keys(EXPECTED_CONTROLADOS_FLAG_BITS));
const ACTIVE_CONTROLADOS_CLASSES = Object.freeze(
  ALL_CONTROLADOS_CLASSES.filter((c) => c !== "isento_ou_simples"),
);
const VALID_TIPO_RECEITA_WBS52 = new Set([
  "simples",
  "antimicrobiano",
  "controle_especial_c1",
  "notificacao_b1_b2_azul",
  "notificacao_a_amarela",
  "retinoide_c2",
  "lista_c3",
  "lista_c5",
  "retencao_glp1",
  "farmacia_popular_geral",
  "farmacia_popular_anticoncepcional",
]);
const CONTROLADOS_TOP_KEYS = new Set([
  "meta",
  "classes",
  "substancias",
  "observacoes_substancias",
]);
const CONTROLADOS_META_KEYS = new Set([
  "versao_lista",
  "data_atualizacao",
  "controlados_flags_version",
  "descricao",
  "nota_in_360",
  "nota_isento_ou_simples",
  "fontes_oficiais",
  "precedencia_classes",
]);
const CONTROLADOS_RULE_KEYS = new Set([
  "flag_bit",
  "prioridade",
  "rotulo",
  "tipo_receita_wbs52",
  "validade_dias",
  "retencao_receita",
  "exigencia_documental",
  "norma_base",
  "observacoes_adendo",
]);
const NORM_DCB_RE = /^[A-Z0-9]+(?: [A-Z0-9]+)*$/;
const STRICT_ISO_DATE_RE = /^\d{4}-\d{2}-\d{2}$/;

const SALT_PREFIXES = Object.freeze([
  "DICLORIDRATO DE ",
  "DIHIDROCLORETO DE ",
  "DI-HIDROCLORETO DE ",
  "FENILPROPIONATO DE ",
  "HEMITARTARATO DE ",
  "HEMISSULFATO DE ",
  "ISOCAPROATO DE ",
  "DIMESILATO DE ",
  "CLORIDRATO DE ",
  "BROMIDRATO DE ",
  "BISSULFATO DE ",
  "BISSUCCINATO DE ",
  "CARBONATO DE ",
  "CIPIONATO DE ",
  "DECANOATO DE ",
  "ENANTATO DE ",
  "ESTEARATO DE ",
  "ESTOLATO DE ",
  "ETILSUCCINATO DE ",
  "GLICONATO DE ",
  "PALMITATO DE ",
  "PROPIONATO DE ",
  "SUCCINATO DE ",
  "TARTARATO DE ",
  "TIOCIANATO DE ",
  "UNDECANOATO DE ",
  "UNDECILATO DE ",
  "VALERATO DE ",
  "BENZOATO DE ",
  "BESILATO DE ",
  "FUMARATO DE ",
  "ISOBUTIRATO DE ",
  "MESILATO DE ",
  "TOSILATO DE ",
  "ACETATO DE ",
  "CITRATO DE ",
  "EMBONATO DE ",
  "FOSFATO DE ",
  "HICLATO DE ",
  "LACTATO DE ",
  "MALEATO DE ",
  "NITRATO DE ",
  "OXALATO DE ",
  "PAMOATO DE ",
  "SULFATO DE ",
  "CLORETO DE ",
]);

const SALT_SUFFIXES = Object.freeze([
  " HEMI-HEPTAIDRATADA",
  " HEMI-HEPTAIDRATADO",
  " HEMIEPTAHIDRATADA",
  " HEMIEPTAHIDRATADO",
  " HEMIEPTAIDRATADA",
  " HEMIEPTAIDRATADO",
  " PENTA-HIDRATADA",
  " PENTA-HIDRATADO",
  " PENTAIDRATADA",
  " PENTAIDRATADO",
  " PENTA HIDRATADA",
  " PENTA HIDRATADO",
  " TRI-HIDRATADA",
  " TRI-HIDRATADO",
  " TRIHIDRATADA",
  " TRIHIDRATADO",
  " TRIIDRATADA",
  " TRIIDRATADO",
  " TRI HIDRATADA",
  " TRI HIDRATADO",
  " DI-HIDRATADA",
  " DI-HIDRATADO",
  " DIHIDRATADA",
  " DIHIDRATADO",
  " DIIDRATADA",
  " DIIDRATADO",
  " DI HIDRATADA",
  " DI HIDRATADO",
  " MONO-HIDRATADA",
  " MONO-HIDRATADO",
  " MONOHIDRATADA",
  " MONOHIDRATADO",
  " MONOIDRATADA",
  " MONOIDRATADO",
  " MONO HIDRATADA",
  " MONO HIDRATADO",
  " SESQUI-HIDRATADA",
  " SESQUI-HIDRATADO",
  " HEMIHIDRATADA",
  " HEMIHIDRATADO",
  " HEMI-HIDRATADA",
  " HEMI-HIDRATADO",
  " HEMIIDRATADA",
  " HEMIIDRATADO",
  " DI-HIDROCLORETO",
  " ETILSUCCINATO",
  " CLORIDRATO",
  " DE MAGNESIO",
  " TROMETAMOL",
  " SUCCINATO",
  " BENZATINA",
  " DISSODICA",
  " DISSODICO",
  " PROCAINA",
  " ESTOLATO",
  " DE PRATA",
  " HICLATO",
  " AXETILA",
  " AXETIL",
  " POTASSICA",
  " POTASSICO",
  " CALCICA",
  " CALCICO",
  " SODICA",
  " SODICO",
  " ANIDRA",
  " ANIDRO",
  " BASE",
]);

function isStrictPlainObject(val) {
  if (!val || typeof val !== "object" || Array.isArray(val)) return false;
  const proto = Object.getPrototypeOf(val);
  return proto === Object.prototype || proto === null;
}

function getStrictStringKeys(obj, label) {
  const keys = Reflect.ownKeys(obj);
  for (const k of keys) {
    if (typeof k !== "string") {
      throw new Error(`Parâmetro '${label}' contém chave Symbol inválida.`);
    }
  }
  return keys;
}

function assertExactKeys(obj, allowlist, label) {
  const keys = getStrictStringKeys(obj, label);
  for (const k of keys) {
    if (!allowlist.has(k)) {
      throw new Error(`Parâmetro '${label}' contém chave não permitida: '${k}'.`);
    }
  }
  return keys;
}

function isStrictPositiveInt(val) {
  return typeof val === "number" && Number.isSafeInteger(val) && !Object.is(val, -0) && val >= 1;
}

function isValidIsoDateStrict(raw) {
  if (typeof raw !== "string" || !STRICT_ISO_DATE_RE.test(raw)) return false;
  const [yStr, mStr, dStr] = raw.split("-");
  const y = Number(yStr);
  const m = Number(mStr);
  const d = Number(dStr);
  if (y < 1 || m < 1 || m > 12 || d < 1 || d > 31) return false;
  const dt = new Date(0);
  dt.setUTCFullYear(y, m - 1, d);
  return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
}

export function validateFlagsInt(flags) {
  if (typeof flags !== "number" || !Number.isSafeInteger(flags) || Object.is(flags, -0)) {
    throw new TypeError(
      `'flags' inválido (${typeof flags}): esperado inteiro seguro entre 0 e ${MAX_VALID_FLAGS_INT}.`,
    );
  }
  if (flags < 0 || flags > MAX_VALID_FLAGS_INT) {
    throw new RangeError(`'flags' fora da faixa válida (0..${MAX_VALID_FLAGS_INT}): ${flags}.`);
  }
  return flags;
}

export function normalizeDcbText(raw) {
  const decomposed = String(raw ?? "").normalize("NFKD");
  const asciiOnly = decomposed.replace(/[^\x00-\x7F]/g, "").toUpperCase();
  const cleaned = asciiOnly.replace(/[^A-Z0-9 -]+/g, " ");
  return cleaned.trim().replace(/\s+/g, " ");
}

export function splitDcbComponents(raw) {
  const out = [];
  for (const part of String(raw ?? "").split(/[+/;]+/)) {
    const norm = normalizeDcbText(part);
    if (norm) out.push(norm);
  }
  return out;
}

function candidateDcbForms(componentNorm) {
  const base = String(componentNorm ?? "")
    .trim()
    .replace(/\s+/g, " ");
  if (!base) return [];
  const candidates = [base];
  const seen = new Set([base]);
  let current = base;
  for (let pass = 0; pass < 6; pass += 1) {
    let changed = false;
    for (const prefix of SALT_PREFIXES) {
      if (current.startsWith(prefix)) {
        const trimmed = current.slice(prefix.length).trim();
        if (trimmed && !seen.has(trimmed)) {
          candidates.push(trimmed);
          seen.add(trimmed);
        }
        if (trimmed) {
          current = trimmed;
          changed = true;
          break;
        }
      }
    }
    for (const suffix of SALT_SUFFIXES) {
      if (current.endsWith(suffix)) {
        const trimmed = current.slice(0, current.length - suffix.length).trim();
        if (trimmed && !seen.has(trimmed)) {
          candidates.push(trimmed);
          seen.add(trimmed);
        }
        if (trimmed) {
          current = trimmed;
          changed = true;
          break;
        }
      }
    }
    if (!changed) break;
  }
  return candidates;
}

function isNonEmptyStringArrayDense(arr, allowEmpty = false) {
  if (!Array.isArray(arr)) return false;
  if (!allowEmpty && arr.length === 0) return false;
  for (let i = 0; i < arr.length; i += 1) {
    if (!Object.hasOwn(arr, i)) return false;
    const item = arr[i];
    if (typeof item !== "string" || item.trim().length === 0) return false;
  }
  return true;
}

function validateControladosTable(paramsBundle) {
  if (
    !isStrictPlainObject(paramsBundle) ||
    !Object.hasOwn(paramsBundle, "controlados_antimicrobianos")
  ) {
    throw new Error(
      "paramsBundle inválido: campo obrigatório 'controlados_antimicrobianos' ausente.",
    );
  }
  const tbl = paramsBundle.controlados_antimicrobianos;
  if (!isStrictPlainObject(tbl)) {
    throw new Error("paramsBundle.controlados_antimicrobianos deve ser objeto simples.");
  }
  assertExactKeys(tbl, CONTROLADOS_TOP_KEYS, "controlados_antimicrobianos");
  if (
    !Object.hasOwn(tbl, "meta") ||
    !Object.hasOwn(tbl, "classes") ||
    !Object.hasOwn(tbl, "substancias") ||
    !Object.hasOwn(tbl, "observacoes_substancias")
  ) {
    throw new Error(
      "controlados_antimicrobianos inválido: requer 'meta', 'classes', 'substancias' e 'observacoes_substancias'.",
    );
  }

  const meta = tbl.meta;
  if (!isStrictPlainObject(meta)) {
    throw new Error("controlados_antimicrobianos.meta deve ser objeto simples.");
  }
  const metaKeys = assertExactKeys(meta, CONTROLADOS_META_KEYS, "controlados_antimicrobianos.meta");
  if (metaKeys.length !== CONTROLADOS_META_KEYS.size) {
    throw new Error("controlados_antimicrobianos.meta incompleto.");
  }
  if (typeof meta.versao_lista !== "string" || !meta.versao_lista.trim()) {
    throw new Error("controlados_antimicrobianos.meta.versao_lista inválida.");
  }
  if (!isValidIsoDateStrict(meta.data_atualizacao)) {
    throw new Error("controlados_antimicrobianos.meta.data_atualizacao inválida.");
  }
  if (
    !isStrictPositiveInt(meta.controlados_flags_version) ||
    meta.controlados_flags_version !== CONTROLADOS_FLAGS_VERSION
  ) {
    throw new Error("controlados_antimicrobianos.meta.controlados_flags_version inválido.");
  }
  if (typeof meta.descricao !== "string" || !meta.descricao.trim()) {
    throw new Error("controlados_antimicrobianos.meta.descricao inválida.");
  }
  if (typeof meta.nota_in_360 !== "string" || !meta.nota_in_360.trim()) {
    throw new Error("controlados_antimicrobianos.meta.nota_in_360 inválida.");
  }
  if (typeof meta.nota_isento_ou_simples !== "string" || !meta.nota_isento_ou_simples.trim()) {
    throw new Error("controlados_antimicrobianos.meta.nota_isento_ou_simples inválida.");
  }
  if (!isNonEmptyStringArrayDense(meta.fontes_oficiais, false)) {
    throw new Error("controlados_antimicrobianos.meta.fontes_oficiais inválida.");
  }
  if (!Array.isArray(meta.precedencia_classes)) {
    throw new Error("controlados_antimicrobianos.meta.precedencia_classes deve ser lista.");
  }
  const precSet = new Set(meta.precedencia_classes);
  if (
    meta.precedencia_classes.length !== ALL_CONTROLADOS_CLASSES.length ||
    precSet.size !== ALL_CONTROLADOS_CLASSES.length ||
    !ALL_CONTROLADOS_CLASSES.every((c) => precSet.has(c))
  ) {
    throw new Error(
      "controlados_antimicrobianos.meta.precedencia_classes deve conter exatamente as 10 classes sem duplicatas.",
    );
  }

  const classes = tbl.classes;
  if (!isStrictPlainObject(classes)) {
    throw new Error("controlados_antimicrobianos.classes deve ser objeto simples.");
  }
  const clsKeys = getStrictStringKeys(classes, "controlados_antimicrobianos.classes");
  if (
    clsKeys.length !== ALL_CONTROLADOS_CLASSES.length ||
    !ALL_CONTROLADOS_CLASSES.every((c) => Object.hasOwn(classes, c))
  ) {
    throw new Error("controlados_antimicrobianos.classes deve conter exatamente as 10 classes.");
  }
  for (const clsName of ALL_CONTROLADOS_CLASSES) {
    const rule = classes[clsName];
    if (!isStrictPlainObject(rule)) {
      throw new Error(`Regra inválida para classe '${clsName}'.`);
    }
    assertExactKeys(rule, CONTROLADOS_RULE_KEYS, `controlados_antimicrobianos.classes.${clsName}`);
    const expectedBit = EXPECTED_CONTROLADOS_FLAG_BITS[clsName];
    if (typeof rule.flag_bit !== "number" || !Object.is(rule.flag_bit, expectedBit)) {
      throw new Error(`flag_bit inválido para classe '${clsName}': ${String(rule.flag_bit)}.`);
    }
    if (!isStrictPositiveInt(rule.prioridade)) {
      throw new Error(`prioridade inválida para classe '${clsName}'.`);
    }
    if (typeof rule.rotulo !== "string" || !rule.rotulo.trim()) {
      throw new Error(`rotulo inválido para classe '${clsName}'.`);
    }
    if (typeof rule.retencao_receita !== "boolean") {
      throw new Error(`retencao_receita deve ser booleano para classe '${clsName}'.`);
    }
    if (typeof rule.exigencia_documental !== "string" || !rule.exigencia_documental.trim()) {
      throw new Error(`exigencia_documental inválida para classe '${clsName}'.`);
    }
    if (typeof rule.norma_base !== "string" || !rule.norma_base.trim()) {
      throw new Error(`norma_base inválida para classe '${clsName}'.`);
    }
    if (
      rule.tipo_receita_wbs52 !== null &&
      rule.tipo_receita_wbs52 !== undefined &&
      (typeof rule.tipo_receita_wbs52 !== "string" ||
        !VALID_TIPO_RECEITA_WBS52.has(rule.tipo_receita_wbs52))
    ) {
      throw new Error(`tipo_receita_wbs52 inválido para classe '${clsName}'.`);
    }
    if (
      rule.validade_dias !== null &&
      rule.validade_dias !== undefined &&
      !isStrictPositiveInt(rule.validade_dias)
    ) {
      throw new Error(`validade_dias inválido para classe '${clsName}'.`);
    }
    if (
      rule.observacoes_adendo !== undefined &&
      !isNonEmptyStringArrayDense(rule.observacoes_adendo, true)
    ) {
      throw new Error(`observacoes_adendo inválido para classe '${clsName}'.`);
    }
  }

  const substancias = tbl.substancias;
  if (!isStrictPlainObject(substancias)) {
    throw new Error("controlados_antimicrobianos.substancias deve ser objeto simples.");
  }
  const subKeys = getStrictStringKeys(substancias, "controlados_antimicrobianos.substancias");
  if (
    subKeys.length !== ACTIVE_CONTROLADOS_CLASSES.length ||
    !ACTIVE_CONTROLADOS_CLASSES.every((c) => Object.hasOwn(substancias, c))
  ) {
    throw new Error(
      "controlados_antimicrobianos.substancias deve conter exatamente as 9 classes ativas.",
    );
  }
  const subMap = new Map();
  for (const clsName of ACTIVE_CONTROLADOS_CLASSES) {
    const list = substancias[clsName];
    if (!Array.isArray(list) || list.length === 0) {
      throw new Error(`Lista de substâncias vazia ou inválida para '${clsName}'.`);
    }
    let prev = null;
    for (const dcb of list) {
      if (typeof dcb !== "string" || !NORM_DCB_RE.test(dcb)) {
        throw new Error(`DCB inválida em '${clsName}': '${String(dcb)}'.`);
      }
      if (prev !== null && prev >= dcb) {
        throw new Error(`Lista '${clsName}' deve estar estritamente ordenada e sem duplicatas.`);
      }
      if (subMap.has(dcb)) {
        throw new Error(`Substância '${dcb}' duplicada no catálogo de controlados.`);
      }
      subMap.set(dcb, clsName);
      prev = dcb;
    }
  }

  const obsSubstancias = tbl.observacoes_substancias;
  if (!isStrictPlainObject(obsSubstancias)) {
    throw new Error("controlados_antimicrobianos.observacoes_substancias deve ser objeto simples.");
  }
  const obsKeys = getStrictStringKeys(
    obsSubstancias,
    "controlados_antimicrobianos.observacoes_substancias",
  );
  for (const obsDcb of obsKeys) {
    if (!subMap.has(obsDcb)) {
      throw new Error(`observacoes_substancias referencia DCB inexistente: '${obsDcb}'.`);
    }
    const obsList = obsSubstancias[obsDcb];
    if (!isNonEmptyStringArrayDense(obsList, false)) {
      throw new Error(`observacoes_substancias inválida para '${obsDcb}'.`);
    }
  }

  return { tbl, meta, classes, subMap, obsSubstancias };
}

function classificarReceitaWithContext(paNorm, flags, ctrlCtx) {
  const validFlags = validateFlagsInt(flags);
  const { meta, classes, subMap, obsSubstancias } = ctrlCtx;
  const detected = new Set();
  const matchedDcbs = [];

  for (const comp of splitDcbComponents(paNorm)) {
    for (const form of candidateDcbForms(comp)) {
      if (subMap.has(form)) {
        matchedDcbs.push(form);
        detected.add(subMap.get(form));
        break;
      }
    }
  }

  for (const clsName of ACTIVE_CONTROLADOS_CLASSES) {
    const bit = EXPECTED_CONTROLADOS_FLAG_BITS[clsName];
    if (bit && (validFlags & bit) !== 0) {
      detected.add(clsName);
    }
  }

  const orderedDetected = meta.precedencia_classes.filter((c) => detected.has(c));
  const primary = orderedDetected.length > 0 ? orderedDetected[0] : "isento_ou_simples";
  const rule = classes[primary];

  const observacoes = [];
  let notaDispensacao;
  if (orderedDetected.length > 0) {
    for (const clsName of orderedDetected) {
      for (const obs of classes[clsName].observacoes_adendo || []) {
        if (!observacoes.includes(obs)) observacoes.push(obs);
      }
    }
    for (const matchedDcb of matchedDcbs) {
      if (Object.hasOwn(obsSubstancias, matchedDcb)) {
        for (const obs of obsSubstancias[matchedDcb]) {
          if (!observacoes.includes(obs)) observacoes.push(obs);
        }
      }
    }
    if (orderedDetected.length > 1) {
      notaDispensacao = `Associação medicamentosa detectada com múltiplas classes regulatórias (${orderedDetected.join(", ")}): prevalece a regra mais restritiva (${primary}). Confirme sempre a tarja, a bula e o registro na ANVISA.`;
    } else {
      notaDispensacao =
        "Classificação regulatória/sanitária baseada na substância (DCB) e/ou bitflags do catálogo versionado. Confirme sempre a embalagem, a via de administração e o registro vigente na ANVISA.";
    }
  } else {
    notaDispensacao = meta.nota_isento_ou_simples;
  }

  return {
    classe_regulatoria: primary,
    classes_detectadas: orderedDetected,
    tipo_receita_wbs52: rule.tipo_receita_wbs52 ?? null,
    validade_dias: rule.validade_dias ?? null,
    retencao_receita: rule.retencao_receita,
    exigencia_documental: rule.exigencia_documental,
    norma_base: rule.norma_base,
    versao_lista_regulatoria: meta.versao_lista,
    data_atualizacao_lista: meta.data_atualizacao,
    rota_validador_receitas: ROTA_VALIDADOR_RECEITAS,
    nota_dispensacao: notaDispensacao,
    observacoes_adendo: observacoes,
  };
}

export function classificarReceitaMedicamento(paNorm, flags = 0, paramsBundle) {
  const ctrlCtx = validateControladosTable(paramsBundle);
  return classificarReceitaWithContext(paNorm, flags, ctrlCtx);
}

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
  const ctrlCtx = validateControladosTable(paramsBundle);
  const qNorm = foldText(rawInput.consulta);
  const limite = Math.min(30, Math.max(1, Number(rawInput.limite ?? 10)));
  const matches = searchMedsIndex(rawInput.consulta, indexItems, limite);

  const resultados = matches.map(([score, entry]) => {
    const paNorm = String(entry[0]);
    const paLabel = String(entry[1]);
    const shardKey = String(entry[3]);
    const flags = validateFlagsInt(entry[4]);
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
      classificacao_receita: classificarReceitaWithContext(paNorm, flags, ctrlCtx),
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
  "lista_c3",
  "lista_c5",
  "retencao_glp1",
  "farmacia_popular_geral",
  "farmacia_popular_anticoncepcional",
]);

const RECEITA_FORMATOS = new Set(["fisica", "digital_icp_brasil", "digital_sem_icp_brasil"]);

const RECEITA_NOTIFICACOES_NUMERADAS = new Set([
  "notificacao_a_amarela",
  "notificacao_b1_b2_azul",
  "retinoide_c2",
  "lista_c3",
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
  "validade_lista_c3_dias",
  "validade_lista_c5_dias",
  "guarda_farmacia_lista_c5_anos",
  "validade_retencao_glp1_dias",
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
  lista_c3: "notificação de receita de talidomida (Lista C3)",
  lista_c5: "receita de controle especial para anabolizantes (Lista C5)",
  retencao_glp1: "receita de agonista GLP-1 com retenção",
  farmacia_popular_geral: "receita para Farmácia Popular (geral)",
  farmacia_popular_anticoncepcional: "receita para Farmácia Popular (anticoncepcional)",
};

const RECEITA_URL_PORTARIA_344 =
  "https://bvsms.saude.gov.br/bvs/saudelegis/svs/1998/prt0344_12_05_1998_rep.html";
const RECEITA_URL_RDC_471 = "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/controlados";
const RECEITA_URL_RDC_11_TALIDOMIDA =
  "https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/h/hanseniase/talidomida";
const RECEITA_URL_LEI_9965 = "https://portaldalegislacao.presidencia.gov.br/ccivil_03/leis/l9965.htm";
const RECEITA_URL_IN_360_GLP1 =
  "https://www.gov.br/anvisa/pt-br/assuntos/noticias-anvisa/2025/entra-em-vigor-norma-que-preve-retencao-de-receita-para-medicamentos-agonistas-glp-1";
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
  let guardaFarmaciaAnos = null;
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
  } else if (tipoReceita === "lista_c3") {
    validadeDias = rp.validade_lista_c3_dias;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    criterios.push(
      `Notificação de Receita de Talidomida (Lista C3, Anexo VI) com retenção obrigatória e validade de ${validadeDias} dias a contar da emissão; dispensação exclusiva em unidade pública credenciada (SUS) (Portaria SVS/MS nº 344/1998 e RDC ANVISA nº 11/2011).`,
    );
    alertas.push(
      "Dispensação exclusiva em unidade pública credenciada pelo SUS com Notificação de Receita de Talidomida (Anexo VI da RDC ANVISA nº 11/2011) e termo obrigatório.",
    );
    citacoes.push({
      norma: "RDC ANVISA nº 11/2011",
      dispositivo: "Anexo VI (Notificação de Receita de Talidomida — Lista C3)",
      url_oficial: RECEITA_URL_RDC_11_TALIDOMIDA,
      resumo: `Disciplina controle especial de talidomida (Lista C3), com validade de ${validadeDias} dias a contar da emissão e dispensação exclusiva em unidade pública credenciada (SUS).`,
    });
  } else if (tipoReceita === "lista_c5") {
    validadeDias = rp.validade_lista_c5_dias;
    guardaFarmaciaAnos = rp.guarda_farmacia_lista_c5_anos;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    criterios.push(
      `Receita de controle especial (Lista C5 — anabolizantes) com retenção e validade de ${validadeDias} dias, e guarda na farmácia por ${guardaFarmaciaAnos} anos (Portaria SVS/MS nº 344/1998 e Lei nº 9.965/2000).`,
    );
    alertas.push(
      `Exigência documental (Lei nº 9.965/2000, art. 1º, parágrafo único): exige CID e identificação completa do prescritor e do paciente, com retenção e guarda na farmácia por ${guardaFarmaciaAnos} anos.`,
    );
    citacoes.push({
      norma: "Lei nº 9.965/2000",
      dispositivo: "Art. 1º, parágrafo único (anabolizantes — Lista C5)",
      url_oficial: RECEITA_URL_LEI_9965,
      resumo: `Restringe a dispensação de esteroides/peptídeos anabolizantes (Lista C5) com retenção de receita (validade de ${validadeDias} dias), guarda na farmácia por ${guardaFarmaciaAnos} anos, exigência de CID e identificação.`,
    });
  } else if (tipoReceita === "retencao_glp1") {
    validadeDias = rp.validade_retencao_glp1_dias;
    retencaoViaObrigatoria = true;
    exigeAssinaturaIcpBrasil = true;
    criterios.push(
      `Agonistas GLP-1 previstos na IN ANVISA nº 360/2025 (semaglutida, liraglutida, dulaglutida, tirzepatida, lixisenatida): receita em 2 vias com retenção da 2ª via e validade de ${validadeDias} dias a contar da emissão (RDC ANVISA nº 973/2025 e IN ANVISA nº 360/2025, art. 2º, § 1º — em vigor desde 23/06/2025).`,
    );
    criterios.push(
      "Nota regulatória: exenatida não integra a lista publicada de 5 substâncias da IN ANVISA nº 360/2025 (art. 2º) por ausência de registro sanitário válido no Brasil.",
    );
    citacoes.push({
      norma: "IN ANVISA nº 360/2025",
      dispositivo: "Art. 2º, § 1º (em vigor desde 23/06/2025 — agonistas GLP-1)",
      url_oficial: RECEITA_URL_IN_360_GLP1,
      resumo: `Estabelece receita em 2 vias com retenção da 2ª via e validade de ${validadeDias} dias para as 5 substâncias listadas (semaglutida, liraglutida, dulaglutida, tirzepatida, lixisenatida); exenatida não consta na lista publicada.`,
    });
    citacoes.push({
      norma: "RDC ANVISA nº 973/2025",
      dispositivo: "Altera a RDC ANVISA nº 471/2021 (retenção de agonistas GLP-1)",
      url_oficial: RECEITA_URL_RDC_471,
      resumo:
        "Institui a retenção de receita em 2 vias para medicamentos agonistas GLP-1 regulamentada pela IN ANVISA nº 360/2025.",
    });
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
          " Ressalva para notificações numeradas (listas A, B1/B2, retinoide C2 e talidomida C3): há exigências específicas de talonário físico/numeração SNCR conforme normas vigentes da ANVISA; confirme previamente a aceitação da via digital.";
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
      if (tipoReceita === "lista_c3") {
        alertas.push(
          "Atenção: Notificação de Receita de Talidomida (Lista C3, Anexo VI da RDC ANVISA nº 11/2011) possui exigências específicas de talonário físico/numeração SNCR conforme normas vigentes da ANVISA. Confirme previamente a aceitação da via digital na unidade pública credenciada no SUS antes da retirada ou viagem.",
        );
      } else {
        alertas.push(
          "Atenção: notificações numeradas (listas A, B1/B2, retinoide C2 e talidomida C3) possuem exigências específicas de talonário físico/numeração SNCR conforme normas vigentes da ANVISA. Confirme previamente a aceitação da via digital na farmácia antes da compra ou viagem.",
        );
      }
    }
  } else {
    criterios.push("Formato físico informado.");
  }

  if (usoEmOutraUf) {
    const localDisp =
      tipoReceita === "lista_c3" ? "unidade pública credenciada no SUS" : "farmácia dispensadora";
    if (vencida || formatoInvalido) {
      criterios.push(
        "Uma vez regularizada com nova receita válida, aplica-se a abrangência nacional garantida pela Lei nº 13.732/2018 em todo o território nacional, inclusive para medicamentos sujeitos a controle sanitário especial e notificações de receita.",
      );
      alertas.push(
        `Uso em outra UF: somente após regularizar com nova receita válida, confirme previamente os procedimentos locais de escrituração na ${localDisp} (Lei nº 13.732/2018).`,
      );
    } else {
      criterios.push(
        "Validade nacional garantida pela Lei nº 13.732/2018 em todo o território nacional, inclusive para medicamentos sujeitos a controle sanitário especial e notificações de receita.",
      );
      alertas.push(
        `Uso em outra UF: confirme previamente os procedimentos locais de escrituração e conferência na ${localDisp} (Lei nº 13.732/2018).`,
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

  const isC3 = tipoReceita === "lista_c3";
  const destinoIti = isC3 ? "à unidade pública credenciada no SUS" : "à farmácia";
  const passosRaw = [];
  if (status === "formato_invalido") {
    const extraP1Sncr = isC3
      ? " Para talidomida (Lista C3), confirme exigências de talonário físico/numeração SNCR na unidade pública credenciada no SUS."
      : RECEITA_NOTIFICACOES_NUMERADAS.has(tipoReceita)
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
      `Ao receber uma nova receita digital, confira a validade criptográfica da assinatura qualificada ICP-Brasil antes de se deslocar ${destinoIti}.`,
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
    const destinoVenc = isC3 ? "à unidade pública credenciada no SUS" : "à farmácia ou unidade SUS";
    passosRaw.push([
      "Profissional Prescritor / Unidade de Saúde",
      `A receita está vencida; solicite nova prescrição ou renovação administrativa antes de se deslocar ${destinoVenc}.`,
      [
        "Documento oficial de identificação",
        "Receita anterior apenas para consulta presencial",
      ],
      null,
    ]);
    if (formatoReceita !== "fisica") {
      passosRaw.push([
        "Validador de Assinaturas Digitais ITI",
        `Se a nova receita for digital, confira a validade criptográfica da assinatura qualificada ICP-Brasil antes de se deslocar ${destinoIti}.`,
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
    if (isC3) {
      passosRaw.push([
        "Unidade pública credenciada no SUS",
        "Apresente a Notificação de Receita de Talidomida (Anexo VI) completa e o termo obrigatório na unidade pública credenciada no SUS para conferência administrativa de validade e retirada.",
        [
          "Notificação de Receita de Talidomida (física ou arquivo digital original)",
          "Documento oficial de identificação",
        ],
        null,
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
    }
    if (formatoReceita !== "fisica") {
      passosRaw.push([
        "Validador de Assinaturas Digitais ITI",
        `Confira a validade criptográfica da assinatura qualificada ICP-Brasil antes de se deslocar ${destinoIti}.`,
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
    guarda_farmacia_anos: guardaFarmaciaAnos,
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

// ============================================================================
// WBS 6.2 — Planejador de Cesta de Medicamentos (paridade com cesta.py)
// ============================================================================

export const AVISO_NAO_SUBSTITUICAO =
  "Esta ferramenta NÃO sugere substituição terapêutica entre princípios ativos diferentes. " +
  "A comparação de genéricos considera exclusivamente medicamentos registrados com o mesmo " +
  "princípio ativo (DCB) e apresentação equivalente. Qualquer troca entre medicamento de " +
  "marca, similar ou genérico deve ser confirmada com o prescritor ou farmacêutico " +
  "responsável (Lei nº 9.787/1999).";

const CESTA_URL_CMED =
  "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/cmed/precos/precos-de-medicamentos";
const CESTA_URL_RENAME = "https://www.gov.br/saude/pt-br/composicao/sectics/daf/rename";
const CESTA_URL_PFPB = "https://www.gov.br/saude/pt-br/composicao/sectics/farmacia-popular";
const CESTA_URL_LEI_9787 = "https://www.planalto.gov.br/ccivil_03/leis/l9787.htm";

export const CESTA_CITATIONS = Object.freeze([
  Object.freeze({
    norma: "CMED/ANVISA — Preço Máximo ao Consumidor (PMC) e PMVG",
    dispositivo: "Tabelas de preços-teto por UF/alíquota de ICMS",
    url_oficial: CESTA_URL_CMED,
    resumo:
      "Define o teto legal máximo de venda no varejo (PMC) por alíquota de ICMS da UF; " +
      "não representa preço mínimo ou obrigatório de mercado.",
  }),
  Object.freeze({
    norma: "RENAME 2024 (Portaria GM/MS nº 6.212/2024)",
    dispositivo: "Anexos CBAF, CESAF e CEAF",
    url_oficial: CESTA_URL_RENAME,
    resumo:
      "Relação Nacional de Medicamentos Essenciais que orienta a dispensação gratuita " +
      "no SUS conforme o componente da assistência farmacêutica.",
  }),
  Object.freeze({
    norma: "Programa Farmácia Popular do Brasil (Portarias GM/MS nº 6.613/2025 e nº 12.091/2026)",
    dispositivo: "Anexo LXXVII-A da PRC GM/MS nº 5/2017 — 41 itens 100% gratuitos",
    url_oficial: CESTA_URL_PFPB,
    resumo:
      "Assegura gratuidade integral em farmácias credenciadas mediante receita válida, " +
      "documento oficial com foto e CPF.",
  }),
  Object.freeze({
    norma: "Lei nº 9.787/1999",
    dispositivo:
      "Art. 1º (insere art. 3º, XX a XXV, na Lei nº 6.360/1976) e Art. 3º (DCB/DCI no SUS)",
    url_oficial: CESTA_URL_LEI_9787,
    resumo:
      "Define medicamentos genéricos, similares e de referência e critérios de " +
      "bioequivalência (art. 1º, que altera a Lei nº 6.360/1976, art. 3º, XX a XXV), " +
      "e exige o uso da DCB/DCI nas aquisições e prescrições no âmbito do SUS (art. 3º).",
  }),
]);

export const ROTEIRO_CANAL_ORDEM = Object.freeze([
  "Farmácia Credenciada PFPB",
  "UBS / CBAF",
  "CEAF / LME",
  "CESAF",
  "Varejo",
  "Não encontrado",
]);

const CESTA_CANAL_ORIENTACOES = Object.freeze({
  "Farmácia Credenciada PFPB":
    "Retirada gratuita em drogarias credenciadas do Programa Farmácia Popular mediante " +
    "receita dentro da validade, documento oficial com foto e CPF.",
  "UBS / CBAF":
    "Dispensação gratuita na farmácia da UBS/posto municipal (Componente Básico da " +
    "Assistência Farmacêutica), com receita válida e identificação/CNS.",
  "CEAF / LME":
    "Solicitação gratuita na farmácia estadual de alto custo (Componente Especializado) " +
    "via processo administrativo com LME e exames previstos no PCDT aplicável.",
  CESAF:
    "Acesso gratuito via programas estratégicos do SUS (Componente Estratégico), em unidade " +
    "de referência indicada pela rede municipal/estadual de saúde.",
  Varejo:
    "Sem canal público gratuito identificado neste catálogo. Confirme com o prescritor ou " +
    "farmacêutico opções genéricas do mesmo princípio ativo (Lei nº 9.787/1999) e confira " +
    "o teto legal PMC da UF na nota fiscal.",
  "Não encontrado":
    "Item não localizado no catálogo offline atual. Confira a grafia do princípio ativo " +
    "ou sincronize o snapshot mensal ANVISA/CMED/RENAME.",
});

const CESTA_VALID_UFS = new Set([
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

const CESTA_INPUT_ALLOWED_KEYS = new Set(["itens", "uf", "meses_projecao"]);
const CESTA_ITEM_ALLOWED_KEYS = new Set([
  "consulta",
  "caixas_por_mes",
  "preco_referencia_pago_brl",
]);
const CESTA_OPTIONS_ALLOWED_KEYS = new Set(["paramsBundle", "indexItems", "shardByKey"]);
const CESTA_CTRL_CHAR_RE = /[\x00-\x1f\x7f]/;
const CESTA_STRICT_DECIMAL_RE = /^[+-]?[0-9]+(?:[.,][0-9]+)?$/;
const CESTA_NUMERIC_RATE_RE = /^[0-9]+(?:\.[0-9]+)?$/;
const CESTA_DOSE_TOKEN_RE =
  /(?<![A-Z0-9])([0-9]+(?:[.,][0-9]+)?)\s*(MCG|MG|UI|G)(?:\s*\/\s*(?:([0-9]+(?:[.,][0-9]+)?)\s*)?(ML|L))?(?![A-Z])/g;
const CESTA_COMBO_SLASH_RE = /[A-Z]\s*\/\s*[A-Z]/;
const CESTA_PLUS_SPACING_RE = /\s*\+\s*/g;
const CESTA_SALT_AND_CONNECTOR_TOKENS = new Set([
  "ACETATO",
  "BESILATO",
  "BROMETO",
  "CALCICA",
  "CALCICO",
  "CITRATO",
  "CLORIDRATO",
  "DA",
  "DE",
  "DIIDROCLORETO",
  "DIPROPIONATO",
  "DO",
  "ENANTATO",
  "FOSFATO",
  "FUMARATO",
  "HEMITARTARATO",
  "MALEATO",
  "MESILATO",
  "POTASSICA",
  "POTASSICO",
  "SODICA",
  "SODICO",
  "SODIO",
  "SUCCINATO",
  "SULFATO",
  "TARTARATO",
  "VALERATO",
]);
const CESTA_MAX_PRECO_CENTS = 100000000n;
const CESTA_FREE_CHANNELS = new Set([
  "Farmácia Credenciada PFPB",
  "UBS / CBAF",
  "CEAF / LME",
  "CESAF",
]);

function isStrictPlainObjectCesta(value) {
  return (
    typeof value === "object" &&
    value !== null &&
    !Array.isArray(value) &&
    Object.getPrototypeOf(value) === Object.prototype
  );
}

function assertAllowedKeysCesta(obj, allowedSet, label) {
  for (const key of Reflect.ownKeys(obj)) {
    if (typeof key === "symbol") {
      throw new TypeError(`Campo Symbol não permitido em ${label}: ${String(key)}.`);
    }
    if (!allowedSet.has(key)) {
      throw new Error(`Campo desconhecido em ${label}: '${key}'.`);
    }
  }
}

function foldCestaText(value) {
  return String(value)
    .normalize("NFKD")
    .replace(/[^\x00-\x7F]/g, "")
    .toUpperCase()
    .trim()
    .replace(/\s+/g, " ");
}

function parseStrictSafeIntCesta(value, label, minVal, maxVal) {
  if (typeof value !== "number") {
    throw new TypeError(`'${label}' deve ser inteiro seguro.`);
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

function parseStrictPrecoReferenciaCentsCesta(value, label) {
  if (value === undefined || value === null) return null;
  if (typeof value === "boolean") {
    throw new TypeError(`'${label}' não aceita valor booleano.`);
  }
  if (typeof value === "number") {
    if (Object.is(value, -0)) {
      throw new RangeError(`'${label}' não aceita -0.`);
    }
    if (!Number.isFinite(value) || !Number.isSafeInteger(value)) {
      throw new RangeError(`'${label}' não aceita float; use inteiro ou string ASCII.`);
    }
    if (value < 0) {
      throw new RangeError(`'${label}' não pode ser negativo.`);
    }
    const cents = BigInt(value) * 100n;
    if (cents > CESTA_MAX_PRECO_CENTS) {
      throw new RangeError(`'${label}' não pode exceder R$ 1.000.000,00.`);
    }
    return cents;
  }
  if (typeof value === "string") {
    if (CESTA_CTRL_CHAR_RE.test(value)) {
      throw new RangeError(`'${label}' não pode conter caracteres de controle ASCII.`);
    }
    if (!CESTA_STRICT_DECIMAL_RE.test(value)) {
      throw new RangeError(
        `'${label}' deve seguir formato decimal ASCII estrito (ex.: '29.90' ou '29,90').`,
      );
    }
    if (value.startsWith("-")) {
      throw new RangeError(`'${label}' não aceita valor negativo ou -0.`);
    }
    const unsigned = value.startsWith("+") ? value.slice(1) : value;
    const normalized = unsigned.replace(",", ".");
    const dotIdx = normalized.indexOf(".");
    const intPart = dotIdx >= 0 ? normalized.slice(0, dotIdx) : normalized;
    const fracPart = dotIdx >= 0 ? normalized.slice(dotIdx + 1) : "";
    if (fracPart.length > 2) {
      throw new RangeError(`'${label}' aceita no máximo 2 casas decimais (centavos exatos).`);
    }
    const cents = BigInt(intPart) * 100n + BigInt(fracPart.padEnd(2, "0"));
    if (cents > CESTA_MAX_PRECO_CENTS) {
      throw new RangeError(`'${label}' não pode exceder R$ 1.000.000,00.`);
    }
    return cents;
  }
  throw new TypeError(`'${label}' deve ser string ASCII, inteiro seguro ou null.`);
}

function normalizeDoseNumberCesta(raw) {
  const norm = raw.replace(",", ".");
  const dotIdx = norm.indexOf(".");
  if (dotIdx >= 0) {
    const intPart = norm.slice(0, dotIdx).replace(/^0+/, "") || "0";
    const fracPart = norm.slice(dotIdx + 1).replace(/0+$/, "");
    return fracPart ? `${intPart}.${fracPart}` : intPart;
  }
  return norm.replace(/^0+/, "") || "0";
}

function extractDoseTokensCesta(foldedText) {
  const tokens = new Set();
  CESTA_DOSE_TOKEN_RE.lastIndex = 0;
  let match = CESTA_DOSE_TOKEN_RE.exec(foldedText);
  while (match !== null) {
    const num = normalizeDoseNumberCesta(match[1]);
    const unit = match[2];
    const denomRaw = match[3];
    const denomUnit = match[4];
    if (denomUnit) {
      let denom = denomUnit;
      if (denomRaw) {
        const denomNum = normalizeDoseNumberCesta(denomRaw);
        denom = denomNum === "1" ? denomUnit : `${denomNum}${denomUnit}`;
      }
      tokens.add(`${num}${unit}/${denom}`);
    } else {
      tokens.add(`${num}${unit}`);
    }
    match = CESTA_DOSE_TOKEN_RE.exec(foldedText);
  }
  return tokens;
}

function stripDoseTokensCesta(foldedText) {
  CESTA_DOSE_TOKEN_RE.lastIndex = 0;
  return foldedText.replace(CESTA_DOSE_TOKEN_RE, " ").trim().replace(/\s+/g, " ");
}

function normalizeIngredientKeyCesta(foldedText) {
  const stripped = stripDoseTokensCesta(foldedText);
  return stripped.replace(CESTA_PLUS_SPACING_RE, " + ").trim().replace(/\s+/g, " ");
}

function isComboKeyCesta(key) {
  return key.includes("+") || CESTA_COMBO_SLASH_RE.test(key);
}

function resolveStrictCestaMatches(consultaNorm, indexItems) {
  const qKey = normalizeIngredientKeyCesta(consultaNorm);
  if (qKey.length < 2) return { matches: [], usedCoreWithoutSalt: false };
  const qIsCombo = isComboKeyCesta(qKey);
  const qTokens = new Set(qKey.split(" ").filter(Boolean));
  let qHasSalt = false;
  for (const tok of qTokens) {
    if (CESTA_SALT_AND_CONNECTOR_TOKENS.has(tok)) {
      qHasSalt = true;
      break;
    }
  }

  const exactMatches = [];
  const coreMatches = [];

  for (const entry of indexItems) {
    if (!Array.isArray(entry) || entry.length < 5) {
      throw new TypeError("Entrada de índice de medicamentos inválida: mínimo 5 campos esperados.");
    }
    const paNorm = foldCestaText(entry[0]);
    const paKey = normalizeIngredientKeyCesta(paNorm);
    const rawAliases = Array.isArray(entry[2]) ? entry[2] : [];
    const candKeys = [paKey];
    for (const a of rawAliases) {
      if (a) candKeys.push(normalizeIngredientKeyCesta(foldCestaText(a)));
    }

    let candExact = false;
    for (const candKey of candKeys) {
      if (!candKey || isComboKeyCesta(candKey) !== qIsCombo) continue;
      if (candKey === qKey) {
        candExact = true;
        break;
      }
    }
    if (candExact) {
      exactMatches.push([100, entry]);
      continue;
    }

    if (!qIsCombo && !qHasSalt && paKey && !isComboKeyCesta(paKey) && qTokens.size > 0) {
      const paCoreTokens = new Set();
      for (const tok of paKey.split(" ")) {
        if (tok && !CESTA_SALT_AND_CONNECTOR_TOKENS.has(tok)) {
          paCoreTokens.add(tok);
        }
      }
      if (paCoreTokens.size > 0 && paCoreTokens.size === qTokens.size) {
        let sameCore = true;
        for (const tok of qTokens) {
          if (!paCoreTokens.has(tok)) {
            sameCore = false;
            break;
          }
        }
        if (sameCore) coreMatches.push([90, entry]);
      }
    }
  }

  if (exactMatches.length > 0) {
    exactMatches.sort((a, b) =>
      compareLexAscii(foldCestaText(a[1][0]), foldCestaText(b[1][0])),
    );
    return { matches: exactMatches.slice(0, 5), usedCoreWithoutSalt: false };
  }
  if (coreMatches.length > 0) {
    coreMatches.sort((a, b) =>
      compareLexAscii(foldCestaText(a[1][0]), foldCestaText(b[1][0])),
    );
    return { matches: coreMatches.slice(0, 5), usedCoreWithoutSalt: true };
  }
  return { matches: [], usedCoreWithoutSalt: false };
}

function loadPfpbDoseMapCesta(paramsBundle) {
  const out = new Map();
  if (
    !Object.hasOwn(paramsBundle, "farmacia_popular_elenco") ||
    !isStrictPlainObjectCesta(paramsBundle.farmacia_popular_elenco) ||
    !Object.hasOwn(paramsBundle.farmacia_popular_elenco, "itens") ||
    !Array.isArray(paramsBundle.farmacia_popular_elenco.itens)
  ) {
    return out;
  }
  for (const item of paramsBundle.farmacia_popular_elenco.itens) {
    if (!isStrictPlainObjectCesta(item) || item.tipo !== "medicamento") continue;
    const paNorm = foldCestaText(item.principio_ativo_norm);
    const doses = extractDoseTokensCesta(foldCestaText(item.apresentacao));
    if (doses.size > 0) {
      if (!out.has(paNorm)) out.set(paNorm, []);
      out.get(paNorm).push(doses);
    }
  }
  return out;
}

function doseSetEqualsCesta(a, b) {
  if (a.size !== b.size) return false;
  for (const tok of a) {
    if (!b.has(tok)) return false;
  }
  return true;
}

function isValidAnvisaStatusCesta(rawStatus) {
  const sitNorm = rawStatus !== undefined && rawStatus !== null ? foldCestaText(rawStatus) : "";
  return !sitNorm || sitNorm.startsWith("VALID") || sitNorm.startsWith("ATIV");
}

function parseAsciiRateScaledCesta(rawKey) {
  const dotIdx = rawKey.indexOf(".");
  const intPart = dotIdx >= 0 ? rawKey.slice(0, dotIdx) : rawKey;
  const fracPart = dotIdx >= 0 ? rawKey.slice(dotIdx + 1) : "";
  return { intVal: BigInt(intPart + fracPart), scale: fracPart.length };
}

function compareAsciiRateCesta(keyA, keyB) {
  const a = parseAsciiRateScaledCesta(keyA);
  const b = parseAsciiRateScaledCesta(keyB);
  const maxScale = Math.max(a.scale, b.scale);
  const va = a.intVal * 10n ** BigInt(maxScale - a.scale);
  const vb = b.intVal * 10n ** BigInt(maxScale - b.scale);
  if (va < vb) return -1;
  if (va > vb) return 1;
  return 0;
}

function absDiffAsciiRateScaledCesta(keyA, keyB, targetScale) {
  const a = parseAsciiRateScaledCesta(keyA);
  const b = parseAsciiRateScaledCesta(keyB);
  const va = a.intVal * 10n ** BigInt(targetScale - a.scale);
  const vb = b.intVal * 10n ** BigInt(targetScale - b.scale);
  const diff = va - vb;
  return diff < 0n ? -diff : diff;
}

function parsePmcMapStrictCesta(rawMap) {
  if (!isStrictPlainObjectCesta(rawMap)) {
    throw new TypeError("Mapa PMC por ICMS inválido no catálogo CMED: esperado objeto.");
  }
  const parsed = Object.create(null);
  const keys = [];
  for (const key of Reflect.ownKeys(rawMap)) {
    if (typeof key === "symbol" || !CESTA_NUMERIC_RATE_RE.test(key)) {
      throw new RangeError(`Chave de alíquota ICMS inválida no catálogo CMED: '${String(key)}'.`);
    }
    const val = rawMap[key];
    if (val === null || val === undefined) continue;
    const centsInt = parseStrictSafeIntCesta(val, `pmc[${key}]`, 0, Number.MAX_SAFE_INTEGER);
    if (centsInt > 0) {
      parsed[key] = BigInt(centsInt);
      keys.push(key);
    }
  }
  return { parsed, keys };
}

function resolvePmcExactCesta(pmcData, targetKey) {
  const { parsed, keys } = pmcData;
  if (keys.length === 0) return { cents: null, aliquota: null };
  if (Object.hasOwn(parsed, targetKey)) {
    return { cents: parsed[targetKey], aliquota: targetKey };
  }
  let maxScale = parseAsciiRateScaledCesta(targetKey).scale;
  for (const k of keys) {
    const s = parseAsciiRateScaledCesta(k).scale;
    if (s > maxScale) maxScale = s;
  }
  let bestKey = keys[0];
  let bestDiff = absDiffAsciiRateScaledCesta(keys[0], targetKey, maxScale);
  for (let i = 1; i < keys.length; i += 1) {
    const k = keys[i];
    const diff = absDiffAsciiRateScaledCesta(k, targetKey, maxScale);
    if (diff < bestDiff || (diff === bestDiff && compareAsciiRateCesta(k, bestKey) < 0)) {
      bestKey = k;
      bestDiff = diff;
    }
  }
  return { cents: parsed[bestKey], aliquota: bestKey };
}

function resolveChannelsCesta({ pfpb, cbaf, cesaf, ceaf }) {
  const canais = [];
  if (pfpb) canais.push("Farmácia Credenciada PFPB");
  if (cbaf) canais.push("UBS / CBAF");
  if (cesaf) canais.push("CESAF");
  if (ceaf) canais.push("CEAF / LME");
  if (canais.length === 0) {
    return { principal: "Varejo", disponiveis: ["Varejo"] };
  }
  return { principal: canais[0], disponiveis: canais };
}

function builtinPfpbIndexCesta(paramsBundle) {
  if (
    !Object.hasOwn(paramsBundle, "farmacia_popular_elenco") ||
    !isStrictPlainObjectCesta(paramsBundle.farmacia_popular_elenco) ||
    !Object.hasOwn(paramsBundle.farmacia_popular_elenco, "itens") ||
    !Array.isArray(paramsBundle.farmacia_popular_elenco.itens)
  ) {
    throw new TypeError(
      "Catálogo 'indexItems' ausente e 'paramsBundle.farmacia_popular_elenco.itens' inválido.",
    );
  }
  const seen = new Set();
  const rows = [];
  for (const item of paramsBundle.farmacia_popular_elenco.itens) {
    if (!isStrictPlainObjectCesta(item)) continue;
    const norm = foldCestaText(item.principio_ativo_norm);
    if (!norm || seen.has(norm)) continue;
    seen.add(norm);
    const first = norm[0];
    const shard = first >= "A" && first <= "Z" ? first : "0";
    rows.push([norm, String(item.principio_ativo), [], shard, FLAG_FARMACIA_POPULAR]);
  }
  return rows;
}

function compareLexAscii(a, b) {
  if (a < b) return -1;
  if (a > b) return 1;
  return 0;
}

function extractCmedComparisonCesta(detail, qDoses, targetRateKey) {
  const empty = {
    apresentacao_referencia: null,
    apresentacao_correspondencia: "indisponivel",
    pmc_referencia_produto: null,
    pmc_aliquota_usada: null,
    pmc_unitario_cents: null,
    menor_generico_produto: null,
    menor_generico_laboratorio: null,
    menor_generico_unitario_cents: null,
    tem_generico_em_cmed: false,
    observacao: null,
  };
  if (detail === null) return empty;

  const genericRegs = new Set();
  const anvisaRows = Object.hasOwn(detail, "a") ? detail.a : [];
  if (!Array.isArray(anvisaRows)) {
    throw new TypeError("Campo 'a' inválido no shard de medicamentos: esperado lista.");
  }
  for (const a of anvisaRows) {
    if (!Array.isArray(a) || a.length < 3) {
      throw new TypeError("Registro ANVISA inválido no shard de medicamentos.");
    }
    if (a.length > 5 && !isValidAnvisaStatusCesta(a[5])) continue;
    const catNorm = foldCestaText(a[1]);
    const reg = String(a[2]).trim();
    if (catNorm.includes("GENERIC") && reg) genericRegs.add(reg);
  }

  const cmedRaw = Object.hasOwn(detail, "c") ? detail.c : [];
  if (!Array.isArray(cmedRaw)) {
    throw new TypeError("Campo 'c' inválido no shard de medicamentos: esperado lista.");
  }
  if (cmedRaw.length === 0) return empty;

  const candidates = [];
  for (const row of cmedRaw) {
    if (!Array.isArray(row) || row.length < 6) {
      throw new TypeError("Registro CMED inválido no shard de medicamentos.");
    }
    const pmcData = parsePmcMapStrictCesta(row[5]);
    const { cents, aliquota } = resolvePmcExactCesta(pmcData, targetRateKey);
    if (cents === null || aliquota === null) continue;
    const produto = String(row[0]).trim();
    const apresentacao = String(row[1]).trim();
    const apresentacaoNorm = foldCestaText(apresentacao);
    const laboratorio = String(row[2]).trim();
    const numeroRegistro = String(row[3]).trim();
    const isGeneric = Boolean(numeroRegistro) && genericRegs.has(numeroRegistro);
    candidates.push({
      produto,
      produto_norm: foldCestaText(produto),
      apresentacao,
      apresentacao_norm: apresentacaoNorm,
      dose_tokens: extractDoseTokensCesta(apresentacaoNorm),
      laboratorio,
      numero_registro: numeroRegistro,
      pmc_cents: cents,
      aliquota_usada: `${aliquota}%`,
      is_generic: isGeneric,
    });
  }

  if (candidates.length === 0) return empty;

  let filtered;
  let correspondencia;
  if (qDoses.size > 0) {
    const doseMatched = candidates.filter((c) => doseSetEqualsCesta(c.dose_tokens, qDoses));
    if (doseMatched.length === 0) {
      return {
        ...empty,
        apresentacao_correspondencia: "concentracao_nao_encontrada",
        observacao:
          "Concentração/apresentação informada na consulta não foi localizada nas " +
          "entradas CMED deste princípio ativo; preços omitidos para evitar comparação " +
          "entre concentrações distintas.",
      };
    }
    filtered = doseMatched;
    correspondencia = "exata_concentracao";
  } else {
    filtered = candidates;
    correspondencia = "principio_ativo";
  }

  const byPres = new Map();
  for (const row of filtered) {
    if (!byPres.has(row.apresentacao_norm)) byPres.set(row.apresentacao_norm, []);
    byPres.get(row.apresentacao_norm).push(row);
  }

  const presKeys = Array.from(byPres.keys());
  presKeys.sort((ka, kb) => {
    const aHasGen = byPres.get(ka).some((r) => r.is_generic);
    const bHasGen = byPres.get(kb).some((r) => r.is_generic);
    if (aHasGen !== bHasGen) return aHasGen ? -1 : 1;
    return compareLexAscii(ka, kb);
  });
  const group = byPres.get(presKeys[0]);

  let pmcRef = group[0];
  for (let i = 1; i < group.length; i += 1) {
    const cand = group[i];
    if (
      cand.pmc_cents > pmcRef.pmc_cents ||
      (cand.pmc_cents === pmcRef.pmc_cents &&
        (compareLexAscii(cand.produto_norm, pmcRef.produto_norm) > 0 ||
          (cand.produto_norm === pmcRef.produto_norm &&
            compareLexAscii(cand.numero_registro, pmcRef.numero_registro) > 0)))
    ) {
      pmcRef = cand;
    }
  }

  const genericGroup = group.filter((r) => r.is_generic);
  let menorGen = null;
  if (genericGroup.length > 0) {
    menorGen = genericGroup[0];
    for (let i = 1; i < genericGroup.length; i += 1) {
      const cand = genericGroup[i];
      if (
        cand.pmc_cents < menorGen.pmc_cents ||
        (cand.pmc_cents === menorGen.pmc_cents &&
          (compareLexAscii(cand.produto_norm, menorGen.produto_norm) < 0 ||
            (cand.produto_norm === menorGen.produto_norm &&
              compareLexAscii(cand.numero_registro, menorGen.numero_registro) < 0)))
      ) {
        menorGen = cand;
      }
    }
  }

  return {
    apresentacao_referencia: pmcRef.apresentacao || null,
    apresentacao_correspondencia: correspondencia,
    pmc_referencia_produto: pmcRef.produto || null,
    pmc_aliquota_usada: pmcRef.aliquota_usada,
    pmc_unitario_cents: pmcRef.pmc_cents,
    menor_generico_produto: menorGen ? menorGen.produto : null,
    menor_generico_laboratorio: menorGen ? menorGen.laboratorio || null : null,
    menor_generico_unitario_cents: menorGen ? menorGen.pmc_cents : null,
    tem_generico_em_cmed: menorGen !== null,
    observacao: null,
  };
}

function fmtPairCesta(totalMes, mesesProjecaoBig) {
  if (totalMes === null) return [null, null];
  return [formatBrlFromCents(totalMes), formatBrlFromCents(totalMes * mesesProjecaoBig)];
}

export function planejarCestaMedicamentos(rawInput, options = {}) {
  if (!isStrictPlainObjectCesta(rawInput)) {
    throw new TypeError("Entrada inválida para planejarCestaMedicamentos.");
  }
  assertAllowedKeysCesta(rawInput, CESTA_INPUT_ALLOWED_KEYS, "planejarCestaMedicamentos");
  if (!Object.hasOwn(rawInput, "itens") || !Array.isArray(rawInput.itens)) {
    throw new TypeError("'itens' obrigatório e deve ser uma lista.");
  }
  if (rawInput.itens.length < 1 || rawInput.itens.length > 25) {
    throw new RangeError("'itens' deve conter entre 1 e 25 medicamentos.");
  }
  for (let idx = 0; idx < rawInput.itens.length; idx += 1) {
    const rawItem = rawInput.itens[idx];
    if (!isStrictPlainObjectCesta(rawItem)) {
      throw new TypeError(`Item ${idx} inválido em 'itens': esperado objeto simples.`);
    }
    assertAllowedKeysCesta(rawItem, CESTA_ITEM_ALLOWED_KEYS, `itens[${idx}]`);
  }
  assertZeroPii(rawInput);

  if (!isStrictPlainObjectCesta(options)) {
    throw new TypeError("Opções inválidas para planejarCestaMedicamentos.");
  }
  assertAllowedKeysCesta(options, CESTA_OPTIONS_ALLOWED_KEYS, "options");

  if (!Object.hasOwn(options, "paramsBundle") || !isStrictPlainObjectCesta(options.paramsBundle)) {
    throw new TypeError("'paramsBundle' obrigatório e deve ser objeto simples.");
  }
  const paramsBundle = options.paramsBundle;

  if (!Object.hasOwn(rawInput, "uf") || typeof rawInput.uf !== "string") {
    throw new TypeError("'uf' obrigatória e deve ser string.");
  }
  const uf = rawInput.uf;
  if (!CESTA_VALID_UFS.has(uf)) {
    throw new RangeError(`'uf' inválida: '${uf}'. Informe uma das 27 siglas oficiais em maiúsculas.`);
  }

  if (
    !Object.hasOwn(paramsBundle, "icms_uf") ||
    !isStrictPlainObjectCesta(paramsBundle.icms_uf) ||
    !Object.hasOwn(paramsBundle.icms_uf, "ufs") ||
    !isStrictPlainObjectCesta(paramsBundle.icms_uf.ufs) ||
    !Object.hasOwn(paramsBundle.icms_uf.ufs, uf) ||
    !isStrictPlainObjectCesta(paramsBundle.icms_uf.ufs[uf])
  ) {
    throw new RangeError(`Tabela 'icms_uf.ufs.${uf}' ausente ou inválida em paramsBundle.`);
  }
  const icmsInfo = paramsBundle.icms_uf.ufs[uf];
  if (
    !Object.hasOwn(icmsInfo, "cmed_aliquota_coluna") ||
    typeof icmsInfo.cmed_aliquota_coluna !== "string" ||
    !CESTA_NUMERIC_RATE_RE.test(icmsInfo.cmed_aliquota_coluna)
  ) {
    throw new RangeError(`'icms_uf.ufs.${uf}.cmed_aliquota_coluna' ausente ou inválida.`);
  }
  if (
    !Object.hasOwn(icmsInfo, "aliquota_pct") ||
    typeof icmsInfo.aliquota_pct !== "string" ||
    !CESTA_NUMERIC_RATE_RE.test(icmsInfo.aliquota_pct)
  ) {
    throw new RangeError(`'icms_uf.ufs.${uf}.aliquota_pct' ausente ou inválida.`);
  }
  const targetRateKey = icmsInfo.cmed_aliquota_coluna;
  const icmsUfPct = icmsInfo.aliquota_pct;

  const mesesProjecao =
    Object.hasOwn(rawInput, "meses_projecao") && rawInput.meses_projecao !== undefined
      ? parseStrictSafeIntCesta(rawInput.meses_projecao, "meses_projecao", 1, 24)
      : 12;
  const mesesBig = BigInt(mesesProjecao);

  if (!Object.hasOwn(rawInput, "itens") || !Array.isArray(rawInput.itens)) {
    throw new TypeError("'itens' obrigatório e deve ser uma lista.");
  }
  if (rawInput.itens.length < 1 || rawInput.itens.length > 25) {
    throw new RangeError("'itens' deve conter entre 1 e 25 medicamentos.");
  }

  let indexItems;
  if (
    Object.hasOwn(options, "indexItems") &&
    options.indexItems !== undefined &&
    options.indexItems !== null
  ) {
    if (!Array.isArray(options.indexItems)) {
      throw new TypeError("'indexItems' deve ser uma lista ou null.");
    }
    indexItems = options.indexItems;
  } else {
    indexItems = builtinPfpbIndexCesta(paramsBundle);
  }

  let shardByKey = null;
  if (
    Object.hasOwn(options, "shardByKey") &&
    options.shardByKey !== undefined &&
    options.shardByKey !== null
  ) {
    if (!isStrictPlainObjectCesta(options.shardByKey)) {
      throw new TypeError("'shardByKey' deve ser um objeto simples ou null.");
    }
    shardByKey = options.shardByKey;
  }

  if (
    !Object.hasOwn(paramsBundle, "canais_emergencia") ||
    !Array.isArray(paramsBundle.canais_emergencia) ||
    paramsBundle.canais_emergencia.length === 0
  ) {
    throw new TypeError(
      "'paramsBundle.canais_emergencia' obrigatório e deve ser lista não vazia.",
    );
  }
  const canaisEmergencia = paramsBundle.canais_emergencia;

  if (
    !Object.hasOwn(paramsBundle, "aviso_legal") ||
    typeof paramsBundle.aviso_legal !== "string" ||
    paramsBundle.aviso_legal.trim().length === 0
  ) {
    throw new TypeError("'paramsBundle.aviso_legal' obrigatório e deve ser string não vazia.");
  }
  const avisoLegal = paramsBundle.aviso_legal;

  const pfpbDoseMap = loadPfpbDoseMapCesta(paramsBundle);
  const groupedCanais = new Map(ROTEIRO_CANAL_ORDEM.map((c) => [c, []]));
  const groupedSeen = new Map(ROTEIRO_CANAL_ORDEM.map((c) => [c, new Set()]));
  const itensOut = [];

  let encontrados = 0;
  let naoEncontrados = 0;
  let gratuitos = 0;
  let comGenericoRegistrado = 0;
  let comGenerico = 0;
  let semGenerico = 0;
  let comPrecoCmed = 0;
  let semPrecoCmed = 0;
  let comPrecoPago = 0;
  let acimaPmc = 0;
  let excluidosSoma = 0;
  let refPaidCount = 0;
  let refPmcCount = 0;

  let sumPagoMes = 0n;
  let hasSumPago = false;
  let sumPmcMes = 0n;
  let hasSumPmc = false;
  let sumRefBaseMes = 0n;
  let hasSumRefBase = false;
  let sumGenMes = 0n;
  let hasSumGen = false;
  let sumSusMes = 0n;
  let hasSumSus = false;
  let sumEconGenMes = 0n;
  let hasSumEconGen = false;
  let sumEconSusMes = 0n;
  let hasSumEconSus = false;

  for (let idx = 0; idx < rawInput.itens.length; idx += 1) {
    const rawItem = rawInput.itens[idx];
    if (!isStrictPlainObjectCesta(rawItem)) {
      throw new TypeError(`Item ${idx} inválido em 'itens': esperado objeto simples.`);
    }
    assertAllowedKeysCesta(rawItem, CESTA_ITEM_ALLOWED_KEYS, `itens[${idx}]`);

    if (!Object.hasOwn(rawItem, "consulta") || typeof rawItem.consulta !== "string") {
      throw new TypeError(`'itens[${idx}].consulta' obrigatória e deve ser string.`);
    }
    if (CESTA_CTRL_CHAR_RE.test(rawItem.consulta)) {
      throw new RangeError(
        `'itens[${idx}].consulta' não pode conter caracteres de controle ASCII.`,
      );
    }
    const consulta = rawItem.consulta.trim();
    if (consulta.length < 2 || consulta.length > 120) {
      throw new RangeError(`'itens[${idx}].consulta' deve ter entre 2 e 120 caracteres.`);
    }

    if (!Object.hasOwn(rawItem, "caixas_por_mes")) {
      throw new TypeError(`'itens[${idx}].caixas_por_mes' obrigatório.`);
    }
    const caixas = parseStrictSafeIntCesta(
      rawItem.caixas_por_mes,
      `itens[${idx}].caixas_por_mes`,
      1,
      30,
    );
    const caixasBig = BigInt(caixas);

    const pagoUnitCents = Object.hasOwn(rawItem, "preco_referencia_pago_brl")
      ? parseStrictPrecoReferenciaCentsCesta(
          rawItem.preco_referencia_pago_brl,
          `itens[${idx}].preco_referencia_pago_brl`,
        )
      : null;

    const qNorm = foldCestaText(consulta);
    const qDoses = extractDoseTokensCesta(qNorm);

    const { matches, usedCoreWithoutSalt } = resolveStrictCestaMatches(qNorm, indexItems);

    const observacoes = [];

    if (matches.length === 0) {
      const refUnitCents = pagoUnitCents;
      const refFonte = pagoUnitCents !== null ? "preco_pago" : "indisponivel";
      const custoPagoMes = pagoUnitCents !== null ? pagoUnitCents * caixasBig : null;
      observacoes.push(
        "Medicamento não localizado com correspondência exata no catálogo offline; " +
          "não tratado como gratuito.",
      );

      const [pagoM, pagoP] = fmtPairCesta(custoPagoMes, mesesBig);
      const econZeroM = refUnitCents !== null ? formatBrlFromCents(0n) : null;

      itensOut.push({
        indice: idx,
        consulta,
        consulta_normalizada: qNorm,
        status: "nao_encontrado",
        caixas_por_mes: caixas,
        principio_ativo: null,
        principio_ativo_norm: null,
        shard_key: null,
        score: null,
        outros_principios_encontrados: [],
        apresentacao_referencia: null,
        apresentacao_correspondencia: "indisponivel",
        pmc_referencia_produto: null,
        pmc_aliquota_usada: null,
        pmc_unitario_brl: null,
        menor_generico_produto: null,
        menor_generico_laboratorio: null,
        menor_generico_unitario_brl: null,
        preco_referencia_pago_brl:
          pagoUnitCents !== null ? formatBrlFromCents(pagoUnitCents) : null,
        referencia_fonte: refFonte,
        alerta_acima_pmc: false,
        excesso_unitario_pmc_brl: null,
        excesso_mensal_pmc_brl: null,
        farmacia_popular_gratuito: false,
        rename_cbaf: false,
        rename_cesaf: false,
        rename_ceaf: false,
        eh_gratuito_sus_pfpb: false,
        tem_generico_registrado: false,
        canal_principal: "Não encontrado",
        canais_disponiveis: ["Não encontrado"],
        custo_mensal_referencia_pago_brl: pagoM,
        custo_projetado_referencia_pago_brl: pagoP,
        custo_mensal_pmc_brl: null,
        custo_projetado_pmc_brl: null,
        custo_mensal_menor_generico_brl: null,
        custo_projetado_menor_generico_brl: null,
        custo_mensal_sus_pfpb_brl: pagoM,
        custo_projetado_sus_pfpb_brl: pagoP,
        economia_mensal_generico_brl: econZeroM,
        economia_projetada_generico_brl: econZeroM,
        economia_mensal_sus_pfpb_brl: econZeroM,
        economia_projetada_sus_pfpb_brl: econZeroM,
        observacoes,
      });
      const missingKey = foldCestaText(consulta);
      if (!groupedSeen.get("Não encontrado").has(missingKey)) {
        groupedSeen.get("Não encontrado").add(missingKey);
        groupedCanais.get("Não encontrado").push(consulta);
      }
      naoEncontrados += 1;
      semPrecoCmed += 1;
      if (pagoUnitCents !== null) {
        comPrecoPago += 1;
        refPaidCount += 1;
        sumPagoMes += custoPagoMes;
        hasSumPago = true;
        sumRefBaseMes += custoPagoMes;
        hasSumRefBase = true;
        sumGenMes += custoPagoMes;
        hasSumGen = true;
        sumSusMes += custoPagoMes;
        hasSumSus = true;
        hasSumEconGen = true;
        hasSumEconSus = true;
      } else {
        excluidosSoma += 1;
      }
      continue;
    }

    const [topScore, topEntry] = matches[0];
    if (!Array.isArray(topEntry) || topEntry.length < 5) {
      throw new TypeError("Entrada de índice de medicamentos inválida: mínimo 5 campos esperados.");
    }
    const flags = parseStrictSafeIntCesta(
      topEntry[4],
      "indexEntry[4]",
      0,
      Number.MAX_SAFE_INTEGER,
    );
    const paNorm = String(topEntry[0]);
    const paLabel = String(topEntry[1]);
    const shardKey = String(topEntry[3]);

    if (usedCoreWithoutSalt) {
      observacoes.push(
        `Sal não especificado na consulta; confirme com o prescritor ou farmacêutico ` +
          `se a prescrição corresponde exatamente a '${paLabel}'.`,
      );
    }

    const outrosPrincipios = [];
    for (let m = 1; m < matches.length; m += 1) {
      const otherEntry = matches[m][1];
      if (foldCestaText(otherEntry[0]) !== foldCestaText(paNorm)) {
        outrosPrincipios.push(String(otherEntry[1]));
      }
    }
    if (outrosPrincipios.length > 0) {
      observacoes.push(
        "A consulta correspondeu a outros princípios ativos; não houve substituição entre " +
          "princípios ativos diferentes.",
      );
    }

    let detail = null;
    if (shardByKey !== null && Object.hasOwn(shardByKey, shardKey)) {
      const shardPayload = shardByKey[shardKey];
      if (shardPayload !== null && shardPayload !== undefined) {
        if (!isStrictPlainObjectCesta(shardPayload)) {
          throw new TypeError(`Shard '${shardKey}' inválido: esperado objeto.`);
        }
        const itemsMap = Object.hasOwn(shardPayload, "items") ? shardPayload.items : {};
        if (!isStrictPlainObjectCesta(itemsMap)) {
          throw new TypeError(`Campo 'items' inválido no shard '${shardKey}'.`);
        }
        if (
          Object.hasOwn(itemsMap, paNorm) &&
          itemsMap[paNorm] !== null &&
          itemsMap[paNorm] !== undefined
        ) {
          if (!isStrictPlainObjectCesta(itemsMap[paNorm])) {
            throw new TypeError(`Detalhe inválido para '${paNorm}' no shard '${shardKey}'.`);
          }
          detail = itemsMap[paNorm];
        }
      }
    }

    const cmedInfo = extractCmedComparisonCesta(detail, qDoses, targetRateKey);
    if (cmedInfo.observacao) observacoes.push(cmedInfo.observacao);

    const pmcUnitCents = cmedInfo.pmc_unitario_cents;
    const menorGenUnitCents = cmedInfo.menor_generico_unitario_cents;

    let pfpb = Boolean(flags & FLAG_FARMACIA_POPULAR);
    if (pfpb && qDoses.size > 0) {
      const allowedPfpbDoses = pfpbDoseMap.get(foldCestaText(paNorm));
      if (
        allowedPfpbDoses &&
        allowedPfpbDoses.length > 0 &&
        !allowedPfpbDoses.some((ds) => doseSetEqualsCesta(ds, qDoses))
      ) {
        pfpb = false;
        observacoes.push(
          "A concentração informada não consta no elenco gratuito do Programa Farmácia " +
            "Popular do Brasil para este princípio ativo.",
        );
      }
    }
    const cbaf = Boolean(flags & FLAG_RENAME_CBAF);
    const cesaf = Boolean(flags & FLAG_RENAME_CESAF);
    const ceaf = Boolean(flags & FLAG_RENAME_CEAF);
    const ehGratuito = pfpb || cbaf || cesaf || ceaf;
    const { principal: canalPrincipal, disponiveis: canaisDisponiveis } = resolveChannelsCesta({
      pfpb,
      cbaf,
      cesaf,
      ceaf,
    });
    const temGenRegistrado = Boolean(flags & FLAG_TEM_GENERICO) || cmedInfo.tem_generico_em_cmed;

    if (canaisDisponiveis.length > 1) {
      observacoes.push(
        `Disponível em múltiplos canais públicos (${canaisDisponiveis.join(", ")}); ` +
          `canal principal selecionado: ${canalPrincipal}.`,
      );
    }
    if (pmcUnitCents !== null && menorGenUnitCents === null) {
      observacoes.push(
        "Nenhum medicamento genérico precificado localizado para o mesmo princípio ativo e " +
          "apresentação; cenário de genérico mantém referência CMED/paga.",
      );
    }

    let refUnitCents = null;
    let refFonte = "indisponivel";
    if (pagoUnitCents !== null) {
      refUnitCents = pagoUnitCents;
      refFonte = "preco_pago";
    } else if (pmcUnitCents !== null) {
      refUnitCents = pmcUnitCents;
      refFonte = "teto_cmed_pmc";
    }

    const alertaAcimaPmc =
      pagoUnitCents !== null && pmcUnitCents !== null && pagoUnitCents > pmcUnitCents;
    const excessoUnitCents = alertaAcimaPmc ? pagoUnitCents - pmcUnitCents : null;
    const excessoMesCents = excessoUnitCents !== null ? excessoUnitCents * caixasBig : null;
    if (alertaAcimaPmc) {
      observacoes.push(
        `ALERTA: preço pago informado está ${formatBrlFromCents(excessoUnitCents)}/caixa ` +
          `acima do teto legal PMC da UF ${uf}.`,
      );
    }

    const custoPagoMes = pagoUnitCents !== null ? pagoUnitCents * caixasBig : null;
    const custoPmcMes = pmcUnitCents !== null ? pmcUnitCents * caixasBig : null;
    const custoRefBaseMes = refUnitCents !== null ? refUnitCents * caixasBig : null;
    const custoGenOnlyMes = menorGenUnitCents !== null ? menorGenUnitCents * caixasBig : null;

    // Invariante contábil: total_referencia_base - total_cenario == economia.
    let genScenarioMes = null;
    let econGenMes = null;
    if (refUnitCents !== null) {
      const altGenUnit = menorGenUnitCents !== null ? menorGenUnitCents : refUnitCents;
      const effGenUnit = altGenUnit < refUnitCents ? altGenUnit : refUnitCents;
      genScenarioMes = effGenUnit * caixasBig;
      econGenMes = (refUnitCents - effGenUnit) * caixasBig;
    }

    let susScenarioMes = null;
    let econSusMes = null;
    if (ehGratuito) {
      susScenarioMes = 0n;
      econSusMes = refUnitCents !== null ? refUnitCents * caixasBig : null;
    } else if (refUnitCents !== null) {
      const altSusUnit = menorGenUnitCents !== null ? menorGenUnitCents : refUnitCents;
      const effSusUnit = altSusUnit < refUnitCents ? altSusUnit : refUnitCents;
      susScenarioMes = effSusUnit * caixasBig;
      econSusMes = (refUnitCents - effSusUnit) * caixasBig;
    }

    const [pagoM, pagoP] = fmtPairCesta(custoPagoMes, mesesBig);
    const [pmcM, pmcP] = fmtPairCesta(custoPmcMes, mesesBig);
    const [genM, genP] = fmtPairCesta(custoGenOnlyMes, mesesBig);
    const [susM, susP] = fmtPairCesta(susScenarioMes, mesesBig);
    const [econGenM, econGenP] = fmtPairCesta(econGenMes, mesesBig);
    const [econSusM, econSusP] = fmtPairCesta(econSusMes, mesesBig);

    itensOut.push({
      indice: idx,
      consulta,
      consulta_normalizada: qNorm,
      status: "encontrado",
      caixas_por_mes: caixas,
      principio_ativo: paLabel,
      principio_ativo_norm: paNorm,
      shard_key: shardKey,
      score: topScore,
      outros_principios_encontrados: outrosPrincipios,
      apresentacao_referencia: cmedInfo.apresentacao_referencia,
      apresentacao_correspondencia: cmedInfo.apresentacao_correspondencia,
      pmc_referencia_produto: cmedInfo.pmc_referencia_produto,
      pmc_aliquota_usada: cmedInfo.pmc_aliquota_usada,
      pmc_unitario_brl: pmcUnitCents !== null ? formatBrlFromCents(pmcUnitCents) : null,
      menor_generico_produto: cmedInfo.menor_generico_produto,
      menor_generico_laboratorio: cmedInfo.menor_generico_laboratorio,
      menor_generico_unitario_brl:
        menorGenUnitCents !== null ? formatBrlFromCents(menorGenUnitCents) : null,
      preco_referencia_pago_brl:
        pagoUnitCents !== null ? formatBrlFromCents(pagoUnitCents) : null,
      referencia_fonte: refFonte,
      alerta_acima_pmc: alertaAcimaPmc,
      excesso_unitario_pmc_brl:
        excessoUnitCents !== null ? formatBrlFromCents(excessoUnitCents) : null,
      excesso_mensal_pmc_brl: excessoMesCents !== null ? formatBrlFromCents(excessoMesCents) : null,
      farmacia_popular_gratuito: pfpb,
      rename_cbaf: cbaf,
      rename_cesaf: cesaf,
      rename_ceaf: ceaf,
      eh_gratuito_sus_pfpb: ehGratuito,
      tem_generico_registrado: temGenRegistrado,
      canal_principal: canalPrincipal,
      canais_disponiveis: canaisDisponiveis,
      custo_mensal_referencia_pago_brl: pagoM,
      custo_projetado_referencia_pago_brl: pagoP,
      custo_mensal_pmc_brl: pmcM,
      custo_projetado_pmc_brl: pmcP,
      custo_mensal_menor_generico_brl: genM,
      custo_projetado_menor_generico_brl: genP,
      custo_mensal_sus_pfpb_brl: susM,
      custo_projetado_sus_pfpb_brl: susP,
      economia_mensal_generico_brl: econGenM,
      economia_projetada_generico_brl: econGenP,
      economia_mensal_sus_pfpb_brl: econSusM,
      economia_projetada_sus_pfpb_brl: econSusP,
      observacoes,
    });

    const label = paLabel || consulta;
    const labelKey = foldCestaText(label);
    if (!groupedSeen.get(canalPrincipal).has(labelKey)) {
      groupedSeen.get(canalPrincipal).add(labelKey);
      groupedCanais.get(canalPrincipal).push(label);
    }
    encontrados += 1;
    if (temGenRegistrado) comGenericoRegistrado += 1;
    if (menorGenUnitCents !== null) comGenerico += 1;
    else semGenerico += 1;
    if (ehGratuito) gratuitos += 1;
    if (pmcUnitCents !== null) comPrecoCmed += 1;
    else semPrecoCmed += 1;
    if (pagoUnitCents !== null) comPrecoPago += 1;
    if (alertaAcimaPmc) acimaPmc += 1;
    if (susScenarioMes === null) excluidosSoma += 1;
    if (refFonte === "preco_pago") refPaidCount += 1;
    if (refFonte === "teto_cmed_pmc") refPmcCount += 1;

    if (custoPagoMes !== null) {
      sumPagoMes += custoPagoMes;
      hasSumPago = true;
    }
    if (custoPmcMes !== null) {
      sumPmcMes += custoPmcMes;
      hasSumPmc = true;
    }
    if (custoRefBaseMes !== null) {
      sumRefBaseMes += custoRefBaseMes;
      hasSumRefBase = true;
    }
    if (genScenarioMes !== null) {
      sumGenMes += genScenarioMes;
      hasSumGen = true;
    }
    if (susScenarioMes !== null) {
      sumSusMes += susScenarioMes;
      hasSumSus = true;
    }
    if (econGenMes !== null) {
      sumEconGenMes += econGenMes;
      hasSumEconGen = true;
    }
    if (econSusMes !== null) {
      sumEconSusMes += econSusMes;
      hasSumEconSus = true;
    }
  }

  let baseCalculo = "indisponivel";
  if (refPaidCount > 0 && refPmcCount > 0) baseCalculo = "misto";
  else if (refPaidCount > 0) baseCalculo = "preco_pago";
  else if (refPmcCount > 0) baseCalculo = "teto_cmed_pmc";

  const [totPagoM, totPagoP] = fmtPairCesta(hasSumPago ? sumPagoMes : null, mesesBig);
  const [totPmcM, totPmcP] = fmtPairCesta(hasSumPmc ? sumPmcMes : null, mesesBig);
  const [totRefM, totRefP] = fmtPairCesta(hasSumRefBase ? sumRefBaseMes : null, mesesBig);
  const [totGenM, totGenP] = fmtPairCesta(hasSumGen ? sumGenMes : null, mesesBig);
  const [totSusM, totSusP] = fmtPairCesta(hasSumSus ? sumSusMes : null, mesesBig);
  const [econGenTotM, econGenTotP] = fmtPairCesta(hasSumEconGen ? sumEconGenMes : null, mesesBig);
  const [econSusTotM, econSusTotP] = fmtPairCesta(hasSumEconSus ? sumEconSusMes : null, mesesBig);

  const roteiroCanais = [];
  for (const canal of ROTEIRO_CANAL_ORDEM) {
    const itemsList = groupedCanais.get(canal);
    if (itemsList.length > 0) {
      roteiroCanais.push({
        canal,
        gratuito_sus_pfpb: CESTA_FREE_CHANNELS.has(canal),
        orientacao: CESTA_CANAL_ORIENTACOES[canal],
        itens: itemsList,
        quantidade_itens: itemsList.length,
      });
    }
  }

  const notaPartes = [];
  if (baseCalculo === "teto_cmed_pmc") {
    notaPartes.push(
      "Economia máxima teórica calculada sobre o teto legal CMED (PMC da UF), " +
        "que não é preço obrigatório de venda no varejo.",
    );
  } else if (baseCalculo === "misto") {
    notaPartes.push(
      "Base mista: usa o preço pago informado onde disponível e o teto legal CMED (PMC) " +
        "nos demais itens precificados (economia máxima teórica para estes).",
    );
  } else if (baseCalculo === "preco_pago") {
    notaPartes.push("Economia calculada exclusivamente sobre os preços pagos informados.");
  } else {
    notaPartes.push(
      "Sem preços de referência (pago ou CMED) disponíveis para estimar economia monetária.",
    );
  }
  notaPartes.push(
    "Valores de economia são limitados ao mínimo de R$ 0,00 quando a alternativa não é " +
      "mais barata que a referência. Itens sem preço não são tratados como R$ 0,00.",
  );
  if (semPrecoCmed > 0) {
    notaPartes.push(`${semPrecoCmed} item(ns) sem preço PMC CMED localizado.`);
  }
  if (comGenericoRegistrado > comGenerico) {
    const diffGen = comGenericoRegistrado - comGenerico;
    notaPartes.push(
      `${diffGen} item(ns) com genérico registrado na ANVISA sem preço genérico ` +
        "localizado para a apresentação/UF.",
    );
  }
  if (excluidosSoma > 0) {
    notaPartes.push(
      `${excluidosSoma} item(ns) excluído(s) da soma de custo por ausência de preço ` +
        "e de canal gratuito.",
    );
  }

  const resumo =
    `Cesta com ${rawInput.itens.length} item(ns) para UF ${uf} ` +
    `(ICMS modal ${icmsUfPct}%, projeção de ${mesesProjecao} mês(es)): ` +
    `${encontrados} encontrado(s), ${gratuitos} elegível(is) a canal gratuito SUS/PFPB, ` +
    `${acimaPmc} acima do teto PMC.`;

  return {
    uf,
    icms_uf_pct: icmsUfPct,
    cmed_aliquota_coluna: targetRateKey,
    meses_projecao: mesesProjecao,
    total_itens: rawInput.itens.length,
    itens_encontrados: encontrados,
    itens_nao_encontrados: naoEncontrados,
    itens_gratuitos_sus_pfpb: gratuitos,
    itens_com_generico_registrado: comGenericoRegistrado,
    itens_com_generico: comGenerico,
    itens_sem_generico: semGenerico,
    itens_com_preco_cmed: comPrecoCmed,
    itens_sem_preco_cmed: semPrecoCmed,
    itens_com_preco_pago: comPrecoPago,
    itens_acima_pmc: acimaPmc,
    itens_excluidos_soma_custo: excluidosSoma,
    base_calculo_economia: baseCalculo,
    total_mensal_referencia_pago_brl: totPagoM,
    total_projetado_referencia_pago_brl: totPagoP,
    total_mensal_pmc_brl: totPmcM,
    total_projetado_pmc_brl: totPmcP,
    total_mensal_referencia_base_brl: totRefM,
    total_projetado_referencia_base_brl: totRefP,
    total_mensal_menor_generico_brl: totGenM,
    total_projetado_menor_generico_brl: totGenP,
    total_mensal_sus_pfpb_brl: totSusM,
    total_projetado_sus_pfpb_brl: totSusP,
    economia_mensal_generico_brl: econGenTotM,
    economia_projetada_generico_brl: econGenTotP,
    economia_mensal_sus_pfpb_brl: econSusTotM,
    economia_projetada_sus_pfpb_brl: econSusTotP,
    nota_economia: notaPartes.join(" "),
    itens: itensOut,
    roteiro_canais: roteiroCanais,
    resumo,
    aviso_nao_substituicao: AVISO_NAO_SUBSTITUICAO,
    citacoes: CESTA_CITATIONS,
    canais_emergencia: canaisEmergencia,
    aviso_legal: avisoLegal,
  };
}

// ============================================================================
// Importação Excepcional PF (WBS 6.4 — RDC 81/2008, 488/2021, 660/2022, RFB)
// ============================================================================

export const AVISO_ETICO_IMPORTACAO_PF =
  "Aviso ético: este resultado tem caráter estritamente administrativo e aduaneiro. " +
  "Não recomenda uso de medicamento ou substância, terapia, marca, fabricante, " +
  "fornecedor, intermediário ou importador comercial.";

const IMPORTACAO_URL_ANVISA_IMP =
  "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/importacao-de-medicamentos";
const IMPORTACAO_URL_ANVISA_CANNABIS =
  "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/controlados/cannabis";
const IMPORTACAO_URL_ANVISA_CTRL =
  "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/controlados";
const IMPORTACAO_URL_GOVBR_CANNABIS =
  "https://www.gov.br/pt-br/servicos/solicitar-autorizacao-para-importacao-excepcional-" +
  "de-produtos-a-base-de-canabidiol";
const IMPORTACAO_URL_RFB =
  "https://www.gov.br/receitafederal/pt-br/assuntos/aduana-e-comercio-exterior/" +
  "manuais/remessas-postal-e-expressa/como-importar-medicamentos";
const IMPORTACAO_URL_FALABR = "https://falabr.cgu.gov.br/";
const IMPORTACAO_URL_DL1804 = "https://www.planalto.gov.br/ccivil_03/decreto-lei/del1804.htm";

const IMPORTACAO_ALLOWED_KEYS = new Set([
  "categoria_produto",
  "modalidade_transporte",
  "valor_estimado_usd",
  "destino_uso",
  "possui_prescricao_valida",
  "possui_autorizacao_anvisa",
  "data_emissao_autorizacao_cannabis",
  "data_referencia",
  "competencia",
]);
const IMPORTACAO_CATEGORIAS = new Set([
  "medicamento_sem_registro",
  "substancia_controlada_344",
  "derivado_cannabis_rdc660",
]);
const IMPORTACAO_MODALIDADES = new Set(["remessa_expressa_ou_postal", "bagagem_acompanhada"]);
const IMPORTACAO_DESTINOS = new Set(["uso_proprio_ou_individual", "unidade_saude_pj"]);
const IMPORTACAO_CTRL_RE = /[\x00-\x1f\x7f]/;
const IMPORTACAO_ASCII_DEC_RE = /^[+-]?[0-9]+(?:[.,][0-9]+)?$/;
const IMPORTACAO_ISO_DATE_RE = /^([0-9]{4})-([0-9]{2})-([0-9]{2})$/;
const IMPORTACAO_BR_DATE_RE = /^([0-9]{2})\/([0-9]{2})\/([0-9]{4})$/;
const IMPORTACAO_MAX_USD_CENTS = 100000000n; // US$ 1.000.000,00
const IMPORTACAO_MIN_YEAR = 1900;
const IMPORTACAO_MAX_YEAR = 9998;

function isObjectProtoOnly(val) {
  if (val === null || typeof val !== "object" || Array.isArray(val)) return false;
  return Object.getPrototypeOf(val) === Object.prototype;
}

function assertObjectProtoKeys(obj, allowedSet, label) {
  if (!isObjectProtoOnly(obj)) {
    throw new TypeError(`${label} deve ser objeto simples com Object.prototype.`);
  }
  const ownKeys = Reflect.ownKeys(obj);
  for (let i = 0; i < ownKeys.length; i += 1) {
    const key = ownKeys[i];
    if (typeof key === "symbol") {
      throw new TypeError(`Chave Symbol não permitida em ${label}: ${String(key)}.`);
    }
    if (!allowedSet.has(key)) {
      throw new Error(`Campo desconhecido em ${label}: '${key}'.`);
    }
  }
}

function isLeapYearImp(year) {
  return (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
}

function daysInMonthImp(year, month) {
  if (month === 2) return isLeapYearImp(year) ? 29 : 28;
  if (month === 4 || month === 6 || month === 9 || month === 11) return 30;
  return 31;
}

function parseStrictIsoOrBrDateImp(value, fieldName) {
  if (value === undefined || value === null) return null;
  if (typeof value !== "string") {
    throw new TypeError(`'${fieldName}' deve ser string no formato AAAA-MM-DD ou dd/mm/aaaa.`);
  }
  if (IMPORTACAO_CTRL_RE.test(value)) {
    throw new ValueErrorImp(`'${fieldName}' não pode conter caracteres de controle ASCII.`);
  }
  let yyyyStr;
  let mmStr;
  let ddStr;
  const isoM = IMPORTACAO_ISO_DATE_RE.exec(value);
  if (isoM) {
    [, yyyyStr, mmStr, ddStr] = isoM;
  } else {
    const brM = IMPORTACAO_BR_DATE_RE.exec(value);
    if (!brM) {
      throw new RangeError(
        `'${fieldName}' deve seguir formato estrito AAAA-MM-DD ou dd/mm/aaaa sem espaços extras.`,
      );
    }
    [, ddStr, mmStr, yyyyStr] = brM;
  }
  const year = Number(yyyyStr);
  const month = Number(mmStr);
  const day = Number(ddStr);
  if (year < IMPORTACAO_MIN_YEAR || year > IMPORTACAO_MAX_YEAR) {
    throw new RangeError(
      `'${fieldName}' deve estar entre os anos ${IMPORTACAO_MIN_YEAR} e ${IMPORTACAO_MAX_YEAR}.`,
    );
  }
  if (month < 1 || month > 12 || day < 1 || day > daysInMonthImp(year, month)) {
    throw new RangeError(`Data civil inválida em '${fieldName}': '${value}'.`);
  }
  const iso = `${yyyyStr}-${mmStr}-${ddStr}`;
  const epochDays = Math.floor(Date.UTC(year, month - 1, day) / 86400000);
  return { year, month, day, iso, epochDays };
}

function ValueErrorImp(msg) {
  return new RangeError(msg);
}

function addYearsFeb29ToFeb28Imp(origin, years) {
  const targetYear = origin.year + years;
  const targetDay =
    origin.month === 2 && origin.day === 29 && !isLeapYearImp(targetYear) ? 28 : origin.day;
  const yyyy = String(targetYear).padStart(4, "0");
  const mm = String(origin.month).padStart(2, "0");
  const dd = String(targetDay).padStart(2, "0");
  const epochDays = Math.floor(Date.UTC(targetYear, origin.month - 1, targetDay) / 86400000);
  return { year: targetYear, month: origin.month, day: targetDay, iso: `${yyyy}-${mm}-${dd}`, epochDays };
}

function parseStrictUsdCentsImp(value) {
  if (value === undefined || value === null) return null;
  if (typeof value === "boolean") {
    throw new TypeError("'valor_estimado_usd' não aceita valor booleano.");
  }
  if (typeof value === "number") {
    if (!Number.isInteger(value) || !Number.isSafeInteger(value)) {
      throw new TypeError(
        "'valor_estimado_usd' não aceita float/não-inteiro; use inteiro exato ou string ASCII.",
      );
    }
    if (Object.is(value, -0) || value < 0) {
      throw new RangeError("'valor_estimado_usd' não aceita valor negativo ou -0.");
    }
    const cents = BigInt(value) * 100n;
    if (cents > IMPORTACAO_MAX_USD_CENTS) {
      throw new RangeError("'valor_estimado_usd' não pode exceder US$ 1.000.000,00.");
    }
    return cents;
  }
  if (typeof value === "bigint") {
    if (value < 0n) {
      throw new RangeError("'valor_estimado_usd' não pode ser negativo.");
    }
    const cents = value * 100n;
    if (cents > IMPORTACAO_MAX_USD_CENTS) {
      throw new RangeError("'valor_estimado_usd' não pode exceder US$ 1.000.000,00.");
    }
    return cents;
  }
  if (typeof value === "string") {
    if (IMPORTACAO_CTRL_RE.test(value)) {
      throw new RangeError("'valor_estimado_usd' não pode conter caracteres de controle ASCII.");
    }
    if (!IMPORTACAO_ASCII_DEC_RE.test(value)) {
      throw new RangeError(
        "'valor_estimado_usd' deve seguir formato decimal ASCII estrito (ex.: '150.00' ou '150,00').",
      );
    }
    if (value.startsWith("-")) {
      throw new RangeError("'valor_estimado_usd' não aceita valor negativo ou -0.");
    }
    const unsigned = value.startsWith("+") ? value.slice(1) : value;
    const normalized = unsigned.replace(",", ".");
    const parts = normalized.split(".");
    const intPart = parts[0];
    const fracPart = parts.length > 1 ? parts[1] : "";
    if (fracPart.length > 2) {
      throw new RangeError(
        "'valor_estimado_usd' aceita no máximo 2 casas decimais (centavos exatos).",
      );
    }
    const cents = BigInt(intPart) * 100n + BigInt(fracPart.padEnd(2, "0"));
    if (cents > IMPORTACAO_MAX_USD_CENTS) {
      throw new RangeError("'valor_estimado_usd' não pode exceder US$ 1.000.000,00.");
    }
    return cents;
  }
  throw new TypeError("'valor_estimado_usd' deve ser inteiro, string ASCII ou null.");
}

function formatUsdFromCentsImp(cents) {
  const neg = cents < 0n;
  const absCents = neg ? -cents : cents;
  const whole = absCents / 100n;
  const frac = absCents % 100n;
  const wholeFormatted = whole.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ".");
  const fracStr = frac.toString().padStart(2, "0");
  return `${neg ? "-" : ""}US$ ${wholeFormatted},${fracStr}`;
}

function parseStrictBoolImp(obj, key, defaultVal) {
  if (!Object.hasOwn(obj, key) || obj[key] === undefined) return defaultVal;
  if (typeof obj[key] !== "boolean") {
    throw new TypeError(`'${key}' deve ser booleano (true/false).`);
  }
  return obj[key];
}

function parseStrictPosIntImp(val, label) {
  if (typeof val !== "number" || !Number.isSafeInteger(val) || val <= 0 || Object.is(val, -0)) {
    throw new RangeError(`${label} deve ser inteiro estritamente positivo.`);
  }
  return val;
}

function resolveImportacaoParamsStrict(paramsBundle, competenciaInput) {
  if (!isObjectProtoOnly(paramsBundle)) {
    throw new TypeError("'paramsBundle' inválido: esperado objeto simples com Object.prototype.");
  }
  if (!Object.hasOwn(paramsBundle, "parametros") || !isObjectProtoOnly(paramsBundle.parametros)) {
    throw new TypeError("'paramsBundle.parametros' obrigatório e deve ser objeto simples.");
  }
  let targetComp;
  if (competenciaInput !== undefined && competenciaInput !== null) {
    if (
      typeof competenciaInput !== "string" ||
      !competenciaInput ||
      IMPORTACAO_CTRL_RE.test(competenciaInput)
    ) {
      throw new RangeError("'competencia' inválida; informe uma versão normativa válida.");
    }
    if (!Object.hasOwn(paramsBundle.parametros, competenciaInput)) {
      const avail = Object.keys(paramsBundle.parametros).sort().join(", ");
      throw new RangeError(
        `Competência normativa inválida: '${competenciaInput}'. Disponíveis: ${avail}.`,
      );
    }
    targetComp = competenciaInput;
  } else {
    if (
      !Object.hasOwn(paramsBundle, "default_competencia") ||
      typeof paramsBundle.default_competencia !== "string" ||
      !Object.hasOwn(paramsBundle.parametros, paramsBundle.default_competencia)
    ) {
      throw new TypeError("'paramsBundle.default_competencia' ausente ou inválida.");
    }
    targetComp = paramsBundle.default_competencia;
  }

  const compObj = paramsBundle.parametros[targetComp];
  if (!isObjectProtoOnly(compObj)) {
    throw new TypeError(`Parâmetros para competência '${targetComp}' inválidos.`);
  }
  if (!Object.hasOwn(compObj, "meta") || !isObjectProtoOnly(compObj.meta)) {
    throw new TypeError(`'meta' ausente para competência '${targetComp}'.`);
  }
  const meta = compObj.meta;
  if (
    !Object.hasOwn(meta, "version") ||
    typeof meta.version !== "string" ||
    !meta.version.trim()
  ) {
    throw new TypeError(`'meta.version' inválida para competência '${targetComp}'.`);
  }
  if (!Object.hasOwn(meta, "provisional") || typeof meta.provisional !== "boolean") {
    throw new TypeError(`'meta.provisional' deve ser booleano para competência '${targetComp}'.`);
  }
  if (!Object.hasOwn(compObj, "importacao_pf") || !isObjectProtoOnly(compObj.importacao_pf)) {
    throw new TypeError(
      `'importacao_pf' ausente ou inválido nos parâmetros da competência '${targetComp}'.`,
    );
  }
  const ip = compObj.importacao_pf;
  if (
    !Object.hasOwn(ip, "validade_autorizacao_cannabis_anos") ||
    !Object.hasOwn(ip, "limite_aliquota_zero_ii_usd") ||
    !Object.hasOwn(ip, "legal_basis")
  ) {
    throw new TypeError(`Seção 'importacao_pf' incompleta para competência '${targetComp}'.`);
  }
  const validadeAnos = parseStrictPosIntImp(
    ip.validade_autorizacao_cannabis_anos,
    "importacao_pf.validade_autorizacao_cannabis_anos",
  );
  const limiteUsd = parseStrictPosIntImp(
    ip.limite_aliquota_zero_ii_usd,
    "importacao_pf.limite_aliquota_zero_ii_usd",
  );
  if (typeof ip.legal_basis !== "string" || !ip.legal_basis.trim()) {
    throw new TypeError("importacao_pf.legal_basis deve ser string não vazia.");
  }
  if (
    !Object.hasOwn(paramsBundle, "canais_emergencia") ||
    !Array.isArray(paramsBundle.canais_emergencia) ||
    paramsBundle.canais_emergencia.length === 0
  ) {
    throw new TypeError("'paramsBundle.canais_emergencia' deve ser lista não vazia.");
  }
  if (
    !Object.hasOwn(paramsBundle, "aviso_legal") ||
    typeof paramsBundle.aviso_legal !== "string" ||
    !paramsBundle.aviso_legal.trim()
  ) {
    throw new TypeError("'paramsBundle.aviso_legal' deve ser string não vazia.");
  }

  return {
    versaoParametros: meta.version,
    provisional: meta.provisional,
    validadeAnos,
    limiteUsd,
    notaMonitoramentoNormativo: formatNotaMonitoramento(compObj, "cp_anvisa_1439_2026"),
    canaisEmergencia: paramsBundle.canais_emergencia,
    avisoLegal: paramsBundle.aviso_legal,
  };
}

function buildImportacaoCitations(validadeAnos) {
  const unidadeAnos = validadeAnos === 1 ? "ano" : "anos";
  return [
    {
      norma: "RDC ANVISA nº 81/2008",
      dispositivo: "Capítulo XII (Importação excepcional por pessoa física para uso próprio)",
      url_oficial: IMPORTACAO_URL_ANVISA_IMP,
      resumo:
        "Regulamento técnico de bens e produtos importados para fins de vigilância sanitária; Capítulo XII disciplina a importação para uso próprio/individual por pessoa física. Em 30/11/2026 foi aberta a Consulta Pública ANVISA nº 1.439/2026 (proposta ainda em consulta pública, não vigente).",
    },
    {
      norma: "RDC ANVISA nº 488/2021",
      dispositivo: "Importação por unidade de saúde / pessoa jurídica",
      url_oficial: IMPORTACAO_URL_ANVISA_IMP,
      resumo:
        "Disciplina importação excepcional de produtos sem registro por unidades de saúde e pessoas jurídicas; não pode ser roteada indistintamente pelo canal PF.",
    },
    {
      norma: "RDC ANVISA nº 660/2022",
      dispositivo: `Art. 5º, § 3º (lista simplificada) e art. 8º (cadastro válido por ${validadeAnos} ${unidadeAnos})`,
      url_oficial: IMPORTACAO_URL_ANVISA_CANNABIS,
      resumo:
        "Define critérios para importação excepcional de produto derivado de Cannabis por pessoa física para uso próprio, com cadastro eletrônico gov.br e vedação à importação de planta in natura, partes da planta ou flores.",
    },
    {
      norma: "Portaria SVS/MS nº 344/1998",
      dispositivo: "Controle especial e autorização prévia sanitária",
      url_oficial: IMPORTACAO_URL_ANVISA_CTRL,
      resumo:
        "Exige autorização prévia excepcional da ANVISA antes do embarque para substâncias e medicamentos sujeitos a controle especial.",
    },
    {
      norma: "Decreto-Lei nº 1.804/1980",
      dispositivo: "Art. 2º, II (Regime de Tributação Simplificada — RTS)",
      url_oficial: IMPORTACAO_URL_DL1804,
      resumo:
        "Base legal do Regime de Tributação Simplificada para remessas postais e expressas destinadas a pessoa física.",
    },
    {
      norma: "Portaria MF nº 156/1999",
      dispositivo: "Redação das Portarias MF nº 1.086/2024 e nº 1.342/2026",
      url_oficial: IMPORTACAO_URL_RFB,
      resumo:
        "Prevê alíquota de 0% de Imposto de Importação (II) para medicamentos importados por remessa postal ou expressa para uso humano próprio/individual.",
    },
    {
      norma: "IN RFB nº 1.737/2017",
      dispositivo: "Tratamento tributário e controle aduaneiro de remessas internacionais",
      url_oficial: IMPORTACAO_URL_RFB,
      resumo:
        "Regulamenta despacho aduaneiro de remessas expressas e postais, incluindo apresentação de receita médica e comprovação de uso individual.",
    },
    {
      norma: "IN RFB nº 1.059/2010",
      dispositivo: "Bagagem acompanhada de viajante",
      url_oficial: IMPORTACAO_URL_RFB,
      resumo:
        "Disciplina controles aduaneiros sobre bens trazidos em bagagem acompanhada, distintos da regra postal/aérea de alíquota zero para remessas.",
    },
    {
      norma: "Receita Federal — Como importar medicamentos?",
      dispositivo: "Guia oficial e canal Fala.BR (Ouvidoria RFB)",
      url_oficial: IMPORTACAO_URL_RFB,
      resumo:
        "Orienta comprovação de uso próprio/individual, exclusões (veterinário, suplementos e cosméticos) e contestação no Fala.BR em caso de devolução indevida antes da reexportação física.",
    },
  ];
}

export function avaliarImportacaoExcepcionalPf(rawInput, paramsBundle) {
  assertObjectProtoKeys(rawInput, IMPORTACAO_ALLOWED_KEYS, "avaliarImportacaoExcepcionalPf");
  assertZeroPii(rawInput);

  const compRaw = Object.hasOwn(rawInput, "competencia") ? rawInput.competencia : null;
  const p = resolveImportacaoParamsStrict(paramsBundle, compRaw);

  if (
    !Object.hasOwn(rawInput, "categoria_produto") ||
    typeof rawInput.categoria_produto !== "string" ||
    !IMPORTACAO_CATEGORIAS.has(rawInput.categoria_produto)
  ) {
    throw new RangeError(
      "'categoria_produto' inválida. Use 'medicamento_sem_registro', 'substancia_controlada_344' ou 'derivado_cannabis_rdc660'.",
    );
  }
  const categoriaProduto = rawInput.categoria_produto;

  if (
    !Object.hasOwn(rawInput, "modalidade_transporte") ||
    typeof rawInput.modalidade_transporte !== "string" ||
    !IMPORTACAO_MODALIDADES.has(rawInput.modalidade_transporte)
  ) {
    throw new RangeError(
      "'modalidade_transporte' inválida. Use 'remessa_expressa_ou_postal' ou 'bagagem_acompanhada'.",
    );
  }
  const modalidadeTransporte = rawInput.modalidade_transporte;

  let destinoUso = "uso_proprio_ou_individual";
  if (Object.hasOwn(rawInput, "destino_uso") && rawInput.destino_uso !== undefined) {
    if (typeof rawInput.destino_uso !== "string" || !IMPORTACAO_DESTINOS.has(rawInput.destino_uso)) {
      throw new RangeError(
        "'destino_uso' inválido. Use 'uso_proprio_ou_individual' ou 'unidade_saude_pj'.",
      );
    }
    destinoUso = rawInput.destino_uso;
  }

  const valorCents = Object.hasOwn(rawInput, "valor_estimado_usd")
    ? parseStrictUsdCentsImp(rawInput.valor_estimado_usd)
    : null;
  const valorFmt = valorCents !== null ? formatUsdFromCentsImp(valorCents) : null;

  const possuiPrescricao = parseStrictBoolImp(rawInput, "possui_prescricao_valida", true);
  const possuiAutorizacao = parseStrictBoolImp(rawInput, "possui_autorizacao_anvisa", false);

  const emissaoParsed = Object.hasOwn(rawInput, "data_emissao_autorizacao_cannabis")
    ? parseStrictIsoOrBrDateImp(
        rawInput.data_emissao_autorizacao_cannabis,
        "data_emissao_autorizacao_cannabis",
      )
    : null;
  const refParsed = Object.hasOwn(rawInput, "data_referencia")
    ? parseStrictIsoOrBrDateImp(rawInput.data_referencia, "data_referencia")
    : null;

  if (emissaoParsed !== null) {
    if (refParsed === null) {
      throw new RangeError(
        "'data_referencia' é obrigatória quando 'data_emissao_autorizacao_cannabis' é informada (zero deriva de relógio do sistema).",
      );
    }
    if (emissaoParsed.epochDays > refParsed.epochDays) {
      throw new RangeError(
        `'data_emissao_autorizacao_cannabis' (${emissaoParsed.iso}) não pode ser futura em relação a 'data_referencia' (${refParsed.iso}).`,
      );
    }
  }

  const limiteUsdCents = BigInt(p.limiteUsd) * 100n;
  const limiteUsdFmt = formatUsdFromCentsImp(limiteUsdCents);

  const documentos = [];
  const passos = [];
  const alertas = [];
  const pendencias = [];
  const citacoes = buildImportacaoCitations(p.validadeAnos);

  let regimeRegulatorio;
  let regimeAduaneiro;
  let aliquotaZeroIiAplicavel = false;
  let excedeLimiteZeroIi = null;
  let statusCannabis = "nao_aplicavel";
  const dataEmissaoIso = emissaoParsed ? emissaoParsed.iso : null;
  let dataValidadeIso = null;
  const dataReferenciaIso = refParsed ? refParsed.iso : null;
  let diasRestantes = null;

  if (destinoUso === "unidade_saude_pj") {
    regimeRegulatorio = "RDC ANVISA nº 488/2021 (unidade de saúde / pessoa jurídica)";
    regimeAduaneiro =
      "Não aplicável a alíquota zero de II de pessoa física (operações PJ seguem " +
      "despacho comum/siscomex conforme enquadramento sanitário).";
    aliquotaZeroIiAplicavel = false;
    excedeLimiteZeroIi = null;
    alertas.push(
      "Conforme orientação oficial da ANVISA (14/11/2026), importações destinadas a " +
        "unidades de saúde ou pessoas jurídicas (RDC ANVISA nº 488/2021) NÃO podem ser " +
        "roteadas indistintamente pelo canal de pessoa física (RDC nº 81/2008 Cap. XII " +
        "ou RDC nº 660/2022).",
    );
    alertas.push(
      `A regra aduaneira de alíquota 0% de II até ${limiteUsdFmt} destina-se ` +
        "exclusivamente a pessoa física para uso humano próprio/individual e NÃO se " +
        "aplica a pessoa jurídica ou estoque institucional.",
    );
    if (dataEmissaoIso !== null) {
      alertas.push(
        `A validade de ${p.validadeAnos} ano(s) da RDC ANVISA nº 660/2022 aplica-se ` +
          "apenas ao cadastro eletrônico PF para uso próprio; para PJ, confirme os " +
          "requisitos e prazos da autorização específica da RDC nº 488/2021.",
      );
    }
    pendencias.push(
      "Reenquadrar a operação no fluxo institucional da RDC ANVISA nº 488/2021 " +
        "(responsável técnico/habilitação PJ), vedado o uso do canal simplificado PF.",
    );
    documentos.push(
      "Habilitação institucional / documentação da unidade de saúde solicitante (PJ).",
      "Dossiê técnico-administrativo exigido pela RDC ANVISA nº 488/2021.",
      "Comprovação de ausência de registro/disponibilidade quando aplicável pela norma.",
      "Declaração/licenciamento de importação no Siscomex/Portal Único.",
    );
    passos.push(
      {
        ordem: 1,
        canal: "ANVISA — Importação por Unidade de Saúde (RDC nº 488/2021)",
        acao:
          "Protocolar a solicitação pelo canal específico de pessoa jurídica / " +
          "unidade de saúde, e não pelo formulário de importação individual PF.",
        documentos_sugeridos: [
          "Protocolo institucional conforme RDC nº 488/2021",
          "Documentação do responsável técnico legalmente habilitado",
        ],
        url_oficial: IMPORTACAO_URL_ANVISA_IMP,
      },
      {
        ordem: 2,
        canal: "Receita Federal / Portal Único de Comércio Exterior",
        acao:
          "Verificar o regime tributário e aduaneiro aplicável a pessoa jurídica " +
          "(a isenção/alíquota zero PF não se aplica).",
        documentos_sugeridos: ["Fatura comercial e licenciamento sanitário"],
        url_oficial: IMPORTACAO_URL_RFB,
      },
    );
  } else {
    if (categoriaProduto === "medicamento_sem_registro") {
      regimeRegulatorio =
        "RDC ANVISA nº 81/2008, Capítulo XII (uso próprio/individual — pessoa física)";
      documentos.push(
        "Receita ou prescrição médica legível compatível com a quantidade importada.",
        "Relatório/laudo médico justificando o uso individual (quando solicitado).",
        "Comprovante de compra/fatura comercial (invoice) e conhecimento de embarque.",
        "Documento oficial de identificação na conferência aduaneira/courier.",
      );
      alertas.push(
        "Nota normativa: a Consulta Pública ANVISA nº 1.439/2026 (publicada em " +
          "30/11/2026) apresenta proposta de revisão da importação excepcional para uso " +
          "próprio, mas ainda é proposta em consulta pública e NÃO está vigente.",
      );
      if (!possuiAutorizacao) {
        alertas.push(
          "Embora parte das importações de medicamentos sem registro para uso próprio " +
            "siga rito simplificado pela RDC nº 81/2008 Cap. XII, confirme previamente " +
            "no portal da ANVISA se o item exige autorização prévia específica antes " +
            "do embarque (especialmente se contiver substância controlada).",
        );
      }
      passos.push({
        ordem: 1,
        canal: "ANVISA — Importação Excepcional PF",
        acao:
          "Confirmar se a substância exige autorização prévia ou se enquadra no " +
          "rito simplificado do Capítulo XII da RDC ANVISA nº 81/2008.",
        documentos_sugeridos: [
          "Receita médica válida",
          "Relatório médico (se solicitado pela fiscalização)",
        ],
        url_oficial: IMPORTACAO_URL_ANVISA_IMP,
      });
    } else if (categoriaProduto === "substancia_controlada_344") {
      regimeRegulatorio =
        "Portaria SVS/MS nº 344/1998 + RDC ANVISA nº 81/2008 " +
        "(autorização prévia excepcional obrigatória)";
      documentos.push(
        "Autorização prévia excepcional da ANVISA emitida ANTES do embarque.",
        "Receita médica válida e laudo/relatório médico detalhando o tratamento.",
        "Fatura comercial (invoice) e documentação de transporte compatível.",
        "Identificação do responsável pela importação individual na liberação.",
      );
      alertas.push(
        "Substâncias sujeitas à Portaria SVS/MS nº 344/1998 exigem autorização prévia " +
          "excepcional da ANVISA emitida ANTES do embarque; remessa sem autorização pode " +
          "ser retida, devolvida ou destruída.",
      );
      if (!possuiAutorizacao) {
        pendencias.push(
          "Obter autorização prévia excepcional da ANVISA antes do embarque " +
            "(Portaria SVS/MS nº 344/1998 + RDC ANVISA nº 81/2008).",
        );
      }
      passos.push({
        ordem: 1,
        canal: "ANVISA — Substâncias Controladas (Portaria nº 344/1998)",
        acao:
          "Solicitar e aguardar a autorização prévia excepcional da ANVISA " +
          "antes de autorizar o embarque ou viajar com a substância controlada.",
        documentos_sugeridos: [
          "Receita médica válida",
          "Laudo/relatório médico",
          "Formulário oficial ANVISA",
        ],
        url_oficial: IMPORTACAO_URL_ANVISA_CTRL,
      });
    } else {
      regimeRegulatorio =
        "RDC ANVISA nº 660/2022 (art. 5º, § 3º, lista simplificada; " +
        `art. 8º, cadastro gov.br válido por ${p.validadeAnos} anos)`;
      documentos.push(
        "Autorização/cadastro eletrônico gov.br da ANVISA (RDC nº 660/2022, art. 8º).",
        "Prescrição médica válida compatível com o produto derivado de Cannabis.",
        "Fatura comercial (invoice) e conhecimento de transporte em nome do titular " +
          "ou responsável legal cadastrado.",
        "Em caso de produto fora da lista simplificada (art. 5º, § 3º), documentação " +
          "técnica adicional exigida no peticionamento eletrônico.",
      );
      alertas.push(
        "Vedação expressa (RDC ANVISA nº 660/2022): é proibida a importação de planta " +
          "de Cannabis in natura, partes da planta ou flores.",
      );
      alertas.push(
        `O cadastro/autorização eletrônica gov.br (RDC nº 660/2022, art. 8º) tem ` +
          `validade de ${p.validadeAnos} ano(s) a partir da emissão (regra de ano ` +
          "bissexto: 29/02 vence em 28/02 no ano não bissexto correspondente).",
      );
      if (emissaoParsed !== null && refParsed !== null) {
        const validadeDt = addYearsFeb29ToFeb28Imp(emissaoParsed, p.validadeAnos);
        dataValidadeIso = validadeDt.iso;
        diasRestantes = validadeDt.epochDays - refParsed.epochDays;
        if (diasRestantes >= 0) {
          statusCannabis = "vigente";
          if (!possuiAutorizacao) {
            pendencias.push(
              "Confirmar o deferimento do cadastro/autorização gov.br na ANVISA " +
                "(possui_autorizacao_anvisa está marcado como falso).",
            );
          }
        } else {
          statusCannabis = "expirada";
          pendencias.push(
            `Autorização RDC nº 660/2022 expirada em ${dataValidadeIso} ` +
              `(${Math.abs(diasRestantes)} dia(s) vencido(s)); renovar cadastro eletrônico ` +
              "no portal gov.br antes de nova importação.",
          );
        }
      } else if (possuiAutorizacao) {
        statusCannabis = "sem_data_emissao";
        alertas.push(
          "Informe 'data_emissao_autorizacao_cannabis' e 'data_referencia' para " +
            `calcular o vencimento exato de ${p.validadeAnos} ano(s) da autorização.`,
        );
      } else {
        statusCannabis = "ausente";
        pendencias.push(
          "Solicitar previamente o cadastro eletrônico gov.br da ANVISA " +
            `(RDC nº 660/2022, art. 8º, validade de ${p.validadeAnos} anos).`,
        );
      }
      passos.push({
        ordem: 1,
        canal: "Portal gov.br — ANVISA (RDC nº 660/2022)",
        acao:
          "Solicitar ou verificar a vigência do cadastro eletrônico para " +
          "importação excepcional de produto derivado de Cannabis.",
        documentos_sugeridos: [
          "Prescrição médica válida",
          "Dados do produto (não é permitida planta in natura ou flores)",
        ],
        url_oficial: IMPORTACAO_URL_GOVBR_CANNABIS,
      });
    }

    if (dataEmissaoIso !== null && categoriaProduto !== "derivado_cannabis_rdc660") {
      alertas.push(
        `A validade de ${p.validadeAnos} ano(s) informada para ` +
          "'data_emissao_autorizacao_cannabis' aplica-se somente à categoria " +
          "'derivado_cannabis_rdc660' (RDC ANVISA nº 660/2022, art. 8º).",
      );
    }

    if (!possuiPrescricao) {
      pendencias.push(
        "Obter prescrição médica válida antes de iniciar a importação excepcional.",
      );
    }

    if (modalidadeTransporte === "remessa_expressa_ou_postal") {
      regimeAduaneiro =
        "Remessa expressa ou postal (RTS — Decreto-Lei nº 1.804/1980, Portaria MF " +
        `nº 156/1999 e IN RFB nº 1.737/2017): alíquota 0% de II até ${limiteUsdFmt} ` +
        "para uso humano próprio/individual.";
      alertas.push(
        "A alíquota 0% de II abrange uso humano próprio/individual (incluindo importação " +
          "por outra pessoa física para uso individual, ex.: pais para filhos, e casos de " +
          "doenças raras/negligenciadas sem similar nacional). NÃO abrange produtos de uso " +
          "veterinário, suplementos alimentares nem cosméticos.",
      );
      alertas.push(
        "Atenção a custos locais: mesmo com alíquota 0% de Imposto de Importação (II), " +
          "podem incidir ICMS estadual e taxas de despacho postal/courier.",
      );
      alertas.push(
        "Em caso de devolução indevida da remessa pela fiscalização, registre " +
          "manifestação urgente no Fala.BR (Ouvidoria da Receita Federal) ANTES da " +
          "reexportação física do pacote.",
      );
      if (valorCents === null) {
        aliquotaZeroIiAplicavel = null;
        excedeLimiteZeroIi = null;
        alertas.push(
          `Valor estimado em USD não informado: confirme se a remessa respeita o ` +
            `teto de ${limiteUsdFmt} para enquadramento na alíquota 0% de II.`,
        );
      } else if (valorCents <= limiteUsdCents) {
        aliquotaZeroIiAplicavel = true;
        excedeLimiteZeroIi = false;
      } else {
        aliquotaZeroIiAplicavel = false;
        excedeLimiteZeroIi = true;
        pendencias.push(
          `Valor estimado (${valorFmt}) excede o limite de ${limiteUsdFmt} para ` +
            "alíquota 0% de II em remessa expressa/postal; verificar regime comum de " +
            "importação junto à Receita Federal.",
        );
      }
      passos.push(
        {
          ordem: 2,
          canal: "Receita Federal — Remessas Expressas/Postais",
          acao:
            `Apresentar receita e comprovação de uso individual; conferir ` +
            `enquadramento até ${limiteUsdFmt} (alíquota 0% de II) e eventual ` +
            "incidência de ICMS estadual/taxas de courier.",
          documentos_sugeridos: [
            "Receita médica",
            "Fatura comercial (invoice)",
            "Autorização ANVISA (quando exigida)",
          ],
          url_oficial: IMPORTACAO_URL_RFB,
        },
        {
          ordem: 3,
          canal: "Fala.BR — Ouvidoria da Receita Federal",
          acao:
            "Caso ocorra retenção ou indicação de devolução indevida, protocolar " +
            "contestação no Fala.BR antes da reexportação física da remessa.",
          documentos_sugeridos: [
            "Comprovante de rastreamento",
            "Receita e autorização ANVISA",
          ],
          url_oficial: IMPORTACAO_URL_FALABR,
        },
      );
    } else {
      regimeAduaneiro =
        "Bagagem acompanhada de viajante (IN RFB nº 1.059/2010): a regra de alíquota " +
        `0% de II até ${limiteUsdFmt} de remessa postal/expressa NÃO se aplica.`;
      aliquotaZeroIiAplicavel = false;
      excedeLimiteZeroIi = null;
      alertas.push(
        `A regra de alíquota 0% de II até ${limiteUsdFmt} vale apenas para remessa ` +
          "postal/expressa e NÃO se aplica à bagagem acompanhada de viajante " +
          "(IN RFB nº 1.059/2010).",
      );
      alertas.push(
        "Em viagem internacional, transporte medicamentos na embalagem original com " +
          "prescrição/relatório médico compatível e confira limites para substâncias " +
          "controladas antes do embarque (e regras do país de origem/trânsito).",
      );
      passos.push({
        ordem: 2,
        canal: "Receita Federal — Bagagem Acompanhada (IN RFB nº 1.059/2010)",
        acao:
          "Portar receita/relatório médico e manter o produto na embalagem original " +
          "durante a fiscalização de bagagem; verificar se exige autorização prévia.",
        documentos_sugeridos: [
          "Receita/relatório médico",
          "Embalagem original",
          "Autorização ANVISA (se controlado ou derivado de Cannabis)",
        ],
        url_oficial: IMPORTACAO_URL_RFB,
      });
    }
  }

  let status;
  let resumo;
  if (destinoUso === "unidade_saude_pj") {
    status = "redirecionar_pj_rdc488";
    resumo =
      "Destino unidade de saúde/PJ: redirecionar para o regime da RDC ANVISA nº 488/2021 " +
      "(vedado rotear pelo canal PF e sem aplicação da alíquota 0% de II de pessoa física).";
  } else if (pendencias.length > 0) {
    status = "atencao_pendencias";
    resumo =
      `${regimeRegulatorio} — há ${pendencias.length} pendência(s) administrativa(s) ou ` +
      "aduaneira(s) antes da importação.";
  } else {
    status = "regular_checklist_completo";
    resumo =
      `${regimeRegulatorio} — checklist administrativo inicial atendido; ` +
      "confira alertas aduaneiros e exigências sanitárias antes do embarque.";
  }

  return {
    status,
    categoria_produto: categoriaProduto,
    modalidade_transporte: modalidadeTransporte,
    destino_uso: destinoUso,
    regime_regulatorio: regimeRegulatorio,
    regime_aduaneiro: regimeAduaneiro,
    aliquota_zero_ii_aplicavel: aliquotaZeroIiAplicavel,
    excede_limite_aliquota_zero_ii: excedeLimiteZeroIi,
    valor_estimado_usd: valorFmt,
    limite_aliquota_zero_ii_usd: limiteUsdFmt,
    validade_autorizacao_cannabis_anos: p.validadeAnos,
    status_autorizacao_cannabis: statusCannabis,
    data_emissao_autorizacao_cannabis_iso: dataEmissaoIso,
    data_validade_autorizacao_cannabis_iso: dataValidadeIso,
    data_referencia_iso: dataReferenciaIso,
    dias_restantes_ou_vencidos_cannabis: diasRestantes,
    documentos_exigidos: documentos,
    passos_administrativos: passos,
    alertas,
    pendencias,
    resumo,
    nota_monitoramento_normativo: p.notaMonitoramentoNormativo,
    aviso_etico: AVISO_ETICO_IMPORTACAO_PF,
    citacoes,
    versao_parametros: p.versaoParametros,
    provisional: p.provisional,
    canais_emergencia: p.canaisEmergencia,
    aviso_legal: p.avisoLegal,
  };
}
