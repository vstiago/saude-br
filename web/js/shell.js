/**
 * Primitivas do shell reativo do saude-br:
 * - Adapter de armazenamento exclusivamente em memória (Map)
 * - Registro reativo com modos instant, debounced (300ms) e hybrid
 * - Revelação progressiva declarativa via data-show-when
 * - Cenários de exemplo em 1 clique (.preset-row / [data-preset])
 * - Máscara dd/mm/aaaa e sincronização bidirecional data <-> dias sem loops
 * - Validação numérica uniforme com proteção de validity.badInput
 * - Realocação segura de #active-report-toolbar para .result-sheet
 */

import { addDaysIso, formatIsoToBrDate, parseBrDateToIso } from "./core.js";

const DEFAULT_DEBOUNCE_MS = 300;
const MS_PER_DAY = 86400000;

/**
 * Cria adapter de armazenamento volátil baseado exclusivamente em Map em memória.
 * Garante que módulos compartilhados nunca façam fallback para persistência do navegador.
 */
export function createMemoryStorageAdapter() {
  const store = new Map();
  return {
    getItem(key) {
      const k = String(key);
      return store.has(k) ? store.get(k) : null;
    },
    setItem(key, value) {
      store.set(String(key), String(value));
    },
    removeItem(key) {
      store.delete(String(key));
    },
  };
}

function isPlainObject(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return false;
  const proto = Object.getPrototypeOf(value);
  return proto === Object.prototype || proto === null;
}

function shouldIgnoreInputEvent(target) {
  if (!target) return false;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "SELECT") return true;
  if (tag === "INPUT") {
    const type = String(target.type || "").toLowerCase();
    return type === "checkbox" || type === "radio";
  }
  return false;
}

function shouldRunDebouncedForHybrid(target, instantSet, debouncedSet) {
  if (!target) return false;
  const explicit = target.dataset?.reactive || target.getAttribute?.("data-reactive") || "";
  if (explicit === "debounced") return true;
  if (explicit === "instant") return false;
  const id = target.id || "";
  if (id && debouncedSet.has(id)) return true;
  if (id && instantSet.has(id)) return false;
  if (debouncedSet.size > 0) return false;
  const tag = String(target.tagName || "").toUpperCase();
  if (tag === "TEXTAREA") return true;
  if (tag === "INPUT") {
    const type = String(target.type || "text").toLowerCase();
    return type === "text" || type === "search";
  }
  return false;
}

/**
 * Registra comportamento reativo padronizado em um formulário de ferramenta.
 * Modos suportados: "instant", "debounced" (padrão 300ms) e "hybrid".
 */
export function registerReactiveTool({
  slug = "",
  mode = "instant",
  formEl,
  debounceMs = DEFAULT_DEBOUNCE_MS,
  guard = null,
  onRun,
  onClear = null,
  hybridInstantIds = [],
  hybridDebouncedIds = [],
  startActive = true,
} = {}) {
  if (!["instant", "debounced", "hybrid"].includes(mode)) {
    throw new Error(`Modo reativo inválido: '${mode}'.`);
  }
  if (typeof onRun !== "function") {
    throw new Error("Callback onRun obrigatório em registerReactiveTool.");
  }

  const instantSet = new Set(hybridInstantIds);
  const debouncedSet = new Set(hybridDebouncedIds);
  const waitMs = Number.isFinite(debounceMs) && debounceMs >= 0 ? debounceMs : DEFAULT_DEBOUNCE_MS;

  let timerId = null;
  let runSeq = 0;
  let active = Boolean(startActive);
  let destroyed = false;

  const cancel = () => {
    if (timerId !== null) {
      clearTimeout(timerId);
      timerId = null;
    }
    runSeq += 1;
  };

  const canRun = (reason, event = null) => {
    if (typeof guard !== "function") return true;
    return Boolean(guard({ slug, formEl, reason, event }));
  };

  const execute = (reason, event = null, { force = false } = {}) => {
    if (destroyed || !active) return;
    if (!force && !canRun(reason, event)) {
      cancel();
      onClear?.({ slug, formEl, reason, event });
      return;
    }
    cancel();
    const mySeq = runSeq;
    const isStale = () => destroyed || !active || mySeq !== runSeq;
    onRun({ slug, formEl, reason, event, seq: mySeq, isStale });
  };

  const scheduleDebounced = (reason, event = null) => {
    if (destroyed || !active) return;
    if (!canRun(reason, event)) {
      cancel();
      onClear?.({ slug, formEl, reason, event });
      return;
    }
    cancel();
    timerId = setTimeout(() => {
      timerId = null;
      execute(reason, event);
    }, waitMs);
  };

  const isPresetBatchActive = () =>
    Boolean(
      formEl?.getAttribute?.("data-preset-applying") === "1" ||
        formEl?.closest?.('[data-preset-applying="1"]'),
    );

  const handleInput = (ev) => {
    if (destroyed || !active || isPresetBatchActive()) return;
    const target = ev?.target || null;
    if (shouldIgnoreInputEvent(target)) return;
    if (target?.validity?.badInput) {
      cancel();
      return;
    }
    if (mode === "instant") {
      execute("input", ev);
    } else if (mode === "debounced") {
      scheduleDebounced("input", ev);
    } else if (shouldRunDebouncedForHybrid(target, instantSet, debouncedSet)) {
      scheduleDebounced("input", ev);
    } else {
      execute("input", ev);
    }
  };

  const handleChange = (ev) => {
    if (destroyed || !active || isPresetBatchActive()) return;
    const target = ev?.target || null;
    if (target?.validity?.badInput) {
      cancel();
      return;
    }
    if (mode === "instant") {
      execute("change", ev);
    } else if (mode === "debounced") {
      scheduleDebounced("change", ev);
    } else if (shouldRunDebouncedForHybrid(target, instantSet, debouncedSet)) {
      scheduleDebounced("change", ev);
    } else {
      execute("change", ev);
    }
  };

  const handleSubmit = (ev) => {
    if (destroyed) return;
    ev?.preventDefault?.();
    execute("submit", ev, { force: true });
  };

  if (formEl && typeof formEl.addEventListener === "function") {
    formEl.addEventListener("input", handleInput);
    formEl.addEventListener("change", handleChange);
    formEl.addEventListener("submit", handleSubmit);
  }

  const runNow = (reason = "manual", { force = true } = {}) => {
    execute(reason, null, { force });
  };

  const activate = ({ runInitial = true } = {}) => {
    active = true;
    if (!runInitial || destroyed) return;
    if (mode === "instant") {
      execute("initial", null);
    } else if (typeof guard === "function" && canRun("initial", null)) {
      execute("initial", null);
    }
  };

  const deactivate = () => {
    active = false;
    cancel();
  };

  const destroy = () => {
    if (destroyed) return;
    destroyed = true;
    active = false;
    cancel();
    if (formEl && typeof formEl.removeEventListener === "function") {
      formEl.removeEventListener("input", handleInput);
      formEl.removeEventListener("change", handleChange);
      formEl.removeEventListener("submit", handleSubmit);
    }
  };

  return {
    slug,
    getMode: () => mode,
    activate,
    deactivate,
    runNow,
    cancel,
    destroy,
  };
}

function escapeCssId(id) {
  if (typeof CSS !== "undefined" && typeof CSS.escape === "function") {
    return CSS.escape(id);
  }
  return String(id).replace(/[^a-zA-Z0-9_-]/g, (ch) => `\\${ch}`);
}

function getControlById(rootEl, id) {
  if (!id) return null;
  const doc = rootEl?.ownerDocument || (typeof document !== "undefined" ? document : null);
  if (doc && typeof doc.getElementById === "function") {
    const found = doc.getElementById(id);
    if (found) return found;
  }
  if (rootEl && typeof rootEl.querySelector === "function") {
    return rootEl.querySelector(`#${escapeCssId(id)}`);
  }
  return null;
}

function evaluateAtomicShowWhen(clause, rootEl) {
  const token = String(clause || "").trim();
  if (!token) return false;

  if (token.endsWith(":checked")) {
    const id = token.slice(0, -":checked".length).trim();
    if (!id) return false;
    const ctrl = getControlById(rootEl, id);
    if (!ctrl) return false;
    return Boolean(ctrl.checked);
  }
  if (token.endsWith(":unchecked")) {
    const id = token.slice(0, -":unchecked".length).trim();
    if (!id) return false;
    const ctrl = getControlById(rootEl, id);
    if (!ctrl) return false;
    return !ctrl.checked;
  }

  const neqIdx = token.indexOf("!=");
  if (neqIdx > 0) {
    const id = token.slice(0, neqIdx).trim();
    if (!id) return false;
    const ctrl = getControlById(rootEl, id);
    if (!ctrl) return false;
    const expected = token
      .slice(neqIdx + 2)
      .split("|")
      .map((s) => s.trim());
    const actual = String(ctrl.value ?? "");
    return !expected.includes(actual);
  }

  const eqIdx = token.indexOf("=");
  if (eqIdx > 0) {
    const id = token.slice(0, eqIdx).trim();
    if (!id) return false;
    const ctrl = getControlById(rootEl, id);
    if (!ctrl) return false;
    const expected = token
      .slice(eqIdx + 1)
      .split("|")
      .map((s) => s.trim());
    const actual = String(ctrl.value ?? "");
    return expected.includes(actual);
  }

  return false;
}

/**
 * Avalia expressão declarativa data-show-when em relação aos controles em rootEl.
 * Suporta "id=a|b", "id!=a|b", "id:checked", "id:unchecked", conjunção "&&" e disjunção "||".
 */
export function evaluateShowWhen(expr, rootEl) {
  const raw = String(expr || "").trim();
  if (!raw) return false;
  const orBranches = raw.split("||").map((b) => b.trim());
  if (orBranches.some((b) => !b)) return false;
  return orBranches.some((branch) => {
    const andParts = branch.split("&&").map((p) => p.trim());
    if (andParts.length === 0 || andParts.some((p) => !p)) return false;
    return andParts.every((clause) => evaluateAtomicShowWhen(clause, rootEl));
  });
}

/**
 * Indica se um controle está oculto diretamente ou dentro de um ancestral condicional/oculto.
 */
export function isControlConditionallyHidden(ctrl, scopeEl = null) {
  let cur = ctrl;
  while (cur && cur !== scopeEl) {
    if (cur.hidden) return true;
    const cond = cur.getAttribute?.("data-conditionally-hidden");
    const ignore = cur.getAttribute?.("data-report-ignore");
    const ariaHidden = cur.getAttribute?.("aria-hidden");
    if (cond === "true" || ignore === "true" || ariaHidden === "true") return true;
    if (cur.style && cur.style.display === "none") return true;
    cur = cur.parentElement;
  }
  return false;
}

function hasHiddenConditionalAncestor(el, rootEl) {
  let cur = el?.parentElement || null;
  while (cur && cur !== rootEl) {
    if (cur.getAttribute?.("data-conditionally-hidden") === "true") return true;
    cur = cur.parentElement;
  }
  return false;
}

function syncControlDisabledByDisclosure(ctrl, shouldHide) {
  if (shouldHide) {
    if (!ctrl.disabled) {
      ctrl.disabled = true;
      ctrl.setAttribute?.("data-pd-disabled", "1");
    }
    if (ctrl.getAttribute?.("data-report-ignore") !== "true") {
      ctrl.setAttribute?.("data-report-ignore", "true");
      ctrl.setAttribute?.("data-pd-ignored", "1");
    }
  } else {
    if (ctrl.getAttribute?.("data-pd-disabled") === "1") {
      ctrl.disabled = false;
      ctrl.removeAttribute?.("data-pd-disabled");
    }
    if (ctrl.getAttribute?.("data-pd-ignored") === "1") {
      ctrl.removeAttribute?.("data-report-ignore");
      ctrl.removeAttribute?.("data-pd-ignored");
    }
  }
}

/**
 * Liga revelação progressiva declarativa ([data-show-when]) preservando valores de campos ocultos.
 */
export function bindProgressiveDisclosure(rootEl) {
  if (!rootEl) return { update: () => {}, destroy: () => {} };

  const update = () => {
    const nodes = Array.from(rootEl.querySelectorAll?.("[data-show-when]") || []);
    // Primeiro atualiza todos os grupos para que o estado de ancestrais esteja consistente.
    for (const node of nodes) {
      const expr = node.getAttribute?.("data-show-when") || "";
      const visible = evaluateShowWhen(expr, rootEl);
      node.hidden = !visible;
      if (visible) {
        node.removeAttribute?.("data-conditionally-hidden");
      } else {
        node.setAttribute?.("data-conditionally-hidden", "true");
      }
    }
    const seen = new Set();
    for (const node of nodes) {
      const controls = node.querySelectorAll?.("input, select, textarea") || [];
      for (const ctrl of controls) {
        if (seen.has(ctrl)) continue;
        seen.add(ctrl);
        const hiddenByAnc =
          node.hidden || hasHiddenConditionalAncestor(ctrl, rootEl);
        syncControlDisabledByDisclosure(ctrl, hiddenByAnc);
      }
    }
  };

  const handleTrigger = () => update();
  rootEl.addEventListener?.("change", handleTrigger);
  rootEl.addEventListener?.("input", handleTrigger);
  update();

  return {
    update,
    destroy: () => {
      rootEl.removeEventListener?.("change", handleTrigger);
      rootEl.removeEventListener?.("input", handleTrigger);
    },
  };
}

function applyValueToControl(ctrl, rawValue) {
  if (!ctrl) return false;
  const tag = String(ctrl.tagName || "").toUpperCase();
  const type = String(ctrl.type || "").toLowerCase();
  if (type === "checkbox" || type === "radio") {
    ctrl.checked = Boolean(rawValue);
    return true;
  }
  const strVal = String(rawValue ?? "");
  if (tag === "SELECT") {
    const hasOpt = Array.from(ctrl.options || []).some((opt) => opt.value === strVal);
    if (!hasOpt) return false;
    ctrl.value = strVal;
    return true;
  }
  if (tag === "INPUT" || tag === "TEXTAREA") {
    ctrl.value = strVal;
    return true;
  }
  return false;
}

function emitChangeEvent(ctrl) {
  if (!ctrl || typeof ctrl.dispatchEvent !== "function") return;
  const ev =
    typeof Event === "function" ? new Event("change", { bubbles: true }) : { type: "change" };
  ctrl.dispatchEvent(ev);
}

/**
 * Liga botões [data-preset] dentro de .preset-row para aplicar cenários em 1 clique.
 */
export function bindPresetButtons(rootEl, { onApply = null } = {}) {
  if (!rootEl || typeof rootEl.addEventListener !== "function") {
    return { destroy: () => {} };
  }

  let applyingPreset = false;

  const clearActiveChips = (scope = rootEl) => {
    const chips = scope?.querySelectorAll?.("[data-preset]") || [];
    for (const chip of chips) {
      chip.classList?.remove("is-active");
      chip.setAttribute?.("aria-pressed", "false");
    }
  };

  const handleManualEdit = (ev) => {
    if (applyingPreset) return;
    const target = ev?.target;
    if (!target) return;
    const tag = String(target.tagName || "").toUpperCase();
    if (tag !== "INPUT" && tag !== "SELECT" && tag !== "TEXTAREA") return;
    clearActiveChips(rootEl);
  };

  const handleClick = (ev) => {
    const rawTarget = ev?.target;
    const btn =
      rawTarget && typeof rawTarget.closest === "function"
        ? rawTarget.closest("[data-preset]")
        : rawTarget?.getAttribute?.("data-preset") !== undefined
          ? rawTarget
          : null;
    if (!btn) return;
    if (typeof rootEl.contains === "function" && !rootEl.contains(btn)) return;

    const rawPreset = btn.getAttribute?.("data-preset") || "";
    let values = null;
    try {
      const parsed = JSON.parse(rawPreset);
      if (isPlainObject(parsed)) values = parsed;
    } catch {
      return;
    }
    if (!values) return;

    const row = typeof btn.closest === "function" ? btn.closest(".preset-row") : null;
    clearActiveChips(row || rootEl);
    btn.classList?.add("is-active");
    btn.setAttribute?.("aria-pressed", "true");

    const updatedIds = [];
    applyingPreset = true;
    rootEl.setAttribute?.("data-preset-applying", "1");
    try {
      for (const [fieldId, val] of Object.entries(values)) {
        const ctrl = getControlById(rootEl, fieldId);
        if (applyValueToControl(ctrl, val)) {
          updatedIds.push(fieldId);
          emitChangeEvent(ctrl);
        }
      }
    } finally {
      rootEl.removeAttribute?.("data-preset-applying");
      applyingPreset = false;
    }
    onApply?.({
      button: btn,
      presetName: btn.getAttribute?.("data-preset-label") || btn.textContent?.trim() || "",
      values,
      updatedIds,
    });
  };

  rootEl.addEventListener("click", handleClick);
  rootEl.addEventListener("input", handleManualEdit);
  rootEl.addEventListener("change", handleManualEdit);
  return {
    destroy: () => {
      rootEl.removeEventListener?.("click", handleClick);
      rootEl.removeEventListener?.("input", handleManualEdit);
      rootEl.removeEventListener?.("change", handleManualEdit);
    },
  };
}

/**
 * Formata entrada livre de data para a máscara brasileira dd/mm/aaaa.
 */
export function formatBrDateMaskValue(raw) {
  const digits = String(raw ?? "")
    .replace(/\D/g, "")
    .slice(0, 8);
  if (digits.length <= 2) return digits;
  if (digits.length <= 4) return `${digits.slice(0, 2)}/${digits.slice(2)}`;
  return `${digits.slice(0, 2)}/${digits.slice(2, 4)}/${digits.slice(4)}`;
}

function mapDigitsCountToCursorPos(formatted, targetDigits) {
  if (targetDigits <= 0) return 0;
  let seen = 0;
  for (let i = 0; i < formatted.length; i += 1) {
    if (/\d/.test(formatted[i])) {
      seen += 1;
      if (seen === targetDigits) return i + 1;
    }
  }
  return formatted.length;
}

/**
 * Aplica máscara dd/mm/aaaa em <input type="text" inputmode="numeric" maxlength="10">.
 */
export function applyBrDateMask(inputEl) {
  if (!inputEl) return { destroy: () => {} };
  inputEl.setAttribute?.("inputmode", "numeric");
  inputEl.setAttribute?.("maxlength", "10");
  if (!inputEl.getAttribute?.("placeholder")) {
    inputEl.setAttribute?.("placeholder", "dd/mm/aaaa");
  }

  const handleMaskInput = () => {
    const raw = String(inputEl.value ?? "");
    const selStart =
      typeof inputEl.selectionStart === "number" ? inputEl.selectionStart : null;
    const digitsBefore =
      selStart !== null ? raw.slice(0, selStart).replace(/\D/g, "").length : null;
    const next = formatBrDateMaskValue(raw);
    if (raw !== next) {
      inputEl.value = next;
      if (digitsBefore !== null && typeof inputEl.setSelectionRange === "function") {
        const nextPos = mapDigitsCountToCursorPos(next, digitsBefore);
        try {
          inputEl.setSelectionRange(nextPos, nextPos);
        } catch {
          // Alguns tipos de input não permitem ajuste programático do cursor.
        }
      }
    }
  };

  inputEl.addEventListener?.("input", handleMaskInput);
  return {
    destroy: () => {
      inputEl.removeEventListener?.("input", handleMaskInput);
    },
  };
}

function isoToUtcEpochDays(iso) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso ?? ""));
  if (!match) return null;
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  const dt = new Date(0);
  dt.setUTCFullYear(y, m - 1, d);
  dt.setUTCHours(0, 0, 0, 0);
  return Math.floor(dt.getTime() / MS_PER_DAY);
}

function defaultTodayIsoLocal() {
  const now = new Date();
  const y = String(now.getFullYear()).padStart(4, "0");
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function parseCompleteBrDateIso(raw) {
  const s = String(raw ?? "").trim();
  if (!/^(?:\d{2}\/\d{2}\/\d{4}|\d{4}-\d{2}-\d{2})$/.test(s)) return null;
  try {
    return parseBrDateToIso(s) || null;
  } catch {
    return null;
  }
}

/**
 * Sincronização bidirecional entre um campo de data (dd/mm/aaaa) e um campo de dias inteiros.
 * mode="elapsed": dias = refDate - date | date = refDate - dias
 * mode="remaining": dias = date - refDate | date = refDate + dias
 */
export function bindDateDaysSync({
  dateInputEl,
  daysInputEl,
  refDateInputEl = null,
  mode = "elapsed",
  getTodayIso = defaultTodayIsoLocal,
} = {}) {
  if (!dateInputEl || !daysInputEl) {
    return { syncFromDate: () => {}, syncFromDays: () => {}, destroy: () => {} };
  }
  if (mode !== "elapsed" && mode !== "remaining") {
    throw new Error(`Modo inválido em bindDateDaysSync: '${mode}'.`);
  }

  const dateMask = applyBrDateMask(dateInputEl);
  const refMask = refDateInputEl ? applyBrDateMask(refDateInputEl) : null;
  let syncing = false;

  const resolveRefIso = () => {
    if (refDateInputEl) {
      const refParsed = parseCompleteBrDateIso(refDateInputEl.value);
      if (refParsed) return refParsed;
    }
    return parseCompleteBrDateIso(getTodayIso()) || defaultTodayIsoLocal();
  };

  const setPairedValue = (targetEl, nextVal) => {
    if (String(targetEl.value ?? "") === nextVal) return;
    syncing = true;
    try {
      targetEl.value = nextVal;
      emitChangeEvent(targetEl);
    } finally {
      syncing = false;
    }
  };

  const syncFromDate = () => {
    if (syncing) return;
    const rawDate = String(dateInputEl.value ?? "").trim();
    if (rawDate === "") {
      setPairedValue(daysInputEl, "");
      return;
    }
    const dateIso = parseCompleteBrDateIso(rawDate);
    if (!dateIso) return;
    const refIso = resolveRefIso();
    const dateEpoch = isoToUtcEpochDays(dateIso);
    const refEpoch = isoToUtcEpochDays(refIso);
    if (dateEpoch === null || refEpoch === null) return;
    const diff = mode === "elapsed" ? refEpoch - dateEpoch : dateEpoch - refEpoch;
    if (diff < 0) {
      setPairedValue(daysInputEl, "");
      return;
    }
    setPairedValue(daysInputEl, String(diff));
  };

  const syncFromDays = () => {
    if (syncing) return;
    if (daysInputEl.validity?.badInput) return;
    const rawDays = String(daysInputEl.value ?? "").trim();
    if (rawDays === "") {
      setPairedValue(dateInputEl, "");
      return;
    }
    if (!/^\d+$/.test(rawDays)) return;
    const days = Number.parseInt(rawDays, 10);
    if (!Number.isSafeInteger(days) || days < 0 || days > 36500) return;
    const refIso = resolveRefIso();
    let targetIso = "";
    try {
      targetIso = addDaysIso(refIso, mode === "elapsed" ? -days : days);
    } catch {
      return;
    }
    setPairedValue(dateInputEl, formatIsoToBrDate(targetIso));
  };

  const onDateEvent = () => syncFromDate();
  const onDaysEvent = () => syncFromDays();
  const onRefEvent = () => {
    if (parseCompleteBrDateIso(dateInputEl.value)) {
      syncFromDate();
    } else if (/^\d+$/.test(String(daysInputEl.value ?? "").trim())) {
      syncFromDays();
    }
  };

  dateInputEl.addEventListener?.("input", onDateEvent);
  dateInputEl.addEventListener?.("change", onDateEvent);
  daysInputEl.addEventListener?.("input", onDaysEvent);
  daysInputEl.addEventListener?.("change", onDaysEvent);
  refDateInputEl?.addEventListener?.("input", onRefEvent);
  refDateInputEl?.addEventListener?.("change", onRefEvent);

  return {
    syncFromDate,
    syncFromDays,
    destroy: () => {
      dateMask.destroy();
      refMask?.destroy();
      dateInputEl.removeEventListener?.("input", onDateEvent);
      dateInputEl.removeEventListener?.("change", onDateEvent);
      daysInputEl.removeEventListener?.("input", onDaysEvent);
      daysInputEl.removeEventListener?.("change", onDaysEvent);
      refDateInputEl?.removeEventListener?.("input", onRefEvent);
      refDateInputEl?.removeEventListener?.("change", onRefEvent);
    },
  };
}

/**
 * Validação numérica uniforme com tratamento de validity.badInput.
 */
export function validateNumericInput(
  inputEl,
  label,
  { min = 0, max = null, integer = true, allowEmpty = false, emptyDefault = null } = {},
) {
  if (inputEl?.validity?.badInput) {
    throw new Error(`${label} deve ser um número válido.`);
  }
  const trimmed = String(inputEl?.value ?? "").trim();
  if (trimmed === "") {
    if (allowEmpty) return emptyDefault;
    throw new Error(`${label} é obrigatório.`);
  }
  if (integer) {
    const intRe = min < 0 ? /^-?\d+$/ : /^\d+$/;
    if (!intRe.test(trimmed)) {
      throw new Error(`${label} deve ser um número inteiro válido.`);
    }
    const n = Number.parseInt(trimmed, 10);
    if (!Number.isSafeInteger(n) || n < min || (max !== null && n > max)) {
      const range = max !== null ? `entre ${min} e ${max}` : `>= ${min}`;
      throw new Error(`${label} deve estar ${range}.`);
    }
    return n;
  }

  let normalized = trimmed;
  if (trimmed.includes(",")) {
    if (!/^-?(?:[1-9]\d{0,2}(?:\.\d{3})+|\d+),\d+$/.test(trimmed)) {
      throw new Error(`${label} inválido. Use formato BR (ex.: 1.234,56 ou 123,45).`);
    }
    normalized = trimmed.replaceAll(".", "").replace(",", ".");
  } else if (!/^-?\d+(?:\.\d+)?$/.test(trimmed)) {
    throw new Error(`${label} inválido. Use formato BR (ex.: 1.234,56 ou 123,45).`);
  }
  const num = Number(normalized);
  if (!Number.isFinite(num) || num < min || (max !== null && num > max)) {
    const range = max !== null ? `entre ${min} e ${max}` : `>= ${min}`;
    throw new Error(`${label} deve estar ${range}.`);
  }
  return normalized;
}

/**
 * Captura a posição original de #active-report-toolbar para restaurá-la em showHub().
 */
export function captureReportToolbarAnchor(toolbarEl) {
  if (!toolbarEl) return null;
  return {
    parent: toolbarEl.parentNode || null,
    nextSibling: toolbarEl.nextSibling || null,
  };
}

/**
 * Devolve #active-report-toolbar para seu container original fora dos painéis.
 */
export function restoreReportToolbar(toolbarEl, anchor) {
  if (!toolbarEl || !anchor?.parent) return;
  if (toolbarEl.parentNode === anchor.parent && toolbarEl.nextSibling === anchor.nextSibling) {
    return;
  }
  anchor.parent.insertBefore(toolbarEl, anchor.nextSibling || null);
}

/**
 * Garante estrutura de .result-sheet e realoca #active-report-toolbar para dentro do painel ativo.
 * Se o painel ainda não usar .result-sheet, devolve a barra ao anchor base.
 */
export function mountResultSheet(
  panelEl,
  {
    title = "",
    subtitle = "",
    toolbarEl = null,
    toolbarAnchor = null,
    emptyTitle = "Preencha os parâmetros",
    emptyText = "O resultado será exibido aqui automaticamente.",
  } = {},
) {
  if (!panelEl) {
    if (toolbarEl && toolbarAnchor) restoreReportToolbar(toolbarEl, toolbarAnchor);
    return null;
  }

  const sheetEl = panelEl.querySelector?.(".result-sheet") || null;
  if (!sheetEl) {
    if (toolbarEl && toolbarAnchor) restoreReportToolbar(toolbarEl, toolbarAnchor);
    return null;
  }

  const doc = panelEl.ownerDocument || document;
  if ((title || subtitle) && !sheetEl.querySelector(".result-sheet-head")) {
    const head = doc.createElement("div");
    head.className = "result-sheet-head";
    if (title) {
      const h3 = doc.createElement("h3");
      h3.className = "result-sheet-title";
      h3.textContent = title;
      head.appendChild(h3);
    }
    if (subtitle) {
      const sub = doc.createElement("p");
      sub.className = "result-sheet-sub";
      sub.textContent = subtitle;
      head.appendChild(sub);
    }
    sheetEl.insertBefore(head, sheetEl.firstChild || null);
  }

  let slot = sheetEl.querySelector("[data-result-sheet-toolbar]");
  if (!slot) {
    slot = doc.createElement("div");
    slot.className = "result-sheet-toolbar no-print";
    slot.setAttribute("data-result-sheet-toolbar", "true");
    const head = sheetEl.querySelector(".result-sheet-head");
    if (head) {
      sheetEl.insertBefore(slot, head.nextSibling || null);
    } else {
      sheetEl.insertBefore(slot, sheetEl.firstChild || null);
    }
  }

  if (toolbarEl && toolbarEl.parentNode !== slot) {
    slot.appendChild(toolbarEl);
  }

  let emptyEl = sheetEl.querySelector(".result-empty");
  const hasVisibleResult = Boolean(sheetEl.querySelector(".result-box:not([hidden])"));
  if (!emptyEl && !hasVisibleResult) {
    emptyEl = doc.createElement("div");
    emptyEl.className = "result-empty no-print";
    const t = doc.createElement("p");
    t.className = "result-empty-title";
    t.textContent = emptyTitle;
    const p = doc.createElement("p");
    p.className = "result-empty-text";
    p.textContent = emptyText;
    emptyEl.appendChild(t);
    emptyEl.appendChild(p);
    sheetEl.appendChild(emptyEl);
  }
  if (emptyEl) {
    emptyEl.hidden = hasVisibleResult;
  }

  return sheetEl;
}

/**
 * Controla o feedback e visibilidade do botão mobile #btn-jump-result via IntersectionObserver.
 */
export function createJumpResultIndicator(btnEl) {
  const defaultLong = "Ver resultado ↓";
  const updatedLong = "Ver resultado (atualizado) ↓";
  const defaultShort = "Resultado ↓";
  const updatedShort = "Resultado atualizado ↓";

  let observer = null;
  let observedBoxes = [];
  const intersectingBoxes = new Set();

  const setLabel = (longText, shortText) => {
    if (!btnEl) return;
    const longSpan = btnEl.querySelector?.(".jump-label-long");
    const shortSpan = btnEl.querySelector?.(".jump-label-short");
    if (longSpan || shortSpan) {
      if (longSpan) longSpan.textContent = longText;
      if (shortSpan) shortSpan.textContent = shortText;
      return;
    }
    const labelSpan = btnEl.querySelector?.(".jump-label");
    if (labelSpan) {
      labelSpan.textContent = longText;
    } else {
      btnEl.textContent = longText;
    }
  };

  const resetLabel = () => {
    if (!btnEl) return;
    btnEl.classList?.remove("has-update");
    btnEl.setAttribute?.("aria-label", defaultLong);
    setLabel(defaultLong, defaultShort);
  };

  const syncHiddenFromVisibility = () => {
    if (!btnEl) return;
    if (observedBoxes.length === 0) {
      btnEl.hidden = true;
      return;
    }
    if (observer && intersectingBoxes.size > 0) {
      btnEl.hidden = true;
      resetLabel();
      return;
    }
    btnEl.hidden = false;
  };

  const disconnect = () => {
    if (observer) {
      observer.disconnect();
      observer = null;
    }
    observedBoxes = [];
    intersectingBoxes.clear();
    if (btnEl) btnEl.hidden = true;
  };

  const observePanel = (panelEl) => {
    disconnect();
    if (!btnEl || !panelEl) return;
    observedBoxes = Array.from(panelEl.querySelectorAll?.(".result-box:not([hidden])") || []);
    if (observedBoxes.length === 0) {
      btnEl.hidden = true;
      return;
    }
    if (typeof IntersectionObserver === "function") {
      observer = new IntersectionObserver(
        (entries) => {
          for (const entry of entries) {
            if (entry.isIntersecting) {
              intersectingBoxes.add(entry.target);
            } else {
              intersectingBoxes.delete(entry.target);
            }
          }
          syncHiddenFromVisibility();
        },
        { threshold: 0.01 },
      );
      for (const box of observedBoxes) {
        observer.observe(box);
      }
      // Fallback imediato antes do primeiro callback do observer.
      btnEl.hidden = false;
    } else {
      btnEl.hidden = false;
    }
  };

  return {
    markUpdated() {
      if (!btnEl) return;
      btnEl.classList?.add("has-update");
      btnEl.setAttribute?.("aria-label", updatedLong);
      setLabel(updatedLong, updatedShort);
      if (observedBoxes.length > 0 && intersectingBoxes.size === 0) {
        btnEl.hidden = false;
      }
    },
    clear() {
      resetLabel();
    },
    observePanel,
    disconnect,
  };
}
