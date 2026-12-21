"""Parser da tabela de preços CMED/ANVISA (CSV oficial e override opcional XLSX)."""

from __future__ import annotations

import csv
import importlib
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from etl.common import detect_encoding_and_delimiter, normalize_text, resolve_column
from saude_br.core.money import to_cents

csv.field_size_limit(min(sys.maxsize, 10_000_000))

CMED_DEFAULT_URL = "https://dados.anvisa.gov.br/dados/TA_PRECO_MEDICAMENTO.csv"

_PMC_COL_RE = re.compile(r"^PMC_(\d+(?:[.,]\d+)?)%?(?:_ALC)?$")


@dataclass(frozen=True, slots=True)
class CmedRow:
    substancia: str
    substancia_norm: str
    laboratorio: str
    numero_registro: str
    ean1: str
    produto: str
    produto_norm: str
    apresentacao: str
    classe_terapeutica: str
    tipo_produto: str
    pf_0_cents: int | None
    pmc_by_icms_cents: dict[str, int]
    pmvg_0_cents: int | None
    cap: bool
    confaz_87: bool
    restricao_hospitalar: bool
    tarja: str


def parse_cmed_price_cents(raw: object) -> int | None:
    """Converte preço CMED ('12,34', '1.234,56', '-', vazio) para centavos inteiros."""
    if raw is None:
        return None
    text = str(raw).strip()
    if not text or text in {"-", "N/A", "NA", "0", "0,00", "0.00"}:
        return None
    cleaned = text.replace("R$", "").replace(" ", "")
    if "," in cleaned and "." in cleaned:
        cleaned = cleaned.replace(".", "").replace(",", ".")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")
    try:
        dec = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not dec.is_finite() or dec <= 0:
        return None
    return to_cents(dec)


def _flag_yes(raw: object) -> bool:
    norm = normalize_text(str(raw) if raw is not None else "")
    return norm in {"SIM", "S", "1", "TRUE", "Y"}


def _clean_icms_key(raw_rate: str) -> str:
    norm = raw_rate.replace(",", ".")
    if "." in norm:
        stripped = norm.rstrip("0").rstrip(".")
        return stripped or "0"
    return norm


def _row_from_mapping(row: dict[str, str], fieldmap: dict[str, str]) -> CmedRow | None:
    def _val(*candidates: str) -> str:
        col = resolve_column(fieldmap, *candidates)
        if col is None:
            return ""
        v = row.get(col)
        return str(v).strip() if v is not None else ""

    substancia = _val("SUBSTANCIA", "PRINCIPIO_ATIVO")
    produto = _val("PRODUTO", "NOME_PRODUTO")
    if not substancia and not produto:
        return None

    pmc_by_icms: dict[str, int] = {}
    for norm_col, orig_col in fieldmap.items():
        if "ALC" in norm_col:
            continue
        match = _PMC_COL_RE.match(norm_col)
        if match:
            cents = parse_cmed_price_cents(row.get(orig_col))
            if cents is not None:
                pmc_by_icms[_clean_icms_key(match.group(1))] = cents

    if "0" not in pmc_by_icms:
        pmc_zero = parse_cmed_price_cents(_val("PMC_SEM_IMPOSTOS", "PMC_0%", "PMC_0"))
        if pmc_zero is not None:
            pmc_by_icms["0"] = pmc_zero

    pf_0_cents = parse_cmed_price_cents(_val("PF_SEM_IMPOSTOS", "PF_0%", "PF_0"))
    pmvg_0_cents = parse_cmed_price_cents(_val("PMVG_SEM_IMPOSTOS", "PMVG_0%", "PMVG_0"))

    return CmedRow(
        substancia=substancia,
        substancia_norm=normalize_text(substancia),
        laboratorio=_val("LABORATORIO", "EMPRESA"),
        numero_registro=_val("REGISTRO", "NUMERO_REGISTRO"),
        ean1=_val("EAN_1", "EAN1", "EAN"),
        produto=produto,
        produto_norm=normalize_text(produto),
        apresentacao=_val("APRESENTACAO"),
        classe_terapeutica=_val("CLASSE_TERAPEUTICA"),
        tipo_produto=_val("TIPO_DE_PRODUTO_(STATUS_DO_PRODUTO)", "TIPO_DE_PRODUTO", "TIPO_PRODUTO"),
        pf_0_cents=pf_0_cents,
        pmc_by_icms_cents=pmc_by_icms,
        pmvg_0_cents=pmvg_0_cents,
        cap=_flag_yes(_val("CAP")),
        confaz_87=_flag_yes(_val("CONFAZ_87")),
        restricao_hospitalar=_flag_yes(_val("RESTRICAO_HOSPITALAR")),
        tarja=_val("TARJA"),
    )


def _normalize_header(name: str) -> str:
    return normalize_text(name).replace(" ", "_").replace("-", "_")


def parse_cmed_csv(path: Path) -> Iterator[CmedRow]:
    """Lê `TA_PRECO_MEDICAMENTO.csv` em streaming."""
    with path.open("rb") as raw_fh:
        sample = raw_fh.read(32_768)
    encoding, delimiter = detect_encoding_and_delimiter(sample)
    with path.open("r", encoding=encoding, newline="", errors="replace") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        if reader.fieldnames is None:
            return
        fieldmap = {_normalize_header(name): name for name in reader.fieldnames if name}
        for row in reader:
            parsed = _row_from_mapping(row, fieldmap)
            if parsed is not None:
                yield parsed


def parse_cmed_xlsx(path: Path) -> Iterator[CmedRow]:
    """Lê planilha XLSX mensal da CMED via openpyxl (extra opcional `etl`)."""
    try:
        openpyxl: Any = importlib.import_module("openpyxl")
    except ImportError as exc:
        raise RuntimeError(
            "Para ler planilhas CMED .xlsx, instale o extra opcional: `uv sync --extra etl`."
        ) from exc

    wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
    try:
        ws = wb.active
        headers: list[str] | None = None
        fieldmap: dict[str, str] = {}
        for idx, values in enumerate(ws.iter_rows(values_only=True)):
            cells = ["" if v is None else str(v).strip() for v in values]
            if headers is None:
                joined = " ".join(_normalize_header(c) for c in cells)
                if "SUBSTANCIA" in joined and ("REGISTRO" in joined or "PRODUTO" in joined):
                    headers = cells
                    fieldmap = {_normalize_header(name): name for name in headers if name}
                elif idx > 80:
                    raise ValueError(
                        "Cabeçalho CMED (SUBSTÂNCIA / PRODUTO) não encontrado no XLSX."
                    )
                continue
            mapping = {
                headers[col_i]: cells[col_i] if col_i < len(cells) else ""
                for col_i in range(len(headers))
                if headers[col_i]
            }
            parsed = _row_from_mapping(mapping, fieldmap)
            if parsed is not None:
                yield parsed
    finally:
        wb.close()


def parse_cmed_input(path: Path) -> Iterator[CmedRow]:
    """Seleciona parser CSV ou XLSX conforme a extensão do arquivo CMED."""
    if path.suffix.lower() in {".xlsx", ".xlsm"}:
        yield from parse_cmed_xlsx(path)
    else:
        yield from parse_cmed_csv(path)


__all__ = [
    "CMED_DEFAULT_URL",
    "CmedRow",
    "parse_cmed_csv",
    "parse_cmed_input",
    "parse_cmed_price_cents",
    "parse_cmed_xlsx",
]
