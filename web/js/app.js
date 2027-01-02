/**
 * Interface principal PWA offline do saude-br.
 * Executa 100% no navegador com proteção estrita de privacidade (sem envio de dados).
 */

import {
  compareScenarios,
  createScenarioSnapshot,
  renderCompareTable,
} from "../vendor/ecobr/compare-core.js";
import {
  bindHubSearchShortcuts,
  createCommandPalette,
  formatShortcutLabel,
  normalizeSearchText,
} from "../vendor/ecobr/eco-shell.js";
import { initEcoPrefs } from "../vendor/ecobr/prefs.js";
import { copyTextToClipboard } from "../vendor/ecobr/report-core.js";
import { createSharedStateStore } from "../vendor/ecobr/shared-state-core.js";
import {
  auditarFaixasEtariasAns,
  auditarReajustePlanoSaude,
  avaliarCarenciasEPortabilidadeAns,
  avaliarManutencaoRescisaoAns,
  avaliarPrazosECoberturaAns,
  avaliarReembolsoEDescredenciamentoAns,
  avaliarRnEUrgenciaCarenciaAns,
  consultarOperadoraAns,
  consultarRolAnsTuss,
  loadOperadorasAns,
  loadRolAns,
} from "./ans.js";
import {
  compareDecimalStrings,
  formatCnesResumoUi,
  formatNormativeNoteText,
  scrubLegacyRedirectFields,
  validateCmedAuditAmounts,
} from "./app-helpers.js";
import {
  MODULE_IDS,
  TOOL_CATEGORIES,
  TOOL_MAP,
  TOOLS_CATALOG,
  TRIAGE_OPTIONS,
} from "./catalog.js";
import {
  MAPA_SEARCH_BASE_URL,
  buscarUnidadesSusCnes,
  formatCnesUnidadeResumo,
  formatTelefoneCnes,
  loadCnesUf,
} from "./cnes.js";
import {
  ALLOWED_NON_PII_KEYS,
  addDaysIso,
  assertZeroPii,
  formatBrlFromCents,
  formatIsoToBrDate,
  parseBrDateToIso,
  toCents,
} from "./core.js";
import {
  auditarPrecoCmed,
  avaliarImportacaoExcepcionalPf,
  classificarReceitaMedicamento,
  consultarMedicamentoUnificado,
  ensureMedsShardsForQuery,
  planejarCestaMedicamentos,
  validarReceitaAdministrativa,
} from "./medicamentos.js";
import {
  avaliarAcessoProntuario,
  avaliarDireitosDoacaoSangueMedula,
  avaliarDireitosPaciente,
  avaliarFilaRegulacaoSus,
  avaliarGestanteERaps,
  gerarRequerimentoAdministrativo,
} from "./paciente.js";
import {
  VALID_VAC_GRUPOS,
  buildToolShareHash,
  createReportController,
  hydratePanelFields,
  isShareableSlug,
  parseIncomingShareHash,
  resolveFormForFields,
} from "./report.js";
import {
  applyBrDateMask,
  bindDateDaysSync,
  bindPresetButtons,
  bindProgressiveDisclosure,
  captureReportToolbarAnchor,
  createJumpResultIndicator,
  createMemoryStorageAdapter,
  mountResultSheet,
  registerReactiveTool,
  restoreReportToolbar,
  validateNumericInput,
} from "./shell.js";
import {
  avaliarAcessoRenameEFaltaSus,
  avaliarFarmaciaPopular,
  avaliarTfdSus,
  buscarFarmaciasCredenciadasPfpb,
  calcularCalendarioLmeCeaf,
  consultarChecklistLmePcdt,
  consultarConitecPcdts,
  consultarOpmSigtap,
  loadConitecPcdts,
  loadOpmSigtap,
  loadPfpbShard,
} from "./sus.js";
import { consultarCalendarioVacinalPni } from "./vacinas.js";
import { registerSaudeBrWebMcp } from "./webmcp.js";

const ROOT_URL = new URL("../", import.meta.url);
const rootAssetUrl = (relPath) => new URL(relPath, ROOT_URL).toString();
const DEFAULT_PAGE_TITLE = "saude-br — Guia Cívico de Saúde Pública, Medicamentos e Planos";

const UFS = [
  "AC", "AL", "AM", "AP", "BA", "CE", "DF", "ES", "GO", "MA", "MG", "MS", "MT",
  "PA", "PB", "PE", "PI", "PR", "RJ", "RN", "RO", "RR", "RS", "SC", "SE", "SP", "TO",
];

const runtime = {
  paramsBundle: null,
  medsManifest: null,
  medsIndex: [],
  medsShards: {},
  cnesManifest: null,
  cnesShards: {},
  pfpbManifest: null,
  pfpbShards: {},
  cnesBaseUrl: rootAssetUrl("data/cnes"),
  medsBaseUrl: rootAssetUrl("data/meds"),
  pfpbBaseUrl: rootAssetUrl("data/pfpb"),
  rolAnsManifest: null,
  rolAnsData: null,
  rolAnsBaseUrl: rootAssetUrl("data/ans"),
  operadorasAnsManifest: null,
  operadorasAnsData: null,
  operadorasAnsBaseUrl: rootAssetUrl("data/ans/"),
  opmSigtapManifest: null,
  opmSigtapData: null,
  opmSigtapBaseUrl: rootAssetUrl("data/sigtap/"),
  conitecPcdtsManifest: null,
  conitecPcdtsData: null,
  conitecPcdtsBaseUrl: rootAssetUrl("data/conitec/"),
  lastVacinasResult: null,
};

const VALID_CNES_HABILITACOES = new Set(["todas", "cacon_unacon", "cer", "hemocentro", "crie"]);
const VALID_CNES_CATEGORIAS = new Set([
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

function isSafeGovBrHttpsUrl(raw) {
  if (typeof raw !== "string" || !raw.startsWith("https://")) return false;
  try {
    const parsed = new URL(raw);
    const host = parsed.hostname.toLowerCase();
    return (
      parsed.protocol === "https:" &&
      !parsed.username &&
      !parsed.password &&
      (host === "gov.br" || host.endsWith(".gov.br"))
    );
  } catch {
    return false;
  }
}

function getSessionUfSafe() {
  try {
    const profile = typeof sessionStore !== "undefined" ? sessionStore?.load?.() : null;
    const rawUf = String(profile?.uf || "")
      .trim()
      .toUpperCase();
    return UF_SET.has(rawUf) ? rawUf : "";
  } catch {
    return "";
  }
}

function openCnesWithFilter({ categoria = "todas", habilitacao = "todas", uf = "" } = {}) {
  const safeCat = VALID_CNES_CATEGORIAS.has(categoria) ? categoria : "todas";
  const safeHab = VALID_CNES_HABILITACOES.has(habilitacao) ? habilitacao : "todas";
  const explicitUf = String(uf || "")
    .trim()
    .toUpperCase();
  const safeUf = UF_SET.has(explicitUf) ? explicitUf : getSessionUfSafe();
  const shareFields = {
    "cnes-categoria": safeCat,
    "cnes-habilitacao": safeHab,
  };
  if (safeUf) shareFields["cnes-uf"] = safeUf;
  const shouldRedirect =
    isOnStaticSubpage() && (document.body.dataset.initialTool || "") !== "unidades-sus";
  const hash = shouldRedirect
    ? buildToolShareHash(ROOT_URL.toString(), "unidades-sus", shareFields)
    : "";
  if (!shouldRedirect) {
    setPendingHandoff("unidades-sus", {
      categoria: safeCat,
      habilitacao: safeHab,
      uf: safeUf,
      autoSearch: true,
    });
  }
  if (openTool("unidades-sus", { hash })) return;
}

function openCnesWithHabilitacao(hab, uf = "") {
  openCnesWithFilter({ categoria: "todas", habilitacao: hab, uf });
}

function parseStrictNonNegInt(
  raw,
  label,
  { allowEmptyDefault = null, min = 0, max = null } = {},
) {
  const trimmed = typeof raw === "string" ? raw.trim() : "";
  if (trimmed === "") {
    if (allowEmptyDefault !== null) return allowEmptyDefault;
    throw new Error(`${label} é obrigatório (informe um número inteiro).`);
  }
  if (!/^\d+$/.test(trimmed)) {
    throw new Error(`${label} deve ser um número inteiro válido (somente dígitos).`);
  }
  const n = Number.parseInt(trimmed, 10);
  if (!Number.isSafeInteger(n) || n < min || (max !== null && n > max)) {
    const range = max !== null ? `entre ${min} e ${max}` : `>= ${min}`;
    throw new Error(`${label} deve estar ${range}.`);
  }
  return n;
}

function el(tag, attrs = {}, text = null) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== null && v !== undefined) node.setAttribute(k, String(v));
  }
  if (text !== null) node.textContent = String(text);
  return node;
}

function clearAndShow(
  container,
  tone = "neutral",
  { notifyJump = !navState.suppressJumpUpdate } = {},
) {
  container.innerHTML = "";
  container.hidden = false;
  container.className = "result-box";
  if (tone === "ok") container.classList.add("is-ok");
  if (tone === "warn") container.classList.add("is-warn");
  if (tone === "alert") container.classList.add("is-alert");
  const sheet = container.closest?.(".result-sheet");
  const emptyEl = sheet?.querySelector?.(".result-empty");
  if (emptyEl) emptyEl.hidden = true;
  if (navState.activeTool) {
    const activePanel = document.getElementById(`panel-${navState.activeTool}`);
    if (activePanel?.contains?.(container)) {
      navState.jumpIndicator?.observePanel?.(activePanel);
      if (notifyJump) navState.jumpIndicator?.markUpdated();
    }
  }
}

function syncResultEmptyVisibility(panelOrSheetEl) {
  const sheet = panelOrSheetEl?.classList?.contains("result-sheet")
    ? panelOrSheetEl
    : panelOrSheetEl?.querySelector?.(".result-sheet") || null;
  if (!sheet) return;
  const emptyEl = sheet.querySelector(".result-empty");
  if (!emptyEl) return;
  const hasVisibleResult = Boolean(sheet.querySelector(".result-box:not([hidden])"));
  emptyEl.hidden = hasVisibleResult;
}

function clearResultBox(boxEl) {
  if (!boxEl) return;
  boxEl.hidden = true;
  boxEl.textContent = "";
  const sheet = boxEl.closest?.(".result-sheet") || null;
  syncResultEmptyVisibility(sheet);
  if (navState.activeTool) {
    const activePanel = document.getElementById(`panel-${navState.activeTool}`);
    if (activePanel?.contains?.(boxEl)) {
      navState.jumpIndicator?.observePanel?.(activePanel);
    }
  }
}

// Handoffs trafegam exclusivamente em memória transitória (nunca em URL ou sessão).
let pendingHandoff = null;

function setPendingHandoff(target, payload = {}) {
  if (!target || !MODULE_IDS.includes(target)) {
    pendingHandoff = null;
    return;
  }
  pendingHandoff = {
    target,
    payload: payload && typeof payload === "object" ? { ...payload } : {},
  };
}

function consumePendingHandoff(target) {
  if (!pendingHandoff) return null;
  const current = pendingHandoff;
  pendingHandoff = null;
  if (current.target !== target) return null;
  return current.payload;
}

function buildStaticHandoffHash(target, payload = {}) {
  if (!payload || typeof payload !== "object") return "";
  if (typeof buildToolShareHash === "function" && typeof ROOT_URL !== "undefined") {
    if (target === "validador-receitas" && payload.tipo_receita) {
      return buildToolShareHash(ROOT_URL.toString(), target, {
        "rec-tipo": String(payload.tipo_receita),
      });
    }
    if (target === "requerimentos" && payload.tipo_modelo) {
      return buildToolShareHash(ROOT_URL.toString(), target, {
        "req-modelo": String(payload.tipo_modelo),
      });
    }
    if (target === "vacinas" && payload.grupo) {
      return buildToolShareHash(ROOT_URL.toString(), target, {
        "vac-grupo": String(payload.grupo),
      });
    }
    if (target === "direito-acompanhante" && payload.perfil_acompanhante) {
      return buildToolShareHash(ROOT_URL.toString(), target, {
        "pac-perfil": String(payload.perfil_acompanhante),
      });
    }
    if (target === "filas-regulacao" && payload.tipo_demanda) {
      return buildToolShareHash(ROOT_URL.toString(), target, {
        "fila-tipo": String(payload.tipo_demanda),
      });
    }
    if (target === "carencias-portabilidade-ans" && payload.modo) {
      const fields = { "ans-modo": String(payload.modo) };
      if (Object.hasOwn(payload, "descredenciamento_hospital_rn585")) {
        fields["ans-descred"] = Boolean(payload.descredenciamento_hospital_rn585);
      }
      if (Object.hasOwn(payload, "perda_vinculo_ou_extincao")) {
        fields["ans-perda"] = Boolean(payload.perda_vinculo_ou_extincao);
      }
      return buildToolShareHash(ROOT_URL.toString(), target, fields);
    }
  }
  if (
    target === "cesta-medicamentos" ||
    target === "conitec-pcdts" ||
    (target === "farmacia-popular" && payload.indicacao) ||
    (target === "falta-sus" && payload.pcdt_slug)
  ) {
    return "#privacidade";
  }
  return "";
}

function navigateWithHandoff(target, payload = {}) {
  if (
    typeof isOnStaticSubpage === "function" &&
    isOnStaticSubpage() &&
    target !== (document.body.dataset.initialTool || "")
  ) {
    pendingHandoff = null;
    return openTool(target, { hash: buildStaticHandoffHash(target, payload) });
  }
  setPendingHandoff(target, payload);
  return openTool(target);
}

const CLASSE_REGULATORIA_TO_REC_TIPO = Object.freeze({
  isento_ou_simples: "simples",
  antimicrobiano: "antimicrobiano",
  lista_c1: "controle_especial_c1",
  lista_b1: "notificacao_b1_b2_azul",
  lista_b2: "notificacao_b1_b2_azul",
  lista_a: "notificacao_a_amarela",
  lista_c2: "retinoide_c2",
  lista_c3: "lista_c3",
  lista_c5: "lista_c5",
  retencao_glp1: "retencao_glp1",
});

function mapClasseRegulatoriaToRecTipo(classeRegulatoria) {
  const key = String(classeRegulatoria ?? "").trim();
  return Object.hasOwn(CLASSE_REGULATORIA_TO_REC_TIPO, key)
    ? CLASSE_REGULATORIA_TO_REC_TIPO[key]
    : "simples";
}

function normalizeCatalogText(raw) {
  return String(raw ?? "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toUpperCase()
    .replace(/\s+/g, " ")
    .trim();
}

function resolvePfpbIndicacaoForMedItem(item, paramsBundle) {
  const itens = paramsBundle?.farmacia_popular_elenco?.itens;
  if (!Array.isArray(itens) || !item) return null;
  const paNorm = normalizeCatalogText(item.principio_ativo_norm || item.principio_ativo || "");
  if (!paNorm) return null;
  const exactMatches = itens.filter((entry) => {
    const entryNorm = normalizeCatalogText(entry?.principio_ativo_norm || entry?.principio_ativo || "");
    return entryNorm && entryNorm === paNorm;
  });
  let matches = exactMatches;
  if (matches.length === 0) {
    matches = itens.filter((entry) => {
      const entryNorm = normalizeCatalogText(entry?.principio_ativo_norm || entry?.principio_ativo || "");
      return entryNorm && paNorm.includes(entryNorm);
    });
  }
  const indicacoes = [...new Set(matches.map((m) => String(m?.indicacao || "").trim()).filter(Boolean))];
  if (indicacoes.length === 1) return indicacoes[0];
  if (indicacoes.length > 1) {
    const labelNorm = normalizeCatalogText(item.principio_ativo || "");
    if (indicacoes.includes("rinite") && labelNorm.includes("NASAL")) return "rinite";
    if (indicacoes.includes("asma") && (labelNorm.includes("INALA") || labelNorm.includes("AEROS"))) {
      return "asma";
    }
  }
  return null;
}

function extractBrlInputValue(brlText) {
  const cleaned = String(brlText ?? "")
    .replace(/R\$/gi, "")
    .replace(/\s+/g, "")
    .trim();
  return cleaned;
}

function formatPctPtBr(raw) {
  const s = String(raw ?? "").trim();
  if (/^-?\d+\.\d+$/.test(s)) {
    return s.replace(".", ",");
  }
  return s
    .replace(
      /(?<!\d)(\d+)\.(\d{1,2})(?=\s*(?:%|×|x\b|p\.p\.|ponto|km\b|ano\(s\)|anos?\b|>=))/gi,
      "$1,$2",
    )
    .replace(/\(atual:\s*(\d+)\.(\d+)\)/gi, "(atual: $1,$2)");
}

function formatDecimalPtBr(raw) {
  const s = String(raw ?? "").trim();
  return /^-?\d+\.\d+$/.test(s) ? s.replace(".", ",") : s;
}

function formatCmedAuditDisplay(res) {
  const icmsRaw = res?.aliquota_icms_usada
    ? String(res.aliquota_icms_usada).endsWith("%")
      ? String(res.aliquota_icms_usada)
      : `${res.aliquota_icms_usada}%`
    : "-";
  const icmsLabel = formatPctPtBr(icmsRaw);
  const resumoText = formatPctPtBr(res?.resumo || `Status: ${res?.status || "-"}`);
  let diffText = "";
  if (res?.status === "acima_do_teto" && res?.diferenca_brl) {
    const pct = formatPctPtBr(res.percentual_acima ?? "0,00");
    diffText = `Diferença: ${res.diferenca_brl} (${pct}% sobre o teto)`;
  } else if (res?.status === "dentro_do_teto" && res?.diferenca_brl) {
    const rawDiff = String(res.diferenca_brl).trim();
    const absDiff = rawDiff.replace(/^-/, "").trim();
    diffText =
      absDiff === "R$ 0,00" || absDiff === "0,00"
        ? "No limite exato do teto (R$ 0,00)"
        : `Abaixo do teto em ${absDiff}`;
  }
  return { icmsLabel, resumoText, diffText };
}

function buildLocalPfpbFallbackMatches(consulta, uf, paramsBundle) {
  const itens = paramsBundle?.farmacia_popular_elenco?.itens;
  if (!Array.isArray(itens) || !consulta) return [];
  const normWithUnits = (s) =>
    normalizeCatalogText(s).replace(/(\d)\s+(MG|MCG|G|ML|UI)\b/g, "$1$2");
  const tokens = normWithUnits(consulta).split(" ").filter((t) => t.length >= 2);
  if (tokens.length === 0) return [];
  const byPaApr = new Map();
  for (const entry of itens) {
    const pa = String(entry?.principio_ativo || "").trim();
    const paNorm = normalizeCatalogText(entry?.principio_ativo_norm || pa);
    const apr = String(entry?.apresentacao || "").trim();
    const aprNorm = normalizeCatalogText(apr);
    const haystack = normWithUnits(`${paNorm} ${aprNorm}`);
    if (!tokens.every((t) => haystack.includes(t))) continue;
    const dedupKey = `${paNorm}|${aprNorm}`;
    if (!byPaApr.has(dedupKey)) {
      let cr = null;
      try {
        if (typeof classificarReceitaMedicamento === "function") {
          cr = classificarReceitaMedicamento(paNorm, 0, paramsBundle);
        }
      } catch {
        cr = null;
      }
      byPaApr.set(dedupKey, {
        principio_ativo: apr ? `${pa} ${apr}` : pa,
        principio_ativo_norm: paNorm,
        farmacia_popular_gratuito: true,
        rename_componentes: [],
        pmc_uf_brl: null,
        pmvg_0_brl: null,
        uf,
        classificacao_receita: cr,
        origem_fallback_pfpb: true,
      });
    }
  }
  return Array.from(byPaApr.values()).slice(0, 10);
}

const RENAME_COMPONENT_TITLES = Object.freeze({
  CBAF: "Componente Básico (UBS / Farmácia Municipal)",
  CESAF: "Componente Estratégico (Vigilância / referência)",
  CEAF: "Componente Especializado (Alto Custo / LME)",
});

function appendList(container, heading, items) {
  if (!Array.isArray(items) || items.length === 0) return;
  container.appendChild(el("p", { style: "margin:0.65rem 0 0.25rem;font-weight:700;" }, heading));
  const ul = el("ul", { class: "result-list" });
  for (const item of items) {
    let text = "";
    if (typeof item === "string") {
      text = item;
    } else if (item && typeof item === "object") {
      if (typeof item.descricao === "string" && item.prazo_quantidade != null) {
        const unitMap = {
          dias_corridos: "dias corridos",
          dias_uteis: "dias úteis",
          meses: "meses",
          horas: "horas",
        };
        const unitLabel = unitMap[item.unidade] || item.unidade || "";
        const dt = item.data_limite ? ` — até ${formatIsoToBrDate(item.data_limite)}` : "";
        text = `${item.descricao}: ${item.prazo_quantidade}${unitLabel ? ` ${unitLabel}` : ""}${dt}`;
      } else {
        text = item.nome || item.principio_ativo || item.descricao || item.titulo || JSON.stringify(item);
      }
    } else {
      text = String(item);
    }
    ul.appendChild(el("li", {}, text));
  }
  container.appendChild(ul);
}

const FIELD_DISPLAY_NAMES = Object.freeze({
  data_emissao_lme: "data de emissão do LME",
  data_inicio_vigencia: "início da vigência CEAF",
  possui_autorizacao_anvisa: "autorização/cadastro ANVISA",
  data_emissao_autorizacao_cannabis: "data de emissão da autorização Cannabis",
  data_referencia: "data de referência",
  derivado_cannabis_rdc660: "Derivado de Cannabis (RDC 660/2022)",
  valor_unidade_servico_brl: "valor da US do contrato",
  multiplo_reembolso: "múltiplo de reembolso",
  quantidade_us: "quantidade de US",
  valor_pago_brl: "valor pago",
  valor_procedimento_brl: "valor do procedimento",
  valor_coparticipacao_cobrado_brl: "coparticipação cobrada",
  faixa_atual_indice: "faixa atual",
  anos_no_plano_pre2004: "anos no plano pré-2004",
  meses_contribuicao_titular: "meses de contribuição do titular",
  dias_desde_comunicacao_empregador: "dias desde a comunicação do empregador",
  dias_inadimplencia_ultimos_12m: "dias de inadimplência nos últimos 12 meses",
  idade_filho_adotivo_anos: "idade do filho adotivo",
  idade_beneficiario: "idade do beneficiário",
  dias_desde_evento: "dias desde o parto ou adoção",
  horas_desde_contratacao: "horas desde a contratação",
  dias_desde_contratacao: "dias desde a contratação",
  dias_corridos_desde_protocolo: "dias corridos desde o protocolo",
  dias_aviso_previo_operadora: "dias de aviso prévio da operadora",
  dias_desde_descredenciamento: "dias desde o descredenciamento",
  etapa_oncologia: "etapa oncológica",
  dias_corridos_espera: "dias corridos de espera",
  data_solicitacao_ou_laudo: "data da solicitação ou laudo",
  rede_atendimento: "rede de atendimento",
  perfil_acompanhante: "perfil de acompanhante",
  tipo_servico: "tipo de serviço",
  perfil_solicitante: "perfil do solicitante",
  anos_desde_ultimo_registro: "anos desde o último registro",
  dias_corridos_desde_pedido: "dias corridos desde o pedido formal",
  houve_recusa_ou_cobranca_abusiva: "recusa ou cobrança abusiva",
  retencao_por_inadimplencia: "retenção por inadimplência",
  pcdt_slug: "protocolo PCDT",
  etapa_gestacao: "etapa da gestação",
  maternidade_vinculada_informada: "maternidade de referência informada",
  publico_raps: "público RAPS",
  modalidade_internacao: "modalidade de internação",
  horas_desde_internacao_involuntaria: "horas desde internação involuntária",
  tipo_modelo: "modelo de requerimento",
  tipo_demanda: "tipo de demanda",
  canal_pedido: "canal do pedido",
  data_solicitacao_fila: "data da solicitação na fila",
  data_protocolo_pedido_info: "data do protocolo LAI/OuvSUS",
  houve_prorrogacao_justificada: "prorrogação justificada",
  data_emissao: "data de emissão",
  dias_desde_emissao: "dias desde a emissão",
  valor_estimado_usd: "valor estimado em USD",
  data_ultima_doacao_sangue: "data da última doação",
  idade_anos: "idade em anos",
  doacoes_sangue_ultimos_12_meses: "doações nos últimos 12 meses",
  distancia_km: "distância em km",
  anos_no_plano_origem: "anos no plano de origem",
  codigo_ibge: "código IBGE",
  busca_nome: "parte do nome",
  tipo_receita: "tipo de receita",
  formato_receita: "formato da receita",
});

function isValidIsoCalendarDate(iso) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(iso ?? ""));
  if (!match) return false;
  const y = Number(match[1]);
  const m = Number(match[2]);
  const d = Number(match[3]);
  if (y < 1 || m < 1 || m > 12 || d < 1 || d > 31) return false;
  const check = new Date(0);
  check.setUTCFullYear(y, m - 1, d);
  check.setUTCHours(0, 0, 0, 0);
  return (
    check.getUTCFullYear() === y &&
    check.getUTCMonth() + 1 === m &&
    check.getUTCDate() === d
  );
}

function formatCitizenText(raw) {
  let msg = String(raw ?? "");
  msg = msg.replaceAll(
    "(consulte avaliar_carencias_e_portabilidade_ans)",
    "(use o botão abaixo para conferir portabilidade especial)",
  );
  msg = msg.replaceAll(
    "avaliar_carencias_e_portabilidade_ans",
    "a ferramenta Carências e Portabilidade ANS",
  );
  for (const [rawKey, humanLabel] of Object.entries(FIELD_DISPLAY_NAMES)) {
    const keyRe = new RegExp(`'${rawKey}'|\\b${rawKey}\\b`, "g");
    msg = msg.replace(keyRe, humanLabel);
  }
  msg = msg.replace(/\b(\d{4})-(\d{2})-(\d{2})\b/g, (iso) =>
    isValidIsoCalendarDate(iso) ? formatIsoToBrDate(iso) : iso,
  );
  msg = msg
    .replaceAll("'nenhuma_ambulatorial'", '"nenhuma / ambulatorial"')
    .replaceAll("'voluntaria'", '"voluntária"')
    .replaceAll("'involuntaria'", '"involuntária"')
    .replaceAll("'compulsoria'", '"compulsória"')
    .replaceAll("'lai_esic'", '"LAI / e-SIC / Fala.BR"')
    .replaceAll("'ouvsus_136'", '"OuvSUS 136"')
    .replace(/\bmodal\s+aereo\b/gi, (m) => (m[0] === "M" ? "Modal aéreo" : "modal aéreo"))
    .replaceAll("=False", "=não")
    .replaceAll("=True", "=sim");
  return msg;
}

function formatUserError(err) {
  const msg = err instanceof Error ? err.message : String(err ?? "");
  if (
    /\.json\.gz\b/i.test(msg) ||
    /\bsha-?256\b/i.test(msg) ||
    /integridade/i.test(msg) ||
    /tamanho inválido/i.test(msg) ||
    /manifesto/i.test(msg)
  ) {
    return "Não foi possível validar ou carregar os dados locais deste catálogo agora. Tente novamente mais tarde ou consulte os portais oficiais em gov.br.";
  }
  return formatCitizenText(msg);
}

function renderError(container, err) {
  clearAndShow(container, "alert");
  container.appendChild(el("p", { class: "result-title" }, "Não foi possível concluir a consulta"));
  container.appendChild(el("p", {}, formatUserError(err)));
}

const ENUM_LABELS = Object.freeze({
  classe_regulatoria: {
    lista_c3: "Lista C3 (talidomida / lenalidomida)",
    lista_a: "Lista A — Notificação amarela",
    lista_b2: "Lista B2 — Notificação azul (anorexígenos)",
    lista_b1: "Lista B1 — Notificação azul",
    lista_c2: "Lista C2 — Retinoides (notificação especial)",
    lista_c5: "Lista C5 — Anabolizantes (2 vias, guarda 5 anos)",
    lista_c1: "Lista C1 — Controle especial (2 vias)",
    retencao_glp1: "Agonista GLP-1 (retenção de receita)",
    antimicrobiano: "Antimicrobiano (retenção de receita)",
    isento_ou_simples:
      "Não listado em controlados/antimicrobianos/GLP-1 (receita simples ou verificar bula)",
  },
  status_lai: {
    nao_aplicavel: "Não iniciado",
    no_prazo: "No prazo",
    vencido: "Vencido",
  },
  status_ouvsus: {
    nao_aplicavel: "Não iniciado",
    no_prazo: "No prazo",
    vencido: "Vencido",
  },
  modalidade_internacao: {
    nenhuma_ambulatorial: "Nenhuma / ambulatorial",
    voluntaria: "Voluntária",
    involuntaria: "Involuntária (72h ao MP)",
    compulsoria: "Compulsória (judicial)",
  },
  status_autorizacao_cannabis: {
    nao_aplicavel: "Não aplicável",
    vigente: "Vigente",
    expirada: "Expirada",
    sem_data_emissao: "Data de emissão não informada",
    ausente: "Ausente",
  },
  enquadramento_etaria_administrativo: {
    menor_idade_administrativa: "Abaixo da idade mínima administrativa",
    acima_idade_maxima_administrativa: "Acima da idade máxima administrativa",
    primeira_doacao_acima_limite_etaria: "Primeira doação acima do limite etário",
    elegivel_etariamente: "Dentro da faixa etária administrativa",
  },
  enquadramento_etaria_cadastro: {
    permanencia_ativa: "Em faixa de permanência ativa",
    elegivel_cadastro: "Elegível para novo cadastro",
    fora_faixa_etaria_cadastro: "Fora da faixa etária de cadastro",
  },
  componente_rename: {
    cbaf: "Componente Básico (CBAF — UBS / Farmácia Municipal)",
    cesaf: "Componente Estratégico (CESAF)",
    ceaf: "Componente Especializado (CEAF / Alto Custo)",
    ceaf_1a: "Componente Especializado — Grupo 1A (CEAF)",
    ceaf_1b: "Componente Especializado — Grupo 1B (CEAF)",
    ceaf_2: "Componente Especializado — Grupo 2 (CEAF)",
    ceaf_3: "Componente Especializado — Grupo 3 (CEAF / Atenção Básica)",
    oncologia_cacon_unacon: "Assistência Oncológica (CACON / UNACON)",
    hospitalar_aih: "Assistência Hospitalar (AIH)",
    nao_incorporado_conitec: "Não incorporado na RENAME / CONITEC",
  },
  cnes_categoria: {
    ubs: "UBS / Posto de Saúde",
    upa: "UPA 24h / Pronto Atendimento",
    caps: "CAPS (Saúde Mental)",
    ceo: "CEO (Especialidades Odontológicas)",
    farmacia_sus: "Farmácia Pública SUS",
    policlinica: "Policlínica",
    hospital: "Hospital",
    pronto_socorro: "Pronto-Socorro",
    unidade_mista: "Unidade Mista",
    hemocentro: "Hemocentro / Hemoterapia",
    clinica_especializada: "Clínica especializada",
    servico_habilitado: "Serviço habilitado",
  },
  cnes_habilitacao: {
    cacon_unacon: "CACON/UNACON (Oncologia)",
    cer: "CER II–IV / Oficina Ortopédica (2208–2211)",
    hemocentro: "Hemocentro / Hemorrede",
    crie: "CRIE (Imunobiológicos Especiais)",
  },
  conitec_tipo: {
    pcdt: "PCDT",
    ddt: "DDT",
    protocolo_uso: "Protocolo de uso",
    diretriz: "Diretriz",
    recomendacao_tecnologia: "Recomendação de tecnologia",
  },
  conitec_status: {
    vigente: "Vigente",
    incorporado: "Incorporado",
    nao_incorporado: "Não incorporado",
    em_analise: "Em análise / consulta pública",
    excluido: "Excluído",
  },
  base_calculo_economia: {
    teto_cmed_pmc: "Teto CMED (PMC)",
    preco_pago: "Preço pago informado",
    misto: "Mista (preço pago e teto CMED)",
    indisponivel: "Indisponível neste ambiente",
  },
  tipo_solicitacao_pcdt: {
    abertura: "Abertura",
    renovacao: "Renovação",
  },
  pfpb_indicacao: {
    hipertensao: "Hipertensão arterial",
    diabetes: "Diabetes mellitus",
    diabetes_dcv: "Diabetes + doença cardiovascular",
    asma: "Asma",
    rinite: "Rinite",
    osteoporose: "Osteoporose",
    anticoncepcao: "Anticoncepção",
    parkinson: "Doença de Parkinson",
    glaucoma: "Glaucoma",
    dislipidemia: "Dislipidemia",
    incontinencia_fraldas: "Fralda geriátrica",
    dignidade_menstrual: "Dignidade Menstrual",
  },
  grupo_ceaf: {
    grupo_1a: "Grupo 1A",
    grupo_1b: "Grupo 1B",
    grupo_2: "Grupo 2",
    grupo_3: "Grupo 3",
    nao_informado: "não informado",
  },
  unidade_prazo: {
    dias_corridos: "dias corridos",
    dias_uteis: "dias úteis",
    horas: "horas",
    meses: "meses",
    anos: "anos",
  },
  vacinas_grupo: {
    crianca: "Criança",
    adolescente: "Adolescente",
    adulto: "Adulto",
    idoso: "Idoso 60+",
    gestante: "Gestante",
    povos_indigenas: "Povos indígenas",
  },
});

function formatEnumLabel(group, value) {
  const key = String(value ?? "").trim();
  if (!key) return "-";
  const table = ENUM_LABELS[group];
  if (table && Object.hasOwn(table, key)) {
    return table[key];
  }
  return key.replaceAll("_", " ");
}

function appendConsolidatedResultFooter(container, notes) {
  const seen = new Set();
  const clean = [];
  for (const raw of notes) {
    if (typeof raw !== "string") continue;
    const text = raw.trim();
    if (!text || seen.has(text)) continue;
    seen.add(text);
    clean.push(text);
  }
  if (clean.length === 0) return;
  const box = el("div", { class: "result-footer-notes", role: "note" });
  for (const line of clean) {
    box.appendChild(el("p", {}, line));
  }
  container.appendChild(box);
}

function parseBrDecimal(raw) {
  if (raw === null || raw === undefined) return "";
  if (typeof raw !== "string" && typeof raw !== "number") {
    throw new Error("Número decimal inválido.");
  }
  if (typeof raw === "number" && !Number.isFinite(raw)) {
    throw new Error("Número decimal inválido.");
  }
  const rawStr = String(raw);
  if (/[\u0000-\u001f\u007f-\u009f\ufeff]/.test(rawStr)) {
    throw new Error("Número decimal não pode conter caracteres de controle.");
  }
  const s = rawStr.trim();
  if (!s) return "";
  if (s.includes(",")) {
    // Formato BR: aceita milhares estritos (1.234,56 / 1.000.000,00) ou sem pontos (1234,56).
    if (/^-?(?:[1-9]\d{0,2}(?:\.\d{3})+|\d+),\d+$/.test(s)) {
      return s.replaceAll(".", "").replace(",", ".");
    }
    throw new Error(
      `Número decimal inválido: '${s}'. Use formato BR (ex.: 1.234,56 ou 1234,56 ou 1234.56).`,
    );
  }
  // Sem vírgula: aceita inteiro ASCII (1234) ou decimal ASCII com ponto único (1234.56).
  if (/^-?\d+(?:\.\d+)?$/.test(s)) {
    return s;
  }
  throw new Error(
    `Número decimal inválido: '${s}'. Use formato BR (ex.: 1.234,56 ou 1234,56 ou 1234.56).`,
  );
}

function populateUfSelects() {
  for (const id of ["med-uf", "cmed-uf", "cnes-uf", "pfpb-uf", "cesta-uf"]) {
    const sel = document.getElementById(id);
    if (!sel) continue;
    sel.innerHTML = "";
    for (const uf of UFS) {
      const opt = el("option", { value: uf }, uf);
      if (uf === "SP") {
        opt.defaultSelected = true;
        opt.selected = true;
      }
      sel.appendChild(opt);
    }
  }
  for (const optionalUfId of ["op-ans-uf", "raps-uf"]) {
    const ufSel = document.getElementById(optionalUfId);
    if (!ufSel) continue;
    ufSel.innerHTML = "";
    const allOpt = el("option", { value: "" }, "Todas as UFs");
    allOpt.defaultSelected = true;
    allOpt.selected = true;
    ufSel.appendChild(allOpt);
    for (const uf of UFS) {
      ufSel.appendChild(el("option", { value: uf }, uf));
    }
  }
}

const SESSION_FIELD_LINKS = Object.freeze({
  uf: {
    type: "uf",
    label: "UF",
    controls: ["med-uf", "cmed-uf", "cnes-uf", "pfpb-uf", "cesta-uf", "op-ans-uf", "raps-uf"],
  },
  idade: {
    type: "int",
    label: "Idade",
    controls: ["pfpb-idade", "ans-idade", "doacao-idade"],
  },
  renda_familiar: {
    type: "money",
    label: "Renda familiar",
    controls: ["pfpb-renda"],
  },
  membros_familia: {
    type: "int",
    label: "Membros",
    controls: ["pfpb-membros"],
  },
  tipo_plano: {
    type: "enum",
    label: "Tipo de plano",
    controls: ["ans-tipo", "ans-inad-contrato"],
  },
});

const SESSION_TIPO_PLANO_SET = new Set([
  "individual_familiar",
  "coletivo_empresarial",
  "coletivo_adesao",
]);

const SESSION_TIPO_PLANO_LABELS = Object.freeze({
  individual_familiar: "Individual / familiar",
  coletivo_empresarial: "Coletivo empresarial",
  coletivo_adesao: "Coletivo por adesão",
});

const SESSION_CONTROL_IDS = Object.freeze(
  Object.values(SESSION_FIELD_LINKS).flatMap((spec) => spec.controls),
);

const sessionMemoryStorage = createMemoryStorageAdapter();
const sessionStore = createSharedStateStore({
  storageKey: "saude_br_session_v1",
  fieldLinks: SESSION_FIELD_LINKS,
  storage: sessionMemoryStorage,
  piiOptions: {
    allowedKeys: ALLOWED_NON_PII_KEYS,
    extraForbiddenKeys: ["cro", "coren", "nome_paciente"],
  },
});

const UF_SET = new Set(UFS);
const SESSION_MAX_RENDA_FAMILIAR = 10000000;

let isApplyingSessionPrefill = false;

function normalizeSessionControlValue(key, rawValue) {
  const rawStr = String(rawValue ?? "").trim();
  if (rawStr === "") return null;
  let normalized = null;
  if (key === "uf") {
    const cleanUf = rawStr.toUpperCase();
    if (!UF_SET.has(cleanUf)) return null;
    normalized = cleanUf;
  } else if (key === "idade") {
    if (!/^\d+$/.test(rawStr)) return null;
    const n = Number.parseInt(rawStr, 10);
    if (!Number.isSafeInteger(n) || n < 0 || n > 120) return null;
    normalized = String(n);
  } else if (key === "membros_familia") {
    if (!/^\d+$/.test(rawStr)) return null;
    const n = Number.parseInt(rawStr, 10);
    if (!Number.isSafeInteger(n) || n < 1 || n > 30) return null;
    normalized = String(n);
  } else if (key === "renda_familiar") {
    try {
      const parsed = parseBrDecimal(rawStr);
      if (!parsed) return null;
      const num = Number(parsed);
      if (!Number.isFinite(num) || num < 0 || num > SESSION_MAX_RENDA_FAMILIAR) return null;
      normalized = parsed;
    } catch {
      return null;
    }
  } else if (key === "tipo_plano") {
    if (!SESSION_TIPO_PLANO_SET.has(rawStr)) return null;
    normalized = rawStr;
  } else {
    return null;
  }
  try {
    assertZeroPii({ [key]: normalized }, "sessao");
  } catch {
    return null;
  }
  return normalized;
}

function deleteSessionKey(key) {
  if (!key) return;
  const profile = sessionStore.load();
  if (!Object.hasOwn(profile, key)) return;
  delete profile[key];
  sessionStore.save(profile);
}

function formatSessionChipDisplay(chip) {
  if (chip.key === "tipo_plano") {
    return SESSION_TIPO_PLANO_LABELS[chip.value] || chip.display;
  }
  return chip.display;
}

function renderSessionSyncBar() {
  const bar = document.getElementById("session-sync-bar");
  const titleEl = document.getElementById("session-sync-title");
  const chipsEl = document.getElementById("session-sync-chips");
  const chk = document.getElementById("chk-session-sync");
  if (!bar) return;
  if (!navState.activeTool) {
    bar.hidden = true;
    return;
  }
  const syncEnabled = sessionStore.isSyncEnabled();
  const chips = sessionStore.getSummaryChips();
  bar.hidden = false;
  bar.classList.toggle("is-empty", chips.length === 0);
  bar.classList.toggle("is-paused", !syncEnabled);
  if (titleEl) {
    titleEl.textContent = syncEnabled
      ? "Só nesta aba (descartado ao recarregar):"
      : "Dados só nesta aba (pausado):";
  }
  if (chk) chk.checked = syncEnabled;
  if (chipsEl) {
    chipsEl.textContent = "";
    for (const chip of chips) {
      const suffix = syncEnabled ? "" : " (pausado)";
      chipsEl.appendChild(
        el(
          "span",
          { class: "session-sync-chip" },
          `${chip.label}: ${formatSessionChipDisplay(chip)}${suffix}`,
        ),
      );
    }
  }
}

function applySessionPrefillForPanel(panelEl) {
  if (!panelEl || !sessionStore.isSyncEnabled()) return;
  const controlIds = SESSION_CONTROL_IDS.filter((id) => {
    const ctrl = document.getElementById(id);
    return Boolean(ctrl && panelEl.contains(ctrl));
  });
  if (controlIds.length === 0) return;
  const updates = sessionStore.computePanelPrefill(controlIds);
  if (updates.length === 0) return;
  isApplyingSessionPrefill = true;
  try {
    for (const upd of updates) {
      const ctrl = document.getElementById(upd.controlId);
      if (!ctrl) continue;
      const strVal = String(upd.value);
      if (ctrl.tagName === "SELECT") {
        const hasOpt = Array.from(ctrl.options || []).some((opt) => opt.value === strVal);
        if (hasOpt && ctrl.value !== strVal) ctrl.value = strVal;
      } else if (ctrl.type === "number") {
        const num = Number(strVal);
        if (ctrl.min !== "" && Number.isFinite(num) && num < Number(ctrl.min)) continue;
        if (ctrl.max !== "" && Number.isFinite(num) && num > Number(ctrl.max)) continue;
        if (ctrl.value !== strVal) ctrl.value = strVal;
      } else if (ctrl.value !== strVal) {
        ctrl.value = strVal;
      }
    }
  } finally {
    isApplyingSessionPrefill = false;
  }
}

function resetSessionLinkedControls() {
  isApplyingSessionPrefill = true;
  try {
    for (const spec of Object.values(SESSION_FIELD_LINKS)) {
      for (const id of spec.controls) {
        const ctrl = document.getElementById(id);
        if (!ctrl) continue;
        if (ctrl.tagName === "SELECT") {
          const opts = Array.from(ctrl.options || []);
          const defOpt = opts.find((opt) => opt.defaultSelected) || opts[0];
          if (defOpt) ctrl.value = defOpt.value;
        } else if (ctrl.type === "checkbox" || ctrl.type === "radio") {
          ctrl.checked = Boolean(ctrl.defaultChecked);
        } else {
          ctrl.value = ctrl.defaultValue || "";
        }
      }
    }
  } finally {
    isApplyingSessionPrefill = false;
  }
}

function resetAllPanelsForNewSession() {
  pendingHandoff = null;
  isApplyingSessionPrefill = true;
  try {
    for (const form of document.querySelectorAll("section.panel form")) {
      form.reset?.();
    }
    resetSessionLinkedControls();
    for (const ctrl of document.querySelectorAll('section.panel [data-no-persist="true"]')) {
      if (ctrl.tagName === "SELECT") {
        const opts = Array.from(ctrl.options || []);
        const defOpt = opts.find((opt) => opt.defaultSelected) || opts[0];
        if (defOpt) ctrl.value = defOpt.value;
      } else if (ctrl.type === "checkbox" || ctrl.type === "radio") {
        ctrl.checked = Boolean(ctrl.defaultChecked);
      } else {
        ctrl.value = "";
      }
    }
    for (const box of document.querySelectorAll("section.panel .result-box")) {
      box.hidden = true;
      box.textContent = "";
    }
    for (const emptyEl of document.querySelectorAll("section.panel .result-empty")) {
      emptyEl.hidden = false;
    }
    for (const hook of navState.resetHooks.values()) {
      hook?.();
    }
    for (const reactive of navState.reactiveTools.values()) {
      reactive?.cancel?.();
    }
  } finally {
    isApplyingSessionPrefill = false;
  }
}

function flashNewSessionButton(btnEl) {
  if (!btnEl) return;
  const longSpan = btnEl.querySelector?.(".sync-btn-long");
  const shortSpan = btnEl.querySelector?.(".sync-btn-short");
  if (longSpan || shortSpan) {
    const prevLong = btnEl.dataset.defaultLong || longSpan?.textContent || "";
    const prevShort = btnEl.dataset.defaultShort || shortSpan?.textContent || "";
    btnEl.dataset.defaultLong = prevLong;
    btnEl.dataset.defaultShort = prevShort;
    if (longSpan) longSpan.textContent = "Sessão limpa!";
    if (shortSpan) shortSpan.textContent = "Limpo!";
    window.clearTimeout(Number(btnEl.dataset.flashTimer || 0));
    btnEl.dataset.flashTimer = String(
      window.setTimeout(() => {
        if (longSpan) longSpan.textContent = prevLong;
        if (shortSpan) shortSpan.textContent = prevShort;
      }, 2000),
    );
    return;
  }
  const prev = btnEl.dataset.defaultLabel || btnEl.textContent;
  btnEl.dataset.defaultLabel = prev;
  btnEl.textContent = "Sessão limpa!";
  window.clearTimeout(Number(btnEl.dataset.flashTimer || 0));
  btnEl.dataset.flashTimer = String(
    window.setTimeout(() => {
      btnEl.textContent = prev;
    }, 2000),
  );
}

function announceSessionFeedback(msg) {
  const feedbackEl = document.getElementById("session-sync-feedback");
  if (!feedbackEl) return;
  feedbackEl.textContent = "";
  window.setTimeout(() => {
    feedbackEl.textContent = msg;
  }, 15);
}

function setupSessionSyncBindings() {
  const chk = document.getElementById("chk-session-sync");
  const clearBtn = document.getElementById("btn-new-session");

  chk?.addEventListener("change", () => {
    sessionStore.setSyncEnabled(Boolean(chk.checked));
    if (sessionStore.isSyncEnabled() && navState.activeTool) {
      applySessionPrefillForPanel(document.getElementById(`panel-${navState.activeTool}`));
    }
    renderSessionSyncBar();
    announceSessionFeedback(
      sessionStore.isSyncEnabled()
        ? "Reaproveitamento de dados anônimos reativado nesta aba."
        : "Reaproveitamento pausado nesta aba.",
    );
  });

  clearBtn?.addEventListener("click", () => {
    sessionStore.clear();
    resetAllPanelsForNewSession();
    navState.jumpIndicator?.disconnect?.();
    navState.jumpIndicator?.clear?.();
    renderSessionSyncBar();
    flashNewSessionButton(clearBtn);
    announceSessionFeedback(
      "Atendimento reiniciado: campos, resultados e dados da sessão foram limpos.",
    );
  });

  document.addEventListener(
    "input",
    (ev) => {
      if (isApplyingSessionPrefill) return;
      const target = ev.target;
      if (!(target instanceof Element) || !target.id) return;
      if (sessionStore.findKeyForControl(target.id)) {
        sessionStore.markEdited(target.id);
      }
    },
    true,
  );

  document.addEventListener(
    "change",
    (ev) => {
      if (isApplyingSessionPrefill) return;
      const target = ev.target;
      if (!(target instanceof Element) || !target.id) return;
      const key = sessionStore.findKeyForControl(target.id);
      if (!key) return;
      sessionStore.markEdited(target.id);
      if (!sessionStore.isSyncEnabled()) return;
      const v = target.validity;
      if (v?.badInput || v?.rangeOverflow || v?.rangeUnderflow || v?.stepMismatch) return;
      const rawVal = target.type === "checkbox" ? Boolean(target.checked) : target.value;
      if (typeof rawVal === "string" && rawVal.trim() === "") {
        deleteSessionKey(key);
        renderSessionSyncBar();
        return;
      }
      const normalized = normalizeSessionControlValue(key, rawVal);
      if (normalized === null) return;
      sessionStore.capture(target.id, normalized);
      renderSessionSyncBar();
    },
    true,
  );
}

const navState = {
  activeTool: null,
  activeCategory: "all",
  activeTriageGroup: null,
  reportCtrl: null,
  activeFormByPanel: new Map(),
  routeSeq: 0,
  toolbarAnchor: null,
  jumpIndicator: null,
  suppressJumpUpdate: false,
  reactiveTools: new Map(),
  resetHooks: new Map(),
  handoffHandlers: new Map(),
  dateDaysSyncBySlug: new Map(),
};

function getCompetenciaLabel() {
  const bundle = runtime.paramsBundle;
  const def = bundle?.default_competencia;
  if (typeof def === "string" && def.trim()) return def.trim();
  const versions =
    bundle?.parametros && typeof bundle.parametros === "object"
      ? Object.keys(bundle.parametros).sort()
      : [];
  return versions.length > 0 ? versions[versions.length - 1] : "";
}

function getActiveToolMeta() {
  return navState.activeTool ? TOOL_MAP[navState.activeTool] || null : null;
}

function isOnStaticSubpage() {
  const path = window.location.pathname;
  const rootPath = ROOT_URL.pathname;
  return path !== rootPath && path !== `${rootPath}index.html`;
}

function deactivateAllReactiveTools() {
  for (const ctrl of navState.reactiveTools.values()) {
    ctrl?.deactivate?.();
  }
}

function showHub({ updateHash = true, scrollTop = true } = {}) {
  navState.routeSeq += 1;
  pendingHandoff = null;
  if (updateHash && isOnStaticSubpage()) {
    window.location.assign(ROOT_URL.toString());
    return;
  }
  deactivateAllReactiveTools();
  navState.activeTool = null;
  document.body.dataset.activeModule = "";
  document.body.classList.remove("is-tool-mode");
  const hubView = document.getElementById("hub-view");
  const activeBar = document.getElementById("active-calc-bar");
  const reportToolbar = document.getElementById("active-report-toolbar");
  if (hubView) hubView.hidden = false;
  if (activeBar) activeBar.hidden = true;
  if (reportToolbar) {
    restoreReportToolbar(reportToolbar, navState.toolbarAnchor);
    reportToolbar.hidden = true;
  }
  for (const id of MODULE_IDS) {
    const panel = document.getElementById(`panel-${id}`);
    if (panel) panel.hidden = true;
  }
  navState.reportCtrl?.clearDossier();
  navState.jumpIndicator?.disconnect?.();
  navState.jumpIndicator?.clear();
  renderSessionSyncBar();
  document.title = DEFAULT_PAGE_TITLE;
  if (updateHash && window.location.hash) {
    window.history.replaceState(null, "", window.location.pathname);
  }
  if (scrollTop) {
    window.scrollTo?.({ top: 0, behavior: "smooth" });
    document.getElementById("hub-search")?.focus?.({ preventScroll: true });
  }
}

function openTool(
  moduleId,
  {
    updateHash = true,
    scrollTop = true,
    hash = "",
    preserveRouteSeq = false,
    skipPrefill = false,
    runInitial = true,
  } = {},
) {
  if (!preserveRouteSeq) {
    navState.routeSeq += 1;
  }
  if (!MODULE_IDS.includes(moduleId)) {
    showHub({ updateHash: false, scrollTop });
    return false;
  }
  const initialTool = document.body.dataset.initialTool || "";
  if (isOnStaticSubpage() && moduleId !== initialTool) {
    pendingHandoff = null;
    const rawHash = typeof hash === "string" ? hash.trim() : "";
    const suffix = rawHash ? (rawHash.startsWith("#") ? rawHash : `#${rawHash}`) : "";
    window.location.assign(`${rootAssetUrl(`${moduleId}/`)}${suffix}`);
    return true;
  }
  deactivateAllReactiveTools();
  const meta = TOOL_MAP[moduleId];
  navState.activeTool = moduleId;
  document.body.dataset.activeModule = moduleId;
  document.body.classList.add("is-tool-mode");

  const hubView = document.getElementById("hub-view");
  const activeBar = document.getElementById("active-calc-bar");
  const reportToolbar = document.getElementById("active-report-toolbar");
  const crumb = document.getElementById("active-calc-breadcrumb");
  const quickSel = document.getElementById("quick-calc-select");

  if (hubView) hubView.hidden = true;
  if (activeBar) activeBar.hidden = false;
  if (crumb && meta) {
    crumb.textContent = `${meta.categoryLabel} › ${meta.shortTitle}`;
  }
  if (quickSel) quickSel.value = moduleId;
  if (meta) {
    document.title = `${meta.title} — saude-br`;
  }

  let activePanel = null;
  for (const id of MODULE_IDS) {
    const panel = document.getElementById(`panel-${id}`);
    if (panel) {
      const isTarget = id === moduleId;
      panel.hidden = !isTarget;
      if (isTarget) activePanel = panel;
    }
  }

  if (reportToolbar) {
    mountResultSheet(activePanel, {
      toolbarEl: reportToolbar,
      toolbarAnchor: navState.toolbarAnchor,
    });
    reportToolbar.hidden = false;
    navState.reportCtrl?.renderToolbar();
  }
  if (!skipPrefill) {
    applySessionPrefillForPanel(activePanel);
  }
  const handoff = consumePendingHandoff(moduleId);
  let effectiveRunInitial = runInitial;
  let autoRunReason = "";
  let forceAutoRun = false;
  if (handoff) {
    const handler = navState.handoffHandlers.get(moduleId);
    if (handler) {
      const outcome = handler(handoff);
      if (outcome?.skipInitialRun) effectiveRunInitial = false;
      if (typeof outcome?.autoRunReason === "string" && outcome.autoRunReason) {
        autoRunReason = outcome.autoRunReason;
        forceAutoRun = Boolean(outcome.forceRun);
      }
    }
  }
  renderSessionSyncBar();
  navState.jumpIndicator?.clear();
  navState.jumpIndicator?.observePanel?.(activePanel);
  navState.suppressJumpUpdate = true;
  try {
    const reactiveCtrl = navState.reactiveTools.get(moduleId);
    reactiveCtrl?.activate?.({ runInitial: effectiveRunInitial });
    if (autoRunReason) {
      reactiveCtrl?.runNow?.(autoRunReason, { force: forceAutoRun });
    }
  } finally {
    navState.suppressJumpUpdate = false;
  }

  if (updateHash) {
    const nextUrl = `${window.location.pathname}#${moduleId}`;
    if (`${window.location.pathname}${window.location.hash}` !== nextUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  }
  void ensureManifestsForTool(moduleId);
  if (scrollTop) {
    window.scrollTo?.({ top: 0, behavior: "smooth" });
    const heading = activePanel?.querySelector("h2");
    if (heading) {
      heading.setAttribute("tabindex", "-1");
      heading.focus({ preventScroll: true });
    }
  }
  return false;
}

function initEcoUiPrefs() {
  initEcoPrefs({
    cycle: "tri",
    legacyThemeKey: "ecobr-theme",
    themeButton: document.getElementById("btn-theme-toggle"),
    fontDecBtn: document.getElementById("btn-font-dec"),
    fontResetBtn: document.getElementById("btn-font-reset"),
    fontIncBtn: document.getElementById("btn-font-inc"),
  });
}

function setupHubFiltering() {
  const searchInput = document.getElementById("hub-search");
  const clearBtn = document.getElementById("btn-clear-search");
  const emptyClearBtn = document.getElementById("btn-hub-clear-search");
  const activeFilterEl = document.getElementById("hub-active-filter");
  const activeFilterTextEl = document.getElementById("hub-active-filter-text");
  const activeFilterCrisisEl = document.getElementById("hub-active-filter-crisis");
  const clearFilterBtn = document.getElementById("btn-hub-clear-filter");
  const emptyEl = document.getElementById("hub-empty");
  const countEl = document.getElementById("hub-search-count");
  const filterChips = Array.from(document.querySelectorAll(".hub-filter-chip"));
  const triageBtns = Array.from(document.querySelectorAll(".triage-btn"));
  const cards = Array.from(document.querySelectorAll(".hub-card[data-tool]"));
  const groups = Array.from(document.querySelectorAll(".hub-group[data-category]"));
  const totalTools = cards.length;

  const toolSearchHaystack = new Map();
  const toolTriageGroups = new Map();
  for (const tool of TOOLS_CATALOG) {
    toolSearchHaystack.set(
      tool.slug,
      normalizeSearchText(`${tool.title} ${tool.shortTitle} ${tool.kicker} ${tool.categoryLabel} ${tool.description} ${tool.keywords.join(" ")}`),
    );
    toolTriageGroups.set(tool.slug, new Set(Array.isArray(tool.triageGroups) ? tool.triageGroups : []));
  }
  const triageMetaMap = new Map(TRIAGE_OPTIONS.map((opt) => [opt.id, opt]));
  const categoryMetaMap = new Map(TOOL_CATEGORIES.map((cat) => [cat.id, cat]));

  const syncActiveFilterBar = (visibleCount) => {
    if (!activeFilterEl) return;
    const activeTriage = navState.activeTriageGroup
      ? triageMetaMap.get(navState.activeTriageGroup) || null
      : null;
    const activeCat =
      !activeTriage && navState.activeCategory !== "all"
        ? categoryMetaMap.get(navState.activeCategory) || null
        : null;

    if (!activeTriage && !activeCat) {
      activeFilterEl.hidden = true;
      if (activeFilterTextEl) activeFilterTextEl.textContent = "";
      if (activeFilterCrisisEl) {
        activeFilterCrisisEl.hidden = true;
        activeFilterCrisisEl.textContent = "";
      }
      return;
    }

    activeFilterEl.hidden = false;
    if (activeFilterTextEl) {
      activeFilterTextEl.textContent = activeTriage
        ? `Situação ativa: ${activeTriage.title} · Exibindo ${visibleCount} de ${totalTools}`
        : `Categoria ativa: ${activeCat.label} · Exibindo ${visibleCount} de ${totalTools}`;
    }

    if (activeFilterCrisisEl) {
      activeFilterCrisisEl.textContent = "";
      if (activeTriage?.id === "apoio-emocional-emergencia") {
        activeFilterCrisisEl.hidden = false;
        activeFilterCrisisEl.appendChild(
          document.createTextNode("Apoio imediato gratuito e sigiloso 24h: "),
        );
        const cvvLink = document.createElement("a");
        cvvLink.href = "tel:188";
        cvvLink.textContent = "CVV 188";
        activeFilterCrisisEl.appendChild(cvvLink);
        activeFilterCrisisEl.appendChild(document.createTextNode(" · Emergência médica: "));
        const samuLink = document.createElement("a");
        samuLink.href = "tel:192";
        samuLink.textContent = "SAMU 192";
        activeFilterCrisisEl.appendChild(samuLink);
        activeFilterCrisisEl.appendChild(document.createTextNode(" · "));
        const bombLink = document.createElement("a");
        bombLink.href = "tel:193";
        bombLink.textContent = "Bombeiros 193";
        activeFilterCrisisEl.appendChild(bombLink);
        activeFilterCrisisEl.appendChild(document.createTextNode("."));
      } else {
        activeFilterCrisisEl.hidden = true;
      }
    }
  };

  const syncChipState = () => {
    for (const chip of filterChips) {
      const cat = chip.getAttribute("data-filter-category") || "all";
      const active = navState.activeTriageGroup === null && cat === navState.activeCategory;
      chip.classList.toggle("is-active", active);
      chip.setAttribute("aria-pressed", active ? "true" : "false");
    }
    for (const btn of triageBtns) {
      const grp = btn.getAttribute("data-triage-group") || "";
      const active = Boolean(grp) && grp === navState.activeTriageGroup;
      btn.classList.toggle("is-active", active);
      btn.setAttribute("aria-pressed", active ? "true" : "false");
    }
  };

  const applyFilters = () => {
    const queryNorm = normalizeSearchText(searchInput?.value || "");
    const tokens = queryNorm ? queryNorm.split(" ").filter(Boolean) : [];
    let visibleCount = 0;

    for (const card of cards) {
      const slug = card.getAttribute("data-tool") || "";
      const cat = card.getAttribute("data-category") || "";
      const matchesCat = navState.activeCategory === "all" || cat === navState.activeCategory;
      const matchesTriage =
        navState.activeTriageGroup === null ||
        Boolean(toolTriageGroups.get(slug)?.has(navState.activeTriageGroup));
      const hay = toolSearchHaystack.get(slug) || "";
      const matchesQuery = tokens.every((tok) => hay.includes(tok));
      const show = matchesCat && matchesTriage && matchesQuery;
      card.hidden = !show;
      if (show) visibleCount += 1;
    }

    for (const group of groups) {
      const hasVisibleCard = Boolean(group.querySelector(".hub-card:not([hidden])"));
      group.hidden = !hasVisibleCard;
    }

    if (countEl) {
      countEl.textContent = `Exibindo ${visibleCount} de ${totalTools} ferramentas`;
    }
    if (emptyEl) {
      emptyEl.hidden = visibleCount > 0;
    }
    syncActiveFilterBar(visibleCount);
    syncChipState();
  };

  const resetAllFilters = () => {
    navState.activeCategory = "all";
    navState.activeTriageGroup = null;
    if (searchInput) searchInput.value = "";
    shortcuts.syncClear();
    applyFilters();
  };

  const shortcuts = bindHubSearchShortcuts(searchInput, {
    clearBtn,
    onClear: () => applyFilters(),
  });

  searchInput?.addEventListener("input", applyFilters);
  emptyClearBtn?.addEventListener("click", resetAllFilters);
  clearFilterBtn?.addEventListener("click", resetAllFilters);

  for (const chip of filterChips) {
    chip.addEventListener("click", () => {
      navState.activeTriageGroup = null;
      navState.activeCategory = chip.getAttribute("data-filter-category") || "all";
      applyFilters();
    });
  }

  for (const btn of triageBtns) {
    btn.addEventListener("click", () => {
      const grp = btn.getAttribute("data-triage-group") || "";
      if (!grp || navState.activeTriageGroup === grp) {
        navState.activeTriageGroup = null;
        navState.activeCategory = "all";
        applyFilters();
        return;
      }
      navState.activeTriageGroup = grp;
      navState.activeCategory = "all";
      if (searchInput) searchInput.value = "";
      shortcuts.syncClear();
      applyFilters();
      activeFilterEl?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    });
  }

  applyFilters();
}

function setupNavigationBindings() {
  const cmdBtn = document.getElementById("btn-cmd-palette");
  if (cmdBtn) {
    const label = formatShortcutLabel();
    const longSpan = cmdBtn.querySelector(".cmd-label-long");
    if (longSpan) {
      longSpan.textContent = ` (${label})`;
    } else {
      cmdBtn.textContent = `Buscar (${label})`;
    }
    cmdBtn.title = `Busca rápida (${label})`;
    cmdBtn.setAttribute("aria-label", `Buscar ferramenta (${label})`);
  }

  createCommandPalette({
    items: TOOLS_CATALOG.map((tool) => ({
      id: tool.slug,
      title: tool.title,
      category: tool.categoryLabel,
      keywords: tool.keywords,
    })),
    placeholder: "Buscar ferramenta, medicamento, plano ANS ou direito…",
    emptyMessage: "Nenhuma ferramenta encontrada.",
    triggerEl: cmdBtn,
    onSelect: (item) => {
      if (item?.id) openTool(item.id);
    },
  });

  document.getElementById("btn-back-hub")?.addEventListener("click", () => showHub());
  document.getElementById("btn-brand-home")?.addEventListener("click", (ev) => {
    if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
    ev.preventDefault();
    showHub();
  });

  document.getElementById("quick-calc-select")?.addEventListener("change", (ev) => {
    const slug = ev.target.value;
    if (MODULE_IDS.includes(slug)) openTool(slug);
  });

  const jumpBtn = document.getElementById("btn-jump-result");
  navState.jumpIndicator = createJumpResultIndicator(jumpBtn);
  jumpBtn?.addEventListener("click", () => {
    const slug = navState.activeTool;
    if (!slug) return;
    const panel = document.getElementById(`panel-${slug}`);
    if (!panel) return;
    navState.jumpIndicator?.clear();
    const visibleResult = panel.querySelector(".result-box:not([hidden])");
    if (visibleResult) {
      visibleResult.scrollIntoView({ behavior: "smooth", block: "center" });
    } else {
      const sheet = panel.querySelector(".result-sheet");
      if (sheet) {
        sheet.scrollIntoView({ behavior: "smooth", block: "start" });
      } else {
        const submitBtn = panel.querySelector('button[type="submit"]');
        submitBtn?.focus();
      }
    }
  });

  for (const link of document.querySelectorAll('a[data-tool]')) {
    link.addEventListener("click", (ev) => {
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
      const slug = link.getAttribute("data-tool");
      if (slug && MODULE_IDS.includes(slug)) {
        ev.preventDefault();
        openTool(slug);
      }
    });
  }

  document.addEventListener("click", (ev) => {
    const target = ev.target instanceof Element ? ev.target.closest("[data-open-cnes-hab]") : null;
    if (target) {
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
      const hab = target.getAttribute("data-open-cnes-hab") || "todas";
      ev.preventDefault();
      const ownerPanel = target.closest("section.panel");
      const ufCtrl = ownerPanel?.querySelector?.('select[name="uf"]') || null;
      const ufVal = String(ufCtrl?.value || "").trim();
      openCnesWithHabilitacao(hab, ufVal);
      return;
    }
    const catTarget =
      ev.target instanceof Element ? ev.target.closest("[data-open-cnes-cat]") : null;
    if (catTarget) {
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
      const cat = catTarget.getAttribute("data-open-cnes-cat") || "todas";
      ev.preventDefault();
      const ownerPanel = catTarget.closest("section.panel");
      const ufCtrl = ownerPanel?.querySelector?.('select[name="uf"]') || null;
      const ufVal = String(ufCtrl?.value || "").trim();
      openCnesWithFilter({ categoria: cat, habilitacao: "todas", uf: ufVal });
      return;
    }
    const filasOnco =
      ev.target instanceof Element ? ev.target.closest("[data-handoff-filas-onco]") : null;
    if (filasOnco) {
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
      ev.preventDefault();
      navigateWithHandoff("filas-regulacao", {
        tipo_demanda: "oncologia_suspeita_ou_confirmada",
      });
    }
  });
}

async function fetchJsonOptionalWithStatus(url) {
  try {
    const res = await fetch(url, { cache: "no-cache" });
    if (res.status === 404 || res.status === 410) {
      return { status: "not_found", data: null };
    }
    if (!res.ok) {
      return { status: "transient_error", data: null };
    }
    return { status: "ok", data: await res.json() };
  } catch {
    return { status: "transient_error", data: null };
  }
}

async function fetchJsonOptional(url) {
  const outcome = await fetchJsonOptionalWithStatus(url);
  return outcome.status === "ok" ? outcome.data : null;
}

function populatePcdtSelects(params) {
  const pcdts = params?.pcdt_lme_checklists?.pcdts;
  if (!Array.isArray(pcdts)) return;
  const sorted = [...pcdts].sort((a, b) => a.titulo.localeCompare(b.titulo, "pt-BR"));
  for (const id of ["sus-pcdt-slug", "lme-pcdt-slug"]) {
    const sel = document.getElementById(id);
    if (!sel) continue;
    while (sel.options.length > 1) sel.remove(1);
    for (const p of sorted) {
      sel.appendChild(el("option", { value: p.slug }, p.titulo));
    }
  }
}

const CATALOG_MANIFEST_SPECS = Object.freeze({
  meds: {
    path: "data/meds/meds-manifest.json",
    runtimeKey: "medsManifest",
    statusId: "meds-catalog-status",
    formatReady: (m) => `Catálogo local pronto (referência ${m.snapshot_tag || "atual"}).`,
    missingText:
      "Base completa ANVISA/CMED ainda não está disponível neste ambiente — consulta usando regras oficiais locais (Farmácia Popular 41 itens e RENAME).",
  },
  cnes: {
    path: "data/cnes/cnes-manifest.json",
    runtimeKey: "cnesManifest",
    statusId: "cnes-catalog-status",
    formatReady: (m) =>
      isCnesHabilitacoesMissing(m)
        ? `Base CNES local pronta (referência ${m.snapshot_tag || "atual"} — camada opcional de habilitações especializadas ainda não está incluída neste pacote local; Hemocentros continuam disponíveis).`
        : `Base CNES local pronta (referência ${m.snapshot_tag || "atual"}).`,
    missingText:
      "Dados CNES por UF ainda não estão disponíveis neste ambiente; serão carregados automaticamente quando publicados.",
  },
  pfpb: {
    path: "data/pfpb/pfpb-manifest.json",
    runtimeKey: "pfpbManifest",
    statusId: "pfpb-catalog-status",
    formatReady: (m) =>
      `Base Farmácia Popular local pronta (referência ${m.snapshot_tag || "atual"} — ${m.total_farmacias ?? 0} farmácias).`,
    missingText:
      "A lista de farmácias credenciadas por UF ainda não está disponível neste ambiente; será carregada automaticamente quando publicada.",
  },
  "rol-ans": {
    path: "data/ans/rol-ans-manifest.json",
    runtimeKey: "rolAnsManifest",
    statusId: "ans-rol-status",
    formatReady: (m) =>
      `Índice offline do Rol ANS pronto (${m.versao_rol || "vigente"} — ${m.total_procedimentos ?? 0} procedimentos).`,
    missingText:
      "O índice offline do Rol ANS/TUSS ainda não está disponível neste ambiente; será carregado automaticamente quando publicado.",
  },
  "operadoras-ans": {
    path: "data/ans/operadoras-ans-manifest.json",
    runtimeKey: "operadorasAnsManifest",
    statusId: "ans-operadoras-status",
    formatReady: (m) => {
      const igrComp = m.competencia_igr || "n/d";
      const nipComp = m.competencia_nip || "n/d";
      return `Base local de operadoras ANS pronta (${m.record_count ?? 0} registros · IDSS: ${m.ano_base_idss || "n/d"} · IGR: ${igrComp} · NIP: ${nipComp}).`;
    },
    missingText:
      "Base offline de operadoras ANS ainda não está disponível neste ambiente; será carregada automaticamente quando publicada.",
  },
  "opm-sigtap": {
    path: "data/sigtap/opm-sigtap-manifest.json",
    runtimeKey: "opmSigtapManifest",
    statusId: "sigtap-opm-status",
    formatReady: (m) =>
      `Catálogo local SIGTAP OPM pronto (${m.record_count ?? 0} procedimentos · competência ${m.competencia || "atual"}).`,
    missingText:
      "Catálogo offline SIGTAP Grupo 07 ainda não está disponível neste ambiente; o roteiro administrativo SUS e os atalhos CNES continuam disponíveis.",
  },
  "conitec-pcdts": {
    path: "data/conitec/conitec-pcdts-manifest.json",
    runtimeKey: "conitecPcdtsManifest",
    statusId: "conitec-pcdts-status",
    formatReady: (m) =>
      `Índice local CONITEC/PCDTs pronto (${m.record_count ?? 0} registros · atualização ${m.data_atualizacao || "n/d"}).`,
    missingText:
      "Índice offline CONITEC/PCDTs ainda não está disponível neste ambiente; consulte o checklist LME/PCDT ou o portal oficial gov.br.",
  },
});

const MODULE_MANIFESTS = Object.freeze({
  medicamentos: ["meds"],
  "cesta-medicamentos": ["meds"],
  "unidades-sus": ["cnes"],
  "farmacia-popular": ["pfpb"],
  "operadoras-ans": ["operadoras-ans"],
  "opm-sigtap": ["opm-sigtap"],
  "conitec-pcdts": ["conitec-pcdts"],
  "falta-sus": ["conitec-pcdts"],
});

const manifestPromises = new Map();
const absentManifests = new Set();

function isCnesHabilitacoesMissing(manifest, shard = null) {
  if (shard && typeof shard.has_habilitacoes === "boolean") {
    return !shard.has_habilitacoes;
  }
  if (!manifest || typeof manifest !== "object" || Array.isArray(manifest)) {
    return false;
  }
  if (typeof manifest.has_habilitacoes === "boolean") {
    return !manifest.has_habilitacoes;
  }
  if (
    manifest.habilitacoes_counts &&
    typeof manifest.habilitacoes_counts === "object" &&
    !Array.isArray(manifest.habilitacoes_counts)
  ) {
    const hc = manifest.habilitacoes_counts;
    return ["cacon_unacon", "cer", "crie"].every(
      (k) =>
        Object.hasOwn(hc, k) &&
        typeof hc[k] === "number" &&
        Number.isFinite(hc[k]) &&
        hc[k] === 0,
    );
  }
  return false;
}

function bindFilterChipGroup(containerEl, { attr, getValue, onSelect }) {
  if (!containerEl) return { sync: () => {} };
  const selector = `[${attr}]`;
  const sync = (currentVal) => {
    const active = currentVal !== undefined ? String(currentVal) : String(getValue?.() ?? "");
    for (const btn of containerEl.querySelectorAll?.(selector) || []) {
      const val = btn.getAttribute?.(attr) ?? "";
      const isMatch = val === active;
      btn.classList?.toggle("is-active", isMatch);
      btn.setAttribute?.("aria-pressed", isMatch ? "true" : "false");
    }
  };
  containerEl.addEventListener?.("click", (ev) => {
    const btn = ev.target instanceof Element ? ev.target.closest(selector) : null;
    if (!btn || !containerEl.contains(btn)) return;
    const val = btn.getAttribute(attr) ?? "";
    onSelect?.(val, btn);
  });
  sync();
  return { sync };
}

function ensureManifestLoaded(key) {
  const spec = CATALOG_MANIFEST_SPECS[key];
  if (!spec) return Promise.resolve(null);
  if (runtime[spec.runtimeKey]) return Promise.resolve(runtime[spec.runtimeKey]);
  if (absentManifests.has(key)) {
    const statusEl = document.getElementById(spec.statusId);
    if (statusEl) statusEl.textContent = spec.missingText;
    return Promise.resolve(null);
  }
  if (manifestPromises.has(key)) return manifestPromises.get(key);

  const pending = (async () => {
    let loaded = false;
    try {
      const outcome = await fetchJsonOptionalWithStatus(rootAssetUrl(spec.path));
      const statusEl = document.getElementById(spec.statusId);
      const manifest = outcome.status === "ok" ? outcome.data : null;
      const isValidObj = Boolean(
        manifest && typeof manifest === "object" && !Array.isArray(manifest),
      );
      if (isValidObj) {
        runtime[spec.runtimeKey] = manifest;
        absentManifests.delete(key);
        loaded = true;
        if (statusEl) statusEl.textContent = spec.formatReady(manifest);
        return manifest;
      }
      if (outcome.status === "not_found") {
        absentManifests.add(key);
      }
      if (statusEl) statusEl.textContent = spec.missingText;
      return null;
    } finally {
      if (!loaded) {
        manifestPromises.delete(key);
      }
    }
  })();

  manifestPromises.set(key, pending);
  return pending;
}

function ensureManifestsForTool(moduleId) {
  const keys = MODULE_MANIFESTS[moduleId];
  if (!keys || keys.length === 0) return Promise.resolve([]);
  return Promise.allSettled(keys.map((key) => ensureManifestLoaded(key)));
}

async function loadInitialData() {
  const params = await fetchJsonOptional(rootAssetUrl("data/params.json"));
  if (params) {
    runtime.paramsBundle = params;
    populatePcdtSelects(params);
  }
  runtime.ensureManifestLoaded = ensureManifestLoaded;
  await registerSaudeBrWebMcp(runtime, null, { ensureManifestLoaded });
}

function wireMedicamentos() {
  const panelMed = document.getElementById("panel-medicamentos");
  const formBusca = document.getElementById("form-med-busca");
  const outBusca = document.getElementById("result-med-busca");
  const medConsultaEl = document.getElementById("med-consulta");
  const medUfEl = document.getElementById("med-uf");

  const formAudit = document.getElementById("form-cmed-audit");
  const outAudit = document.getElementById("result-cmed-audit");
  const cmedConsultaEl = document.getElementById("cmed-consulta");
  const cmedUfEl = document.getElementById("cmed-uf");
  const cmedPrecoEl = document.getElementById("cmed-preco");
  const cmedTetoEl = document.getElementById("cmed-teto");
  const cmedPmvgEl = document.getElementById("cmed-pmvg");
  const cmedSummaryEl = document.getElementById("cmed-selected-summary");

  let selectedMedItem = null;
  let lastAuditManualTeto = false;
  let auditReactive = null;

  const syncHiddenAuditFields = () => {
    const uf = medUfEl?.value || "SP";
    if (cmedUfEl) cmedUfEl.value = uf;
    if (cmedConsultaEl) {
      cmedConsultaEl.value =
        selectedMedItem?.principio_ativo || (medConsultaEl?.value || "").trim();
    }
  };

  const getSelectedCeilingText = () => {
    if (!selectedMedItem) return "";
    return cmedPmvgEl?.checked ? selectedMedItem.pmvg_0_brl || "" : selectedMedItem.pmc_uf_brl || "";
  };

  const updateAuditSummary = () => {
    if (!cmedSummaryEl) return;
    if (selectedMedItem && !lastAuditManualTeto) {
      const tipo = cmedPmvgEl?.checked ? "PMVG" : "PMC";
      const tetoText = getSelectedCeilingText();
      cmedSummaryEl.textContent = tetoText
        ? `Item selecionado: ${selectedMedItem.principio_ativo} · Teto ${tipo} (${medUfEl?.value || "SP"}): ${tetoText}. Digite o preço cobrado para comparar.`
        : `Item selecionado: ${selectedMedItem.principio_ativo} · Sem teto ${tipo} publicado neste pacote. Abra o campo manual abaixo para informar o valor da lista CMED.`;
    } else if (lastAuditManualTeto && (cmedTetoEl?.value || "").trim()) {
      const tipo = cmedPmvgEl?.checked ? "PMVG" : "PMC";
      cmedSummaryEl.textContent = `Teto ${tipo} informado manualmente (R$ ${(cmedTetoEl?.value || "").trim()}).`;
    } else {
      cmedSummaryEl.textContent =
        "Selecione um resultado da busca acima ou informe o teto CMED manualmente abaixo.";
    }
  };

  const runCmedAudit = async ({ force = false, isStale = () => false } = {}) => {
    if (!outAudit) return;
    syncHiddenAuditFields();
    const precoRaw = (cmedPrecoEl?.value || "").trim();
    if (!force && !precoRaw) {
      clearResultBox(outAudit);
      return;
    }
    try {
      const consulta = (cmedConsultaEl?.value || "").trim();
      const tetoRaw = parseBrDecimal(cmedTetoEl?.value || "");
      const precoParsed = parseBrDecimal(precoRaw);
      validateCmedAuditAmounts(precoParsed, tetoRaw);
      if (!tetoRaw && !consulta) {
        throw new Error(
          "Selecione um medicamento na busca ou informe o teto CMED manualmente.",
        );
      }
      if (!tetoRaw) {
        await ensureManifestLoaded("meds");
        await ensureMedsShardsForQuery(runtime, consulta, 1);
        if (isStale()) return;
      }
      const payload = {
        consulta: consulta || "consulta-manual",
        uf: cmedUfEl?.value || medUfEl?.value || "SP",
        preco_cobrado: precoParsed,
        compra_publica_pmvg: Boolean(cmedPmvgEl?.checked),
      };
      if (tetoRaw) payload.pmc_teto_override = tetoRaw;
      const res = auditarPrecoCmed(
        payload,
        runtime.paramsBundle,
        runtime.medsIndex,
        runtime.medsShards,
      );
      if (isStale()) return;
      const tone =
        res.status === "acima_do_teto"
          ? "alert"
          : res.status === "dentro_do_teto"
            ? "ok"
            : "warn";
      const display = formatCmedAuditDisplay(res);
      clearAndShow(outAudit, tone);
      outAudit.appendChild(el("p", { class: "result-title" }, display.resumoText));
      outAudit.appendChild(
        el(
          "p",
          {},
          `Cobrado: ${res.preco_cobrado_brl} · Teto (${res.tipo_teto}): ${res.teto_cmed_brl || "não informado"} · ICMS usado: ${display.icmsLabel}`,
        ),
      );
      if (display.diffText) {
        outAudit.appendChild(el("p", {}, display.diffText));
      }
    } catch (err) {
      if (!isStale()) renderError(outAudit, err);
    }
  };

  const selectMedItem = (item, btnEl, listEl) => {
    selectedMedItem = item;
    lastAuditManualTeto = false;
    if (listEl) {
      for (const otherBtn of listEl.querySelectorAll(".med-result-select")) {
        const isCurrent = otherBtn === btnEl;
        otherBtn.setAttribute("aria-pressed", isCurrent ? "true" : "false");
        otherBtn.closest(".med-result-item")?.classList.toggle("is-selected", isCurrent);
      }
    }
    syncHiddenAuditFields();
    if (cmedTetoEl) {
      const ceiling = getSelectedCeilingText();
      cmedTetoEl.value = ceiling ? extractBrlInputValue(ceiling) : "";
    }
    updateAuditSummary();
    if ((cmedPrecoEl?.value || "").trim()) {
      auditReactive?.runNow("select-item", { force: false });
    }
  };

  const runSearch = async ({ isStale = () => false } = {}) => {
    if (!outBusca) return;
    syncHiddenAuditFields();
    try {
      const consulta = (medConsultaEl?.value || "").trim();
      const uf = medUfEl?.value || "SP";
      await ensureManifestLoaded("meds");
      let usedFallbackPfpb = false;
      let res;
      if (runtime.medsManifest) {
        await ensureMedsShardsForQuery(runtime, consulta, 10);
        if (isStale()) return;
        res = consultarMedicamentoUnificado(
          { consulta, uf, limite: 10 },
          runtime.paramsBundle,
          runtime.medsIndex,
          runtime.medsShards,
        );
      } else {
        const fallbackItens = buildLocalPfpbFallbackMatches(consulta, uf, runtime.paramsBundle);
        usedFallbackPfpb = true;
        const icmsPct = runtime.paramsBundle?.icms_uf?.ufs?.[uf]?.aliquota_pct;
        res = {
          consulta_normalizada: normalizeCatalogText(consulta),
          uf,
          icms_uf_pct: icmsPct !== undefined ? String(icmsPct) : undefined,
          resultados: fallbackItens,
          total_encontrados: fallbackItens.length,
          resumo:
            fallbackItens.length > 0
              ? `${fallbackItens.length} item(ns) encontrado(s) no elenco gratuito local da Farmácia Popular para "${consulta}".`
              : `Nenhum item encontrado no elenco gratuito local da Farmácia Popular para "${consulta}".`,
        };
      }
      if (isStale()) return;
      selectedMedItem = null;
      if (!lastAuditManualTeto) {
        if (cmedTetoEl) cmedTetoEl.value = "";
        clearResultBox(outAudit);
      } else if ((cmedPrecoEl?.value || "").trim()) {
        void runCmedAudit({ force: false, isStale });
      }
      updateAuditSummary();

      clearAndShow(outBusca, res.total_encontrados > 0 ? "ok" : "warn");
      outBusca.appendChild(
        el(
          "p",
          { class: "result-title" },
          res.resumo || `${res.total_encontrados} resultado(s) para ${res.consulta_normalizada}`,
        ),
      );
      if (usedFallbackPfpb) {
        outBusca.appendChild(
          el(
            "p",
            { class: "status-note" },
            "A base completa ANVISA/CMED ainda não está disponível neste ambiente — exibindo correspondências do elenco local da Farmácia Popular (41 itens). Para auditar preço, informe o teto CMED manualmente abaixo.",
          ),
        );
      }
      if (res.icms_uf_pct !== undefined) {
        outBusca.appendChild(
          el(
            "p",
            { class: "status-note" },
            `Alíquota ICMS modal ${res.uf}: ${formatPctPtBr(res.icms_uf_pct)}%`,
          ),
        );
      }
      if (Array.isArray(res.resultados) && res.resultados.length > 1) {
        const distinctPrinciples = [
          ...new Set(
            res.resultados
              .map((item) => String(item.principio_ativo || "").trim())
              .filter(Boolean),
          ),
        ];
        if (distinctPrinciples.length > 1) {
          appendSaltAmbiguityWarning(outBusca, consulta, distinctPrinciples);
        }
      }
      if (res.resultados?.length) {
        const ul = el("ul", { class: "result-list med-results-list" });
        for (const item of res.resultados) {
          const li = el("li", { class: "med-result-item" });
          const selectBtn = el("button", {
            type: "button",
            class: "med-result-select",
            "aria-pressed": "false",
          });
          selectBtn.appendChild(
            el("strong", {}, item.principio_ativo || item.nome_produto || res.consulta_normalizada),
          );
          selectBtn.appendChild(
            el("span", { class: "badge badge-blue med-selected-badge" }, "Selecionado"),
          );
          if (item.farmacia_popular_gratuito) {
            selectBtn.appendChild(el("span", { class: "badge badge-green" }, "Farmácia Popular gratuito"));
          }
          if (item.rename_componentes?.length) {
            const renameTitle = item.rename_componentes
              .map((c) => {
                const key = String(c).toUpperCase();
                return RENAME_COMPONENT_TITLES[key] ? `${key}: ${RENAME_COMPONENT_TITLES[key]}` : key;
              })
              .join(" · ");
            selectBtn.appendChild(
              el(
                "span",
                { class: "badge badge-accent", title: renameTitle },
                `RENAME: ${item.rename_componentes.join("/")}`,
              ),
            );
          }
          if (item.pmc_uf_brl) {
            selectBtn.appendChild(el("span", { class: "med-result-price" }, `PMC: ${item.pmc_uf_brl}`));
          }
          const cr = item.classificacao_receita;
          if (cr && typeof cr === "object") {
            const badgeTone = cr.retencao_receita ? "badge badge-accent" : "badge badge-blue";
            const valLabel = cr.validade_dias ? ` · validade ${cr.validade_dias}d` : "";
            selectBtn.appendChild(
              el(
                "span",
                { class: badgeTone },
                `Receita: ${formatEnumLabel("classe_regulatoria", cr.classe_regulatoria)}${valLabel}`,
              ),
            );
          }
          selectBtn.addEventListener("click", () => selectMedItem(item, selectBtn, ul));
          li.appendChild(selectBtn);

          const metaDiv = el("div", { class: "status-note", style: "margin-top:0.25rem;" });
          if (cr && typeof cr === "object") {
            const dataListaBr = cr.data_atualizacao_lista
              ? formatIsoToBrDate(cr.data_atualizacao_lista)
              : "";
            metaDiv.appendChild(
              document.createTextNode(
                `${cr.exigencia_documental} (${cr.norma_base} · lista regulatória ${cr.versao_lista_regulatoria}, atualizada em ${dataListaBr || cr.data_atualizacao_lista}).`,
              ),
            );
          }
          li.appendChild(metaDiv);

          const actionsRow = el("div", { class: "result-actions-inline no-print" });
          const recTipo = mapClasseRegulatoriaToRecTipo(cr?.classe_regulatoria);
          const valLink = el(
            "a",
            { href: "./validador-receitas/", "data-handoff": "validador-receitas" },
            "Abrir Validador de Receitas →",
          );
          valLink.addEventListener("click", (ev) => {
            if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
            ev.preventDefault();
            navigateWithHandoff("validador-receitas", { tipo_receita: recTipo });
          });
          actionsRow.appendChild(valLink);

          const cestaBtn = el(
            "button",
            { type: "button", class: "handoff-link-btn" },
            "Adicionar à Cesta →",
          );
          cestaBtn.addEventListener("click", () => {
            navigateWithHandoff("cesta-medicamentos", {
              consulta: item.principio_ativo || consulta,
              uf: medUfEl?.value || "SP",
            });
          });
          actionsRow.appendChild(cestaBtn);

          if (item.farmacia_popular_gratuito) {
            const pfpbIndicacao = resolvePfpbIndicacaoForMedItem(item, runtime.paramsBundle);
            const pfpbLink = el(
              "a",
              { href: "./farmacia-popular/", "data-handoff": "farmacia-popular" },
              "Ver elegibilidade Farmácia Popular →",
            );
            pfpbLink.addEventListener("click", (ev) => {
              if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
              ev.preventDefault();
              navigateWithHandoff(
                "farmacia-popular",
                pfpbIndicacao ? { indicacao: pfpbIndicacao } : {},
              );
            });
            actionsRow.appendChild(pfpbLink);
          }
          li.appendChild(actionsRow);

          if (cr && Array.isArray(cr.observacoes_adendo) && cr.observacoes_adendo.length > 0) {
            const obsUl = el("ul", { class: "result-list", style: "margin-top:0.25rem;" });
            for (const obs of cr.observacoes_adendo) {
              obsUl.appendChild(el("li", {}, String(obs)));
            }
            li.appendChild(obsUl);
          }
          ul.appendChild(li);
        }
        outBusca.appendChild(ul);
      } else {
        outBusca.appendChild(
          el(
            "p",
            {},
            "Nenhum registro encontrado na base local. Confira a aba Farmácia Popular, a lista RENAME ou informe o teto CMED manualmente abaixo.",
          ),
        );
      }
    } catch (err) {
      if (!isStale()) renderError(outBusca, err);
    }
  };

  cmedTetoEl?.addEventListener("input", () => {
    lastAuditManualTeto = (cmedTetoEl.value || "").trim() !== "";
    updateAuditSummary();
  });

  cmedTetoEl?.addEventListener("blur", () => {
    if ((cmedTetoEl.value || "").trim() === "" && selectedMedItem) {
      lastAuditManualTeto = false;
      const ceiling = getSelectedCeilingText();
      cmedTetoEl.value = ceiling ? extractBrlInputValue(ceiling) : "";
      updateAuditSummary();
    }
  });

  cmedPmvgEl?.addEventListener("change", () => {
    if (selectedMedItem && !lastAuditManualTeto && cmedTetoEl) {
      const ceiling = getSelectedCeilingText();
      cmedTetoEl.value = ceiling ? extractBrlInputValue(ceiling) : "";
    }
    updateAuditSummary();
  });

  const medReactive = registerReactiveTool({
    slug: "medicamentos",
    mode: "hybrid",
    formEl: formBusca,
    debounceMs: 300,
    hybridInstantIds: ["med-uf"],
    hybridDebouncedIds: ["med-consulta"],
    startActive: false,
    guard: () => (medConsultaEl?.value || "").trim().length >= 2,
    onRun: ({ isStale }) => {
      void runSearch({ isStale });
    },
    onClear: () => {
      selectedMedItem = null;
      if (!lastAuditManualTeto) {
        if (cmedTetoEl) cmedTetoEl.value = "";
        clearResultBox(outAudit);
      }
      syncHiddenAuditFields();
      updateAuditSummary();
      clearResultBox(outBusca);
    },
  });

  auditReactive = registerReactiveTool({
    slug: "medicamentos-audit",
    mode: "instant",
    formEl: formAudit,
    startActive: false,
    guard: () => (cmedPrecoEl?.value || "").trim() !== "",
    onRun: ({ reason, isStale }) => {
      void runCmedAudit({ force: reason === "submit", isStale });
    },
    onClear: () => {
      clearResultBox(outAudit);
    },
  });

  navState.reactiveTools.set("medicamentos", {
    activate: ({ runInitial = true } = {}) => {
      syncHiddenAuditFields();
      medReactive.activate({ runInitial });
      auditReactive.activate({ runInitial: false });
    },
    deactivate: () => {
      medReactive.deactivate();
      auditReactive.deactivate();
    },
    runNow: (reason, opts) => medReactive.runNow(reason, opts),
    cancel: () => {
      medReactive.cancel();
      auditReactive.cancel();
    },
  });

  bindPresetButtons(panelMed, {
    onApply: () => {
      syncHiddenAuditFields();
      medReactive.runNow("preset", { force: false });
    },
  });

  navState.resetHooks.set("medicamentos", () => {
    selectedMedItem = null;
    lastAuditManualTeto = false;
    syncHiddenAuditFields();
    updateAuditSummary();
    for (const chip of panelMed?.querySelectorAll?.("[data-preset]") || []) {
      chip.classList.remove("is-active");
      chip.setAttribute("aria-pressed", "false");
    }
    clearResultBox(outBusca);
    clearResultBox(outAudit);
  });
}

function safeCnesMapaUrl(u) {
  const url = u?.link_mapa;
  if (typeof url !== "string" || /[\r\n]/.test(url) || !url.startsWith(MAPA_SEARCH_BASE_URL)) {
    return null;
  }
  const afterQuery = url.slice(MAPA_SEARCH_BASE_URL.length);
  if (!afterQuery || afterQuery.includes("&")) return null;
  try {
    const parsed = new URL(url);
    if (
      parsed.protocol !== "https:" ||
      parsed.hostname !== "www.google.com" ||
      parsed.pathname !== "/maps/search/" ||
      parsed.username !== "" ||
      parsed.password !== "" ||
      parsed.port !== "" ||
      parsed.hash !== "" ||
      parsed.searchParams.get("api") !== "1" ||
      !parsed.searchParams.get("query")
    ) {
      return null;
    }
    const keys = [...parsed.searchParams.keys()];
    if (keys.length !== 2 || !keys.includes("api") || !keys.includes("query")) return null;
  } catch {
    return null;
  }
  return url;
}

function cnesTipoLabel(u) {
  return u.descricao_tipo || (u.categoria ? formatEnumLabel("cnes_categoria", u.categoria) : "");
}

function buildCnesHabBadges(u) {
  if (!Array.isArray(u.habilitacoes) || !u.habilitacoes.length) return null;
  const row = el("span", { class: "cnes-hab-badges" });
  for (const h of u.habilitacoes) {
    row.appendChild(
      el("span", { class: "badge badge-accent" }, formatEnumLabel("cnes_habilitacao", h)),
    );
  }
  return row;
}

function buildCnesMapaLink(u, nome, label) {
  const url = safeCnesMapaUrl(u);
  if (!url) return null;
  // Abre só no clique; o link leva apenas dados públicos do estabelecimento (Zero-PII).
  return el(
    "a",
    {
      class: "cnes-action-link",
      href: url,
      target: "_blank",
      rel: "noopener noreferrer",
      referrerpolicy: "no-referrer",
      // Nome acessível começa pelo rótulo visível (WCAG 2.5.3) e anuncia o link externo.
      "aria-label": `${label.replace(" ↗", "")}: ${nome} (Google Maps, abre em nova aba)`,
    },
    label,
  );
}

function buildCnesTelLink(phone, nome, label) {
  if (!phone.tel) return null;
  const ariaLabel =
    label === phone.texto ? `${label}: ligar para ${nome}` : `${label}: ${nome}, ${phone.texto}`;
  return el(
    "a",
    { class: "cnes-action-link", href: phone.tel, "aria-label": ariaLabel },
    label,
  );
}

function renderCnesUnidades(out, unidades) {
  // Painel largo: tabela (Unidade+badges · Endereço · Contato · Mapa · CNES).
  const desktopWrap = el("div", { class: "cnes-desktop-table", "data-share-skip": "true" });
  const wrap = el("div", { class: "table-wrap" });
  const table = el("table", {
    class: "cnes-unidades-table",
    "aria-label": "Unidades SUS encontradas",
  });
  const thead = el("thead");
  const hr = el("tr");
  for (const h of ["Unidade", "Endereço", "Contato", "Mapa", "CNES"]) {
    hr.appendChild(el("th", { scope: "col" }, h));
  }
  thead.appendChild(hr);
  table.appendChild(thead);
  const tbody = el("tbody");
  // Painel estreito/mobile: cartões (nome, tipo, endereço, botões Mapa e Ligar), sem rolagem.
  const cardList = el("ul", {
    class: "catalog-card-list cnes-card-list",
    "aria-label": "Unidades SUS encontradas",
    "data-share-skip": "true",
  });

  for (const u of unidades) {
    const nome = u.nome_fantasia || "Unidade sem nome";
    const tipo = cnesTipoLabel(u);
    const endereco = u.endereco_completo || "";
    const phone = formatTelefoneCnes(u.telefone_unidade);

    const tr = el("tr");
    const tdUnidade = el("td");
    tdUnidade.appendChild(el("strong", { class: "cnes-unidade-nome" }, nome));
    if (tipo) {
      tdUnidade.appendChild(document.createTextNode(" "));
      tdUnidade.appendChild(el("span", { class: "cnes-unidade-tipo" }, tipo));
    }
    const badgesTd = buildCnesHabBadges(u);
    if (badgesTd) {
      tdUnidade.appendChild(document.createTextNode(" "));
      tdUnidade.appendChild(badgesTd);
    }
    tr.appendChild(tdUnidade);
    tr.appendChild(
      el("td", { class: endereco ? null : "cnes-muted" }, endereco || "Endereço não informado"),
    );
    const tdContato = el("td");
    const telLinkTd = buildCnesTelLink(phone, nome, phone.texto);
    if (telLinkTd) tdContato.appendChild(telLinkTd);
    else if (phone.texto) tdContato.textContent = phone.texto;
    else tdContato.appendChild(el("span", { class: "cnes-muted" }, "Não informado"));
    tr.appendChild(tdContato);
    const tdMapa = el("td");
    const mapaLinkTd = buildCnesMapaLink(u, nome, "Ver no mapa ↗");
    if (mapaLinkTd) tdMapa.appendChild(mapaLinkTd);
    else tdMapa.appendChild(el("span", { class: "cnes-muted" }, "Sem localização"));
    tr.appendChild(tdMapa);
    tr.appendChild(el("td", {}, u.co_cnes || "-"));
    tbody.appendChild(tr);

    const card = el("li", {
      class: "catalog-item-card cnes-card",
      "data-cnes-resumo": formatCnesUnidadeResumo(
        { ...u, link_mapa: safeCnesMapaUrl(u) },
        { tipoLabel: tipo },
      ),
    });
    const head = el("div", { class: "catalog-item-head" });
    head.appendChild(el("p", { class: "catalog-item-title" }, nome));
    card.appendChild(head);
    if (tipo) card.appendChild(el("p", { class: "catalog-item-meta" }, tipo));
    const badgesCard = buildCnesHabBadges(u);
    if (badgesCard) card.appendChild(badgesCard);
    card.appendChild(
      el(
        "p",
        { class: endereco ? "cnes-card-endereco" : "cnes-card-endereco cnes-muted" },
        endereco || "Endereço não informado",
      ),
    );
    if (phone.texto) {
      card.appendChild(el("p", { class: "catalog-item-meta" }, `Telefone: ${phone.texto}`));
    }
    const actions = el("div", { class: "cnes-card-actions" });
    const mapaLinkCard = buildCnesMapaLink(u, nome, "Mapa ↗");
    if (mapaLinkCard) actions.appendChild(mapaLinkCard);
    const telLinkCard = buildCnesTelLink(phone, nome, "Ligar");
    if (telLinkCard) actions.appendChild(telLinkCard);
    if (actions.childNodes.length) card.appendChild(actions);
    card.appendChild(el("p", { class: "catalog-item-meta" }, `CNES ${u.co_cnes || "-"}`));
    cardList.appendChild(card);
  }

  table.appendChild(tbody);
  wrap.appendChild(table);
  desktopWrap.appendChild(wrap);
  // Container query: a tabela só aparece quando o painel de resultado é largo o bastante;
  // no painel lateral estreito (~440px no desktop) e no mobile ficam os cartões.
  const results = el("div", { class: "cnes-results" });
  results.appendChild(desktopWrap);
  results.appendChild(cardList);
  out.appendChild(results);
}

function wireCnes() {
  const form = document.getElementById("form-cnes");
  const out = document.getElementById("result-cnes");
  const ufSel = document.getElementById("cnes-uf");
  const catSel = document.getElementById("cnes-categoria");
  const habSel = document.getElementById("cnes-habilitacao");
  const munEl = document.getElementById("cnes-municipio");
  const buscaEl = document.getElementById("cnes-busca");
  const datalistEl = document.getElementById("cnes-municipios-list");
  const chipsEl = document.getElementById("cnes-quick-chips");
  let lastDatalistUf = "";

  const populateMunicipiosDatalist = (uf, shard) => {
    if (!datalistEl || !shard || !Array.isArray(shard.municipios)) return;
    if (lastDatalistUf === uf) return;
    datalistEl.textContent = "";
    const uniqueSorted = [...new Set(shard.municipios.filter((m) => typeof m === "string" && m.trim()))].sort(
      (a, b) => a.localeCompare(b, "pt-BR"),
    );
    for (const mun of uniqueSorted) {
      datalistEl.appendChild(el("option", { value: mun }));
    }
    lastDatalistUf = uf;
  };

  const chipGroup = bindFilterChipGroup(chipsEl, {
    attr: "data-cnes-cat",
    getValue: () => catSel?.value || "todas",
    onSelect: (val) => {
      if (!catSel) return;
      const next = catSel.value === val ? "todas" : val;
      if (Array.from(catSel.options || []).some((opt) => opt.value === next)) {
        catSel.value = next;
        chipGroup.sync(next);
        cnesReactive.runNow("chip", { force: true });
      }
    },
  });

  catSel?.addEventListener("change", () => chipGroup.sync(catSel.value));

  const runCnesSearch = async ({ isStale = () => false, reason = "submit" } = {}) => {
    if (!out) return;
    const notifyJump = shouldNotifyReasonGlobal(reason);
    try {
      const uf = ufSel?.value || "SP";
      const categoria = catSel?.value || "todas";
      const habilitacao = habSel?.value || "todas";
      const munRaw = (munEl?.value || "").trim();
      const busca_nome = (buscaEl?.value || "").trim();
      chipGroup.sync(categoria);

      if (reason === "initial") {
        const cachedShard = runtime.cnesShards[uf] || null;
        if (cachedShard) populateMunicipiosDatalist(uf, cachedShard);
        return;
      }
      if ((munRaw.length === 1 || busca_nome.length === 1) && reason !== "submit") {
        clearAndShow(out, "warn", { notifyJump: false });
        out.appendChild(
          el("p", { class: "status-note" }, "Digite ao menos 2 caracteres para filtrar por município ou nome."),
        );
        return;
      }

      const payload = { uf, categoria, habilitacao, limite: 20 };
      if (/^\d{6,7}$/.test(munRaw)) payload.codigo_ibge = munRaw;
      else if (munRaw) payload.municipio = munRaw;
      if (busca_nome) payload.busca_nome = busca_nome;

      await ensureManifestLoaded("cnes");
      if (isStale()) return;
      let shard = runtime.cnesShards[uf] || null;
      if (!shard && runtime.cnesManifest?.ufs?.[uf]) {
        shard = await loadCnesUf(uf, runtime.cnesManifest, { baseUrl: runtime.cnesBaseUrl });
        if (isStale()) return;
        runtime.cnesShards[uf] = shard;
      }
      if (shard) populateMunicipiosDatalist(uf, shard);

      const res = buscarUnidadesSusCnes(payload, shard, runtime.paramsBundle || {});
      if (isStale()) return;

      const missingHabs =
        habilitacao !== "todas" &&
        habilitacao !== "hemocentro" &&
        (isCnesHabilitacoesMissing(runtime.cnesManifest, shard) ||
          String(res.resumo || "").includes("rlEstab"));

      clearAndShow(out, res.total_encontradas > 0 ? "ok" : "warn", { notifyJump });
      if (missingHabs && res.total_encontradas === 0) {
        appendAlertBanner(
          out,
          "A camada opcional de habilitações especializadas (CACON/UNACON, CER e CRIE) não está disponível neste pacote local. Hemocentros e filtros por categoria/nome continuam funcionando normalmente.",
          { warn: true },
        );
      }
      const cnesResumo = String(res.resumo || `${res.total_encontradas} unidade(s) em ${uf}`);
      const cnesResumoUi = formatCnesResumoUi(cnesResumo, {
        formatPacienteText,
        formatEnumLabel,
      });
      out.appendChild(el("p", { class: "result-title" }, cnesResumoUi));
      appendAnsKpiGrid(out, [
        {
          label: "UF",
          value: uf,
          sub: shard ? "Base da UF carregada" : "Base da UF indisponível",
        },
        {
          label: "Encontradas",
          value: String(res.total_encontradas),
          sub:
            res.total_encontradas > 20
              ? "Exibindo as 20 primeiras"
              : res.total_encontradas === 0
                ? "Nenhuma listada"
                : "Todas exibidas",
          tone: res.total_encontradas > 0 ? "ok" : "warn",
        },
      ]);
      const shardHasRowsWithoutMunicipios =
        shard &&
        Array.isArray(shard.rows) &&
        shard.rows.length > 0 &&
        (!Array.isArray(shard.municipios) ||
          !shard.municipios.some((m) => typeof m === "string" && m.trim().length > 0));
      if (shardHasRowsWithoutMunicipios) {
        out.appendChild(
          el(
            "p",
            { class: "status-note", role: "note" },
            "Esta base local não inclui os nomes dos municípios para esta UF; filtre pelo código IBGE de 6 ou 7 dígitos até a atualização da base.",
          ),
        );
      }
      if (habilitacao === "cer") {
        out.appendChild(
          el(
            "p",
            { class: "status-note" },
            "Escopo do filtro CER II–IV e Oficina Ortopédica (2208–2211): inclui CER II–IV (2208–2210) e Oficina Ortopédica (2211).",
          ),
        );
      }
      if (res.alerta_emergencia) {
        out.appendChild(el("p", { class: "status-note", role: "note" }, res.alerta_emergencia));
      }
      if (res.unidades?.length) {
        renderCnesUnidades(out, res.unidades);
      }
    } catch (err) {
      if (!isStale()) renderError(out, err);
    }
  };

  const cnesReactive = registerReactiveTool({
    slug: "unidades-sus",
    mode: "hybrid",
    formEl: form,
    debounceMs: 300,
    hybridInstantIds: ["cnes-uf", "cnes-categoria", "cnes-habilitacao"],
    hybridDebouncedIds: ["cnes-municipio", "cnes-busca"],
    startActive: false,
    onRun: ({ isStale, reason }) => {
      void runCnesSearch({ isStale, reason });
    },
  });

  navState.reactiveTools.set("unidades-sus", {
    activate: ({ runInitial = true } = {}) => {
      chipGroup.sync(catSel?.value || "todas");
      cnesReactive.activate({ runInitial });
    },
    deactivate: () => cnesReactive.deactivate(),
    runNow: (reason, opts) => cnesReactive.runNow(reason, opts),
    cancel: () => cnesReactive.cancel(),
  });

  navState.resetHooks.set("unidades-sus", () => {
    cnesReactive.cancel();
    chipGroup.sync(catSel?.value || "todas");
    if (datalistEl) datalistEl.textContent = "";
    lastDatalistUf = "";
    clearResultBox(out);
  });

  navState.handoffHandlers.set("unidades-sus", (handoff) => {
    const safeCat = VALID_CNES_CATEGORIAS.has(handoff?.categoria) ? handoff.categoria : "todas";
    const safeHab = VALID_CNES_HABILITACOES.has(handoff?.habilitacao)
      ? handoff.habilitacao
      : "todas";
    const safeUf = String(handoff?.uf || "")
      .trim()
      .toUpperCase();
    if (catSel) {
      if (safeCat === "todas") {
        catSel.value = "todas";
      } else if (Array.from(catSel.options || []).some((opt) => opt.value === safeCat)) {
        catSel.value = safeCat;
      }
    }
    if (habSel && Array.from(habSel.options || []).some((opt) => opt.value === safeHab)) {
      habSel.value = safeHab;
    }
    if (safeUf && ufSel && Array.from(ufSel.options || []).some((opt) => opt.value === safeUf)) {
      ufSel.value = safeUf;
    }
    chipGroup.sync(catSel?.value || "todas");
    if (handoff?.autoSearch !== false) {
      return { skipInitialRun: true, autoRunReason: "handoff", forceRun: true };
    }
    return undefined;
  });
}

function wireSus() {
  const panelPfpb = document.getElementById("panel-farmacia-popular");
  const formPfpb = document.getElementById("form-pfpb");
  const outPfpb = document.getElementById("result-pfpb");
  const pfpbDisclosure = bindProgressiveDisclosure(formPfpb);

  const runPfpb = () => {
    if (!outPfpb || !runtime.paramsBundle) return;
    try {
      const indicacao = document.getElementById("pfpb-indicacao")?.value || "hipertensao";
      const idade = validateNumericInput(document.getElementById("pfpb-idade"), "Idade", {
        min: 0,
        max: 120,
        integer: true,
        allowEmpty: true,
        emptyDefault: 45,
      });
      const diasReceita = validateNumericInput(
        document.getElementById("pfpb-dias-receita"),
        "Dias desde emissão da receita",
        {
          min: 0,
          max: 900,
          integer: true,
          allowEmpty: true,
          emptyDefault: 15,
        },
      );
      const rendaParsed = validateNumericInput(
        document.getElementById("pfpb-renda"),
        "Renda familiar mensal",
        {
          min: 0,
          max: 10000000,
          integer: false,
          allowEmpty: true,
          emptyDefault: "0",
        },
      );
      const membros = validateNumericInput(
        document.getElementById("pfpb-membros"),
        "Membros na família",
        {
          min: 1,
          max: 30,
          integer: true,
          allowEmpty: true,
          emptyDefault: 1,
        },
      );
      const tipoSolicitacao =
        indicacao === "dignidade_menstrual"
          ? "dignidade_menstrual"
          : indicacao === "incontinencia_fraldas"
            ? "fralda_geriatrica"
            : indicacao === "anticoncepcao"
              ? "anticoncepcional"
              : indicacao === "diabetes_dcv"
                ? "diabetes_dcv_dapagliflozina"
                : "medicamento_continuo";
      const res = avaliarFarmaciaPopular(
        {
          tipo_solicitacao: tipoSolicitacao,
          indicacao_clinica: indicacao,
          idade,
          origem_receita: document.getElementById("pfpb-origem")?.value || "sus",
          dias_desde_emissao_receita: diasReceita,
          renda_familiar_total: rendaParsed,
          numero_membros_familia: membros,
          possui_receita_valida: Boolean(document.getElementById("pfpb-receita-ok")?.checked),
          cpf_regular: Boolean(document.getElementById("pfpb-cpf-ok")?.checked),
          retirada_por_terceiro: Boolean(document.getElementById("pfpb-terceiro")?.checked),
          possui_procuracao_ou_responsavel_legal: Boolean(document.getElementById("pfpb-procuracao")?.checked),
          pcd_com_laudo: Boolean(document.getElementById("pfpb-pcd")?.checked),
          pessoa_que_menstrua: indicacao === "dignidade_menstrual",
          cadunico_ativo: Boolean(document.getElementById("pfpb-cadunico")?.checked),
          possui_autorizacao_meu_sus: Boolean(document.getElementById("pfpb-meusus")?.checked),
        },
        runtime.paramsBundle,
      );
      clearAndShow(outPfpb, res.elegivel ? "ok" : "warn");
      outPfpb.appendChild(el("p", { class: "result-title" }, res.resumo || `Status: ${res.status}`));
      outPfpb.appendChild(
        el(
          "p",
          { class: "status-note" },
          `Gratuidade: ${res.gratuidade_percentual ?? 100}% · Total de itens gratuitos do programa: ${res.total_itens_gratuitos_programa ?? 41} · Validade do documento: ${res.validade_documento_dias ?? "-"} dias`,
        ),
      );
      const validadeMax = Number(res.validade_documento_dias || 0);
      if (
        indicacao !== "dignidade_menstrual" &&
        res.documento_dentro_validade === false &&
        validadeMax > 0 &&
        diasReceita > validadeMax
      ) {
        const recTipoTarget =
          indicacao === "anticoncepcao"
            ? "farmacia_popular_anticoncepcional"
            : "farmacia_popular_geral";
        const ctaNote = el("p", { class: "status-note no-print" });
        ctaNote.appendChild(
          document.createTextNode(
            `Receita acima do prazo de ${validadeMax} dias da Farmácia Popular. `,
          ),
        );
        const recLink = el(
          "a",
          { href: "./validador-receitas/", "data-handoff": "validador-receitas" },
          "Conferir regras no Validador de Receitas →",
        );
        recLink.addEventListener("click", (ev) => {
          if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
          ev.preventDefault();
          navigateWithHandoff("validador-receitas", { tipo_receita: recTipoTarget });
        });
        ctaNote.appendChild(recLink);
        outPfpb.appendChild(ctaNote);
      }
      const humanizePfpbText = (msg) =>
        String(msg ?? "").replace(
          /Indicação '([a-z0-9_]+)'/g,
          (_m, code) => `Indicação "${formatEnumLabel("pfpb_indicacao", code)}"`,
        );
      appendList(
        outPfpb,
        "Critérios atendidos",
        (res.criterios_atendidos || []).map(humanizePfpbText),
      );
      appendList(outPfpb, "Pendências", res.pendencias || []);
      appendList(outPfpb, "Prazos legais", res.prazos_legais || []);
      appendList(outPfpb, "Itens gratuitos desta indicação", res.itens_relacionados || []);
    } catch (err) {
      renderError(outPfpb, err);
    }
  };

  const pfpbReactive = registerReactiveTool({
    slug: "farmacia-popular",
    mode: "instant",
    formEl: formPfpb,
    startActive: false,
    onRun: () => {
      pfpbDisclosure.update();
      runPfpb();
    },
  });

  const locatorDetails = document.getElementById("pfpb-locator-details");
  const formPfpbFarm = document.getElementById("form-pfpb-farmacias");
  const outPfpbFarm = document.getElementById("result-pfpb-farmacias");
  const runPfpbFarm = async ({ isStale = () => false } = {}) => {
    if (!outPfpbFarm) return;
    try {
      const uf = document.getElementById("pfpb-uf")?.value || "SP";
      const municipio = document.getElementById("pfpb-municipio")?.value || "";
      const buscaNome = document.getElementById("pfpb-busca")?.value || "";
      await ensureManifestLoaded("pfpb");
      if (isStale()) return;
      if (runtime.pfpbManifest?.ufs?.[uf] && !runtime.pfpbShards[uf]) {
        runtime.pfpbShards[uf] = await loadPfpbShard(uf, runtime.pfpbManifest, {
          baseUrl: runtime.pfpbBaseUrl,
        });
        if (isStale()) return;
      }
      const res = buscarFarmaciasCredenciadasPfpb(
        {
          uf,
          municipio: municipio || undefined,
          busca_nome: buscaNome || undefined,
          limite: 25,
        },
        runtime.pfpbShards[uf] || null,
        runtime.paramsBundle,
      );
      if (isStale()) return;
      clearAndShow(outPfpbFarm, res.total_encontradas > 0 ? "ok" : "warn");
      outPfpbFarm.appendChild(
        el(
          "p",
          { class: "result-title" },
          res.total_encontradas > 0
            ? `${res.total_encontradas} farmácia(s) credenciada(s) encontrada(s) em ${res.uf}`
            : res.fonte_dados === "catalogo_nao_baixado"
              ? `Dados locais da Farmácia Popular para ${res.uf} ainda não disponíveis neste ambiente.`
              : `Nenhuma farmácia credenciada encontrada para os filtros em ${res.uf}.`,
        ),
      );
      if (res.aviso_estoque_e_receita) {
        outPfpbFarm.appendChild(el("p", { class: "status-note" }, res.aviso_estoque_e_receita));
      }
      if (res.farmacias?.length) {
        const wrap = el("div", { class: "table-wrap" });
        const table = el("table", { class: "data-table" });
        const thead = el("thead");
        const hr = el("tr");
        for (const h of ["Farmácia", "Município", "Bairro", "Endereço", "Telefone"]) {
          hr.appendChild(el("th", { scope: "col" }, h));
        }
        thead.appendChild(hr);
        table.appendChild(thead);
        const tbody = el("tbody");
        for (const f of res.farmacias) {
          const tr = el("tr");
          tr.appendChild(el("td", {}, f.nome_fantasia || "-"));
          tr.appendChild(el("td", {}, f.municipio || "-"));
          tr.appendChild(el("td", {}, f.bairro || "-"));
          tr.appendChild(el("td", {}, f.endereco || "-"));
          tr.appendChild(el("td", {}, f.telefone || "-"));
          tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        wrap.appendChild(table);
        outPfpbFarm.appendChild(wrap);
      }
      appendCitations(outPfpbFarm, res.citacoes);
    } catch (err) {
      if (!isStale()) renderError(outPfpbFarm, err);
    }
  };

  const pfpbLocatorReactive = registerReactiveTool({
    slug: "farmacia-popular-locator",
    mode: "hybrid",
    formEl: formPfpbFarm,
    debounceMs: 300,
    hybridInstantIds: ["pfpb-uf"],
    hybridDebouncedIds: ["pfpb-municipio", "pfpb-busca"],
    startActive: false,
    guard: () => Boolean(locatorDetails?.open && runtime.pfpbManifest),
    onRun: ({ isStale }) => {
      void runPfpbFarm({ isStale });
    },
  });

  locatorDetails?.addEventListener("toggle", () => {
    if (locatorDetails.open) {
      pfpbLocatorReactive.runNow("open-locator", { force: true });
    }
  });

  navState.reactiveTools.set("farmacia-popular", {
    activate: ({ runInitial = true } = {}) => {
      pfpbDisclosure.update();
      pfpbReactive.activate({ runInitial });
      pfpbLocatorReactive.activate({ runInitial: Boolean(locatorDetails?.open && runtime.pfpbManifest) });
    },
    deactivate: () => {
      pfpbReactive.deactivate();
      pfpbLocatorReactive.deactivate();
    },
    runNow: (reason, opts) => {
      pfpbDisclosure.update();
      pfpbReactive.runNow(reason, opts);
    },
    cancel: () => {
      pfpbReactive.cancel();
      pfpbLocatorReactive.cancel();
    },
  });

  bindPresetButtons(panelPfpb, {
    onApply: () => {
      pfpbDisclosure.update();
      pfpbReactive.runNow("preset", { force: false });
    },
  });

  navState.resetHooks.set("farmacia-popular", () => {
    pfpbDisclosure.update();
    for (const chip of panelPfpb?.querySelectorAll?.("[data-preset]") || []) {
      chip.classList.remove("is-active");
      chip.setAttribute("aria-pressed", "false");
    }
    clearResultBox(outPfpb);
    clearResultBox(outPfpbFarm);
  });

  navState.handoffHandlers.set("farmacia-popular", (handoff) => {
    const ind = String(handoff?.indicacao || "").trim();
    const sel = document.getElementById("pfpb-indicacao");
    if (ind && sel && Array.from(sel.options || []).some((opt) => opt.value === ind)) {
      sel.value = ind;
    }
    pfpbDisclosure.update();
  });

  const panelFalta = document.getElementById("panel-falta-sus");
  const formFalta = document.getElementById("form-falta-sus");
  const outFalta = document.getElementById("result-falta-sus");
  const outPcdt = document.getElementById("result-pcdt-checklist");
  const faltaDisclosure = bindProgressiveDisclosure(formFalta);

  const renderPcdtChecklist = (componente, pcdtSlug, pcdtTipo) => {
    if (!outPcdt || !runtime.paramsBundle) return;
    if (componente !== "ceaf_especializado" && !pcdtSlug) {
      clearResultBox(outPcdt);
      return;
    }
    try {
      const res = consultarChecklistLmePcdt(
        {
          pcdt_slug: pcdtSlug || undefined,
          tipo_solicitacao: pcdtTipo || "abertura",
        },
        runtime.paramsBundle,
      );
      clearAndShow(outPcdt, res.total_encontrados > 0 ? "ok" : "warn");
      const pcdtResumoUi = String(res.resumo || "").replace(
        /\((abertura|renovacao)\)/g,
        (_m, tok) => `(${formatEnumLabel("tipo_solicitacao_pcdt", tok).toLocaleLowerCase("pt-BR")})`,
      );
      outPcdt.appendChild(el("p", { class: "result-title" }, pcdtResumoUi));
      outPcdt.appendChild(el("p", { class: "status-note" }, res.aviso_etico));
      const collapseCards = res.checklists.length > 1;
      for (const item of res.checklists) {
        const tipoLabel = formatEnumLabel("tipo_solicitacao_pcdt", item.tipo_solicitacao);
        const card = el("div", { class: "card-subtle" });
        const containerNode = collapseCards
          ? el("details", { class: "legal-details pcdt-card-disclosure" })
          : card;
        if (collapseCards) {
          containerNode.appendChild(
            el(
              "summary",
              {},
              `${item.titulo} (${tipoLabel}) · exames até ${item.validade_exames_meses} meses`,
            ),
          );
          const bodyWrap = el("div", { class: "legal-details-body" });
          bodyWrap.appendChild(card);
          containerNode.appendChild(bodyWrap);
        }
        card.appendChild(el("h4", {}, `${item.titulo} (${tipoLabel})`));
        card.appendChild(
          el(
            "p",
            { class: "status-note" },
            `${item.portaria_oficial} · Validade orientativa de exames: até ${item.validade_exames_meses} meses`,
          ),
        );
        appendList(card, "Documentos base (CEAF)", item.documentos_base_ceaf);
        if (item.tipo_solicitacao === "renovacao") {
          appendList(card, "Documentos para renovação", item.documentos_renovacao);
        } else {
          appendList(card, "Documentos específicos do protocolo", item.documentos_especificos);
          appendList(card, "Laudos e exames previstos na portaria", item.exames_previstos_protocolo);
        }
        appendList(card, "Observações administrativas", item.observacoes_administrativas);
        if (res.aviso_etico) {
          card.appendChild(el("p", { class: "status-note" }, res.aviso_etico));
        }
        const btnRow = el("div", { class: "actions-row no-print" });
        const copyBtn = el("button", { type: "button", class: "btn-secondary" }, "Copiar checklist");
        const copyStatus = el("span", {
          class: "status-note",
          role: "status",
          "aria-live": "polite",
          style: "margin:0;",
        });
        let copyTimer = 0;
        copyBtn.addEventListener("click", async () => {
          const ok = await copyTextToClipboard(item.checklist_imprimivel_texto);
          const msg = ok ? "Copiado!" : "Falha ao copiar";
          copyBtn.textContent = msg;
          copyStatus.textContent = ok
            ? "Checklist copiado para a área de transferência."
            : "Não foi possível copiar o checklist.";
          window.clearTimeout(copyTimer);
          copyTimer = window.setTimeout(() => {
            copyBtn.textContent = "Copiar checklist";
            copyStatus.textContent = "";
          }, 2500);
        });
        const printBtn = el("button", { type: "button", class: "btn-secondary" }, "Imprimir checklist");
        printBtn.addEventListener("click", () => {
          if (typeof window.__saudeBrPcdtPrintCleanup === "function") {
            window.__saudeBrPcdtPrintCleanup();
          }
          if (collapseCards) {
            containerNode.open = true;
          }
          const panelEl = document.getElementById("panel-falta-sus");
          const tempHidden = [];
          const hideTemp = (node) => {
            if (!node || node.classList.contains("no-print")) return;
            node.classList.add("no-print");
            tempHidden.push(node);
          };
          if (panelEl) {
            let cur = card;
            while (cur && cur !== panelEl) {
              const parent = cur.parentElement;
              if (parent) {
                for (const sib of parent.children) {
                  if (sib !== cur) hideTemp(sib);
                }
              }
              cur = parent;
            }
          }
          window.__saudeBrPcdtIsolatedPrint = true;
          const cleanup = () => {
            window.__saudeBrPcdtIsolatedPrint = false;
            for (const node of tempHidden) {
              node.classList.remove("no-print");
            }
            if (window.__saudeBrPcdtPrintCleanup === cleanup) {
              window.__saudeBrPcdtPrintCleanup = null;
            }
          };
          window.__saudeBrPcdtPrintCleanup = cleanup;
          window.addEventListener("afterprint", cleanup, { once: true });
          window.print();
        });
        btnRow.appendChild(copyBtn);
        btnRow.appendChild(printBtn);
        btnRow.appendChild(copyStatus);
        card.appendChild(btnRow);
        outPcdt.appendChild(containerNode);
      }
    } catch (err) {
      renderError(outPcdt, err);
    }
  };

  const runFaltaSus = async ({ isStale = () => false } = {}) => {
    if (!outFalta || !runtime.paramsBundle) return;
    try {
      const componente = document.getElementById("sus-componente")?.value || "nao_sei";
      const pcdtSlug = document.getElementById("sus-pcdt-slug")?.value || "";
      const pcdtTipoEl = document.getElementById("sus-pcdt-tipo");
      const pcdtTipo =
        pcdtTipoEl && !pcdtTipoEl.disabled ? pcdtTipoEl.value || "abertura" : "abertura";
      const grupoCeafEl = document.getElementById("sus-grupo-ceaf");
      const grupoCeaf =
        grupoCeafEl && !grupoCeafEl.disabled
          ? grupoCeafEl.value || "nao_informado"
          : "nao_informado";
      const lmeEl = document.getElementById("sus-lme");
      const possuiLme = Boolean(lmeEl && !lmeEl.disabled && lmeEl.checked);
      const diasLmeEl = document.getElementById("sus-dias-lme");
      const medRaw = (document.getElementById("sus-medicamento")?.value || "").trim();
      const medOuTec = medRaw.length >= 2 ? medRaw : "";
      const custoAnual = validateNumericInput(
        document.getElementById("sus-custo"),
        "Custo anual estimado",
        { min: 0, integer: false, allowEmpty: true, emptyDefault: "0" },
      );
      const rendaSm = validateNumericInput(
        document.getElementById("sus-renda-sm"),
        "Renda familiar em salários mínimos",
        { min: 0, integer: false, allowEmpty: true, emptyDefault: "1" },
      );
      const diasLme =
        diasLmeEl && !diasLmeEl.disabled
          ? validateNumericInput(diasLmeEl, "Dias desde emissão do LME", {
              min: 0,
              max: 730,
              integer: true,
              allowEmpty: true,
              emptyDefault: 0,
            })
          : 0;

      // Atualiza checklist LME/PCDT imediatamente enquanto cruza CONITEC se necessário.
      renderPcdtChecklist(componente, pcdtSlug, pcdtTipo);

      if (medOuTec || pcdtSlug) {
        await ensureManifestLoaded("conitec-pcdts");
        if (isStale()) return;
      }
      if ((medOuTec || pcdtSlug) && !runtime.conitecPcdtsData && runtime.conitecPcdtsManifest) {
        try {
          runtime.conitecPcdtsData = await loadConitecPcdts(runtime.conitecPcdtsManifest, {
            baseUrl: runtime.conitecPcdtsBaseUrl,
          });
        } catch {
          // Índice CONITEC é opcional nesta tela; o roteamento RENAME continua disponível offline.
        }
        if (isStale()) return;
      }
      const res = avaliarAcessoRenameEFaltaSus(
        {
          componente_suspeito: componente,
          grupo_ceaf: grupoCeaf,
          custo_anual_estimado: custoAnual,
          renda_familiar_sm: rendaSm,
          dias_desde_emissao_lme: diasLme,
          consta_na_rename: Boolean(document.getElementById("sus-rename")?.checked),
          possui_registro_anvisa: Boolean(document.getElementById("sus-anvisa")?.checked),
          possui_prescricao_dcb: Boolean(document.getElementById("sus-dcb")?.checked),
          possui_lme_preenchido: possuiLme,
          houve_falta_ou_negativa: Boolean(document.getElementById("sus-falta")?.checked),
          possui_negativa_escrita: Boolean(document.getElementById("sus-neg-escrita")?.checked),
          tratamento_oncologico: Boolean(document.getElementById("sus-onco")?.checked),
          pcdt_slug: pcdtSlug || undefined,
          tipo_solicitacao: pcdtTipo,
          medicamento_ou_tecnologia: medOuTec || undefined,
        },
        runtime.paramsBundle,
        null,
        null,
        runtime.conitecPcdtsData || null,
      );
      if (isStale()) return;
      const humanizeFaltaSusText = (raw) =>
        String(raw ?? "").replace(
          /\b(grupo_1a|grupo_1b|grupo_2|grupo_3|nao_informado)\b/g,
          (tok) => formatEnumLabel("grupo_ceaf", tok),
        );
      clearAndShow(outFalta, res.pendencias?.length ? "warn" : "ok");
      outFalta.appendChild(
        el(
          "p",
          { class: "result-title" },
          humanizeFaltaSusText(res.resumo || res.nome_componente || res.status),
        ),
      );
      const componenteLabel = res.componente_rename
        ? formatEnumLabel("componente_rename", res.componente_rename)
        : humanizeFaltaSusText(res.nome_componente || "-");
      outFalta.appendChild(
        el(
          "p",
          {},
          `Componente: ${componenteLabel} · Ente financiador: ${res.ente_financiador || "-"} · Retirada: ${res.local_retirada || "-"}`,
        ),
      );
      appendList(outFalta, "Documentos exigidos", res.documentos_exigidos || []);
      appendList(outFalta, "Pendências / alertas", res.pendencias || []);
      if (res.checklist_pcdt) {
        outFalta.appendChild(
          el(
            "p",
            { class: "status-note" },
            `Protocolo vinculado: ${res.checklist_pcdt.titulo} (${res.checklist_pcdt.portaria_oficial}).`,
          ),
        );
      }
      if (res.nota_conitec) {
        const notaConitecUi = String(res.nota_conitec).replace(
          /\(status:\s*([^)]+)\)/g,
          (_m, statuses) =>
            `(status: ${String(statuses).replace(
              /\b(vigente|incorporado|nao_incorporado|em_analise|excluido)\b/g,
              (tok) => formatEnumLabel("conitec_status", tok),
            )})`,
        );
        appendNormativeNote(outFalta, notaConitecUi);
      }
      if (Array.isArray(res.conitec_matches) && res.conitec_matches.length > 0) {
        const ulCon = el("ul", { class: "result-list" });
        for (const m of res.conitec_matches) {
          const li = el("li");
          li.appendChild(
            document.createTextNode(
              `${m.titulo} — ${formatEnumLabel("conitec_status", m.status_recomendacao)}${m.portaria_vigente ? ` (${m.portaria_vigente})` : ""}`,
            ),
          );
          if (isSafeGovBrHttpsUrl(m.url_oficial)) {
            li.appendChild(document.createTextNode(" "));
            li.appendChild(
              el(
                "a",
                {
                  href: m.url_oficial,
                  target: "_blank",
                  rel: "noopener noreferrer",
                  "aria-label": `Abrir ${m.titulo} em gov.br (abre em nova aba)`,
                },
                "gov.br ↗",
              ),
            );
          }
          ulCon.appendChild(li);
        }
        outFalta.appendChild(
          el("p", { style: "margin:0.65rem 0 0.25rem;font-weight:700;" }, "Correspondências CONITEC/PCDT"),
        );
        outFalta.appendChild(ulCon);
      }

      const ctasRow = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.75rem;" });
      const lmeLink = el(
        "a",
        { href: "./calendario-lme/", "data-handoff": "calendario-lme" },
        "Abrir Calendário LME/CEAF →",
      );
      lmeLink.addEventListener("click", (ev) => {
        if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
        ev.preventDefault();
        openTool("calendario-lme");
      });
      ctasRow.appendChild(lmeLink);

      const conitecLink = el(
        "a",
        { href: "./conitec-pcdts/", "data-handoff": "conitec-pcdts" },
        "Consultar Índice CONITEC/PCDTs →",
      );
      conitecLink.addEventListener("click", (ev) => {
        if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
        ev.preventDefault();
        navigateWithHandoff("conitec-pcdts", medOuTec ? { consulta: medOuTec } : {});
      });
      ctasRow.appendChild(conitecLink);

      const reqBtn = el(
        "button",
        { type: "button", class: "handoff-link-btn" },
        "Gerar requerimento (Falta SUS / OuvSUS 136) →",
      );
      reqBtn.addEventListener("click", () => {
        navigateWithHandoff("requerimentos", { tipo_modelo: "falta_medicamento_sus" });
      });
      ctasRow.appendChild(reqBtn);
      outFalta.appendChild(ctasRow);
      outFalta.appendChild(
        el(
          "p",
          { class: "status-note no-print", style: "margin-top:0.35rem;" },
          "Aviso de privacidade: não envie protocolo clínico (PCDT) em links compartilhados.",
        ),
      );
    } catch (err) {
      if (!isStale()) {
        clearResultBox(outPcdt);
        renderError(outFalta, err);
      }
    }
  };

  const faltaReactive = registerReactiveTool({
    slug: "falta-sus",
    mode: "hybrid",
    formEl: formFalta,
    debounceMs: 300,
    hybridInstantIds: [
      "sus-componente",
      "sus-grupo-ceaf",
      "sus-custo",
      "sus-renda-sm",
      "sus-dias-lme",
      "sus-pcdt-slug",
      "sus-pcdt-tipo",
      "sus-rename",
      "sus-anvisa",
      "sus-dcb",
      "sus-lme",
      "sus-falta",
      "sus-neg-escrita",
      "sus-onco",
    ],
    hybridDebouncedIds: ["sus-medicamento"],
    startActive: false,
    onRun: ({ isStale }) => {
      faltaDisclosure.update();
      void runFaltaSus({ isStale });
    },
  });

  navState.reactiveTools.set("falta-sus", {
    activate: ({ runInitial = true } = {}) => {
      faltaDisclosure.update();
      faltaReactive.activate({ runInitial });
    },
    deactivate: () => {
      if (typeof window.__saudeBrPcdtPrintCleanup === "function") {
        window.__saudeBrPcdtPrintCleanup();
      }
      faltaReactive.deactivate();
    },
    runNow: (reason, opts) => {
      faltaDisclosure.update();
      faltaReactive.runNow(reason, opts);
    },
    cancel: () => faltaReactive.cancel(),
  });

  bindPresetButtons(panelFalta, {
    onApply: () => {
      faltaDisclosure.update();
      faltaReactive.runNow("preset", { force: false });
    },
  });

  navState.resetHooks.set("falta-sus", () => {
    if (typeof window.__saudeBrPcdtPrintCleanup === "function") {
      window.__saudeBrPcdtPrintCleanup();
    }
    faltaDisclosure.update();
    for (const chip of panelFalta?.querySelectorAll?.("[data-preset]") || []) {
      chip.classList.remove("is-active");
      chip.setAttribute("aria-pressed", "false");
    }
    clearResultBox(outFalta);
    clearResultBox(outPcdt);
  });

  navState.handoffHandlers.set("falta-sus", (handoff) => {
    const slug = String(handoff?.pcdt_slug || "").trim();
    const compSel = document.getElementById("sus-componente");
    const pcdtSel = document.getElementById("sus-pcdt-slug");
    if (slug && pcdtSel && Array.from(pcdtSel.options || []).some((opt) => opt.value === slug)) {
      if (compSel) compSel.value = "ceaf_especializado";
      pcdtSel.value = slug;
      faltaDisclosure.update();
    }
    return undefined;
  });
}

function parseBrlDisplayToFloat(brlText) {
  const cleaned = String(brlText ?? "")
    .replace(/R\$/gi, "")
    .replace(/\s+/g, "")
    .replace(/\./g, "")
    .replace(",", ".");
  const n = Number(cleaned);
  return Number.isFinite(n) ? n : 0;
}

function appendAnsKpiGrid(container, items) {
  if (!Array.isArray(items) || items.length === 0) return;
  const grid = el("div", { class: "ans-kpi-grid" });
  for (const item of items) {
    const cls = ["ans-kpi-card", "kpi-box"];
    if (item.tone === "alert") cls.push("is-alert");
    else if (item.tone === "ok") cls.push("is-ok");
    else if (item.tone === "warn") cls.push("is-warn");
    const card = el("div", { class: cls.join(" ") });
    card.appendChild(el("p", { class: "ans-kpi-label", "data-share-label": "true" }, item.label));
    card.appendChild(el("p", { class: "ans-kpi-value", "data-share-value": "true" }, item.value));
    if (item.sub)
      card.appendChild(el("p", { class: "ans-kpi-sub", "data-share-sub": "true" }, item.sub));
    grid.appendChild(card);
  }
  container.appendChild(grid);
}

function appendAnsRequerimentoCta(container, label, tipoModelo) {
  const row = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.75rem;" });
  const btn = el("button", { type: "button", class: "handoff-link-btn" }, label);
  btn.addEventListener("click", () => {
    navigateWithHandoff("requerimentos", { tipo_modelo: tipoModelo });
  });
  row.appendChild(btn);
  container.appendChild(row);
}

function shouldNotifyReasonGlobal(reason) {
  return (
    !navState.suppressJumpUpdate &&
    reason !== "initial" &&
    reason !== "data-ready" &&
    reason !== "share"
  );
}

function formatPacienteText(raw) {
  return formatPctPtBr(formatCitizenText(raw));
}

function appendAlertBanner(container, text, { warn = false } = {}) {
  if (!text) return;
  container.appendChild(
    el(
      "div",
      {
        class: warn ? "alert-box is-warn" : "alert-box",
        "data-share-highlight": "true",
        role: "note",
      },
      formatPacienteText(text),
    ),
  );
}

function bindSplitReactiveTool({
  slug,
  panelId,
  formId,
  outId,
  runFn,
  onExtraReset = null,
  onAfterPreset = null,
  onAfterRun = null,
}) {
  const panelEl = document.getElementById(panelId);
  const formEl = document.getElementById(formId);
  const outEl = document.getElementById(outId);
  const disclosure = bindProgressiveDisclosure(panelEl);
  const reactive = registerReactiveTool({
    slug,
    mode: "instant",
    formEl,
    startActive: false,
    onRun: ({ reason }) => {
      runFn({
        panelEl,
        formEl,
        outEl,
        reason,
        disclosure,
        notifyJump: shouldNotifyReasonGlobal(reason),
      });
      onAfterRun?.({ panelEl, formEl, outEl, reason });
    },
  });
  navState.reactiveTools.set(slug, {
    activate: ({ runInitial = true } = {}) => {
      disclosure.update();
      reactive.activate({ runInitial });
    },
    deactivate: () => reactive.deactivate(),
    runNow: (reason, opts) => {
      disclosure.update();
      reactive.runNow(reason, opts);
    },
    cancel: () => reactive.cancel(),
  });
  bindPresetButtons(panelEl, {
    onApply: (meta) => {
      disclosure.update();
      onAfterPreset?.(meta);
      reactive.runNow("preset", { force: false });
    },
  });
  navState.resetHooks.set(slug, () => {
    disclosure.update();
    onExtraReset?.();
    for (const chip of panelEl?.querySelectorAll?.("[data-preset]") || []) {
      chip.classList.remove("is-active");
      chip.setAttribute("aria-pressed", "false");
    }
    clearResultBox(outEl);
  });
  return { panelEl, formEl, outEl, disclosure, reactive };
}

const ANS_BAND_LABELS = Object.freeze({
  rn563_10_faixas: [
    "0–18",
    "19–23",
    "24–28",
    "29–33",
    "34–38",
    "39–43",
    "44–48",
    "49–53",
    "54–58",
    "59+",
  ],
  consu6_7_faixas: ["0–17", "18–29", "30–39", "40–49", "50–59", "60–69", "70+"],
});

function wireAns() {
  const panelPlano = document.getElementById("panel-plano-saude");
  const formReaj = document.getElementById("form-ans-reajuste");
  const outReaj = document.getElementById("result-ans-reajuste");
  const planoModeSel = document.getElementById("ans-plano-mode");
  const faixasRegimeSel = document.getElementById("ans-faixas-regime");
  const faixasIdxEl = document.getElementById("ans-faixas-indice");
  const faixasPasteEl = document.getElementById("ans-faixas-valores");
  const faixasApplyBtn = document.getElementById("btn-ans-faixas-apply");
  const planoDisclosure = bindProgressiveDisclosure(panelPlano);
  const bandInputs = Array.from({ length: 10 }, (_, idx) =>
    document.getElementById(`ans-band-${idx + 1}`),
  );
  let syncingBands = false;

  const getActiveBandCount = () =>
    (faixasRegimeSel?.value || "rn563_10_faixas") === "consu6_7_faixas" ? 7 : 10;

  const updateBandLabels = () => {
    const regime = faixasRegimeSel?.value || "rn563_10_faixas";
    const labels = ANS_BAND_LABELS[regime] || ANS_BAND_LABELS.rn563_10_faixas;
    const expected = labels.length;
    if (faixasIdxEl) {
      faixasIdxEl.max = String(expected);
      const rawIdx = String(faixasIdxEl.value ?? "").trim();
      if (/^\d+$/.test(rawIdx) && Number.parseInt(rawIdx, 10) > expected) {
        faixasIdxEl.value = "";
      }
    }
    for (let i = 0; i < 10; i += 1) {
      const lbl = document.getElementById(`ans-band-label-${i + 1}`);
      if (lbl && labels[i]) {
        lbl.textContent = `${i + 1}ª faixa (${labels[i]})`;
      }
    }
  };

  const syncPasteFromBands = () => {
    if (syncingBands || !faixasPasteEl) return;
    const count = getActiveBandCount();
    const vals = bandInputs
      .slice(0, count)
      .map((inp) => String(inp?.value ?? "").trim());
    const hasAny = vals.some((v) => v !== "");
    syncingBands = true;
    try {
      faixasPasteEl.value = hasAny ? vals.join("; ") : "";
    } finally {
      syncingBands = false;
    }
  };

  const syncBandsFromPaste = () => {
    if (syncingBands || !faixasPasteEl) return false;
    const raw = String(faixasPasteEl.value ?? "");
    if (raw.trim() === "") return false;
    const count = getActiveBandCount();
    const parts = raw.split(/;|\r\n|\r|\n/).map((s) => s.trim());
    while (parts.length > 0 && parts[parts.length - 1] === "") {
      parts.pop();
    }
    syncingBands = true;
    try {
      for (let i = 0; i < count; i += 1) {
        const inp = bandInputs[i];
        if (inp) inp.value = parts[i] ?? "";
      }
    } finally {
      syncingBands = false;
    }
    return true;
  };

  for (const inp of bandInputs) {
    inp?.addEventListener("input", syncPasteFromBands);
    inp?.addEventListener("change", syncPasteFromBands);
  }
  faixasPasteEl?.addEventListener("change", () => {
    if (syncBandsFromPaste()) planoReactive.runNow("paste", { force: false });
  });
  faixasPasteEl?.addEventListener("paste", () => {
    window.setTimeout(() => {
      if (syncBandsFromPaste()) planoReactive.runNow("paste", { force: false });
    }, 0);
  });
  faixasApplyBtn?.addEventListener("click", () => {
    if (syncBandsFromPaste()) planoReactive.runNow("paste", { force: false });
  });
  faixasRegimeSel?.addEventListener("change", () => {
    updateBandLabels();
    planoDisclosure.update();
    syncPasteFromBands();
  });
  updateBandLabels();

  const shouldNotifyReason = (reason) =>
    !navState.suppressJumpUpdate &&
    reason !== "initial" &&
    reason !== "data-ready" &&
    reason !== "share";

  const runPlanoSaude = ({ reason = "manual" } = {}) => {
    if (!outReaj || !runtime.paramsBundle) return;
    planoDisclosure.update();
    updateBandLabels();
    const mode = planoModeSel?.value || "reajuste";
    const notifyJump = shouldNotifyReason(reason);
    try {
      if (mode === "faixas") {
        const regime = faixasRegimeSel?.value || "rn563_10_faixas";
        const expected = regime === "consu6_7_faixas" ? 7 : 10;
        const activeBandVals = bandInputs
          .slice(0, expected)
          .map((inp) => String(inp?.value ?? "").trim());
        const filledCount = activeBandVals.filter((v) => v !== "").length;
        if (filledCount < expected && reason !== "submit") {
          clearAndShow(outReaj, "neutral", { notifyJump });
          outReaj.appendChild(
            el(
              "p",
              { class: "result-title" },
              `Preencha as ${expected} faixas etárias (${filledCount}/${expected} preenchidas)`,
            ),
          );
          outReaj.appendChild(
            el(
              "p",
              { class: "status-note" },
              'Informe os valores mensais em reais ou abra "Colar lista separada por ;" para importar de uma vez.',
            ),
          );
          return;
        }
        const valoresFaixas = activeBandVals.map((raw, idx) => {
          const parsed = parseBrDecimal(raw);
          if (!parsed) {
            throw new Error(`Informe o valor mensal da ${idx + 1}ª faixa em R$.`);
          }
          return parsed;
        });
        const payload = {
          regime,
          valores_faixas: valoresFaixas,
          reajuste_por_idade_aplicado: Boolean(document.getElementById("ans-reaj-idade")?.checked),
        };
        const idxVal = readOptionalNonNegIntInput("ans-faixas-indice", "Faixa atual", null);
        const idadeVal = readOptionalNonNegIntInput("ans-idade", "Idade do beneficiário", null);
        const preVal = readOptionalNonNegIntInput(
          "ans-faixas-anos-pre",
          "Anos no plano pré-2004",
          null,
        );
        if (idxVal !== null) payload.faixa_atual_indice = idxVal;
        if (idadeVal !== null) payload.idade_beneficiario = idadeVal;
        if (regime === "consu6_7_faixas" && preVal !== null) {
          payload.anos_no_plano_pre2004 = preVal;
        }

        const res = auditarFaixasEtariasAns(payload, runtime.paramsBundle);
        const hasViolation = Boolean(res.violacoes_detectadas?.length);
        clearAndShow(
          outReaj,
          res.status === "regular" ? "ok" : hasViolation ? "alert" : "warn",
          { notifyJump },
        );
        outReaj.appendChild(el("p", { class: "result-title" }, formatPctPtBr(res.resumo)));
        const lastRow = res.tabela_faixas?.[res.tabela_faixas.length - 1] || null;
        const centsVals = valoresFaixas.map((v) => toCents(v));
        const v1Cents = centsVals[0];
        const vLastCents = centsVals[centsVals.length - 1];
        const maxRazaoCents = toCents(res.limite_razao_ultima_primeira);
        const overRatio = vLastCents * 100n > v1Cents * maxRazaoCents;
        const tetoLastCents = toCents(parseBrDecimal(extractBrlInputValue(res.teto_ultima_faixa_brl)));
        appendAnsKpiGrid(outReaj, [
          {
            label: "Teto ANS (última faixa)",
            value: res.teto_ultima_faixa_brl || "—",
            sub: regime === "consu6_7_faixas" ? "CONSU nº 6 (7 faixas)" : "RN 563 (10 faixas)",
          },
          {
            label: "Aplicado (última faixa)",
            value: lastRow?.valor_informado_brl || "—",
            tone: hasViolation ? "alert" : "ok",
          },
          {
            label: "Diferença/mês",
            value: res.excesso_mensal_estimado_brl || "R$ 0,00",
            sub: `${res.excesso_anual_estimado_brl || "R$ 0,00"}/ano`,
            tone: res.excesso_mensal_estimado_brl !== "R$ 0,00" ? "alert" : "ok",
          },
          {
            label: "Razão última/1ª — máx. 6×",
            value: `${formatDecimalPtBr(res.razao_ultima_primeira)}×`,
            sub: `Limite: ${formatDecimalPtBr(res.limite_razao_ultima_primeira)}×`,
            tone: overRatio ? "alert" : "ok",
          },
        ]);

        if (res.variacao_1a_7a_pct !== null && res.variacao_7a_10a_pct !== null) {
          outReaj.appendChild(
            el(
              "p",
              { class: "status-note" },
              `Variação geométrica 1ª→7ª: ${formatDecimalPtBr(res.variacao_1a_7a_pct)}% · 7ª→10ª: ${formatDecimalPtBr(res.variacao_7a_10a_pct)}%`,
            ),
          );
        }

        if (res.tabela_faixas?.length) {
          const barsWrap = el("div", {
            class: "ans-band-bars",
            role: "list",
            "aria-label": "Comparação visual de valores por faixa etária",
          });
          const numVals = res.tabela_faixas.map((r) => parseBrlDisplayToFloat(r.valor_informado_brl));
          const maxVal = Math.max(1, ...numVals);
          res.tabela_faixas.forEach((row, idx) => {
            const valFloat = numVals[idx];
            const rowCents = centsVals[idx] ?? 0n;
            const widthPct = Math.max(4, Math.min(100, Math.round((valFloat / maxVal) * 100)));
            const isOverCeiling =
              idx === res.tabela_faixas.length - 1 && rowCents > tetoLastCents;
            const isDrop = idx > 0 && rowCents < (centsVals[idx - 1] ?? 0n);
            const isOver = isOverCeiling || isDrop;
            const barRow = el("div", {
              class: `ans-band-bar-row ${isOver ? "is-over-limit" : "is-regular"}`,
              role: "listitem",
            });
            barRow.appendChild(
              el("span", { class: "ans-band-bar-label" }, `${row.indice}ª (${row.rotulo})`),
            );
            const track = el("div", { class: "ans-band-bar-track", "aria-hidden": "true" });
            const fill = el("div", {
              class: "ans-band-bar-fill",
              style: `width:${widthPct}%`,
            });
            track.appendChild(fill);
            barRow.appendChild(track);
            const varText =
              row.variacao_anterior_pct != null
                ? ` (${formatDecimalPtBr(row.variacao_anterior_pct)}%)`
                : "";
            const meta = el(
              "span",
              { class: "ans-band-bar-meta" },
              `${row.valor_informado_brl}${varText}`,
            );
            if (isOver) {
              meta.appendChild(
                el(
                  "span",
                  { class: "ans-band-bar-flag" },
                  isOverCeiling ? " · acima do limite" : " · queda",
                ),
              );
            }
            barRow.appendChild(meta);
            barsWrap.appendChild(barRow);
          });
          outReaj.appendChild(barsWrap);
        }

        appendList(
          outReaj,
          "Violações ou alertas detectados",
          (res.violacoes_detectadas || []).map(formatAnsLine),
        );
        if (res.tabela_faixas?.length) {
          const wrap = el("div", { class: "table-wrap" });
          const table = el("table");
          const thead = el("thead");
          const hr = el("tr");
          for (const h of ["#", "Faixa", "Valor", "Var. ant.", "Razão 1ª", "Teto / Excesso"]) {
            hr.appendChild(el("th", { scope: "col" }, h));
          }
          thead.appendChild(hr);
          table.appendChild(thead);
          const tbody = el("tbody");
          for (const row of res.tabela_faixas) {
            const tr = el("tr");
            tr.appendChild(el("td", {}, String(row.indice)));
            tr.appendChild(el("td", {}, row.rotulo));
            tr.appendChild(el("td", {}, row.valor_informado_brl));
            tr.appendChild(
              el(
                "td",
                {},
                row.variacao_anterior_pct != null
                  ? `${formatDecimalPtBr(row.variacao_anterior_pct)}%`
                  : "—",
              ),
            );
            tr.appendChild(el("td", {}, `${formatDecimalPtBr(row.razao_sobre_primeira)}×`));
            tr.appendChild(
              el(
                "td",
                {},
                row.teto_legal_referencia_brl
                  ? `${row.teto_legal_referencia_brl} (+${row.excesso_mensal_brl})`
                  : "—",
              ),
            );
            tbody.appendChild(tr);
          }
          table.appendChild(tbody);
          wrap.appendChild(table);
          outReaj.appendChild(wrap);
        }
        if (hasViolation) {
          appendAnsRequerimentoCta(outReaj, "Gerar roteiro de NIP na ANS →", "nip_ans");
        }
        return;
      }

      const pctRaw = String(document.getElementById("ans-pct")?.value ?? "").trim();
      if (pctRaw === "") {
        if (reason !== "submit") {
          clearResultBox(outReaj);
          return;
        }
        throw new Error("Informe o percentual de reajuste aplicado (%).");
      }
      const payload = {
        tipo_plano: document.getElementById("ans-tipo")?.value || "individual_familiar",
        periodo_referencia: document.getElementById("ans-periodo")?.value || "2026-2027",
        percentual_aplicado: parseBrDecimal(pctRaw),
        reajuste_por_idade_aplicado: Boolean(document.getElementById("ans-reaj-idade")?.checked),
      };
      const idadeVal = readOptionalNonNegIntInput("ans-idade", "Idade do beneficiário", null);
      if (idadeVal !== null) payload.idade_beneficiario = idadeVal;
      let f1 = "";
      let f10 = "";
      if (payload.reajuste_por_idade_aplicado) {
        f1 = parseBrDecimal(document.getElementById("ans-f1")?.value || "");
        f10 = parseBrDecimal(document.getElementById("ans-f10")?.value || "");
        if (f1) payload.valor_primeira_faixa = f1;
        if (f10) payload.valor_decima_faixa = f10;
      }
      const res = auditarReajustePlanoSaude(payload, runtime.paramsBundle);
      const hasViolation = Boolean(res.violacoes_detectadas?.length);
      const tone = res.status === "regular" ? "ok" : hasViolation ? "alert" : "warn";
      clearAndShow(outReaj, tone, { notifyJump });
      outReaj.appendChild(
        el("p", { class: "result-title" }, formatPctPtBr(res.resumo || `Status: ${res.status}`)),
      );
      const excNum = res.excesso_sobre_teto_pp != null ? Number(res.excesso_sobre_teto_pp) : null;
      const diffLabel =
        excNum !== null
          ? excNum > 0
            ? `+${formatDecimalPtBr(res.excesso_sobre_teto_pp)} p.p.`
            : "0,00 p.p."
          : "N/A (coletivo)";
      let razao10Over = false;
      if (f1 && f10) {
        razao10Over = toCents(f10) > toCents(f1) * 6n;
      }
      appendAnsKpiGrid(outReaj, [
        {
          label: "Teto ANS",
          value: res.teto_ans_pct != null ? `${formatDecimalPtBr(res.teto_ans_pct)}%` : "Sem teto",
          sub:
            res.tipo_plano === "individual_familiar"
              ? res.periodo_referencia
              : "Exige demonstração atuarial",
        },
        {
          label: "Aplicado",
          value: `${formatDecimalPtBr(res.percentual_aplicado)}%`,
          tone: hasViolation ? "alert" : "ok",
        },
        {
          label: "Excesso s/ teto",
          value: diffLabel,
          sub:
            excNum === null
              ? "Sem teto numérico ANS"
              : excNum > 0
                ? "Acima do teto legal"
                : "Dentro do esperado",
          tone:
            excNum === null
              ? hasViolation
                ? "warn"
                : undefined
              : excNum > 0
                ? "alert"
                : "ok",
        },
        {
          label: "Razão última/1ª — máx. 6×",
          value: res.razao_10a_1a != null ? `${formatDecimalPtBr(res.razao_10a_1a)}×` : "—",
          sub: res.razao_10a_1a != null ? "Limite RN 563: 6,0×" : "Informe 1ª e 10ª faixas",
          tone: res.razao_10a_1a == null ? undefined : razao10Over ? "alert" : "ok",
        },
      ]);
      appendList(
        outReaj,
        "Violações ou alertas detectados",
        (res.violacoes_detectadas || []).map(formatAnsLine),
      );
      appendNormativeNote(outReaj, res.nota_fiscalizacao_ans);
      if (hasViolation) {
        appendAnsRequerimentoCta(outReaj, "Gerar roteiro de NIP na ANS →", "nip_ans");
      }
    } catch (err) {
      renderError(outReaj, err);
    }
  };

  const planoReactive = registerReactiveTool({
    slug: "plano-saude",
    mode: "instant",
    formEl: formReaj,
    startActive: false,
    onRun: ({ reason }) => runPlanoSaude({ reason }),
  });
  navState.reactiveTools.set("plano-saude", {
    activate: ({ runInitial = true } = {}) => {
      planoDisclosure.update();
      updateBandLabels();
      planoReactive.activate({ runInitial });
    },
    deactivate: () => planoReactive.deactivate(),
    runNow: (reason, opts) => {
      planoDisclosure.update();
      updateBandLabels();
      planoReactive.runNow(reason, opts);
    },
    cancel: () => planoReactive.cancel(),
  });
  bindPresetButtons(panelPlano, {
    onApply: () => {
      planoDisclosure.update();
      updateBandLabels();
      syncPasteFromBands();
      planoReactive.runNow("preset", { force: false });
    },
  });
  navState.handoffHandlers.set("plano-saude-sync-paste", () => {
    updateBandLabels();
    syncPasteFromBands();
  });
  navState.resetHooks.set("plano-saude", () => {
    planoDisclosure.update();
    updateBandLabels();
    if (faixasPasteEl) faixasPasteEl.value = "";
    for (const chip of panelPlano?.querySelectorAll?.("[data-preset]") || []) {
      chip.classList.remove("is-active");
      chip.setAttribute("aria-pressed", "false");
    }
    clearResultBox(outReaj);
  });


  const ADI_7265_LABELS = [
    "Prescrição por médico ou dentista habilitado",
    "Inexistência de negativa expressa da ANS ou PAR pendente",
    "Ausência de alternativa terapêutica adequada no Rol ANS",
    "Eficácia e segurança apoiadas em evidência científica de alto nível",
    "Registro válido do medicamento/tecnologia na ANVISA",
  ];

  const panelPrazos = document.getElementById("panel-prazos-rol-ans");
  const formPrazos = document.getElementById("form-ans-prazos");
  const outPrazos = document.getElementById("result-ans-prazos");
  const ansDemandaSel = document.getElementById("ans-demanda");
  const ansAdiFieldset = document.getElementById("ans-adi-fieldset");
  const ansAdiHint = document.getElementById("ans-adi-hint");
  const ADI_EXTRA_ONLY_IDS = [
    "ans-adi-sem-negativa",
    "ans-adi-sem-alt",
    "ans-adi-evidencia",
    "ans-adi-anvisa",
  ];
  const syncAdiFieldsetState = () => {
    const tipo = ansDemandaSel?.value || "prazo_atendimento";
    const isExtraRol = tipo === "negativa_fora_do_rol";
    const isInRolNeg = tipo === "negativa_cobertura_rol";
    if (ansAdiFieldset) {
      ansAdiFieldset.hidden = !isExtraRol && !isInRolNeg;
      ansAdiFieldset.classList.toggle("is-inactive", !isExtraRol);
    }
    for (const id of ADI_EXTRA_ONLY_IDS) {
      const box = document.getElementById(id);
      if (box) {
        box.disabled = !isExtraRol;
        const lbl = box.closest?.(".is-adi-extra-only");
        if (lbl) lbl.hidden = !isExtraRol;
      }
    }
    if (ansAdiHint) {
      ansAdiHint.textContent = isExtraRol
        ? "Avalie os 5 critérios cumulativos exigidos pelo STF (ADI 7.265) para cobertura fora do Rol ANS."
        : isInRolNeg
          ? "Para negativa de item no Rol ANS, apenas a prescrição habilitada é avaliada aqui; os 4 critérios exclusivamente extra-rol estão ocultos."
          : "Para análise de prazo de atendimento (RN 566), os critérios extra-rol não são necessários.";
    }
    const segHintEl = document.getElementById("ans-prazos-seg-hint");
    if (segHintEl) {
      const tussVal = (document.getElementById("ans-prazos-tuss")?.value || "").trim();
      const segVal = document.getElementById("ans-prazos-seg")?.value || "nao_informada";
      segHintEl.hidden = Boolean(tussVal) || segVal === "nao_informada";
    }
  };
  ansDemandaSel?.addEventListener("change", syncAdiFieldsetState);
  document.getElementById("ans-prazos-tuss")?.addEventListener("input", syncAdiFieldsetState);
  document.getElementById("ans-prazos-seg")?.addEventListener("change", syncAdiFieldsetState);
  navState.resetHooks.set("ans-adi", syncAdiFieldsetState);
  syncAdiFieldsetState();

  const runAnsPrazos = async ({ isStale = () => false, reason = "manual" } = {}) => {
    if (!outPrazos || !runtime.paramsBundle) return;
    syncAdiFieldsetState();
    const notifyJump = shouldNotifyReason(reason);
    try {
      const espera = readOptionalNonNegIntInput("ans-espera", "Dias úteis de espera", 0);
      const semResp = readOptionalNonNegIntInput(
        "ans-sem-resp",
        "Dias úteis sem resposta da operadora",
        0,
      );
      const tipoDemanda = document.getElementById("ans-demanda")?.value || "prazo_atendimento";
      const codigoTuss = (document.getElementById("ans-prazos-tuss")?.value || "").trim();
      const segPlano = document.getElementById("ans-prazos-seg")?.value || "nao_informada";

      if (codigoTuss.length >= 2) {
        await ensureManifestLoaded("rol-ans");
        if (isStale()) return;
      }
      if (codigoTuss.length >= 2 && runtime.rolAnsManifest && !runtime.rolAnsData) {
        try {
          runtime.rolAnsData = await loadRolAns(runtime.rolAnsManifest, {
            baseUrl: runtime.rolAnsBaseUrl,
          });
        } catch {
          // Conferência no índice offline do Rol ANS é opcional; prazos e ADI 7.265 seguem disponíveis.
        }
        if (isStale()) return;
      }

      const res = avaliarPrazosECoberturaAns(
        {
          categoria_atendimento: document.getElementById("ans-cat")?.value || "consulta_especialidade",
          tipo_demanda: tipoDemanda,
          dias_uteis_espera: espera,
          dias_uteis_sem_resposta_operadora: semResp,
          plano_segmentacao_compativel: Boolean(document.getElementById("ans-seg-ok")?.checked),
          carencia_cumprida: Boolean(document.getElementById("ans-carencia-ok")?.checked),
          prescricao_profissional_habilitado: Boolean(
            document.getElementById("ans-adi-prescricao")?.checked,
          ),
          sem_negativa_expressa_ou_par_ans: Boolean(
            document.getElementById("ans-adi-sem-negativa")?.checked,
          ),
          sem_alternativa_adequada_no_rol: Boolean(
            document.getElementById("ans-adi-sem-alt")?.checked,
          ),
          evidencia_cientifica_alto_nivel: Boolean(
            document.getElementById("ans-adi-evidencia")?.checked,
          ),
          registro_anvisa: Boolean(document.getElementById("ans-adi-anvisa")?.checked),
          codigo_tuss_ou_procedimento: codigoTuss || undefined,
          segmentacao_plano: segPlano,
        },
        runtime.paramsBundle,
        null,
        null,
        runtime.rolAnsData || null,
      );
      if (isStale()) return;
      const tone =
        res.prazo_rn566_excedido || res.prazo_rn623_excedido
          ? "alert"
          : res.status === "nao_aplicavel" || res.status === "elegivel_com_ressalvas"
            ? "warn"
            : "ok";
      clearAndShow(outPrazos, tone, { notifyJump });
      outPrazos.appendChild(el("p", { class: "result-title" }, res.resumo || `Status: ${res.status}`));

      const verif = res.rol_ans_verificacao;
      const showAdi =
        res.status !== "nao_aplicavel" &&
        (tipoDemanda === "negativa_fora_do_rol" ||
          Boolean(
            verif &&
              verif.fonte_dados !== "catalogo_nao_baixado" &&
              !verif.encontrado_no_rol,
          ));

      const kpis = [
        {
          label: "Prazo RN 566",
          value:
            res.prazo_maximo_rn566_dias_uteis === 0
              ? "Imediato"
              : `${res.prazo_maximo_rn566_dias_uteis ?? "-"} d.u.`,
          sub: res.prazo_rn566_excedido ? "Prazo excedido" : "Limite legal",
          tone: res.prazo_rn566_excedido ? "alert" : "ok",
        },
        {
          label: "Resposta RN 623",
          value:
            res.prazo_resposta_rn623_dias_uteis === 0
              ? "Imediata"
              : `${res.prazo_resposta_rn623_dias_uteis ?? "-"} d.u.`,
          sub: res.prazo_rn623_excedido ? "Sem resposta no prazo" : "Prazo da operadora",
          tone: res.prazo_rn623_excedido ? "alert" : "ok",
        },
        {
          label: "Espera informada",
          value: `${espera} d.u.`,
          sub: semResp > 0 ? `${semResp} d.u. sem resposta` : "Sem atraso de resposta informado",
        },
      ];
      if (showAdi && typeof res.criterios_adi7265_atendidos === "number") {
        kpis.push({
          label: "ADI 7.265 / STF",
          value: `${res.criterios_adi7265_atendidos}/5`,
          sub: res.criterios_adi7265_atendidos === 5 ? "Todos atendidos" : "Requisitos pendentes",
          tone: res.criterios_adi7265_atendidos === 5 ? "ok" : "warn",
        });
      }
      appendAnsKpiGrid(outPrazos, kpis);

      if (verif) {
        if (verif.encontrado_no_rol && verif.procedimento_principal) {
          const p = verif.procedimento_principal;
          const compatText =
            verif.compativel_com_segmentacao === true
              ? " · compatível com a segmentação informada"
              : verif.compativel_com_segmentacao === false
                ? " · incompatível com a segmentação informada"
                : "";
          const dutText = p.dut ? ` · DUT ${p.dut}` : " · sem DUT específica";
          outPrazos.appendChild(
            el(
              "p",
              { class: "status-note" },
              `Rol ANS: ${p.codigo_tuss || "sem TUSS"} — ${p.procedimento} (segmentações: ${(p.segmentacoes || []).join(", ") || "-"}${dutText}${compatText}).`,
            ),
          );
        } else if (verif.fonte_dados === "catalogo_nao_baixado") {
          const adiFallbackSuffix = showAdi
            ? "os prazos RN 566/623 e critérios da ADI 7.265 foram avaliados normalmente."
            : "os prazos RN 566/623 foram avaliados normalmente.";
          outPrazos.appendChild(
            el(
              "p",
              { class: "status-note" },
              `Conferência no Rol ANS indisponível neste ambiente para "${verif.termo_consultado}"; ${adiFallbackSuffix}`,
            ),
          );
        } else {
          outPrazos.appendChild(
            el(
              "p",
              { class: "status-note" },
              `Procedimento "${verif.termo_consultado}" não localizado no índice offline do Rol ANS consultado.`,
            ),
          );
        }
      }

      appendList(outPrazos, "Enquadramento e direitos", res.direitos || []);
      appendList(outPrazos, "Ressalvas e encaminhamento", res.ressalvas || []);

      if (showAdi) {
        if (tipoDemanda !== "negativa_fora_do_rol") {
          outPrazos.appendChild(
            el(
              "p",
              { class: "status-note" },
              'Procedimento não localizado no Rol ANS: para marcar e avaliar os 5 critérios da ADI 7.265, altere "Tipo de análise" para "Negativa fora do Rol — ADI 7.265".',
            ),
          );
        }
        const pendentesSet = new Set(res.criterios_adi7265_pendentes || []);
        const atendidosLabels = ADI_7265_LABELS.filter((label) => !pendentesSet.has(label));
        if (atendidosLabels.length > 0 || tipoDemanda === "negativa_fora_do_rol") {
          appendList(outPrazos, "Critérios ADI 7.265 atendidos", atendidosLabels);
        }
        appendList(outPrazos, "Critérios ADI 7.265 pendentes", res.criterios_adi7265_pendentes || []);
      }

      const ctas = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.75rem;" });
      const negBtn = el(
        "button",
        { type: "button", class: "handoff-link-btn" },
        "Pedir negativa por escrito (RN 623) →",
      );
      negBtn.addEventListener("click", () => {
        navigateWithHandoff("requerimentos", { tipo_modelo: "negativa_escrita_rn623" });
      });
      const nipBtn = el(
        "button",
        { type: "button", class: "handoff-link-btn" },
        "Gerar roteiro de NIP na ANS →",
      );
      nipBtn.addEventListener("click", () => {
        navigateWithHandoff("requerimentos", { tipo_modelo: "nip_ans" });
      });
      ctas.appendChild(negBtn);
      ctas.appendChild(nipBtn);
      outPrazos.appendChild(ctas);

      appendNormativeNote(outPrazos, res.nota_fiscalizacao_ans);
    } catch (err) {
      if (!isStale()) renderError(outPrazos, err);
    }
  };

  const prazosReactive = registerReactiveTool({
    slug: "prazos-rol-ans",
    mode: "hybrid",
    formEl: formPrazos,
    debounceMs: 300,
    hybridInstantIds: [
      "ans-demanda",
      "ans-cat",
      "ans-espera",
      "ans-sem-resp",
      "ans-prazos-seg",
      "ans-seg-ok",
      "ans-carencia-ok",
      "ans-adi-prescricao",
      "ans-adi-sem-negativa",
      "ans-adi-sem-alt",
      "ans-adi-evidencia",
      "ans-adi-anvisa",
    ],
    hybridDebouncedIds: ["ans-prazos-tuss"],
    startActive: false,
    onRun: ({ isStale, reason }) => {
      void runAnsPrazos({ isStale, reason });
    },
  });
  let rolLookupReactive = null;
  navState.reactiveTools.set("prazos-rol-ans", {
    activate: ({ runInitial = true } = {}) => {
      syncAdiFieldsetState();
      prazosReactive.activate({ runInitial });
      rolLookupReactive?.activate?.({ runInitial: false });
    },
    deactivate: () => {
      prazosReactive.deactivate();
      rolLookupReactive?.deactivate?.();
    },
    runNow: (reason, opts) => {
      syncAdiFieldsetState();
      prazosReactive.runNow(reason, opts);
    },
    cancel: () => {
      prazosReactive.cancel();
      rolLookupReactive?.cancel?.();
    },
  });
  bindPresetButtons(panelPrazos, {
    onApply: () => {
      syncAdiFieldsetState();
      prazosReactive.runNow("preset", { force: false });
    },
  });
  navState.resetHooks.set("prazos-rol-ans", () => {
    syncAdiFieldsetState();
    rolLookupReactive?.cancel?.();
    for (const chip of panelPrazos?.querySelectorAll?.("[data-preset]") || []) {
      chip.classList.remove("is-active");
      chip.setAttribute("aria-pressed", "false");
    }
    clearResultBox(outPrazos);
    clearResultBox(document.getElementById("result-ans-rol"));
  });

  const portModoSel = document.getElementById("ans-modo");
  const portAnosEl = document.getElementById("ans-anos");
  const portProcEl = document.getElementById("ans-proc-car");
  const portDiasEl = document.getElementById("ans-dias-cont");
  const portAdimpChk = document.getElementById("ans-adimplente");
  const portDescredChk = document.getElementById("ans-descred");
  const portPerdaChk = document.getElementById("ans-perda");

  portDescredChk?.addEventListener("change", () => {
    if (portDescredChk.checked && portPerdaChk?.checked) {
      portPerdaChk.checked = false;
    }
  });
  portPerdaChk?.addEventListener("change", () => {
    if (portPerdaChk.checked && portDescredChk?.checked) {
      portDescredChk.checked = false;
    }
  });

  const { disclosure: portDisclosure, reactive: portReactive } = bindSplitReactiveTool({
    slug: "carencias-portabilidade-ans",
    panelId: "panel-carencias-portabilidade-ans",
    formId: "form-ans-portab",
    outId: "result-ans-portab",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const modo = portModoSel?.value || "portabilidade";
        const anosVal =
          modo === "portabilidade"
            ? Number(
                validateNumericInput(portAnosEl, "Anos no plano de origem", {
                  min: 0,
                  max: 60,
                  integer: false,
                  allowEmpty: true,
                  emptyDefault: "0",
                }),
              )
            : 2;
        const diasVal =
          modo === "carencia"
            ? validateNumericInput(portDiasEl, "Dias desde contratação", {
                min: 0,
                max: 1500,
                integer: true,
                allowEmpty: true,
                emptyDefault: 0,
              })
            : 30;
        const res = avaliarCarenciasEPortabilidadeAns(
          {
            modo,
            anos_no_plano_origem: anosVal,
            tipo_procedimento_carencia: portProcEl?.value || "geral_ambulatorial_hospitalar",
            dias_desde_contratacao: diasVal,
            horas_desde_contratacao: modo === "carencia" ? diasVal * 24 : 48,
            plano_ativo_e_adimplente: Boolean(portAdimpChk?.checked),
            descredenciamento_hospital_rn585:
              modo === "portabilidade" && Boolean(portDescredChk?.checked),
            perda_vinculo_ou_extincao: modo === "portabilidade" && Boolean(portPerdaChk?.checked),
          },
          runtime.paramsBundle,
        );
        const isOk = res.elegivel === true || res.status === "carencia_cumprida";
        clearAndShow(outEl, isOk ? "ok" : "warn", { notifyJump });
        if (!isOk) {
          appendAlertBanner(
            outEl,
            modo === "carencia"
              ? "Teto legal de carência ainda não cumprido com o prazo informado — urgência e emergência têm limite de 24 horas."
              : "Há pendência(s) para exercer a portabilidade de carências — confira os requisitos abaixo.",
            { warn: true },
          );
        }
        outEl.appendChild(
          el("p", { class: "result-title" }, formatPacienteText(res.resumo || `Status: ${res.status}`)),
        );
        const kpis =
          modo === "carencia"
            ? [
                {
                  label: "Teto legal",
                  value: res.carencia_maxima_legal || "—",
                  sub: "Lei nº 9.656/1998",
                },
                {
                  label: "Dias informados",
                  value: `${diasVal} dia(s)`,
                  tone: isOk ? "ok" : "warn",
                },
                {
                  label: "Situação",
                  value: isOk ? "Cumprida" : "Em curso",
                  tone: isOk ? "ok" : "warn",
                },
              ]
            : [
                {
                  label: "Situação",
                  value: isOk ? "Elegível" : "Com pendência",
                  tone: isOk ? "ok" : "warn",
                },
                {
                  label: "Permanência",
                  value: `${formatDecimalPtBr(String(anosVal))} ano(s)`,
                  sub:
                    res.permanencia_minima_exigida_anos !== null &&
                    res.permanencia_minima_exigida_anos !== undefined
                      ? `Mínimo: ${res.permanencia_minima_exigida_anos} ano(s)`
                      : "Regra especial",
                },
                {
                  label: "Faixa de preço",
                  value: res.exige_faixa_preco_compativel ? "Exige compatível" : "Dispensada",
                  sub: res.exige_faixa_preco_compativel ? "RN 438/2018" : "Portabilidade especial",
                },
              ];
        appendAnsKpiGrid(outEl, kpis);
        appendList(
          outEl,
          "Critérios atendidos",
          (res.criterios_atendidos || []).map(formatPacienteText),
        );
        appendList(outEl, "Pendências", (res.pendencias || []).map(formatPacienteText));
        if (modo === "carencia" && !isOk) {
          const urgRow = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.75rem;" });
          const urgBtn = el(
            "button",
            { type: "button", class: "handoff-link-btn" },
            "Ver regra de urgência/emergência em carência →",
          );
          urgBtn.addEventListener("click", () => openTool("urgencia-carencia-ans"));
          urgRow.appendChild(urgBtn);
          outEl.appendChild(urgRow);
        }
        appendVersionNote(outEl, res);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  navState.handoffHandlers.set("carencias-portabilidade-ans", (handoff) => {
    if (handoff?.modo && portModoSel) {
      const val = String(handoff.modo);
      if (Array.from(portModoSel.options || []).some((opt) => opt.value === val)) {
        portModoSel.value = val;
      }
    }
    if (portDescredChk && Object.hasOwn(handoff || {}, "descredenciamento_hospital_rn585")) {
      portDescredChk.checked = Boolean(handoff.descredenciamento_hospital_rn585);
    }
    if (portPerdaChk && Object.hasOwn(handoff || {}, "perda_vinculo_ou_extincao")) {
      portPerdaChk.checked = Boolean(handoff.perda_vinculo_ou_extincao);
    }
    portDisclosure.update();
    return undefined;
  });

  const formRol = document.getElementById("form-ans-rol");
  const outRol = document.getElementById("result-ans-rol");
  const runAnsRol = async ({ isStale = () => false, force = false } = {}) => {
    if (!outRol) return;
    const consulta = (document.getElementById("ans-rol-consulta")?.value || "").trim();
    if (consulta.length < 2) {
      if (!force) {
        clearResultBox(outRol);
        return;
      }
    }
    try {
      const segmentacao = document.getElementById("ans-rol-seg")?.value || "todas";
      const apenasDut = Boolean(document.getElementById("ans-rol-dut")?.checked);
      if (consulta.length >= 2) {
        await ensureManifestLoaded("rol-ans");
        if (isStale()) return;
      }
      if (consulta.length >= 2 && runtime.rolAnsManifest && !runtime.rolAnsData) {
        runtime.rolAnsData = await loadRolAns(runtime.rolAnsManifest, {
          baseUrl: runtime.rolAnsBaseUrl,
        });
        if (isStale()) return;
      }
      const res = consultarRolAnsTuss(
        {
          consulta,
          segmentacao,
          apenas_com_dut: apenasDut,
          limite: 25,
        },
        runtime.rolAnsData || null,
        runtime.paramsBundle,
      );
      if (isStale()) return;
      clearAndShow(outRol, res.total_encontrados > 0 ? "ok" : "warn");
      const rolResumoUi =
        res.fonte_dados === "catalogo_nao_baixado"
          ? "Índice offline do Rol ANS/TUSS ainda não está disponível neste ambiente. Consulte o Rol oficial no portal da ANS em gov.br ou avalie os critérios da ADI 7.265."
          : res.resumo;
      outRol.appendChild(el("p", { class: "result-title" }, rolResumoUi));
      if (res.procedimentos?.length) {
        const wrap = el("div", { class: "table-wrap" });
        const table = el("table");
        const thead = el("thead");
        const hr = el("tr");
        for (const h of ["TUSS", "Procedimento", "Segmentações", "DUT", "Grupo"]) {
          hr.appendChild(el("th", { scope: "col" }, h));
        }
        thead.appendChild(hr);
        table.appendChild(thead);
        const tbody = el("tbody");
        for (const p of res.procedimentos) {
          const tr = el("tr");
          tr.appendChild(el("td", {}, p.codigo_tuss || "-"));
          tr.appendChild(el("td", {}, p.procedimento || "-"));
          tr.appendChild(el("td", {}, (p.segmentacoes || []).join(", ") || "-"));
          tr.appendChild(el("td", {}, p.dut ? `DUT ${p.dut}` : "—"));
          tr.appendChild(el("td", {}, p.grupo || "-"));
          tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        wrap.appendChild(table);
        outRol.appendChild(wrap);
      }
      appendCitations(outRol, res.citacoes);
    } catch (err) {
      if (!isStale()) renderError(outRol, err);
    }
  };
  rolLookupReactive = registerReactiveTool({
    slug: "prazos-rol-ans-lookup",
    mode: "debounced",
    formEl: formRol,
    debounceMs: 300,
    startActive: false,
    guard: () => (document.getElementById("ans-rol-consulta")?.value || "").trim().length >= 2,
    onClear: () => clearResultBox(outRol),
    onRun: ({ reason, isStale }) => {
      void runAnsRol({ isStale, force: reason === "submit" });
    },
  });

  const toneForAnsStatus = (status) => {
    if (status === "regular" || status === "direito_configurado") return "ok";
    if (status === "atencao_ou_indicio_abusividade") return "alert";
    return "warn";
  };

  const formatAnsLine = (raw) => formatPctPtBr(formatCitizenText(raw));

  const renderAnsLists = (container, res) => {
    appendList(
      container,
      "Critérios atendidos",
      (res.criterios_atendidos || []).map(formatAnsLine),
    );
    appendList(container, "Alertas", (res.alertas || []).map(formatAnsLine));
    appendList(container, "Pendências", (res.pendencias || []).map(formatAnsLine));
    appendList(
      container,
      "Prazos legais",
      (res.prazos_legais || []).map((p) => {
        const dt = p.data_limite ? ` — até ${formatIsoToBrDate(p.data_limite)}` : "";
        return formatAnsLine(
          `${p.descricao}: ${p.prazo_quantidade} ${formatEnumLabel("unidade_prazo", p.unidade)}${dt} (${p.base_legal})`,
        );
      }),
    );
  };


  const bindSplitAnsTool = ({ slug, panelId, formId, outId, runFn, onExtraReset = null, onAfterPreset = null }) => {
    const panelEl = document.getElementById(panelId);
    const formEl = document.getElementById(formId);
    const outEl = document.getElementById(outId);
    const disclosure = bindProgressiveDisclosure(panelEl);
    const reactive = registerReactiveTool({
      slug,
      mode: "instant",
      formEl,
      startActive: false,
      onRun: ({ reason }) =>
        runFn({
          outEl,
          reason,
          disclosure,
          notifyJump: shouldNotifyReason(reason),
        }),
    });
    navState.reactiveTools.set(slug, {
      activate: ({ runInitial = true } = {}) => {
        disclosure.update();
        reactive.activate({ runInitial });
      },
      deactivate: () => reactive.deactivate(),
      runNow: (reason, opts) => {
        disclosure.update();
        reactive.runNow(reason, opts);
      },
      cancel: () => reactive.cancel(),
    });
    bindPresetButtons(panelEl, {
      onApply: () => {
        disclosure.update();
        onAfterPreset?.();
        reactive.runNow("preset", { force: false });
      },
    });
    navState.resetHooks.set(slug, () => {
      disclosure.update();
      onExtraReset?.();
      for (const chip of panelEl?.querySelectorAll?.("[data-preset]") || []) {
        chip.classList.remove("is-active");
        chip.setAttribute("aria-pressed", "false");
      }
      clearResultBox(outEl);
    });
  };

  // 9a. Manutenção — Demitidos e Aposentados
  bindSplitAnsTool({
    slug: "manutencao-demitido-aposentado-ans",
    panelId: "panel-manutencao-demitido-aposentado-ans",
    formId: "form-ans-manutencao",
    outId: "result-ans-manutencao",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const meses = readOptionalNonNegIntInput("ans-man-meses", "Meses de contribuição", 0);
        const diasCom = readOptionalNonNegIntInput(
          "ans-man-dias-com",
          "Dias desde comunicação do empregador",
          0,
        );
        const res = avaliarManutencaoRescisaoAns(
          {
            modo: "demitido_aposentado",
            tipo_desligamento:
              document.getElementById("ans-man-deslig")?.value || "demissao_sem_justa_causa",
            meses_contribuicao_titular: meses,
            dias_desde_comunicacao_empregador: diasCom,
            assume_pagamento_integral: Boolean(document.getElementById("ans-man-assume")?.checked),
            houve_comunicacao_inequivoca: Boolean(document.getElementById("ans-man-ineq")?.checked),
            contribuicao_apenas_coparticipacao_ou_franquia: Boolean(
              document.getElementById("ans-man-copart")?.checked,
            ),
            admitido_novo_emprego_com_plano: Boolean(
              document.getElementById("ans-man-novo-emp")?.checked,
            ),
          },
          runtime.paramsBundle,
        );
        clearAndShow(outEl, toneForAnsStatus(res.status), { notifyJump });
        outEl.appendChild(el("p", { class: "result-title" }, res.resumo));
        appendAnsKpiGrid(outEl, [
          {
            label: "Permanência estimada",
            value: res.permanencia_vitalicia
              ? "Vitalícia"
              : res.tempo_permanencia_meses !== null
                ? `${res.tempo_permanencia_meses} meses`
                : "Não aplicável",
            sub: res.permanencia_vitalicia ? "Art. 31 (10+ anos)" : "Lei 9.656/98",
            tone: res.elegivel_ou_regular ? "ok" : "warn",
          },
          {
            label: "Prazo para optar",
            value: res.prazo_opcao_dias !== null ? `${res.prazo_opcao_dias} dias` : "—",
            sub: "Após aviso inequívoco",
          },
          {
            label: "Dias restantes",
            value:
              res.dias_restantes_opcao !== null
                ? res.dias_restantes_opcao >= 0
                  ? `${res.dias_restantes_opcao} dia(s)`
                  : `Expirado (${Math.abs(res.dias_restantes_opcao)}d)`
                : "—",
            tone:
              res.dias_restantes_opcao === null
                ? undefined
                : res.dias_restantes_opcao < 0
                  ? "alert"
                  : "ok",
          },
        ]);
        renderAnsLists(outEl, res);
        const ctas = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.75rem;" });
        const reqBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          "Gerar requerimento (arts. 30–31) →",
        );
        reqBtn.addEventListener("click", () => {
          navigateWithHandoff("requerimentos", { tipo_modelo: "manutencao_plano_arts_30_31" });
        });
        ctas.appendChild(reqBtn);
        const portBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          "Avaliar portabilidade (60d perda de vínculo) →",
        );
        portBtn.addEventListener("click", () => {
          navigateWithHandoff("carencias-portabilidade-ans", {
            modo: "portabilidade",
            perda_vinculo_ou_extincao: true,
            descredenciamento_hospital_rn585: false,
          });
        });
        ctas.appendChild(portBtn);
        outEl.appendChild(ctas);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  // 9b. Inadimplência e Rescisão Unilateral
  bindSplitAnsTool({
    slug: "inadimplencia-rescisao-ans",
    panelId: "panel-inadimplencia-rescisao-ans",
    formId: "form-ans-inadimplencia",
    outId: "result-ans-inadimplencia",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const dias = readOptionalNonNegIntInput(
          "ans-inad-dias",
          "Dias de inadimplência",
          0,
        );
        const notifValida = Boolean(document.getElementById("ans-inad-notif")?.checked);
        const notifAte50 = notifValida
          ? Boolean(document.getElementById("ans-inad-ate50")?.checked)
          : false;
        const internado = Boolean(document.getElementById("ans-inad-internado")?.checked);
        const res = avaliarManutencaoRescisaoAns(
          {
            modo: "inadimplencia_rescisao",
            tipo_contrato_rescisao:
              document.getElementById("ans-inad-contrato")?.value || "individual_familiar",
            dias_inadimplencia_ultimos_12m: dias,
            notificacao_previa_valida: notifValida,
            notificacao_ate_50_dia: notifAte50,
            em_internacao_ou_tratamento_doenca_grave: internado,
          },
          runtime.paramsBundle,
        );
        clearAndShow(outEl, toneForAnsStatus(res.status), { notifyJump });
        if (internado) {
          outEl.appendChild(
            el(
              "div",
              {
                class: "ans-alert-banner alert-box",
                "data-share-highlight": "true",
                role: "note",
              },
              "VEDAÇÃO JUDICIAL (STJ Tema 1.082): é proibido cancelar ou rescindir o plano durante internação ou tratamento de doença grave até a alta médica.",
            ),
          );
        }
        outEl.appendChild(el("p", { class: "result-title" }, res.resumo));
        const notifIrregular = dias > 60 && (!notifValida || !notifAte50);
        appendAnsKpiGrid(outEl, [
          {
            label: "Inadimplência (12m)",
            value: `${dias} dia(s)`,
            sub: dias > 60 ? "Superior a 60 dias" : "Até 60 dias",
            tone: dias > 60 ? "warn" : "ok",
          },
          {
            label: "Limite legal",
            value: "60 dias",
            sub: "Consecutivos ou não",
          },
          {
            label: "Notificação até",
            value: "50º dia",
            sub: notifValida && notifAte50 ? "Entregue no prazo" : "RN ANS nº 593/2023",
            tone: notifIrregular ? "alert" : notifValida && notifAte50 ? "ok" : undefined,
          },
        ]);
        renderAnsLists(outEl, res);
        if (res.status === "atencao_ou_indicio_abusividade") {
          appendAnsRequerimentoCta(outEl, "Gerar roteiro de NIP na ANS →", "nip_ans");
        }
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  // 9c. Cancelamento Imediato a Pedido
  bindSplitAnsTool({
    slug: "cancelamento-plano-ans",
    panelId: "panel-cancelamento-plano-ans",
    formId: "form-ans-cancelamento",
    outId: "result-ans-cancelamento",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const res = avaliarManutencaoRescisaoAns(
          {
            modo: "cancelamento_pedido",
            canal_solicitacao: document.getElementById("ans-canc-canal")?.value || "digital",
            operadora_emitiu_comprovante: Boolean(document.getElementById("ans-canc-comp")?.checked),
            operadora_condicionou_a_quitacao: Boolean(
              document.getElementById("ans-canc-quit")?.checked,
            ),
          },
          runtime.paramsBundle,
        );
        clearAndShow(outEl, toneForAnsStatus(res.status), { notifyJump });
        outEl.appendChild(el("p", { class: "result-title" }, res.resumo));
        appendAnsKpiGrid(outEl, [
          { label: "Efeito", value: "Imediato", sub: "RN 561/2022", tone: "ok" },
          { label: "Comprovante", value: "Até 10 d.u.", sub: "Definitivo" },
          {
            label: "Quitação prévia",
            value: "Proibida",
            sub: document.getElementById("ans-canc-quit")?.checked ? "Irregularidade" : "Sem exigência",
            tone: document.getElementById("ans-canc-quit")?.checked ? "alert" : "ok",
          },
        ]);
        renderAnsLists(outEl, res);
        if (res.status === "atencao_ou_indicio_abusividade") {
          appendAnsRequerimentoCta(outEl, "Gerar roteiro de NIP na ANS →", "nip_ans");
        }
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  // 10a. Inclusão de Recém-Nascido e Filho Adotivo (30 dias)
  const depDataEl = document.getElementById("ans-dep-data");
  const depDiasEl = document.getElementById("ans-dep-dias");
  bindDateDaysSync({
    dateInputEl: depDataEl,
    daysInputEl: depDiasEl,
    mode: "elapsed",
  });
  bindSplitAnsTool({
    slug: "inclusao-dependente-ans",
    panelId: "panel-inclusao-dependente-ans",
    formId: "form-ans-rn-adotivo",
    outId: "result-ans-rn-adotivo",
    runFn: ({ outEl, reason, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const modo = document.getElementById("ans-dep-modo")?.value || "inclusao_recem_nascido";
        const diasVal = readOptionalNonNegIntInput("ans-dep-dias", "Dias desde o parto ou adoção", 0);
        const payload = {
          modo,
          dias_desde_evento: diasVal,
          possui_segmentacao_hospitalar_obstetricia: Boolean(
            document.getElementById("ans-dep-obst")?.checked,
          ),
          carencia_parto_titular_cumprida: Boolean(
            document.getElementById("ans-dep-parto-ok")?.checked,
          ),
        };
        const dataVal = (depDataEl?.value || "").trim();
        if (dataVal) {
          if (/^\d{2}\/\d{2}\/\d{4}$/.test(dataVal)) {
            payload.data_evento_parto_ou_adocao = parseBrDateToIso(dataVal);
          } else if (reason === "submit") {
            throw new Error("Data do parto ou adoção deve estar no formato dd/mm/aaaa.");
          }
        }
        if (modo === "inclusao_filho_adotivo") {
          const idadeAdotVal = readOptionalNonNegIntInput(
            "ans-dep-idade-adotivo",
            "Idade do filho adotivo",
            null,
          );
          if (idadeAdotVal !== null) payload.idade_filho_adotivo_anos = idadeAdotVal;
        }

        const res = avaliarRnEUrgenciaCarenciaAns(payload, runtime.paramsBundle);
        clearAndShow(outEl, toneForAnsStatus(res.status), { notifyJump });
        outEl.appendChild(el("p", { class: "result-title" }, res.resumo));
        const rest = res.dias_restantes_ou_excedidos;
        appendAnsKpiGrid(outEl, [
          {
            label: "Prazo legal",
            value: res.prazo_limite_dias !== null ? `${res.prazo_limite_dias} dias` : "30 dias",
            sub: "Art. 12, III e VII",
          },
          {
            label: rest !== null && rest < 0 ? "Prazo excedido" : "Dias restantes",
            value: rest !== null ? (rest < 0 ? `${Math.abs(rest)} dia(s)` : `${rest} dia(s)`) : "—",
            tone: rest !== null && rest < 0 ? "alert" : "ok",
          },
          {
            label: "Data-limite",
            value: res.data_limite_iso ? formatIsoToBrDate(res.data_limite_iso) : "Informe a data",
            sub: res.data_limite_iso ? "30 dias corridos" : "Opcional (dd/mm/aaaa)",
          },
        ]);
        renderAnsLists(outEl, res);
        if (res.status !== "direito_configurado") {
          appendAnsRequerimentoCta(outEl, "Gerar roteiro de NIP na ANS →", "nip_ans");
        }
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  // 10b. Urgência e Emergência em Carência ou CPT
  const urgHorasEl = document.getElementById("ans-urg-horas");
  const urgDiasEl = document.getElementById("ans-urg-dias");
  let syncingUrgTime = false;
  urgHorasEl?.addEventListener("input", () => {
    if (syncingUrgTime || !urgDiasEl) return;
    if (urgHorasEl.validity?.badInput) return;
    const raw = String(urgHorasEl.value ?? "").trim();
    if (raw === "") {
      syncingUrgTime = true;
      try {
        urgDiasEl.value = "";
      } finally {
        syncingUrgTime = false;
      }
      return;
    }
    if (!/^\d+$/.test(raw)) return;
    syncingUrgTime = true;
    try {
      urgDiasEl.value = String(Math.min(833, Math.floor(Number.parseInt(raw, 10) / 24)));
    } finally {
      syncingUrgTime = false;
    }
  });
  urgDiasEl?.addEventListener("input", () => {
    if (syncingUrgTime || !urgHorasEl) return;
    if (urgDiasEl.validity?.badInput) return;
    const raw = String(urgDiasEl.value ?? "").trim();
    if (raw === "") {
      syncingUrgTime = true;
      try {
        urgHorasEl.value = "";
      } finally {
        syncingUrgTime = false;
      }
      return;
    }
    if (!/^\d+$/.test(raw)) return;
    syncingUrgTime = true;
    try {
      const nextH = Math.min(20000, Number.parseInt(raw, 10) * 24);
      urgHorasEl.value = String(nextH);
    } finally {
      syncingUrgTime = false;
    }
  });
  bindSplitAnsTool({
    slug: "urgencia-carencia-ans",
    panelId: "panel-urgencia-carencia-ans",
    formId: "form-ans-urgencia",
    outId: "result-ans-urgencia",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const horas = readOptionalNonNegIntInput("ans-urg-horas", "Horas desde a contratação", 0);
        const dias = readOptionalNonNegIntInput("ans-urg-dias", "Dias desde a contratação", 0);
        const res = avaliarRnEUrgenciaCarenciaAns(
          {
            modo: "urgencia_em_carencia_cpt",
            motivo_urgencia:
              document.getElementById("ans-urg-motivo")?.value || "urgencia_emergencia_geral",
            horas_desde_contratacao: horas,
            dias_desde_contratacao: dias,
            em_carencia_geral_ou_cpt: Boolean(document.getElementById("ans-urg-cpt")?.checked),
            possui_segmentacao_hospitalar: Boolean(document.getElementById("ans-urg-hosp")?.checked),
            possui_segmentacao_hospitalar_obstetricia: Boolean(
              document.getElementById("ans-urg-obst")?.checked,
            ),
            operadora_limitou_12h_ou_negou: Boolean(
              document.getElementById("ans-urg-limitou")?.checked,
            ),
          },
          runtime.paramsBundle,
        );
        clearAndShow(outEl, toneForAnsStatus(res.status), { notifyJump });
        outEl.appendChild(el("p", { class: "result-title" }, res.resumo));
        const horasEfetivas = Math.max(horas, dias * 24);
        appendAnsKpiGrid(outEl, [
          { label: "Carência urgência", value: "24 horas", sub: "Súmula 597 STJ" },
          {
            label: "Tempo efetivo",
            value: `${horasEfetivas} h`,
            sub: `${Math.floor(horasEfetivas / 24)} dia(s)`,
            tone: horasEfetivas < 24 ? "warn" : "ok",
          },
          {
            label: "Cobertura",
            value: res.cobertura_integral_obrigatoria
              ? "Integral"
              : res.limite_ambulatorial_horas !== null
                ? `Até ${res.limite_ambulatorial_horas} h`
                : "Em carência",
            sub: res.obrigacao_remocao_segura_sus ? "Remoção segura ao SUS" : "Conforme segmentação",
            tone:
              res.status === "atencao_ou_indicio_abusividade"
                ? "alert"
                : res.cobertura_integral_obrigatoria
                  ? "ok"
                  : "warn",
          },
        ]);
        renderAnsLists(outEl, res);
        if (res.status === "atencao_ou_indicio_abusividade") {
          appendAnsRequerimentoCta(outEl, "Gerar roteiro de NIP na ANS →", "nip_ans");
        }
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  // 11a. Reembolso ANS
  bindSplitAnsTool({
    slug: "reembolso-ans",
    panelId: "panel-reembolso-ans",
    formId: "form-ans-reembolso",
    outId: "result-ans-reembolso",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const motivo =
          document.getElementById("ans-reemb-motivo")?.value || "livre_escolha_contratual";
        const diasProt = readOptionalNonNegIntInput(
          "ans-reemb-dias",
          "Dias corridos desde entrega dos docs",
          0,
        );
        const payload = {
          modo: "reembolso",
          motivo_reembolso: motivo,
          dias_corridos_desde_protocolo: diasProt,
        };
        const pagoRaw = parseBrDecimal(document.getElementById("ans-reemb-pago")?.value || "");
        if (pagoRaw) payload.valor_pago_brl = pagoRaw;
        if (motivo === "livre_escolha_contratual") {
          const usRaw = parseBrDecimal(document.getElementById("ans-reemb-us")?.value || "");
          const multRaw = parseBrDecimal(document.getElementById("ans-reemb-mult")?.value || "");
          const qtdRaw = parseBrDecimal(document.getElementById("ans-reemb-qtd")?.value || "");
          if (usRaw) payload.valor_unidade_servico_brl = usRaw;
          if (multRaw) payload.multiplo_reembolso = multRaw;
          if (qtdRaw) payload.quantidade_us = qtdRaw;
        }

        const res = avaliarReembolsoEDescredenciamentoAns(payload, runtime.paramsBundle);
        clearAndShow(outEl, toneForAnsStatus(res.status), { notifyJump });
        outEl.appendChild(el("p", { class: "result-title" }, res.resumo));
        const isIntegral = motivo !== "livre_escolha_contratual";
        appendAnsKpiGrid(outEl, [
          {
            label: "Reembolso estimado",
            value: res.valor_reembolso_estimado_brl || "—",
            sub: isIntegral ? "Integral obrigatório" : "Tabela contratual (US)",
            tone: res.valor_reembolso_estimado_brl ? "ok" : "warn",
          },
          {
            label: "Diferença não reembolsada",
            value: res.diferenca_nao_reembolsada_brl || "—",
            sub: isIntegral
              ? "Reembolso integral"
              : res.diferenca_nao_reembolsada_brl === "R$ 0,00"
                ? "Sem diferença"
                : "Teto contratual",
          },
          {
            label: "Prazo legal",
            value: "30 dias corridos",
            sub: res.prazo_reembolso_excedido ? `Excedido (${diasProt}d)` : `${diasProt}/30 dias`,
            tone: res.prazo_reembolso_excedido ? "alert" : "ok",
          },
        ]);
        renderAnsLists(outEl, res);
        if (res.prazo_reembolso_excedido) {
          appendAnsRequerimentoCta(outEl, "Gerar roteiro de NIP na ANS →", "nip_ans");
        }
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  // 11b. Coparticipação e Franquia (CONSU nº 8/1998)
  bindSplitAnsTool({
    slug: "coparticipacao-ans",
    panelId: "panel-coparticipacao-ans",
    formId: "form-ans-copart",
    outId: "result-ans-copart",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const internacaoPct = Boolean(document.getElementById("ans-copart-int-pct")?.checked);
        const payload = {
          modo: "coparticipacao_franquia",
          possui_teto_contratual_claro: Boolean(document.getElementById("ans-copart-teto")?.checked),
          internacao_cobranca_percentual: internacaoPct,
        };
        const procRaw = parseBrDecimal(document.getElementById("ans-copart-proc")?.value || "");
        const valRaw = parseBrDecimal(document.getElementById("ans-copart-val")?.value || "");
        if (procRaw) payload.valor_procedimento_brl = procRaw;
        if (valRaw) payload.valor_coparticipacao_cobrado_brl = valRaw;

        const res = avaliarReembolsoEDescredenciamentoAns(payload, runtime.paramsBundle);
        clearAndShow(outEl, toneForAnsStatus(res.status), { notifyJump });
        if (internacaoPct) {
          outEl.appendChild(
            el(
              "div",
              {
                class: "ans-alert-banner alert-box",
                "data-share-highlight": "true",
                role: "note",
              },
              "ATENÇÃO (CONSU nº 8/1998, art. 2º, VI): é vedada cobrança de coparticipação em percentual durante internação (salvo psiquiátrica após o 30º dia).",
            ),
          );
        }
        outEl.appendChild(el("p", { class: "result-title" }, formatPctPtBr(res.resumo)));
        const procCents = procRaw ? toCents(procRaw) : null;
        const copartCents = valRaw ? toCents(valRaw) : null;
        const copartCmp =
          procRaw && valRaw ? compareDecimalStrings(valRaw, procRaw) : null;
        const copartGteProc = copartCmp !== null && copartCmp >= 0;
        appendAnsKpiGrid(outEl, [
          {
            label: "Percentual efetivo",
            value:
              res.percentual_coparticipacao !== null
                ? `${formatDecimalPtBr(res.percentual_coparticipacao)}%`
                : "—",
            sub: copartGteProc ? "Igual/acima do integral" : "Sobre o procedimento",
            tone:
              res.percentual_coparticipacao === null
                ? undefined
                : copartGteProc
                  ? "alert"
                  : "ok",
          },
          {
            label: "Procedimento",
            value: procCents !== null ? formatBrlFromCents(procCents) : "—",
            sub: "Valor informado",
          },
          {
            label: "Coparticipação",
            value: copartCents !== null ? formatBrlFromCents(copartCents) : "—",
            sub: internacaoPct ? "Percentual em internação" : "Cobrança informada",
            tone: internacaoPct ? "alert" : undefined,
          },
        ]);
        renderAnsLists(outEl, res);
        if (res.status === "atencao_ou_indicio_abusividade") {
          appendAnsRequerimentoCta(outEl, "Gerar roteiro de NIP na ANS →", "nip_ans");
        }
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  // 11c. Descredenciamento Hospitalar (Art. 17 / RN 585)
  bindSplitAnsTool({
    slug: "descredenciamento-hospitalar-ans",
    panelId: "panel-descredenciamento-hospitalar-ans",
    formId: "form-ans-descred",
    outId: "result-ans-descred",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const avisoDias = readOptionalNonNegIntInput(
          "ans-descred-aviso",
          "Dias de aviso prévio da operadora",
          0,
        );
        const diasDescred = readOptionalNonNegIntInput(
          "ans-descred-dias",
          "Dias desde o descredenciamento",
          0,
        );
        const internado = Boolean(document.getElementById("ans-descred-internado")?.checked);
        const res = avaliarReembolsoEDescredenciamentoAns(
          {
            modo: "descredenciamento_hospitalar",
            dias_aviso_previo_operadora: avisoDias,
            dias_desde_descredenciamento: diasDescred,
            substituto_equivalente_informado: Boolean(
              document.getElementById("ans-descred-equiv")?.checked,
            ),
            substituto_mesmo_municipio_ou_limitrofe: Boolean(
              document.getElementById("ans-descred-limitrofe")?.checked,
            ),
            beneficiario_internado_no_hospital: internado,
          },
          runtime.paramsBundle,
        );
        clearAndShow(outEl, toneForAnsStatus(res.status), { notifyJump });
        if (internado) {
          outEl.appendChild(
            el(
              "div",
              {
                class: "ans-alert-banner alert-box",
                "data-share-highlight": "true",
                role: "note",
              },
              "MANUTENÇÃO OBRIGATÓRIA (art. 17, § 2º): beneficiário internado tem direito de permanecer no hospital até a alta médica definitiva sob custeio integral da operadora.",
            ),
          );
        }
        outEl.appendChild(el("p", { class: "result-title" }, res.resumo));
        appendAnsKpiGrid(outEl, [
          {
            label: "Aviso prévio",
            value: `${avisoDias} dia(s)`,
            sub: "Mínimo legal: 30 dias",
            tone: avisoDias < 30 ? "alert" : "ok",
          },
          {
            label: "Portabilidade RN 585",
            value: res.portabilidade_especial_rn585_disponivel
              ? `${res.dias_restantes_portabilidade_rn585}d rest.`
              : "Expirada",
            sub: "Prazo: 180 dias",
            tone: res.portabilidade_especial_rn585_disponivel ? "ok" : "warn",
          },
          {
            label: "Internação ativa",
            value: internado ? "Até a alta" : "Não marcada",
            sub: "Art. 17, § 2º",
          },
        ]);
        renderAnsLists(outEl, res);
        const ctas = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.75rem;" });
        const portBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          "Conferir portabilidade especial (RN 585) →",
        );
        portBtn.addEventListener("click", () => {
          navigateWithHandoff("carencias-portabilidade-ans", {
            modo: "portabilidade",
            descredenciamento_hospital_rn585: true,
            perda_vinculo_ou_extincao: false,
          });
        });
        ctas.appendChild(portBtn);
        if (res.status === "atencao_ou_indicio_abusividade") {
          const nipBtn = el(
            "button",
            { type: "button", class: "handoff-link-btn" },
            "Gerar roteiro de NIP na ANS →",
          );
          nipBtn.addEventListener("click", () => {
            navigateWithHandoff("requerimentos", { tipo_modelo: "nip_ans" });
          });
          ctas.appendChild(nipBtn);
        }
        outEl.appendChild(ctas);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });
}

function wireVacinas() {
  const grupoSel = document.getElementById("vac-grupo");
  const anoEl = document.getElementById("vac-ano");
  const mesEl = document.getElementById("vac-mes");
  const chipsEl = document.getElementById("vac-audience-chips");
  const icsCountEl = document.getElementById("vac-ics-count");
  const btnIcs = document.getElementById("btn-download-ics");
  let lastRendered = null;

  const chipGroup = bindFilterChipGroup(chipsEl, {
    attr: "data-vac-grupo",
    getValue: () => grupoSel?.value || "adulto",
    onSelect: (val) => {
      if (!grupoSel || !VALID_VAC_GRUPOS.has(val)) {
        return;
      }
      grupoSel.value = val;
      chipGroup.sync(val);
      reactive.runNow("chip", { force: false });
    },
  });

  const renderVacinas = (outEl, { withIcs = false, notifyJump = false } = {}) => {
    if (!outEl || !runtime.paramsBundle) return null;
    try {
      const anoRef = validateNumericInput(anoEl, "Ano de referência", {
        min: 2025,
        max: 2035,
        integer: true,
        allowEmpty: true,
        emptyDefault: 2026,
      });
      const mesRef = validateNumericInput(mesEl, "Mês inicial do lembrete", {
        min: 1,
        max: 12,
        integer: true,
        allowEmpty: true,
        emptyDefault: 1,
      });
      const grupo = grupoSel?.value || "adulto";
      chipGroup.sync(grupo);
      const res = consultarCalendarioVacinalPni(
        {
          grupo,
          gerar_ics: withIcs,
          ano_referencia: anoRef,
          mes_referencia: mesRef,
        },
        runtime.paramsBundle,
      );
      runtime.lastVacinasResult = res;
      if (icsCountEl) {
        icsCountEl.textContent = `${res.total_vacinas} lembrete(s) anônimo(s) no .ics (sem nome ou data de nascimento).`;
      }
      clearAndShow(outEl, "ok", { notifyJump });
      const grupoLabel = formatEnumLabel("vacinas_grupo", res.grupo);
      const resumoUi = formatPacienteText(
        String(res.resumo || `${res.total_vacinas} vacina(s) — ${grupoLabel}`).replace(
          /'(crianca|adolescente|adulto|idoso|gestante|povos_indigenas)'/g,
          (_m, k) => formatEnumLabel("vacinas_grupo", k),
        ),
      );
      outEl.appendChild(el("p", { class: "result-title" }, resumoUi));
      appendAnsKpiGrid(outEl, [
        {
          label: "Público",
          value: grupoLabel,
          sub: `PNI/MS ${res.edicao_pni || "2026"}`,
        },
        {
          label: "Vacinas / esquemas",
          value: String(res.total_vacinas),
          tone: "ok",
        },
        {
          label: "Lembretes .ics",
          value: `${res.total_vacinas} evento(s)`,
          sub: `${String(mesRef).padStart(2, "0")}/${anoRef} em diante`,
        },
      ]);
      const wrap = el("div", { class: "table-wrap" });
      const table = el("table");
      const thead = el("thead");
      const hr = el("tr");
      for (const h of ["Vacina", "Momento", "Doses / esquema"]) {
        hr.appendChild(el("th", { scope: "col" }, h));
      }
      thead.appendChild(hr);
      table.appendChild(thead);
      const tbody = el("tbody");
      for (const v of res.vacinas || []) {
        const tr = el("tr");
        tr.appendChild(el("td", {}, v.vacina || "-"));
        tr.appendChild(el("td", {}, v.momento_rotina || "-"));
        tr.appendChild(el("td", {}, v.doses || "-"));
        tbody.appendChild(tr);
      }
      table.appendChild(tbody);
      wrap.appendChild(table);
      outEl.appendChild(wrap);
      if (grupo === "gestante" || grupo === "crianca") {
        const ctxCard = el("div", { class: "alert-box", role: "note" });
        const msg =
          grupo === "gestante"
            ? "Acompanhamento do pré-natal e parto: confira também os direitos da gestante (acompanhante, vinculação à maternidade e triagem neonatal)."
            : "Triagem neonatal e primeiros cuidados: confira os testes gratuitos obrigatórios (pezinho, orelhinha, olhinho, coraçãozinho e linguinha).";
        ctxCard.appendChild(el("p", { style: "margin:0 0 0.45rem;" }, msg));
        const link = el(
          "a",
          { href: "./gestante-neonatal/", class: "handoff-link-btn" },
          "Abrir Gestante e Triagem Neonatal →",
        );
        link.addEventListener("click", (ev) => {
          if (ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey || ev.button !== 0) return;
          ev.preventDefault();
          openTool("gestante-neonatal");
        });
        ctxCard.appendChild(link);
        outEl.appendChild(ctxCard);
      }
      lastRendered = { res, anoRef };
      return lastRendered;
    } catch (err) {
      if (icsCountEl) icsCountEl.textContent = "Informe ano (2025–2035) e mês (1–12) válidos.";
      renderError(outEl, err);
      return null;
    }
  };

  const { reactive, outEl } = bindSplitReactiveTool({
    slug: "vacinas",
    panelId: "panel-vacinas",
    formId: "form-vacinas",
    outId: "result-vacinas",
    runFn: ({ outEl: box, notifyJump }) => {
      renderVacinas(box, { withIcs: false, notifyJump });
    },
    onExtraReset: () => {
      const defGrupo = grupoSel?.value || "adulto";
      chipGroup.sync(defGrupo);
      if (icsCountEl && runtime.paramsBundle) {
        const defRes = consultarCalendarioVacinalPni({ grupo: defGrupo }, runtime.paramsBundle);
        icsCountEl.textContent = `${defRes.total_vacinas} lembrete(s) anônimo(s) no .ics (sem nome ou data de nascimento).`;
      }
    },
  });

  grupoSel?.addEventListener("change", () => {
    chipGroup.sync(grupoSel.value);
  });

  btnIcs?.addEventListener("click", () => {
    const outData = renderVacinas(outEl, { withIcs: true, notifyJump: true });
    if (!outData?.res?.ics_conteudo) return;
    const blob = new Blob([outData.res.ics_conteudo], { type: "text/calendar;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `vacinas-pni-${outData.res.grupo}-${outData.anoRef}.ics`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });

  navState.handoffHandlers.set("vacinas", (handoff) => {
    const grupo = String(handoff?.grupo || "").trim();
    if (grupo && grupoSel && Array.from(grupoSel.options || []).some((opt) => opt.value === grupo)) {
      grupoSel.value = grupo;
      chipGroup.sync(grupo);
    }
    return undefined;
  });
}

function appendCitations(container, citacoes) {
  if (!Array.isArray(citacoes) || citacoes.length === 0) return;
  container.appendChild(el("p", { class: "status-note" }, "Fundamentação oficial:"));
  const ul = el("ul", { class: "result-list" });
  for (const c of citacoes) {
    const li = el("li");
    if (c.url_oficial && /^https:\/\//.test(c.url_oficial)) {
      li.appendChild(
        el(
          "a",
          { href: c.url_oficial, target: "_blank", rel: "noopener noreferrer" },
          `${c.norma} — ${c.dispositivo}`,
        ),
      );
    } else {
      li.textContent = `${c.norma} — ${c.dispositivo}`;
    }
    ul.appendChild(li);
  }
  container.appendChild(ul);
}

function wirePaciente() {
  const pacDataEl = document.getElementById("pac-data");
  const pacDiasEl = document.getElementById("pac-dias");
  const oncoSync = bindDateDaysSync({
    dateInputEl: pacDataEl,
    daysInputEl: pacDiasEl,
    mode: "elapsed",
  });
  navState.dateDaysSyncBySlug.set("oncologia-prazos", oncoSync);

  bindSplitReactiveTool({
    slug: "oncologia-prazos",
    panelId: "panel-oncologia-prazos",
    formId: "form-paciente-onco",
    outId: "result-paciente-onco",
    runFn: ({ outEl, reason, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const etapa = document.getElementById("pac-etapa")?.value || "pos_laudo_tratamento_60d";
        const diasVal = readOptionalNonNegIntInput("pac-dias", "Dias corridos de espera", 0);
        const dataVal = (pacDataEl?.value || "").trim();
        const payload = {
          modo: "oncologia_30_60",
          etapa_oncologia: etapa,
          dias_corridos_espera: diasVal,
          rede_atendimento: document.getElementById("pac-rede")?.value || "sus",
        };
        if (dataVal) {
          if (/^\d{2}\/\d{2}\/\d{4}$/.test(dataVal)) {
            payload.data_solicitacao_ou_laudo = parseBrDateToIso(dataVal);
          } else if (reason === "submit") {
            throw new Error("Data da solicitação ou laudo deve estar no formato dd/mm/aaaa.");
          } else {
            return;
          }
        }
        const isFutureDate = Boolean(
          payload.data_solicitacao_ou_laudo &&
            payload.data_solicitacao_ou_laudo > todayIsoLocal(),
        );
        const res = avaliarDireitosPaciente(payload, runtime.paramsBundle || {});
        const exceeded = res.status === "prazo_excedido";
        clearAndShow(outEl, exceeded ? "alert" : isFutureDate ? "warn" : "ok", { notifyJump });
        if (isFutureDate) {
          appendAlertBanner(
            outEl,
            "A data informada está no futuro — informe a data real da solicitação ou do laudo para contar os dias de espera.",
            { warn: true },
          );
        }
        if (exceeded) {
          appendAlertBanner(
            outEl,
            `Prazo legal de ${res.prazo_legal_dias} dias corridos excedido: procure a Ouvidoria, OuvSUS 136, Defensoria Pública ou Ministério Público com protocolo formal.`,
          );
        }
        outEl.appendChild(el("p", { class: "result-title" }, formatPacienteText(res.resumo)));
        const saldo = res.dias_restantes_ou_excedidos;
        appendAnsKpiGrid(outEl, [
          {
            label: "Prazo legal",
            value: `${res.prazo_legal_dias} dias`,
            sub: etapa === "suspeita_diagnostico_30d" ? "Lei nº 13.896/2019" : "Lei nº 12.732/2012",
          },
          {
            label: saldo !== null && saldo < 0 ? "Prazo excedido" : "Dias restantes",
            value: saldo !== null ? `${Math.abs(saldo)} dia(s)` : "—",
            tone: saldo !== null && saldo < 0 ? "alert" : "ok",
          },
          {
            label: "Data-limite",
            value: res.data_limite_iso ? formatIsoToBrDate(res.data_limite_iso) : "Informe a data",
            sub: res.data_limite_iso ? "Contagem corrida" : "Opcional (dd/mm/aaaa)",
          },
        ]);
        appendList(
          outEl,
          "Exceções / observações legais",
          (res.excecoes_legais || []).map(formatPacienteText),
        );
        appendList(outEl, "Passos práticos", (res.passos_praticos || []).map(formatPacienteText));
        appendCitations(outEl, res.citacoes);
        const ctas = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.75rem;" });
        const filasBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          "Avaliar prazos de fila (LAI/OuvSUS) →",
        );
        filasBtn.addEventListener("click", () => {
          navigateWithHandoff("filas-regulacao", {
            tipo_demanda: "oncologia_suspeita_ou_confirmada",
          });
        });
        ctas.appendChild(filasBtn);
        const cnesBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          "Buscar CACON/UNACON no CNES →",
        );
        cnesBtn.addEventListener("click", () => {
          openCnesWithHabilitacao("cacon_unacon");
        });
        ctas.appendChild(cnesBtn);
        outEl.appendChild(ctas);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  bindSplitReactiveTool({
    slug: "direito-acompanhante",
    panelId: "panel-direito-acompanhante",
    formId: "form-paciente-acomp",
    outId: "result-paciente-acomp",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const perfil = document.getElementById("pac-perfil")?.value || "mulher_lei_14737";
        const tipoServico = document.getElementById("pac-servico")?.value || "sus_publico";
        const sedacao =
          perfil === "mulher_lei_14737"
            ? Boolean(document.getElementById("pac-sedacao")?.checked)
            : false;
        const res = avaliarDireitosPaciente(
          {
            modo: "direito_acompanhante",
            perfil_acompanhante: perfil,
            tipo_servico: tipoServico,
            envolve_sedacao_ou_rebaixamento: sedacao,
            ambiente_restrito_centro_cirurgico_uti: Boolean(
              document.getElementById("pac-restrito")?.checked,
            ),
            houve_recusa_unidade: Boolean(document.getElementById("pac-recusa")?.checked),
          },
          runtime.paramsBundle || {},
        );
        const tone =
          res.status === "recusa_irregular"
            ? "alert"
            : res.status === "atencao_excecao_tecnica"
              ? "warn"
              : "ok";
        clearAndShow(outEl, tone, { notifyJump });
        if (res.status === "recusa_irregular") {
          appendAlertBanner(
            outEl,
            "Recusa irregular: exija justificativa formal por escrito e registre reclamação na Ouvidoria / OuvSUS 136 ou ANS 0800 701 9656.",
          );
        } else if (res.status === "atencao_excecao_tecnica") {
          appendAlertBanner(
            outEl,
            "Exceção sanitária (centro cirúrgico / UTI): somente profissional de saúde pode acompanhar quando houver restrição técnica justificada.",
            { warn: true },
          );
        }
        outEl.appendChild(el("p", { class: "result-title" }, formatPacienteText(res.resumo)));
        const situacaoLabel =
          res.status === "recusa_irregular"
            ? "Recusa irregular"
            : res.status === "atencao_excecao_tecnica"
              ? "Exceção técnica"
              : "Garantido";
        appendAnsKpiGrid(outEl, [
          { label: "Situação", value: situacaoLabel, tone },
          {
            label: "Base legal",
            value: res.citacoes?.[0]?.norma || "Legislação federal",
          },
          {
            label: "Rede",
            value: tipoServico === "sus_publico" ? "SUS (público)" : "Privado / conveniado",
          },
        ]);
        appendList(
          outEl,
          "Exceções e regras legais",
          (res.excecoes_legais || []).map(formatPacienteText),
        );
        appendList(outEl, "Passos práticos", (res.passos_praticos || []).map(formatPacienteText));
        appendCitations(outEl, res.citacoes);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  navState.handoffHandlers.set("direito-acompanhante", (handoff) => {
    const perfil = String(handoff?.perfil_acompanhante || "").trim();
    const sel = document.getElementById("pac-perfil");
    if (perfil && sel && Array.from(sel.options || []).some((opt) => opt.value === perfil)) {
      sel.value = perfil;
      sel.dispatchEvent(new Event("change", { bubbles: true }));
    }
  });
}

function todayIsoLocal() {
  const now = new Date();
  const y = String(now.getFullYear());
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

function parseStrictFormInt(raw, label) {
  const s = String(raw ?? "").trim();
  if (!/^\d+$/.test(s)) {
    throw new Error(`'${label}' deve ser um número inteiro não negativo.`);
  }
  const n = Number(s);
  if (!Number.isSafeInteger(n)) {
    throw new Error(`'${label}' fora do intervalo inteiro seguro.`);
  }
  return n;
}

function readOptionalNonNegIntInput(id, label, emptyFallback) {
  const inputEl = document.getElementById(id);
  if (inputEl?.validity?.badInput) {
    throw new Error(`'${label}' deve ser um número inteiro não negativo válido.`);
  }
  const raw = String(inputEl?.value ?? "").trim();
  if (raw === "") return emptyFallback;
  return parseStrictFormInt(raw, label);
}

function appendVersionNote(container, res) {
  if (!res || typeof res.versao_parametros !== "string" || !res.versao_parametros.trim()) return;
  const prov = res.provisional ? " (provisório)" : "";
  container.appendChild(
    el("p", { class: "status-note" }, `Parâmetros normativos: ${res.versao_parametros}${prov}`),
  );
}

function appendNormativeNote(container, text) {
  const display = formatNormativeNoteText(text);
  if (!display) return;
  container.appendChild(el("p", { class: "status-note", role: "note" }, display));
}

function appendSaltAmbiguityWarning(container, query, otherPrinciples) {
  if (!Array.isArray(otherPrinciples) || otherPrinciples.length === 0) return;
  const qLabel = String(query || "").trim();
  const lista = otherPrinciples.map((p) => String(p)).join(", ");
  container.appendChild(
    el(
      "p",
      {
        class: "status-note salt-ambiguity-warning",
        role: "status",
      },
      `Atenção — confirme o sal exato na embalagem/receita! Outros princípios encontrados para "${qLabel}": ${lista}.`,
    ),
  );
}

function wireReceitas() {
  const recDataEl = document.getElementById("rec-data");
  const recDiasEl = document.getElementById("rec-dias");
  const recTipoEl = document.getElementById("rec-tipo");
  const recProlongadoEl = document.getElementById("rec-prolongado");
  const recSync = bindDateDaysSync({
    dateInputEl: recDataEl,
    daysInputEl: recDiasEl,
    mode: "elapsed",
  });
  navState.dateDaysSyncBySlug.set("validador-receitas", recSync);

  const { disclosure, reactive } = bindSplitReactiveTool({
    slug: "validador-receitas",
    panelId: "panel-validador-receitas",
    formId: "form-receitas",
    outId: "result-receitas",
    onAfterPreset: ({ values }) => {
      if (values && !values["rec-data"] && values["rec-dias"]) {
        recSync.syncFromDays();
      }
    },
    runFn: ({ outEl, reason, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const dataVal = (recDataEl?.value || "").trim();
        const diasVal = readOptionalNonNegIntInput("rec-dias", "Dias corridos desde a emissão", null);
        const payload = {
          tipo_receita: recTipoEl?.value || "simples",
          formato_receita: document.getElementById("rec-formato")?.value || "fisica",
          uso_em_outra_uf: Boolean(document.getElementById("rec-outra-uf")?.checked),
          uso_prolongado_ou_anticonvulsivante: Boolean(
            recProlongadoEl && !recProlongadoEl.disabled && recProlongadoEl.checked,
          ),
        };
        if (dataVal) {
          if (/^\d{2}\/\d{2}\/\d{4}$/.test(dataVal)) {
            payload.data_emissao = parseBrDateToIso(dataVal);
          } else if (reason === "submit") {
            throw new Error("Data de emissão deve estar no formato dd/mm/aaaa.");
          } else {
            clearAndShow(outEl, "warn", { notifyJump: false });
            outEl.appendChild(
              el("p", { class: "status-note" }, "Complete a data de emissão no formato dd/mm/aaaa."),
            );
            return;
          }
        }
        if (diasVal !== null && (!dataVal || payload.data_emissao)) {
          payload.dias_desde_emissao = diasVal;
        } else if (!payload.data_emissao) {
          payload.dias_desde_emissao = 0;
        }
        const refDateIso = payload.data_emissao ? todayIsoLocal() : null;
        const res = validarReceitaAdministrativa(payload, runtime.paramsBundle, null, refDateIso);
        const tone =
          res.status === "valida"
            ? "ok"
            : res.status === "regular_com_ressalvas"
              ? "warn"
              : "alert";
        clearAndShow(outEl, tone, { notifyJump });
        if (res.status !== "valida") {
          appendAlertBanner(
            outEl,
            res.status === "regular_com_ressalvas"
              ? "Receita com ressalva administrativa — confira os alertas abaixo antes da dispensação."
              : "Receita fora dos critérios administrativos federais informados — confirme as pendências abaixo.",
            { warn: res.status === "regular_com_ressalvas" },
          );
        }
        outEl.appendChild(el("p", { class: "result-title" }, formatPacienteText(res.resumo)));
        const kpis = [
          {
            label: "Validade",
            value:
              res.validade_dias !== null && res.validade_dias !== undefined
                ? `${res.validade_dias} dias`
                : "Sem prazo fixo",
            sub: res.data_limite_iso ? `Limite: ${formatIsoToBrDate(res.data_limite_iso)}` : "Regra federal",
            tone: res.status === "valida" ? "ok" : res.status === "regular_com_ressalvas" ? "warn" : "alert",
          },
          {
            label: "Retenção de via",
            value: res.retencao_via_obrigatoria ? "Sim" : "Não",
            sub: res.exige_assinatura_icp_brasil
              ? "Digital exige ICP-Brasil"
              : "Recomenda-se ICP-Brasil (pode haver recusa)",
          },
          {
            label: "Limite de tratamento",
            value:
              res.quantidade_maxima_tratamento_dias !== null &&
              res.quantidade_maxima_tratamento_dias !== undefined
                ? `Até ${res.quantidade_maxima_tratamento_dias}d`
                : "Ver critérios",
            sub:
              res.guarda_farmacia_anos !== null && res.guarda_farmacia_anos !== undefined
                ? `Guarda na farmácia: ${res.guarda_farmacia_anos} anos`
                : "Conferência na farmácia",
          },
        ];
        appendAnsKpiGrid(outEl, kpis);
        appendList(
          outEl,
          "Critérios atendidos",
          (res.criterios_atendidos || []).map(formatPacienteText),
        );
        appendList(
          outEl,
          "Alertas administrativos",
          (res.alertas || []).map(formatPacienteText),
        );
        appendList(outEl, "Pendências", (res.pendencias || []).map(formatPacienteText));
        appendCitations(outEl, res.citacoes);
        appendVersionNote(outEl, res);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  navState.handoffHandlers.set("validador-receitas", (handoff) => {
    const recTipo = String(handoff?.tipo_receita || "").trim();
    if (
      recTipo &&
      recTipoEl &&
      Array.from(recTipoEl.options || []).some((opt) => opt.value === recTipo)
    ) {
      recTipoEl.value = recTipo;
      disclosure.update();
    }
    return undefined;
  });
}

function wireTfd() {
  const distEl = document.getElementById("tfd-distancia");
  const acompEl = document.getElementById("tfd-acomp");
  const justAcompEl = document.getElementById("tfd-just-acomp");
  bindSplitReactiveTool({
    slug: "tfd-sus",
    panelId: "panel-tfd-sus",
    formId: "form-tfd",
    outId: "result-tfd",
    runFn: ({ outEl, reason, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const rawInput = (distEl?.value || "").trim();
        if (!rawInput && reason !== "submit") {
          clearResultBox(outEl);
          return;
        }
        const distRaw = parseBrDecimal(rawInput);
        if (!distRaw) {
          throw new Error("Informe a distância até o destino em km (ex.: 120,5).");
        }
        const modal = document.getElementById("tfd-modal")?.value || "terrestre";
        const regMetro = Boolean(document.getElementById("tfd-regiao-metropolitana")?.checked);
        const meiosEsgotados = Boolean(document.getElementById("tfd-meios-esgotados")?.checked);
        const redeSus = Boolean(document.getElementById("tfd-rede-sus")?.checked);
        const agendamento = Boolean(document.getElementById("tfd-agendamento")?.checked);
        const res = avaliarTfdSus(
          {
            distancia_km: distRaw,
            deslocamento_regiao_metropolitana: regMetro,
            modal_transporte_indicado: modal,
            meios_tratamento_esgotados_municipio_origem: meiosEsgotados,
            atendimento_em_unidade_sus_ou_conveniada: redeSus,
            possui_agendamento_ou_referencia_sus: agendamento,
            necessita_pernoite: Boolean(document.getElementById("tfd-pernoite")?.checked),
            necessita_acompanhante: Boolean(acompEl?.checked),
            possui_justificativa_medica_acompanhante: Boolean(
              acompEl?.checked && justAcompEl && !justAcompEl.disabled && justAcompEl.checked,
            ),
          },
          runtime.paramsBundle,
        );
        const distFmt = formatDecimalPtBr(res.distancia_km);
        const tone = res.elegivel
          ? "ok"
          : res.status === "requer_documentacao"
            ? "warn"
            : "alert";
        clearAndShow(outEl, tone, { notifyJump });
        if (!res.elegivel) {
          let bannerMsg =
            "Critérios federais do TFD (>= 50 km fora de região metropolitana) não atendidos com os dados informados.";
          if (regMetro) {
            bannerMsg =
              "Deslocamento em região metropolitana: regra federal do TFD veda concessão nessa hipótese (confirme transporte sanitário local na SMS).";
          } else if (!redeSus) {
            bannerMsg =
              "Atendimento fora da rede pública SUS ou conveniada: o TFD federal exige unidade pública ou conveniada ao SUS.";
          } else if (!meiosEsgotados) {
            bannerMsg =
              "Meios de tratamento ainda disponíveis no município de origem: o TFD exige esgotamento local dos meios.";
          } else if (Number(distRaw) < 50) {
            bannerMsg =
              "Distância inferior ao mínimo federal (>= 50 km): confirme alternativas locais de transporte sanitário na SMS.";
          } else if (tone === "warn") {
            bannerMsg =
              modal === "aereo"
                ? "Elegibilidade pendente de documentação ou autorização prévia — confira as pendências abaixo."
                : "Elegibilidade pendente de documentação — confira as pendências abaixo.";
          }
          appendAlertBanner(outEl, bannerMsg, { warn: tone === "warn" });
        }
        outEl.appendChild(el("p", { class: "result-title" }, formatPacienteText(res.resumo)));
        appendAnsKpiGrid(outEl, [
          {
            label: "Distância",
            value: `${distFmt} km`,
            sub: "Regra federal: >= 50 km",
            tone: Number(distRaw) >= 50 && !regMetro ? "ok" : "alert",
          },
          {
            label: "Modal",
            value:
              modal === "aereo" ? "Aéreo" : modal === "fluvial" ? "Fluvial" : "Terrestre",
            sub: modal === "aereo" ? "Autorização prévia" : "Transporte SUS",
          },
          {
            label: "Situação",
            value: res.elegivel
              ? "Elegível"
              : res.status === "requer_documentacao"
                ? "Requer doc."
                : "Não elegível",
            tone,
          },
        ]);
        appendList(
          outEl,
          "Benefícios previstos",
          (res.beneficios_previstos || []).map(formatPacienteText),
        );
        appendList(
          outEl,
          "Critérios atendidos",
          (res.criterios_atendidos || []).map(formatPacienteText),
        );
        appendList(outEl, "Pendências", (res.pendencias || []).map(formatPacienteText));
        appendList(outEl, "Alertas", (res.alertas || []).map(formatPacienteText));
        appendList(
          outEl,
          "Documentos exigidos",
          (res.documentos_exigidos || []).map(formatPacienteText),
        );
        appendAnsRequerimentoCta(outEl, "Gerar minuta de pedido de TFD →", "solicitacao_tfd");
        appendCitations(outEl, res.citacoes);
        appendVersionNote(outEl, res);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });
}

function wireProntuarioLme() {
  bindSplitReactiveTool({
    slug: "acesso-prontuario",
    panelId: "panel-acesso-prontuario",
    formId: "form-prontuario",
    outId: "result-prontuario",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const perfil = document.getElementById("pront-perfil")?.value || "proprio_paciente";
        const isTerceiro = perfil === "terceiro_sem_procuracao";
        const outPront = outEl;
        const anosVal = readOptionalNonNegIntInput(
            "pront-anos",
            "Anos desde o último registro",
            0,
        );
        const diasVal = isTerceiro
          ? 0
          : readOptionalNonNegIntInput(
            "pront-dias",
            "Dias corridos desde o pedido formal",
            0,
          );
        const recusaVal = isTerceiro
          ? false
          : Boolean(document.getElementById("pront-recusa")?.checked);
        const retencaoVal = isTerceiro
          ? false
          : Boolean(document.getElementById("pront-retencao")?.checked);
        const res = avaliarAcessoProntuario(
          {
            perfil_solicitante: perfil,
            tipo_servico: document.getElementById("pront-servico")?.value || "sus_publico",
            anos_desde_ultimo_registro: anosVal,
            dias_corridos_desde_pedido: diasVal,
            houve_recusa_ou_cobranca_abusiva: recusaVal,
            retencao_por_inadimplencia: retencaoVal,
          },
          runtime.paramsBundle,
        );
        const tone =
          res.status === "direito_assegurado"
            ? "ok"
            : res.status === "fora_prazo_guarda"
              ? "warn"
              : "alert";
        clearAndShow(outPront, tone, { notifyJump });
        if (retencaoVal) {
          appendAlertBanner(
            outPront,
            "Recusa grave: é vedada a retenção de prontuário, laudos ou exames por dívida ou inadimplência financeira.",
          );
        } else if (res.status === "prazo_excedido") {
          appendAlertBanner(
            outPront,
            `Prazo LGPD excedido (${diasVal} de ${res.lgpd_prazo_dias} dias para declaração completa — art. 19, II).`,
          );
        }
        outPront.appendChild(el("p", { class: "result-title" }, formatPacienteText(res.resumo)));
        const acessoLabel =
          res.status === "direito_assegurado"
            ? "Assegurado"
            : res.status === "fora_prazo_guarda"
              ? "Fora da guarda"
              : res.status === "prazo_excedido"
                ? "Prazo excedido"
                : res.status === "negado_sigilo"
                  ? "Negado (sigilo)"
                  : "Recusa irregular";
        appendAnsKpiGrid(outPront, [
          { label: "Situação", value: acessoLabel, tone },
          {
            label: "Guarda mínima",
            value: `${res.guarda_minima_anos} anos`,
            sub: "Lei nº 13.787/2018",
          },
          {
            label: "Prazo LGPD",
            value: isTerceiro ? "N/A (sigilo)" : `${res.lgpd_prazo_dias} dias`,
            sub: "Declaração completa",
          },
        ]);
        appendList(
          outPront,
          "Critérios atendidos",
          (res.criterios_atendidos || []).map(formatPacienteText),
        );
        appendList(outPront, "Alertas", (res.alertas || []).map(formatPacienteText));
        appendList(outPront, "Passos práticos", (res.passos_praticos || []).map(formatPacienteText));
        if (res.acesso_garantido) {
          appendAnsRequerimentoCta(
            outPront,
            "Gerar requerimento de cópia de prontuário (LGPD) →",
            "copia_prontuario_lgpd",
          );
        }
        appendCitations(outPront, res.citacoes);
        appendNormativeNote(outPront, res.nota_monitoramento_normativo);
        appendVersionNote(outPront, res);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  const lmeEmissaoEl = document.getElementById("lme-data-emissao");
  const lmeVigenciaEl = document.getElementById("lme-data-vigencia");
  applyBrDateMask(lmeEmissaoEl);
  applyBrDateMask(lmeVigenciaEl);
  const btnIcs = document.getElementById("btn-download-lme-ics");
  const outLme = document.getElementById("result-lme-calendario");

  const runLme = (withIcs = false, reason = "manual", notifyJump = false) => {
    if (!outLme || !runtime.paramsBundle) return null;
    try {
      const emissaoVal = (lmeEmissaoEl?.value || "").trim();
      const vigenciaVal = (lmeVigenciaEl?.value || "").trim();
      const slugVal = (document.getElementById("lme-pcdt-slug")?.value || "").trim();
      const hasEmissaoComplete = /^\d{2}\/\d{2}\/\d{4}$/.test(emissaoVal);
      const hasVigenciaComplete = /^\d{2}\/\d{2}\/\d{4}$/.test(vigenciaVal);
      if (withIcs && !emissaoVal && !vigenciaVal) {
        clearAndShow(outLme, "warn", { notifyJump: true });
        outLme.appendChild(
          el(
            "p",
            { class: "result-title" },
            "Informe ao menos uma data para baixar o lembrete (.ics).",
          ),
        );
        outLme.appendChild(
          el(
            "p",
            {},
            "Preencha a data de emissão do LME e/ou o início da vigência CEAF no formato dd/mm/aaaa e tente novamente.",
          ),
        );
        return null;
      }
      if (reason !== "submit" && !withIcs) {
        if ((emissaoVal && !hasEmissaoComplete) || (vigenciaVal && !hasVigenciaComplete)) {
          return null;
        }
        if (!emissaoVal && !vigenciaVal && !slugVal) {
          clearResultBox(outLme);
          return null;
        }
      }
      const payload = { gerar_ics: withIcs };
      if (emissaoVal) payload.data_emissao_lme = parseBrDateToIso(emissaoVal);
      if (vigenciaVal) payload.data_inicio_vigencia = parseBrDateToIso(vigenciaVal);
      if (slugVal) payload.pcdt_slug = slugVal;
      const res = calcularCalendarioLmeCeaf(payload, runtime.paramsBundle);
      clearAndShow(
        outLme,
        res.prazos_legais?.length || res.validade_exames_pcdt_meses != null ? "ok" : "warn",
        { notifyJump },
      );
      if (slugVal) {
        appendAlertBanner(
          outLme,
          "Privacidade: o protocolo PCDT não vai no link, no QR Code nem no .ics.",
          { warn: true },
        );
      }
      outLme.appendChild(
        el("p", { class: "result-title" }, formatPctPtBr(formatCitizenText(res.resumo))),
      );
      const kpis = [];
      if (res.data_limite_protocolo_iso) {
        kpis.push({
          label: "Limite p/ protocolar",
          value: formatIsoToBrDate(res.data_limite_protocolo_iso),
          sub: "Validade do LME",
          tone: "ok",
        });
      }
      if (res.data_protocolo_renovacao_sugerida_iso) {
        kpis.push({
          label: "Renovação sugerida",
          value: formatIsoToBrDate(res.data_protocolo_renovacao_sugerida_iso),
          sub: "Protocolo CEAF",
        });
      }
      if (res.data_fim_vigencia_iso) {
        kpis.push({
          label: "Fim da vigência",
          value: formatIsoToBrDate(res.data_fim_vigencia_iso),
          sub: "Autorização CEAF",
        });
      }
      if (res.validade_exames_pcdt_meses != null) {
        kpis.push({
          label: "Exames do PCDT",
          value: `Até ${res.validade_exames_pcdt_meses} meses`,
          sub: "Validade orientativa",
        });
      }
      if (kpis.length > 0) appendAnsKpiGrid(outLme, kpis);
      const prazosFmt = (res.prazos_legais || []).map((p) => {
        const dt = p.data_limite ? ` — até ${formatIsoToBrDate(p.data_limite)}` : "";
        const unitLabel = p.unidade === "dias_corridos" ? "dias corridos" : p.unidade;
        return formatPacienteText(`${p.descricao}: ${p.prazo_quantidade} ${unitLabel}${dt}`);
      });
      appendList(outLme, "Datas e prazos administrativos", prazosFmt);
      appendCitations(outLme, res.citacoes);
      appendVersionNote(outLme, res);
      return res;
    } catch (err) {
      renderError(outLme, err);
      return null;
    }
  };

  bindSplitReactiveTool({
    slug: "calendario-lme",
    panelId: "panel-calendario-lme",
    formId: "form-lme-calendario",
    outId: "result-lme-calendario",
    runFn: ({ reason, notifyJump }) => {
      runLme(false, reason, notifyJump);
    },
  });

  btnIcs?.addEventListener("click", () => {
    const res = runLme(true, "submit", true);
    if (!res?.ics_conteudo) return;
    const blob = new Blob([res.ics_conteudo], { type: "text/calendar;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "calendario-lme-ceaf-anonimo.ics";
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
}

function wireGestanteRaps() {
  bindSplitReactiveTool({
    slug: "gestante-neonatal",
    panelId: "panel-gestante-neonatal",
    formId: "form-gestante",
    outId: "result-gestante",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const etapa = document.getElementById("gest-etapa")?.value || "vinculacao_maternidade";
        const usesMaternidade = etapa === "pre_natal" || etapa === "vinculacao_maternidade";
        const matInformada = usesMaternidade
          ? Boolean(document.getElementById("gest-maternidade")?.checked)
          : true;
        const res = avaliarGestanteERaps(
          {
            modo: "gestante_parto_neonatal",
            etapa_gestacao: etapa,
            maternidade_vinculada_informada: matInformada,
            houve_recusa_vaga_ou_acompanhante: Boolean(
              document.getElementById("gest-recusa")?.checked,
            ),
          },
          runtime.paramsBundle,
        );
        const ok = res.status === "direito_assegurado";
        clearAndShow(outEl, ok ? "ok" : "alert", { notifyJump });
        if (!ok) {
          appendAlertBanner(
            outEl,
            "Atenção: possível irregularidade — exija formalização por escrito e acione a Ouvidoria local ou o Disque Saúde / OuvSUS 136.",
          );
        }
        outEl.appendChild(el("p", { class: "result-title" }, formatPacienteText(res.resumo)));
        const kpis = [
          {
            label: "Situação",
            value: ok ? "Assegurado" : "Atenção",
            tone: ok ? "ok" : "alert",
          },
          {
            label: "Etapa",
            value:
              etapa === "pre_natal"
                ? "Pré-natal"
                : etapa === "vinculacao_maternidade"
                  ? "Vinculação"
                  : etapa === "parto_pos_parto"
                    ? "Parto e pós-parto"
                    : "Triagem neonatal",
          },
        ];
        if (etapa === "triagem_neonatal") {
          kpis.push({ label: "Testes no SUS", value: "5 gratuitos", tone: "ok" });
        }
        appendAnsKpiGrid(outEl, kpis);
        appendList(
          outEl,
          "Direitos garantidos",
          (res.direitos_garantidos || []).map(formatPacienteText),
        );
        appendList(
          outEl,
          "Testes neonatais gratuitos no SUS",
          (res.testes_neonatais_gratuitos || []).map(formatPacienteText),
        );
        appendList(outEl, "Alertas", (res.alertas || []).map(formatPacienteText));
        appendList(outEl, "Passos práticos", (res.passos_praticos || []).map(formatPacienteText));
        appendCitations(outEl, res.citacoes);
        const ctas = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.75rem;" });
        const vacBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          etapa === "triagem_neonatal"
            ? "Ver vacinas da criança (PNI 2026) →"
            : "Ver vacinas da gestante (PNI 2026) →",
        );
        vacBtn.addEventListener("click", () => {
          navigateWithHandoff("vacinas", {
            grupo: etapa === "triagem_neonatal" ? "crianca" : "gestante",
          });
        });
        ctas.appendChild(vacBtn);
        const acompBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          "Direito a acompanhante no parto →",
        );
        acompBtn.addEventListener("click", () => {
          navigateWithHandoff("direito-acompanhante", {
            perfil_acompanhante: "gestante_parto_lei_11108",
          });
        });
        ctas.appendChild(acompBtn);
        const ansBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          "Incluir recém-nascido no plano (30d) →",
        );
        ansBtn.addEventListener("click", () => {
          openTool("inclusao-dependente-ans");
        });
        ctas.appendChild(ansBtn);
        outEl.appendChild(ctas);
        appendVersionNote(outEl, res);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  bindSplitReactiveTool({
    slug: "saude-mental-raps",
    panelId: "panel-saude-mental-raps",
    formId: "form-raps",
    outId: "result-raps",
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const publico = document.getElementById("raps-publico")?.value || "adulto_geral";
        const modalidade = document.getElementById("raps-modalidade")?.value || "nenhuma_ambulatorial";
        const isInvol = modalidade === "involuntaria";
        const horas = isInvol
          ? readOptionalNonNegIntInput(
            "raps-horas",
            "Horas desde internação involuntária",
            0,
          )
          : 0;
        const mpComunicado = isInvol
          ? Boolean(document.getElementById("raps-mp-comunicado")?.checked)
          : false;
        const res = avaliarGestanteERaps(
          {
            modo: "saude_mental_raps",
            publico_raps: publico,
            modalidade_internacao: modalidade,
            horas_desde_internacao_involuntaria: horas,
            comunicacao_mp_realizada: mpComunicado,
            unidade_exigiu_encaminhamento_caps: Boolean(
              document.getElementById("raps-exigiu-encam")?.checked,
            ),
          },
          runtime.paramsBundle,
        );
        const ok = res.status === "direito_assegurado";
        clearAndShow(outEl, ok ? "ok" : "alert", { notifyJump });
        if (res.prazo_mp_excedido) {
          appendAlertBanner(
            outEl,
            `Urgente: prazo legal de ${res.prazo_comunicacao_mp_horas}h excedido (${horas}h) sem comunicação ao Ministério Público Estadual.`,
          );
        }
        outEl.appendChild(el("p", { class: "result-title" }, formatPacienteText(res.resumo)));
        const kpis = [
          {
            label: "Acesso RAPS/CAPS",
            value: "Porta aberta",
            sub: "Sem encaminhamento",
            tone: "ok",
          },
          {
            label: "Modalidade",
            value: formatEnumLabel("modalidade_internacao", modalidade),
          },
        ];
        if (isInvol) {
          const mpLimit = res.prazo_comunicacao_mp_horas || 72;
          kpis.push({
            label: "Comunicação ao MP",
            value: res.prazo_mp_excedido
              ? `Excedido (>${mpLimit}h)`
              : mpComunicado
                ? "Realizada"
                : `${Math.max(0, mpLimit - horas)}h rest.`,
            sub: `Limite: ${mpLimit}h`,
            tone: res.prazo_mp_excedido ? "alert" : "ok",
          });
        }
        appendAnsKpiGrid(outEl, kpis);
        if (res.porta_entrada_recomendada) {
          outEl.appendChild(
            el(
              "p",
              { class: "status-note" },
              `Porta de entrada: ${formatPacienteText(res.porta_entrada_recomendada)}`,
            ),
          );
        }
        appendList(
          outEl,
          "Direitos garantidos",
          (res.direitos_garantidos || []).map(formatPacienteText),
        );
        appendList(outEl, "Alertas", (res.alertas || []).map(formatPacienteText));
        appendList(outEl, "Passos práticos", (res.passos_praticos || []).map(formatPacienteText));
        const ctas = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.75rem;" });
        const capsBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          "Localizar unidades CAPS no CNES →",
        );
        capsBtn.addEventListener("click", () => {
          const ufVal = (document.getElementById("raps-uf")?.value || "").trim();
          openCnesWithFilter({ categoria: "caps", habilitacao: "todas", uf: ufVal });
        });
        ctas.appendChild(capsBtn);
        outEl.appendChild(ctas);
        appendCitations(outEl, res.citacoes);
        appendVersionNote(outEl, res);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });
}

function wireRequerimentos() {
  const out = document.getElementById("result-requerimentos");
  const resultSheet = out?.closest?.(".result-sheet") || null;
  const formCard = document
    .getElementById("form-requerimentos")
    ?.closest?.(".card-subtle") || null;
  const syncCardPrintState = () => {
    if (formCard) formCard.classList.add("no-print");
    if (resultSheet) resultSheet.classList.toggle("no-print", Boolean(out?.hidden));
  };
  syncCardPrintState();

  bindSplitReactiveTool({
    slug: "requerimentos",
    panelId: "panel-requerimentos",
    formId: "form-requerimentos",
    outId: "result-requerimentos",
    onExtraReset: syncCardPrintState,
    runFn: ({ outEl, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        const res = gerarRequerimentoAdministrativo(
          {
            tipo_modelo: document.getElementById("req-modelo")?.value || "negativa_escrita_rn623",
            incluir_checklist_anexos: Boolean(document.getElementById("req-checklist")?.checked),
          },
          runtime.paramsBundle,
        );
        clearAndShow(outEl, "ok", { notifyJump });
        syncCardPrintState();
        outEl.appendChild(el("p", { class: "result-title" }, res.titulo));
        outEl.appendChild(
          el(
            "p",
            { class: "status-note" },
            `Destinatário sugerido: ${res.destinatario_sugerido} · Base legal: ${res.base_legal}`,
          ),
        );
        outEl.appendChild(el("pre", { class: "req-template-text" }, res.texto_modelo));
        const btnRow = el("div", { class: "actions-row no-print" });
        const copyBtn = el("button", { type: "button", class: "btn-primary" }, "Copiar texto");
        const copyStatus = el("span", {
          class: "status-note",
          role: "status",
          "aria-live": "polite",
          style: "margin:0;",
        });
        let copyTimer = 0;
        copyBtn.addEventListener("click", async () => {
          const ok = await copyTextToClipboard(res.texto_modelo);
          copyBtn.textContent = ok ? "Copiado!" : "Falha ao copiar";
          copyStatus.textContent = ok
            ? "Texto da minuta copiado para a área de transferência."
            : "Não foi possível copiar o texto.";
          window.clearTimeout(copyTimer);
          copyTimer = window.setTimeout(() => {
            copyBtn.textContent = "Copiar texto";
            copyStatus.textContent = "";
          }, 2500);
        });
        const printBtn = el("button", { type: "button", class: "btn-secondary" }, "Imprimir modelo");
        printBtn.addEventListener("click", () => {
          window.print();
        });
        btnRow.appendChild(copyBtn);
        btnRow.appendChild(printBtn);
        btnRow.appendChild(copyStatus);
        outEl.appendChild(btnRow);
        appendList(outEl, "Checklist sugerido de anexos", res.checklist_anexos);
        outEl.appendChild(
          el("p", { class: "status-note", style: "margin-top:0.65rem;" }, res.orientacao_envio),
        );
        appendList(outEl, "Campos para preencher fora do navegador", res.placeholders_utilizados);
        appendCitations(outEl, res.citacoes);
      } catch (err) {
        renderError(outEl, err);
        syncCardPrintState();
      }
    },
  });

  navState.handoffHandlers.set("requerimentos", (handoff) => {
    const modelo = String(handoff?.tipo_modelo || "").trim();
    const sel = document.getElementById("req-modelo");
    if (modelo && sel && Array.from(sel.options || []).some((opt) => opt.value === modelo)) {
      sel.value = modelo;
    }
  });
}

function registerSw() {
  if (!("serviceWorker" in navigator)) return;
  window.addEventListener("load", () => {
    navigator.serviceWorker.register(rootAssetUrl("sw.js")).catch(() => {
      // ignora em contextos sem suporte
    });
  });
}

document.addEventListener("DOMContentLoaded", () => {
  populateUfSelects();
  initEcoUiPrefs();

  const activeMicroPill = document.querySelector('.eco-microbar-nav .eco-pill[aria-current="page"]');
  if (activeMicroPill && typeof activeMicroPill.scrollIntoView === "function") {
    const navEl = activeMicroPill.closest(".eco-microbar-nav");
    if (navEl && navEl.scrollWidth > navEl.clientWidth) {
      activeMicroPill.scrollIntoView({ inline: "center", block: "nearest" });
    }
  }

  const recordActiveForm = (target) => {
    if (!(target instanceof Element)) return;
    const form = target.closest("section.panel form");
    const panel = form?.closest("section.panel");
    if (!form || !panel?.id) return;
    if (form.closest('[data-report-ignore="true"]')) return;
    // Em cesta-medicamentos, manter #form-cesta-calcular como escopo de relatório ao editar itens.
    if (form.id === "form-cesta-add") {
      const calcForm = document.getElementById("form-cesta-calcular");
      if (calcForm) {
        navState.activeFormByPanel.set(panel.id, calcForm);
        return;
      }
    }
    navState.activeFormByPanel.set(panel.id, form);
  };
  for (const evtName of ["submit", "change", "input"]) {
    document.addEventListener(evtName, (ev) => recordActiveForm(ev.target), true);
  }

  navState.toolbarAnchor = captureReportToolbarAnchor(
    document.getElementById("active-report-toolbar"),
  );
  navState.reportCtrl = createReportController({
    toolbarHost: document.getElementById("active-report-toolbar"),
    printHeaderEl: document.getElementById("print-dossier-header"),
    printFooterEl: document.getElementById("print-dossier-footer"),
    baseUrl: ROOT_URL.toString(),
    getActiveTool: getActiveToolMeta,
    getActiveForm: (_tool, panelEl) =>
      panelEl ? navState.activeFormByPanel.get(panelEl.id) || null : null,
    getCompetenciaLabel,
    getCopyPrivacyNote: (panelEl, kind = "link") => {
      if (!panelEl || typeof panelEl.querySelectorAll !== "function") return "";
      if (panelEl.id === "panel-calendario-lme") {
        const pcdtSel = panelEl.querySelector?.("#lme-pcdt-slug");
        if (String(pcdtSel?.value || "").trim() !== "") {
          if (kind === "summary") {
            return "Atenção: o resumo pode refletir prazos específicos do PCDT selecionado — revise antes de compartilhar.";
          }
          return "O protocolo PCDT selecionado não vai no link, no QR Code nem no arquivo .ics.";
        }
      }
      const hasClinicalNoPersist = Array.from(
        panelEl.querySelectorAll('[data-no-persist="true"]'),
      ).some((ctrl) => !ctrl.disabled && !ctrl.closest?.('[data-report-ignore="true"]'));
      if (!hasClinicalNoPersist) return "";
      if (kind === "summary") {
        return "Atenção: o resumo copiado pode conter termos ou protocolos exibidos no resultado — revise antes de compartilhar.";
      }
      return "Opções clínicas e termos de busca não vão no link compartilhado.";
    },
  });

  setupHubFiltering();
  setupNavigationBindings();
  setupSessionSyncBindings();

  const triggerAutoCalculate = (panelEl, formEl) => {
    if (!panelEl || !formEl) return;
    if (typeof formEl.checkValidity === "function" && !formEl.checkValidity()) return;
    if (typeof formEl.requestSubmit === "function") {
      formEl.requestSubmit();
    } else {
      formEl.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
    }
  };

  let initialDataPromise = Promise.resolve();

  const VALID_REQ_MODELOS = new Set([
    "negativa_escrita_rn623",
    "nip_ans",
    "copia_prontuario_lgpd",
    "falta_medicamento_sus",
    "solicitacao_tfd",
    "manutencao_plano_arts_30_31",
  ]);

  const parseRequerimentosDeepLink = (rawHash, rawSearch = "") => {
    const hashStr = String(rawHash || "").trim();
    if (hashStr.startsWith("#requerimentos&")) {
      const qs = hashStr.slice("#requerimentos&".length);
      if (qs && !qs.startsWith("s=")) {
        const params = new URLSearchParams(qs);
        const candidate = (
          params.get("modelo") ||
          params.get("tipo_modelo") ||
          params.get("req-tipo") ||
          params.get("req-modelo") ||
          ""
        ).trim();
        if (VALID_REQ_MODELOS.has(candidate)) return candidate;
      }
    }
    const searchStr = String(rawSearch || "").trim();
    if (searchStr) {
      const params = new URLSearchParams(searchStr.startsWith("?") ? searchStr.slice(1) : searchStr);
      const candidate = (
        params.get("modelo") ||
        params.get("tipo_modelo") ||
        params.get("req-tipo") ||
        params.get("req-modelo") ||
        ""
      ).trim();
      if (VALID_REQ_MODELOS.has(candidate)) return candidate;
    }
    return "";
  };

  const LEGACY_HASH_MAP = Object.freeze({
    "manutencao-rescisao-ans": {
      defaultTarget: "manutencao-demitido-aposentado-ans",
      prefixRules: [
        ["ans-inad-", "inadimplencia-rescisao-ans"],
        ["ans-canc-", "cancelamento-plano-ans"],
        ["ans-man-", "manutencao-demitido-aposentado-ans"],
      ],
    },
    "dependentes-urgencia-ans": {
      defaultTarget: "inclusao-dependente-ans",
      prefixRules: [
        ["ans-urg-", "urgencia-carencia-ans"],
        ["ans-dep-", "inclusao-dependente-ans"],
      ],
    },
    "reembolso-rede-ans": {
      defaultTarget: "reembolso-ans",
      prefixRules: [
        ["ans-copart-", "coparticipacao-ans"],
        ["ans-descred-", "descredenciamento-hospitalar-ans"],
        ["ans-reemb-", "reembolso-ans"],
      ],
    },
    "gestante-raps": {
      defaultTarget: "gestante-neonatal",
      prefixRules: [["raps-", "saude-mental-raps"]],
    },
    "prontuario-lme": {
      defaultTarget: "acesso-prontuario",
      prefixRules: [["lme-", "calendario-lme"]],
    },
    "direitos-paciente": {
      defaultTarget: "oncologia-prazos",
      prefixRules: [
        ["pac-etapa", "oncologia-prazos"],
        ["pac-dias", "oncologia-prazos"],
        ["pac-data", "oncologia-prazos"],
        ["pac-perfil", "direito-acompanhante"],
        ["pac-sedacao", "direito-acompanhante"],
      ],
    },
  });

  const resolveLegacyHashTarget = (slug, fields = null) => {
    const rule = Object.hasOwn(LEGACY_HASH_MAP, slug) ? LEGACY_HASH_MAP[slug] : null;
    if (!rule) return null;
    if (fields && typeof fields === "object") {
      const keys = Object.keys(fields);
      for (const [prefix, target] of rule.prefixRules) {
        if (keys.some((k) => k.startsWith(prefix))) {
          return target;
        }
      }
    }
    return rule.defaultTarget;
  };

  const applyTriggerControl = (panel, trigId, rawVal) => {
    const trigEl = document.getElementById(trigId);
    if (!trigEl || !panel?.contains?.(trigEl)) return false;
    if (trigEl.type === "checkbox") {
      trigEl.checked = rawVal === true;
      trigEl.dispatchEvent(new Event("change", { bubbles: true }));
      return true;
    }
    const targetVal = String(rawVal ?? "");
    if (trigEl.tagName === "SELECT") {
      const hasOpt = Array.from(trigEl.options || []).some((opt) => opt.value === targetVal);
      if (!hasOpt) return false;
    }
    trigEl.value = targetVal;
    trigEl.dispatchEvent(new Event("change", { bubbles: true }));
    return true;
  };

  const applyRouteFromHash = (rawHash, { scrollTop = false } = {}) => {
    const seq = ++navState.routeSeq;
    const shared = parseIncomingShareHash(rawHash);
    const resolvedSharedSlug = shared?.slug
      ? resolveLegacyHashTarget(shared.slug, shared.payload?.fields) || shared.slug
      : null;
    if (resolvedSharedSlug && MODULE_IDS.includes(resolvedSharedSlug)) {
      const isLegacyRedirect = resolvedSharedSlug !== shared.slug;
      const targetPanel = document.getElementById(`panel-${resolvedSharedSlug}`);
      const safeRedirectFields = isLegacyRedirect
        ? scrubLegacyRedirectFields(shared.payload?.fields, {
            isAllowedField: (k) => {
              const ctrl = document.getElementById(k);
              if (ctrl?.getAttribute?.("data-no-persist") === "true") return false;
              if (!ctrl || (targetPanel && !targetPanel.contains(ctrl))) return false;
              return true;
            },
          })
        : Object.create(null);
      const hasSafeRedirectFields = Object.keys(safeRedirectFields).length > 0;
      const targetHash = isLegacyRedirect
        ? isShareableSlug(resolvedSharedSlug) && hasSafeRedirectFields
          ? buildToolShareHash(ROOT_URL.toString(), resolvedSharedSlug, safeRedirectFields)
          : `#${resolvedSharedSlug}`
        : isShareableSlug(shared.slug)
          ? rawHash
          : "";
      const redirected = isLegacyRedirect
        ? openTool(resolvedSharedSlug, {
            updateHash: false,
            scrollTop,
            hash: targetHash,
            preserveRouteSeq: true,
            skipPrefill: true,
            runInitial: false,
          })
        : openTool(shared.slug, {
            updateHash: false,
            scrollTop,
            hash: isShareableSlug(shared.slug) ? rawHash : "",
            preserveRouteSeq: true,
            skipPrefill: true,
            runInitial: false,
          });
      if (redirected) {
        return true;
      }
      if (isLegacyRedirect && targetHash) {
        window.history.replaceState?.(null, "", `${window.location.pathname}${targetHash}`);
      }
      if (!isShareableSlug(resolvedSharedSlug)) {
        return true;
      }
      const panel = targetPanel;
      const fields = isLegacyRedirect ? safeRedirectFields : shared.payload?.fields;
      if (panel && fields && typeof fields === "object") {
        // Sincroniza controles que destravam campos condicionais antes de hidratar.
        const reactiveToPause = navState.reactiveTools.get(resolvedSharedSlug);
        isApplyingSessionPrefill = true;
        navState.suppressJumpUpdate = true;
        reactiveToPause?.deactivate?.();
        try {
          if (shared.slug === "prazos-rol-ans" && Object.hasOwn(fields, "ans-demanda")) {
            const demSel = document.getElementById("ans-demanda");
            const targetDem = String(fields["ans-demanda"] ?? "");
            if (
              demSel &&
              panel.contains(demSel) &&
              Array.from(demSel.options).some((opt) => opt.value === targetDem)
            ) {
              demSel.value = targetDem;
              demSel.dispatchEvent(new Event("change", { bubbles: true }));
            }
          }
          if (resolvedSharedSlug === "plano-saude") {
            const normalizedFields = { ...fields };
            if (
              Object.hasOwn(normalizedFields, "ans-faixas-idade") &&
              !Object.hasOwn(normalizedFields, "ans-idade")
            ) {
              normalizedFields["ans-idade"] = normalizedFields["ans-faixas-idade"];
            }
            if (
              Object.hasOwn(normalizedFields, "ans-faixas-reaj-idade") &&
              !Object.hasOwn(normalizedFields, "ans-reaj-idade")
            ) {
              normalizedFields["ans-reaj-idade"] = normalizedFields["ans-faixas-reaj-idade"];
            }
            if (
              Object.hasOwn(normalizedFields, "ans-faixas-valores") &&
              !Object.hasOwn(normalizedFields, "ans-band-1")
            ) {
              normalizedFields["ans-plano-mode"] = "faixas";
            }
            for (const trigId of ["ans-plano-mode", "ans-tipo", "ans-reaj-idade", "ans-faixas-regime"]) {
              if (Object.hasOwn(normalizedFields, trigId)) {
                applyTriggerControl(panel, trigId, normalizedFields[trigId]);
              }
            }
            if (
              Object.hasOwn(normalizedFields, "ans-faixas-valores") &&
              !Object.hasOwn(normalizedFields, "ans-band-1")
            ) {
              const pasteEl = document.getElementById("ans-faixas-valores");
              if (pasteEl && panel.contains(pasteEl)) {
                pasteEl.value = String(normalizedFields["ans-faixas-valores"] ?? "");
                pasteEl.dispatchEvent(new Event("change", { bubbles: true }));
              }
            }
            hydratePanelFields(panel, normalizedFields);
            navState.handoffHandlers.get("plano-saude-sync-paste")?.();
          } else {
            if (
              resolvedSharedSlug === "requerimentos" &&
              Object.hasOwn(fields, "req-tipo") &&
              !Object.hasOwn(fields, "req-modelo")
            ) {
              applyTriggerControl(panel, "req-modelo", fields["req-tipo"]);
            }
            for (const trigId of [
              "ans-inad-notif",
              "ans-man-deslig",
              "ans-man-ineq",
              "ans-dep-modo",
              "ans-reemb-motivo",
              "ans-urg-cpt",
              "ans-urg-motivo",
              "pront-perfil",
              "gest-etapa",
              "raps-modalidade",
              "pac-perfil",
              "fila-canal",
              "req-modelo",
              "rec-tipo",
              "imp-categoria",
              "imp-destino",
              "ans-modo",
            ]) {
              if (Object.hasOwn(fields, trigId)) {
                applyTriggerControl(panel, trigId, fields[trigId]);
              }
            }
            hydratePanelFields(panel, fields);
            if (
              resolvedSharedSlug === "medicamentos" &&
              Object.hasOwn(fields, "cmed-teto") &&
              String(fields["cmed-teto"] ?? "").trim() !== ""
            ) {
              const manualDetails = document.getElementById("cmed-manual-details");
              if (manualDetails) manualDetails.open = true;
              const tetoEl = document.getElementById("cmed-teto");
              tetoEl?.dispatchEvent?.(new Event("input", { bubbles: true }));
            }
            if (resolvedSharedSlug === "oncologia-prazos") {
              const oncoSync = navState.dateDaysSyncBySlug.get("oncologia-prazos");
              if (oncoSync) {
                const hasData =
                  Object.hasOwn(fields, "pac-data") &&
                  String(fields["pac-data"] ?? "").trim() !== "";
                const hasDias =
                  Object.hasOwn(fields, "pac-dias") &&
                  String(fields["pac-dias"] ?? "").trim() !== "";
                if (hasData && !hasDias) {
                  oncoSync.syncFromDate();
                } else if (hasDias && !hasData) {
                  oncoSync.syncFromDays();
                }
              }
            }
            if (resolvedSharedSlug === "validador-receitas") {
              const recSync = navState.dateDaysSyncBySlug.get("validador-receitas");
              if (recSync) {
                const hasData =
                  Object.hasOwn(fields, "rec-data") &&
                  String(fields["rec-data"] ?? "").trim() !== "";
                const hasDias =
                  Object.hasOwn(fields, "rec-dias") &&
                  String(fields["rec-dias"] ?? "").trim() !== "";
                // Prioriza rec-data mesmo quando rec-dias também vier no link (evita RangeError em D+1).
                if (hasData) {
                  recSync.syncFromDate();
                } else if (hasDias) {
                  recSync.syncFromDays();
                }
              }
            }
          }
        } finally {
          reactiveToPause?.activate?.({ runInitial: false });
          navState.suppressJumpUpdate = false;
          isApplyingSessionPrefill = false;
        }
        const initialForm = resolveFormForFields(panel, fields);
        if (initialForm) navState.activeFormByPanel.set(panel.id, initialForm);
        const editedIds = new Set();
        const markEdited = (ev) => {
          const id = ev?.target?.id;
          if (id) editedIds.add(id);
        };
        panel.addEventListener("input", markEdited, true);
        panel.addEventListener("change", markEdited, true);
        void (async () => {
          try {
            await initialDataPromise;
            await ensureManifestsForTool(resolvedSharedSlug);
            if (seq !== navState.routeSeq || navState.activeTool !== resolvedSharedSlug) return;
            // Re-hidrata apenas <select>s ainda não editados manualmente (ex.: PCDTs populados após params.json).
            const pendingSelectFields = {};
            for (const [id, val] of Object.entries(fields)) {
              if (editedIds.has(id)) continue;
              const ctrl = document.getElementById(id);
              if (ctrl && panel.contains(ctrl) && ctrl.tagName === "SELECT") {
                pendingSelectFields[id] = val;
              }
            }
            if (Object.keys(pendingSelectFields).length > 0) {
              hydratePanelFields(panel, pendingSelectFields);
            }
            if (
              shared.slug === "prazos-rol-ans" &&
              Object.hasOwn(pendingSelectFields, "ans-demanda") &&
              !editedIds.has("ans-demanda")
            ) {
              panel.removeEventListener("change", markEdited, true);
              document
                .getElementById("ans-demanda")
                ?.dispatchEvent(new Event("change", { bubbles: true }));
              const adiPendingFields = {};
              for (const adiId of [
                "ans-adi-prescricao",
                "ans-adi-sem-negativa",
                "ans-adi-sem-alt",
                "ans-adi-evidencia",
                "ans-adi-anvisa",
              ]) {
                if (Object.hasOwn(fields, adiId) && !editedIds.has(adiId)) {
                  adiPendingFields[adiId] = fields[adiId];
                }
              }
              if (Object.keys(adiPendingFields).length > 0) {
                hydratePanelFields(panel, adiPendingFields);
              }
            }
            if (!runtime.paramsBundle) return;
            navState.suppressJumpUpdate = true;
            try {
              const reactiveCtrl = navState.reactiveTools.get(resolvedSharedSlug);
              if (reactiveCtrl) {
                reactiveCtrl.runNow("share", { force: false });
              } else {
                const targetForm = resolveFormForFields(panel, fields);
                if (targetForm) {
                  navState.activeFormByPanel.set(panel.id, targetForm);
                  triggerAutoCalculate(panel, targetForm);
                }
              }
            } finally {
              navState.suppressJumpUpdate = false;
            }
          } catch {
            // Falha ao carregar dados opcionais não deve gerar rejeição não tratada no boot.
          } finally {
            panel.removeEventListener("input", markEdited, true);
            panel.removeEventListener("change", markEdited, true);
          }
        })();
      }
      return true;
    }
    const hashMod = String(rawHash || "").replace(/^#/, "").trim();
    if (hashMod === "privacidade") {
      const bodyInitial = document.body.dataset.initialTool || "";
      if (MODULE_IDS.includes(bodyInitial)) {
        openTool(bodyInitial, { updateHash: false, scrollTop, preserveRouteSeq: true });
        const panel = document.getElementById(`panel-${bodyInitial}`);
        if (panel && !panel.querySelector("[data-privacy-handoff-note]")) {
          const note = el(
            "p",
            {
              class: "status-note no-print",
              role: "status",
              "aria-live": "polite",
              "data-privacy-handoff-note": "true",
            },
            "Por privacidade, o nome do medicamento ou critério clínico não foi colocado na URL. Informe-o novamente nesta página.",
          );
          const heading = panel.querySelector("h2");
          if (heading?.nextSibling) {
            panel.insertBefore(note, heading.nextSibling);
          } else {
            panel.appendChild(note);
          }
        }
        window.history.replaceState?.(null, "", window.location.pathname);
        return true;
      }
    }
    const reqDeepModelo = parseRequerimentosDeepLink(rawHash, "");
    if (reqDeepModelo) {
      setPendingHandoff("requerimentos", { tipo_modelo: reqDeepModelo });
      openTool("requerimentos", {
        updateHash: false,
        scrollTop,
        preserveRouteSeq: true,
        hash: buildStaticHandoffHash("requerimentos", { tipo_modelo: reqDeepModelo }),
      });
      return true;
    }
    const legacyBareTarget = resolveLegacyHashTarget(hashMod);
    if (legacyBareTarget && MODULE_IDS.includes(legacyBareTarget)) {
      openTool(legacyBareTarget, { updateHash: true, scrollTop, preserveRouteSeq: true });
      return true;
    }
    if (MODULE_IDS.includes(hashMod)) {
      openTool(hashMod, { updateHash: false, scrollTop, preserveRouteSeq: true });
      return true;
    }
    return false;
  };

  wireMedicamentos();
  wireCnes();
  wireSus();
  wireAns();
  wireVacinas();
  wirePaciente();
  wireReceitas();
  wireTfd();
  wireProntuarioLme();
  wireGestanteRaps();
  wireRequerimentos();
  wireOperadorasAns();
  wireCestaMedicamentos();
  wireImportacaoPf();
  wireOpmSigtap();
  wireConitecPcdts();
  wireFilasRegulacao();
  wireDoacaoSangueMedula();
  initialDataPromise = loadInitialData();
  const AUTO_RERUN_ON_PARAMS_READY = new Set([
    "farmacia-popular",
    "falta-sus",
    "cesta-medicamentos",
    "plano-saude",
    "prazos-rol-ans",
    "manutencao-demitido-aposentado-ans",
    "inadimplencia-rescisao-ans",
    "cancelamento-plano-ans",
    "inclusao-dependente-ans",
    "urgencia-carencia-ans",
    "reembolso-ans",
    "coparticipacao-ans",
    "descredenciamento-hospitalar-ans",
    "oncologia-prazos",
    "direito-acompanhante",
    "acesso-prontuario",
    "calendario-lme",
    "gestante-neonatal",
    "saude-mental-raps",
    "requerimentos",
    "filas-regulacao",
    "validador-receitas",
    "importacao-pf",
    "vacinas",
    "tfd-sus",
    "doacao-sangue-medula",
    "carencias-portabilidade-ans",
    "conitec-pcdts",
    "opm-sigtap",
  ]);
  void initialDataPromise.then(() => {
    if (runtime.paramsBundle && AUTO_RERUN_ON_PARAMS_READY.has(navState.activeTool)) {
      navState.suppressJumpUpdate = true;
      try {
        navState.reactiveTools.get(navState.activeTool)?.runNow?.("data-ready", { force: false });
      } finally {
        navState.suppressJumpUpdate = false;
      }
    }
  });

  const handledHash = applyRouteFromHash(window.location.hash, { scrollTop: false });
  if (!handledHash) {
    const bodyInitial = document.body.dataset.initialTool || "";
    const reqQueryModelo = parseRequerimentosDeepLink("", window.location.search);
    if (reqQueryModelo && (!bodyInitial || bodyInitial === "requerimentos")) {
      setPendingHandoff("requerimentos", { tipo_modelo: reqQueryModelo });
      openTool("requerimentos", { updateHash: false, scrollTop: false });
    } else if (MODULE_IDS.includes(bodyInitial)) {
      openTool(bodyInitial, { updateHash: false, scrollTop: false });
    } else {
      showHub({ updateHash: false, scrollTop: false });
    }
  }

  window.addEventListener("hashchange", () => {
    if (!window.location.hash) {
      navState.routeSeq += 1;
      const bodyInitial = document.body.dataset.initialTool || "";
      if (MODULE_IDS.includes(bodyInitial)) {
        openTool(bodyInitial, { updateHash: false, scrollTop: false });
      } else {
        showHub({ updateHash: false, scrollTop: true });
      }
      return;
    }
    applyRouteFromHash(window.location.hash, { scrollTop: true });
  });

  window.addEventListener("beforeprint", () => {
    if (navState.activeTool) {
      navState.reportCtrl?.preparePrintDossier();
    }
  });

  registerSw();
});

function parseScaledBigInt(raw, decimals) {
  const s = String(raw ?? "").trim();
  if (!/^-?\d+(?:\.\d+)?$/.test(s)) return null;
  const neg = s.startsWith("-");
  const unsigned = neg ? s.slice(1) : s;
  const [intPart, fracRaw = ""] = unsigned.split(".");
  const fracPart = fracRaw.slice(0, decimals).padEnd(decimals, "0");
  const val = BigInt(`${intPart}${fracPart}`);
  return neg ? -val : val;
}

function formatScaledPtBr(rawBigInt, decimals) {
  const neg = rawBigInt < 0n;
  const abs = neg ? -rawBigInt : rawBigInt;
  const base = 10n ** BigInt(decimals);
  const intPart = abs / base;
  const fracPart = (abs % base).toString().padStart(decimals, "0");
  const sign = neg ? "-" : "";
  return decimals > 0 ? `${sign}${intPart},${fracPart}` : `${sign}${intPart}`;
}

function formatCompetenciaPtBr(raw) {
  const s = String(raw ?? "").trim();
  const match = /^(\d{4})-(\d{2})$/.exec(s);
  if (match) return `${match[2]}/${match[1]}`;
  return s || "n/d";
}

function formatSituacaoAns(raw) {
  const s = String(raw ?? "").trim().toLocaleLowerCase("pt-BR");
  if (s === "ativa") return "Ativa";
  if (s === "cancelada") return "Cancelada";
  return raw ? String(raw) : "-";
}

function buildOperadorasComparison(opA, opB, fallbackMeta = {}) {
  const anoA = opA.ano_base_idss || fallbackMeta.ano_base_idss || "n/d";
  const anoB = opB.ano_base_idss || fallbackMeta.ano_base_idss || "n/d";
  const igrCompA = formatCompetenciaPtBr(opA.competencia_igr || fallbackMeta.competencia_igr);
  const igrCompB = formatCompetenciaPtBr(opB.competencia_igr || fallbackMeta.competencia_igr);
  const nipCompA = formatCompetenciaPtBr(opA.competencia_nip || fallbackMeta.competencia_nip);
  const nipCompB = formatCompetenciaPtBr(opB.competencia_nip || fallbackMeta.competencia_nip);

  const idssA = parseScaledBigInt(opA.nota_idss, 4);
  const idssB = parseScaledBigInt(opB.nota_idss, 4);
  const igrA = parseScaledBigInt(opA.igr, 2);
  const igrB = parseScaledBigInt(opB.igr, 2);
  const nipA = parseScaledBigInt(opA.resolutividade_nip_pct, 2);
  const nipB = parseScaledBigInt(opB.resolutividade_nip_pct, 2);

  const labelA = opA.nome_fantasia || opA.razao_social || opA.registro_ans;
  const labelB = opB.nome_fantasia || opB.razao_social || opB.registro_ans;

  const snapA = createScenarioSnapshot({
    id: opA.registro_ans,
    label: labelA,
    metrics: [
      {
        key: "idss",
        label: anoA === anoB ? `IDSS (ano-base ${anoA})` : `IDSS (A: ${anoA} / B: ${anoB})`,
        kind: "int",
        better: "higher",
        rawCents: idssA ?? 0n,
        formatted: idssA !== null ? formatScaledPtBr(idssA, 4) : "n/d",
      },
      {
        key: "igr",
        label:
          igrCompA === igrCompB
            ? `IGR / 100 mil (comp. IGR: ${igrCompA})`
            : `IGR / 100 mil (A: ${igrCompA} / B: ${igrCompB})`,
        kind: "int",
        better: "lower",
        rawCents: igrA ?? 0n,
        formatted: igrA !== null ? formatScaledPtBr(igrA, 2) : "n/d",
      },
      {
        key: "nip",
        label:
          nipCompA === nipCompB
            ? `Resolutividade NIP % (comp. NIP: ${nipCompA})`
            : `Resolutividade NIP % (A: ${nipCompA} / B: ${nipCompB})`,
        kind: "pct",
        better: "higher",
        rawCents: nipA ?? 0n,
        formatted: nipA !== null ? `${formatScaledPtBr(nipA, 2)}%` : "n/d",
      },
    ],
  });
  const snapB = createScenarioSnapshot({
    id: opB.registro_ans,
    label: labelB,
    metrics: [
      {
        key: "idss",
        label: anoA === anoB ? `IDSS (ano-base ${anoA})` : `IDSS (A: ${anoA} / B: ${anoB})`,
        kind: "int",
        better: "higher",
        rawCents: idssB ?? 0n,
        formatted: idssB !== null ? formatScaledPtBr(idssB, 4) : "n/d",
      },
      {
        key: "igr",
        label:
          igrCompA === igrCompB
            ? `IGR / 100 mil (comp. IGR: ${igrCompA})`
            : `IGR / 100 mil (A: ${igrCompA} / B: ${igrCompB})`,
        kind: "int",
        better: "lower",
        rawCents: igrB ?? 0n,
        formatted: igrB !== null ? formatScaledPtBr(igrB, 2) : "n/d",
      },
      {
        key: "nip",
        label:
          nipCompA === nipCompB
            ? `Resolutividade NIP % (comp. NIP: ${nipCompA})`
            : `Resolutividade NIP % (A: ${nipCompA} / B: ${nipCompB})`,
        kind: "pct",
        better: "higher",
        rawCents: nipB ?? 0n,
        formatted: nipB !== null ? `${formatScaledPtBr(nipB, 2)}%` : "n/d",
      },
    ],
  });

  const annotateDelta = (row, baseText) => {
    if (row.deltaCents === 0n) return "= Sem variação";
    const arrow = row.deltaCents > 0n ? "↑" : "↓";
    const dir = row.tone === "good" ? " (B melhor)" : row.tone === "warn" ? " (B pior)" : "";
    return `${arrow} ${baseText}${dir}`;
  };

  const base = compareScenarios(snapA, snapB);
  const rows = base.rows.map((row) => {
    if (row.key === "idss") {
      if (idssA === null || idssB === null) {
        return { ...row, deltaFormatted: "n/d", pctFormatted: "—", tone: "neutral" };
      }
      if (anoA !== anoB) {
        return { ...row, deltaFormatted: "Anos-base distintos", pctFormatted: "—", tone: "neutral" };
      }
      const sign = row.deltaCents > 0n ? "+" : row.deltaCents < 0n ? "-" : "";
      const absDelta = row.deltaCents < 0n ? -row.deltaCents : row.deltaCents;
      return {
        ...row,
        deltaFormatted: annotateDelta(row, `${sign}${formatScaledPtBr(absDelta, 4)} pts`),
      };
    }
    if (row.key === "igr") {
      if (igrA === null || igrB === null) {
        return { ...row, deltaFormatted: "n/d", pctFormatted: "—", tone: "neutral" };
      }
      if (igrCompA !== igrCompB) {
        return { ...row, deltaFormatted: "Comp. distintas", pctFormatted: "—", tone: "neutral" };
      }
      const sign = row.deltaCents > 0n ? "+" : row.deltaCents < 0n ? "-" : "";
      const absDelta = row.deltaCents < 0n ? -row.deltaCents : row.deltaCents;
      return {
        ...row,
        deltaFormatted: annotateDelta(row, `${sign}${formatScaledPtBr(absDelta, 2)} /100k`),
      };
    }
    if (row.key === "nip") {
      if (nipA === null || nipB === null) {
        return { ...row, deltaFormatted: "n/d", pctFormatted: "—", tone: "neutral" };
      }
      if (nipCompA !== nipCompB) {
        return { ...row, deltaFormatted: "Comp. distintas", pctFormatted: "—", tone: "neutral" };
      }
      return { ...row, deltaFormatted: annotateDelta(row, row.deltaFormatted) };
    }
    return row;
  });

  return {
    titleA: `A: ${labelA} (${opA.registro_ans})`,
    titleB: `B: ${labelB} (${opB.registro_ans})`,
    heading: "Comparação lado a lado (competências separadas)",
    comparison: { metricsCount: rows.length, rows },
  };
}

function wireOperadorasAns() {
  const form = document.getElementById("form-operadoras-ans");
  const out = document.getElementById("result-operadoras-ans");
  const consultaEl = document.getElementById("op-ans-consulta");
  const ufEl = document.getElementById("op-ans-uf");
  const sitEl = document.getElementById("op-ans-situacao");
  const limiteEl = document.getElementById("op-ans-limite");
  const compareBarEl = document.getElementById("op-ans-compare-bar");
  const compareHostEl = document.getElementById("op-ans-compare-table");
  const selectedCompare = new Map();
  let lastCompMeta = {};
  let compareNotice = "";

  const renderCompareState = () => {
    const items = Array.from(selectedCompare.values());
    if (compareBarEl) {
      compareBarEl.textContent = "";
      if (items.length === 0) {
        compareBarEl.hidden = true;
      } else {
        compareBarEl.hidden = false;
        const pills = el("div", { class: "op-ans-compare-pills" });
        pills.appendChild(el("strong", {}, `Comparação (${items.length}/2):`));
        for (const item of items) {
          const shortName = item.nome_fantasia || item.razao_social || item.registro_ans;
          const pill = el("span", { class: "op-ans-compare-pill" }, shortName);
          const rmBtn = el(
            "button",
            {
              type: "button",
              "aria-label": `Remover ${shortName} da comparação`,
            },
            "×",
          );
          rmBtn.addEventListener("click", () => {
            selectedCompare.delete(item.registro_ans);
            compareNotice = "";
            syncCompareButtons();
            renderCompareState();
          });
          pill.appendChild(rmBtn);
          pills.appendChild(pill);
        }
        compareBarEl.appendChild(pills);
        if (compareNotice) {
          compareBarEl.appendChild(el("span", { class: "status-note" }, compareNotice));
        }
        const clearBtn = el(
          "button",
          { type: "button", class: "handoff-link-btn" },
          "Limpar comparação",
        );
        clearBtn.addEventListener("click", () => {
          selectedCompare.clear();
          compareNotice = "";
          syncCompareButtons();
          renderCompareState();
        });
        compareBarEl.appendChild(clearBtn);
      }
    }
    if (compareHostEl) {
      compareHostEl.textContent = "";
      if (items.length === 2) {
        const built = buildOperadorasComparison(items[0], items[1], lastCompMeta);
        compareHostEl.hidden = false;
        compareHostEl.appendChild(
          el(
            "p",
            { class: "status-note op-ans-compare-legend", role: "note" },
            "Polaridade: IDSS e NIP (maior = melhor) · IGR por 100 mil benef. (menor = melhor). Nas variações, 'B melhor'/'B pior' compara a operadora B com a A.",
          ),
        );
        const tableHost = el("div", {});
        compareHostEl.appendChild(tableHost);
        renderCompareTable(tableHost, built.comparison, {
          titleA: built.titleA,
          titleB: built.titleB,
          heading: built.heading,
        });
      } else {
        compareHostEl.hidden = true;
      }
    }
  };

  const syncCompareButtons = () => {
    for (const btn of out?.querySelectorAll?.("[data-compare-reg]") || []) {
      const reg = btn.getAttribute("data-compare-reg") || "";
      const opName = btn.getAttribute("data-compare-name") || reg;
      const isSelected = selectedCompare.has(reg);
      btn.setAttribute("aria-pressed", isSelected ? "true" : "false");
      btn.classList.toggle("is-active", isSelected);
      btn.textContent = isSelected ? "Selecionada" : "Comparar";
      btn.setAttribute(
        "aria-label",
        isSelected
          ? `Remover ${opName} (${reg}) da comparação`
          : `Comparar ${opName} (${reg})`,
      );
    }
  };

  const toggleCompareItem = (item) => {
    const newName = item.nome_fantasia || item.razao_social || item.registro_ans;
    if (selectedCompare.has(item.registro_ans)) {
      selectedCompare.delete(item.registro_ans);
      compareNotice = "";
    } else {
      if (selectedCompare.size >= 2) {
        const firstEntry = selectedCompare.entries().next().value;
        const [firstKey, firstItem] = firstEntry;
        const oldName = firstItem.nome_fantasia || firstItem.razao_social || firstKey;
        selectedCompare.delete(firstKey);
        compareNotice = `Substituiu ${oldName} por ${newName}.`;
      } else {
        compareNotice = "";
      }
      selectedCompare.set(item.registro_ans, item);
    }
    syncCompareButtons();
    renderCompareState();
  };

  const runOperadoras = async ({ isStale = () => false, reason = "submit" } = {}) => {
    if (!out) return;
    const notifyJump = shouldNotifyReasonGlobal(reason);
    try {
      const consulta = (consultaEl?.value || "").trim();
      if (consulta.length === 1 && reason !== "submit") {
        clearAndShow(out, "warn", { notifyJump: false });
        out.appendChild(
          el(
            "p",
            { class: "status-note" },
            "Digite ao menos 2 caracteres (nome ou registro ANS de 6 dígitos).",
          ),
        );
        return;
      }
      if (consulta.length < 2) {
        if (reason === "submit") {
          throw new Error("Digite ao menos 2 caracteres (nome ou registro ANS de 6 dígitos).");
        }
        clearResultBox(out);
        return;
      }
      const ufVal = (ufEl?.value || "").trim();
      const situacao = sitEl?.value || "todas";
      if (limiteEl?.validity?.badInput) {
        throw new Error("Limite de resultados deve ser um número inteiro entre 1 e 50.");
      }
      const limite = parseStrictNonNegInt(limiteEl?.value ?? "", "Limite de resultados", {
        allowEmptyDefault: 10,
        min: 1,
        max: 50,
      });

      await ensureManifestLoaded("operadoras-ans");
      if (isStale()) return;
      if (!runtime.operadorasAnsData && runtime.operadorasAnsManifest) {
        runtime.operadorasAnsData = await loadOperadorasAns(runtime.operadorasAnsManifest, {
          baseUrl: runtime.operadorasAnsBaseUrl,
        });
        if (isStale()) return;
      }
      const payload = { consulta, situacao, limite };
      if (ufVal) payload.uf = ufVal;
      const res = consultarOperadoraAns(payload, {
        payload: runtime.operadorasAnsData || null,
        paramsBundle: runtime.paramsBundle,
      });
      if (isStale()) return;

      lastCompMeta = {
        ano_base_idss: res.ano_base_idss,
        competencia_igr: res.competencia_igr,
        competencia_nip: res.competencia_nip,
      };
      const compIgrBr = formatCompetenciaPtBr(res.competencia_igr);
      const compNipBr = formatCompetenciaPtBr(res.competencia_nip);

      clearAndShow(out, res.total_encontrado > 0 ? "ok" : "warn", { notifyJump });
      const opResumoUi =
        res.fonte_dados === "catalogo_nao_baixado"
          ? "Catálogo local indisponível"
          : formatPacienteText(res.resumo).replace(
              /\b(\d{4})-(0[1-9]|1[0-2])\b/g,
              "$2/$1",
            );
      out.appendChild(el("p", { class: "result-title" }, opResumoUi));
      if (res.fonte_dados === "catalogo_nao_baixado") {
        const notice = el("div", { class: "alert-box is-warn", role: "note" });
        notice.appendChild(
          document.createTextNode(
            "Os dados offline de operadoras ANS ainda não foram publicados neste ambiente. ",
          ),
        );
        const ansUrl = "https://www.gov.br/ans/pt-br";
        if (isSafeGovBrHttpsUrl(ansUrl)) {
          notice.appendChild(
            el(
              "a",
              { href: ansUrl, target: "_blank", rel: "noopener noreferrer" },
              "Consultar no portal oficial da ANS (gov.br) ↗",
            ),
          );
        }
        out.appendChild(notice);
      }
      out.appendChild(
        el(
          "p",
          { class: "status-note", role: "note" },
          "Competências mantidas separadamente: IGR e NIP podem se referir a meses distintos — não compare como a mesma competência.",
        ),
      );
      const compBadges = el("div", { class: "catalog-item-badges", style: "margin-bottom:0.55rem;" });
      compBadges.appendChild(
        el("span", { class: "op-ans-comp-badge" }, `IDSS ano-base: ${res.ano_base_idss || "n/d"}`),
      );
      compBadges.appendChild(
        el(
          "span",
          { class: "op-ans-comp-badge is-igr" },
          `IGR (/100 mil benef.) · comp.: ${compIgrBr}`,
        ),
      );
      compBadges.appendChild(
        el(
          "span",
          { class: "op-ans-comp-badge is-nip" },
          `NIP (%) · comp.: ${compNipBr}`,
        ),
      );
      out.appendChild(compBadges);

      if (res.resultados?.length) {
        // Visão desktop em tabela com rolagem horizontal segura
        const desktopWrap = el("div", { class: "op-ans-desktop-table" });
        const wrap = el("div", { class: "table-wrap" });
        const table = el("table");
        const thead = el("thead");
        const hr = el("tr");
        for (const h of [
          "Registro",
          "Operadora",
          "UF / Município",
          "Situação",
          "IDSS",
          "IGR (/100 mil)",
          "NIP (%)",
          "Comparar",
        ]) {
          hr.appendChild(el("th", { scope: "col" }, h));
        }
        thead.appendChild(hr);
        table.appendChild(thead);
        const tbody = el("tbody");
        for (const item of res.resultados) {
          const shortOpName = item.nome_fantasia || item.razao_social || item.registro_ans;
          const tr = el("tr");
          tr.appendChild(el("td", {}, item.registro_ans));
          const nameLabel = item.nome_fantasia
            ? `${item.nome_fantasia} (${item.razao_social})`
            : item.razao_social;
          tr.appendChild(el("td", {}, nameLabel));
          tr.appendChild(el("td", {}, `${item.uf} · ${item.municipio || "-"}`));
          tr.appendChild(el("td", {}, formatSituacaoAns(item.situacao)));
          tr.appendChild(
            el(
              "td",
              {},
              item.nota_idss
                ? `${formatDecimalPtBr(item.nota_idss)}${item.ano_base_idss ? ` (${item.ano_base_idss})` : ""}`
                : "n/d",
            ),
          );
          const itemIgrCompBr = formatCompetenciaPtBr(item.competencia_igr || res.competencia_igr);
          const tdIgr = el("td");
          tdIgr.appendChild(
            el(
              "span",
              { class: "op-ans-comp-badge is-igr" },
              item.igr ? `${formatDecimalPtBr(item.igr)} · ${itemIgrCompBr}` : "n/d",
            ),
          );
          tr.appendChild(tdIgr);
          const itemNipCompBr = formatCompetenciaPtBr(item.competencia_nip || res.competencia_nip);
          const tdNip = el("td");
          tdNip.appendChild(
            el(
              "span",
              { class: "op-ans-comp-badge is-nip" },
              item.resolutividade_nip_pct
                ? `${formatDecimalPtBr(item.resolutividade_nip_pct)}% · ${itemNipCompBr}`
                : "n/d",
            ),
          );
          tr.appendChild(tdNip);
          const tdCmp = el("td");
          const cmpBtn = el(
            "button",
            {
              type: "button",
              class: "preset-chip op-ans-compare-toggle",
              "data-compare-reg": item.registro_ans,
              "data-compare-name": shortOpName,
              "aria-pressed": selectedCompare.has(item.registro_ans) ? "true" : "false",
              "aria-label": `Comparar ${shortOpName} (${item.registro_ans})`,
            },
            selectedCompare.has(item.registro_ans) ? "Selecionada" : "Comparar",
          );
          cmpBtn.addEventListener("click", () => toggleCompareItem(item));
          tdCmp.appendChild(cmpBtn);
          tr.appendChild(tdCmp);
          tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        wrap.appendChild(table);
        desktopWrap.appendChild(wrap);
        out.appendChild(desktopWrap);

        // Visão mobile em cards (390×844 sem overflow horizontal)
        const cardList = el("ul", { class: "catalog-card-list op-ans-card-list" });
        for (const item of res.resultados) {
          const shortOpName = item.nome_fantasia || item.razao_social || item.registro_ans;
          const card = el("li", { class: "catalog-item-card" });
          const head = el("div", { class: "catalog-item-head" });
          head.appendChild(el("p", { class: "catalog-item-title" }, shortOpName));
          const cmpBtn = el(
            "button",
            {
              type: "button",
              class: "preset-chip op-ans-compare-toggle",
              "data-compare-reg": item.registro_ans,
              "data-compare-name": shortOpName,
              "aria-pressed": selectedCompare.has(item.registro_ans) ? "true" : "false",
              "aria-label": `Comparar ${shortOpName} (${item.registro_ans})`,
            },
            selectedCompare.has(item.registro_ans) ? "Selecionada" : "Comparar",
          );
          cmpBtn.addEventListener("click", () => toggleCompareItem(item));
          head.appendChild(cmpBtn);
          card.appendChild(head);
          card.appendChild(
            el(
              "p",
              { class: "catalog-item-meta" },
              `ANS ${item.registro_ans} · ${item.uf} · ${item.municipio || "-"} · ${formatSituacaoAns(item.situacao)}`,
            ),
          );
          const itemIgrCompBr = formatCompetenciaPtBr(item.competencia_igr || res.competencia_igr);
          const itemNipCompBr = formatCompetenciaPtBr(item.competencia_nip || res.competencia_nip);
          const badges = el("div", { class: "catalog-item-badges" });
          badges.appendChild(
            el(
              "span",
              { class: "op-ans-comp-badge" },
              item.nota_idss
                ? `IDSS: ${formatDecimalPtBr(item.nota_idss)} (${item.ano_base_idss || res.ano_base_idss || "n/d"})`
                : "IDSS: n/d",
            ),
          );
          badges.appendChild(
            el(
              "span",
              { class: "op-ans-comp-badge is-igr" },
              item.igr ? `IGR: ${formatDecimalPtBr(item.igr)}/100k · comp. ${itemIgrCompBr}` : "IGR: n/d",
            ),
          );
          badges.appendChild(
            el(
              "span",
              { class: "op-ans-comp-badge is-nip" },
              item.resolutividade_nip_pct
                ? `NIP: ${formatDecimalPtBr(item.resolutividade_nip_pct)}% · comp. ${itemNipCompBr}`
                : "NIP: n/d",
            ),
          );
          card.appendChild(badges);
          cardList.appendChild(card);
        }
        out.appendChild(cardList);
        syncCompareButtons();
      }
      renderCompareState();
      appendConsolidatedResultFooter(out, [
        res.nota_fiscalizacao_ans,
        res.aviso_nao_comercial,
        res.aviso_legal,
      ]);
    } catch (err) {
      if (!isStale()) renderError(out, err);
    }
  };

  const opReactive = registerReactiveTool({
    slug: "operadoras-ans",
    mode: "hybrid",
    formEl: form,
    debounceMs: 300,
    hybridInstantIds: ["op-ans-uf", "op-ans-situacao", "op-ans-limite"],
    hybridDebouncedIds: ["op-ans-consulta"],
    startActive: false,
    onRun: ({ isStale, reason }) => {
      void runOperadoras({ isStale, reason });
    },
  });

  navState.reactiveTools.set("operadoras-ans", {
    activate: ({ runInitial = true } = {}) => {
      renderCompareState();
      opReactive.activate({ runInitial });
    },
    deactivate: () => opReactive.deactivate(),
    runNow: (reason, opts) => opReactive.runNow(reason, opts),
    cancel: () => opReactive.cancel(),
  });

  navState.resetHooks.set("operadoras-ans", () => {
    opReactive.cancel();
    selectedCompare.clear();
    compareNotice = "";
    lastCompMeta = {};
    renderCompareState();
    clearResultBox(out);
  });
}

function wireCestaMedicamentos() {
  // Estado estritamente em memória da aba (sem persistência em armazenamento do navegador).
  const cestaItens = [];
  const panelCesta = document.getElementById("panel-cesta-medicamentos");
  const formAdd = document.getElementById("form-cesta-add");
  const formCalc = document.getElementById("form-cesta-calcular");
  const listaEl = document.getElementById("cesta-itens-lista");
  const inlineFeedbackEl = document.getElementById("cesta-inline-feedback");
  const btnLimpar = document.getElementById("btn-cesta-limpar");
  const out = document.getElementById("result-cesta-medicamentos");
  const consultaEl = document.getElementById("cesta-item-consulta");
  const caixasEl = document.getElementById("cesta-item-caixas");
  const precoEl = document.getElementById("cesta-item-preco");
  const ufEl = document.getElementById("cesta-uf");
  const mesesEl = document.getElementById("cesta-meses");
  const acListEl = document.getElementById("cesta-autocomplete-list");
  const acStatusEl = document.getElementById("cesta-autocomplete-status");

  let cestaCalcSeq = 0;
  let acTimerId = null;
  let acSeq = 0;
  let acActiveIdx = -1;
  let acOptionItems = [];
  let acStatusTransient = false;
  let cestaReactive = null;

  const setInlineFeedback = (msg = "") => {
    if (!inlineFeedbackEl) return;
    inlineFeedbackEl.textContent = msg;
    inlineFeedbackEl.hidden = !msg;
  };

  const clearPresetActive = () => {
    for (const chip of panelCesta?.querySelectorAll?.("[data-preset]") || []) {
      chip.classList.remove("is-active");
      chip.setAttribute("aria-pressed", "false");
    }
  };

  const setActiveOption = (nextIdx) => {
    const options = acListEl ? Array.from(acListEl.querySelectorAll('[role="option"]')) : [];
    if (options.length === 0) {
      acActiveIdx = -1;
      consultaEl?.removeAttribute?.("aria-activedescendant");
      return;
    }
    const clamped = Math.max(0, Math.min(options.length - 1, nextIdx));
    acActiveIdx = clamped;
    options.forEach((opt, i) => {
      const active = i === clamped;
      opt.setAttribute("aria-selected", active ? "true" : "false");
      opt.classList?.toggle("is-active", active);
    });
    const activeEl = options[clamped];
    if (activeEl?.id) {
      consultaEl?.setAttribute?.("aria-activedescendant", activeEl.id);
    }
    activeEl?.scrollIntoView?.({ block: "nearest" });
  };

  const closeAutocomplete = ({ clearStatus = false } = {}) => {
    if (acTimerId !== null) {
      window.clearTimeout(acTimerId);
      acTimerId = null;
    }
    acSeq += 1;
    acActiveIdx = -1;
    acOptionItems = [];
    if (acListEl) {
      acListEl.textContent = "";
      acListEl.hidden = true;
    }
    if (consultaEl) {
      consultaEl.setAttribute("aria-expanded", "false");
      consultaEl.removeAttribute?.("aria-activedescendant");
    }
    if ((clearStatus || acStatusTransient) && acStatusEl) {
      acStatusEl.textContent = "";
      acStatusEl.hidden = true;
      acStatusTransient = false;
    }
  };

  const parseValidatedUnitPrice = (raw) => {
    const precoRaw = String(raw ?? "").trim();
    if (!precoRaw) return null;
    const precoNorm = parseBrDecimal(precoRaw);
    if (!/^[0-9]+(?:\.[0-9]{1,2})?$/.test(precoNorm)) {
      throw new Error(
        "Preço pago unitário inválido. Use formato BRL válido com até 2 casas (ex.: 19,90 ou 1.234,56).",
      );
    }
    const [intPart, fracPart = ""] = precoNorm.split(".");
    const precoCents = BigInt(intPart) * 100n + BigInt(fracPart.padEnd(2, "0"));
    if (precoCents > 100000000n) {
      throw new Error("Preço pago unitário não pode exceder R$ 1.000.000,00.");
    }
    return precoNorm;
  };

  const formatPriceForInput = (norm) => (norm ? String(norm).replace(".", ",") : "");

  const invalidateAndClearResult = () => {
    cestaCalcSeq += 1;
    clearResultBox(out);
  };

  const runRecalc = async ({ force = false, isStale = () => false } = {}) => {
    if (!out) return;
    if (cestaItens.length === 0) {
      invalidateAndClearResult();
      if (force) {
        renderError(out, new Error("Adicione pelo menos 1 item à cesta antes de calcular."));
      }
      return;
    }
    if (!runtime.paramsBundle) return;
    const mySeq = ++cestaCalcSeq;
    const isCalcStale = () => isStale() || mySeq !== cestaCalcSeq;
    try {
      const uf = ufEl?.value || "SP";
      const mesesProjecao = validateNumericInput(mesesEl, "Horizonte de projeção", {
        min: 1,
        max: 24,
        integer: true,
        allowEmpty: true,
        emptyDefault: 12,
      });

      await ensureManifestLoaded("meds");
      if (isCalcStale()) return;
      for (const it of cestaItens) {
        await ensureMedsShardsForQuery(runtime, it.consulta, 10);
        if (isCalcStale()) return;
      }
      const res = planejarCestaMedicamentos(
        {
          itens: cestaItens.map((it) => ({ ...it })),
          uf,
          meses_projecao: mesesProjecao,
        },
        {
          paramsBundle: runtime.paramsBundle,
          indexItems: runtime.medsIndex.length > 0 ? runtime.medsIndex : null,
          shardByKey: Object.keys(runtime.medsShards).length > 0 ? runtime.medsShards : null,
        },
      );
      if (isCalcStale()) return;

      clearAndShow(out, "ok");
      out.appendChild(el("p", { class: "result-title" }, formatPctPtBr(res.resumo)));
      out.appendChild(
        el(
          "p",
          { class: "status-note" },
          `UF: ${res.uf} (ICMS modal ${formatPctPtBr(res.icms_uf_pct)}%) · Projeção: ${res.meses_projecao} mês(es) · Base: ${formatEnumLabel("base_calculo_economia", res.base_calculo_economia)}.`,
        ),
      );

      const kpiGrid = el("div", { class: "cesta-kpi-grid" });
      const addKpi = (label, value, sub = "") => {
        const card = el("div", { class: "cesta-kpi-card kpi-box" });
        card.appendChild(el("p", { class: "cesta-kpi-label", "data-share-label": "true" }, label));
        card.appendChild(
          el("p", { class: "cesta-kpi-value", "data-share-value": "true" }, value || "n/d"),
        );
        if (sub)
          card.appendChild(el("p", { class: "cesta-kpi-sub", "data-share-sub": "true" }, sub));
        kpiGrid.appendChild(card);
      };
      addKpi(
        "Referência / mês",
        res.total_mensal_referencia_base_brl || "—",
        res.total_projetado_referencia_base_brl
          ? `${res.meses_projecao}m: ${res.total_projetado_referencia_base_brl}`
          : "",
      );
      addKpi(
        "Economia SUS / PFPB",
        res.economia_mensal_sus_pfpb_brl || "—",
        res.economia_projetada_sus_pfpb_brl
          ? `${res.meses_projecao}m: ${res.economia_projetada_sus_pfpb_brl}`
          : "",
      );
      addKpi(
        "Economia Genéricos",
        res.economia_mensal_generico_brl || "—",
        res.economia_projetada_generico_brl
          ? `${res.meses_projecao}m: ${res.economia_projetada_generico_brl}`
          : "",
      );
      addKpi(
        "Distribuição de canais",
        `${res.itens_gratuitos_sus_pfpb ?? 0} gratuito(s)`,
        `${res.itens_com_generico_registrado ?? 0} c/ genérico · ${res.itens_acima_pmc ?? 0} acima do PMC`,
      );
      out.appendChild(kpiGrid);

      if (res.itens?.length) {
        const ul = el("ul", { class: "result-list" });
        for (const it of res.itens) {
          const li = el("li");
          const label = it.principio_ativo || it.consulta;
          li.appendChild(el("strong", {}, label));
          li.appendChild(
            document.createTextNode(` — Canal: ${it.canal_principal} (${it.caixas_por_mes} cx/mês)`),
          );
          if (it.custo_mensal_pmc_brl) {
            li.appendChild(document.createTextNode(` · PMC/mês: ${it.custo_mensal_pmc_brl}`));
          }
          if (it.custo_mensal_menor_generico_brl) {
            li.appendChild(
              document.createTextNode(` · Menor genérico/mês: ${it.custo_mensal_menor_generico_brl}`),
            );
          }
          if (
            Array.isArray(it.outros_principios_encontrados) &&
            it.outros_principios_encontrados.length > 0
          ) {
            appendSaltAmbiguityWarning(li, it.consulta, it.outros_principios_encontrados);
          }
          if (Array.isArray(it.observacoes) && it.observacoes.length > 0) {
            const obsUl = el("ul", { class: "result-list" });
            for (const obs of it.observacoes) {
              obsUl.appendChild(el("li", {}, String(obs)));
            }
            li.appendChild(obsUl);
          }
          ul.appendChild(li);
        }
        out.appendChild(ul);
      }
      if (res.roteiro_canais?.length) {
        appendList(
          out,
          "Roteiro sugerido por canal de retirada",
          res.roteiro_canais.map(
            (r) => `${r.canal}: ${r.itens.join(", ")} — ${r.orientacao}`,
          ),
        );
      }
      appendConsolidatedResultFooter(out, [
        res.nota_economia,
        res.aviso_nao_substituicao,
        res.aviso_legal,
      ]);
    } catch (err) {
      if (!isCalcStale()) renderError(out, err);
    }
  };

  const renderLista = () => {
    if (!listaEl) return;
    listaEl.textContent = "";
    if (cestaItens.length === 0) {
      listaEl.textContent = "Nenhum item adicionado ainda (estado mantido somente em memória).";
      setInlineFeedback("");
      return;
    }
    const ul = el("ul", { class: "cesta-items-list" });
    cestaItens.forEach((it, idx) => {
      const li = el("li", { class: "cesta-item-row" });
      const head = el("div", { class: "cesta-item-head" });
      head.appendChild(el("strong", {}, it.consulta));
      const rmBtn = el(
        "button",
        {
          type: "button",
          class: "btn-secondary btn-sm",
          "aria-label": `Remover ${it.consulta} da cesta`,
        },
        "Remover",
      );
      rmBtn.addEventListener("click", () => {
        cestaItens.splice(idx, 1);
        clearPresetActive();
        renderLista();
        if (cestaItens.length === 0) {
          invalidateAndClearResult();
          consultaEl?.focus?.();
        } else {
          const nextButtons = listaEl?.querySelectorAll?.(".cesta-item-head button") || [];
          const focusTarget = nextButtons[Math.min(idx, nextButtons.length - 1)];
          focusTarget?.focus?.();
          cestaReactive?.runNow("remove-item", { force: false });
        }
      });
      head.appendChild(rmBtn);
      li.appendChild(head);

      const controls = el("div", { class: "cesta-item-controls" });
      const stepper = el("div", { class: "cesta-stepper", role: "group", "aria-label": `Quantidade de caixas para ${it.consulta}` });
      const decBtn = el(
        "button",
        {
          type: "button",
          class: "cesta-stepper-btn",
          "data-stepper": "dec",
          "aria-label": `Diminuir caixas de ${it.consulta}`,
        },
        "−",
      );
      decBtn.disabled = it.caixas_por_mes <= 1;
      const qtySpan = el("span", { class: "cesta-stepper-val" }, `${it.caixas_por_mes} cx`);
      const incBtn = el(
        "button",
        {
          type: "button",
          class: "cesta-stepper-btn",
          "data-stepper": "inc",
          "aria-label": `Aumentar caixas de ${it.consulta}`,
        },
        "+",
      );
      incBtn.disabled = it.caixas_por_mes >= 30;

      const updateStep = (delta) => {
        const nextQty = Math.min(30, Math.max(1, it.caixas_por_mes + delta));
        if (nextQty === it.caixas_por_mes) return;
        it.caixas_por_mes = nextQty;
        qtySpan.textContent = `${nextQty} cx`;
        decBtn.disabled = nextQty <= 1;
        incBtn.disabled = nextQty >= 30;
        clearPresetActive();
        cestaReactive?.runNow("stepper", { force: false });
      };
      decBtn.addEventListener("click", () => updateStep(-1));
      incBtn.addEventListener("click", () => updateStep(1));
      stepper.appendChild(decBtn);
      stepper.appendChild(qtySpan);
      stepper.appendChild(incBtn);
      controls.appendChild(stepper);

      const priceWrap = el("span", { class: "cesta-inline-price" });
      priceWrap.appendChild(document.createTextNode("Pago R$"));
      const priceInput = el("input", {
        type: "text",
        inputmode: "decimal",
        autocomplete: "off",
        placeholder: "opcional",
        value: formatPriceForInput(it.preco_referencia_pago_brl),
        "aria-label": `Preço unitário pago em reais para ${it.consulta}`,
        "aria-describedby": "cesta-inline-feedback",
      });
      priceInput.addEventListener("input", () => {
        try {
          const parsed = parseValidatedUnitPrice(priceInput.value);
          if (parsed === null) delete it.preco_referencia_pago_brl;
          else it.preco_referencia_pago_brl = parsed;
          priceInput.removeAttribute("aria-invalid");
          setInlineFeedback("");
          clearPresetActive();
          cestaReactive?.runNow("inline-price", { force: false });
        } catch (err) {
          priceInput.setAttribute("aria-invalid", "true");
          setInlineFeedback(err instanceof Error ? err.message : String(err));
        }
      });
      priceWrap.appendChild(priceInput);
      controls.appendChild(priceWrap);
      li.appendChild(controls);
      ul.appendChild(li);
    });
    listaEl.appendChild(ul);
  };

  const runAutocomplete = async (queryRaw) => {
    const query = String(queryRaw ?? "").trim();
    if (!acListEl || !consultaEl) return;
    if (query.length < 2) {
      closeAutocomplete({ clearStatus: true });
      return;
    }
    const mySeq = ++acSeq;
    try {
      await ensureManifestLoaded("meds");
      if (mySeq !== acSeq) return;
      if (!runtime.medsManifest) {
        acListEl.textContent = "";
        acListEl.hidden = true;
        acOptionItems = [];
        acActiveIdx = -1;
        consultaEl.setAttribute("aria-expanded", "false");
        consultaEl.removeAttribute?.("aria-activedescendant");
        if (acStatusEl) {
          acStatusEl.textContent =
            "Catálogo completo ANVISA/CMED não publicado neste ambiente — você pode digitar o princípio ativo/sal manualmente (ex.: losartana potassica 50mg).";
          acStatusEl.hidden = false;
        }
        acStatusTransient = false;
        return;
      }
      await ensureMedsShardsForQuery(runtime, query, 8);
      if (mySeq !== acSeq) return;
      const res = consultarMedicamentoUnificado(
        { consulta: query, uf: ufEl?.value || "SP", limite: 8 },
        runtime.paramsBundle,
        runtime.medsIndex,
        runtime.medsShards,
      );
      if (mySeq !== acSeq) return;
      acListEl.textContent = "";
      if (!Array.isArray(res.resultados) || res.resultados.length === 0) {
        acListEl.hidden = true;
        acOptionItems = [];
        acActiveIdx = -1;
        consultaEl.setAttribute("aria-expanded", "false");
        consultaEl.removeAttribute?.("aria-activedescendant");
        if (acStatusEl) {
          acStatusEl.textContent =
            "Nenhuma sugestão exata no catálogo local — você pode adicionar o texto digitado manualmente.";
          acStatusEl.hidden = false;
        }
        acStatusTransient = false;
        return;
      }
      if (acStatusEl) {
        acStatusEl.textContent = `${res.resultados.length} sugestão(ões) encontrada(s). Use ↑/↓ e Enter ou clique para preencher o sal exato.`;
        acStatusEl.hidden = false;
      }
      acStatusTransient = true;
      acOptionItems = [];
      acActiveIdx = -1;
      for (const item of res.resultados) {
        const label = String(item.principio_ativo || item.nome_produto || "").trim();
        if (!label) continue;
        const optIdx = acOptionItems.length;
        acOptionItems.push(label);
        const optLi = el("li", {
          id: `cesta-ac-opt-${optIdx}`,
          class: "cesta-ac-option",
          role: "option",
          "aria-selected": "false",
        });
        optLi.appendChild(el("strong", {}, label));
        if (item.farmacia_popular_gratuito) {
          optLi.appendChild(
            el(
              "span",
              { class: "badge badge-green", title: "Gratuito na Farmácia Popular" },
              "PFPB",
            ),
          );
        }
        if (item.rename_componentes?.length) {
          const renameTitle = item.rename_componentes
            .map((c) => {
              const key = String(c).toUpperCase();
              return RENAME_COMPONENT_TITLES[key] ? `${key}: ${RENAME_COMPONENT_TITLES[key]}` : key;
            })
            .join(" · ");
          optLi.appendChild(
            el(
              "span",
              { class: "badge badge-accent", title: renameTitle },
              item.rename_componentes.join("/"),
            ),
          );
        }
        optLi.addEventListener("pointerdown", (ev) => {
          ev.preventDefault();
          consultaEl.value = label;
          closeAutocomplete({ clearStatus: true });
          caixasEl?.focus?.();
        });
        acListEl.appendChild(optLi);
      }
      acListEl.hidden = acOptionItems.length === 0;
      consultaEl.setAttribute("aria-expanded", acOptionItems.length > 0 ? "true" : "false");
      consultaEl.removeAttribute?.("aria-activedescendant");
    } catch {
      if (mySeq === acSeq) {
        acListEl.hidden = true;
        acOptionItems = [];
        acActiveIdx = -1;
        consultaEl.setAttribute("aria-expanded", "false");
        consultaEl.removeAttribute?.("aria-activedescendant");
        if (acStatusEl) {
          acStatusEl.textContent =
            "Sugestões automáticas indisponíveis agora — digite o princípio ativo/sal manualmente.";
          acStatusEl.hidden = false;
        }
        acStatusTransient = false;
      }
    }
  };

  consultaEl?.addEventListener("input", () => {
    if (acTimerId !== null) window.clearTimeout(acTimerId);
    const val = (consultaEl.value || "").trim();
    if (val.length < 2) {
      closeAutocomplete({ clearStatus: true });
      return;
    }
    acTimerId = window.setTimeout(() => {
      acTimerId = null;
      void runAutocomplete(val);
    }, 300);
  });

  consultaEl?.addEventListener("keydown", (ev) => {
    const isOpen = Boolean(acListEl && !acListEl.hidden && acOptionItems.length > 0);
    if (ev.key === "Escape") {
      if (isOpen) ev.preventDefault();
      closeAutocomplete({ clearStatus: false });
      return;
    }
    if (!isOpen) return;
    if (ev.key === "ArrowDown") {
      ev.preventDefault();
      const next = acActiveIdx < acOptionItems.length - 1 ? acActiveIdx + 1 : 0;
      setActiveOption(next);
    } else if (ev.key === "ArrowUp") {
      ev.preventDefault();
      const prev = acActiveIdx > 0 ? acActiveIdx - 1 : acOptionItems.length - 1;
      setActiveOption(prev);
    } else if (ev.key === "Home") {
      ev.preventDefault();
      setActiveOption(0);
    } else if (ev.key === "End") {
      ev.preventDefault();
      setActiveOption(acOptionItems.length - 1);
    } else if (ev.key === "Enter" && acActiveIdx >= 0 && acActiveIdx < acOptionItems.length) {
      ev.preventDefault();
      consultaEl.value = acOptionItems[acActiveIdx];
      closeAutocomplete({ clearStatus: true });
      caixasEl?.focus?.();
    }
  });

  const acWrapEl = consultaEl?.closest?.(".cesta-ac-wrap");
  acWrapEl?.addEventListener("focusout", (ev) => {
    if (!ev.relatedTarget || !acWrapEl.contains(ev.relatedTarget)) {
      closeAutocomplete({ clearStatus: false });
    }
  });
  document.addEventListener("click", (ev) => {
    if (acWrapEl && ev.target instanceof Node && !acWrapEl.contains(ev.target)) {
      closeAutocomplete({ clearStatus: false });
    }
  });

  const addItemToBasket = (rawConsulta, rawCaixas = 1, rawPreco = "") => {
    const consulta = String(rawConsulta ?? "").trim();
    if (consulta.length < 2) {
      throw new Error("Informe pelo menos 2 caracteres para o nome/princípio ativo.");
    }
    assertZeroPii({ consulta }, "cesta");
    const caixas = Number(rawCaixas);
    if (!Number.isSafeInteger(caixas) || caixas < 1 || caixas > 30) {
      throw new Error("Caixas por mês deve ser um inteiro entre 1 e 30.");
    }
    const parsedPrice = parseValidatedUnitPrice(rawPreco);
    const normConsulta = normalizeCatalogText(consulta);
    const existing = cestaItens.find(
      (it) => normalizeCatalogText(it.consulta) === normConsulta,
    );
    if (existing) {
      existing.caixas_por_mes = Math.min(30, existing.caixas_por_mes + caixas);
      if (parsedPrice !== null) {
        existing.preco_referencia_pago_brl = parsedPrice;
      }
      return { item: existing, merged: true };
    }
    if (cestaItens.length >= 25) {
      throw new Error("Limite máximo de 25 medicamentos por cesta atingido.");
    }
    const item = { consulta, caixas_por_mes: caixas };
    if (parsedPrice !== null) {
      item.preco_referencia_pago_brl = parsedPrice;
    }
    cestaItens.push(item);
    return { item, merged: false };
  };

  formAdd?.addEventListener("submit", (e) => {
    e.preventDefault();
    try {
      const caixas = validateNumericInput(caixasEl, "Caixas por mês", {
        min: 1,
        max: 30,
        integer: true,
        allowEmpty: false,
      });
      const { item, merged } = addItemToBasket(
        consultaEl?.value || "",
        caixas,
        precoEl?.value || "",
      );
      if (consultaEl) consultaEl.value = "";
      if (precoEl) precoEl.value = "";
      closeAutocomplete({ clearStatus: true });
      setInlineFeedback(
        merged
          ? `Este item já estava na cesta — quantidade atualizada para ${item.caixas_por_mes} caixa(s)/mês.`
          : "",
      );
      clearPresetActive();
      renderLista();
      cestaReactive?.runNow("add-item", { force: false });
    } catch (err) {
      setInlineFeedback(err instanceof Error ? err.message : String(err));
    }
  });

  cestaReactive = registerReactiveTool({
    slug: "cesta-medicamentos",
    mode: "instant",
    formEl: formCalc,
    startActive: false,
    guard: () => cestaItens.length > 0,
    onRun: ({ reason, isStale }) => {
      void runRecalc({ force: reason === "submit", isStale });
    },
    onClear: () => {
      invalidateAndClearResult();
    },
  });

  navState.reactiveTools.set("cesta-medicamentos", {
    activate: ({ runInitial = true } = {}) => {
      if (cestaItens.length === 0) {
        invalidateAndClearResult();
        cestaReactive.activate({ runInitial: false });
        return;
      }
      cestaReactive.activate({ runInitial });
    },
    deactivate: () => {
      closeAutocomplete({ clearStatus: false });
      cestaReactive.deactivate();
    },
    runNow: (reason, opts) => cestaReactive.runNow(reason, opts),
    cancel: () => {
      cestaCalcSeq += 1;
      closeAutocomplete({ clearStatus: false });
      cestaReactive.cancel();
    },
  });

  bindPresetButtons(panelCesta, {
    onApply: ({ button }) => {
      if (button?.getAttribute("data-cesta-preset") !== "hipertensao-diabetes") return;
      cestaItens.length = 0;
      addItemToBasket("losartana potassica 50mg", 1, "");
      addItemToBasket("cloridrato de metformina 850mg", 1, "");
      closeAutocomplete({ clearStatus: true });
      setInlineFeedback("");
      renderLista();
      cestaReactive.runNow("preset", { force: false });
    },
  });

  navState.resetHooks.set("cesta-medicamentos", () => {
    cestaItens.length = 0;
    closeAutocomplete({ clearStatus: true });
    setInlineFeedback("");
    clearPresetActive();
    renderLista();
    invalidateAndClearResult();
  });

  navState.handoffHandlers.set("cesta-medicamentos", (handoff) => {
    const consulta = String(handoff?.consulta || "").trim();
    const uf = String(handoff?.uf || "").trim().toUpperCase();
    if (uf && UF_SET.has(uf) && ufEl) {
      ufEl.value = uf;
    }
    if (consulta.length >= 2 && cestaItens.length < 25) {
      try {
        addItemToBasket(consulta, 1, "");
        clearPresetActive();
        renderLista();
      } catch {
        // Ignora entrada inválida em handoff transitório.
      }
    }
    if (cestaItens.length > 0) {
      void runRecalc({ force: false });
      return { skipInitialRun: true };
    }
    return undefined;
  });

  btnLimpar?.addEventListener("click", () => {
    cestaItens.length = 0;
    closeAutocomplete({ clearStatus: true });
    setInlineFeedback("");
    clearPresetActive();
    renderLista();
    invalidateAndClearResult();
  });
}

function wireImportacaoPf() {
  const catEl = document.getElementById("imp-categoria");
  const destinoEl = document.getElementById("imp-destino");
  const emissaoEl = document.getElementById("imp-data-emissao");
  const refEl = document.getElementById("imp-data-ref");
  const valorEl = document.getElementById("imp-valor-usd");
  const prescLabelEl = document.getElementById("imp-prescricao-label");
  const authLabelEl = document.getElementById("imp-autorizacao-label");
  const valorLabelEl = document.getElementById("imp-valor-label");
  const submitBtnEl = document.getElementById("imp-submit-btn");
  const resultTitleEl = document.getElementById("imp-result-title");
  const destinoNoteEl = document.getElementById("imp-destino-note");

  applyBrDateMask(emissaoEl);
  applyBrDateMask(refEl);

  const fillRefDateIfEmpty = () => {
    if (refEl && !String(refEl.value || "").trim()) {
      const todayBr = formatIsoToBrDate(todayIsoLocal());
      refEl.value = todayBr;
    }
  };
  if (refEl && !refEl.value) {
    const todayBr = formatIsoToBrDate(todayIsoLocal());
    refEl.defaultValue = todayBr;
    refEl.value = todayBr;
  }

  const syncDestinoLabels = () => {
    const isPj = destinoEl?.value === "unidade_saude_pj";
    if (prescLabelEl) {
      prescLabelEl.textContent = isPj
        ? "Possui justificativa técnica / prescrição institucional"
        : "Possui prescrição médica válida";
    }
    if (authLabelEl) {
      authLabelEl.textContent = isPj
        ? "Possui licença / autorização ANVISA (RDC 488/2021)"
        : "Possui autorização / cadastro gov.br ANVISA";
    }
    if (valorLabelEl) {
      valorLabelEl.textContent = isPj
        ? "Valor estimado da remessa PJ em USD (opcional)"
        : "Valor estimado em USD (opcional)";
    }
    if (submitBtnEl) {
      submitBtnEl.textContent = isPj
        ? "Avaliar enquadramento PJ (RDC 488)"
        : "Avaliar importação PF";
    }
    if (resultTitleEl) {
      resultTitleEl.textContent = isPj
        ? "Enquadramento PJ / Clínica (RDC 488)"
        : "Enquadramento PF (ANVISA / Receita)";
    }
    if (destinoNoteEl) {
      destinoNoteEl.hidden = !isPj;
      destinoNoteEl.textContent = isPj
        ? "Para clínicas, hospitais e demais pessoas jurídicas aplica-se o rito institucional da RDC ANVISA nº 488/2021 (não se enquadra como importação PF)."
        : "";
    }
  };
  syncDestinoLabels();
  destinoEl?.addEventListener("change", syncDestinoLabels);

  bindSplitReactiveTool({
    slug: "importacao-pf",
    panelId: "panel-importacao-pf",
    formId: "form-importacao-pf",
    outId: "result-importacao-pf",
    onAfterPreset: () => {
      syncDestinoLabels();
      if (catEl?.value === "derivado_cannabis_rdc660") {
        fillRefDateIfEmpty();
      }
    },
    onExtraReset: () => {
      syncDestinoLabels();
      fillRefDateIfEmpty();
    },
    runFn: ({ outEl, reason, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        syncDestinoLabels();
        const categoria = catEl?.value || "medicamento_sem_registro";
        const modalidade =
          document.getElementById("imp-modalidade")?.value || "remessa_expressa_ou_postal";
        const destino = destinoEl?.value || "uso_proprio_ou_individual";
        const valorRaw = (valorEl?.value || "").trim();
        const isCannabis = categoria === "derivado_cannabis_rdc660";
        const emissaoRaw = isCannabis ? (emissaoEl?.value || "").trim() : "";
        let refRaw = isCannabis ? (refEl?.value || "").trim() : "";
        const prescricao = Boolean(document.getElementById("imp-prescricao")?.checked);
        const autorizacao = Boolean(document.getElementById("imp-autorizacao")?.checked);

        if (isCannabis && (reason === "initial" || reason === "preset" || (reason === "submit" && emissaoRaw))) {
          if (!refRaw) {
            fillRefDateIfEmpty();
            refRaw = (refEl?.value || "").trim();
          }
        }

        const payload = {
          categoria_produto: categoria,
          modalidade_transporte: modalidade,
          destino_uso: destino,
          possui_prescricao_valida: prescricao,
          possui_autorizacao_anvisa: autorizacao,
        };
        if (valorRaw) {
          const valorNorm = parseBrDecimal(valorRaw);
          if (!valorNorm) {
            throw new Error("Valor estimado em USD inválido (ex.: 250,00 ou 10.000,00).");
          }
          payload.valor_estimado_usd = valorNorm;
        }
        if (isCannabis && emissaoRaw) {
          if (/^\d{2}\/\d{2}\/\d{4}$/.test(emissaoRaw)) {
            payload.data_emissao_autorizacao_cannabis = emissaoRaw;
          } else if (reason === "submit") {
            throw new Error("Data de emissão da autorização Cannabis deve estar em dd/mm/aaaa.");
          }
        }
        if (isCannabis && refRaw && payload.data_emissao_autorizacao_cannabis) {
          if (/^\d{2}\/\d{2}\/\d{4}$/.test(refRaw)) {
            payload.data_referencia = refRaw;
          } else if (reason === "submit") {
            throw new Error("Data de referência deve estar no formato dd/mm/aaaa.");
          }
        }

        const res = avaliarImportacaoExcepcionalPf(payload, runtime.paramsBundle);
        const tone =
          res.status === "redirecionar_pj_rdc488"
            ? "alert"
            : res.status === "atencao_pendencias"
              ? "warn"
              : "ok";
        clearAndShow(outEl, tone, { notifyJump });
        if (tone !== "ok") {
          appendAlertBanner(
            outEl,
            tone === "alert"
              ? "Destino PJ / unidade de saúde: redirecionar para o rito institucional da RDC ANVISA nº 488/2021."
              : "Há pendências documentais ou regulatórias a conferir antes do embarque ou desembaraço.",
            { warn: tone === "warn" },
          );
        }
        outEl.appendChild(el("p", { class: "result-title" }, formatPacienteText(res.resumo)));
        const regLabel =
          res.destino_uso === "unidade_saude_pj"
            ? "RDC 488/2021 (PJ)"
            : res.categoria_produto === "derivado_cannabis_rdc660"
              ? "RDC 660/2022"
              : res.categoria_produto === "substancia_controlada_344"
                ? "Port. 344 + RDC 81"
                : "RDC 81/2008";
        const aduLabel =
          res.destino_uso === "unidade_saude_pj"
            ? "Rito PJ (RDC 488)"
            : res.modalidade_transporte === "bagagem_acompanhada"
              ? "Bagagem acompanhada"
              : res.aliquota_zero_ii_aplicavel
                ? "Alíquota 0% de II"
                : res.excede_limite_aliquota_zero_ii
                  ? "Acima de US$ 10 mil"
                  : "Regime aduaneiro PF";
        const kpis = [
          {
            label: "Regime regulatório",
            value: regLabel,
            sub: formatPacienteText(res.regime_regulatorio),
            tone,
          },
          {
            label: "Regime aduaneiro",
            value: aduLabel,
            sub: formatPacienteText(res.regime_aduaneiro),
          },
        ];
        if (res.data_validade_autorizacao_cannabis_iso) {
          const brVal = formatIsoToBrDate(res.data_validade_autorizacao_cannabis_iso);
          const dias = res.dias_restantes_ou_vencidos_cannabis;
          const prazoTexto =
            dias < 0
              ? `vencida há ${Math.abs(dias)} dia(s)`
              : dias === 0
                ? "vence hoje"
                : `vence em ${dias} dia(s)`;
          kpis.push({
            label: "Autorização RDC 660",
            value: brVal,
            sub: `${formatEnumLabel("status_autorizacao_cannabis", res.status_autorizacao_cannabis)} · ${prazoTexto}`,
            tone: dias < 0 ? "alert" : "ok",
          });
        }
        appendAnsKpiGrid(outEl, kpis);
        appendList(
          outEl,
          "Pendências identificadas",
          (res.pendencias || []).map((msg) => formatCitizenText(msg)).map(formatPctPtBr),
        );
        appendList(
          outEl,
          "Documentos exigidos",
          (res.documentos_exigidos || []).map((msg) => formatPacienteText(msg)),
        );
        appendList(
          outEl,
          "Passos administrativos oficiais",
          (res.passos_administrativos || []).map(
            (p) => `${p.ordem}. ${p.canal}: ${formatPacienteText(p.acao)}`,
          ),
        );
        appendList(
          outEl,
          "Alertas regulatórios e aduaneiros",
          (res.alertas || []).map((msg) => formatCitizenText(msg)).map(formatPctPtBr),
        );
        appendNormativeNote(outEl, res.nota_monitoramento_normativo);
        appendConsolidatedResultFooter(outEl, [res.aviso_etico, res.aviso_legal]);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });
}

function wireOpmSigtap() {
  const form = document.getElementById("form-opm-sigtap");
  const out = document.getElementById("result-opm-sigtap");
  const consultaEl = document.getElementById("opm-consulta");
  const subgrupoSel = document.getElementById("opm-subgrupo");
  const limiteEl = document.getElementById("opm-limite");
  const chipsEl = document.getElementById("opm-example-chips");

  const chipGroup = bindFilterChipGroup(chipsEl, {
    attr: "data-opm-query",
    getValue: () => (consultaEl?.value || "").trim().toLocaleLowerCase("pt-BR"),
    onSelect: (queryText) => {
      if (consultaEl) {
        consultaEl.value = queryText;
        chipGroup.sync(queryText.toLocaleLowerCase("pt-BR"));
        opmReactive.runNow("chip", { force: true });
      }
    },
  });

  consultaEl?.addEventListener("input", () => {
    chipGroup.sync((consultaEl.value || "").trim().toLocaleLowerCase("pt-BR"));
  });

  const appendOpmGuideAndChecklist = (container, res) => {
    if (res.roteiro_acesso) {
      appendList(
        container,
        res.roteiro_acesso.titulo,
        (res.roteiro_acesso.fluxo_administrativo || []).map(formatPacienteText),
      );
      container.appendChild(
        el("p", { class: "status-note" }, formatPacienteText(res.roteiro_acesso.observacao_gratuidade)),
      );
    }
    const ctaRow = el("div", { class: "result-actions-inline no-print", style: "margin:0.65rem 0;" });
    ctaRow.appendChild(
      el(
        "a",
        {
          href: "./unidades-sus/",
          class: "handoff-link-btn",
          "data-open-cnes-hab": "cer",
        },
        "Localizar unidades CER no CNES →",
      ),
    );
    ctaRow.appendChild(
      el(
        "a",
        {
          href: "https://vstiago.github.io/direitos-br/passe-livre-pcd/",
          class: "handoff-link-btn",
        },
        "Passe Livre PcD (direitos-br) →",
      ),
    );
    container.appendChild(ctaRow);
    appendList(
      container,
      "Checklist documental (apresentar presencialmente)",
      (res.checklist_documental || []).map(formatPacienteText),
    );
  };

  const runOpm = async ({ isStale = () => false, reason = "submit" } = {}) => {
    if (!out) return;
    const notifyJump = shouldNotifyReasonGlobal(reason);
    try {
      const consulta = (consultaEl?.value || "").trim();
      const subgrupo = subgrupoSel?.value || "todos";
      chipGroup.sync(consulta.toLocaleLowerCase("pt-BR"));

      // Estado inicial ou busca vazia: exibe guia gratuito e checklist documental imediatamente sem fetch
      if (consulta.length === 1 && reason !== "submit") {
        clearAndShow(out, "warn", { notifyJump: false });
        out.appendChild(
          el(
            "p",
            { class: "status-note" },
            "Digite ao menos 2 caracteres ou código SIGTAP de 10 dígitos.",
          ),
        );
        return;
      }
      if (consulta.length < 2) {
        if (reason === "submit") {
          throw new Error("Digite ao menos 2 caracteres ou código SIGTAP de 10 dígitos.");
        }
        if (!runtime.paramsBundle) return;
        const guideRes = consultarOpmSigtap(
          { consulta: "cadeira de rodas", subgrupo, limite: 1 },
          null,
          runtime.paramsBundle,
        );
        clearAndShow(out, "ok", { notifyJump: false });
        out.appendChild(
          el("p", { class: "result-title" }, "Como obter órteses, próteses e materiais gratuitamente pelo SUS"),
        );
        appendOpmGuideAndChecklist(out, guideRes);
        appendNormativeNote(out, guideRes.nota_monitoramento_normativo);
        appendConsolidatedResultFooter(out, [
          guideRes.aviso_valores_sigtap,
          guideRes.aviso_nao_clinico,
          guideRes.aviso_legal,
        ]);
        return;
      }

      if (limiteEl?.validity?.badInput) {
        throw new Error("Limite de resultados deve ser inteiro entre 1 e 50.");
      }
      const limite = parseStrictNonNegInt(limiteEl?.value ?? "", "Limite de resultados", {
        allowEmptyDefault: 15,
        min: 1,
        max: 50,
      });
      await ensureManifestLoaded("opm-sigtap");
      if (isStale()) return;
      if (!runtime.opmSigtapData && runtime.opmSigtapManifest) {
        runtime.opmSigtapData = await loadOpmSigtap(runtime.opmSigtapManifest, {
          baseUrl: runtime.opmSigtapBaseUrl,
        });
        if (isStale()) return;
      }
      const res = consultarOpmSigtap(
        { consulta, subgrupo, limite },
        runtime.opmSigtapData || null,
        runtime.paramsBundle || null,
      );
      if (isStale()) return;

      clearAndShow(out, res.total_encontrados > 0 ? "ok" : "warn", { notifyJump });
      const opmResumoUi =
        res.fonte_dados === "catalogo_nao_baixado"
          ? "Catálogo local indisponível"
          : formatPacienteText(res.resumo);
      out.appendChild(el("p", { class: "result-title" }, opmResumoUi));
      if (res.fonte_dados === "catalogo_nao_baixado") {
        appendAlertBanner(
          out,
          "Os códigos SIGTAP Grupo 07 ainda não foram publicados neste ambiente. O roteiro administrativo gratuito e o checklist abaixo continuam válidos.",
          { warn: true },
        );
      }
      if (res.procedimentos?.length) {
        const wrap = el("div", { class: "table-wrap" });
        const table = el("table");
        const thead = el("thead");
        const hr = el("tr");
        for (const h of ["Código", "Procedimento", "Subgrupo", "SA", "SH", "SP", "Via"]) {
          hr.appendChild(el("th", { scope: "col" }, h));
        }
        thead.appendChild(hr);
        table.appendChild(thead);
        const tbody = el("tbody");
        for (const item of res.procedimentos) {
          const tr = el("tr");
          tr.appendChild(el("td", {}, item.co_procedimento));
          tr.appendChild(el("td", {}, item.no_procedimento));
          tr.appendChild(el("td", {}, item.subgrupo));
          tr.appendChild(el("td", {}, item.valor_sa_brl));
          tr.appendChild(el("td", {}, item.valor_sh_brl));
          tr.appendChild(el("td", {}, item.valor_sp_brl));
          tr.appendChild(
            el(
              "td",
              {},
              item.via_roteamento === "servico_ostomizados"
                ? "Serviço Ostomizados"
                : "CER / Oficina (2208–2211)",
            ),
          );
          tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        wrap.appendChild(table);
        out.appendChild(wrap);
      }
      appendOpmGuideAndChecklist(out, res);
      appendNormativeNote(out, res.nota_monitoramento_normativo);
      appendConsolidatedResultFooter(out, [
        res.aviso_valores_sigtap,
        res.aviso_nao_clinico,
        res.aviso_legal,
      ]);
    } catch (err) {
      if (!isStale()) renderError(out, err);
    }
  };

  const opmReactive = registerReactiveTool({
    slug: "opm-sigtap",
    mode: "hybrid",
    formEl: form,
    debounceMs: 300,
    guard: () => true,
    hybridInstantIds: ["opm-subgrupo", "opm-limite"],
    hybridDebouncedIds: ["opm-consulta"],
    startActive: false,
    onRun: ({ isStale, reason }) => {
      void runOpm({ isStale, reason });
    },
  });

  navState.reactiveTools.set("opm-sigtap", {
    activate: ({ runInitial = true } = {}) => {
      chipGroup.sync((consultaEl?.value || "").trim().toLocaleLowerCase("pt-BR"));
      opmReactive.activate({ runInitial });
    },
    deactivate: () => opmReactive.deactivate(),
    runNow: (reason, opts) => opmReactive.runNow(reason, opts),
    cancel: () => opmReactive.cancel(),
  });

  navState.resetHooks.set("opm-sigtap", () => {
    opmReactive.cancel();
    chipGroup.sync("");
    clearResultBox(out);
  });
}

function wireConitecPcdts() {
  const form = document.getElementById("form-conitec-pcdts");
  const out = document.getElementById("result-conitec-pcdts");
  const consultaEl = document.getElementById("conitec-consulta");
  const statusSel = document.getElementById("conitec-status");
  const tipoSel = document.getElementById("conitec-tipo");
  const limiteEl = document.getElementById("conitec-limite");
  const chipsEl = document.getElementById("conitec-quick-chips");

  const getChipKeyFromSelects = () => {
    const st = statusSel?.value || "todos";
    const tp = tipoSel?.value || "todos";
    if (tp !== "todos" && st === "todos") return `tipo:${tp}`;
    if (st !== "todos" && tp === "todos") return `status:${st}`;
    if (st === "todos" && tp === "todos") return "todos";
    return "";
  };

  const chipGroup = bindFilterChipGroup(chipsEl, {
    attr: "data-conitec-chip",
    getValue: getChipKeyFromSelects,
    onSelect: (chipKey) => {
      if (chipKey === "todos") {
        if (statusSel) statusSel.value = "todos";
        if (tipoSel) tipoSel.value = "todos";
      } else if (chipKey.startsWith("tipo:")) {
        const val = chipKey.slice(5);
        if (tipoSel && Array.from(tipoSel.options || []).some((o) => o.value === val)) {
          tipoSel.value = val;
        }
        if (statusSel) statusSel.value = "todos";
      } else if (chipKey.startsWith("status:")) {
        const val = chipKey.slice(7);
        if (statusSel && Array.from(statusSel.options || []).some((o) => o.value === val)) {
          statusSel.value = val;
        }
        if (tipoSel) tipoSel.value = "todos";
      }
      chipGroup.sync(getChipKeyFromSelects());
      conitecReactive.runNow("chip", { force: false });
    },
  });

  statusSel?.addEventListener("change", () => chipGroup.sync(getChipKeyFromSelects()));
  tipoSel?.addEventListener("change", () => chipGroup.sync(getChipKeyFromSelects()));

  const findMatchingLmeSlug = (registro) => {
    const pcdts = runtime.paramsBundle?.pcdt_lme_checklists?.pcdts;
    if (!Array.isArray(pcdts) || !registro) return "";
    const hay = normalizeCatalogText(
      `${registro.titulo || ""} ${registro.tecnologia_ou_condicao || ""}`,
    )
      .replace(/\bDIABETES\b/g, "DIABETE")
      .replace(/\bMELLITUS\b/g, "MELITO");
    if (!hay) return "";
    for (const p of pcdts) {
      const titleNorm = normalizeCatalogText(p.titulo || "")
        .replace(/\bDIABETES\b/g, "DIABETE")
        .replace(/\bMELLITUS\b/g, "MELITO");
      if (titleNorm && hay.includes(titleNorm)) return p.slug;
    }
    if (hay.includes("DIABETE")) {
      if (/TIPO\s*1\b/.test(hay)) return "diabetes_melito_tipo_1";
      if (/TIPO\s*2\b/.test(hay)) return "diabetes_melito_tipo_2";
      return "";
    }
    if (/\bDPOC\b/.test(hay)) return "dpoc";
    if (hay.includes("ALZHEIMER")) return "doenca_de_alzheimer";
    if (hay.includes("PARKINSON")) return "doenca_de_parkinson";
    return "";
  };

  const renderLmeShortcutsFallback = (container, { showHeader = true } = {}) => {
    if (showHeader) {
      const officialUrl = "https://www.gov.br/conitec/pt-br";
      const intro = el(
        "p",
        { class: "status-note", role: "note" },
        "Sem busca ativa ou índice local ainda não publicado: acesse diretamente os 12 checklists LME/PCDT offline ou o portal oficial da CONITEC.",
      );
      if (isSafeGovBrHttpsUrl(officialUrl)) {
        intro.appendChild(document.createTextNode(" "));
        intro.appendChild(
          el(
            "a",
            {
              href: officialUrl,
              target: "_blank",
              rel: "noopener noreferrer",
            },
            "Abrir gov.br/conitec ↗",
          ),
        );
      }
      container.appendChild(intro);
    }
    const pcdts = runtime.paramsBundle?.pcdt_lme_checklists?.pcdts;
    if (Array.isArray(pcdts) && pcdts.length > 0) {
      container.appendChild(
        el("h4", { style: "margin:0.65rem 0 0.35rem;font-size:0.88rem;" }, "Checklists LME / PCDT disponíveis offline (12)"),
      );
      const grid = el("div", { class: "lme-shortcut-grid no-print" });
      for (const p of [...pcdts].sort((a, b) => a.titulo.localeCompare(b.titulo, "pt-BR"))) {
        const btn = el(
          "button",
          { type: "button", class: "preset-chip" },
          p.titulo,
        );
        btn.addEventListener("click", () => {
          navigateWithHandoff("falta-sus", { pcdt_slug: p.slug });
        });
        grid.appendChild(btn);
      }
      container.appendChild(grid);
    }
  };

  const runConitec = async ({ isStale = () => false, reason = "submit" } = {}) => {
    if (!out) return;
    const notifyJump = shouldNotifyReasonGlobal(reason);
    try {
      const consulta = (consultaEl?.value || "").trim();
      const status = statusSel?.value || "todos";
      const tipo_documento = tipoSel?.value || "todos";
      chipGroup.sync(getChipKeyFromSelects());

      if (consulta.length === 1 && reason !== "submit") {
        clearAndShow(out, "warn", { notifyJump: false });
        out.appendChild(
          el(
            "p",
            { class: "status-note" },
            "Digite ao menos 2 caracteres para consultar o índice CONITEC/PCDTs.",
          ),
        );
        return;
      }
      if (consulta.length < 2) {
        if (reason === "submit") {
          throw new Error("Digite ao menos 2 caracteres para consultar o índice CONITEC/PCDTs.");
        }
        clearAndShow(out, "ok", { notifyJump: false });
        out.appendChild(
          el("p", { class: "result-title" }, "Atalhos rápidos CONITEC e checklists LME"),
        );
        renderLmeShortcutsFallback(out, { showHeader: true });
        return;
      }

      if (limiteEl?.validity?.badInput) {
        throw new Error("Limite de resultados deve ser inteiro entre 1 e 50.");
      }
      const limite = parseStrictNonNegInt(limiteEl?.value ?? "", "Limite de resultados", {
        allowEmptyDefault: 15,
        min: 1,
        max: 50,
      });
      await ensureManifestLoaded("conitec-pcdts");
      if (isStale()) return;
      if (!runtime.conitecPcdtsData && runtime.conitecPcdtsManifest) {
        runtime.conitecPcdtsData = await loadConitecPcdts(runtime.conitecPcdtsManifest, {
          baseUrl: runtime.conitecPcdtsBaseUrl,
        });
        if (isStale()) return;
      }
      const res = consultarConitecPcdts(
        { consulta, status, tipo_documento, limite },
        runtime.conitecPcdtsData || null,
        runtime.paramsBundle || null,
      );
      if (isStale()) return;

      clearAndShow(out, res.total_encontrados > 0 ? "ok" : "warn", { notifyJump });
      const conResumoUi =
        res.fonte_dados === "catalogo_nao_baixado"
          ? "Catálogo local indisponível"
          : formatPacienteText(res.resumo);
      out.appendChild(el("p", { class: "result-title" }, conResumoUi));
      if (res.fonte_dados === "catalogo_nao_baixado") {
        appendAlertBanner(
          out,
          "O índice offline CONITEC/PCDTs ainda não foi publicado neste ambiente. Utilize os 12 checklists LME abaixo ou consulte diretamente o portal gov.br/conitec.",
          { warn: true },
        );
      }
      if (res.registros?.length) {
        const list = el("ul", { class: "catalog-card-list" });
        for (const r of res.registros) {
          const card = el("li", { class: "catalog-item-card" });
          const head = el("div", { class: "catalog-item-head" });
          head.appendChild(el("p", { class: "catalog-item-title" }, r.titulo));
          card.appendChild(head);
          const badges = el("div", { class: "catalog-item-badges" });
          badges.appendChild(
            el("span", { class: "op-ans-comp-badge" }, formatEnumLabel("conitec_tipo", r.tipo_documento)),
          );
          badges.appendChild(
            el(
              "span",
              { class: "op-ans-comp-badge" },
              formatEnumLabel("conitec_status", r.status_recomendacao),
            ),
          );
          if (r.portaria_vigente) {
            badges.appendChild(el("span", { class: "op-ans-comp-badge" }, r.portaria_vigente));
          }
          if (r.data_publicacao) {
            badges.appendChild(
              el("span", { class: "op-ans-comp-badge" }, formatIsoToBrDate(r.data_publicacao)),
            );
          }
          card.appendChild(badges);
          const matchedSlug = findMatchingLmeSlug(r);
          const hasGovLink = isSafeGovBrHttpsUrl(r.url_oficial);
          if (hasGovLink || matchedSlug) {
            const actions = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.35rem;" });
            if (hasGovLink) {
              actions.appendChild(
                el(
                  "a",
                  {
                    href: r.url_oficial,
                    class: "handoff-link-btn",
                    target: "_blank",
                    rel: "noopener noreferrer",
                    "aria-label": `Abrir ${r.titulo} em gov.br (abre em nova aba)`,
                  },
                  "gov.br ↗",
                ),
              );
            }
            if (matchedSlug) {
              const lmeBtn = el(
                "button",
                {
                  type: "button",
                  class: "handoff-link-btn",
                  "aria-label": `Ver checklist LME para ${r.titulo}`,
                },
                "Ver checklist LME →",
              );
              lmeBtn.addEventListener("click", () => {
                navigateWithHandoff("falta-sus", { pcdt_slug: matchedSlug });
              });
              actions.appendChild(lmeBtn);
            }
            card.appendChild(actions);
          }
          list.appendChild(card);
        }
        out.appendChild(list);
      } else {
        renderLmeShortcutsFallback(out, { showHeader: true });
      }
      appendConsolidatedResultFooter(out, [res.aviso_nao_clinico, res.aviso_legal]);
    } catch (err) {
      if (!isStale()) renderError(out, err);
    }
  };

  const conitecReactive = registerReactiveTool({
    slug: "conitec-pcdts",
    mode: "hybrid",
    formEl: form,
    debounceMs: 300,
    guard: () => true,
    hybridInstantIds: ["conitec-status", "conitec-tipo", "conitec-limite"],
    hybridDebouncedIds: ["conitec-consulta"],
    startActive: false,
    onRun: ({ isStale, reason }) => {
      void runConitec({ isStale, reason });
    },
  });

  navState.reactiveTools.set("conitec-pcdts", {
    activate: ({ runInitial = true } = {}) => {
      chipGroup.sync(getChipKeyFromSelects());
      conitecReactive.activate({ runInitial });
    },
    deactivate: () => conitecReactive.deactivate(),
    runNow: (reason, opts) => conitecReactive.runNow(reason, opts),
    cancel: () => conitecReactive.cancel(),
  });

  navState.resetHooks.set("conitec-pcdts", () => {
    conitecReactive.cancel();
    chipGroup.sync("todos");
    clearResultBox(out);
  });

  navState.handoffHandlers.set("conitec-pcdts", (handoff) => {
    const consulta = String(handoff?.consulta || "").trim();
    if (consulta && consultaEl) {
      consultaEl.value = consulta;
      return { skipInitialRun: true, autoRunReason: "handoff", forceRun: true };
    }
    return undefined;
  });
}

function wireFilasRegulacao() {
  const solInput = document.getElementById("fila-data-sol");
  const protInput = document.getElementById("fila-data-prot");
  const refInput = document.getElementById("fila-data-ref");
  applyBrDateMask(solInput);
  applyBrDateMask(protInput);
  applyBrDateMask(refInput);

  const ensureRefToday = () => {
    if (refInput && !String(refInput.value || "").trim()) {
      const todayBr = formatIsoToBrDate(todayIsoLocal());
      refInput.defaultValue = todayBr;
      refInput.value = todayBr;
    }
  };
  ensureRefToday();

  bindSplitReactiveTool({
    slug: "filas-regulacao",
    panelId: "panel-filas-regulacao",
    formId: "form-filas-regulacao",
    outId: "result-filas-regulacao",
    onAfterPreset: ({ button }) => {
      ensureRefToday();
      const presetKey = button?.getAttribute?.("data-fila-preset") || "";
      if (!presetKey) return;
      const refRaw = String(refInput?.value || "").trim();
      const refIso = /^\d{2}\/\d{2}\/\d{4}$/.test(refRaw)
        ? parseBrDateToIso(refRaw)
        : todayIsoLocal();
      if (presetKey === "consulta_90d") {
        if (solInput) solInput.value = formatIsoToBrDate(addDaysIso(refIso, -90));
        if (protInput) protInput.value = "";
      } else if (presetKey === "lai_vencido_5d") {
        if (solInput) solInput.value = formatIsoToBrDate(addDaysIso(refIso, -40));
        if (protInput) protInput.value = formatIsoToBrDate(addDaysIso(refIso, -25));
      } else if (presetKey === "onco_45d") {
        if (solInput) solInput.value = formatIsoToBrDate(addDaysIso(refIso, -45));
        if (protInput) protInput.value = "";
      }
    },
    runFn: ({ outEl, reason, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        if (reason === "initial" || reason === "submit") {
          ensureRefToday();
        }
        const tipo_demanda = document.getElementById("fila-tipo")?.value || "consulta_especializada";
        const canal_pedido = document.getElementById("fila-canal")?.value || "nenhum";
        const dataSolRaw = (solInput?.value || "").trim();
        const dataProtRaw = (protInput?.value || "").trim();
        const dataRefRaw = (refInput?.value || "").trim();
        const isCompleteBr = (v) => /^\d{2}\/\d{2}\/\d{4}$/.test(v);

        if (canal_pedido !== "nenhum" && !dataProtRaw) {
          clearAndShow(outEl, "warn", { notifyJump });
          outEl.appendChild(
            el(
              "p",
              { class: "result-title" },
              "Informe a data do protocolo LAI/OuvSUS (dd/mm/aaaa).",
            ),
          );
          outEl.appendChild(
            el(
              "p",
              {},
              "Com a data do protocolo, o painel calcula automaticamente o vencimento legal (LAI 20+10d ou OuvSUS 30+30d).",
            ),
          );
          return;
        }
        if (reason !== "submit") {
          if (
            !dataRefRaw ||
            (dataSolRaw && !isCompleteBr(dataSolRaw)) ||
            (dataRefRaw && !isCompleteBr(dataRefRaw)) ||
            (canal_pedido !== "nenhum" && dataProtRaw && !isCompleteBr(dataProtRaw))
          ) {
            return;
          }
        }

        const houve_prorrogacao_justificada =
          canal_pedido !== "nenhum" && Boolean(document.getElementById("fila-prorrogado")?.checked);
        const payload = {
          tipo_demanda,
          canal_pedido,
          houve_prorrogacao_justificada,
          data_referencia: dataRefRaw,
        };
        if (dataSolRaw) payload.data_solicitacao_fila = dataSolRaw;
        if (canal_pedido !== "nenhum" && dataProtRaw) {
          payload.data_protocolo_pedido_info = dataProtRaw;
        }

        const res = avaliarFilaRegulacaoSus(payload, runtime.paramsBundle || {});
        const anyExpired = res.status_lai === "vencido" || res.status_ouvsus === "vencido";
        const tone = anyExpired ? "alert" : res.alerta_oncologia_sus ? "warn" : "ok";
        clearAndShow(outEl, tone, { notifyJump });
        if (anyExpired) {
          appendAlertBanner(
            outEl,
            "Prazo legal de transparência vencido: acione a Ouvidoria, o OuvSUS 136, a Defensoria Pública ou o Ministério Público.",
          );
        } else if (res.alerta_oncologia_sus) {
          appendAlertBanner(outEl, res.alerta_oncologia_sus.mensagem, { warn: true });
        }
        outEl.appendChild(
          el(
            "p",
            { class: "result-title" },
            `Transparência em filas — LAI: ${formatEnumLabel("status_lai", res.status_lai)} · OuvSUS 136: ${formatEnumLabel("status_ouvsus", res.status_ouvsus)}`,
          ),
        );
        const kpis = [
          {
            label: "Dias na fila",
            value:
              res.dias_na_fila !== null && res.dias_na_fila !== undefined
                ? `${res.dias_na_fila} dia(s)`
                : "Não informada",
          },
          {
            label: "Status LAI",
            value: formatEnumLabel("status_lai", res.status_lai),
            tone:
              res.status_lai === "vencido"
                ? "alert"
                : res.status_lai === "no_prazo"
                  ? "ok"
                  : undefined,
          },
          {
            label: "Status OuvSUS 136",
            value: formatEnumLabel("status_ouvsus", res.status_ouvsus),
            tone:
              res.status_ouvsus === "vencido"
                ? "alert"
                : res.status_ouvsus === "no_prazo"
                  ? "ok"
                  : undefined,
          },
        ];
        if (res.data_limite_lai) {
          kpis.push({
            label: "Limite LAI",
            value: formatIsoToBrDate(res.data_limite_lai),
            sub: res.dias_atraso_lai ? `Atraso: ${res.dias_atraso_lai}d` : `${res.prazo_lai_total_dias}d`,
            tone: res.dias_atraso_lai ? "alert" : "ok",
          });
        }
        if (res.data_limite_ouvsus) {
          kpis.push({
            label: "Limite OuvSUS",
            value: formatIsoToBrDate(res.data_limite_ouvsus),
            sub: res.dias_atraso_ouvsus
              ? `Atraso: ${res.dias_atraso_ouvsus}d`
              : `${res.prazo_ouvsus_total_dias}d`,
            tone: res.dias_atraso_ouvsus ? "alert" : "ok",
          });
        }
        appendAnsKpiGrid(outEl, kpis);
        if (res.alerta_oncologia_sus) {
          const ctas = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.5rem;" });
          const oncoBtn = el(
            "button",
            { type: "button", class: "handoff-link-btn" },
            "Avaliar prazos de Oncologia (30/60d) →",
          );
          oncoBtn.addEventListener("click", () => {
            openTool("oncologia-prazos");
          });
          ctas.appendChild(oncoBtn);
          const cnesBtn = el(
            "button",
            { type: "button", class: "handoff-link-btn" },
            "Localizar CACON/UNACON no CNES →",
          );
          cnesBtn.addEventListener("click", () => {
            openCnesWithHabilitacao("cacon_unacon");
          });
          ctas.appendChild(cnesBtn);
          outEl.appendChild(ctas);
        }
        appendList(
          outEl,
          "Direitos de transparência",
          (res.direitos_transparencia || []).map(formatPacienteText),
        );
        appendList(
          outEl,
          "Escalonamento administrativo",
          (res.escalonamento_administrativo || []).map((p) =>
            formatPacienteText(`${p.ordem}. ${p.canal}: ${p.acao}`),
          ),
        );
        appendCitations(outEl, res.citacoes);
        appendConsolidatedResultFooter(outEl, [res.aviso_nao_medico, res.aviso_legal]);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });

  navState.handoffHandlers.set("filas-regulacao", (handoff) => {
    const tipo = String(handoff?.tipo_demanda || "").trim();
    const sel = document.getElementById("fila-tipo");
    if (tipo && sel && Array.from(sel.options || []).some((opt) => opt.value === tipo)) {
      sel.value = tipo;
    }
  });
}

function wireDoacaoSangueMedula() {
  const catEl = document.getElementById("doacao-categoria");
  const idadeEl = document.getElementById("doacao-idade");
  const vinculoEl = document.getElementById("doacao-vinculo");
  const jaDoouEl = document.getElementById("doacao-ja-doou");
  const qtdEl = document.getElementById("doacao-qtd");
  const ultimaEl = document.getElementById("doacao-ultima");
  const redomeEl = document.getElementById("doacao-redome");
  const refInput = document.getElementById("doacao-data-ref");

  applyBrDateMask(ultimaEl);
  applyBrDateMask(refInput);

  const fillTodayRefIfEmpty = () => {
    if (refInput && !String(refInput.value || "").trim()) {
      refInput.value = formatIsoToBrDate(todayIsoLocal());
    }
  };
  if (refInput && !refInput.value) {
    const todayBr = formatIsoToBrDate(todayIsoLocal());
    refInput.defaultValue = todayBr;
    refInput.value = todayBr;
  }

  bindSplitReactiveTool({
    slug: "doacao-sangue-medula",
    panelId: "panel-doacao-sangue-medula",
    formId: "form-doacao-sangue-medula",
    outId: "result-doacao-sangue-medula",
    onAfterPreset: ({ button }) => {
      fillTodayRefIfEmpty();
      if (button?.getAttribute?.("data-preset-key") === "retorno60" && ultimaEl) {
        const refIso = /^\d{2}\/\d{2}\/\d{4}$/.test((refInput?.value || "").trim())
          ? parseBrDateToIso(refInput.value.trim())
          : todayIsoLocal();
        ultimaEl.value = formatIsoToBrDate(addDaysIso(refIso, -60));
      }
    },
    onExtraReset: () => {
      fillTodayRefIfEmpty();
    },
    runFn: ({ outEl, reason, notifyJump }) => {
      if (!outEl || !runtime.paramsBundle) return;
      try {
        if (reason === "submit" || reason === "initial" || reason === "preset") {
          fillTodayRefIfEmpty();
        }
        const categoria_intervalo = catEl?.value || "masculino";
        if (idadeEl?.validity?.badInput || (jaDoouEl?.checked && qtdEl?.validity?.badInput)) {
          throw new Error("Idade e quantidade de doações devem ser números inteiros.");
        }
        const idadeRaw = String(idadeEl?.value ?? "").trim();
        if (!idadeRaw && reason !== "submit") {
          clearResultBox(outEl);
          return;
        }
        const idade_anos = parseStrictNonNegInt(idadeRaw, "Idade em anos", {
          allowEmptyDefault: null,
          min: 0,
          max: 120,
        });
        const ja_doou_sangue_antes = Boolean(jaDoouEl?.checked);
        const doacoes_sangue_ultimos_12_meses = ja_doou_sangue_antes
          ? parseStrictNonNegInt(qtdEl?.value ?? "", "Doações nos últimos 12 meses", {
              allowEmptyDefault: 0,
              min: 0,
              max: 20,
            })
          : 0;
        const vinculo_trabalhista = vinculoEl?.value || "clt";
        const ja_cadastrado_redome = Boolean(redomeEl?.checked);
        const ultimaRaw = ja_doou_sangue_antes ? (ultimaEl?.value || "").trim() : "";
        const data_referencia = (refInput?.value || "").trim();
        if (!data_referencia && reason !== "submit") {
          clearResultBox(outEl);
          return;
        }
        if (!/^\d{2}\/\d{2}\/\d{4}$/.test(data_referencia)) {
          if (reason === "submit") {
            throw new Error("Data de referência deve estar no formato dd/mm/aaaa.");
          }
          return;
        }

        const payload = {
          categoria_intervalo,
          idade_anos,
          ja_doou_sangue_antes,
          doacoes_sangue_ultimos_12_meses,
          vinculo_trabalhista,
          ja_cadastrado_redome,
          data_referencia,
        };
        if (ultimaRaw) {
          if (/^\d{2}\/\d{2}\/\d{4}$/.test(ultimaRaw)) {
            payload.data_ultima_doacao_sangue = ultimaRaw;
          } else if (reason === "submit") {
            throw new Error("Data da última doação deve estar no formato dd/mm/aaaa.");
          } else {
            clearAndShow(outEl, "warn", { notifyJump: false });
            outEl.appendChild(
              el(
                "p",
                { class: "status-note" },
                "Complete a data da última doação no formato dd/mm/aaaa.",
              ),
            );
            return;
          }
        }

        const res = avaliarDireitosDoacaoSangueMedula(payload, runtime.paramsBundle || {});
        const s = res.sangue;
        const m = res.medula_ossea_redome;
        const t = res.direitos_trabalhistas;
        const foraFaixaEtaria = s.enquadramento_etaria_administrativo !== "elegivel_etariamente";
        const tone =
          foraFaixaEtaria || s.limite_anual_atingido || s.janela_intervalo_liberada === false
            ? "warn"
            : "ok";
        clearAndShow(outEl, tone, { notifyJump });
        if (tone === "warn") {
          const warnMsg = foraFaixaEtaria
            ? `Faixa etária fora do parâmetro administrativo padrão (${formatEnumLabel("enquadramento_etaria_administrativo", s.enquadramento_etaria_administrativo)}). Confirme as regras presenciais no hemocentro.`
            : s.limite_anual_atingido
              ? "Limite administrativo anual de doações atingido nos últimos 12 meses."
              : "Intervalo mínimo desde a última doação ainda não foi cumprido — confira a próxima janela estimada.";
          appendAlertBanner(outEl, warnMsg, { warn: true });
        }
        outEl.appendChild(
          el(
            "p",
            { class: "result-title" },
            formatPacienteText(
              `Doação de sangue (${formatEnumLabel("enquadramento_etaria_administrativo", s.enquadramento_etaria_administrativo)}) · REDOME (${formatEnumLabel("enquadramento_etaria_cadastro", m.enquadramento_etaria_cadastro)})`,
            ),
          ),
        );
        const kpis = [
          {
            label: "Intervalo mínimo",
            value: `${s.intervalo_minimo_dias} dias`,
            sub: categoria_intervalo === "feminino" ? "Categoria feminina" : "Categoria masculina",
          },
          {
            label: "Máx. em 12 meses",
            value: `${s.max_doacoes_12_meses} doações`,
            sub: `Restantes na janela: ${s.doacoes_restantes_12_meses}`,
            tone: s.limite_anual_atingido ? "warn" : "ok",
          },
          foraFaixaEtaria
            ? {
                label: "Próxima janela",
                value: "Fora da faixa etária",
                sub: formatEnumLabel(
                  "enquadramento_etaria_administrativo",
                  s.enquadramento_etaria_administrativo,
                ),
                tone: "warn",
              }
            : {
                label: "Próxima janela",
                value: s.data_proxima_janela_administrativa
                  ? formatIsoToBrDate(s.data_proxima_janela_administrativa)
                  : "Liberada",
                sub: s.data_proxima_janela_administrativa
                  ? s.janela_intervalo_liberada
                    ? "Intervalo cumprido"
                    : "Aguardar intervalo"
                  : "Sem doação prévia",
                tone: s.janela_intervalo_liberada === false ? "warn" : "ok",
              },
        ];
        appendAnsKpiGrid(outEl, kpis);
        outEl.appendChild(
          el("p", {}, formatPacienteText(`Folga trabalhista: ${t.observacao} (${t.base_legal_folga}).`)),
        );
        outEl.appendChild(
          el("p", {}, formatPacienteText(`REDOME / Isenção: ${m.isencao_concurso_federal_referencia}`)),
        );
        const ctaRow = el("div", { class: "result-actions-inline no-print", style: "margin-top:0.8rem;" });
        const hemoBtn = el(
          "a",
          {
            href: "./unidades-sus/",
            class: "cta-prominent-btn",
            "data-open-cnes-hab": "hemocentro",
          },
          "Buscar hemocentro mais próximo →",
        );
        ctaRow.appendChild(hemoBtn);
        outEl.appendChild(ctaRow);
        appendNormativeNote(outEl, res.nota_transicao_normativa_2026);
        appendConsolidatedResultFooter(outEl, [
          res.nota_nao_discriminacao_adi_5543,
          res.aviso_nao_medico,
          res.aviso_legal,
        ]);
      } catch (err) {
        renderError(outEl, err);
      }
    },
  });
}
