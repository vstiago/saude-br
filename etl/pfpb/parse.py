"""Parser streaming da lista oficial de farmácias credenciadas no Farmácia Popular (PFPB)."""

from __future__ import annotations

import csv
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from etl.common import (
    VALID_UFS,
    detect_encoding_and_delimiter,
    normalize_text,
    resolve_column,
)

csv.field_size_limit(min(sys.maxsize, 10_000_000))

_EXCLUDED_STATUS_PREFIXES = (
    "DESCREDENCIAD",
    "INATIV",
    "CANCELAD",
    "SUSPENS",
    "BLOQUEAD",
    "NAO CREDENCIAD",
    "EXTINT",
)

_DIGITS_RE = re.compile(r"\D+")


@dataclass(frozen=True, slots=True)
class PfpbRow:
    cnpj: str
    nome_fantasia: str
    nome_norm: str
    uf: str
    municipio: str
    municipio_norm: str
    bairro: str
    endereco: str
    cep: str
    telefone: str


def _get(row: dict[str, str], col: str | None) -> str:
    if col is None:
        return ""
    raw = row.get(col)
    return raw.strip() if raw is not None else ""


def _digits(value: str) -> str:
    return _DIGITS_RE.sub("", value)


def _format_xlsx_cell(val: object) -> str:
    if val is None:
        return ""
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def _iter_raw_rows(path: Path) -> Iterator[dict[str, str]]:
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        import importlib
        from typing import Any

        openpyxl: Any = importlib.import_module("openpyxl")

        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb.active
            if ws is None:
                return
            rows_iter = ws.iter_rows(values_only=True)
            header_raw = next(rows_iter, None)
            if not header_raw:
                return
            headers = [_format_xlsx_cell(cell) for cell in header_raw]
            for values in rows_iter:
                yield {
                    headers[idx]: _format_xlsx_cell(val)
                    for idx, val in enumerate(values)
                    if idx < len(headers) and headers[idx]
                }
        finally:
            wb.close()
        return

    raw_sample = path.read_bytes()[:65_536]
    encoding, delimiter = detect_encoding_and_delimiter(raw_sample)
    with path.open("r", encoding=encoding, errors="replace", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        if not reader.fieldnames:
            return
        for row in reader:
            yield {str(k): (v if v is not None else "") for k, v in row.items() if k is not None}


def _resolve_columns(fieldmap: dict[str, str]) -> dict[str, str | None]:
    return {
        "cnpj": resolve_column(fieldmap, "CNPJ", "NU_CNPJ", "CNPJ_ESTABELECIMENTO"),
        "nome": resolve_column(
            fieldmap,
            "NOME_FANTASIA",
            "ESTABELECIMENTO",
            "FARMACIA",
            "NO_FANTASIA",
            "RAZAO_SOCIAL",
            "NO_RAZAO_SOCIAL",
        ),
        "uf": resolve_column(fieldmap, "UF", "SG_UF", "ESTADO"),
        "mun": resolve_column(fieldmap, "MUNICIPIO", "CIDADE", "NO_MUNICIPIO"),
        "bairro": resolve_column(fieldmap, "BAIRRO", "NO_BAIRRO"),
        "end": resolve_column(fieldmap, "ENDERECO", "LOGRADOURO", "NO_LOGRADOURO", "DS_ENDERECO"),
        "num": resolve_column(fieldmap, "NUMERO", "NU_ENDERECO"),
        "cep": resolve_column(fieldmap, "CEP", "CO_CEP"),
        "tel": resolve_column(fieldmap, "TELEFONE", "NU_TELEFONE"),
        "ddd": resolve_column(fieldmap, "DDD", "NU_DDD"),
        "sit": resolve_column(fieldmap, "SITUACAO", "STATUS", "ST_CREDENCIAMENTO"),
    }


def _row_from_mapping(
    row: dict[str, str],
    cols: dict[str, str | None],
) -> PfpbRow | None:
    situacao = normalize_text(_get(row, cols["sit"]))
    if situacao and any(situacao.startswith(pref) for pref in _EXCLUDED_STATUS_PREFIXES):
        return None

    uf = normalize_text(_get(row, cols["uf"]))
    if uf not in VALID_UFS:
        return None

    nome_fantasia = _get(row, cols["nome"])
    if not nome_fantasia:
        return None

    cnpj_digits = _digits(_get(row, cols["cnpj"]))
    if cnpj_digits and 11 <= len(cnpj_digits) < 14:
        cnpj_digits = cnpj_digits.zfill(14)
    municipio = _get(row, cols["mun"])
    bairro = _get(row, cols["bairro"])
    logradouro = _get(row, cols["end"])
    numero = _get(row, cols["num"])
    endereco = (
        f"{logradouro}, {numero}".strip(", ") if (logradouro and numero) else (logradouro or numero)
    )
    cep_raw = _digits(_get(row, cols["cep"]))
    cep = cep_raw.zfill(8) if (cep_raw and len(cep_raw) < 8) else cep_raw
    ddd = _digits(_get(row, cols["ddd"]))
    tel_raw = _digits(_get(row, cols["tel"]))
    telefone = f"{ddd}{tel_raw}" if (ddd and len(tel_raw) in (8, 9)) else tel_raw

    return PfpbRow(
        cnpj=cnpj_digits,
        nome_fantasia=nome_fantasia,
        nome_norm=normalize_text(nome_fantasia),
        uf=uf,
        municipio=municipio,
        municipio_norm=normalize_text(municipio),
        bairro=bairro,
        endereco=endereco,
        cep=cep,
        telefone=telefone,
    )


def parse_pfpb_input(path: Path) -> Iterator[PfpbRow]:
    """Itera farmácias credenciadas ativas no PFPB a partir de CSV/TXT ou XLSX."""
    seen: set[str] = set()
    cols: dict[str, str | None] | None = None
    for row in _iter_raw_rows(path):
        if cols is None:
            fieldmap = {normalize_text(name).replace(" ", "_"): name for name in row}
            cols = _resolve_columns(fieldmap)
        parsed = _row_from_mapping(row, cols)
        if parsed is None:
            continue
        cnpj_final = (
            parsed.cnpj
            if len(parsed.cnpj) == 14
            else f"{parsed.uf}|{parsed.municipio_norm}|{parsed.nome_norm}|{parsed.endereco}"[:64]
        )
        if cnpj_final in seen:
            continue
        seen.add(cnpj_final)
        yield PfpbRow(
            cnpj=cnpj_final,
            nome_fantasia=parsed.nome_fantasia,
            nome_norm=parsed.nome_norm,
            uf=parsed.uf,
            municipio=parsed.municipio,
            municipio_norm=parsed.municipio_norm,
            bairro=parsed.bairro,
            endereco=parsed.endereco,
            cep=parsed.cep,
            telefone=parsed.telefone,
        )


__all__ = ["PfpbRow", "parse_pfpb_input"]
