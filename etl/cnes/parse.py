"""Parser streaming do CNES/DataSUS (CSV ou ZIP) incluindo CEO (40) e habilitações SUS."""

from __future__ import annotations

import codecs
import csv
import io
import re
import sys
import zipfile
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from etl.common import (
    IBGE_UF_BY_PREFIX,
    VALID_UFS,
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

# Bitflags estritos de 4 bits (uint 0..15) para habilitações especializadas SUS (WBS 7.1).
FLAG_CNES_CACON_UNACON = 1
FLAG_CNES_CER = 2
FLAG_CNES_HEMOCENTRO = 4
FLAG_CNES_CRIE = 8
MAX_HABILITACOES_MASK = (
    FLAG_CNES_CACON_UNACON | FLAG_CNES_CER | FLAG_CNES_HEMOCENTRO | FLAG_CNES_CRIE
)

HABILITACAO_FLAG_LABELS: dict[int, str] = {
    FLAG_CNES_CACON_UNACON: "cacon_unacon",
    FLAG_CNES_CER: "cer",
    FLAG_CNES_HEMOCENTRO: "hemocentro",
    FLAG_CNES_CRIE: "crie",
}

# Tabela oficial de habilitações CNES (tbHabilitacao / rlEstabSipac):
#
# 1) Atenção Oncológica — Grupo 17 (Portaria SAES/MS nº 1.399/2019; Leis 12.732/2012 e
#    13.896/2019):
#    - 1706: UNACON
#    - 1707: UNACON com Serviço de Radioterapia
#    - 1708: UNACON com Serviço de Hematologia
#    - 1709: UNACON com Serviço de Oncologia Pediátrica
#    - 1710: UNACON exclusiva de Hematologia
#    - 1711: UNACON exclusiva de Oncologia Pediátrica
#    - 1712: CACON
#    - 1713: CACON com Serviço de Oncologia Pediátrica
#    Nota de escopo: 1714 (Hospital Geral com Cirurgia Oncológica), 1715 (Serviço de
#    Radioterapia de Complexo Hospitalar) e 1716 (Serviço de Oncologia Clínica de Complexo
#    Hospitalar) são habilitações hospitalares de suporte/complementares e ficam FORA da
#    flag FLAG_CNES_CACON_UNACON para manter precisão semântica.
CACON_UNACON_HABILITACAO_CODES: frozenset[str] = frozenset(
    {"1706", "1707", "1708", "1709", "1710", "1711", "1712", "1713"}
)

# 2) Rede de Cuidados à Pessoa com Deficiência — Grupo 22 (PRC GM/MS nº 3/2017):
#    - 2208: Centro Especializado em Reabilitação (CER) II
#    - 2209: Centro Especializado em Reabilitação (CER) III
#    - 2210: Centro Especializado em Reabilitação (CER) IV
#    - 2211: Oficina Ortopédica
#    Nota de escopo: 2201..2207 representam modalidades únicas de reabilitação fora da
#    composição multiprofissional CER II-IV e permanecem escopadas separadamente (FORA
#    de FLAG_CNES_CER).
CER_HABILITACAO_CODES: frozenset[str] = frozenset({"2208", "2209", "2210", "2211"})

# 3) Hemoterapia / Hemocentros (Hemorrede Nacional — PRC GM/MS nº 5/2017):
#    Fonte primária autoritativa no CNES: TP_UNIDADE == "69" (Centro de Atenção Hemoterapia
#    e/ou Hematológica). Códigos adicionais de habilitação/serviço (rlEstabSipac /
#    rlEstabServClass) ficam vazios por padrão até conferência contra tbHabilitacao.csv e
#    tbServicoEspecializado.csv da competência mensal oficial (WBS 7.5), evitando falsos
#    positivos. Também aceitos via mapeamento explícito ou coluna textual oficial (DS_*).
HEMOCENTRO_TP_UNIDADE = "69"
HEMOCENTRO_HABILITACAO_CODES: frozenset[str] = frozenset()
HEMOCENTRO_SERVICO_CLASS_CODES: frozenset[tuple[str, str]] = frozenset()

# 4) CRIE — Centros de Referência para Imunobiológicos Especiais (PNI/MS):
#    Não há TP_UNIDADE exclusivo para CRIE no CNES (os centros costumam operar em hospitais
#    05/07, policlínicas 04, clínicas especializadas 36 ou UBS 02). Códigos numéricos
#    específicos de rlEstabSipac / rlEstabServClass devem ser conferidos contra
#    tbHabilitacao.csv e tbServicoEspecializado.csv da competência oficial (WBS 7.5) e
#    injetados via `habilitacao_code_map` / `servico_class_map`, ou identificados via
#    colunas textuais oficiais (DS_HABILITACAO / DS_SERVICO / DS_CLASSIFICACAO_SERVICO).
CRIE_HABILITACAO_CODES: frozenset[str] = frozenset()
CRIE_SERVICO_CLASS_CODES: frozenset[tuple[str, str]] = frozenset()

HABILITACAO_CODE_TO_FLAG: dict[str, int] = {
    **dict.fromkeys(CACON_UNACON_HABILITACAO_CODES, FLAG_CNES_CACON_UNACON),
    **dict.fromkeys(CER_HABILITACAO_CODES, FLAG_CNES_CER),
    **dict.fromkeys(HEMOCENTRO_HABILITACAO_CODES, FLAG_CNES_HEMOCENTRO),
    **dict.fromkeys(CRIE_HABILITACAO_CODES, FLAG_CNES_CRIE),
}

SERVICO_CLASS_TO_FLAG: dict[tuple[str, str], int] = {
    **dict.fromkeys(HEMOCENTRO_SERVICO_CLASS_CODES, FLAG_CNES_HEMOCENTRO),
    **dict.fromkeys(CRIE_SERVICO_CLASS_CODES, FLAG_CNES_CRIE),
}

# Códigos RNDS/DATASUS relevantes ao acesso do cidadão no SUS (inclui 40 CEO e 69 Hemocentro).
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
    "69": ("hemocentro", "Centro de Atenção Hemoterapia e/ou Hematológica"),
    "70": ("caps", "Centro de Atenção Psicossocial (CAPS)"),
    "72": ("ubs", "Unidade de Atenção à Saúde Indígena"),
    "73": ("upa", "Pronto Atendimento / UPA"),
}

# Tipos preservados SOMENTE quando possuem habilitação especializada SUS (habilitacoes_mask != 0).
CNES_HABILITADO_EXTRA_TYPES: dict[str, tuple[str, str]] = {
    "36": ("clinica_especializada", "Clínica / Centro de Especialidade"),
}

_CER_TEXT_RE = re.compile(r"\bCER\s+(?:II|III|IV)\b")
_CRIE_TEXT_RE = re.compile(r"\bCRIE\b")
_INACTIVE_SENTINELS: frozenset[str] = frozenset({"", "0", "000000", "00000000"})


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
    habilitacoes_mask: int = 0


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
_DEFAULT_ZIP_HINTS: tuple[str, ...] = ("estabelecimento", "ubs")
_HAB_ZIP_HINTS: tuple[str, ...] = ("sipac", "habilit", "servclass", "serv_class")


def _pick_zip_member(zf: zipfile.ZipFile, preferred_hints: tuple[str, ...]) -> str:
    csv_names = [
        name for name in zf.namelist() if name.lower().endswith(".csv") and not name.endswith("/")
    ]
    if not csv_names:
        raise ValueError("Arquivo ZIP do CNES não contém nenhum CSV.")
    for preferred in preferred_hints:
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
def _open_binary_stream(
    path: Path,
    *,
    preferred_hints: tuple[str, ...] = _DEFAULT_ZIP_HINTS,
) -> Iterator[IO[bytes]]:
    if path.suffix.lower() == ".zip" or zipfile.is_zipfile(path):
        with zipfile.ZipFile(path, "r") as zf:
            member = _pick_zip_member(zf, preferred_hints)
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


def _validate_stream_encoding(
    path: Path,
    encoding: str,
    *,
    preferred_hints: tuple[str, ...],
) -> bool:
    decoder = codecs.getincrementaldecoder(encoding)(errors="strict")
    try:
        with _open_binary_stream(path, preferred_hints=preferred_hints) as bin_stream:
            while True:
                chunk = bin_stream.read(65_536)
                if not chunk:
                    decoder.decode(b"", final=True)
                    return True
                decoder.decode(chunk, final=False)
    except UnicodeDecodeError:
        return False


def _detect_encoding_and_delimiter_strict(
    path: Path,
    *,
    preferred_hints: tuple[str, ...] = _DEFAULT_ZIP_HINTS,
) -> tuple[str, str]:
    """Detecta encoding validando o arquivo inteiro via streaming (evita ``\\ufffd``)."""
    selected_encoding = "latin-1"
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        if _validate_stream_encoding(path, encoding, preferred_hints=preferred_hints):
            selected_encoding = encoding
            break
    with _open_binary_stream(path, preferred_hints=preferred_hints) as bin_stream:
        text_stream = io.TextIOWrapper(
            bin_stream, encoding=selected_encoding, errors="strict", newline=""
        )
        header = text_stream.readline()
    delimiter = ";" if header.count(";") >= header.count(",") else ","
    return selected_encoding, delimiter


def normalize_cnes_key(raw: str, *, is_co_unidade: bool = False) -> str | None:
    """Normaliza ``CO_CNES`` (1..7 dígitos) ou ``CO_UNIDADE`` (13 dígitos IBGE+CNES)."""
    cleaned = raw.strip()
    if not cleaned or not cleaned.isascii() or not cleaned.isdigit():
        return None
    if is_co_unidade:
        if len(cleaned) == 13:
            return cleaned[-7:]
        if 1 <= len(cleaned) <= 7:
            return cleaned.zfill(7)
        return None
    if 1 <= len(cleaned) <= 7:
        return cleaned.zfill(7)
    return None


def _match_habilitacao_text(text: str) -> int:
    if not text:
        return 0
    norm = normalize_text(text)
    mask = 0
    if "CACON" in norm or "UNACON" in norm:
        mask |= FLAG_CNES_CACON_UNACON
    if (
        "CENTRO ESPECIALIZADO EM REABILITACAO" in norm
        or "OFICINA ORTOPEDICA" in norm
        or _CER_TEXT_RE.search(norm)
    ):
        mask |= FLAG_CNES_CER
    if "HEMOCENTRO" in norm or "HEMOTERAPIA" in norm:
        mask |= FLAG_CNES_HEMOCENTRO
    if "IMUNOBIOLOGICOS ESPECIAIS" in norm or _CRIE_TEXT_RE.search(norm):
        mask |= FLAG_CNES_CRIE
    return mask


def _is_disabled_row(
    row: dict[str, str],
    desab_cols: tuple[str | None, ...],
) -> bool:
    for col in desab_cols:
        if col is None:
            continue
        val = _get(row, col)
        if val not in _INACTIVE_SENTINELS:
            return True
    return False


def _validate_mask_value(mask: int) -> int:
    if type(mask) is not int or mask < 0 or mask > MAX_HABILITACOES_MASK:
        raise ValueError(
            f"Máscara de habilitações CNES inválida: {mask!r}. "
            f"Esperado inteiro estrito entre 0 e {MAX_HABILITACOES_MASK}."
        )
    return mask


def parse_cnes_habilitacoes_input(
    path: Path,
    *,
    habilitacao_code_map: Mapping[str, int] | None = None,
    servico_class_map: Mapping[tuple[str, str], int] | None = None,
) -> dict[str, int]:
    """Lê CSV ou ZIP de habilitações/serviços CNES e retorna ``{cnes_7d: mask_4bit}``."""
    hab_map = HABILITACAO_CODE_TO_FLAG if habilitacao_code_map is None else habilitacao_code_map
    svc_map = SERVICO_CLASS_TO_FLAG if servico_class_map is None else servico_class_map

    norm_hab_map: dict[str, int] = {
        str(k).strip().zfill(4): _validate_mask_value(v) for k, v in hab_map.items()
    }
    norm_svc_map: dict[tuple[str, str], int] = {
        (str(s).strip().zfill(3), str(c).strip().zfill(3)): _validate_mask_value(v)
        for (s, c), v in svc_map.items()
    }

    encoding, delimiter = _detect_encoding_and_delimiter_strict(
        path, preferred_hints=_HAB_ZIP_HINTS
    )
    result: dict[str, int] = {}

    with _open_binary_stream(path, preferred_hints=_HAB_ZIP_HINTS) as bin_stream:
        text_stream = io.TextIOWrapper(bin_stream, encoding=encoding, newline="", errors="strict")
        reader = csv.DictReader(text_stream, delimiter=delimiter)
        if reader.fieldnames is None:
            return {}

        fieldmap = {normalize_text(name).replace(" ", "_"): name for name in reader.fieldnames}
        col_cnes = resolve_column(fieldmap, "CO_CNES", "CNES")
        col_unidade = resolve_column(fieldmap, "CO_UNIDADE")
        col_hab = resolve_column(fieldmap, "CO_CODIGO_GRUPO", "CO_HABILITACAO")
        col_serv = resolve_column(fieldmap, "CO_SERVICO")
        col_class = resolve_column(fieldmap, "CO_CLASSIFICACAO_SERVICO", "CO_CLASSIFICACAO")
        col_desab = resolve_column(fieldmap, "CO_MOTIVO_DESAB")
        col_dt_desab = resolve_column(fieldmap, "DT_DESABILITACAO")
        col_comp_fin = resolve_column(
            fieldmap, "COMPETENCIA_FINAL", "DT_COMPETENCIA_FINAL", "NU_COMPETENCIA_FINAL"
        )
        col_ds_hab = resolve_column(fieldmap, "DS_HABILITACAO", "NO_HABILITACAO")
        col_ds_serv = resolve_column(fieldmap, "DS_SERVICO", "NO_SERVICO")
        col_ds_class = resolve_column(
            fieldmap, "DS_CLASSIFICACAO_SERVICO", "NO_CLASSIFICACAO_SERVICO"
        )
        desab_cols = (col_desab, col_dt_desab, col_comp_fin)

        for row in reader:
            if _is_disabled_row(row, desab_cols):
                continue

            cnes_key: str | None = None
            raw_cnes = _get(row, col_cnes)
            if raw_cnes:
                cnes_key = normalize_cnes_key(raw_cnes, is_co_unidade=False)
            elif col_unidade is not None:
                cnes_key = normalize_cnes_key(_get(row, col_unidade), is_co_unidade=True)
            if cnes_key is None:
                continue

            row_mask = 0
            raw_hab = _get(row, col_hab)
            if raw_hab and raw_hab.isascii() and raw_hab.isdigit() and len(raw_hab) <= 4:
                row_mask |= norm_hab_map.get(raw_hab.zfill(4), 0)

            raw_serv = _get(row, col_serv)
            raw_class = _get(row, col_class)
            if (
                raw_serv
                and raw_class
                and raw_serv.isascii()
                and raw_class.isascii()
                and raw_serv.isdigit()
                and raw_class.isdigit()
                and len(raw_serv) <= 3
                and len(raw_class) <= 3
            ):
                row_mask |= norm_svc_map.get((raw_serv.zfill(3), raw_class.zfill(3)), 0)

            if row_mask == 0:
                for ds_col in (col_ds_hab, col_ds_serv, col_ds_class):
                    if ds_col is not None:
                        row_mask |= _match_habilitacao_text(_get(row, ds_col))

            if row_mask:
                result[cnes_key] = _validate_mask_value(result.get(cnes_key, 0) | row_mask)

    return result


def parse_cnes_input(
    path: Path,
    *,
    sus_only: bool = True,
    habilitacoes_map: Mapping[str, int] | None = None,
) -> Iterator[CnesRow]:
    """Lê CSV ou ZIP oficial do CNES produzindo estabelecimentos SUS ativos (incl. habilitados)."""
    norm_hab_lookup: dict[str, int] = {}
    if habilitacoes_map is not None:
        for raw_k, raw_v in habilitacoes_map.items():
            key = normalize_cnes_key(str(raw_k), is_co_unidade=True)
            if key is None:
                continue
            mask_val = _validate_mask_value(raw_v)
            if mask_val:
                norm_hab_lookup[key] = norm_hab_lookup.get(key, 0) | mask_val

    encoding, delimiter = _detect_encoding_and_delimiter_strict(path)

    seen_cnes: set[str] = set()
    with _open_binary_stream(path) as bin_stream:
        text_stream = io.TextIOWrapper(bin_stream, encoding=encoding, newline="", errors="strict")
        reader = csv.DictReader(text_stream, delimiter=delimiter)
        if reader.fieldnames is None:
            return

        fieldmap = {normalize_text(name).replace(" ", "_"): name for name in reader.fieldnames}
        col_cnes = resolve_column(fieldmap, "CO_CNES", "CNES", "CO_UNIDADE")
        is_unidade_fallback = col_cnes is not None and (
            normalize_text(col_cnes).replace(" ", "_") == "CO_UNIDADE"
        )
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

            co_cnes = _get(row, col_cnes)
            if not co_cnes or co_cnes in seen_cnes:
                continue

            join_key = normalize_cnes_key(co_cnes, is_co_unidade=is_unidade_fallback)
            habilitacoes_mask = norm_hab_lookup.get(join_key, 0) if join_key is not None else 0
            if tp_unidade == HEMOCENTRO_TP_UNIDADE:
                habilitacoes_mask |= FLAG_CNES_HEMOCENTRO
            habilitacoes_mask = _validate_mask_value(habilitacoes_mask)

            if tp_unidade in CNES_TARGET_TYPES:
                categoria, descricao_tipo = CNES_TARGET_TYPES[tp_unidade]
            elif habilitacoes_mask != 0:
                if tp_unidade in CNES_HABILITADO_EXTRA_TYPES:
                    categoria, descricao_tipo = CNES_HABILITADO_EXTRA_TYPES[tp_unidade]
                else:
                    categoria = "policlinica"
                    descricao_tipo = f"Estabelecimento SUS Habilitado (Tipo {tp_unidade})"
            else:
                continue

            if col_sus is None:
                # Sem coluna explícita de atendimento SUS, não incluir farmácias privadas (43).
                atende_sus = 0 if tp_unidade == "43" else 1
            else:
                sus_flag_raw = normalize_text(_get(row, col_sus))
                atende_sus = 0 if sus_flag_raw in {"N", "0", "NAO", "FALSE"} else 1
            if sus_only and not atende_sus:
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
                habilitacoes_mask=habilitacoes_mask,
            )


__all__ = [
    "CACON_UNACON_HABILITACAO_CODES",
    "CER_HABILITACAO_CODES",
    "CNES_DEFAULT_URL",
    "CNES_HABILITADO_EXTRA_TYPES",
    "CNES_TARGET_TYPES",
    "CNES_UBS_FALLBACK_URL",
    "CRIE_HABILITACAO_CODES",
    "CRIE_SERVICO_CLASS_CODES",
    "FLAG_CNES_CACON_UNACON",
    "FLAG_CNES_CER",
    "FLAG_CNES_CRIE",
    "FLAG_CNES_HEMOCENTRO",
    "HABILITACAO_CODE_TO_FLAG",
    "HABILITACAO_FLAG_LABELS",
    "HEMOCENTRO_HABILITACAO_CODES",
    "HEMOCENTRO_SERVICO_CLASS_CODES",
    "HEMOCENTRO_TP_UNIDADE",
    "MAX_HABILITACOES_MASK",
    "SERVICO_CLASS_TO_FLAG",
    "CnesRow",
    "normalize_cnes_key",
    "parse_cnes_habilitacoes_input",
    "parse_cnes_input",
]
