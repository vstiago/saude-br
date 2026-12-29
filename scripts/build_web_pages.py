"""Constrói páginas estáticas SEO por módulo, cards OG carmim, sitemap e auditoria Zero-CDN."""

from __future__ import annotations

import argparse
import html as html_lib
import importlib
import json
import re
import shutil
import sys
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, Final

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
SITEMAP_LASTMOD: Final[str] = "2026-12-23"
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
        title="Cesta de Medicamentos (SUS, PFPB e Genéricos) — saude-br",
        short_title="Cesta de Medicamentos",
        category="Medicamentos & Farmácia",
        description=(
            "Compare até 25 medicamentos por UF em memória local, estimando custo exato (R$) "
            "e roteiro entre Farmácia Popular, SUS e genéricos registrados."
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
        title="Inadimplência e Rescisão ANS (RN 593 / Tema 1.082) — saude-br",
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


_OG_SCALE: Final[int] = 2
_OG_FONT_BOLD: Final[tuple[str, ...]] = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
)
_OG_FONT_REGULAR: Final[tuple[str, ...]] = (
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
)
_OG_FONT_MONO: Final[tuple[str, ...]] = (
    "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
)


def _og_scale(value: float) -> int:
    return round(value * _OG_SCALE)


def _og_load_pil() -> tuple[Any, Any, Any]:
    try:
        image_mod = importlib.import_module("PIL.Image")
        draw_mod = importlib.import_module("PIL.ImageDraw")
        font_mod = importlib.import_module("PIL.ImageFont")
    except ModuleNotFoundError as exc:
        raise RuntimeError(
            "Pillow não instalado. Instale o extra opcional com `ecobr-kit[graphics]`."
        ) from exc
    return image_mod, draw_mod, font_mod


def _og_resolve_font(font_mod: Any, candidates: tuple[str, ...], size: float) -> Any:
    for path_str in candidates:
        path = Path(path_str)
        if path.exists():
            return font_mod.truetype(str(path), size=_og_scale(size))
    return font_mod.load_default()


def _og_wrap_text(draw: Any, text: str, font: Any, max_width: int, max_lines: int) -> list[str]:
    words = " ".join(text.split()).split(" ")
    lines: list[str] = []
    cur = ""
    for word in words:
        if not word:
            continue
        candidate = f"{cur} {word}".strip() if cur else word
        bbox = draw.textbbox((0, 0), candidate, font=font)
        if bbox[2] - bbox[0] <= max_width or not cur:
            cur = candidate
        else:
            lines.append(cur)
            cur = word
            if len(lines) >= max_lines - 1:
                consumed = sum(len(line.split()) for line in lines)
                tail = " ".join(words[consumed:])
                while len(tail) > 10:
                    tb = draw.textbbox((0, 0), tail, font=font)
                    if tb[2] - tb[0] <= max_width:
                        break
                    tail = tail[:-4].rstrip() + "..."
                lines.append(tail)
                return lines
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def _og_draw_shield_emblem(draw: Any, x: int, y: int, size: int) -> None:
    """Desenha o emblema escudo+cruz de web/icons/icon.svg em alta resolução."""
    accent = (180, 35, 61)
    cream = (250, 248, 243)

    def px(u: float) -> float:
        return x + (u / 128.0) * size

    def py(v: float) -> float:
        return y + (v / 128.0) * size

    draw.rounded_rectangle(
        (x, y, x + size, y + size),
        radius=round((26 / 128.0) * size),
        fill=accent,
    )

    pts: list[tuple[float, float]] = [(px(64), py(18)), (px(102), py(33)), (px(102), py(60))]
    for step in range(1, 17):
        t = step / 16.0
        mt = 1.0 - t
        cx = (mt**3) * 102 + 3 * (mt**2) * t * 102 + 3 * mt * (t**2) * 85.8 + (t**3) * 64
        cy = (mt**3) * 60 + 3 * (mt**2) * t * 85 + 3 * mt * (t**2) * 103.2 + (t**3) * 110
        pts.append((px(cx), py(cy)))
    for step in range(1, 17):
        t = step / 16.0
        mt = 1.0 - t
        cx = (mt**3) * 64 + 3 * (mt**2) * t * 42.2 + 3 * mt * (t**2) * 26 + (t**3) * 26
        cy = (mt**3) * 110 + 3 * (mt**2) * t * 103.2 + 3 * mt * (t**2) * 85 + (t**3) * 60
        pts.append((px(cx), py(cy)))
    pts.append((px(26), py(33)))
    draw.polygon(pts, fill=cream)

    cr = round((4 / 128.0) * size)
    draw.rounded_rectangle((px(55), py(42), px(73), py(86)), radius=cr, fill=accent)
    draw.rounded_rectangle((px(42), py(55), px(86), py(73)), radius=cr, fill=accent)


def render_root_og_image_png() -> bytes:
    """Renderiza o card OG principal (1200x630) destacando todo o catálogo saude-br."""
    image_mod, draw_mod, font_mod = _og_load_pil()
    width = _og_scale(OG_WIDTH)
    height = _og_scale(OG_HEIGHT)

    total_modules = len(MODULE_SPECS)
    meds_count = sum(1 for spec in MODULE_SPECS if spec.category == "Medicamentos & Farmácia")
    sus_count = sum(1 for spec in MODULE_SPECS if spec.category == "Rede SUS & Prevenção")
    ans_count = sum(1 for spec in MODULE_SPECS if spec.category.startswith("Planos ANS:"))
    direitos_count = sum(
        1 for spec in MODULE_SPECS if spec.category == "Direitos do Paciente & Ouvidoria"
    )

    # Paleta oficial (Ecossistema Aberto BR + carmim saude-br)
    canvas_bg = (250, 248, 243)
    card_bg = (255, 255, 255)
    subtle_bg = (247, 243, 235)
    hairline = (226, 218, 203)
    divider = (237, 230, 216)
    shadow_col = (236, 229, 217)
    ink_primary = (24, 36, 48)
    ink_secondary = (61, 76, 92)
    ink_muted = (85, 100, 116)

    crimson = (180, 35, 61)
    crimson_soft = (253, 236, 239)
    crimson_border = (239, 193, 202)
    crimson_ink = (110, 16, 34)

    green = (20, 99, 65)
    green_soft = (234, 245, 239)
    green_border = (198, 226, 210)
    green_ink = (16, 62, 41)

    blue = (24, 78, 140)
    blue_soft = (234, 241, 250)
    blue_border = (191, 212, 238)
    blue_ink = (17, 55, 102)

    amber = (150, 82, 0)
    amber_soft = (254, 244, 226)
    amber_ink = (107, 58, 0)

    img = image_mod.new("RGB", (width, height), canvas_bg)
    draw = draw_mod.Draw(img)

    # Cartão principal com sombra suave e barra carmim lateral
    draw.rounded_rectangle(
        (_og_scale(26), _og_scale(26), width - _og_scale(22), height - _og_scale(18)),
        radius=_og_scale(24),
        fill=shadow_col,
    )
    draw.rounded_rectangle(
        (_og_scale(24), _og_scale(22), width - _og_scale(24), height - _og_scale(22)),
        radius=_og_scale(24),
        fill=card_bg,
        outline=hairline,
        width=_og_scale(2),
    )
    draw.rounded_rectangle(
        (_og_scale(44), _og_scale(44), _og_scale(52), height - _og_scale(44)),
        radius=_og_scale(4),
        fill=crimson,
    )

    f_brand = _og_resolve_font(font_mod, _OG_FONT_BOLD, 29)
    f_eco = _og_resolve_font(font_mod, _OG_FONT_BOLD, 12)
    f_badge = _og_resolve_font(font_mod, _OG_FONT_BOLD, 16)
    f_kicker = _og_resolve_font(font_mod, _OG_FONT_BOLD, 13)
    f_h1 = _og_resolve_font(font_mod, _OG_FONT_BOLD, 39)
    f_sub = _og_resolve_font(font_mod, _OG_FONT_REGULAR, 19)
    f_stat_num = _og_resolve_font(font_mod, _OG_FONT_BOLD, 31)
    f_stat_lbl = _og_resolve_font(font_mod, _OG_FONT_BOLD, 14)
    f_stat_sub = _og_resolve_font(font_mod, _OG_FONT_REGULAR, 13)
    f_cat_title = _og_resolve_font(font_mod, _OG_FONT_BOLD, 18)
    f_cat_count = _og_resolve_font(font_mod, _OG_FONT_BOLD, 13)
    f_cat_desc = _og_resolve_font(font_mod, _OG_FONT_REGULAR, 14.5)
    f_pill = _og_resolve_font(font_mod, _OG_FONT_BOLD, 15)
    f_url = _og_resolve_font(font_mod, _OG_FONT_MONO, 16)

    # Cabeçalho
    x_left = _og_scale(74)
    x_right = width - _og_scale(50)

    _og_draw_shield_emblem(draw, x_left, _og_scale(44), _og_scale(50))
    draw.text((x_left + _og_scale(64), _og_scale(45)), "saude-br", fill=crimson, font=f_brand)
    draw.text(
        (x_left + _og_scale(65), _og_scale(80)),
        "ECOSSISTEMA ABERTO BR · SAÚDE PÚBLICA",
        fill=ink_muted,
        font=f_eco,
    )

    badge_text = "100% no aparelho · Sem cadastro"
    bb = draw.textbbox((0, 0), badge_text, font=f_badge)
    bw = (bb[2] - bb[0]) + _og_scale(46)
    bx0 = x_right - bw
    by0 = _og_scale(49)
    by1 = _og_scale(89)
    by_mid = (by0 + by1) // 2
    draw.rounded_rectangle(
        (bx0, by0, x_right, by1),
        radius=_og_scale(20),
        fill=crimson_soft,
        outline=crimson_border,
        width=_og_scale(1.5),
    )
    dot_r = _og_scale(4.5)
    dot_cx = bx0 + _og_scale(19)
    draw.ellipse((dot_cx - dot_r, by_mid - dot_r, dot_cx + dot_r, by_mid + dot_r), fill=green)
    draw.text(
        (bx0 + _og_scale(31), by_mid), badge_text, fill=crimson_ink, font=f_badge, anchor="lm"
    )

    draw.line((x_left, _og_scale(112), x_right, _og_scale(112)), fill=divider, width=_og_scale(1.5))

    # Coluna esquerda: proposta de valor + indicadores-chave
    left_w = _og_scale(528)
    kicker_text = "GUIA CÍVICO · BASES OFICIAIS DO BRASIL"
    kb = draw.textbbox((0, 0), kicker_text, font=f_kicker)
    kw = (kb[2] - kb[0]) + _og_scale(24)
    ky0 = _og_scale(132)
    ky1 = _og_scale(160)
    draw.rounded_rectangle((x_left, ky0, x_left + kw, ky1), radius=_og_scale(8), fill=crimson_soft)
    draw.text(
        (x_left + _og_scale(12), (ky0 + ky1) // 2),
        kicker_text,
        fill=crimson,
        font=f_kicker,
        anchor="lm",
    )

    draw.text((x_left, _og_scale(176)), "SUS, medicamentos e", fill=ink_primary, font=f_h1)
    draw.text((x_left, _og_scale(223)), "planos de saúde em", fill=ink_primary, font=f_h1)
    draw.text(
        (x_left, _og_scale(270)),
        f"{total_modules} ferramentas gratuitas",
        fill=crimson,
        font=f_h1,
    )

    sub_text = (
        "Consultas determinísticas no navegador com dados oficiais: "
        "ANVISA, CMED, RENAME, CNES, ANS e PNI 2026."
    )
    sub_lines = _og_wrap_text(draw, sub_text, f_sub, left_w, 2)
    sy = _og_scale(331)
    for line in sub_lines:
        draw.text((x_left, sy), line, fill=ink_secondary, font=f_sub)
        sy += _og_scale(27)

    stats = (
        ("41", "itens gratuitos", "Farmácia Popular", crimson),
        ("27 UFs", "CNES e CMED", "rede SUS e ICMS", green),
        ("6", "modelos prontos", "ANS, SUS e LGPD", blue),
    )
    stat_y0 = _og_scale(404)
    stat_y1 = _og_scale(504)
    stat_gap = _og_scale(12)
    stat_w = (left_w - 2 * stat_gap) // 3
    for idx, (num, label, sub, col) in enumerate(stats):
        sx0 = x_left + idx * (stat_w + stat_gap)
        sx1 = sx0 + stat_w
        draw.rounded_rectangle(
            (sx0, stat_y0, sx1, stat_y1),
            radius=_og_scale(14),
            fill=subtle_bg,
            outline=hairline,
            width=_og_scale(1.5),
        )
        draw.rounded_rectangle(
            (
                sx0 + _og_scale(15),
                stat_y0 + _og_scale(11),
                sx0 + _og_scale(45),
                stat_y0 + _og_scale(15),
            ),
            radius=_og_scale(2),
            fill=col,
        )
        draw.text((sx0 + _og_scale(15), stat_y0 + _og_scale(22)), num, fill=col, font=f_stat_num)
        draw.text(
            (sx0 + _og_scale(15), stat_y0 + _og_scale(60)), label, fill=ink_primary, font=f_stat_lbl
        )
        draw.text(
            (sx0 + _og_scale(15), stat_y0 + _og_scale(79)), sub, fill=ink_muted, font=f_stat_sub
        )

    # Coluna direita: 4 pilares cobrindo todos os módulos
    rx0 = x_left + left_w + _og_scale(26)
    rx1 = x_right
    ry0 = _og_scale(132)
    ry1 = _og_scale(504)
    draw.rounded_rectangle(
        (rx0, ry0, rx1, ry1),
        radius=_og_scale(18),
        fill=subtle_bg,
        outline=hairline,
        width=_og_scale(1.5),
    )

    pillars = (
        (
            "Medicamentos & Farmácia",
            f"{meds_count} módulos",
            (
                "Teto CMED/ANVISA, Farmácia Popular, cesta por UF, "
                "RENAME/LME, receitas, CONITEC e importação PF"
            ),
            crimson,
            crimson_soft,
            crimson_ink,
        ),
        (
            "Rede SUS & Prevenção",
            f"{sus_count} módulos",
            (
                "Unidades CNES (UBS/UPA/CAPS), Vacinas PNI 2026, "
                "gestante, saúde mental (RAPS), TFD e OPM SIGTAP"
            ),
            green,
            green_soft,
            green_ink,
        ),
        (
            "Planos de Saúde (ANS)",
            f"{ans_count} módulos",
            (
                "Reajuste e faixas, prazos, Rol TUSS/DUT, carências, "
                "reembolso, coparticipação, contrato e operadoras"
            ),
            blue,
            blue_soft,
            blue_ink,
        ),
        (
            "Direitos & Ouvidoria",
            f"{direitos_count} módulos",
            (
                "Oncologia 30/60 dias, acompanhante, prontuário (LGPD), "
                "filas de regulação SUS e modelos de requerimento"
            ),
            amber,
            amber_soft,
            amber_ink,
        ),
    )

    pad = _og_scale(13)
    c_gap = _og_scale(10)
    inner_h = (ry1 - ry0) - 2 * pad
    card_h = (inner_h - 3 * c_gap) // 4
    cx0 = rx0 + pad
    cx1 = rx1 - pad

    for idx, (ptitle, pcount, pdesc, pcol, psoft, pink) in enumerate(pillars):
        cy0 = ry0 + pad + idx * (card_h + c_gap)
        cy1 = cy0 + card_h
        draw.rounded_rectangle(
            (cx0, cy0, cx1, cy1),
            radius=_og_scale(12),
            fill=card_bg,
            outline=divider,
            width=_og_scale(1.5),
        )
        draw.rounded_rectangle(
            (cx0 + _og_scale(8), cy0 + _og_scale(10), cx0 + _og_scale(13), cy1 - _og_scale(10)),
            radius=_og_scale(2.5),
            fill=pcol,
        )
        tx = cx0 + _og_scale(23)
        header_mid = cy0 + _og_scale(21)
        draw.text((tx, header_mid), ptitle, fill=ink_primary, font=f_cat_title, anchor="lm")

        cb = draw.textbbox((0, 0), pcount, font=f_cat_count)
        cw = (cb[2] - cb[0]) + _og_scale(18)
        ch = _og_scale(22)
        pcx0 = cx1 - _og_scale(12) - cw
        pcy0 = header_mid - ch // 2
        draw.rounded_rectangle((pcx0, pcy0, pcx0 + cw, pcy0 + ch), radius=_og_scale(11), fill=psoft)
        draw.text((pcx0 + cw // 2, header_mid), pcount, fill=pink, font=f_cat_count, anchor="mm")

        desc_max_w = (cx1 - _og_scale(14)) - tx
        dlines = _og_wrap_text(draw, pdesc, f_cat_desc, desc_max_w, 2)
        dy = cy0 + _og_scale(37)
        for dline in dlines:
            draw.text((tx, dy), dline, fill=ink_secondary, font=f_cat_desc)
            dy += _og_scale(19)

    # Rodapé
    draw.line((x_left, _og_scale(524), x_right, _og_scale(524)), fill=divider, width=_og_scale(1.5))

    footer_pills = (
        ("100% offline (PWA)", crimson_soft, crimson_border, crimson_ink),
        ("30 tools MCP & CLI", blue_soft, blue_border, blue_ink),
        ("Código aberto · MIT", green_soft, green_border, green_ink),
    )
    px = x_left
    py = _og_scale(540)
    ph = _og_scale(36)
    py_mid = py + ph // 2
    for label, pfill, pbdr, ptxt in footer_pills:
        pb = draw.textbbox((0, 0), label, font=f_pill)
        pw = (pb[2] - pb[0]) + _og_scale(28)
        draw.rounded_rectangle(
            (px, py, px + pw, py + ph),
            radius=_og_scale(18),
            fill=pfill,
            outline=pbdr,
            width=_og_scale(1.5),
        )
        draw.text((px + pw // 2, py_mid), label, fill=ptxt, font=f_pill, anchor="mm")
        px += pw + _og_scale(10)

    draw.text(
        (x_right, py_mid), "vstiago.github.io/saude-br", fill=ink_muted, font=f_url, anchor="rm"
    )

    resampling = getattr(image_mod, "Resampling", image_mod)
    lanczos = getattr(resampling, "LANCZOS", 1)
    final_img = img.resize((OG_WIDTH, OG_HEIGHT), resample=lanczos)
    quantize_enum = getattr(image_mod, "Quantize", None)
    fastoctree = getattr(quantize_enum, "FASTOCTREE", 2)
    quantized = final_img.quantize(colors=256, method=fastoctree)
    buf = BytesIO()
    quantized.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def write_root_og_image(output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    dest = output_dir / "og-image.png"
    dest.write_bytes(render_root_og_image_png())
    w, h = inspect_png_dimensions(dest)
    if (w, h) != (OG_WIDTH, OG_HEIGHT):
        raise RuntimeError(f"Card OG inválido {dest}: {w}x{h}")
    return dest


def _build_og_cards(output_root: Path) -> None:
    write_root_og_image(output_root)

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
        required_sw_bypass_paths=(
            "/data/cnes/",
            "/data/meds/",
            "/data/pfpb/",
            "/data/ans/",
            "/data/sigtap/",
            "/data/conitec/",
        ),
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
        write_root_og_image(WEB_DIR)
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
