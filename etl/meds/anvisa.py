"""Parser streaming do CSV aberto de medicamentos registrados da ANVISA."""

from __future__ import annotations

import csv
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from etl.common import detect_encoding_and_delimiter, normalize_text, resolve_column

csv.field_size_limit(min(sys.maxsize, 10_000_000))

ANVISA_DEFAULT_URL = "https://dados.anvisa.gov.br/dados/DADOS_ABERTOS_MEDICAMENTOS.csv"


@dataclass(frozen=True, slots=True)
class AnvisaRow:
    nome_produto: str
    nome_produto_norm: str
    principio_ativo: str
    principio_ativo_norm: str
    categoria_regulatoria: str
    categoria_norm: str
    numero_registro: str
    situacao_registro: str
    classe_terapeutica: str
    empresa_detentora: str
    data_vencimento: str


def _get(row: dict[str, str], col: str | None) -> str:
    if col is None:
        return ""
    raw = row.get(col)
    return raw.strip() if raw is not None else ""


def parse_anvisa_csv(
    path: Path,
    *,
    include_inactive: bool = False,
) -> Iterator[AnvisaRow]:
    """Lê `DADOS_ABERTOS_MEDICAMENTOS.csv` produzindo registros normalizados."""
    with path.open("rb") as raw_fh:
        sample = raw_fh.read(32_768)
    encoding, delimiter = detect_encoding_and_delimiter(sample)
    with path.open("r", encoding=encoding, newline="", errors="replace") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        if reader.fieldnames is None:
            return

        fieldmap = {normalize_text(name).replace(" ", "_"): name for name in reader.fieldnames}
        col_nome = resolve_column(fieldmap, "NOME_PRODUTO", "PRODUTO", "MEDICAMENTO")
        col_pa = resolve_column(fieldmap, "PRINCIPIO_ATIVO", "PRINCIPIO", "SUBSTANCIA")
        col_cat = resolve_column(fieldmap, "CATEGORIA_REGULATORIA", "CATEGORIA", "TIPO_MEDICAMENTO")
        col_reg = resolve_column(fieldmap, "NUMERO_REGISTRO_PRODUTO", "NUMERO_REGISTRO", "REGISTRO")
        col_sit = resolve_column(fieldmap, "SITUACAO_REGISTRO", "SITUACAO")
        col_classe = resolve_column(fieldmap, "CLASSE_TERAPEUTICA", "CLASSE")
        col_emp = resolve_column(
            fieldmap, "EMPRESA_DETENTORA_REGISTRO", "DETENTOR_REGISTRO", "EMPRESA"
        )
        col_venc = resolve_column(
            fieldmap, "DATA_VENCIMENTO_REGISTRO", "VENCIMENTO_REGISTRO", "DATA_VENCIMENTO"
        )

        for row in reader:
            nome_produto = _get(row, col_nome)
            principio_ativo = _get(row, col_pa)
            if not nome_produto and not principio_ativo:
                continue

            situacao = _get(row, col_sit)
            sit_norm = normalize_text(situacao)
            if (
                not include_inactive
                and sit_norm
                and not (sit_norm.startswith("VALID") or sit_norm.startswith("ATIV"))
            ):
                continue

            categoria = _get(row, col_cat)
            yield AnvisaRow(
                nome_produto=nome_produto,
                nome_produto_norm=normalize_text(nome_produto),
                principio_ativo=principio_ativo,
                principio_ativo_norm=normalize_text(principio_ativo),
                categoria_regulatoria=categoria,
                categoria_norm=normalize_text(categoria),
                numero_registro=_get(row, col_reg),
                situacao_registro=situacao,
                classe_terapeutica=_get(row, col_classe),
                empresa_detentora=_get(row, col_emp),
                data_vencimento=_get(row, col_venc),
            )


__all__ = ["ANVISA_DEFAULT_URL", "AnvisaRow", "parse_anvisa_csv"]
