"""Parser streaming do CNES/DataSUS (CSV ou ZIP) incluindo tipo 40 (CEO)."""

from __future__ import annotations

import csv
import io
import sys
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from etl.common import (
    IBGE_UF_BY_PREFIX,
    VALID_UFS,
    detect_encoding_and_delimiter,
    normalize_text,
    resolve_column,
)

csv.field_size_limit(min(sys.maxsize, 10_000_000))

CNES_DEFAULT_URL = (
    "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/CNES/cnes_estabelecimentos_csv.zip"
)
CNES_UBS_FALLBACK_URL = (
    "https://s3.sa-east-1.amazonaws.com/ckan.saude.gov.br/CNES/Unidades_Basicas_Saude-UBS_csv.zip"
)

# Códigos RNDS/DATASUS relevantes ao acesso do cidadão no SUS (inclui 40 — CEO).
CNES_TARGET_TYPES: dict[str, tuple[str, str]] = {
    "01": ("ubs", "Posto de Saúde"),
    "02": ("ubs", "Centro de Saúde / Unidade Básica (UBS)"),
    "04": ("policlinica", "Policlínica"),
    "05": ("hospital", "Hospital Geral"),
    "07": ("hospital", "Hospital Especializado"),
    "15": ("unidade_mista", "Unidade Mista"),
    "20": ("pronto_socorro", "Pronto Socorro Geral"),
    "21": ("pronto_socorro", "Pronto Socorro Especializado"),
    "40": ("ceo", "Centro de Especialidades Odontológicas (CEO)"),
    "43": ("farmacia_sus", "Farmácia SUS"),
    "70": ("caps", "Centro de Atenção Psicossocial (CAPS)"),
    "72": ("ubs", "Unidade de Atenção à Saúde Indígena"),
    "73": ("upa", "Pronto Atendimento / UPA"),
}


@dataclass(frozen=True, slots=True)
class CnesRow:
    co_cnes: str
    nome_fantasia: str
    nome_norm: str
    tp_unidade: str
    categoria: str
    descricao_tipo: str
    uf: str
    codigo_ibge: str
    municipio: str
    bairro: str
    logradouro: str
    numero: str
    cep_unidade: str
    telefone_unidade: str
    atende_sus: int
    latitude: float | None
    longitude: float | None


def _get(row: dict[str, str], col: str | None) -> str:
    if col is None:
        return ""
    raw = row.get(col)
    return raw.strip() if raw is not None else ""


def _parse_brazil_coord(raw_lat: str, raw_lon: str) -> tuple[float | None, float | None]:
    if not raw_lat or not raw_lon:
        return None, None
    try:
        lat = float(raw_lat.replace(",", "."))
        lon = float(raw_lon.replace(",", "."))
    except ValueError:
        return None, None
    if -34.5 <= lat <= 6.0 and -74.5 <= lon <= -32.0:
        return round(lat, 5), round(lon, 5)
    return None, None


MAX_ZIP_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024


def _pick_zip_member(zf: zipfile.ZipFile) -> str:
    csv_names = [
        name for name in zf.namelist() if name.lower().endswith(".csv") and not name.endswith("/")
    ]
    if not csv_names:
        raise ValueError("Arquivo ZIP do CNES não contém nenhum CSV.")
    for preferred in ("estabelecimento", "ubs"):
        for name in csv_names:
            if preferred in name.lower():
                return name
    return csv_names[0]


class _BoundedBinaryStream(io.RawIOBase):
    """Wrapper de leitura binária que impõe teto real de bytes descomprimidos."""

    def __init__(self, inner: IO[bytes], max_bytes: int, label: str) -> None:
        self._inner = inner
        self._max_bytes = max_bytes
        self._label = label
        self._total = 0

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        chunk = self._inner.read(size)
        if chunk:
            self._total += len(chunk)
            if self._total > self._max_bytes:
                raise ValueError(
                    f"Entrada ZIP '{self._label}' excedeu o limite real de "
                    f"{self._max_bytes} bytes descomprimidos."
                )
        return chunk


@contextmanager
def _open_binary_stream(path: Path) -> Iterator[IO[bytes]]:
    if path.suffix.lower() == ".zip" or zipfile.is_zipfile(path):
        with zipfile.ZipFile(path, "r") as zf:
            member = _pick_zip_member(zf)
            info = zf.getinfo(member)
            if info.file_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValueError(
                    f"Entrada ZIP '{member}' excede o limite de {MAX_ZIP_UNCOMPRESSED_BYTES} bytes."
                )
            with zf.open(member, "r") as member_stream:
                bounded = _BoundedBinaryStream(member_stream, MAX_ZIP_UNCOMPRESSED_BYTES, member)
                yield bounded  # type: ignore[misc]
    else:
        with path.open("rb") as raw_fh:
            yield raw_fh


def parse_cnes_input(
    path: Path,
    *,
    sus_only: bool = True,
) -> Iterator[CnesRow]:
    """Lê CSV ou ZIP oficial do CNES produzindo estabelecimentos SUS ativos (incl. CEO)."""
    with _open_binary_stream(path) as sample_stream:
        sample = sample_stream.read(32_768)
    encoding, delimiter = detect_encoding_and_delimiter(sample)

    seen_cnes: set[str] = set()
    with _open_binary_stream(path) as bin_stream:
        text_stream = io.TextIOWrapper(bin_stream, encoding=encoding, newline="", errors="replace")
        reader = csv.DictReader(text_stream, delimiter=delimiter)
        if reader.fieldnames is None:
            return

        fieldmap = {normalize_text(name).replace(" ", "_"): name for name in reader.fieldnames}
        col_cnes = resolve_column(fieldmap, "CO_CNES", "CNES", "CO_UNIDADE")
        col_nome = resolve_column(
            fieldmap, "NO_FANTASIA", "NOME_FANTASIA", "NOME", "NO_RAZAO_SOCIAL"
        )
        col_razao = resolve_column(fieldmap, "NO_RAZAO_SOCIAL", "RAZAO_SOCIAL")
        col_tipo = resolve_column(fieldmap, "TP_UNIDADE", "CO_TIPO_UNIDADE")
        col_uf = resolve_column(fieldmap, "SG_UF", "UF", "NO_UF")
        col_estado_num = resolve_column(fieldmap, "CO_ESTADO_GESTOR", "CO_UF")
        col_ibge = resolve_column(
            fieldmap, "CO_MUNICIPIO_GESTOR", "CO_IBGE", "IBGE", "CO_MUNICIPIO"
        )
        col_mun = resolve_column(fieldmap, "NO_MUNICIPIO", "MUNICIPIO")
        col_bairro = resolve_column(fieldmap, "NO_BAIRRO", "BAIRRO")
        col_logr = resolve_column(fieldmap, "NO_LOGRADOURO", "LOGRADOURO")
        col_num = resolve_column(fieldmap, "NU_ENDERECO", "NUMERO")
        col_cep = resolve_column(fieldmap, "CO_CEP", "CEP")
        col_tel = resolve_column(fieldmap, "NU_TELEFONE", "TELEFONE")
        col_lat = resolve_column(fieldmap, "NU_LATITUDE", "LATITUDE")
        col_lon = resolve_column(fieldmap, "NU_LONGITUDE", "LONGITUDE")
        col_sus = resolve_column(fieldmap, "ST_ATENDIMENTO_SUS", "IN_ATEND_SUS", "ATENDE_SUS")
        col_desab = resolve_column(fieldmap, "CO_MOTIVO_DESAB")

        is_ubs_dataset = col_tipo is None and "UBS" in path.name.upper()

        for row in reader:
            if _get(row, col_desab):
                continue

            raw_tipo = _get(row, col_tipo)
            if not raw_tipo and is_ubs_dataset:
                raw_tipo = "02"
            tp_unidade = raw_tipo.zfill(2) if raw_tipo.isdigit() else raw_tipo
            if tp_unidade not in CNES_TARGET_TYPES:
                continue

            if col_sus is None:
                # Sem coluna explícita de atendimento SUS, não incluir farmácias privadas (43).
                atende_sus = 0 if tp_unidade == "43" else 1
            else:
                sus_flag_raw = normalize_text(_get(row, col_sus))
                atende_sus = 0 if sus_flag_raw in {"N", "0", "NAO", "FALSE"} else 1
            if sus_only and not atende_sus:
                continue
            categoria, descricao_tipo = CNES_TARGET_TYPES[tp_unidade]

            co_cnes = _get(row, col_cnes)
            if not co_cnes or co_cnes in seen_cnes:
                continue

            nome_fantasia = _get(row, col_nome) or _get(row, col_razao)
            if not nome_fantasia:
                continue

            ibge_digits = "".join(ch for ch in _get(row, col_ibge) if ch.isdigit())
            codigo_ibge = ibge_digits[:6] if len(ibge_digits) >= 6 else ""

            uf = normalize_text(_get(row, col_uf))
            if uf not in VALID_UFS:
                uf_digits = "".join(ch for ch in _get(row, col_estado_num) if ch.isdigit())
                if len(uf_digits) >= 2 and uf_digits[:2] in IBGE_UF_BY_PREFIX:
                    uf = IBGE_UF_BY_PREFIX[uf_digits[:2]]
                elif len(codigo_ibge) >= 2 and codigo_ibge[:2] in IBGE_UF_BY_PREFIX:
                    uf = IBGE_UF_BY_PREFIX[codigo_ibge[:2]]
                else:
                    uf = ""
            if uf not in VALID_UFS:
                continue

            lat, lon = _parse_brazil_coord(_get(row, col_lat), _get(row, col_lon))
            seen_cnes.add(co_cnes)

            yield CnesRow(
                co_cnes=co_cnes,
                nome_fantasia=nome_fantasia,
                nome_norm=normalize_text(nome_fantasia),
                tp_unidade=tp_unidade,
                categoria=categoria,
                descricao_tipo=descricao_tipo,
                uf=uf,
                codigo_ibge=codigo_ibge,
                municipio=_get(row, col_mun),
                bairro=_get(row, col_bairro),
                logradouro=_get(row, col_logr),
                numero=_get(row, col_num),
                cep_unidade=_get(row, col_cep),
                telefone_unidade=_get(row, col_tel),
                atende_sus=atende_sus,
                latitude=lat,
                longitude=lon,
            )


__all__ = [
    "CNES_DEFAULT_URL",
    "CNES_TARGET_TYPES",
    "CNES_UBS_FALLBACK_URL",
    "CnesRow",
    "parse_cnes_input",
]
