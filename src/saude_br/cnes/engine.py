"""Motor determinístico offline de busca de estabelecimentos SUS (CNES/DataSUS)."""

from __future__ import annotations

import math
import sqlite3
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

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
}

_CNES_CITATIONS: list[LegalCitation] = [
    LegalCitation(
        norma="CNES / DataSUS — Ministério da Saúde",
        dispositivo="Cadastro Nacional de Estabelecimentos de Saúde (SUS)",
        url_oficial="https://cnes.datasus.gov.br/",
        resumo=(
            "Relação pública de UBS, UPA 24h, CAPS, CEO, Farmácia SUS, Policlínicas, "
            "Hospitais, Hemocentros e clínicas especializadas habilitadas."
        ),
    ),
    LegalCitation(
        norma="Leis nº 12.732/2012 e nº 13.896/2019",
        dispositivo="Atenção oncológica no SUS (CACON/UNACON — prazos de 30 e 60 dias)",
        url_oficial="https://www.planalto.gov.br/ccivil_03/_ato2011-2014/2012/lei/l12732.htm",
        resumo="Base legal para diagnóstico e início do tratamento oncológico na rede habilitada.",
    ),
    LegalCitation(
        norma="PRC GM/MS nº 3/2017",
        dispositivo="Rede de Cuidados à Pessoa com Deficiência (CER II-IV e Oficina Ortopédica)",
        url_oficial="https://www.gov.br/saude/pt-br",
        resumo="Consolidação das normas sobre redes de atenção, incluindo reabilitação CER.",
    ),
    LegalCitation(
        norma="Hemorrede Nacional / PRC GM/MS nº 5/2017",
        dispositivo="Política Nacional de Sangue, Componentes e Hemoderivados",
        url_oficial="https://www.gov.br/saude/pt-br",
        resumo="Organização dos hemocentros e serviços de hemoterapia/hematologia (tipo 69).",
    ),
    LegalCitation(
        norma="PNI / Ministério da Saúde",
        dispositivo="Centros de Referência para Imunobiológicos Especiais (CRIE)",
        url_oficial="https://www.gov.br/saude/pt-br",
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


def _decode_habilitacoes(mask: int) -> list[str]:
    return [label for bit, label in HABILITACAO_FLAGS if mask & bit]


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


def _query_shard(shard_data: dict[str, Any], inp: CnesUnidadesInput) -> list[CnesUnidadeItem]:
    uf = str(shard_data.get("uf", inp.uf or ""))
    municipios: list[str] = list(shard_data.get("municipios", []))
    bairros: list[str] = list(shard_data.get("bairros", []))
    tipos: list[str] = list(shard_data.get("tipos", []))
    rows: list[list[Any]] = list(shard_data.get("rows", []))

    mun_filter = _fold(inp.municipio) if inp.municipio else ""
    nome_filter = _fold(inp.busca_nome) if inp.busca_nome else ""
    ibge_prefix = inp.codigo_ibge[:6] if inp.codigo_ibge else ""
    req_bit = HABILITACAO_BIT_BY_NAME.get(inp.habilitacao)
    has_geo = inp.latitude is not None and inp.longitude is not None

    out: list[CnesUnidadeItem] = []
    for r in rows:
        if len(r) < 13:
            raise ValueError(
                f"Linha de shard CNES inválida: esperado >= 13 elementos, recebido {len(r)}."
            )
        mask = _parse_habilitacoes_mask(r[13]) if len(r) >= 14 else 0
        if req_bit is not None and (mask & req_bit) == 0:
            continue

        cat = _CODE_TO_CATEGORY.get(int(r[2]), "ubs")
        if inp.categoria != "todas" and cat != inp.categoria:
            continue
        codigo_ibge = str(r[5])
        if ibge_prefix and codigo_ibge != ibge_prefix:
            continue
        mun_name = municipios[int(r[6])] if int(r[6]) < len(municipios) else ""
        if mun_filter and mun_filter not in _fold(mun_name):
            continue
        nome_fantasia = str(r[1])
        if nome_filter and nome_filter not in _fold(nome_fantasia):
            continue

        lat_raw = r[11]
        lon_raw = r[12]
        lat = float(lat_raw) if lat_raw is not None else None
        lon = float(lon_raw) if lon_raw is not None else None
        dist_dec: Decimal | None = None
        if has_geo and inp.latitude is not None and inp.longitude is not None:
            if lat is None or lon is None:
                continue
            dist = haversine_km(inp.latitude, inp.longitude, lat, lon)
            if dist > inp.raio_km:
                continue
            dist_dec = Decimal(str(dist)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        bairro_name = bairros[int(r[7])] if int(r[7]) < len(bairros) else ""
        tipo_desc = tipos[int(r[4])] if int(r[4]) < len(tipos) else ""
        out.append(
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
    return out


def _query_sqlite(sqlite_path: Path, inp: CnesUnidadesInput) -> list[CnesUnidadeItem]:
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
    try:
        cols = {
            str(info[1])
            for info in conn.execute("PRAGMA table_info(cnes_estabelecimentos)").fetchall()
        }
        has_hab_col = "habilitacoes_mask" in cols
        if req_bit is not None:
            if not has_hab_col:
                return []
            clauses.append("(habilitacoes_mask & ?) != 0")
            params.append(req_bit)

        hab_select = ", habilitacoes_mask" if has_hab_col else ""
        sql = (
            "SELECT co_cnes, nome_fantasia, categoria, tp_unidade, descricao_tipo, uf, "
            "codigo_ibge, municipio, bairro, logradouro, numero, cep_unidade, telefone_unidade, "
            f"latitude, longitude{hab_select} "
            f"FROM cnes_estabelecimentos WHERE {' AND '.join(clauses)} "
            "ORDER BY municipio, nome_fantasia, co_cnes LIMIT 1500"
        )
        rows = conn.execute(sql, params).fetchall()
    finally:
        conn.close()

    out: list[CnesUnidadeItem] = []
    for r in rows:
        mask = _parse_habilitacoes_mask(r[15]) if has_hab_col else 0
        mun_name = str(r[7])
        if mun_filter and mun_filter not in _fold(mun_name):
            continue
        lat = float(r[13]) if r[13] is not None else None
        lon = float(r[14]) if r[14] is not None else None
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
    return out


def buscar_unidades_sus_cnes(
    inp: CnesUnidadesInput,
    *,
    shard_data: dict[str, Any] | None = None,
    sqlite_path: Path | None = None,
) -> CnesUnidadesResult:
    """Localiza unidades SUS ativas (incl. CACON/UNACON, CER, Hemocentro e CRIE) a 0,01°."""
    if shard_data is not None:
        items = _query_shard(shard_data, inp)
    elif sqlite_path is not None and sqlite_path.exists():
        items = _query_sqlite(sqlite_path, inp)
    else:
        items = []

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
    "FLAG_CNES_CACON_UNACON",
    "FLAG_CNES_CER",
    "FLAG_CNES_CRIE",
    "FLAG_CNES_HEMOCENTRO",
    "HABILITACAO_BIT_BY_NAME",
    "HABILITACAO_FLAGS",
    "MAX_HABILITACOES_MASK",
    "buscar_unidades_sus_cnes",
    "haversine_km",
]
