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

export const LEGAL_NOTICE =
  "Esta ferramenta NÃO é serviço médico — não faz diagnóstico, não avalia sintomas e não recomenda posologia ou tratamento. Use apenas informações públicas e evite inserir dados pessoais ou sensíveis de saúde.";

export const EMERGENCY_FOOTER_TEXT =
  "Emergência: SAMU 192 · Bombeiros 193 · CVV 188 · Disque Saúde / OuvSUS 136 · ANS 0800 701 9656.";

const PII_OPTIONS = { allowedKeys: ALLOWED_NON_PII_KEYS };

export function collectPanelFieldValues(panelEl) {
  if (!panelEl) return {};
  const fields = {};
  for (const ctrl of panelEl.querySelectorAll("input, select, textarea")) {
    if (!ctrl.id || ctrl.disabled) continue;
    if (ctrl.type === "button" || ctrl.type === "submit" || ctrl.type === "reset") continue;
    if (
      ctrl.getAttribute("data-no-persist") === "true" ||
      ctrl.getAttribute("data-report-ignore") === "true" ||
      ctrl.closest("[data-report-toolbar]")
    ) {
      continue;
    }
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
      ctrl.value = String(rawVal ?? "");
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

function collectActiveResultLines(panelEl) {
  if (!panelEl) return [];
  const boxes = Array.from(panelEl.querySelectorAll(".result-box:not([hidden])"));
  const lines = [];
  for (const box of boxes) {
    const boxLines = extractResultLines(box, { maxLines: 20 });
    for (const line of boxLines) {
      if (lines.length < 24 && !lines.includes(line)) {
        lines.push(line);
      }
    }
  }
  return lines;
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

function buildSafeShareUrl(baseUrl, tool, panelEl) {
  const rawFields = collectPanelFieldValues(panelEl);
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
}) {
  let qrDialog = null;
  let qrContainer = null;
  let qrTitleEl = null;
  let qrCopyBtn = null;
  let qrFeedbackEl = null;
  let currentQrUrl = "";

  function ensureQrDialog() {
    if (qrDialog) return qrDialog;
    qrDialog = document.createElement("dialog");
    qrDialog.className = "eco-dialog-card eco-qr-dialog no-print";
    qrDialog.setAttribute("aria-label", "Compartilhar consulta por QR Code");

    const head = document.createElement("div");
    head.className = "eco-dialog-head";
    qrTitleEl = document.createElement("h3");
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

    qrContainer = document.createElement("div");
    qrContainer.className = "qr-code-frame";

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
          : "Copie manualmente o endereço exibido na barra do navegador.";
      }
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

  function getActiveContext() {
    const tool = getActiveTool?.();
    if (!tool) return null;
    const panelEl = document.getElementById(`panel-${tool.slug}`);
    if (!panelEl) return null;
    return { tool, panelEl };
  }

  function preparePrintDossier() {
    const ctx = getActiveContext();
    if (!ctx) return;
    const { tool, panelEl } = ctx;
    const paramsLines = collectPanelParameters(panelEl);
    let shareUrl = "";
    try {
      shareUrl = buildSafeShareUrl(baseUrl, tool, panelEl);
    } catch {
      shareUrl = "";
    }
    populatePrintDossier({
      headerEl: printHeaderEl,
      footerEl: printFooterEl,
      appName: "saude-br",
      title: tool.title,
      category: tool.categoryLabel,
      competencia: "2026 (regras oficiais locais)",
      paramsLines,
      shareUrl,
      includeQr: Boolean(shareUrl),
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
    const { tool, panelEl } = ctx;
    const paramsLines = collectPanelParameters(panelEl);
    const resultLines = collectActiveResultLines(panelEl);
    const text = buildPlainTextSummary({
      appName: "saude-br",
      title: tool.title,
      competencia: "2026",
      paramsLines,
      resultLines,
      legalNotice: `${LEGAL_NOTICE} ${EMERGENCY_FOOTER_TEXT}`,
    });
    const ok = await copyTextToClipboard(text);
    flashButtonLabel(btn, ok ? "Resumo copiado!" : "Falha ao copiar", "Copiar resumo");
    setStatus(
      ok
        ? "Resumo copiado em texto simples."
        : "Não foi possível acessar a área de transferência.",
      !ok,
    );
  }

  async function handleCopyLink(btn) {
    const ctx = getActiveContext();
    if (!ctx) return;
    const { tool, panelEl } = ctx;
    try {
      const shareUrl = buildSafeShareUrl(baseUrl, tool, panelEl);
      const ok = await copyTextToClipboard(shareUrl);
      flashButtonLabel(btn, ok ? "Link copiado!" : "Falha ao copiar", "Copiar link");
      setStatus(
        ok
          ? "Link gerado no fragmento (#) da URL. Evite compartilhar se revelar informação sensível."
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
    const { tool, panelEl } = ctx;
    let shareUrl = "";
    try {
      shareUrl = buildSafeShareUrl(baseUrl, tool, panelEl);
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
      hint.className = "report-toolbar-status";
      hint.setAttribute("role", "status");
      hint.setAttribute("aria-live", "polite");
      hint.hidden = true;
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
