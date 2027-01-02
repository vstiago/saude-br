"""Testes de regressão para SEO, Open Graph, Twitter Cards, JSON-LD e Search Console."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from ecobr_kit.og_cards import OG_HEIGHT, OG_WIDTH, inspect_png_dimensions
from scripts.build_web_pages import BASE_URL, MODULE_SPECS, build_site

EXPECTED_GSC = "google-site-verification: google92b539d17b95fd22.html"
CANONICAL_RE = r'<link rel="canonical" href="([^"]+)">'
OG_URL_RE = r'<meta property="og:url" content="([^"]+)">'
OG_IMG_RE = r'<meta property="og:image" content="([^"]+)">'
OG_TITLE_RE = r'<meta property="og:title" content="([^"]+)">'
TW_IMG_RE = r'<meta name="twitter:image" content="([^"]+)">'
TW_TITLE_RE = r'<meta name="twitter:title" content="([^"]+)">'
ROBOTS_RE = r'<meta name="robots" content="([^"]+)">'
TW_CARD_RE = r'<meta name="twitter:card" content="([^"]+)">'


def _extract_meta(html: str, pattern: str, label: str) -> str:
    matches = re.findall(pattern, html)
    assert len(matches) == 1, f"{label}: esperado 1 ocorrência, encontrado {len(matches)}"
    return str(matches[0])


def _extract_jsonld(html: str) -> tuple[str, dict[str, Any]]:
    matches = re.findall(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    assert len(matches) == 1, f"JSON-LD: esperado 1 bloco, encontrado {len(matches)}"
    raw = str(matches[0])
    parsed: dict[str, Any] = json.loads(raw)
    return raw, parsed


def test_build_site_seo_social_cards_and_jsonld(tmp_path: Path) -> None:
    out_dir = tmp_path / "_site"
    build_site(out_dir)

    gsc = out_dir / "google92b539d17b95fd22.html"
    assert gsc.exists()
    assert gsc.read_text(encoding="utf-8").strip() == EXPECTED_GSC

    # Raiz
    root_html = (out_dir / "index.html").read_text(encoding="utf-8")
    root_url = f"{BASE_URL}/"
    root_img = f"{BASE_URL}/og-image.png"

    assert _extract_meta(root_html, CANONICAL_RE, "root canonical") == root_url
    assert _extract_meta(root_html, OG_URL_RE, "root og:url") == root_url
    assert _extract_meta(root_html, OG_IMG_RE, "root og:image") == root_img
    assert _extract_meta(root_html, TW_IMG_RE, "root twitter:image") == root_img
    assert _extract_meta(root_html, ROBOTS_RE, "root robots") == (
        "index,follow,max-image-preview:large"
    )
    assert _extract_meta(root_html, TW_CARD_RE, "root twitter:card") == "summary_large_image"
    assert inspect_png_dimensions(out_dir / "og-image.png") == (OG_WIDTH, OG_HEIGHT)

    root_raw, root_ld = _extract_jsonld(root_html)
    assert "Zero-PII" not in root_raw
    root_types = {item["@type"]: item for item in root_ld["@graph"]}
    assert {"WebApplication", "FAQPage"}.issubset(root_types)
    assert root_types["WebApplication"]["applicationCategory"] == "HealthApplication"
    assert root_types["WebApplication"]["url"] == root_url
    assert root_types["WebApplication"].get("description")
    assert len(root_types["FAQPage"]["mainEntity"]) == 3

    # Todas as 32 rotas
    assert len(MODULE_SPECS) == 32
    for spec in MODULE_SPECS:
        page_html = (out_dir / spec.slug / "index.html").read_text(encoding="utf-8")
        expected_url = f"{BASE_URL}/{spec.slug}/"
        expected_img = f"{BASE_URL}/{spec.slug}/og-image.png"

        assert _extract_meta(page_html, CANONICAL_RE, f"{spec.slug} canonical") == expected_url
        assert _extract_meta(page_html, OG_URL_RE, f"{spec.slug} og:url") == expected_url
        assert _extract_meta(page_html, OG_IMG_RE, f"{spec.slug} og:image") == expected_img
        assert _extract_meta(page_html, TW_IMG_RE, f"{spec.slug} twitter:image") == expected_img
        assert inspect_png_dimensions(out_dir / spec.slug / "og-image.png") == (OG_WIDTH, OG_HEIGHT)

        og_title = _extract_meta(page_html, OG_TITLE_RE, f"{spec.slug} og:title")
        tw_title = _extract_meta(page_html, TW_TITLE_RE, f"{spec.slug} twitter:title")
        assert og_title == tw_title

        raw_ld, data_ld = _extract_jsonld(page_html)
        assert "Zero-PII" not in raw_ld
        types = {item["@type"]: item for item in data_ld["@graph"]}
        assert {"WebApplication", "BreadcrumbList"}.issubset(types)
        assert types["WebApplication"]["applicationCategory"] == "HealthApplication"
        assert types["WebApplication"]["url"] == expected_url
        assert types["BreadcrumbList"]["itemListElement"][1]["item"] == expected_url

    sitemap = (out_dir / "sitemap.xml").read_text(encoding="utf-8")
    llms = (out_dir / "llms.txt").read_text(encoding="utf-8")
    llms_full = (out_dir / "llms-full.txt").read_text(encoding="utf-8")
    for slug in (
        "operadoras-ans",
        "cesta-medicamentos",
        "importacao-pf",
        "opm-sigtap",
        "conitec-pcdts",
        "filas-regulacao",
        "doacao-sangue-medula",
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
    ):
        assert f"/{slug}/" in sitemap
        assert f"/{slug}/" in llms
    for removed in (
        "manutencao-rescisao-ans",
        "dependentes-urgencia-ans",
        "reembolso-rede-ans",
        "direitos-paciente",
        "prontuario-lme",
        "gestante-raps",
    ):
        assert f"/{removed}/" not in sitemap
        assert f"/{removed}/" not in llms
    assert "30 tools" in llms
    assert "30 tools" in llms_full
    assert "`0.10.0`" in llms_full
    for tool_name in (
        "consultar_operadora_ans",
        "planejar_cesta_medicamentos",
        "avaliar_importacao_excepcional_pf",
        "consultar_opm_sigtap",
        "consultar_conitec_pcdts",
        "avaliar_fila_regulacao_sus",
        "avaliar_direitos_doacao_sangue_medula",
    ):
        assert tool_name in llms_full
    assert 'type="date"' not in root_html.lower()
    assert "2211" in root_html
    assert "Oficina Ortopédica" in root_html
    assert "20 ferramentas" not in root_html
    assert "Exibindo 20 de 20" not in root_html
    assert "Exibindo 32 de 32 ferramentas" in root_html
    meta_desc = _extract_meta(
        root_html, r'<meta name="description" content="([^"]+)">', "meta desc"
    )
    assert "32 ferramentas" in meta_desc
    assert "32 ferramentas" in root_types["WebApplication"]["description"]
    assert len(root_types["WebApplication"]["featureList"]) == 32

    # #quick-calc-select deve listar os 32 MODULE_SPECS com optgroups (8), (7), (6), (6), (5)
    from html.parser import HTMLParser

    class _QuickSelectParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self._in_select = False
            self.optgroups: list[str] = []
            self.values: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            amap = dict(attrs)
            if tag == "select" and amap.get("id") == "quick-calc-select":
                self._in_select = True
            elif self._in_select and tag == "optgroup" and amap.get("label"):
                self.optgroups.append(str(amap["label"]))
            elif self._in_select and tag == "option" and amap.get("value"):
                self.values.append(str(amap["value"]))

        def handle_endtag(self, tag: str) -> None:
            if self._in_select and tag == "select":
                self._in_select = False

    parser = _QuickSelectParser()
    parser.feed(root_html)
    assert parser.optgroups == [
        "Medicamentos & Farmácia (8)",
        "Rede SUS & Prevenção (7)",
        "Planos ANS: Cobertura & Preços (6)",
        "Planos ANS: Contrato & Emergências (6)",
        "Direitos do Paciente & Ouvidoria (5)",
    ]
    assert set(parser.values) == {s.slug for s in MODULE_SPECS}
    assert len(parser.values) == 32


def test_build_site_copies_sigtap_and_conitec_tolerantly(tmp_path: Path, monkeypatch: Any) -> None:
    import pytest

    monkeypatch.setattr("scripts.build_web_pages.generate_og_cards", lambda _out, _specs: [])

    sigtap_dir = tmp_path / "sigtap"
    conitec_dir = tmp_path / "conitec"
    sigtap_dir.mkdir()
    conitec_dir.mkdir()
    (sigtap_dir / "opm-sigtap-manifest.json").write_text("{}", encoding="utf-8")
    (sigtap_dir / "opm-sigtap.json.gz").write_bytes(b"\x1f\x8b")
    (conitec_dir / "conitec-pcdts-manifest.json").write_text("{}", encoding="utf-8")
    (conitec_dir / "conitec-pcdts.json.gz").write_bytes(b"\x1f\x8b")

    out_with = tmp_path / "site_with"
    build_site(out_with, sigtap_dir=sigtap_dir, conitec_dir=conitec_dir)
    assert (out_with / "data" / "sigtap" / "opm-sigtap-manifest.json").exists()
    assert (out_with / "data" / "sigtap" / "opm-sigtap.json.gz").exists()
    assert (out_with / "data" / "conitec" / "conitec-pcdts-manifest.json").exists()
    assert (out_with / "data" / "conitec" / "conitec-pcdts.json.gz").exists()

    out_without = tmp_path / "site_without"
    build_site(out_without, sigtap_dir=tmp_path / "missing_s", conitec_dir=tmp_path / "missing_c")
    assert not (out_without / "data" / "sigtap").exists()
    assert not (out_without / "data" / "conitec").exists()

    # Rejeitar extensão fora de (.json, .json.gz)
    bad_ext = tmp_path / "bad_ext"
    bad_ext.mkdir()
    (bad_ext / "evil.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="Extensão não permitida"):
        build_site(tmp_path / "site_bad_ext", sigtap_dir=bad_ext)

    # Rejeitar symlink em sigtap_dir / conitec_dir
    target = tmp_path / "real.json"
    target.write_text("{}", encoding="utf-8")
    sym_dir = tmp_path / "sym_dir"
    sym_dir.mkdir()
    (sym_dir / "link.json").symlink_to(target)
    with pytest.raises(ValueError, match="Symlink não permitido"):
        build_site(tmp_path / "site_sym", conitec_dir=sym_dir)


def test_wbs85_pwa_form_controls_and_dom_integrity() -> None:
    from html.parser import HTMLParser

    html_src = (Path(__file__).resolve().parent.parent / "web" / "index.html").read_text(
        encoding="utf-8"
    )

    class _DomAuditParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.ids: list[str] = []
            self.label_fors: list[str] = []
            self.select_options: dict[str, list[str]] = {}
            self._current_select: str | None = None
            self.inputs_by_form: dict[str, list[dict[str, str]]] = {}
            self._current_form: str | None = None
            self.has_date_input = False

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            amap = {k: (v or "") for k, v in attrs}
            el_id = amap.get("id", "")
            if el_id:
                self.ids.append(el_id)
            if tag == "label" and amap.get("for"):
                self.label_fors.append(amap["for"])
            if tag == "form" and el_id:
                self._current_form = el_id
                self.inputs_by_form.setdefault(el_id, [])
            if tag == "input":
                if amap.get("type", "").lower() == "date":
                    self.has_date_input = True
                if self._current_form:
                    self.inputs_by_form[self._current_form].append(amap)
            if tag == "select" and el_id:
                self._current_select = el_id
                self.select_options.setdefault(el_id, [])
            if tag == "option" and self._current_select is not None:
                self.select_options[self._current_select].append(amap.get("value", ""))

        def handle_endtag(self, tag: str) -> None:
            if tag == "select":
                self._current_select = None
            elif tag == "form":
                self._current_form = None

    audit = _DomAuditParser()
    audit.feed(html_src)

    # Zero <input type="date">
    assert not audit.has_date_input

    # Zero IDs duplicados
    seen: set[str] = set()
    dups: list[str] = []
    for el_id in audit.ids:
        if el_id in seen:
            dups.append(el_id)
        seen.add(el_id)
    assert not dups, f"IDs duplicados encontrados: {dups}"

    # Zero <label for="..."> órfãos
    orphan_labels = [target for target in audit.label_fors if target not in seen]
    assert not orphan_labels, f"Labels órfãos encontrados: {orphan_labels}"

    # WBS 8.5: Validador de Receitas (#rec-tipo)
    rec_opts = set(audit.select_options.get("rec-tipo", []))
    assert {"lista_c3", "lista_c5", "retencao_glp1"}.issubset(rec_opts)

    # WBS 8.5: CNES (#cnes-categoria)
    cnes_opts = set(audit.select_options.get("cnes-categoria", []))
    assert {"pronto_socorro", "unidade_mista"}.issubset(cnes_opts)

    # WBS 8.5: Falta no SUS (#form-falta-sus) — input opcional medicamento_ou_tecnologia
    falta_inputs = audit.inputs_by_form.get("form-falta-sus", [])
    med_inputs = [i for i in falta_inputs if i.get("name") == "medicamento_ou_tecnologia"]
    assert len(med_inputs) == 1
    assert med_inputs[0].get("type") == "text"
    assert med_inputs[0].get("id") in audit.label_fors


def test_wbs91_p0_controls_lazy_boot_no_jargon_and_clean_print() -> None:
    from html.parser import HTMLParser

    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (root / "web" / "js" / "app.js").read_text(encoding="utf-8")
    report_js = (root / "web" / "js" / "report.js").read_text(encoding="utf-8")

    class _PrazosFormParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self._in_prazos = False
            self._current_select: str | None = None
            self.select_options: dict[str, list[str]] = {}
            self.inputs: dict[str, dict[str, str]] = {}
            self.req_form_classes: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            amap = {k: (v or "") for k, v in attrs}
            if tag == "form" and amap.get("id") == "form-ans-prazos":
                self._in_prazos = True
            elif tag == "form" and amap.get("id") == "form-requerimentos":
                self.req_form_classes = amap.get("class", "").split()
            if not self._in_prazos:
                return
            if tag == "select" and amap.get("id"):
                self._current_select = amap["id"]
                self.select_options.setdefault(amap["id"], [])
            elif tag == "option" and self._current_select is not None:
                self.select_options[self._current_select].append(amap.get("value", ""))
            elif tag == "input" and amap.get("name"):
                raw_attrs = dict(attrs)
                self.inputs[amap["name"]] = {
                    "type": amap.get("type", ""),
                    "checked": "1" if "checked" in raw_attrs else "0",
                }

        def handle_endtag(self, tag: str) -> None:
            if tag == "select":
                self._current_select = None
            elif tag == "form" and self._in_prazos:
                self._in_prazos = False

    parsed = _PrazosFormParser()
    parsed.feed(html_src)

    # Todas as 10 categorias RN 566 e 3 tipos de demanda
    assert set(parsed.select_options.get("ans-cat", [])) == {
        "urgencia_emergencia",
        "laboratorio_analises_clinicas",
        "consulta_basica",
        "consulta_odontologica",
        "terapias_multidisciplinares",
        "exames_diagnostico_terapia_ambulatorial",
        "hospital_dia",
        "consulta_especialidade",
        "procedimento_alta_complexidade",
        "internacao_eletiva",
    }
    assert set(parsed.select_options.get("ans-demanda", [])) == {
        "prazo_atendimento",
        "negativa_cobertura_rol",
        "negativa_fora_do_rol",
    }
    assert {
        "nao_informada",
        "AMB",
        "HCO",
        "HSO",
        "OD",
        "REF",
        "PAC",
    }.issubset(set(parsed.select_options.get("ans-prazos-seg", [])))
    assert parsed.inputs["codigo_tuss_ou_procedimento"]["type"] == "text"
    for check_name in (
        "plano_segmentacao_compativel",
        "carencia_cumprida",
        "prescricao_profissional_habilitado",
        "sem_negativa_expressa_ou_par_ans",
        "sem_alternativa_adequada_no_rol",
        "evidencia_cientifica_alto_nivel",
        "registro_anvisa",
    ):
        assert parsed.inputs[check_name]["type"] == "checkbox"
    assert parsed.inputs["prescricao_profissional_habilitado"]["checked"] == "1"
    assert "no-print" in parsed.req_form_classes

    # Sem jargão técnico, CLI hints ou clipboard direto na UI
    for forbidden in (
        "rlEstabSipac",
        "rlEstabServClass",
        ".json.gz",
        "uvx saude-br data sync",
        "saude-br sync",
    ):
        assert forbidden not in app_js, f"Jargão encontrado em app.js: {forbidden}"
        assert forbidden not in html_src, f"Jargão encontrado em index.html: {forbidden}"
    assert "navigator.clipboard.writeText" not in app_js
    assert '"2026' not in report_js

    # Boot carrega apenas data/params.json; URLs padronizadas com rootAssetUrl
    boot_match = re.search(r"async function loadInitialData\(\)\s*\{(.*?)\n\}", app_js, re.S)
    assert boot_match is not None
    boot_body = boot_match.group(1)
    assert "data/params.json" in boot_body
    assert "-manifest.json" not in boot_body
    assert boot_body.count("fetchJsonOptional") == 1
    assert "ensureManifestLoaded" in app_js
    assert "ensureManifestsForTool" in app_js
    for key in ("operadorasAnsBaseUrl", "opmSigtapBaseUrl", "conitecPcdtsBaseUrl"):
        assert re.search(rf"{key}:\s*rootAssetUrl\(", app_js)
    assert "window.location.assign(`${rootAssetUrl(`${moduleId}/`)}${suffix}`)" in app_js
    assert "ENUM_LABELS" in app_js
    assert "appendConsolidatedResultFooter" in app_js
    assert "NON_SHAREABLE_SLUGS" in report_js
    assert "cesta-medicamentos" in report_js

    # Round-1 PR #111: privacidade, escopo ADI 7.265, acessibilidade e contraste
    styles_css = (root / "web" / "styles.css").read_text(encoding="utf-8")
    assert 'id="ans-prazos-tuss"' in html_src
    tuss_tag = re.search(r'<input[^>]*id="ans-prazos-tuss"[^>]*>', html_src)
    assert tuss_tag is not None and 'data-no-persist="true"' in tuss_tag.group(0)
    assert "RN 465/2021" in html_src
    assert (
        '<select id="quick-calc-select" class="quick-calc-select">' in html_src
        and 'id="quick-calc-select" class="quick-calc-select" aria-label=' not in html_src
    )
    assert "isShareableSlug(shared.slug)" in app_js
    assert "const showAdi =" in app_js
    assert "color:#8a1c2e" not in app_js
    assert "salt-ambiguity-warning" in app_js
    assert 'for (const evtName of ["submit", "change", "input"])' in app_js
    assert "focusin" not in app_js.split("const recordActiveForm")[1].split("setupHubFiltering")[0]
    assert "flex-shrink: 0;" in styles_css
    assert "pre.req-template-text" in styles_css
    assert ':root[data-theme="dark"]' in styles_css.split("@media print")[1]
    assert "eco-qr-share-url" in report_js
    assert 'aria-labelledby", "eco-qr-dialog-title"' in report_js
    assert "aria-disabled" not in report_js
    assert "buildToolShareHash" in report_js
    assert "formatUserError" in app_js
    assert "Partição PFPB" not in app_js
    assert "<code>cer</code>" not in html_src
    assert "filtro 'cer'" not in app_js


def test_wbs92_shell_dom_privacy_and_mobile_invariants() -> None:
    from html.parser import HTMLParser

    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root / "web" / "js" / "app.js").read_text(encoding="utf-8")
    shell_js = (root / "web" / "js" / "shell.js").read_text(encoding="utf-8")

    # Zero <input type="date"> e zero persistência proibida em app.js e shell.js
    assert 'type="date"' not in html_src.lower()
    for fname, src in (("app.js", app_js), ("shell.js", shell_js)):
        assert "localStorage" not in src, f"localStorage encontrado em {fname}"
        assert "sessionStorage" not in src, f"sessionStorage encontrado em {fname}"

    class _ShellParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.elements_by_id: dict[str, dict[str, str]] = {}
            self.disclaimer_attrs: dict[str, str] | None = None
            self.disclaimer_has_open = False
            self._in_req_panel = False
            self.req_first_card_classes: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            raw = dict(attrs)
            amap = {k: (v or "") for k, v in attrs}
            if amap.get("id"):
                self.elements_by_id[amap["id"]] = amap
            if tag == "details" and "disclaimer-banner" in amap.get("class", "").split():
                self.disclaimer_attrs = amap
                self.disclaimer_has_open = "open" in raw
            if tag == "section" and amap.get("id") == "panel-requerimentos":
                self._in_req_panel = True
            elif self._in_req_panel and not self.req_first_card_classes and tag == "div":
                classes = amap.get("class", "").split()
                if "card-subtle" in classes:
                    self.req_first_card_classes = classes

        def handle_endtag(self, tag: str) -> None:
            if tag == "section" and self._in_req_panel:
                self._in_req_panel = False

    parsed = _ShellParser()
    parsed.feed(html_src)

    # <details class="disclaimer-banner"> recolhido por padrão (role="note" no <p> interno)
    assert parsed.disclaimer_attrs is not None
    assert parsed.disclaimer_attrs.get("role") is None
    assert not parsed.disclaimer_has_open

    # #session-sync-bar presente e inicialmente oculta no Hub
    assert "session-sync-bar" in parsed.elements_by_id
    assert "hidden" in parsed.elements_by_id["session-sync-bar"]
    for el_id in ("session-sync-chips", "chk-session-sync", "btn-new-session"):
        assert el_id in parsed.elements_by_id

    # #active-report-toolbar preservado em index.html para build_web_pages.py
    assert '<div id="active-report-toolbar" class="no-print" hidden></div>' in html_src

    # Campos clínicos / termos de busca marcados com data-no-persist="true"
    for field_id in (
        "sus-pcdt-slug",
        "sus-medicamento",
        "lme-pcdt-slug",
        "pfpb-indicacao",
        "pac-etapa",
        "raps-publico",
        "raps-modalidade",
        "med-consulta",
        "cmed-consulta",
        "ans-rol-consulta",
        "ans-prazos-tuss",
        "opm-consulta",
        "conitec-consulta",
    ):
        assert field_id in parsed.elements_by_id, f"Ausente: {field_id}"
        assert parsed.elements_by_id[field_id].get("data-no-persist") == "true", field_id

    # Card externo de #panel-requerimentos não imprime vazio (coberto por syncCardPrintState)
    assert "no-print" in parsed.req_first_card_classes
    assert "#panel-requerimentos .card-subtle:has(#result-requerimentos[hidden])" not in styles_css
    assert "syncCardPrintState" in app_js

    # Primitivas CSS do shell reativo e chrome mobile compacto
    for token in (
        ".split-grid",
        ".result-sheet",
        ".preset-row",
        ".preset-chip",
        ".session-sync-bar",
        ".session-sync-chip",
        ".badge-status-dot",
        "@media (min-width: 960px)",
        "@media (max-width: 959px)",
        "body.is-tool-mode .eco-header-inner",
        "body.is-tool-mode .eco-microbar-inner",
    ):
        assert token in styles_css, f"Token CSS ausente: {token}"


def test_wbs92_round1_a11y_touch_targets_and_disclaimer_layout() -> None:
    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root / "web" / "js" / "app.js").read_text(encoding="utf-8")
    shell_js = (root / "web" / "js" / "shell.js").read_text(encoding="utf-8")

    # Disclaimer: role="note" no <p class="disclaimer-body">, não no <details>
    assert '<details class="disclaimer-banner">' in html_src
    assert '<p class="disclaimer-body" role="note">' in html_src
    assert '<span class="disclaimer-more">' in html_src
    summary_text_block = styles_css.split(".disclaimer-summary-text {")[1].split("}")[0]
    assert "white-space: nowrap" not in summary_text_block
    assert "text-overflow: ellipsis" not in summary_text_block

    # #cesta-item-consulta protegido, feedback sr-only e #btn-jump-result inicia oculto
    cesta_tag = re.search(r'<input[^>]*id="cesta-item-consulta"[^>]*>', html_src)
    assert cesta_tag is not None and 'data-no-persist="true"' in cesta_tag.group(0)
    assert 'id="session-sync-feedback" class="sr-only" role="status" aria-live="polite"' in html_src
    jump_tag = re.search(r'<button[^>]*id="btn-jump-result"[^>]*>', html_src)
    assert jump_tag is not None and "hidden" in jump_tag.group(0)

    # Zero storage literal em app.js e shell.js
    for fname, src in (("app.js", app_js), ("shell.js", shell_js)):
        assert "localStorage" not in src, fname
        assert "sessionStorage" not in src, fname

    # Primitivas Round-1 no CSS
    for token in (
        "env(safe-area-inset-bottom",
        "scroll-margin-top: 3.75rem",
        "outline: 2px solid transparent",
        ".disclaimer-extra",
        ".more-open",
        ".session-sync-bar.is-paused",
        "@media (max-width: 480px)",
    ):
        assert token in styles_css, token


def test_wbs93_medicamentos_integration_dom_and_privacy() -> None:
    from html.parser import HTMLParser

    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (root / "web" / "js" / "app.js").read_text(encoding="utf-8")
    shell_js = (root / "web" / "js" / "shell.js").read_text(encoding="utf-8")
    report_js = (root / "web" / "js" / "report.js").read_text(encoding="utf-8")

    # Follow-ups WBS 9.2
    assert "threshold: 0.01" in shell_js
    assert (
        'box.textContent = "";'
        in app_js.split("function resetAllPanelsForNewSession(")[1].split(
            "function flashNewSessionButton("
        )[0]
    )
    new_session_tag = re.search(r'<button[^>]*id="btn-new-session"[^>]*>', html_src)
    assert new_session_tag is not None
    assert (
        'aria-label="Novo atendimento — limpar campos, resultados e dados desta aba"'
        in new_session_tag.group(0)
    )
    assert 'title="Novo atendimento — limpar campos, resultados e dados desta aba"' in (
        new_session_tag.group(0)
    )

    # Zero <input type="date">, zero storage literal
    assert 'type="date"' not in html_src.lower()
    for fname, src in (("app.js", app_js), ("shell.js", shell_js)):
        assert "localStorage" not in src, fname
        assert "sessionStorage" not in src, fname

    # Remoção dos controles duplicados em falta-sus
    for removed_id in ("form-pcdt-checklist", "pcdt-slug", "pcdt-consulta", "pcdt-tipo"):
        assert f'id="{removed_id}"' not in html_src, f"Duplicado ainda presente: {removed_id}"
    assert '"pcdt-slug"' not in app_js

    # Aviso de privacidade ao copiar link/resumo + cesta não compartilhável
    assert "getCopyPrivacyNote" in app_js
    assert "getCopyPrivacyNote" in report_js
    assert 'const NON_SHAREABLE_SLUGS = new Set(["cesta-medicamentos"]);' in report_js

    # Estrutura de painéis migrados
    class _PanelParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.active_panel: str | None = None
            self.panel_classes: dict[str, set[str]] = {}
            self.panel_show_when: dict[str, list[str]] = {}
            self.elements_by_id: dict[str, dict[str, str]] = {}
            self.ids: list[str] = []
            self.label_fors: list[str] = []

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            amap = {k: (v or "") for k, v in attrs}
            el_id = amap.get("id", "")
            if el_id:
                self.ids.append(el_id)
                self.elements_by_id[el_id] = amap
            if tag == "label" and amap.get("for"):
                self.label_fors.append(amap["for"])
            if tag == "section" and el_id in {
                "panel-medicamentos",
                "panel-farmacia-popular",
                "panel-falta-sus",
                "panel-cesta-medicamentos",
            }:
                self.active_panel = el_id
                self.panel_classes[el_id] = set()
                self.panel_show_when[el_id] = []
            if self.active_panel is not None:
                for cls in amap.get("class", "").split():
                    self.panel_classes[self.active_panel].add(cls)
                if "data-show-when" in amap:
                    self.panel_show_when[self.active_panel].append(amap["data-show-when"])

        def handle_endtag(self, tag: str) -> None:
            if tag == "section" and self.active_panel is not None:
                self.active_panel = None

    parsed = _PanelParser()
    parsed.feed(html_src)

    assert len(parsed.ids) == len(set(parsed.ids)), "IDs duplicados encontrados"
    id_set = set(parsed.ids)
    orphans = [target for target in parsed.label_fors if target not in id_set]
    assert not orphans, f"Labels órfãos encontrados: {orphans}"

    for pid in (
        "panel-medicamentos",
        "panel-farmacia-popular",
        "panel-falta-sus",
        "panel-cesta-medicamentos",
    ):
        classes = parsed.panel_classes[pid]
        assert "split-grid" in classes, f"{pid} sem .split-grid"
        assert "result-sheet" in classes, f"{pid} sem .result-sheet"
        assert "preset-row" in classes, f"{pid} sem .preset-row"

    # Divulgação progressiva em farmacia-popular e falta-sus
    assert "pfpb-indicacao=dignidade_menstrual" in parsed.panel_show_when["panel-farmacia-popular"]
    assert (
        "pfpb-indicacao=incontinencia_fraldas" in parsed.panel_show_when["panel-farmacia-popular"]
    )
    assert (
        "pfpb-indicacao!=dignidade_menstrual&&pfpb-terceiro:checked"
        in parsed.panel_show_when["panel-farmacia-popular"]
    )
    assert (
        "sus-componente=ceaf_especializado||sus-pcdt-slug!="
        in parsed.panel_show_when["panel-falta-sus"]
    )
    assert "sus-falta:checked" in parsed.panel_show_when["panel-falta-sus"]

    # Localizador secundário isolado de compartilhamento
    assert parsed.elements_by_id["pfpb-locator-details"].get("data-report-ignore") == "true"

    # Preservação de campos obrigatórios e atributos de acessibilidade
    assert parsed.elements_by_id["sus-pcdt-slug"].get("data-no-persist") == "true"
    assert parsed.elements_by_id["sus-medicamento"].get("name") == "medicamento_ou_tecnologia"
    assert parsed.elements_by_id["med-consulta"].get("data-no-persist") == "true"
    assert parsed.elements_by_id["cmed-consulta"].get("data-no-persist") == "true"
    assert parsed.elements_by_id["cesta-item-consulta"].get("role") == "combobox"
    assert parsed.elements_by_id["cesta-item-consulta"].get("aria-controls") == (
        "cesta-autocomplete-list"
    )
    assert parsed.elements_by_id["cesta-item-consulta"].get("data-no-persist") == "true"
    assert parsed.elements_by_id["cesta-autocomplete-list"].get("role") == "listbox"
    assert "Exemplo: Hipertensão + Diabetes" in html_src
    assert "Conferir se paguei acima do teto" in html_src
    assert "Não achei na lista / informar teto CMED manualmente" in html_src
    assert "Onde retirar perto de mim" in html_src


def test_wbs93_round1_blocking_and_major_dom_regressions() -> None:
    import json
    import tomllib
    from collections import Counter

    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root / "web" / "styles.css").read_text(encoding="utf-8")
    report_js = (root / "web" / "js" / "report.js").read_text(encoding="utf-8")

    # BLOCKING 1: lead normativo de Farmácia Popular
    assert "365 dias fraldas" not in html_src
    assert (
        "180 dias medicamentos em geral, fraldas geriátricas e autorização Dignidade Menstrual"
        " / 365 dias anticoncepcionais"
    ) in html_src

    # BLOCKING 2: contagens do <select id="pfpb-indicacao"> conferidas contra TOML
    with (root / "src" / "saude_br" / "data" / "farmacia_popular_elenco.toml").open("rb") as fh:
        toml_data = tomllib.load(fh)
    counts = Counter(item["indicacao"] for item in toml_data["itens"])
    assert sum(counts.values()) == 41

    sel_match = re.search(r'<select[^>]*id="pfpb-indicacao"[^>]*>(.*?)</select>', html_src, re.S)
    assert sel_match is not None
    options = re.findall(r'<option\s+value="([^"]+)"[^>]*>(.*?)</option>', sel_match.group(1))
    assert len(options) == len(counts)
    for opt_val, opt_label in options:
        if opt_val == "dignidade_menstrual":
            continue
        expected_n = counts[opt_val]
        expected_suffix = "(1 item)" if expected_n == 1 else f"({expected_n} itens)"
        assert expected_suffix in opt_label, (
            f"{opt_val}: esperado {expected_suffix} em {opt_label!r}"
        )

    # BLOCKING 3: presets não-CEAF em #panel-falta-sus resetam campos CEAF explicitamente
    falta_block = html_src.split('id="panel-falta-sus"')[1].split("</section>")[0]
    for raw_preset in re.findall(r"data-preset='([^']+)'", falta_block):
        preset = json.loads(raw_preset)
        if preset.get("sus-componente") != "ceaf_especializado":
            assert preset.get("sus-grupo-ceaf") == "nao_informado"
            assert preset.get("sus-lme") is False
            assert preset.get("sus-dias-lme") == "0"
            assert preset.get("sus-pcdt-tipo") == "abertura"

    # MAJOR 8: divulgação progressiva para dignidade_menstrual
    pfpb_block = html_src.split('id="panel-farmacia-popular"')[1].split("</section>")[0]
    assert pfpb_block.count('data-show-when="pfpb-indicacao!=dignidade_menstrual"') >= 4

    # MAJOR 12: .no-print em .split-grid-form dos 4 painéis + #form-cmed-audit
    for pid in (
        "panel-medicamentos",
        "panel-farmacia-popular",
        "panel-falta-sus",
        "panel-cesta-medicamentos",
    ):
        block = html_src.split(f'id="{pid}"')[1].split("</section>")[0]
        assert 'class="split-grid-form no-print"' in block, pid
    assert re.search(r'<form[^>]*id="form-cmed-audit"[^>]*class="no-print"', html_src) is not None
    assert (
        re.search(
            r'<details[^>]*id="cmed-manual-details"[^>]*class="[^"]*no-print',
            html_src,
        )
        is not None
    )

    # MINOR / A11y: texto, role="status", overlay listbox, foco inset, alvos mobile
    assert "lista ao lado" not in html_src
    summary_tag = re.search(r'<p[^>]*id="cmed-selected-summary"[^>]*>', html_src)
    assert summary_tag is not None
    assert 'role="status"' in summary_tag.group(0)
    assert 'aria-live="polite"' in summary_tag.group(0)
    assert 'class="cesta-ac-anchor"' in html_src
    assert 'aria-describedby", "report-toolbar-status"' in report_js

    ac_list_css = styles_css.split(".cesta-ac-list {")[1].split("}")[0]
    assert "position: absolute;" in ac_list_css
    assert "z-index: 20;" in ac_list_css
    item_row_css = styles_css.split(".cesta-item-row {")[1].split("}")[0]
    assert "color: var(--ink-primary);" in item_row_css
    stepper_focus_css = styles_css.split(".cesta-stepper-btn:focus-visible:not(:disabled) {")[
        1
    ].split("}")[0]
    assert "box-shadow: inset var(--focus-ring);" in stepper_focus_css
    mobile_css = styles_css.split("@media (max-width: 959px) {")[1].split("body.is-tool-mode")[0]
    assert "min-height: 40px;" in mobile_css
    assert "min-height: 36px;" in mobile_css


def test_wbs94_ans_integration_split_dom_and_privacy() -> None:
    from html.parser import HTMLParser

    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    app_js = (root / "web" / "js" / "app.js").read_text(encoding="utf-8")
    shell_js = (root / "web" / "js" / "shell.js").read_text(encoding="utf-8")

    ans_slugs = (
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
    )

    assert 'type="date"' not in html_src.lower()
    for fname, src in (("app.js", app_js), ("shell.js", shell_js)):
        assert "localStorage" not in src, fname
        assert "sessionStorage" not in src, fname
    for spec in MODULE_SPECS:
        assert "Zero-PII" not in spec.title
        assert "Zero-PII" not in spec.description

    for removed in (
        "panel-manutencao-rescisao-ans",
        "panel-dependentes-urgencia-ans",
        "panel-reembolso-rede-ans",
    ):
        assert f'id="{removed}"' not in html_src, removed

    class _AnsParser(HTMLParser):
        def __init__(self) -> None:
            super().__init__()
            self.active_panel: str | None = None
            self.panel_classes: dict[str, set[str]] = {}
            self.elements_by_id: dict[str, dict[str, str]] = {}
            self.ids: list[str] = []
            self.label_fors: list[str] = []
            self.forms_by_panel: dict[str, list[str]] = {}

        def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
            amap = {k: (v or "") for k, v in attrs}
            el_id = amap.get("id", "")
            if el_id:
                self.ids.append(el_id)
                self.elements_by_id[el_id] = amap
            if tag == "label" and amap.get("for"):
                self.label_fors.append(amap["for"])
            if tag == "section" and el_id in {f"panel-{s}" for s in ans_slugs}:
                self.active_panel = el_id
                self.panel_classes[el_id] = set()
                self.forms_by_panel[el_id] = []
            if self.active_panel is not None:
                for cls in amap.get("class", "").split():
                    self.panel_classes[self.active_panel].add(cls)
                if tag == "form" and el_id:
                    self.forms_by_panel[self.active_panel].append(el_id)

        def handle_endtag(self, tag: str) -> None:
            if tag == "section" and self.active_panel is not None:
                self.active_panel = None

    parsed = _AnsParser()
    parsed.feed(html_src)

    assert len(parsed.ids) == len(set(parsed.ids)), "IDs duplicados encontrados"
    id_set = set(parsed.ids)
    orphans = [t for t in parsed.label_fors if t not in id_set]
    assert not orphans, f"Labels órfãos encontrados: {orphans}"

    for slug in ans_slugs:
        pid = f"panel-{slug}"
        assert pid in parsed.panel_classes, f"Painel ausente: {pid}"
        assert "split-grid" in parsed.panel_classes[pid], pid
        assert "result-sheet" in parsed.panel_classes[pid], pid
        assert "preset-row" in parsed.panel_classes[pid], pid
        block = html_src.split(f'id="{pid}"')[1].split("</section>")[0]
        assert 'class="split-grid-form no-print"' in block, pid

    # plano-saude: 10 faixas estruturadas + details de colar lista + modo unificado
    assert "ans-plano-mode" in parsed.elements_by_id
    for idx in range(1, 11):
        assert f"ans-band-{idx}" in parsed.elements_by_id
    assert parsed.elements_by_id["ans-faixas-valores"].get("data-report-ignore") == "true"

    # prazos-rol-ans: Rol sob demanda (sem fetch no boot/openTool) + privacidade
    manifest_block = app_js.split("const MODULE_MANIFESTS =")[1].split("});")[0]
    assert '"prazos-rol-ans"' not in manifest_block
    assert parsed.elements_by_id["ans-rol-details"].get("data-report-ignore") == "true"
    assert parsed.elements_by_id["ans-prazos-tuss"].get("data-no-persist") == "true"
    assert parsed.elements_by_id["ans-rol-consulta"].get("data-no-persist") == "true"

    # Privacidade clínica: flags de internação / doença grave nunca persistidas nem compartilhadas
    for clinical_id in ("ans-inad-internado", "ans-descred-internado"):
        assert parsed.elements_by_id[clinical_id].get("data-no-persist") == "true", clinical_id
    session_links = app_js.split("const SESSION_FIELD_LINKS =")[1].split("});")[0]
    assert "ans-inad-internado" not in session_links
    assert "ans-descred-internado" not in session_links
    assert "ans-faixas-idade" not in session_links

    # Urgência com destaque SAMU 192 e atalho para carências/portabilidade
    urg_block = html_src.split('id="panel-urgencia-carencia-ans"')[1].split("</section>")[0]
    assert "SAMU 192" in urg_block
    assert "carencias-portabilidade-ans" in urg_block

    # 32 rotas registradas em catalog.js e footer directory
    catalog_js = (root / "web" / "js" / "catalog.js").read_text(encoding="utf-8")
    for slug in ans_slugs:
        assert f'slug: "{slug}"' in catalog_js, slug
    assert "Mapa das 32 ferramentas" in html_src
    assert "Medicamentos &amp; Farmácia (8)" in html_src
    assert "Rede SUS &amp; Prevenção (7)" in html_src
    assert "Planos ANS: Cobertura &amp; Preços (6)" in html_src
    assert "Planos ANS: Contrato &amp; Emergências (6)" in html_src
    assert "Direitos do Paciente &amp; Ouvidoria (5)" in html_src
    assert "Todas (32)" in html_src


def test_wbs95_paciente_split_requerimentos_filas_dom() -> None:
    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    catalog_js = (root / "web" / "js" / "catalog.js").read_text(encoding="utf-8")
    styles_css = (root / "web" / "styles.css").read_text(encoding="utf-8")

    new_slugs = (
        "oncologia-prazos",
        "direito-acompanhante",
        "acesso-prontuario",
        "calendario-lme",
        "gestante-neonatal",
        "saude-mental-raps",
    )
    for removed in (
        "panel-direitos-paciente",
        "panel-prontuario-lme",
        "panel-gestante-raps",
    ):
        assert f'id="{removed}"' not in html_src, removed

    for slug in (*new_slugs, "requerimentos", "filas-regulacao"):
        pid = f"panel-{slug}"
        block = html_src.split(f'id="{pid}"')[1].split("</section>")[0]
        assert 'class="split-grid"' in block, pid
        assert 'class="split-grid-form no-print"' in block, pid
        assert 'class="result-sheet"' in block, pid
        assert 'class="preset-row"' in block, pid
    for slug in new_slugs:
        assert f'slug: "{slug}"' in catalog_js, slug

    # Requerimentos: optgroups agrupados por órgão e regras de impressão preservadas
    req_block = html_src.split('id="panel-requerimentos"')[1].split("</section>")[0]
    for grp in ("Plano de Saúde (ANS)", "SUS", "Prontuário"):
        assert f'<optgroup label="{grp}">' in req_block, grp
    assert "#panel-requerimentos .card-subtle:has(#result-requerimentos[hidden])" not in styles_css
    assert "syncCardPrintState" in (root / "web" / "js" / "app.js").read_text(encoding="utf-8")
    assert 'class="no-print" data-result-target="result-requerimentos"' in req_block
    assert 'type="date"' not in html_src.lower()


def test_wbs97_hub_5_categories_and_6_pain_triage_shortcuts() -> None:
    import shutil
    import subprocess
    from collections import Counter

    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root / "web" / "styles.css").read_text(encoding="utf-8")

    expected_categories = [
        ("medicamentos-farmacia", "Medicamentos & Farmácia", 8),
        ("sus-prevencao", "Rede SUS & Prevenção", 7),
        ("ans-cobertura-precos", "Planos ANS: Cobertura & Preços", 6),
        ("ans-contrato-emergencias", "Planos ANS: Contrato & Emergências", 6),
        ("direitos-paciente-ouvidoria", "Direitos do Paciente & Ouvidoria", 5),
    ]
    expected_triage_titles = [
        "Quero saber se o remédio é grátis ou se está caro demais",
        "Faltou remédio, exame ou cirurgia no SUS",
        "Meu plano negou, atrasou ou aumentou demais",
        "Estou grávida, tive bebê ou adotei",
        "Preciso de apoio emocional / CAPS / emergência",
        "Preciso de uma carta pronta ou cópia de prontuário",
    ]

    # 1. MODULE_SPECS distribuído em 5 categorias balanceadas (8/7/6/6/5)
    assert len(MODULE_SPECS) == 32
    spec_counts = Counter(spec.category for spec in MODULE_SPECS)
    assert spec_counts == {label: count for _cid, label, count in expected_categories}
    for spec in MODULE_SPECS:
        assert "Zero-PII" not in spec.title
        assert "Zero-PII" not in spec.description

    # 2. Zero categorias legadas / data-triage-category / Zero-PII / <input type="date">
    assert "medicamentos-acesso" not in html_src
    assert "planos-direitos" not in html_src
    assert "data-triage-category" not in html_src
    assert 'type="date"' not in html_src.lower()
    assert "Zero-PII" not in html_src
    assert '<div id="active-report-toolbar" class="no-print" hidden></div>' in html_src
    assert "Exibindo 32 de 32 ferramentas" in html_src

    # 3. 6 chips (Todas + 5 categorias), 5 hub-groups (32 cards), 5 grupos no rodapé
    chip_cats = re.findall(
        r'<button[^>]*class="hub-filter-chip[^"]*"[^>]*data-filter-category="([^"]+)"',
        html_src,
    )
    assert chip_cats == ["all", *[cid for cid, _lbl, _cnt in expected_categories]]

    hub_groups = re.findall(r'<div class="hub-group" data-category="([^"]+)">', html_src)
    assert hub_groups == [cid for cid, _lbl, _cnt in expected_categories]

    hub_cards = re.findall(
        r'<a class="hub-card" href="\./[^/]+/" data-tool="([^"]+)" data-category="([^"]+)">',
        html_src,
    )
    assert len(hub_cards) == 32
    assert {slug for slug, _cat in hub_cards} == {spec.slug for spec in MODULE_SPECS}
    card_counts = Counter(cat for _slug, cat in hub_cards)
    assert card_counts == {cid: cnt for cid, _lbl, cnt in expected_categories}

    footer_html = html_src.split('aria-label="Mapa das 32 ferramentas"')[1].split("</nav>")[0]
    footer_headings = re.findall(r"<h3>(.*?)</h3>", footer_html)
    assert footer_headings == [
        f"{lbl.replace('&', '&amp;')} ({cnt})" for _cid, lbl, cnt in expected_categories
    ]
    footer_slugs = re.findall(r'data-tool="([^"]+)"', footer_html)
    assert len(footer_slugs) == 32
    assert set(footer_slugs) == {spec.slug for spec in MODULE_SPECS}

    # 4. 6 atalhos de triagem orientada à dor em #hub-triage sincronizados com catalog.js
    import html as html_lib

    triage_html = html_src.split('id="hub-triage"')[1].split("</details>")[0]
    triage_blocks = re.findall(
        r'<button type="button" class="triage-btn" data-triage-group="([^"]+)"'
        r' aria-pressed="false">(.*?)</button>',
        triage_html,
        re.S,
    )
    assert len(triage_blocks) == 6
    parsed_triage: list[tuple[str, str, str, list[str]]] = []
    for gid, inner in triage_blocks:
        t_m = re.search(r'<span class="triage-btn-title">(.*?)</span>', inner, re.S)
        s_m = re.search(r'<span class="triage-sub">(.*?)</span>', inner, re.S)
        assert t_m is not None and s_m is not None
        tags = [
            html_lib.unescape(x)
            for x in re.findall(r'<span class="triage-tag">(.*?)</span>', inner)
        ]
        parsed_triage.append(
            (gid, html_lib.unescape(t_m.group(1)), html_lib.unescape(s_m.group(1)), tags)
        )
    assert [t[1] for t in parsed_triage] == expected_triage_titles
    assert "CVV 188" in triage_html
    assert "SAMU 192" in triage_html

    # Toggle dinâmico, chevron, barra de filtro ativo, role="status" e copy Round-2
    assert 'role="status" aria-live="polite" aria-atomic="true"' in html_src
    assert 'class="triage-chevron"' in triage_html
    assert 'class="triage-more-closed">Abrir atalhos guiados</span>' in triage_html
    assert 'class="triage-more-open">Ocultar atalhos guiados</span>' in triage_html
    assert 'id="hub-active-filter"' in html_src
    assert 'id="btn-hub-clear-filter"' in html_src
    assert "Nenhuma ferramenta encontrada para os filtros selecionados." in html_src
    assert "Abra a triagem por situação abaixo ou pesquise por assunto" in html_src
    assert "6 modelos · Campos neutros" in html_src
    assert "estimando custo exato (R$)" in html_src

    # CSS: foco sem clipping em .triage-disclosure, hover, toggle, badge não-cromático e tags
    disc_css = styles_css.split(".triage-disclosure {")[1].split("}")[0]
    assert "overflow: hidden" not in disc_css
    assert ".triage-head:hover" in styles_css
    assert ".triage-disclosure[open] .triage-chevron" in styles_css
    assert ".triage-disclosure[open] .triage-more-open" in styles_css
    assert "box-shadow: 0 0 0 1px var(--accent);" in styles_css
    assert 'content: "✓ Ativo";' in styles_css
    tag_css = styles_css.split(".triage-tag {")[1].split("}")[0]
    assert "font-size: 0.78rem;" in tag_css
    active_bar_css = styles_css.split(".hub-active-filter {")[1].split("}")[0]
    assert "scroll-margin-top: 3.75rem;" in active_bar_css
    assert "grid-template-columns: repeat(3, minmax(0, 1fr));" in styles_css
    search_count_css = styles_css.split(".hub-search-count.eco-section-status {")[1].split("}")[0]
    assert "white-space: nowrap" not in search_count_css
    assert "white-space: normal;" in search_count_css
    assert ".triage-btn.is-active:focus-visible" in styles_css

    # llms.txt agrupado nas 5 categorias e llms-full.txt "Versão:"
    llms_src = (root / "web" / "llms.txt").read_text(encoding="utf-8")
    llms_full_src = (root / "web" / "llms-full.txt").read_text(encoding="utf-8")
    for _cid, lbl, cnt in expected_categories:
        assert f"### {lbl} ({cnt})" in llms_src
    assert "estimativa de custo exato (R$)" in llms_src
    assert "campos neutros" in llms_src
    assert "- Versão: `0.10.0`" in llms_full_src
    assert "Versão alvo:" not in llms_full_src

    # 5. Paridade direta (incl. subtitle e tags) com web/js/catalog.js via Node
    if shutil.which("node") is not None:
        proc = subprocess.run(
            [
                "node",
                "-e",
                (
                    'import("./web/js/catalog.js").then(m => '
                    "console.log(JSON.stringify({"
                    "cats: m.TOOL_CATEGORIES.map(c => "
                    "[c.id, c.label, m.TOOLS_CATALOG.filter(t => t.categoryId === c.id).length]),"
                    "triage: m.TRIAGE_OPTIONS.map(o => "
                    "({id: o.id, title: o.title, subtitle: o.subtitle, "
                    "tags: o.tags, tools: o.tools})),"
                    "byTool: Object.fromEntries(m.TOOLS_CATALOG.map(t => [t.slug, t.triageGroups]))"
                    "})));"
                ),
            ],
            cwd=root,
            capture_output=True,
            text=True,
            check=True,
        )
        cat_data: dict[str, Any] = json.loads(proc.stdout)
        assert [tuple(c) for c in cat_data["cats"]] == expected_categories
        assert len(cat_data["triage"]) == 6
        assert [t["id"] for t in cat_data["triage"]] == [t[0] for t in parsed_triage]
        assert [t["title"] for t in cat_data["triage"]] == [t[1] for t in parsed_triage]
        assert [t["subtitle"] for t in cat_data["triage"]] == [t[2] for t in parsed_triage]
        assert [t["tags"] for t in cat_data["triage"]] == [t[3] for t in parsed_triage]
        for opt in cat_data["triage"]:
            matched = sorted(slug for slug, grps in cat_data["byTool"].items() if opt["id"] in grps)
            assert matched == sorted(opt["tools"]), opt["id"]


def test_v091_ux_layout_mobile_invariants() -> None:
    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    styles_css = (root / "web" / "styles.css").read_text(encoding="utf-8")
    app_js = (root / "web" / "js" / "app.js").read_text(encoding="utf-8")

    # 1. Telefones discáveis na barra de emergência
    for tel_link in (
        '<a href="tel:192">SAMU 192</a>',
        '<a href="tel:193">Bombeiros 193</a>',
        '<a href="tel:188">CVV 188</a>',
        '<a href="tel:136">Disque Saúde 136</a>',
        '<a href="tel:08007019656">ANS 0800 701 9656</a>',
    ):
        assert tel_link in html_src, tel_link

    # 2. Cesta: ICMS modal em pt-BR no título e linha 2 alinhada na base
    assert 'el("p", { class: "result-title" }, formatPctPtBr(res.resumo))' in app_js
    assert ".form-grid.cesta-form-grid > .field:not(.cesta-ac-wrap)" in styles_css

    # 3. Hub: CVV 188 sem quebra e grade de 3 colunas entre 821px e 1095px
    crisis_css = styles_css.split(".hub-crisis-note a {")[1].split("}")[0]
    assert "white-space: nowrap;" in crisis_css
    assert "@media (min-width: 821px) and (max-width: 1095px)" in styles_css
    assert "@media (max-width: 820px)" in styles_css

    # 4. Alvos de toque >= 36px até 959px e chips 2x2 em 480px
    tablet_css = styles_css.split("@media (max-width: 959px) {")[1].split(
        "@media (min-width: 821px)"
    )[0]
    assert ".result-actions-inline a," in tablet_css
    assert ".field-check {" in tablet_css
    assert ".emergency-channels a {" in tablet_css
    narrow_css = styles_css.split("@media (max-width: 480px) {")[1].split("}")[0]
    assert ".preset-row-label" in styles_css.split("@media (max-width: 480px) {")[1]
    assert "flex: 0 0 100%;" in styles_css.split("@media (max-width: 480px) {")[1]
    assert narrow_css is not None

    # 5. Regra morta removida
    assert "#panel-requerimentos .card-subtle:has(#result-requerimentos[hidden])" not in styles_css


def test_contextual_sister_portal_crosslinks() -> None:
    root = Path(__file__).resolve().parent.parent
    html_src = (root / "web" / "index.html").read_text(encoding="utf-8")
    for url in (
        "https://vstiago.github.io/mei-br/importacao-produtos/",
        "https://vstiago.github.io/mei-br/rescisao-equipe-mei-me/",
        "https://vstiago.github.io/mei-br/conflitos-mei/",
        "https://vstiago.github.io/direitos-br/rescisao/",
        "https://vstiago.github.io/direitos-br/bolsa-familia/",
        "https://vstiago.github.io/direitos-br/onibus-antt/",
        "https://vstiago.github.io/estudante-br/creche-transporte/",
    ):
        assert f'href="{url}"' in html_src, f"Cross-link contextual ausente: {url}"
    assert not re.search(r'href="https://vstiago\.github\.io/[^"]*"[^>]*target="_blank"', html_src)


def test_root_og_image_showcase_and_web_asset(tmp_path: Path) -> None:
    import importlib

    from scripts.build_web_pages import write_root_og_image

    root = Path(__file__).resolve().parent.parent
    committed = root / "web" / "og-image.png"
    assert committed.is_file()
    assert inspect_png_dimensions(committed) == (OG_WIDTH, OG_HEIGHT)

    generated = write_root_og_image(tmp_path)
    assert generated == tmp_path / "og-image.png"
    assert inspect_png_dimensions(generated) == (OG_WIDTH, OG_HEIGHT)

    image_mod = importlib.import_module("PIL.Image")
    with image_mod.open(generated) as raw_img:
        rgb = raw_img.convert("RGB")
        # Verifica cobertura visual real nas duas colunas (evita card vazio)
        left_mid = rgb.crop((74, 180, 600, 500))
        right_pillars = rgb.crop((640, 140, 1140, 500))
        for label, region in (("left_mid", left_mid), ("right_pillars", right_pillars)):
            get_pixels = getattr(region, "get_flattened_data", region.getdata)
            pixels = list(get_pixels())
            non_white = sum(1 for r, g, b in pixels if (r, g, b) != (255, 255, 255))
            ratio = non_white / len(pixels)
            assert ratio > 0.25, f"Região {label} do og-image.png muito vazia ({ratio:.2%})"
