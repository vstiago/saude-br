"""Constrói páginas estáticas SEO por módulo, cards OG carmim, sitemap e auditoria Zero-CDN."""

from __future__ import annotations

import argparse
import html as html_lib
import json
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Final

from ecobr_kit.audit import WebAuditConfig, audit_web_dir
from ecobr_kit.og_cards import (
    OG_HEIGHT,
    OG_WIDTH,
    OgCardSpec,
    generate_og_cards,
    inspect_png_dimensions,
)
from ecobr_kit.web_builder import (
    NotFoundLink,
    NotFoundPageConfig,
    SitemapEntry,
    check_balanced_tags,
    render_404_html,
    rewrite_relative_asset_urls,
    set_element_hidden,
)
from ecobr_kit.web_builder import (
    render_sitemap_xml as kit_render_sitemap_xml,
)

ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = ROOT / "web"
BASE_URL: Final[str] = "https://vstiago.github.io/saude-br"
SITEMAP_LASTMOD: Final[str] = "2026-12-22"
ACCENT_HEX: Final[str] = "#b4233d"
ACCENT_SOFT_HEX: Final[str] = "#fdecef"
ACCENT_INK_HEX: Final[str] = "#6e1022"


@dataclass(frozen=True, slots=True)
class ModulePageSpec:
    slug: str
    title: str
    short_title: str
    category: str
    description: str
    pills: tuple[str, ...]


MODULE_SPECS: Final[tuple[ModulePageSpec, ...]] = (
    ModulePageSpec(
        slug="medicamentos",
        title="Medicamentos em 1 busca e Teto CMED — saude-br",
        short_title="Medicamentos & CMED",
        category="Medicamentos & Farmácia",
        description=(
            "Consulte princípio ativo, genéricos, teto legal PMC/PMVG por UF/ICMS, "
            "componente RENAME e gratuidade na Farmácia Popular — 100% offline."
        ),
        pills=("ANVISA", "Teto PMC/PMVG", "RENAME"),
    ),
    ModulePageSpec(
        slug="unidades-sus",
        title="Unidades SUS (CNES offline: UBS, UPA, CAPS, CEO) — saude-br",
        short_title="Unidades SUS (CNES)",
        category="Rede SUS & Prevenção",
        description=(
            "Localize UBS, UPA 24h, CAPS, CEO (Odontologia tipo 40) e Farmácia SUS por UF, "
            "município ou aproximação 0,01° preservando sua privacidade."
        ),
        pills=("UBS & UPA 24h", "CAPS & CEO", "100% local"),
    ),
    ModulePageSpec(
        slug="farmacia-popular",
        title="Farmácia Popular (41 itens gratuitos) — saude-br",
        short_title="Farmácia Popular",
        category="Medicamentos & Farmácia",
        description=(
            "Verifique elegibilidade aos 41 itens gratuitos, Dignidade Menstrual, validade de "
            "receita (180/365 dias) e retirada por procuração."
        ),
        pills=("41 itens gratuitos", "Receita 180/365d", "Dignidade Menstrual"),
    ),
    ModulePageSpec(
        slug="falta-sus",
        title="RENAME e Falta de Medicamento no SUS — saude-br",
        short_title="RENAME & Falta SUS",
        category="Medicamentos & Farmácia",
        description=(
            "Roteamento entre Atenção Básica, Estratégico e Alto Custo (LME), Lei da Oncologia "
            "(30/60 dias), OuvSUS 136 e Súmulas Vinculantes 60 e 61 do STF."
        ),
        pills=("CBAF / CEAF", "Oncologia 30/60d", "OuvSUS 136"),
    ),
    ModulePageSpec(
        slug="validador-receitas",
        title="Validador Administrativo de Receitas e Controlados — saude-br",
        short_title="Validador de Receitas",
        category="Medicamentos & Farmácia",
        description=(
            "Confere validade, retenção de via, assinatura digital ICP-Brasil e validade nacional "
            "(RDC 471/2021, Portaria 344/98, RDC 58/2007, Lei 14.063/2020 e PFPB) de receitas."
        ),
        pills=("Portaria 344/98", "RDC 471 / 58", "ICP-Brasil"),
    ),
    ModulePageSpec(
        slug="cesta-medicamentos",
        title="Planejador de Cesta de Medicamentos (SUS / PFPB / Genéricos) — saude-br",
        short_title="Cesta de Medicamentos",
        category="Medicamentos & Farmácia",
        description=(
            "Compare até 25 medicamentos por UF em memória local, com projeção de custo em "
            "centavos e roteiro entre Farmácia Popular, SUS e genéricos registrados."
        ),
        pills=("Até 25 itens", "SUS & PFPB", "Somente em memória"),
    ),
    ModulePageSpec(
        slug="importacao-pf",
        title="Importação Excepcional PF (ANVISA e Receita Federal) — saude-br",
        short_title="Importação Excepcional PF",
        category="Medicamentos & Farmácia",
        description=(
            "Confira checklist regulatório e aduaneiro para medicamento sem registro (RDC 81), "
            "controlado (Portaria 344), derivado de Cannabis (RDC 660), PJ (RDC 488) e bagagem."
        ),
        pills=("RDC 81 / 488 / 660", "Remessa vs Bagagem", "Fala.BR"),
    ),
    ModulePageSpec(
        slug="plano-saude",
        title="Reajuste e Faixa Etária em Planos de Saúde (ANS) — saude-br",
        short_title="Reajuste ANS",
        category="Planos ANS: Cobertura & Preços",
        description=(
            "Confira teto anual individual/familiar ANS (5,11% 2026-2027), regras para planos "
            "coletivos e faixas etárias (RN 563 e vedação 60+)."
        ),
        pills=("Teto 5,11%", "RN 563", "Vedação 60+"),
    ),
    ModulePageSpec(
        slug="prazos-rol-ans",
        title="Prazos (RN 566/623), Extra-Rol e Rol ANS (TUSS) — saude-br",
        short_title="Prazos & Rol ANS",
        category="Planos ANS: Cobertura & Preços",
        description=(
            "Avalie prazos máximos de atendimento (RN 566/623), critérios extra-rol (ADI 7.265) "
            "e consulte procedimentos e Diretrizes de Utilização (DUT) no Rol ANS/TUSS."
        ),
        pills=("RN 566 / 623", "ADI 7.265", "Rol TUSS / DUT"),
    ),
    ModulePageSpec(
        slug="carencias-portabilidade-ans",
        title="Carências (Lei 9.656/98) e Portabilidade ANS — saude-br",
        short_title="Carências & Portabilidade",
        category="Planos ANS: Cobertura & Preços",
        description=(
            "Confira prazos máximos de carência (24h, 180d, 300d e CPT 24 meses) e elegibilidade "
            "à portabilidade sem nova carência (RN 438 / RN 585)."
        ),
        pills=("Lei 9.656/98", "RN 438 / 585", "CPT 24 meses"),
    ),
    ModulePageSpec(
        slug="manutencao-demitido-aposentado-ans",
        title="Manutenção do Plano — Demitidos e Aposentados (Arts. 30-31) — saude-br",
        short_title="Demitidos & Aposentados ANS",
        category="Planos ANS: Contrato & Emergências",
        description=(
            "Calcule o prazo de permanência e a janela de 30 dias para manutenção do plano "
            "empresarial por demitidos sem justa causa ou aposentados (Lei 9.656/98 e RN 488)."
        ),
        pills=("Arts. 30-31", "RN 488/2022", "Prazo 30 dias"),
    ),
    ModulePageSpec(
        slug="inadimplencia-rescisao-ans",
        title="Inadimplência e Rescisão Unilateral ANS (RN 593 / Tema 1.082) — saude-br",
        short_title="Inadimplência & Rescisão ANS",
        category="Planos ANS: Contrato & Emergências",
        description=(
            "Audite rescisão por inadimplência (mais de 60 dias em 12 meses), notificação prévia "
            "até o 50º dia (RN 593) e vedação durante internação ou doença grave (STJ Tema 1.082)."
        ),
        pills=("RN 593/2023", "STJ Tema 1.082", "Até 50º dia"),
    ),
    ModulePageSpec(
        slug="cancelamento-plano-ans",
        title="Cancelamento Imediato de Plano de Saúde (RN 561) — saude-br",
        short_title="Cancelamento ANS",
        category="Planos ANS: Contrato & Emergências",
        description=(
            "Confira as regras de cancelamento imediato a pedido (RN 561/2022), vedação à "
            "exigência de quitação prévia e prazo de 10 dias úteis para comprovante definitivo."
        ),
        pills=("RN 561/2022", "Efeito imediato", "Sem quitação prévia"),
    ),
    ModulePageSpec(
        slug="inclusao-dependente-ans",
        title="Inclusão de Recém-Nascido e Filho Adotivo (30 dias) — saude-br",
        short_title="RN & Filho Adotivo ANS",
        category="Planos ANS: Contrato & Emergências",
        description=(
            "Calcule a data-limite de 30 dias para inclusão de recém-nascido ou filho adotivo "
            "menor de 12 anos aproveitando carências do titular (Lei 9.656/98, art. 12, III e VII)."
        ),
        pills=("30 dias", "Recém-nascido", "Adoção < 12 anos"),
    ),
    ModulePageSpec(
        slug="urgencia-carencia-ans",
        title="Urgência e Emergência em Carência ou CPT (CONSU 13) — saude-br",
        short_title="Urgência em Carência ANS",
        category="Planos ANS: Contrato & Emergências",
        description=(
            "Confira o teto de 24h para urgência e emergência (Súmula 597 STJ), limite "
            "ambulatorial de 12h e remoção segura ao SUS na carência ou CPT (CONSU 13 e art. 35-C)."
        ),
        pills=("24h urgência", "CONSU 13", "Súmula 597 STJ"),
    ),
    ModulePageSpec(
        slug="reembolso-ans",
        title="Reembolso de Plano de Saúde (30 dias / Integral ou US) — saude-br",
        short_title="Reembolso ANS",
        category="Planos ANS: Cobertura & Preços",
        description=(
            "Calcule reembolso integral (indisponibilidade RN 566 ou urgência sem rede) ou pela "
            "tabela contratual em US e confira o prazo legal de 30 dias corridos."
        ),
        pills=("30 dias corridos", "Integral / RN 566", "Tabela US"),
    ),
    ModulePageSpec(
        slug="coparticipacao-ans",
        title="Coparticipação e Franquia ANS (CONSU nº 8/1998) — saude-br",
        short_title="Coparticipação ANS",
        category="Planos ANS: Cobertura & Preços",
        description=(
            "Audite o percentual efetivo de coparticipação ou franquia, verifique a exigência de "
            "teto contratual claro e a vedação a percentual em internações (CONSU nº 8/1998)."
        ),
        pills=("CONSU nº 8", "Teto claro", "Internação"),
    ),
    ModulePageSpec(
        slug="descredenciamento-hospitalar-ans",
        title="Descredenciamento Hospitalar ANS (Art. 17 / RN 585) — saude-br",
        short_title="Descredenciamento ANS",
        category="Planos ANS: Contrato & Emergências",
        description=(
            "Verifique aviso prévio de 30 dias, hospital substituto equivalente, manutenção "
            "de internação até alta médica e portabilidade especial de 180 dias (RN 585)."
        ),
        pills=("Art. 17", "RN 585/2023", "Portabilidade 180d"),
    ),
    ModulePageSpec(
        slug="operadoras-ans",
        title="Consulta de Operadoras ANS (CADOP, IDSS, IGR e NIP) — saude-br",
        short_title="Operadoras ANS",
        category="Planos ANS: Cobertura & Preços",
        description=(
            "Pesquise offline operadoras reguladas pela ANS por nome, registro ANS, UF e "
            "situação cadastral, exibindo IDSS, IGR e resolutividade NIP em competências distintas."
        ),
        pills=("CADOP / IDSS", "IGR / 100 mil", "NIP separada"),
    ),
    ModulePageSpec(
        slug="vacinas",
        title="Calendário Nacional de Vacinação PNI/MS 2026 — saude-br",
        short_title="Vacinas PNI 2026",
        category="Rede SUS & Prevenção",
        description=(
            "Consulte as vacinas oficiais do PNI 2026 por grupo (criança, adolescente, adulto, "
            "idoso, gestante e povos indígenas) e exporte lembrete .ics anônimo."
        ),
        pills=("PNI 2026", "6 grupos", "Exporta .ics"),
    ),
    ModulePageSpec(
        slug="tfd-sus",
        title="TFD — Tratamento Fora de Domicílio no SUS (>= 50 km) — saude-br",
        short_title="TFD no SUS",
        category="Rede SUS & Prevenção",
        description=(
            "Verifique critérios administrativos de distância (>= 50 km fora de região "
            "metropolitana), transporte, ajuda de custo e acompanhante (PRC SAES/MS nº 1/2022, "
            "art. 135, § 5º; origem: Portaria SAS/MS nº 55/1999; Lei nº 15.390/2026)."
        ),
        pills=("PRC SAES/MS 1/2022", ">= 50 km", "Acompanhante"),
    ),
    ModulePageSpec(
        slug="oncologia-prazos",
        title="Prazos da Oncologia no SUS (30 e 60 dias) — saude-br",
        short_title="Oncologia (30/60d)",
        category="Direitos do Paciente & Ouvidoria",
        description=(
            "Calcule os prazos legais da Oncologia no SUS (30 dias para diagnóstico — Lei "
            "13.896/2019; 60 dias para tratamento — Lei 12.732/2012) com atalho CACON/UNACON."
        ),
        pills=("Lei 13.896 (30d)", "Lei 12.732 (60d)", "CACON / UNACON"),
    ),
    ModulePageSpec(
        slug="direito-acompanhante",
        title="Direito a Acompanhante no SUS e Rede Privada — saude-br",
        short_title="Direito a Acompanhante",
        category="Direitos do Paciente & Ouvidoria",
        description=(
            "Verifique o direito legal a acompanhante para mulheres (Lei 14.737/2023), parto "
            "(Lei 11.108/2005), crianças/adolescentes (ECA), idosos 60+ e pessoas com deficiência."
        ),
        pills=("Lei 14.737/2023", "Parto / ECA / 60+", "LBI"),
    ),
    ModulePageSpec(
        slug="acesso-prontuario",
        title="Acesso ao Prontuário Médico (LGPD e 20 anos) — saude-br",
        short_title="Acesso ao Prontuário",
        category="Direitos do Paciente & Ouvidoria",
        description=(
            "Consulte legitimidade, guarda mínima (20 anos — Lei 13.787/2018, art. 6º), prazo "
            "LGPD (15 dias), CFM 1.821/2007, CEM 2.217/2018 e Recomendação CFM nº 3/2014."
        ),
        pills=("Lei 13.787/2018", "LGPD 15 dias", "Sigilo médico"),
    ),
    ModulePageSpec(
        slug="calendario-lme",
        title="Calendário Administrativo LME / CEAF (.ics anônimo) — saude-br",
        short_title="Calendário LME/CEAF",
        category="Medicamentos & Farmácia",
        description=(
            "Calcule validade de protocolo e datas sugeridas de renovação do LME no CEAF "
            "com exportação de lembrete .ics anônimo e vínculo ao checklist PCDT."
        ),
        pills=("CEAF / Alto Custo", "Exporta .ics", "Anônimo"),
    ),
    ModulePageSpec(
        slug="gestante-neonatal",
        title="Direitos da Gestante, Parto e Triagem Neonatal — saude-br",
        short_title="Gestante & Neonatal",
        category="Rede SUS & Prevenção",
        description=(
            "Consulte direitos do pré-natal, vinculação à maternidade (Lei 11.634/2007, Rede "
            "Alyne), parto/pós-parto e os 5 testes neonatais gratuitos no SUS (Lei 14.154/2021)."
        ),
        pills=("Lei 11.634 / Rede Alyne", "Parto / 10 dias", "5 testes neonatais"),
    ),
    ModulePageSpec(
        slug="saude-mental-raps",
        title="Saúde Mental e Roteador RAPS / CAPS (CVV 188) — saude-br",
        short_title="Saúde Mental / RAPS",
        category="Rede SUS & Prevenção",
        description=(
            "Roteador administrativo de porta aberta da RAPS/CAPS (PRC GM/MS nº 3/2017), apoio "
            "CVV 188 e prazo legal de 72h ao MP na internação involuntária (Lei 10.216/2001)."
        ),
        pills=("CAPS porta aberta", "CVV 188", "Lei 10.216 (72h MP)"),
    ),
    ModulePageSpec(
        slug="requerimentos",
        title="Gerador Local de Requerimentos Administrativos — saude-br",
        short_title="Modelos de Requerimento",
        category="Direitos do Paciente & Ouvidoria",
        description=(
            "Gere modelos administrativos prontos com campos neutros para negativa escrita "
            "(RN 623), NIP ANS, cópia de prontuário, falta no SUS, TFD e arts. 30-31."
        ),
        pills=("6 modelos", "Campos neutros", "Copiar / Imprimir"),
    ),
    ModulePageSpec(
        slug="opm-sigtap",
        title="OPM no SUS — Tabela SIGTAP Grupo 07 e CER/Oficina — saude-br",
        short_title="OPM SIGTAP (Grupo 07)",
        category="Rede SUS & Prevenção",
        description=(
            "Pesquise órteses, próteses e materiais especiais do Grupo 07 SIGTAP/DataSUS, "
            "valores de referência federal SA/SH/SP, checklist e atalho para CER (2208-2211)."
        ),
        pills=("SIGTAP Grupo 07", "CER 2208-2211", "Gratuito no SUS"),
    ),
    ModulePageSpec(
        slug="conitec-pcdts",
        title="Índice CONITEC e PCDTs do Ministério da Saúde — saude-br",
        short_title="CONITEC & PCDTs",
        category="Medicamentos & Farmácia",
        description=(
            "Consulte offline portarias vigentes, PCDTs, DDTs, diretrizes e status de "
            "recomendação ou incorporação de tecnologias na CONITEC com links oficiais gov.br."
        ),
        pills=("PCDT / DDT", "Portarias vigentes", "Links gov.br"),
    ),
    ModulePageSpec(
        slug="filas-regulacao",
        title="Filas de Regulação SUS (LAI 20+10d, OuvSUS 136 e PMAE) — saude-br",
        short_title="Filas de Regulação SUS",
        category="Direitos do Paciente & Ouvidoria",
        description=(
            "Calcule prazos legais de transparência em filas (Lei 12.527/2011 e Lei 13.460/2017, "
            "art. 16), referência PMAE e cruzamento com prazos oncológicos (30/60 dias)."
        ),
        pills=("LAI 20+10d", "OuvSUS 30+30d", "Oncologia 30/60d"),
    ),
    ModulePageSpec(
        slug="doacao-sangue-medula",
        title="Doação de Sangue e Medula Óssea (REDOME) — Direitos — saude-br",
        short_title="Doação Sangue & Medula",
        category="Rede SUS & Prevenção",
        description=(
            "Confira intervalos administrativos (PRC 5/2017), folga remunerada (CLT art. 473 "
            "IV e Lei 8.112), cadastro REDOME e isenção em concursos (Lei 13.656/2018)."
        ),
        pills=("PRC 5/2017", "CLT 473 / 8.112", "REDOME / 13.656"),
    ),
)

ALL_SLUGS: Final[tuple[str, ...]] = tuple(spec.slug for spec in MODULE_SPECS)


def render_sitemap_xml() -> str:
    entries = [
        SitemapEntry(
            loc=f"{BASE_URL}/", lastmod=SITEMAP_LASTMOD, changefreq="weekly", priority="1.0"
        )
    ]
    for spec in MODULE_SPECS:
        entries.append(
            SitemapEntry(
                loc=f"{BASE_URL}/{spec.slug}/",
                lastmod=SITEMAP_LASTMOD,
                changefreq="monthly",
                priority="0.9",
            )
        )
    return kit_render_sitemap_xml(entries)


def render_robots_txt() -> str:
    return f"User-agent: *\nAllow: /\nSitemap: {BASE_URL}/sitemap.xml\n"


def _build_og_cards(output_root: Path) -> None:
    root_spec = OgCardSpec(
        slug="og-image",
        title="saude-br",
        subtitle="SUS, medicamentos regulados (ANVISA/CMED), planos ANS e vacinas PNI 2026.",
        category="Ecossistema Aberto BR · Saúde Pública",
        pills=("100% offline", "Sem cadastro", "Gratuito (MIT)"),
        brand_name="saude-br",
        accent_hex=ACCENT_HEX,
        accent_soft_hex=ACCENT_SOFT_HEX,
        accent_ink_hex=ACCENT_INK_HEX,
        emblem_letter="S",
    )
    generated = generate_og_cards(output_root, [root_spec])
    for path in generated:
        w, h = inspect_png_dimensions(path)
        if (w, h) != (OG_WIDTH, OG_HEIGHT):
            raise RuntimeError(f"Card OG inválido {path}: {w}x{h}")

    for spec in MODULE_SPECS:
        mod_dir = output_root / spec.slug
        mod_dir.mkdir(parents=True, exist_ok=True)
        card_spec = OgCardSpec(
            slug="og-image",
            title=spec.short_title,
            subtitle=spec.description,
            category=spec.category,
            pills=spec.pills,
            brand_name="saude-br",
            accent_hex=ACCENT_HEX,
            accent_soft_hex=ACCENT_SOFT_HEX,
            accent_ink_hex=ACCENT_INK_HEX,
            emblem_letter="S",
        )
        route_generated = generate_og_cards(mod_dir, [card_spec])
        for path in route_generated:
            w, h = inspect_png_dimensions(path)
            if (w, h) != (OG_WIDTH, OG_HEIGHT):
                raise RuntimeError(f"Card OG inválido {path}: {w}x{h}")


def _build_route_jsonld(spec: ModulePageSpec, canonical: str) -> str:
    payload = {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebApplication",
                "name": spec.title,
                "url": canonical,
                "description": spec.description,
                "applicationCategory": "HealthApplication",
                "operatingSystem": "Any",
                "browserRequirements": "Requires JavaScript",
                "inLanguage": "pt-BR",
                "isAccessibleForFree": True,
                "license": "https://opensource.org/licenses/MIT",
                "offers": {
                    "@type": "Offer",
                    "price": "0",
                    "priceCurrency": "BRL",
                },
            },
            {
                "@type": "BreadcrumbList",
                "itemListElement": [
                    {
                        "@type": "ListItem",
                        "position": 1,
                        "name": "saude-br",
                        "item": f"{BASE_URL}/",
                    },
                    {
                        "@type": "ListItem",
                        "position": 2,
                        "name": spec.short_title,
                        "item": canonical,
                    },
                ],
            },
        ],
    }
    json_text = json.dumps(payload, ensure_ascii=False, indent=2).replace("<", "\\u003c")
    return f'<script type="application/ld+json">\n{json_text}\n  </script>'


def _render_module_html(base_html: str, spec: ModulePageSpec) -> str:
    html = base_html
    canonical = f"{BASE_URL}/{spec.slug}/"
    og_img = f"{BASE_URL}/{spec.slug}/og-image.png"
    esc_title_text = html_lib.escape(spec.title)
    esc_title = html_lib.escape(spec.title, quote=True)
    esc_desc = html_lib.escape(spec.description, quote=True)

    html = re.sub(
        r"<title>.*?</title>",
        lambda _m: f"<title>{esc_title_text}</title>",
        html,
        count=1,
        flags=re.DOTALL,
    )
    html = re.sub(
        r'<meta name="description" content="[^"]*">',
        lambda _m: f'<meta name="description" content="{esc_desc}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<link rel="canonical" href="[^"]*">',
        lambda _m: f'<link rel="canonical" href="{canonical}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta property="og:url" content="[^"]*">',
        lambda _m: f'<meta property="og:url" content="{canonical}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta property="og:title" content="[^"]*">',
        lambda _m: f'<meta property="og:title" content="{esc_title}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta property="og:description" content="[^"]*">',
        lambda _m: f'<meta property="og:description" content="{esc_desc}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta property="og:image" content="[^"]*">',
        lambda _m: f'<meta property="og:image" content="{og_img}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta property="og:image:alt" content="[^"]*">',
        lambda _m: f'<meta property="og:image:alt" content="{esc_title}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta name="twitter:title" content="[^"]*">',
        lambda _m: f'<meta name="twitter:title" content="{esc_title}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta name="twitter:description" content="[^"]*">',
        lambda _m: f'<meta name="twitter:description" content="{esc_desc}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta name="twitter:image" content="[^"]*">',
        lambda _m: f'<meta name="twitter:image" content="{og_img}">',
        html,
        count=1,
    )
    html = re.sub(
        r'<meta name="twitter:image:alt" content="[^"]*">',
        lambda _m: f'<meta name="twitter:image:alt" content="{esc_title}">',
        html,
        count=1,
    )
    route_jsonld = _build_route_jsonld(spec, canonical)
    html = re.sub(
        r'<script type="application/ld\+json">.*?</script>',
        lambda _m: route_jsonld,
        html,
        count=1,
        flags=re.DOTALL,
    )
    html = re.sub(
        r'data-initial-tool="[^"]*"',
        lambda _m: f'data-initial-tool="{spec.slug}"',
        html,
        count=1,
    )
    html = re.sub(
        r'data-active-module="[^"]*"',
        lambda _m: f'data-active-module="{spec.slug}"',
        html,
        count=1,
    )
    html = set_element_hidden(html, "hub-view", hidden=True, tag="section")
    html = set_element_hidden(html, "active-calc-bar", hidden=False, tag="div")
    html = set_element_hidden(html, "active-report-toolbar", hidden=False, tag="div")
    crumb_text = f"{html_lib.escape(spec.category)} &rsaquo; {html_lib.escape(spec.short_title)}"
    html = html.replace(
        '<span id="active-calc-breadcrumb" class="active-calc-breadcrumb"></span>',
        f'<span id="active-calc-breadcrumb" class="active-calc-breadcrumb">{crumb_text}</span>',
        1,
    )
    for mod in ALL_SLUGS:
        html = set_element_hidden(html, f"panel-{mod}", hidden=(mod != spec.slug), tag="section")

    html = rewrite_relative_asset_urls(html, prefix="../")
    errors = check_balanced_tags(html)
    if errors:
        raise RuntimeError(f"HTML desbalanceado em {spec.slug}/index.html: {errors[:3]}")
    return html


def _copy_optional_data_dir(src_dir: Path, dst_dir: Path, *, label: str) -> None:
    allowed_suffixes = (".json", ".json.gz")
    root = src_dir.resolve()
    candidates: list[Path] = []
    for entry in sorted(src_dir.iterdir()):
        if entry.is_symlink():
            raise ValueError(f"Symlink não permitido em {label}: {entry.name!r}.")
        if not entry.is_file():
            continue
        resolved = entry.resolve()
        if not resolved.is_relative_to(root):
            raise ValueError(f"Arquivo fora de {label} rejeitado: {entry.name!r}.")
        if not entry.name.lower().endswith(allowed_suffixes):
            raise ValueError(
                f"Extensão não permitida em {label}: {entry.name!r} (permitido: .json, .json.gz)."
            )
        candidates.append(entry)
    if candidates:
        dst_dir.mkdir(parents=True, exist_ok=True)
        for src in candidates:
            shutil.copy2(src, dst_dir / src.name)


def build_site(
    output_dir: Path,
    *,
    meds_dir: Path | None = None,
    cnes_dir: Path | None = None,
    ans_dir: Path | None = None,
    sigtap_dir: Path | None = None,
    conitec_dir: Path | None = None,
) -> None:
    if output_dir.exists():
        shutil.rmtree(output_dir)
    shutil.copytree(WEB_DIR, output_dir)

    _build_og_cards(output_dir)
    (output_dir / "sitemap.xml").write_text(render_sitemap_xml(), encoding="utf-8")
    (output_dir / "robots.txt").write_text(render_robots_txt(), encoding="utf-8")

    # 404.html padronizado do ecossistema
    not_found_cfg = NotFoundPageConfig(
        app_name="saude-br",
        home_url="./",
        theme_init_src="./vendor/ecobr/theme-init.js",
        tokens_css_href="./vendor/ecobr/tokens.css",
        site_id="saude-br",
        links=tuple(NotFoundLink(href=f"./{s.slug}/", label=s.short_title) for s in MODULE_SPECS),
    )
    (output_dir / "404.html").write_text(render_404_html(not_found_cfg), encoding="utf-8")

    base_html = (WEB_DIR / "index.html").read_text(encoding="utf-8")
    for spec in MODULE_SPECS:
        mod_dir = output_dir / spec.slug
        mod_dir.mkdir(parents=True, exist_ok=True)
        (mod_dir / "index.html").write_text(_render_module_html(base_html, spec), encoding="utf-8")

    if meds_dir and meds_dir.exists():
        dst = output_dir / "data" / "meds"
        dst.mkdir(parents=True, exist_ok=True)
        for src in meds_dir.iterdir():
            if src.is_file():
                shutil.copy2(src, dst / src.name)

    if cnes_dir and cnes_dir.exists():
        dst = output_dir / "data" / "cnes"
        dst.mkdir(parents=True, exist_ok=True)
        for src in cnes_dir.iterdir():
            if src.is_file():
                shutil.copy2(src, dst / src.name)

    if ans_dir and ans_dir.exists():
        ans_files = [src for src in ans_dir.iterdir() if src.is_file()]
        if ans_files:
            dst = output_dir / "data" / "ans"
            dst.mkdir(parents=True, exist_ok=True)
            for src in ans_files:
                shutil.copy2(src, dst / src.name)

    if sigtap_dir and sigtap_dir.exists():
        _copy_optional_data_dir(sigtap_dir, output_dir / "data" / "sigtap", label="sigtap_dir")

    if conitec_dir and conitec_dir.exists():
        _copy_optional_data_dir(conitec_dir, output_dir / "data" / "conitec", label="conitec_dir")


def run_audit(target_dir: Path) -> list[str]:
    cfg = WebAuditConfig(
        web_dir=target_dir,
        cache_prefix="saude-br-",
        require_csp=True,
        allow_unsafe_inline_scripts=False,
        check_manifest=True,
        check_sw=True,
        require_all_js_precached=False,
        forbidden_ui_terms=("Zero-PII",),
    )
    issues = audit_web_dir(cfg)
    return [f"[{i.level}] {i.code}: {i.message} ({i.path})" for i in issues]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build de páginas estáticas e auditoria saude-br")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "_site")
    parser.add_argument("--meds-dir", type=Path, default=None)
    parser.add_argument("--cnes-dir", type=Path, default=None)
    parser.add_argument("--ans-dir", type=Path, default=None)
    parser.add_argument("--sigtap-dir", type=Path, default=None)
    parser.add_argument("--conitec-dir", type=Path, default=None)
    parser.add_argument("--write-web-assets", action="store_true")
    parser.add_argument("--check-sitemap", action="store_true")
    parser.add_argument("--check-audit", action="store_true")
    args = parser.parse_args(argv)

    if args.write_web_assets:
        (WEB_DIR / "sitemap.xml").write_text(render_sitemap_xml(), encoding="utf-8")
        (WEB_DIR / "robots.txt").write_text(render_robots_txt(), encoding="utf-8")
        root_og = OgCardSpec(
            slug="og-image",
            title="saude-br",
            subtitle="SUS, medicamentos regulados (ANVISA/CMED), planos ANS e vacinas PNI 2026.",
            category="Ecossistema Aberto BR · Saúde Pública",
            pills=("100% offline", "Sem cadastro", "Gratuito (MIT)"),
            brand_name="saude-br",
            accent_hex=ACCENT_HEX,
            accent_soft_hex=ACCENT_SOFT_HEX,
            accent_ink_hex=ACCENT_INK_HEX,
            emblem_letter="S",
        )
        generate_og_cards(WEB_DIR, [root_og])
        print("Assets web gravados: sitemap.xml, robots.txt, og-image.png")
        return 0

    if args.check_sitemap:
        expected = render_sitemap_xml()
        sm_path = WEB_DIR / "sitemap.xml"
        if not sm_path.exists() or sm_path.read_text(encoding="utf-8") != expected:
            print("ERRO: web/sitemap.xml ausente ou desatualizado.", file=sys.stderr)
            return 1
        print("OK: web/sitemap.xml sincronizado.")
        return 0

    build_site(
        args.output_dir,
        meds_dir=args.meds_dir,
        cnes_dir=args.cnes_dir,
        ans_dir=args.ans_dir,
        sigtap_dir=args.sigtap_dir,
        conitec_dir=args.conitec_dir,
    )
    print(f"Site estático gerado em {args.output_dir} ({len(MODULE_SPECS)} rotas).")

    if args.check_audit:
        issues = run_audit(args.output_dir)
        if issues:
            print("FALHA na auditoria ecobr-kit:", file=sys.stderr)
            for line in issues:
                print(" ", line, file=sys.stderr)
            return 1
        print("OK: auditoria Zero-CDN/CSP/manifest/SW aprovada sem pendências.")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
