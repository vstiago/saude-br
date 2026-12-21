"""Parser streaming do Rol de Procedimentos ANS (Anexo I) e TUSS Tabela 22."""

from __future__ import annotations

import csv
import importlib
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

from etl.common import detect_encoding_and_delimiter, normalize_text, resolve_column

csv.field_size_limit(min(sys.maxsize, 10_000_000))

CANONICAL_SEGMENTACOES: tuple[str, ...] = ("AMB", "HCO", "HSO", "OD", "REF", "PAC")
_DIGITS_RE = re.compile(r"\D+")
_DUT_NUM_RE = re.compile(r"\d+(?:\.\d+)?")


@dataclass(frozen=True, slots=True)
class RolAnsRow:
    codigo_tuss: str
    procedimento: str
    procedimento_norm: str
    segmentacoes: tuple[str, ...]
    dut: str
    grupo: str
    subgrupo: str
    vigencia: str
    rn_alteracao: str


def _get(row: dict[str, str], col: str | None) -> str:
    if col is None:
        return ""
    raw = row.get(col)
    return raw.strip() if raw is not None else ""


def _digits(value: str) -> str:
    return _DIGITS_RE.sub("", value)


def _normalize_tuss(raw: str) -> str:
    digits = _digits(raw)
    if not digits:
        return ""
    if len(digits) <= 8:
        return digits.zfill(8)
    return digits[:8]


def _format_xlsx_cell(val: object) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    if isinstance(val, bool):
        return str(val)
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


_FALSY_TOKENS = {"NAO", "N", "NO", "NA", "N/A", "FALSE", "0", "-", "SEM DUT"}


def _is_truthy_seg(raw: str) -> bool:
    norm = normalize_text(raw)
    if not norm:
        return False
    return norm not in _FALSY_TOKENS


def _extract_dut(raw: str) -> str:
    clean = raw.strip()
    if not clean:
        return ""
    norm = normalize_text(clean)
    if norm in _FALSY_TOKENS:
        return ""
    nums = _DUT_NUM_RE.findall(clean)
    return ", ".join(dict.fromkeys(nums)) if nums else clean[:32]


def _iter_raw_rows(path: Path) -> Iterator[dict[str, str]]:
    suffix = path.suffix.lower()
    if suffix == ".xlsx":
        openpyxl: Any = importlib.import_module("openpyxl")
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            ws = wb.active
            if ws is None:
                return
            header: list[str] | None = None
            for raw_vals in ws.iter_rows(values_only=True):
                vals = [_format_xlsx_cell(v) for v in raw_vals]
                if not any(vals):
                    continue
                if header is None:
                    header = vals
                    continue
                yield {
                    header[idx]: vals[idx] if idx < len(vals) else ""
                    for idx in range(len(header))
                    if header[idx]
                }
        finally:
            wb.close()
        return

    if suffix in {".xls", ".xlsm"}:
        raise ValueError(
            f"Formato ANS/TUSS legado '{suffix}' não é suportado diretamente; "
            "converta ou forneça um arquivo .xlsx ou .csv."
        )

    raw_sample = path.read_bytes()[:65_536]
    encoding, delimiter = detect_encoding_and_delimiter(raw_sample)
    with path.open("r", encoding=encoding, newline="", errors="replace") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        for row in reader:
            cleaned = {k: (v or "") for k, v in row.items() if k is not None}
            if any(v.strip() for v in cleaned.values()):
                yield cleaned


def _build_fieldmap(headers: list[str]) -> dict[str, str]:
    fmap: dict[str, str] = {}
    for h in headers:
        norm = normalize_text(h)
        if norm:
            fmap.setdefault(norm, h)
            fmap.setdefault(norm.replace(" ", "_"), h)
    return fmap


def parse_tuss_tabela22(path: Path) -> dict[str, str]:
    """Lê TUSS Tabela 22 (CSV/XLSX) e mapeia procedimento normalizado -> código TUSS (8 dígitos)."""
    mapping: dict[str, str] = {}
    cols: tuple[str | None, str | None] | None = None
    for row in _iter_raw_rows(path):
        if cols is None:
            fmap = _build_fieldmap(list(row.keys()))
            code_col = resolve_column(
                fmap,
                "CODIGO DO TERMO",
                "CODIGO TUSS",
                "COD_TUSS",
                "TUSS",
                "CODIGO",
            )
            term_col = resolve_column(
                fmap,
                "TERMO",
                "DESCRICAO",
                "PROCEDIMENTO",
                "NOME DO PROCEDIMENTO",
            )
            cols = (code_col, term_col)
        code_raw = _normalize_tuss(_get(row, cols[0]))
        term_norm = normalize_text(_get(row, cols[1]))
        if code_raw and term_norm and term_norm not in mapping:
            mapping[term_norm] = code_raw
    return mapping


def _resolve_rol_columns(fmap: dict[str, str]) -> dict[str, str | None]:
    return {
        "tuss": resolve_column(
            fmap,
            "CODIGO TUSS",
            "COD_TUSS",
            "TUSS",
            "CODIGO DO PROCEDIMENTO",
            "CODIGO",
        ),
        "proc": resolve_column(
            fmap,
            "PROCEDIMENTO",
            "DESCRICAO",
            "NOME DO PROCEDIMENTO",
            "EVENTO",
        ),
        "dut": resolve_column(fmap, "DUT", "DIRETRIZ DE UTILIZACAO", "COD_DUT"),
        "grupo": resolve_column(fmap, "GRUPO", "CAPITULO"),
        "subgrupo": resolve_column(fmap, "SUBGRUPO", "SUB_GRUPO"),
        "vigencia": resolve_column(fmap, "VIGENCIA", "DATA VIGENCIA", "INICIO VIGENCIA"),
        "rn": resolve_column(fmap, "RN (ALTERACAO)", "RN_ALTERACAO", "RN", "RESOLUCAO"),
        "seg_list": resolve_column(fmap, "SEGMENTACOES", "SEGMENTACAO", "COBERTURA"),
        "AMB": resolve_column(fmap, "AMB", "AMBULATORIAL"),
        "HCO": resolve_column(fmap, "HCO", "HOSPITALAR COM OBSTETRICIA"),
        "HSO": resolve_column(fmap, "HSO", "HOSPITALAR SEM OBSTETRICIA"),
        "OD": resolve_column(fmap, "OD", "ODONTOLOGICA", "ODONTO"),
        "REF": resolve_column(fmap, "REF", "PLANO REFERENCIA", "REFERENCIA"),
        "PAC": resolve_column(fmap, "PAC", "PROCEDIMENTO DE ALTA COMPLEXIDADE"),
    }


def _extract_segmentacoes(row: dict[str, str], cols: dict[str, str | None]) -> tuple[str, ...]:
    found: list[str] = []
    for seg in CANONICAL_SEGMENTACOES:
        if _is_truthy_seg(_get(row, cols[seg])):
            found.append(seg)
    seg_list_raw = _get(row, cols["seg_list"])
    if seg_list_raw:
        for token in re.split(r"[,;/|\s]+", seg_list_raw.upper()):
            if token in CANONICAL_SEGMENTACOES and token not in found:
                found.append(token)
    return tuple(found)


def parse_rol_ans_input(
    rol_path: Path,
    *,
    tuss_path: Path | None = None,
) -> Iterator[RolAnsRow]:
    """Itera registros únicos do Rol ANS Anexo I (enriquecidos com TUSS Tabela 22 opcional)."""
    tuss_map = parse_tuss_tabela22(tuss_path) if tuss_path is not None else {}
    cols: dict[str, str | None] | None = None
    seen: set[tuple[str, str]] = set()

    for row in _iter_raw_rows(rol_path):
        if cols is None:
            cols = _resolve_rol_columns(_build_fieldmap(list(row.keys())))
            if cols["proc"] is None:
                raise ValueError("Coluna de procedimento não localizada no arquivo do Rol ANS.")

        proc = " ".join(_get(row, cols["proc"]).split())
        if not proc:
            continue
        proc_norm = normalize_text(proc)
        if not proc_norm:
            continue

        tuss = _normalize_tuss(_get(row, cols["tuss"]))
        if not tuss and proc_norm in tuss_map:
            tuss = tuss_map[proc_norm]

        dedup_key = (tuss, proc_norm)
        if dedup_key in seen:
            continue
        seen.add(dedup_key)

        yield RolAnsRow(
            codigo_tuss=tuss,
            procedimento=proc,
            procedimento_norm=proc_norm,
            segmentacoes=_extract_segmentacoes(row, cols),
            dut=_extract_dut(_get(row, cols["dut"])),
            grupo=" ".join(_get(row, cols["grupo"]).split()),
            subgrupo=" ".join(_get(row, cols["subgrupo"]).split()),
            vigencia=_get(row, cols["vigencia"]),
            rn_alteracao=_get(row, cols["rn"]),
        )


__all__ = [
    "CANONICAL_SEGMENTACOES",
    "RolAnsRow",
    "parse_rol_ans_input",
    "parse_tuss_tabela22",
]
