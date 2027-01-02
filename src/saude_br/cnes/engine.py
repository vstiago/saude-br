"""Motor determinístico offline de busca de estabelecimentos SUS (CNES/DataSUS)."""

from __future__ import annotations

import math
import re
import sqlite3
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any
from urllib.parse import quote

from saude_br.cnes.models import (
    CnesUnidadeItem,
    CnesUnidadesInput,
    CnesUnidadesResult,
)
from saude_br.core.citations import LegalCitation

FLAG_CNES_CACON_UNACON = 1
FLAG_CNES_CER = 2
FLAG_CNES_HEMOCENTRO = 4
FLAG_CNES_CRIE = 8
MAX_HABILITACOES_MASK = 15

HABILITACAO_FLAGS: tuple[tuple[int, str], ...] = (
    (FLAG_CNES_CACON_UNACON, "cacon_unacon"),
    (FLAG_CNES_CER, "cer"),
    (FLAG_CNES_HEMOCENTRO, "hemocentro"),
    (FLAG_CNES_CRIE, "crie"),
)

HABILITACAO_BIT_BY_NAME: dict[str, int] = {label: bit for bit, label in HABILITACAO_FLAGS}
# Hemocentro (tp_unidade == "69") é derivado do CNES base mesmo sem rlEstabSipac/rlEstabServClass.
EXTERNAL_HABILITACOES_MASK = FLAG_CNES_CACON_UNACON | FLAG_CNES_CER | FLAG_CNES_CRIE

_CODE_TO_CATEGORY: dict[int, str] = {
    1: "ubs",
    2: "upa",
    3: "caps",
    4: "ceo",
    5: "farmacia_sus",
    6: "policlinica",
    7: "hospital",
    8: "pronto_socorro",
    9: "unidade_mista",
    10: "hemocentro",
    11: "clinica_especializada",
    12: "servico_habilitado",
}

_CNES_CITATIONS: list[LegalCitation] = [
    LegalCitation(
        norma="CNES / DataSUS — Ministério da Saúde",
        dispositivo="Cadastro Nacional de Estabelecimentos de Saúde (SUS)",
        url_oficial="https://cnes.datasus.gov.br/",
        resumo=(
            "Relação pública de UBS, UPA 24h, CAPS, CEO, Farmácia SUS, Policlínicas, "
            "Hospitais, Hemocentros, clínicas especializadas e serviços habilitados."
        ),
    ),
    LegalCitation(
        norma="Lei nº 12.732/2012",
        dispositivo="Atenção oncológica no SUS (CACON/UNACON — prazo de 60 dias para tratamento)",
        url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2012/lei/l12732.htm",
        resumo="Prazo máximo de 60 dias após laudo para início do tratamento oncológico no SUS.",
    ),
    LegalCitation(
        norma="Lei nº 13.896/2019",
        dispositivo="Diagnóstico oncológico no SUS (prazo de 30 dias em suspeita de neoplasia)",
        url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2019-2022/2019/lei/l13896.htm",
        resumo="Altera a Lei nº 12.732/2012 para garantir exames diagnósticos em até 30 dias.",
    ),
    LegalCitation(
        norma="PRC GM/MS nº 3/2017",
        dispositivo=(
            "Rede de Cuidados à Pessoa com Deficiência (CER II-IV multiprofissional e "
            "habilitação distinta 2211 — Oficina Ortopédica)"
        ),
        url_oficial="https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/s/saude-da-pessoa-com-deficiencia",
        resumo=(
            "Reabilitação CER II-IV (2208-2210) e Oficina Ortopédica (2211) sob a flag `cer`; "
            "modalidades únicas (2201-2207) ficam fora deste escopo."
        ),
    ),
    LegalCitation(
        norma="Hemorrede Nacional / PRC GM/MS nº 5/2017",
        dispositivo="Política Nacional de Sangue, Componentes e Hemoderivados",
        url_oficial="https://www.gov.br/saude/pt-br/composicao/saes/dmac/hemorrede",
        resumo="Organização dos hemocentros e serviços de hemoterapia/hematologia (tipo 69).",
    ),
    LegalCitation(
        norma="PNI / Ministério da Saúde",
        dispositivo="Centros de Referência para Imunobiológicos Especiais (CRIE)",
        url_oficial="https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/c/crie",
        resumo=(
            "Rede pública de imunobiológicos especiais vinculada ao Programa Nacional de "
            "Imunizações."
        ),
    ),
]


def _fold(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_only.upper().split())


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _parse_habilitacoes_mask(raw: Any) -> int:
    if type(raw) is not int:
        raise ValueError(
            f"Máscara de habilitações CNES inválida: {raw!r}. "
            "Esperado inteiro estrito entre 0 e 15."
        )
    if raw < 0 or raw > MAX_HABILITACOES_MASK:
        raise ValueError(f"Máscara de habilitações CNES fora da faixa de 4 bits (0..15): {raw}.")
    return raw


def _parse_strict_cat_code(raw: Any) -> int:
    if type(raw) is not int or raw < 1:
        raise ValueError(f"Código de categoria CNES inválido no shard: {raw!r}.")
    return raw


def _safe_str_index(table: list[str], raw_idx: Any, label: str) -> str:
    if type(raw_idx) is not int or raw_idx < 0:
        raise ValueError(f"Índice inválido de '{label}' no shard CNES: {raw_idx!r}.")
    return table[raw_idx] if raw_idx < len(table) else ""


def _parse_optional_coord(raw: Any, label: str) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValueError(f"Coordenada '{label}' inválida no shard CNES: {raw!r}.")
    fval = float(raw)
    if not math.isfinite(fval):
        raise ValueError(f"Coordenada '{label}' não finita no shard CNES: {raw!r}.")
    return 0.0 if fval == 0.0 else fval


def _decode_habilitacoes(mask: int) -> list[str]:
    return [label for bit, label in HABILITACAO_FLAGS if mask & bit]


# Link de mapa: só dados PÚBLICOS do estabelecimento (coordenadas/endereço do CNES) entram na
# URL; a localização do usuário nunca é enviada (Zero-PII). Nenhuma requisição é feita aqui:
# o mapa só abre quando a pessoa clica. Paridade exata com `buildMapaUrl` (web/js/cnes.js).
MAPA_SEARCH_BASE_URL = "https://www.google.com/maps/search/?api=1&query="
# Espaços explícitos (não `str.split()`/`\s`) para paridade byte a byte com o JS.
_ADDR_WS_RE = re.compile("[ \t\n\r\f\v\u00a0]+")
_NON_ASCII_DIGIT_RE = re.compile("[^0-9]")
# Mesmo conjunto não escapado de `encodeURIComponent`.
_URI_COMPONENT_SAFE = "!*'()"


def _clean_addr_part(value: str) -> str:
    return _ADDR_WS_RE.sub(" ", value).strip(" ")


def formatar_cep_cnes(raw: str) -> str:
    """CEP no formato `00000-000`; vazio quando não há exatamente 8 dígitos (ou só zeros)."""
    digits = _NON_ASCII_DIGIT_RE.sub("", raw)
    if len(digits) != 8 or digits == "00000000":
        return ""
    return f"{digits[:5]}-{digits[5:]}"


def _municipio_uf(municipio: str, uf: str) -> str:
    mun = _clean_addr_part(municipio)
    uf_c = _clean_addr_part(uf)
    if mun and uf_c:
        return f"{mun} - {uf_c}"
    return mun or uf_c


def montar_endereco_completo(unidade: CnesUnidadeItem) -> str:
    """Endereço legível: `logradouro, nº, bairro, município - UF, CEP 00000-000`.

    Campos vazios são omitidos; sem logradouro, bairro, município e CEP devolve `""`
    (a UF sozinha não é endereço).
    """
    logradouro = _clean_addr_part(unidade.endereco)
    bairro = _clean_addr_part(unidade.bairro)
    municipio = _clean_addr_part(unidade.municipio)
    cep = formatar_cep_cnes(unidade.cep_unidade)
    if not (logradouro or bairro or municipio or cep):
        return ""
    parts = (
        logradouro,
        bairro,
        _municipio_uf(municipio, unidade.uf),
        f"CEP {cep}" if cep else "",
    )
    return ", ".join(p for p in parts if p)


def _format_coord_for_url(value: float) -> str:
    """Decimal mínimo de ida e volta sem expoente (igual a `String(n)` do JS, sem `e-7`)."""
    if value == 0:
        return "0"
    text = format(Decimal(repr(value)), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text


def build_mapa_url(unidade: CnesUnidadeItem) -> str | None:
    """Link "Ver no mapa" (Google Maps Search API) da unidade.

    - Com coordenadas: `query=<lat>,<lon>`.
    - Sem coordenadas: `query=` com `nome, endereço, bairro, município - UF, CEP` (URL-encoded,
      sem campos vazios).
    - Sem coordenadas e sem endereço (logradouro e CEP válido ausentes): `None`.
    """
    lat = unidade.latitude
    lon = unidade.longitude
    if lat is not None and lon is not None and math.isfinite(lat) and math.isfinite(lon):
        return f"{MAPA_SEARCH_BASE_URL}{_format_coord_for_url(lat)},{_format_coord_for_url(lon)}"
    logradouro = _clean_addr_part(unidade.endereco)
    cep = formatar_cep_cnes(unidade.cep_unidade)
    if not logradouro and not cep:
        return None
    parts = (
        _clean_addr_part(unidade.nome_fantasia),
        logradouro,
        _clean_addr_part(unidade.bairro),
        _municipio_uf(unidade.municipio, unidade.uf),
        cep,
    )
    query = ", ".join(p for p in parts if p)
    return MAPA_SEARCH_BASE_URL + quote(query, safe=_URI_COMPONENT_SAFE)


def _with_derived_fields(item: CnesUnidadeItem) -> CnesUnidadeItem:
    item.endereco_completo = montar_endereco_completo(item)
    item.link_mapa = build_mapa_url(item)
    return item


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distância aproximada (em km) entre dois pontos geográficos pela fórmula de Haversine."""
    r = 6371.0
    p1 = math.radians(lat1)
    p2 = math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2.0) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def _build_emergency_alert(categoria: str) -> str:
    if categoria == "caps":
        return (
            "Em crise de saúde mental ou risco imediato, ligue CVV 188 (24h, gratuito e sigiloso) "
            "ou SAMU 192."
        )
    return (
        "Em emergência médica ou risco de vida, acione imediatamente o SAMU 192 ou Bombeiros 193."
    )


def _query_shard(
    shard_data: dict[str, Any], inp: CnesUnidadesInput
) -> tuple[list[CnesUnidadeItem], bool, bool]:
    raw_uf = shard_data.get("uf")
    uf = raw_uf.strip().upper() if isinstance(raw_uf, str) and raw_uf.strip() else inp.uf or ""
    municipios: list[str] = list(shard_data.get("municipios", []))
    bairros: list[str] = list(shard_data.get("bairros", []))
    tipos: list[str] = list(shard_data.get("tipos", []))
    rows: list[list[Any]] = list(shard_data.get("rows", []))

    mun_filter = _fold(inp.municipio) if inp.municipio else ""
    nome_filter = _fold(inp.busca_nome) if inp.busca_nome else ""
    ibge_prefix = inp.codigo_ibge[:6] if inp.codigo_ibge else ""
    req_bit = HABILITACAO_BIT_BY_NAME.get(inp.habilitacao)
    has_geo = inp.latitude is not None and inp.longitude is not None
    has_rows = len(rows) > 0
    has_external_hab = False

    out: list[CnesUnidadeItem] = []
    for r in rows:
        if len(r) < 13:
            raise ValueError(
                f"Linha de shard CNES inválida: esperado >= 13 elementos, recebido {len(r)}."
            )
        mask = _parse_habilitacoes_mask(r[13]) if len(r) >= 14 else 0
        if (mask & EXTERNAL_HABILITACOES_MASK) != 0:
            has_external_hab = True
        cat_code = _parse_strict_cat_code(r[2])
        mun_name = _safe_str_index(municipios, r[6], "municipio")
        bairro_name = _safe_str_index(bairros, r[7], "bairro")
        tipo_desc = _safe_str_index(tipos, r[4], "tipo")
        lat = _parse_optional_coord(r[11], "latitude")
        lon = _parse_optional_coord(r[12], "longitude")

        if req_bit is not None and (mask & req_bit) == 0:
            continue

        cat = _CODE_TO_CATEGORY.get(cat_code, "ubs")
        if inp.categoria != "todas" and cat != inp.categoria:
            continue
        codigo_ibge = str(r[5])
        if ibge_prefix and codigo_ibge != ibge_prefix:
            continue
        if mun_filter and mun_filter not in _fold(mun_name):
            continue
        nome_fantasia = str(r[1])
        if nome_filter and nome_filter not in _fold(nome_fantasia):
            continue

        dist_dec: Decimal | None = None
        if has_geo and inp.latitude is not None and inp.longitude is not None:
            if lat is None or lon is None:
                continue
            dist = haversine_km(inp.latitude, inp.longitude, lat, lon)
            if dist > inp.raio_km:
                continue
            dist_dec = Decimal(str(dist)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        out.append(
            _with_derived_fields(
                CnesUnidadeItem(
                    co_cnes=str(r[0]),
                    nome_fantasia=nome_fantasia,
                    categoria=cat,
                    tp_unidade=str(r[3]),
                    descricao_tipo=tipo_desc,
                    uf=uf,
                    codigo_ibge=codigo_ibge,
                    municipio=mun_name,
                    bairro=bairro_name,
                    endereco=str(r[8]),
                    cep_unidade=str(r[9]),
                    telefone_unidade=str(r[10]),
                    latitude=lat,
                    longitude=lon,
                    distancia_km=dist_dec,
                    habilitacoes=_decode_habilitacoes(mask),
                )
            )
        )
    explicit_flag = shard_data.get("has_habilitacoes")
    if isinstance(explicit_flag, bool):
        habilitacoes_layer_missing = not explicit_flag
    else:
        habilitacoes_layer_missing = has_rows and not has_external_hab
    return out, has_rows, habilitacoes_layer_missing


def _query_sqlite(
    sqlite_path: Path, inp: CnesUnidadesInput
) -> tuple[list[CnesUnidadeItem], bool, bool]:
    req_bit = HABILITACAO_BIT_BY_NAME.get(inp.habilitacao)
    clauses: list[str] = ["atende_sus = 1"]
    params: list[Any] = []
    if inp.uf:
        clauses.append("uf = ?")
        params.append(inp.uf)
    if inp.codigo_ibge:
        clauses.append("codigo_ibge = ?")
        params.append(inp.codigo_ibge[:6])
    if inp.categoria != "todas":
        clauses.append("categoria = ?")
        params.append(inp.categoria)
    if inp.busca_nome:
        clauses.append("nome_norm LIKE ? ESCAPE '\\'")
        params.append(f"%{_escape_like(_fold(inp.busca_nome))}%")

    mun_filter = _fold(inp.municipio) if inp.municipio else ""
    has_geo = inp.latitude is not None and inp.longitude is not None
    if has_geo and inp.latitude is not None and inp.longitude is not None:
        lat_delta = inp.raio_km / 111.0
        lon_scale = max(0.2, math.cos(math.radians(inp.latitude)))
        lon_delta = inp.raio_km / (111.0 * lon_scale)
        clauses.append("latitude BETWEEN ? AND ? AND longitude BETWEEN ? AND ?")
        params.extend(
            [
                inp.latitude - lat_delta,
                inp.latitude + lat_delta,
                inp.longitude - lon_delta,
                inp.longitude + lon_delta,
            ]
        )

    conn = sqlite3.connect(str(sqlite_path))
    has_rows = False
    habilitacoes_layer_missing = False
    is_external_hab_query = req_bit is not None and (req_bit & EXTERNAL_HABILITACOES_MASK) != 0
    scope_sql = "atende_sus = 1 AND uf = ?" if inp.uf else "atende_sus = 1"
    scope_params: tuple[Any, ...] = (inp.uf,) if inp.uf else ()
    try:
        cols = {
            str(info[1])
            for info in conn.execute("PRAGMA table_info(cnes_estabelecimentos)").fetchall()
        }
        has_hab_col = "habilitacoes_mask" in cols
        if req_bit is not None and not has_hab_col:
            if is_external_hab_query:
                has_rows = (
                    conn.execute(
                        f"SELECT 1 FROM cnes_estabelecimentos WHERE {scope_sql} LIMIT 1",
                        scope_params,
                    ).fetchone()
                    is not None
                )
            return [], has_rows, has_rows if is_external_hab_query else False
        if req_bit is not None:
            clauses.append("(habilitacoes_mask & ?) != 0")
            params.append(req_bit)

        hab_select = ", habilitacoes_mask" if has_hab_col else ""
        # Sem LIMIT prematuro antes do filtro de município normalizado e do ranking Haversine.
        sql = (
            "SELECT co_cnes, nome_fantasia, categoria, tp_unidade, descricao_tipo, uf, "
            "codigo_ibge, municipio, bairro, logradouro, numero, cep_unidade, telefone_unidade, "
            f"latitude, longitude{hab_select} "
            f"FROM cnes_estabelecimentos WHERE {' AND '.join(clauses)} "
            "ORDER BY municipio, nome_fantasia, co_cnes"
        )
        rows = conn.execute(sql, params).fetchall()
        if rows:
            has_rows = True
        elif is_external_hab_query:
            has_rows = (
                conn.execute(
                    f"SELECT 1 FROM cnes_estabelecimentos WHERE {scope_sql} LIMIT 1",
                    scope_params,
                ).fetchone()
                is not None
            )
            if has_rows:
                has_meta_table = (
                    conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'meta' LIMIT 1"
                    ).fetchone()
                    is not None
                )
                has_meta_source = (
                    has_meta_table
                    and conn.execute(
                        "SELECT 1 FROM meta WHERE key = 'cnes_habilitacoes_source' LIMIT 1"
                    ).fetchone()
                    is not None
                )
                if not has_meta_source:
                    has_ext_hab = (
                        conn.execute(
                            f"SELECT 1 FROM cnes_estabelecimentos "
                            f"WHERE {scope_sql} AND (habilitacoes_mask & ?) != 0 LIMIT 1",
                            (*scope_params, EXTERNAL_HABILITACOES_MASK),
                        ).fetchone()
                        is not None
                    )
                    habilitacoes_layer_missing = not has_ext_hab
    finally:
        conn.close()

    out: list[CnesUnidadeItem] = []
    for r in rows:
        mask = _parse_habilitacoes_mask(r[15]) if has_hab_col else 0
        mun_name = str(r[7])
        if mun_filter and mun_filter not in _fold(mun_name):
            continue
        lat = _parse_optional_coord(r[13], "latitude")
        lon = _parse_optional_coord(r[14], "longitude")
        dist_dec: Decimal | None = None
        if has_geo and inp.latitude is not None and inp.longitude is not None:
            if lat is None or lon is None:
                continue
            dist = haversine_km(inp.latitude, inp.longitude, lat, lon)
            if dist > inp.raio_km:
                continue
            dist_dec = Decimal(str(dist)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        logr = str(r[9])
        num = str(r[10])
        endereco = f"{logr}, {num}".strip(", ") if num else logr
        out.append(
            _with_derived_fields(
                CnesUnidadeItem(
                    co_cnes=str(r[0]),
                    nome_fantasia=str(r[1]),
                    categoria=str(r[2]),
                    tp_unidade=str(r[3]),
                    descricao_tipo=str(r[4]),
                    uf=str(r[5]),
                    codigo_ibge=str(r[6]),
                    municipio=mun_name,
                    bairro=str(r[8]),
                    endereco=endereco,
                    cep_unidade=str(r[11]),
                    telefone_unidade=str(r[12]),
                    latitude=lat,
                    longitude=lon,
                    distancia_km=dist_dec,
                    habilitacoes=_decode_habilitacoes(mask),
                )
            )
        )
    if out:
        has_rows = True
        habilitacoes_layer_missing = False
    return out, has_rows, habilitacoes_layer_missing


def buscar_unidades_sus_cnes(
    inp: CnesUnidadesInput,
    *,
    shard_data: dict[str, Any] | None = None,
    sqlite_path: Path | None = None,
) -> CnesUnidadesResult:
    """Localiza unidades SUS ativas (incl. CACON/UNACON, CER, Hemocentro e CRIE) a 0,01°."""
    if shard_data is not None:
        items, has_rows, habilitacoes_layer_missing = _query_shard(shard_data, inp)
    elif sqlite_path is not None and sqlite_path.exists():
        items, has_rows, habilitacoes_layer_missing = _query_sqlite(sqlite_path, inp)
    else:
        items = []
        has_rows = False
        habilitacoes_layer_missing = False

    if inp.latitude is not None and inp.longitude is not None:
        items.sort(
            key=lambda u: (
                u.distancia_km if u.distancia_km is not None else Decimal("99999"),
                u.nome_fantasia,
                u.co_cnes,
            )
        )
        precisao: str | None = "0.01 grau (~1,1 km) — localização aproximada sem dados pessoais"
    else:
        items.sort(key=lambda u: (u.municipio, u.nome_fantasia, u.co_cnes))
        precisao = None

    total = len(items)
    limited = items[: inp.limite]
    if total > 0:
        if inp.habilitacao == "todas":
            resumo = (
                f"{total} unidade(s) SUS encontrada(s) (exibindo {len(limited)}, "
                f"categoria '{inp.categoria}')."
            )
        else:
            resumo = (
                f"{total} unidade(s) SUS encontrada(s) (exibindo {len(limited)}, "
                f"categoria '{inp.categoria}', habilitação '{inp.habilitacao}')."
            )
    elif (
        inp.habilitacao != "todas"
        and (HABILITACAO_BIT_BY_NAME.get(inp.habilitacao, 0) & EXTERNAL_HABILITACOES_MASK) != 0
        and has_rows
        and habilitacoes_layer_missing
    ):
        resumo = (
            f"Nenhuma unidade SUS localizada com habilitação '{inp.habilitacao}': "
            "este snapshot CNES não inclui a camada opcional de habilitações/serviços "
            "(rlEstabSipac / rlEstabServClass — CACON/UNACON, CER e CRIE; "
            "Hemocentros tipo 69 seguem disponíveis). "
            "Tente buscar com habilitação 'todas', 'hemocentro' ou filtrar por categoria/nome."
        )
    else:
        resumo = (
            "Nenhuma unidade SUS localizada para os filtros informados "
            "(verifique se o shard da UF ou catálogo offline CNES está carregado)."
        )

    return CnesUnidadesResult(
        unidades=limited,
        total_encontradas=total,
        categoria_filtrada=inp.categoria,
        habilitacao_filtrada=inp.habilitacao,
        uf_filtrada=inp.uf,
        codigo_ibge_filtrado=inp.codigo_ibge[:6] if inp.codigo_ibge else None,
        precisao_coordenadas=precisao,
        alerta_emergencia=_build_emergency_alert(inp.categoria),
        resumo=resumo,
        citacoes=list(_CNES_CITATIONS),
    )


__all__ = [
    "EXTERNAL_HABILITACOES_MASK",
    "FLAG_CNES_CACON_UNACON",
    "FLAG_CNES_CER",
    "FLAG_CNES_CRIE",
    "FLAG_CNES_HEMOCENTRO",
    "HABILITACAO_BIT_BY_NAME",
    "HABILITACAO_FLAGS",
    "MAPA_SEARCH_BASE_URL",
    "MAX_HABILITACOES_MASK",
    "build_mapa_url",
    "buscar_unidades_sus_cnes",
    "formatar_cep_cnes",
    "haversine_km",
    "montar_endereco_completo",
]
