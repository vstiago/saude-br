/**
 * Interface principal PWA offline do saude-br.
 * Executa 100% no navegador com proteção estrita de privacidade (sem envio de dados).
 */

import {
  bindHubSearchShortcuts,
  createCommandPalette,
  formatShortcutLabel,
  normalizeSearchText,
} from "../vendor/ecobr/eco-shell.js";
import { initEcoPrefs } from "../vendor/ecobr/prefs.js";
import {
  auditarReajustePlanoSaude,
  avaliarCarenciasEPortabilidadeAns,
  avaliarPrazosECoberturaAns,
  consultarRolAnsTuss,
  loadRolAns,
} from "./ans.js";
import { MODULE_IDS, TOOL_MAP, TOOLS_CATALOG } from "./catalog.js";
import { buscarUnidadesSusCnes, loadCnesUf } from "./cnes.js";
import { formatIsoToBrDate, parseBrDateToIso } from "./core.js";
import {
  auditarPrecoCmed,
  consultarMedicamentoUnificado,
  loadMedsShard,
  searchMedsIndex,
} from "./medicamentos.js";
import { avaliarDireitosPaciente } from "./paciente.js";
import {
  createReportController,
  hydratePanelFields,
  parseIncomingShareHash,
} from "./report.js";
import {
  avaliarAcessoRenameEFaltaSus,
  avaliarFarmaciaPopular,
  buscarFarmaciasCredenciadasPfpb,
  consultarChecklistLmePcdt,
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
  lastVacinasResult: null,
};

function el(tag, attrs = {}, text = null) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v !== null && v !== undefined) node.setAttribute(k, String(v));
  }
  if (text !== null) node.textContent = String(text);
  return node;
}

function clearAndShow(container, tone = "neutral") {
  container.innerHTML = "";
  container.hidden = false;
  container.className = "result-box";
  if (tone === "ok") container.classList.add("is-ok");
  if (tone === "warn") container.classList.add("is-warn");
  if (tone === "alert") container.classList.add("is-alert");
}

function appendList(container, heading, items) {
  if (!Array.isArray(items) || items.length === 0) return;
  container.appendChild(el("p", { style: "margin:0.65rem 0 0.25rem;font-weight:700;" }, heading));
  const ul = el("ul", { class: "result-list" });
  for (const item of items) {
    let text = "";
    if (typeof item === "string") {
      text = item;
    } else if (item && typeof item === "object") {
      text = item.nome || item.principio_ativo || item.descricao || item.titulo || JSON.stringify(item);
    } else {
      text = String(item);
    }
    ul.appendChild(el("li", {}, text));
  }
  container.appendChild(ul);
}

function renderError(container, err) {
  clearAndShow(container, "alert");
  container.appendChild(el("p", { class: "result-title" }, "Não foi possível concluir a consulta"));
  container.appendChild(el("p", {}, err instanceof Error ? err.message : String(err)));
}

function parseBrDecimal(raw) {
  const s = String(raw ?? "").trim();
  if (!s) return "";
  if (s.includes(",") && s.includes(".")) return s.replaceAll(".", "").replace(",", ".");
  return s.replace(",", ".");
}

function populateUfSelects() {
  for (const id of ["med-uf", "cmed-uf", "cnes-uf", "pfpb-uf"]) {
    const sel = document.getElementById(id);
    if (!sel) continue;
    sel.innerHTML = "";
    for (const uf of UFS) {
      const opt = el("option", { value: uf }, uf);
      if (uf === "SP") opt.selected = true;
      sel.appendChild(opt);
    }
  }
}

const navState = {
  activeTool: null,
  activeCategory: "all",
  reportCtrl: null,
};

function getActiveToolMeta() {
  return navState.activeTool ? TOOL_MAP[navState.activeTool] || null : null;
}

function isOnStaticSubpage() {
  const path = window.location.pathname;
  const rootPath = ROOT_URL.pathname;
  return path !== rootPath && path !== `${rootPath}index.html`;
}

function showHub({ updateHash = true, scrollTop = true } = {}) {
  if (updateHash && isOnStaticSubpage()) {
    window.location.assign(ROOT_URL.toString());
    return;
  }
  navState.activeTool = null;
  document.body.dataset.activeModule = "";
  document.body.classList.remove("is-tool-mode");
  const hubView = document.getElementById("hub-view");
  const activeBar = document.getElementById("active-calc-bar");
  const reportToolbar = document.getElementById("active-report-toolbar");
  if (hubView) hubView.hidden = false;
  if (activeBar) activeBar.hidden = true;
  if (reportToolbar) reportToolbar.hidden = true;
  for (const id of MODULE_IDS) {
    const panel = document.getElementById(`panel-${id}`);
    if (panel) panel.hidden = true;
  }
  navState.reportCtrl?.clearDossier();
  document.title = DEFAULT_PAGE_TITLE;
  if (updateHash && window.location.hash) {
    window.history.replaceState(null, "", window.location.pathname);
  }
  if (scrollTop) {
    window.scrollTo?.({ top: 0, behavior: "smooth" });
    document.getElementById("hub-search")?.focus?.({ preventScroll: true });
  }
}

function openTool(moduleId, { updateHash = true, scrollTop = true } = {}) {
  if (!MODULE_IDS.includes(moduleId)) {
    showHub({ updateHash: false, scrollTop });
    return;
  }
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
  if (reportToolbar) {
    reportToolbar.hidden = false;
    navState.reportCtrl?.renderToolbar();
  }
  if (crumb && meta) {
    const shortCat = meta.categoryShortLabel || meta.categoryLabel;
    crumb.textContent = `${shortCat} › ${meta.shortTitle}`;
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

  if (updateHash) {
    const nextUrl = `${window.location.pathname}#${moduleId}`;
    if (`${window.location.pathname}${window.location.hash}` !== nextUrl) {
      window.history.replaceState(null, "", nextUrl);
    }
  }
  if (scrollTop) {
    window.scrollTo?.({ top: 0, behavior: "smooth" });
    const heading = activePanel?.querySelector("h2");
    if (heading) {
      heading.setAttribute("tabindex", "-1");
      heading.focus({ preventScroll: true });
    }
  }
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
  const emptyEl = document.getElementById("hub-empty");
  const countEl = document.getElementById("hub-search-count");
  const filterChips = Array.from(document.querySelectorAll(".hub-filter-chip"));
  const triageBtns = Array.from(document.querySelectorAll(".triage-btn"));
  const cards = Array.from(document.querySelectorAll(".hub-card[data-tool]"));
  const groups = Array.from(document.querySelectorAll(".hub-group[data-category]"));
  const totalTools = cards.length;

  const toolSearchHaystack = new Map();
  for (const tool of TOOLS_CATALOG) {
    toolSearchHaystack.set(
      tool.slug,
      normalizeSearchText(`${tool.title} ${tool.shortTitle} ${tool.kicker} ${tool.categoryLabel} ${tool.description} ${tool.keywords.join(" ")}`),
    );
  }

  const syncChipState = () => {
    for (const chip of filterChips) {
      const cat = chip.getAttribute("data-filter-category") || "all";
      const active = cat === navState.activeCategory;
      chip.classList.toggle("is-active", active);
      chip.setAttribute("aria-pressed", active ? "true" : "false");
    }
    for (const btn of triageBtns) {
      const cat = btn.getAttribute("data-triage-category") || "";
      btn.classList.toggle("is-active", cat === navState.activeCategory);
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
      const hay = toolSearchHaystack.get(slug) || "";
      const matchesQuery = tokens.every((tok) => hay.includes(tok));
      const show = matchesCat && matchesQuery;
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
    syncChipState();
  };

  const resetAllFilters = () => {
    navState.activeCategory = "all";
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

  for (const chip of filterChips) {
    chip.addEventListener("click", () => {
      navState.activeCategory = chip.getAttribute("data-filter-category") || "all";
      applyFilters();
    });
  }

  for (const btn of triageBtns) {
    btn.addEventListener("click", () => {
      const cat = btn.getAttribute("data-triage-category") || "all";
      navState.activeCategory = cat;
      if (searchInput) searchInput.value = "";
      shortcuts.syncClear();
      applyFilters();
      const targetGroup = document.querySelector(`.hub-group[data-category="${cat}"]`);
      targetGroup?.scrollIntoView?.({ behavior: "smooth", block: "start" });
    });
  }

  applyFilters();
}

function setupNavigationBindings() {
  const cmdBtn = document.getElementById("btn-cmd-palette");
  if (cmdBtn) {
    const label = formatShortcutLabel();
    cmdBtn.textContent = `Buscar (${label})`;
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

  document.getElementById("btn-jump-result")?.addEventListener("click", () => {
    const slug = navState.activeTool;
    if (!slug) return;
    const panel = document.getElementById(`panel-${slug}`);
    if (!panel) return;
    const visibleResult = panel.querySelector(".result-box:not([hidden])");
    if (visibleResult) {
      visibleResult.scrollIntoView({ behavior: "smooth", block: "center" });
    } else {
      const submitBtn = panel.querySelector('button[type="submit"]');
      submitBtn?.focus();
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
}

async function fetchJsonOptional(url) {
  try {
    const res = await fetch(url, { cache: "no-cache" });
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

function populatePcdtSelects(params) {
  const pcdts = params?.pcdt_lme_checklists?.pcdts;
  if (!Array.isArray(pcdts)) return;
  const sorted = [...pcdts].sort((a, b) => a.titulo.localeCompare(b.titulo, "pt-BR"));
  for (const id of ["sus-pcdt-slug", "pcdt-slug"]) {
    const sel = document.getElementById(id);
    if (!sel) continue;
    while (sel.options.length > 1) sel.remove(1);
    for (const p of sorted) {
      sel.appendChild(el("option", { value: p.slug }, p.titulo));
    }
  }
}

async function loadInitialData() {
  const params = await fetchJsonOptional(rootAssetUrl("data/params.json"));
  if (params) {
    runtime.paramsBundle = params;
    populatePcdtSelects(params);
  }

  const medsManifest = await fetchJsonOptional(rootAssetUrl("data/meds/meds-manifest.json"));
  const medsStatus = document.getElementById("meds-catalog-status");
  if (medsManifest) {
    runtime.medsManifest = medsManifest;
    const idx = await fetchJsonOptional(rootAssetUrl("data/meds/meds-index.json"));
    if (Array.isArray(idx)) runtime.medsIndex = idx;
    if (medsStatus) {
      medsStatus.textContent = `Catálogo local pronto (snapshot ${medsManifest.snapshot_tag || "atual"}).`;
    }
  } else if (medsStatus) {
    medsStatus.textContent =
      "Base completa ANVISA/CMED ainda não baixada neste ambiente — consulta usando regras oficiais locais (Farmácia Popular 41 itens e RENAME).";
  }

  const cnesManifest = await fetchJsonOptional(rootAssetUrl("data/cnes/cnes-manifest.json"));
  const cnesStatus = document.getElementById("cnes-catalog-status");
  if (cnesManifest) {
    runtime.cnesManifest = cnesManifest;
    if (cnesStatus) {
      cnesStatus.textContent = `Base CNES local pronta (snapshot ${cnesManifest.snapshot_tag || "atual"}).`;
    }
  } else if (cnesStatus) {
    cnesStatus.textContent =
      "Partições CNES por UF serão baixadas automaticamente quando o snapshot mensal estiver publicado.";
  }

  const pfpbManifest = await fetchJsonOptional(rootAssetUrl("data/pfpb/pfpb-manifest.json"));
  const pfpbStatus = document.getElementById("pfpb-catalog-status");
  if (pfpbManifest) {
    runtime.pfpbManifest = pfpbManifest;
    if (pfpbStatus) {
      pfpbStatus.textContent = `Base PFPB local pronta (snapshot ${pfpbManifest.snapshot_tag || "atual"} — ${pfpbManifest.total_farmacias ?? 0} farmácias).`;
    }
  } else if (pfpbStatus) {
    pfpbStatus.textContent =
      "Partições PFPB por UF serão carregadas sob demanda quando publicadas no snapshot mensal.";
  }

  const rolManifest = await fetchJsonOptional(rootAssetUrl("data/ans/rol-ans-manifest.json"));
  const rolStatus = document.getElementById("ans-rol-status");
  if (rolManifest) {
    runtime.rolAnsManifest = rolManifest;
    if (rolStatus) {
      rolStatus.textContent = `Índice offline do Rol ANS pronto (${rolManifest.versao_rol || "vigente"} — ${rolManifest.total_procedimentos ?? 0} procedimentos).`;
    }
  } else if (rolStatus) {
    rolStatus.textContent =
      "O índice offline do Rol ANS/TUSS será carregado sob demanda quando publicado no snapshot.";
  }

  await registerSaudeBrWebMcp(runtime);
}

let _medsIndexPromise = null;

async function ensureMedsIndex() {
  if (!runtime.medsManifest || runtime.medsIndex.length > 0) return;
  if (!_medsIndexPromise) {
    _medsIndexPromise = (async () => {
      const idxShard = await loadMedsShard("index", runtime.medsManifest, {
        baseUrl: runtime.medsBaseUrl,
      });
      if (Array.isArray(idxShard?.items)) runtime.medsIndex = idxShard.items;
    })().finally(() => {
      _medsIndexPromise = null;
    });
  }
  await _medsIndexPromise;
}

async function ensureMedsShardsForQuery(consulta, limite = 10) {
  await ensureMedsIndex();
  if (!runtime.medsManifest || runtime.medsIndex.length === 0) return;
  const hits = searchMedsIndex(consulta, runtime.medsIndex, limite);
  const neededKeys = new Set(hits.map((entry) => entry[1]?.[3]).filter(Boolean));
  for (const key of neededKeys) {
    if (!runtime.medsShards[key]) {
      try {
        runtime.medsShards[key] = await loadMedsShard(key, runtime.medsManifest, {
          baseUrl: runtime.medsBaseUrl,
        });
      } catch {
        // segue sem detalhe caso shard esteja indisponível offline
      }
    }
  }
}

function wireMedicamentos() {
  const formBusca = document.getElementById("form-med-busca");
  const outBusca = document.getElementById("result-med-busca");
  formBusca?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!outBusca) return;
    try {
      const consulta = document.getElementById("med-consulta")?.value || "";
      const uf = document.getElementById("med-uf")?.value || "SP";
      await ensureMedsShardsForQuery(consulta, 10);
      const res = consultarMedicamentoUnificado(
        { consulta, uf, limite: 10 },
        runtime.paramsBundle,
        runtime.medsIndex,
        runtime.medsShards,
      );
      clearAndShow(outBusca, res.total_encontrados > 0 ? "ok" : "warn");
      outBusca.appendChild(
        el("p", { class: "result-title" }, res.resumo || `${res.total_encontrados} resultado(s) para ${res.consulta_normalizada}`),
      );
      if (res.icms_uf_pct !== undefined) {
        outBusca.appendChild(
          el("p", { class: "status-note" }, `Alíquota ICMS modal ${res.uf}: ${res.icms_uf_pct}%`),
        );
      }
      if (res.resultados?.length) {
        const ul = el("ul", { class: "result-list" });
        for (const item of res.resultados) {
          const li = el("li");
          li.appendChild(el("strong", {}, item.principio_ativo || item.nome_produto || res.consulta_normalizada));
          if (item.farmacia_popular_gratuito) {
            li.appendChild(document.createTextNode(" "));
            li.appendChild(el("span", { class: "badge badge-green" }, "Farmácia Popular gratuito"));
          }
          if (item.rename_componentes?.length) {
            li.appendChild(document.createTextNode(" "));
            li.appendChild(el("span", { class: "badge badge-accent" }, `RENAME: ${item.rename_componentes.join("/")}`));
          }
          if (item.pmc_uf_brl) {
            li.appendChild(document.createTextNode(` — PMC: ${item.pmc_uf_brl}`));
          }
          ul.appendChild(li);
        }
        outBusca.appendChild(ul);
      } else {
        outBusca.appendChild(
          el(
            "p",
            {},
            "Nenhum registro encontrado no índice local. Confira a aba Farmácia Popular ou baixe o catálogo completo via CLI (`uvx saude-br data sync`).",
          ),
        );
      }
    } catch (err) {
      renderError(outBusca, err);
    }
  });

  const formAudit = document.getElementById("form-cmed-audit");
  const outAudit = document.getElementById("result-cmed-audit");
  formAudit?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!outAudit) return;
    try {
      const consulta = document.getElementById("cmed-consulta")?.value || "";
      const tetoRaw = parseBrDecimal(document.getElementById("cmed-teto")?.value || "");
      if (!tetoRaw) {
        await ensureMedsShardsForQuery(consulta, 1);
      }
      const payload = {
        consulta,
        uf: document.getElementById("cmed-uf")?.value || "SP",
        preco_cobrado: parseBrDecimal(document.getElementById("cmed-preco")?.value || ""),
        compra_publica_pmvg: Boolean(document.getElementById("cmed-pmvg")?.checked),
      };
      if (tetoRaw) payload.pmc_teto_override = tetoRaw;
      const res = auditarPrecoCmed(payload, runtime.paramsBundle, runtime.medsIndex, runtime.medsShards);
      const tone = res.status === "acima_do_teto" ? "alert" : res.status === "dentro_do_teto" ? "ok" : "warn";
      clearAndShow(outAudit, tone);
      outAudit.appendChild(el("p", { class: "result-title" }, res.resumo || `Status: ${res.status}`));
      const icmsLabel = res.aliquota_icms_usada
        ? String(res.aliquota_icms_usada).endsWith("%")
          ? res.aliquota_icms_usada
          : `${res.aliquota_icms_usada}%`
        : "-";
      outAudit.appendChild(
        el(
          "p",
          {},
          `Cobrado: ${res.preco_cobrado_brl} · Teto (${res.tipo_teto}): ${res.teto_cmed_brl || "não informado"} · ICMS usado: ${icmsLabel}`,
        ),
      );
      if (res.diferenca_brl) {
        outAudit.appendChild(
          el("p", {}, `Diferença: ${res.diferenca_brl} (${res.percentual_acima ?? "0"}% sobre o teto)`),
        );
      }
    } catch (err) {
      renderError(outAudit, err);
    }
  });
}

function wireCnes() {
  const form = document.getElementById("form-cnes");
  const out = document.getElementById("result-cnes");
  form?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!out) return;
    try {
      const uf = document.getElementById("cnes-uf")?.value || "SP";
      const categoria = document.getElementById("cnes-categoria")?.value || "todas";
      const munRaw = (document.getElementById("cnes-municipio")?.value || "").trim();
      const busca_nome = (document.getElementById("cnes-busca")?.value || "").trim();
      const payload = { uf, categoria, limite: 20 };
      if (/^\d{6,7}$/.test(munRaw)) payload.codigo_ibge = munRaw;
      else if (munRaw) payload.municipio = munRaw;
      if (busca_nome) payload.busca_nome = busca_nome;

      let shard = runtime.cnesShards[uf] || null;
      if (!shard && runtime.cnesManifest) {
        shard = await loadCnesUf(uf, runtime.cnesManifest, { baseUrl: runtime.cnesBaseUrl });
        runtime.cnesShards[uf] = shard;
      }
      const res = buscarUnidadesSusCnes(payload, shard, runtime.paramsBundle || {});
      clearAndShow(out, res.total_encontradas > 0 ? "ok" : "warn");
      out.appendChild(el("p", { class: "result-title" }, res.resumo || `${res.total_encontradas} unidade(s) em ${uf}`));
      if (res.alerta_emergencia) {
        out.appendChild(el("p", { class: "status-note" }, res.alerta_emergencia));
      }
      if (res.unidades?.length) {
        const wrap = el("div", { class: "table-wrap" });
        const table = el("table");
        const thead = el("thead");
        const hr = el("tr");
        for (const h of ["Unidade", "Categoria", "Município", "CNES"]) hr.appendChild(el("th", {}, h));
        thead.appendChild(hr);
        table.appendChild(thead);
        const tbody = el("tbody");
        for (const u of res.unidades) {
          const tr = el("tr");
          tr.appendChild(el("td", {}, u.nome || u.nome_fantasia || "-"));
          tr.appendChild(el("td", {}, u.categoria || "-"));
          tr.appendChild(el("td", {}, u.municipio || "-"));
          tr.appendChild(el("td", {}, u.co_cnes || "-"));
          tbody.appendChild(tr);
        }
        table.appendChild(tbody);
        wrap.appendChild(table);
        out.appendChild(wrap);
      }
    } catch (err) {
      renderError(out, err);
    }
  });
}

function wireSus() {
  const formPfpb = document.getElementById("form-pfpb");
  const outPfpb = document.getElementById("result-pfpb");
  formPfpb?.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!outPfpb) return;
    try {
      const indicacao = document.getElementById("pfpb-indicacao")?.value || "hipertensao";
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
          idade: Number(document.getElementById("pfpb-idade")?.value || 45),
          origem_receita: document.getElementById("pfpb-origem")?.value || "sus",
          dias_desde_emissao_receita: Number(document.getElementById("pfpb-dias-receita")?.value || 15),
          renda_familiar_total: parseBrDecimal(document.getElementById("pfpb-renda")?.value || "0"),
          numero_membros_familia: Number(document.getElementById("pfpb-membros")?.value || 1),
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
      appendList(outPfpb, "Critérios atendidos", res.criterios_atendidos || []);
      appendList(outPfpb, "Pendências", res.pendencias || []);
      appendList(outPfpb, "Prazos legais", res.prazos_legais || []);
      appendList(outPfpb, "Itens gratuitos desta indicação", res.itens_relacionados || []);
    } catch (err) {
      renderError(outPfpb, err);
    }
  });

  const formPfpbFarm = document.getElementById("form-pfpb-farmacias");
  const outPfpbFarm = document.getElementById("result-pfpb-farmacias");
  formPfpbFarm?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!outPfpbFarm) return;
    try {
      const uf = document.getElementById("pfpb-uf")?.value || "SP";
      const municipio = document.getElementById("pfpb-municipio")?.value || "";
      const buscaNome = document.getElementById("pfpb-busca")?.value || "";
      if (runtime.pfpbManifest?.ufs?.[uf] && !runtime.pfpbShards[uf]) {
        runtime.pfpbShards[uf] = await loadPfpbShard(uf, runtime.pfpbManifest, {
          baseUrl: runtime.pfpbBaseUrl,
        });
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
      clearAndShow(outPfpbFarm, res.total_encontradas > 0 ? "ok" : "warn");
      outPfpbFarm.appendChild(
        el(
          "p",
          { class: "result-title" },
          res.total_encontradas > 0
            ? `${res.total_encontradas} farmácia(s) credenciada(s) encontrada(s) em ${res.uf}`
            : res.fonte_dados === "catalogo_nao_baixado"
              ? `Partição PFPB de ${res.uf} ainda não disponível neste ambiente.`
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
      renderError(outPfpbFarm, err);
    }
  });

  const formFalta = document.getElementById("form-falta-sus");
  const outFalta = document.getElementById("result-falta-sus");
  formFalta?.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!outFalta) return;
    try {
      const pcdtSlug = document.getElementById("sus-pcdt-slug")?.value || "";
      const res = avaliarAcessoRenameEFaltaSus(
        {
          componente_suspeito: document.getElementById("sus-componente")?.value || "nao_sei",
          grupo_ceaf: document.getElementById("sus-grupo-ceaf")?.value || "nao_informado",
          custo_anual_estimado: parseBrDecimal(document.getElementById("sus-custo")?.value || "0"),
          renda_familiar_sm: parseBrDecimal(document.getElementById("sus-renda-sm")?.value || "1"),
          dias_desde_emissao_lme: Number(document.getElementById("sus-dias-lme")?.value || 0),
          consta_na_rename: Boolean(document.getElementById("sus-rename")?.checked),
          possui_registro_anvisa: Boolean(document.getElementById("sus-anvisa")?.checked),
          possui_prescricao_dcb: Boolean(document.getElementById("sus-dcb")?.checked),
          possui_lme_preenchido: Boolean(document.getElementById("sus-lme")?.checked),
          houve_falta_ou_negativa: Boolean(document.getElementById("sus-falta")?.checked),
          possui_negativa_escrita: Boolean(document.getElementById("sus-neg-escrita")?.checked),
          tratamento_oncologico: Boolean(document.getElementById("sus-onco")?.checked),
          pcdt_slug: pcdtSlug || undefined,
        },
        runtime.paramsBundle,
      );
      clearAndShow(outFalta, res.pendencias?.length ? "warn" : "ok");
      outFalta.appendChild(el("p", { class: "result-title" }, res.resumo || res.nome_componente || res.status));
      outFalta.appendChild(
        el(
          "p",
          {},
          `Componente: ${res.nome_componente || res.componente_rename} · Ente financiador: ${res.ente_financiador || "-"} · Retirada: ${res.local_retirada || "-"}`,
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
    } catch (err) {
      renderError(outFalta, err);
    }
  });

  const formPcdt = document.getElementById("form-pcdt-checklist");
  const outPcdt = document.getElementById("result-pcdt-checklist");
  formPcdt?.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!outPcdt) return;
    try {
      const slug = document.getElementById("pcdt-slug")?.value || "";
      const consulta = document.getElementById("pcdt-consulta")?.value || "";
      const tipo = document.getElementById("pcdt-tipo")?.value || "abertura";
      const res = consultarChecklistLmePcdt(
        {
          pcdt_slug: slug || undefined,
          consulta: consulta || undefined,
          tipo_solicitacao: tipo,
        },
        runtime.paramsBundle,
      );
      clearAndShow(outPcdt, res.total_encontrados > 0 ? "ok" : "warn");
      outPcdt.appendChild(el("p", { class: "result-title" }, res.resumo));
      outPcdt.appendChild(el("p", { class: "status-note" }, res.aviso_etico));
      for (const item of res.checklists) {
        const card = el("div", { class: "card-subtle" });
        card.appendChild(el("h4", {}, `${item.titulo} (${item.tipo_solicitacao === "renovacao" ? "Renovação" : "Abertura"})`));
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
        const btnRow = el("div", { class: "actions-row" });
        const copyBtn = el("button", { type: "button", class: "btn-secondary" }, "Copiar checklist");
        copyBtn.addEventListener("click", async () => {
          try {
            await navigator.clipboard.writeText(item.checklist_imprimivel_texto);
            copyBtn.textContent = "Copiado!";
            setTimeout(() => {
              copyBtn.textContent = "Copiar checklist";
            }, 2500);
          } catch {
            copyBtn.textContent = "Falha ao copiar";
          }
        });
        const printBtn = el("button", { type: "button", class: "btn-secondary" }, "Imprimir checklist");
        printBtn.addEventListener("click", () => {
          window.print();
        });
        btnRow.appendChild(copyBtn);
        btnRow.appendChild(printBtn);
        card.appendChild(btnRow);
        outPcdt.appendChild(card);
      }
    } catch (err) {
      renderError(outPcdt, err);
    }
  });
}

function wireAns() {
  const formReaj = document.getElementById("form-ans-reajuste");
  const outReaj = document.getElementById("result-ans-reajuste");
  formReaj?.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!outReaj) return;
    try {
      const payload = {
        tipo_plano: document.getElementById("ans-tipo")?.value || "individual_familiar",
        periodo_referencia: document.getElementById("ans-periodo")?.value || "2026-2027",
        percentual_aplicado: parseBrDecimal(document.getElementById("ans-pct")?.value || "0"),
        reajuste_por_idade_aplicado: Boolean(document.getElementById("ans-reaj-idade")?.checked),
      };
      const idade = document.getElementById("ans-idade")?.value;
      const f1 = parseBrDecimal(document.getElementById("ans-f1")?.value || "");
      const f10 = parseBrDecimal(document.getElementById("ans-f10")?.value || "");
      if (idade) payload.idade_beneficiario = Number(idade);
      if (f1) payload.valor_primeira_faixa = f1;
      if (f10) payload.valor_decima_faixa = f10;
      const res = auditarReajustePlanoSaude(payload, runtime.paramsBundle);
      const tone = res.status === "regular" ? "ok" : res.violacoes_detectadas?.length ? "alert" : "warn";
      clearAndShow(outReaj, tone);
      outReaj.appendChild(el("p", { class: "result-title" }, res.resumo || `Status: ${res.status}`));
      if (res.teto_ans_pct != null) {
        outReaj.appendChild(
          el("p", {}, `Teto ANS: ${res.teto_ans_pct}% · Aplicado: ${res.percentual_aplicado}%`),
        );
      }
      appendList(outReaj, "Violações ou alertas detectados", res.violacoes_detectadas || []);
    } catch (err) {
      renderError(outReaj, err);
    }
  });

  const formPrazos = document.getElementById("form-ans-prazos");
  const outPrazos = document.getElementById("result-ans-prazos");
  formPrazos?.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!outPrazos) return;
    try {
      const res = avaliarPrazosECoberturaAns(
        {
          categoria_atendimento: document.getElementById("ans-cat")?.value || "consulta_especialidade",
          tipo_demanda: document.getElementById("ans-demanda")?.value || "prazo_atendimento",
          dias_uteis_espera: Number(document.getElementById("ans-espera")?.value || 0),
          dias_uteis_sem_resposta_operadora: Number(document.getElementById("ans-sem-resp")?.value || 0),
        },
        runtime.paramsBundle,
      );
      clearAndShow(outPrazos, res.prazo_rn566_excedido || res.prazo_rn623_excedido ? "alert" : "ok");
      outPrazos.appendChild(el("p", { class: "result-title" }, res.resumo || `Status: ${res.status}`));
      outPrazos.appendChild(
        el(
          "p",
          {},
          `Prazo RN 566: ${res.prazo_maximo_rn566_dias_uteis ?? "-"} dias úteis · Resposta RN 623: ${res.prazo_resposta_rn623_dias_uteis ?? "-"} dias úteis`,
        ),
      );
      if (typeof res.criterios_adi7265_atendidos === "number") {
        outPrazos.appendChild(
          el("p", { class: "status-note" }, `Critérios ADI 7.265 atendidos: ${res.criterios_adi7265_atendidos}/5`),
        );
      }
      appendList(outPrazos, "Critérios ADI 7.265 pendentes", res.criterios_adi7265_pendentes || []);
    } catch (err) {
      renderError(outPrazos, err);
    }
  });

  const formPort = document.getElementById("form-ans-portab");
  const outPort = document.getElementById("result-ans-portab");
  formPort?.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!outPort) return;
    try {
      const res = avaliarCarenciasEPortabilidadeAns(
        {
          modo: document.getElementById("ans-modo")?.value || "portabilidade",
          anos_no_plano_origem: Number(document.getElementById("ans-anos")?.value || 2),
          tipo_procedimento_carencia: document.getElementById("ans-proc-car")?.value || "geral_ambulatorial_hospitalar",
          dias_desde_contratacao: Number(document.getElementById("ans-dias-cont")?.value || 30),
          plano_ativo_e_adimplente: Boolean(document.getElementById("ans-adimplente")?.checked),
          descredenciamento_hospital_rn585: Boolean(document.getElementById("ans-descred")?.checked),
          perda_vinculo_ou_extincao: Boolean(document.getElementById("ans-perda")?.checked),
        },
        runtime.paramsBundle,
      );
      clearAndShow(outPort, res.elegivel === true || res.status === "carencia_cumprida" ? "ok" : "warn");
      outPort.appendChild(el("p", { class: "result-title" }, res.resumo || `Status: ${res.status}`));
      if (res.carencia_maxima_legal) {
        outPort.appendChild(el("p", {}, `Carência máxima legal: ${res.carencia_maxima_legal}`));
      }
      appendList(outPort, "Critérios atendidos", res.criterios_atendidos || []);
      appendList(outPort, "Pendências", res.pendencias || []);
    } catch (err) {
      renderError(outPort, err);
    }
  });

  const formRol = document.getElementById("form-ans-rol");
  const outRol = document.getElementById("result-ans-rol");
  formRol?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!outRol) return;
    try {
      const consulta = document.getElementById("ans-rol-consulta")?.value || "";
      const segmentacao = document.getElementById("ans-rol-seg")?.value || "todas";
      const apenasDut = Boolean(document.getElementById("ans-rol-dut")?.checked);
      if (runtime.rolAnsManifest && !runtime.rolAnsData) {
        runtime.rolAnsData = await loadRolAns(runtime.rolAnsManifest, {
          baseUrl: runtime.rolAnsBaseUrl,
        });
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
      clearAndShow(outRol, res.total_encontrados > 0 ? "ok" : "warn");
      outRol.appendChild(el("p", { class: "result-title" }, res.resumo));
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
      renderError(outRol, err);
    }
  });
}

function wireVacinas() {
  const form = document.getElementById("form-vacinas");
  const out = document.getElementById("result-vacinas");
  const btnIcs = document.getElementById("btn-download-ics");

  const run = (withIcs = false) => {
    if (!out) return null;
    try {
      const anoRef = Number(document.getElementById("vac-ano")?.value || 2026);
      const res = consultarCalendarioVacinalPni(
        {
          grupo: document.getElementById("vac-grupo")?.value || "adulto",
          gerar_ics: withIcs,
          ano_referencia: anoRef,
          mes_referencia: Number(document.getElementById("vac-mes")?.value || 1),
        },
        runtime.paramsBundle,
      );
      runtime.lastVacinasResult = res;
      clearAndShow(out, "ok");
      out.appendChild(el("p", { class: "result-title" }, res.resumo || `${res.total_vacinas} vacina(s) — ${res.grupo}`));
      const wrap = el("div", { class: "table-wrap" });
      const table = el("table");
      const thead = el("thead");
      const hr = el("tr");
      for (const h of ["Vacina", "Momento", "Doses / esquema"]) hr.appendChild(el("th", {}, h));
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
      out.appendChild(wrap);
      return { res, anoRef };
    } catch (err) {
      renderError(out, err);
      return null;
    }
  };

  form?.addEventListener("submit", (e) => {
    e.preventDefault();
    run(false);
  });

  btnIcs?.addEventListener("click", () => {
    const outData = run(true);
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
  const formOnco = document.getElementById("form-paciente-onco");
  const outOnco = document.getElementById("result-paciente-onco");
  formOnco?.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!outOnco) return;
    try {
      const dataVal = (document.getElementById("pac-data")?.value || "").trim();
      const payload = {
        modo: "oncologia_30_60",
        etapa_oncologia: document.getElementById("pac-etapa")?.value || "pos_laudo_tratamento_60d",
        dias_corridos_espera: Number(document.getElementById("pac-dias")?.value || 0),
        rede_atendimento: document.getElementById("pac-rede")?.value || "sus",
      };
      if (dataVal) payload.data_solicitacao_ou_laudo = parseBrDateToIso(dataVal);
      const res = avaliarDireitosPaciente(payload, runtime.paramsBundle || {});
      clearAndShow(outOnco, res.status === "prazo_excedido" ? "alert" : "ok");
      outOnco.appendChild(el("p", { class: "result-title" }, res.resumo));
      if (res.data_limite_iso) {
        outOnco.appendChild(
          el(
            "p",
            { class: "status-note" },
            `Data-limite legal estimada: ${formatIsoToBrDate(res.data_limite_iso)}`,
          ),
        );
      }
      appendList(outOnco, "Exceções / observações legais", res.excecoes_legais);
      appendList(outOnco, "Passos práticos", res.passos_praticos);
      appendCitations(outOnco, res.citacoes);
    } catch (err) {
      renderError(outOnco, err);
    }
  });

  const formAcomp = document.getElementById("form-paciente-acomp");
  const outAcomp = document.getElementById("result-paciente-acomp");
  formAcomp?.addEventListener("submit", (e) => {
    e.preventDefault();
    if (!outAcomp) return;
    try {
      const res = avaliarDireitosPaciente(
        {
          modo: "direito_acompanhante",
          perfil_acompanhante: document.getElementById("pac-perfil")?.value || "mulher_lei_14737",
          tipo_servico: document.getElementById("pac-servico")?.value || "sus_publico",
          envolve_sedacao_ou_rebaixamento: Boolean(document.getElementById("pac-sedacao")?.checked),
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
      clearAndShow(outAcomp, tone);
      outAcomp.appendChild(el("p", { class: "result-title" }, res.resumo));
      appendList(outAcomp, "Exceções e regras legais", res.excecoes_legais);
      appendList(outAcomp, "Passos práticos", res.passos_praticos);
      appendCitations(outAcomp, res.citacoes);
    } catch (err) {
      renderError(outAcomp, err);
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

  navState.reportCtrl = createReportController({
    toolbarHost: document.getElementById("active-report-toolbar"),
    printHeaderEl: document.getElementById("print-dossier-header"),
    printFooterEl: document.getElementById("print-dossier-footer"),
    baseUrl: ROOT_URL.toString(),
    getActiveTool: getActiveToolMeta,
  });

  setupHubFiltering();
  setupNavigationBindings();

  const applyRouteFromHash = (rawHash, { scrollTop = false } = {}) => {
    const shared = parseIncomingShareHash(rawHash);
    if (shared?.slug && MODULE_IDS.includes(shared.slug)) {
      openTool(shared.slug, { updateHash: false, scrollTop });
      const panel = document.getElementById(`panel-${shared.slug}`);
      if (shared.payload?.fields) {
        hydratePanelFields(panel, shared.payload.fields);
      }
      return true;
    }
    const hashMod = String(rawHash || "").replace(/^#/, "").trim();
    if (MODULE_IDS.includes(hashMod)) {
      openTool(hashMod, { updateHash: false, scrollTop });
      return true;
    }
    return false;
  };

  const handledHash = applyRouteFromHash(window.location.hash, { scrollTop: false });
  if (!handledHash) {
    const bodyInitial = document.body.dataset.initialTool || "";
    if (MODULE_IDS.includes(bodyInitial)) {
      openTool(bodyInitial, { updateHash: false, scrollTop: false });
    } else {
      showHub({ updateHash: false, scrollTop: false });
    }
  }

  window.addEventListener("hashchange", () => {
    if (!window.location.hash) {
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

  wireMedicamentos();
  wireCnes();
  wireSus();
  wireAns();
  wireVacinas();
  wirePaciente();
  loadInitialData();
  registerSw();
});
