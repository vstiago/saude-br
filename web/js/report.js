/**
 * Barra de relatório offline do saude-br:
 * Imprimir / Salvar PDF (Dossiê A4), copiar resumo, link compartilhável (#slug&s=...)
 * e QR Code SVG local com sanitização de dados pessoais.
 */

import {
  buildPlainTextSummary,
  collectPanelParameters,
  copyTextToClipboard,
  extractResultLines,
  mountReportToolbar,
  populatePrintDossier,
  renderShareQrInto,
} from "../vendor/ecobr/report-core.js";
import {
  buildFragmentShareUrl,
  parseFragmentShareHash,
  sanitizeShareFields,
} from "../vendor/ecobr/share-state-core.js";
import { ALLOWED_NON_PII_KEYS, assertZeroPii } from "./core.js";
import { isControlConditionallyHidden } from "./shell.js";

export const LEGAL_NOTICE =
  "Esta ferramenta NÃO é serviço médico — não faz diagnóstico, não avalia sintomas e não recomenda posologia ou tratamento. Use apenas informações públicas e evite inserir dados pessoais ou sensíveis de saúde.";

export const EMERGENCY_FOOTER_TEXT =
  "Emergência: SAMU 192 · Bombeiros 193 · CVV 188 · Disque Saúde / OuvSUS 136 · ANS 0800 701 9656.";

const PII_OPTIONS = { allowedKeys: ALLOWED_NON_PII_KEYS };
const NON_SHAREABLE_SLUGS = new Set(["cesta-medicamentos"]);

export const VAC_GRUPO_LABELS = Object.freeze({
  crianca: "Criança",
  adolescente: "Adolescente",
  adulto: "Adulto",
  idoso: "Idoso 60+",
  gestante: "Gestante",
  povos_indigenas: "Povos indígenas",
});
export const VALID_VAC_GRUPOS = new Set(Object.keys(VAC_GRUPO_LABELS));

export function isShareableSlug(slug) {
  return Boolean(slug && !NON_SHAREABLE_SLUGS.has(slug));
}

export function buildToolShareHash(baseUrl, slug, fields) {
  if (!isShareableSlug(slug)) return "";
  assertZeroPii(fields, "compartilhamento");
  const cleanFields = sanitizeShareFields(fields, { piiOptions: PII_OPTIONS });
  assertZeroPii(cleanFields, "compartilhamento");
  const fullUrl = buildFragmentShareUrl({
    baseUrl,
    slug,
    payload: { v: 1, fields: cleanFields },
    format: "slug_and_s",
    piiOptions: PII_OPTIONS,
  });
  const hashIdx = fullUrl.indexOf("#");
  return hashIdx >= 0 ? fullUrl.slice(hashIdx) : "";
}

function isHiddenWithin(el, boundary) {
  let cur = el;
  while (cur && cur !== boundary) {
    if (cur.hidden || cur.getAttribute?.("aria-hidden") === "true") return true;
    if (cur.style && cur.style.display === "none") return true;
    cur = cur.parentElement;
  }
  return false;
}

function findResultBoxForForm(panelEl, formEl) {
  if (!panelEl || !formEl) return null;
  const targetId = formEl.getAttribute?.("data-result-target") || "";
  if (targetId) {
    const doc = panelEl.ownerDocument || (typeof document !== "undefined" ? document : null);
    const targeted = doc?.getElementById?.(targetId) || null;
    if (targeted && panelEl.contains?.(targeted) && targeted.classList?.contains("result-box")) {
      return !targeted.hidden && !isHiddenWithin(targeted, panelEl) ? targeted : null;
    }
  }
  let sib = formEl.nextElementSibling;
  while (sib) {
    if (sib.tagName === "FORM") break;
    if (sib.classList?.contains("result-box")) {
      return !sib.hidden && !isHiddenWithin(sib, panelEl) ? sib : null;
    }
    const nested = sib.querySelector?.(".result-box");
    if (nested) {
      return !nested.hidden && !isHiddenWithin(nested, panelEl) ? nested : null;
    }
    sib = sib.nextElementSibling;
  }
  const parent = formEl.parentElement;
  if (parent && parent !== panelEl && typeof parent.querySelectorAll === "function") {
    const boxes = Array.from(parent.querySelectorAll(".result-box")).filter(
      (b) => !b.hidden && !isHiddenWithin(b, panelEl),
    );
    if (boxes.length === 1) return boxes[0];
  }
  const sheet = panelEl.querySelector?.(".result-sheet");
  if (sheet && typeof sheet.querySelectorAll === "function") {
    const sheetBoxes = Array.from(sheet.querySelectorAll(".result-box")).filter(
      (b) =>
        !b.hidden &&
        !isHiddenWithin(b, panelEl) &&
        !b.closest?.('[data-report-ignore="true"]'),
    );
    if (sheetBoxes.length > 0) return sheetBoxes[0];
  }
  return null;
}

export function resolveReportScope(panelEl, activeForm = null) {
  if (!panelEl) return { scope: null, form: null };
  if (panelEl.id === "panel-medicamentos") {
    return { scope: panelEl, form: null };
  }
  if (
    activeForm &&
    panelEl.contains?.(activeForm) &&
    activeForm.isConnected !== false &&
    !activeForm.closest?.('[data-report-ignore="true"]') &&
    !isHiddenWithin(activeForm, panelEl)
  ) {
    return { scope: activeForm, form: activeForm };
  }
  const forms = Array.from(panelEl.querySelectorAll?.("form") || []).filter(
    (f) =>
      !f.closest?.("[data-report-toolbar]") &&
      !f.closest?.('[data-report-ignore="true"]') &&
      !isHiddenWithin(f, panelEl),
  );
  if (forms.length === 1) {
    return { scope: forms[0], form: forms[0] };
  }
  if (forms.length > 1) {
    const formWithResult = forms.find((f) => Boolean(findResultBoxForForm(panelEl, f)));
    const chosen = formWithResult || forms[0];
    return { scope: chosen, form: chosen };
  }
  return { scope: panelEl, form: null };
}

export function resolveFormForFields(panelEl, fields) {
  if (!panelEl || !fields || typeof fields !== "object") return null;
  const forms = Array.from(panelEl.querySelectorAll?.("form") || []).filter(
    (f) => !f.closest?.("[data-report-toolbar]") && !isHiddenWithin(f, panelEl),
  );
  if (forms.length === 0) return null;
  let bestForm = null;
  let bestCount = 0;
  for (const form of forms) {
    let count = 0;
    for (const id of Object.keys(fields)) {
      const ctrl = document.getElementById(id);
      if (ctrl && form.contains(ctrl)) count += 1;
    }
    if (count > bestCount) {
      bestCount = count;
      bestForm = form;
    }
  }
  return bestForm;
}

export function collectPanelFieldValues(panelEl, { activeForm = null } = {}) {
  const { scope } = resolveReportScope(panelEl, activeForm);
  if (!scope) return {};
  const fields = {};
  for (const ctrl of scope.querySelectorAll("input, select, textarea")) {
    if (!ctrl.id || ctrl.disabled) continue;
    if (ctrl.type === "button" || ctrl.type === "submit" || ctrl.type === "reset") continue;
    if (
      ctrl.getAttribute("data-no-persist") === "true" ||
      ctrl.getAttribute("data-report-ignore") === "true" ||
      ctrl.closest("[data-report-toolbar]")
    ) {
      continue;
    }
    if (isHiddenWithin(ctrl, scope) || isControlConditionallyHidden(ctrl, scope)) continue;
    if (ctrl.type === "checkbox") {
      fields[ctrl.id] = Boolean(ctrl.checked);
    } else {
      const val = String(ctrl.value ?? "").trim();
      if (val !== "") {
        fields[ctrl.id] = val;
      }
    }
  }
  return fields;
}

export function hydratePanelFields(panelEl, fields) {
  if (!panelEl || !fields || typeof fields !== "object") return 0;
  let restored = 0;
  for (const [id, rawVal] of Object.entries(fields)) {
    const ctrl = document.getElementById(id);
    if (!ctrl || !panelEl.contains(ctrl) || ctrl.disabled) continue;
    if (
      ctrl.getAttribute("data-no-persist") === "true" ||
      ctrl.getAttribute("data-report-ignore") === "true" ||
      ctrl.closest("[data-report-toolbar]")
    ) {
      continue;
    }
    if (ctrl.type === "checkbox") {
      ctrl.checked = rawVal === true;
      restored += 1;
    } else if (ctrl.tagName === "SELECT") {
      const target = String(rawVal ?? "");
      const hasOpt = Array.from(ctrl.options).some((opt) => opt.value === target);
      if (hasOpt) {
        ctrl.value = target;
        restored += 1;
      }
    } else if (ctrl.tagName === "INPUT" || ctrl.tagName === "TEXTAREA") {
      const nextVal = String(rawVal ?? "");
      if (ctrl.id === "vac-grupo" && !VALID_VAC_GRUPOS.has(nextVal)) {
        continue;
      }
      ctrl.value = nextVal;
      restored += 1;
    }
  }
  return restored;
}

export function parseIncomingShareHash(rawHash) {
  const parsed = parseFragmentShareHash(rawHash, { piiOptions: PII_OPTIONS });
  if (!parsed?.payload) return null;
  try {
    assertZeroPii(parsed.payload, "compartilhamento");
  } catch {
    return null;
  }
  return parsed;
}

const MAX_CNES_RESUMO_UNIDADES = 20;

export function collectActiveResultLines(panelEl, { activeForm = null } = {}) {
  if (!panelEl) return [];
  if (panelEl.id === "panel-medicamentos") {
    const lines = [];
    for (const box of Array.from(panelEl.querySelectorAll?.(".result-box:not([hidden])") || [])) {
      if (isHiddenWithin(box, panelEl)) continue;
      for (const line of extractResultLines(box, { maxLines: 24 })) {
        if (lines.length < 24 && !lines.includes(line)) {
          lines.push(line);
        }
      }
    }
    return lines;
  }
  const { form } = resolveReportScope(panelEl, activeForm);
  let targetBox = null;
  if (form) {
    targetBox = findResultBoxForForm(panelEl, form);
  } else {
    targetBox =
      Array.from(panelEl.querySelectorAll?.(".result-box:not([hidden])") || []).find(
        (b) => !isHiddenWithin(b, panelEl),
      ) || null;
  }
  if (!targetBox) return [];
  const lines = [];
  const boxLines = extractResultLines(targetBox, { maxLines: 24 });
  const rawReqDraft =
    panelEl.id === "panel-requerimentos"
      ? String(targetBox.querySelector?.("pre.req-template-text")?.textContent || "").trim()
      : "";
  const flatReqDraft = rawReqDraft ? rawReqDraft.replace(/\s+/g, " ").trim() : "";
  for (const line of boxLines) {
    if (flatReqDraft && line.replace(/\s+/g, " ").trim() === flatReqDraft) continue;
    if (lines.length < 24 && !lines.includes(line)) {
      lines.push(line);
    }
  }
  if (panelEl.id === "panel-saude-mental-raps") {
    const hasCvv = lines.some((l) => /cvv\s*188/i.test(l));
    if (!hasCvv) {
      lines.unshift(
        "Apoio imediato e sigiloso 24h: CVV 188 (gratuito e confidencial). Emergência: SAMU 192 / Bombeiros 193.",
      );
    }
  }
  if (panelEl.id === "panel-unidades-sus") {
    // Uma linha por unidade (endereço, telefone e link do mapa); a tabela/cartões ficam fora da
    // extração genérica (data-share-skip) e não competem com o teto de 24 linhas de cabeçalho.
    for (const node of Array.from(targetBox.querySelectorAll?.("[data-cnes-resumo]") || []).slice(
      0,
      MAX_CNES_RESUMO_UNIDADES,
    )) {
      const line = String(node.getAttribute?.("data-cnes-resumo") || "").trim();
      if (line && !lines.includes(line)) lines.push(line);
    }
  }
  return lines;
}

export function extractRequerimentoDraft(panelEl) {
  if (!panelEl || panelEl.id !== "panel-requerimentos") return "";
  const targetBox = Array.from(panelEl.querySelectorAll?.(".result-box:not([hidden])") || []).find(
    (b) => !isHiddenWithin(b, panelEl),
  );
  if (!targetBox) return "";
  return String(targetBox.querySelector?.("pre.req-template-text")?.textContent || "").trim();
}

export function collectFormattedPanelParameters(scope) {
  if (!scope) return [];
  return collectPanelParameters(scope).map((item) =>
    item?.id === "vac-grupo" && Object.hasOwn(VAC_GRUPO_LABELS, item.value)
      ? { ...item, value: VAC_GRUPO_LABELS[item.value] }
      : item,
  );
}

export function buildPanelPlainTextSummary({
  panelEl,
  tool,
  competencia,
  activeForm = null,
  scope = null,
  legalNotice = `${LEGAL_NOTICE} ${EMERGENCY_FOOTER_TEXT}`,
}) {
  const paramsLines = collectFormattedPanelParameters(scope);
  const resultLines = collectActiveResultLines(panelEl, { activeForm });
  const baseText = buildPlainTextSummary({
    appName: "saude-br",
    title: tool.title,
    competencia,
    paramsLines,
    resultLines,
    legalNotice,
    // Unidades SUS: não cortar as linhas por unidade no teto padrão de 22 resultados.
    maxResults: panelEl?.id === "panel-unidades-sus" ? resultLines.length : undefined,
  });
  const reqDraft = extractRequerimentoDraft(panelEl);
  if (!reqDraft) return baseText;
  const noticeLine = `Aviso: ${String(legalNotice || "").replace(/\s+/g, " ").trim()}`;
  if (baseText.endsWith(noticeLine)) {
    const beforeNotice = baseText.slice(0, baseText.length - noticeLine.length).trimEnd();
    return `${beforeNotice}\n\n--- Minuta pronta ---\n${reqDraft}\n\n${noticeLine}`;
  }
  return `${baseText}\n\n--- Minuta pronta ---\n${reqDraft}`;
}

function flashButtonLabel(btnEl, message, defaultLabel) {
  if (!btnEl) return;
  const previous = btnEl.dataset.defaultLabel || defaultLabel || btnEl.textContent;
  btnEl.dataset.defaultLabel = previous;
  btnEl.textContent = message;
  window.clearTimeout(Number(btnEl.dataset.flashTimer || 0));
  const timer = window.setTimeout(() => {
    btnEl.textContent = previous;
  }, 2400);
  btnEl.dataset.flashTimer = String(timer);
}

function buildSafeShareUrl(baseUrl, tool, panelEl, activeForm = null) {
  const rawFields = collectPanelFieldValues(panelEl, { activeForm });
  assertZeroPii(rawFields, "compartilhamento");
  const cleanFields = sanitizeShareFields(rawFields, { piiOptions: PII_OPTIONS });
  assertZeroPii(cleanFields, "compartilhamento");
  return buildFragmentShareUrl({
    baseUrl,
    slug: tool.slug,
    payload: { v: 1, fields: cleanFields },
    format: "slug_and_s",
    piiOptions: PII_OPTIONS,
  });
}

function formatNowBr() {
  try {
    return new Intl.DateTimeFormat("pt-BR", {
      dateStyle: "short",
      timeStyle: "short",
    }).format(new Date());
  } catch {
    return new Date().toISOString().slice(0, 16).replace("T", " ");
  }
}

export function createReportController({
  toolbarHost,
  printHeaderEl,
  printFooterEl,
  baseUrl,
  getActiveTool,
  getActiveForm = null,
  getCompetenciaLabel = null,
  getCopyPrivacyNote = null,
}) {
  let qrDialog = null;
  let qrContainer = null;
  let qrTitleEl = null;
  let qrNoticeEl = null;
  let qrUrlInput = null;
  let qrCopyBtn = null;
  let qrFeedbackEl = null;
  let currentQrUrl = "";

  function ensureQrDialog() {
    if (qrDialog) return qrDialog;
    qrDialog = document.createElement("dialog");
    qrDialog.className = "eco-dialog-card eco-qr-dialog no-print";
    qrDialog.setAttribute("aria-labelledby", "eco-qr-dialog-title");

    const head = document.createElement("div");
    head.className = "eco-dialog-head";
    qrTitleEl = document.createElement("h3");
    qrTitleEl.id = "eco-qr-dialog-title";
    qrTitleEl.textContent = "Compartilhar link e QR Code";
    const closeBtn = document.createElement("button");
    closeBtn.type = "button";
    closeBtn.className = "eco-dialog-close";
    closeBtn.setAttribute("aria-label", "Fechar diálogo de QR Code");
    closeBtn.textContent = "Fechar";
    closeBtn.addEventListener("click", () => qrDialog.close());
    head.appendChild(qrTitleEl);
    head.appendChild(closeBtn);

    const notice = document.createElement("p");
    notice.className = "qr-privacy-note";
    notice.textContent =
      "O link e o QR Code contêm os parâmetros preenchidos nesta simulação (sem dados pessoais). Evite compartilhar se revelar informação sensível de saúde.";
    qrNoticeEl = notice;

    qrContainer = document.createElement("div");
    qrContainer.className = "qr-code-frame";

    const urlWrap = document.createElement("div");
    urlWrap.className = "field qr-url-wrap";
    const urlLabel = document.createElement("label");
    urlLabel.setAttribute("for", "eco-qr-share-url");
    urlLabel.textContent = "Link para compartilhar";
    qrUrlInput = document.createElement("input");
    qrUrlInput.id = "eco-qr-share-url";
    qrUrlInput.type = "text";
    qrUrlInput.readOnly = true;
    qrUrlInput.className = "qr-url-input";
    const selectShareUrl = () => {
      qrUrlInput.select?.();
    };
    qrUrlInput.addEventListener("focus", selectShareUrl);
    qrUrlInput.addEventListener("click", selectShareUrl);
    urlWrap.appendChild(urlLabel);
    urlWrap.appendChild(qrUrlInput);

    const actions = document.createElement("div");
    actions.className = "actions-row qr-actions";
    qrCopyBtn = document.createElement("button");
    qrCopyBtn.type = "button";
    qrCopyBtn.className = "btn-primary";
    qrCopyBtn.textContent = "Copiar link";
    qrCopyBtn.addEventListener("click", async () => {
      if (!currentQrUrl) return;
      const ok = await copyTextToClipboard(currentQrUrl);
      flashButtonLabel(qrCopyBtn, ok ? "Link copiado!" : "Não foi possível copiar", "Copiar link");
      if (qrFeedbackEl) {
        qrFeedbackEl.textContent = ok
          ? "Link copiado localmente para a área de transferência."
          : "Selecione e copie manualmente o link exibido abaixo.";
      }
      if (!ok) qrUrlInput?.select?.();
    });

    qrFeedbackEl = document.createElement("p");
    qrFeedbackEl.className = "status-note";
    qrFeedbackEl.setAttribute("role", "status");
    qrFeedbackEl.setAttribute("aria-live", "polite");

    actions.appendChild(qrCopyBtn);
    qrDialog.appendChild(head);
    qrDialog.appendChild(notice);
    qrDialog.appendChild(qrContainer);
    qrDialog.appendChild(actions);
    qrDialog.appendChild(qrFeedbackEl);
    qrDialog.appendChild(urlWrap);

    qrDialog.addEventListener("click", (ev) => {
      if (ev.target === qrDialog) qrDialog.close();
    });

    document.body.appendChild(qrDialog);
    return qrDialog;
  }

  function setStatus(message, isError = false) {
    const statusEl = toolbarHost?.querySelector(".report-toolbar-status");
    if (!statusEl) return;
    statusEl.textContent = message;
    statusEl.hidden = !message;
    statusEl.classList.toggle("is-error", Boolean(isError));
  }

  function isShareableTool(tool) {
    return isShareableSlug(tool?.slug);
  }

  function getCompetenciaText() {
    const raw =
      typeof getCompetenciaLabel === "function" ? String(getCompetenciaLabel() || "").trim() : "";
    return raw || "regras oficiais locais";
  }

  function getActiveContext() {
    const tool = getActiveTool?.();
    if (!tool) return null;
    const panelEl = document.getElementById(`panel-${tool.slug}`);
    if (!panelEl) return null;
    const rawForm = typeof getActiveForm === "function" ? getActiveForm(tool, panelEl) : null;
    const { scope, form } = resolveReportScope(panelEl, rawForm);
    return { tool, panelEl, activeForm: form, scope };
  }

  function preparePrintDossier() {
    const ctx = getActiveContext();
    if (!ctx) return;
    const { tool, panelEl, activeForm, scope } = ctx;
    const isolatedPcdt =
      typeof window !== "undefined" && Boolean(window.__saudeBrPcdtIsolatedPrint);
    const paramsLines = !isolatedPcdt && scope ? collectFormattedPanelParameters(scope) : [];
    const shareable = !isolatedPcdt && isShareableTool(tool);
    let shareUrl = "";
    if (shareable) {
      try {
        shareUrl = buildSafeShareUrl(baseUrl, tool, panelEl, activeForm);
      } catch {
        shareUrl = "";
      }
    }
    const comp = getCompetenciaText();
    const compDossier =
      comp === "regras oficiais locais" ? comp : `${comp} (regras oficiais locais)`;
    populatePrintDossier({
      headerEl: printHeaderEl,
      footerEl: printFooterEl,
      appName: "saude-br",
      title: isolatedPcdt ? "Checklist documental LME / PCDT" : tool.title,
      category: tool.categoryLabel,
      competencia: compDossier,
      paramsLines,
      shareUrl,
      includeQr: shareable && Boolean(shareUrl),
      legalNotice: `${LEGAL_NOTICE} ${EMERGENCY_FOOTER_TEXT}`,
      generatedAtLabel: formatNowBr(),
      darkColor: "#182430",
    });
  }

  function handlePrint() {
    preparePrintDossier();
    window.print();
  }

  async function handleCopySummary(btn) {
    const ctx = getActiveContext();
    if (!ctx) return;
    const { tool, panelEl, activeForm, scope } = ctx;
    const text = buildPanelPlainTextSummary({
      panelEl,
      tool,
      competencia: getCompetenciaText(),
      activeForm,
      scope,
      legalNotice: `${LEGAL_NOTICE} ${EMERGENCY_FOOTER_TEXT}`,
    });
    const ok = await copyTextToClipboard(text);
    flashButtonLabel(btn, ok ? "Resumo copiado!" : "Falha ao copiar", "Copiar resumo");
    const privacyNote =
      ok && typeof getCopyPrivacyNote === "function"
        ? String(getCopyPrivacyNote(panelEl, "summary") || "").trim()
        : "";
    setStatus(
      ok
        ? privacyNote
          ? `Resumo copiado em texto simples. ${privacyNote}`
          : "Resumo copiado em texto simples."
        : "Não foi possível acessar a área de transferência.",
      !ok,
    );
  }

  async function handleCopyLink(btn) {
    const ctx = getActiveContext();
    if (!ctx) return;
    const { tool, panelEl, activeForm } = ctx;
    if (!isShareableTool(tool)) {
      setStatus(
        "A cesta fica apenas em memória nesta aba — link compartilhável não é gerado. Use Imprimir / Salvar PDF ou Copiar resumo.",
        false,
      );
      return;
    }
    try {
      const shareUrl = buildSafeShareUrl(baseUrl, tool, panelEl, activeForm);
      const ok = await copyTextToClipboard(shareUrl);
      flashButtonLabel(btn, ok ? "Link copiado!" : "Falha ao copiar", "Copiar link");
      const privacyNote =
        ok && typeof getCopyPrivacyNote === "function"
          ? String(getCopyPrivacyNote(panelEl, "link") || "").trim()
          : "";
      setStatus(
        ok
          ? privacyNote
            ? `Link gerado no fragmento (#) da URL. ${privacyNote}`
            : "Link gerado no fragmento (#) da URL. Evite compartilhar se revelar informação sensível."
          : "Não foi possível acessar a área de transferência.",
        !ok,
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      const isTooLarge = msg.includes("tamanho máximo");
      flashButtonLabel(
        btn,
        isTooLarge ? "Estado muito longo" : "Bloqueado (privacidade)",
        "Copiar link",
      );
      setStatus(
        isTooLarge
          ? "Estado muito longo para gerar link/QR Code. Reduza o texto preenchido."
          : "Link não gerado: remova possíveis dados pessoais (CPF, CNS, telefone, e-mail ou CID) dos campos.",
        true,
      );
    }
  }

  function handleOpenQr() {
    const ctx = getActiveContext();
    if (!ctx) return;
    const { tool, panelEl, activeForm } = ctx;
    if (!isShareableTool(tool)) {
      setStatus(
        "A cesta fica apenas em memória nesta aba — QR Code não é gerado. Use Imprimir / Salvar PDF ou Copiar resumo.",
        false,
      );
      return;
    }
    let shareUrl = "";
    try {
      shareUrl = buildSafeShareUrl(baseUrl, tool, panelEl, activeForm);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      const isTooLarge = msg.includes("tamanho máximo");
      setStatus(
        isTooLarge
          ? "Estado muito longo para gerar link/QR Code. Reduza o texto preenchido."
          : "QR Code não gerado: remova possíveis dados pessoais (CPF, CNS, telefone, e-mail ou CID) dos campos.",
        true,
      );
      return;
    }

    const dialog = ensureQrDialog();
    currentQrUrl = shareUrl;
    if (qrTitleEl) qrTitleEl.textContent = `QR Code · ${tool.shortTitle}`;
    if (qrNoticeEl) {
      const baseNotice =
        "O link e o QR Code contêm os parâmetros preenchidos nesta simulação (sem dados pessoais). Evite compartilhar se revelar informação sensível de saúde.";
      const extraNote =
        typeof getCopyPrivacyNote === "function"
          ? String(getCopyPrivacyNote(panelEl, "qr") || "").trim()
          : "";
      qrNoticeEl.textContent = extraNote ? `${baseNotice} ${extraNote}` : baseNotice;
    }
    if (qrUrlInput) qrUrlInput.value = shareUrl;
    if (qrFeedbackEl) qrFeedbackEl.textContent = "";
    renderShareQrInto(qrContainer, shareUrl, {
      size: 184,
      label: `QR Code para abrir ${tool.shortTitle}`,
      darkColor: "#182430",
      lightColor: "#ffffff",
    });
    if (typeof dialog.showModal === "function") {
      dialog.showModal();
    } else {
      dialog.setAttribute("open", "");
    }
  }

  function renderToolbar() {
    if (!toolbarHost) return;
    const tool = getActiveTool?.();
    const shareable = isShareableTool(tool);
    mountReportToolbar(toolbarHost, {
      buttons: [
        {
          id: "btn-report-print",
          label: "Imprimir / Salvar PDF",
          className: "eco-util-btn report-btn-primary",
          onClick: handlePrint,
        },
        {
          id: "btn-report-summary",
          label: "Copiar resumo",
          className: "eco-util-btn",
          onClick: (ev) => handleCopySummary(ev.currentTarget),
        },
        {
          id: "btn-report-link",
          label: "Copiar link",
          className: "eco-util-btn",
          onClick: (ev) => handleCopyLink(ev.currentTarget),
        },
        {
          id: "btn-report-qr",
          label: "QR Code",
          className: "eco-util-btn",
          onClick: handleOpenQr,
        },
      ],
    });

    const bar = toolbarHost.querySelector("[data-report-toolbar]");
    if (bar) {
      const hint = document.createElement("span");
      hint.id = "report-toolbar-status";
      hint.className = "report-toolbar-status";
      hint.setAttribute("role", "status");
      hint.setAttribute("aria-live", "polite");
      if (!shareable) {
        for (const btnId of ["btn-report-link", "btn-report-qr"]) {
          const btnEl = bar.querySelector(`#${btnId}`);
          if (btnEl) {
            btnEl.disabled = true;
            btnEl.setAttribute("aria-describedby", "report-toolbar-status");
            btnEl.title =
              "Cesta mantida apenas em memória desta aba — link e QR Code não são gerados.";
          }
        }
      }
      if (!shareable && tool) {
        hint.textContent =
          "A cesta fica apenas em memória nesta aba — link e QR Code não são gerados. Use Imprimir / Salvar PDF ou Copiar resumo.";
        hint.hidden = false;
      } else {
        hint.hidden = true;
      }
      bar.appendChild(hint);
    }
  }

  function clearDossier() {
    if (printHeaderEl) printHeaderEl.innerHTML = "";
    if (printFooterEl) printFooterEl.innerHTML = "";
  }

  return {
    renderToolbar,
    preparePrintDossier,
    clearDossier,
  };
}
