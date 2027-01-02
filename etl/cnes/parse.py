"""Parser streaming do CNES/DataSUS (CSV ou ZIP) incluindo CEO (40) e habilitações SUS."""

from __future__ import annotations

import codecs
import csv
import io
import re
import sys
import zipfile
from collections import Counter
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import IO

from etl.cnes.municipios import IbgeMunicipio, load_ibge_municipios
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
# 1) Atenção Oncológica - Grupo 17 (Portaria SAES/MS nº 1.399/2019; Leis 12.732/2012 e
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

# 2) Rede de Cuidados à Pessoa com Deficiência - Grupo 22 (PRC GM/MS nº 3/2017):
#    - 2208: Centro Especializado em Reabilitação (CER) II
#    - 2209: Centro Especializado em Reabilitação (CER) III
#    - 2210: Centro Especializado em Reabilitação (CER) IV
#    - 2211: Oficina Ortopédica (componente da Rede CER; distinguir em rótulos/UI de WBS 7.5)
#    Nota de escopo: 2201..2207 representam modalidades únicas de reabilitação fora da
#    composição multiprofissional CER II-IV e permanecem escopadas separadamente (FORA
#    de FLAG_CNES_CER).
CER_HABILITACAO_CODES: frozenset[str] = frozenset({"2208", "2209", "2210", "2211"})

# 3) Hemoterapia / Hemocentros (Hemorrede Nacional - PRC GM/MS nº 5/2017):
#    Fonte primária autoritativa no CNES: TP_UNIDADE == "69" (Centro de Atenção Hemoterapia
#    e/ou Hematológica).
#    Serviço/Classificação oficial complementar (rlEstabServClass / CNES Serv. 128/001):
#    - ("128", "001"): SERVICO DE HEMOTERAPIA / PROCEDIMENTOS DESTINADOS A OBTENCAO DO
#      SANGUE P/ FINS DE ASSISTENCIA (coleta/obtenção de sangue).
#    Nota de escopo: permanecem explicitamente FORA de FLAG_CNES_HEMOCENTRO:
#    - ("128", "002"): diagnóstico em hemoterapia;
#    - ("128", "003"): procedimentos especiais em hemoterapia;
#    - ("128", "004"): medicina transfusional hospitalar.
#    Códigos adicionais de habilitação (rlEstabSipac) seguem vazios até conferência formal.
HEMOCENTRO_TP_UNIDADE = "69"
HEMOCENTRO_HABILITACAO_CODES: frozenset[str] = frozenset()
HEMOCENTRO_SERVICO_CLASS_CODES: frozenset[tuple[str, str]] = frozenset({("128", "001")})

# 4) CRIE / CIIE - Centros de Referência para Imunobiológicos Especiais (PNI/MS):
#    Não há TP_UNIDADE exclusivo para CRIE no CNES (os centros costumam operar em hospitais
#    05/07, policlínicas 04, clínicas especializadas 36 ou UBS 02).
#    Serviço/Classificação oficial (Portaria GM/MS nº 6.623, de 14/02/2025, e
#    Nota Técnica nº 87/2025-CGICI/DPNI/SVSA/MS):
#    - ("174", "002"): IMUNIZACAO / GRUPOS ESPECIAIS (CRIE / CIIE).
#    Nota de escopo: ("174", "001") (Indivíduos em Geral — salas de vacina comuns) permanece
#    explicitamente FORA de FLAG_CNES_CRIE. Fallback textual permanece restrito às colunas
#    canônicas DS_* (nunca NO_FANTASIA).
CRIE_HABILITACAO_CODES: frozenset[str] = frozenset()
CRIE_SERVICO_CLASS_CODES: frozenset[tuple[str, str]] = frozenset({("174", "002")})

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
# Estruturas logísticas / armazenamento sem atendimento ao cidadão excluídas do fallback
# servico_habilitado (ex.: 84 = Central de Abastecimento / Rede de Frio).
CNES_EXCLUDED_FALLBACK_TYPES: frozenset[str] = frozenset({"84"})

# Regexes canônicas estritas para descrições oficiais CNES (sem match de verbo/marca).
_CACON_TEXT_RE = re.compile(
    r"^(?:CACON|UNACON)\b|"
    r"(?:CENTRO|UNIDADE) DE ASSISTENCIA DE ALTA COMPLEXIDADE EM ONCOLOGIA\b"
)
_CER_TEXT_RE = re.compile(
    r"\bCER[\s-]*(?:II|III|IV|2|3|4)\b|"
    r"\bCENTRO ESPECIALIZADO EM REABILITACAO\b|"
    r"\bOFICINA ORTOPEDICA\b"
)
_HEMO_TEXT_RE = re.compile(
    r"^(?:HEMOCENTRO|HEMONUCLEO|CENTRO DE HEMOTERAPIA|"
    r"SERVICO DE HEMOTERAPIA|BANCO DE SANGUE|NUCLEO DE HEMOTERAPIA)\b"
)
_CRIE_TEXT_RE = re.compile(
    r"CENTRO DE REFERENCIA (?:PARA|DE) IMUNOBIOLOGICOS ESPECIAIS\b|"
    r"\bIMUNOBIOLOGICOS ESPECIAIS\b|"
    r"^CRIE(?:\s*[-/]|$)"
)

_DASH_TRANSLATION = str.maketrans({"\u2013": "-", "\u2014": "-", "\u2212": "-"})

_INACTIVE_SENTINELS: frozenset[str] = frozenset(
    {
        "",
        "0",
        "00",
        "0000",
        "000000",
        "00/0000",
        "0000-00",
        "00000000",
        "00/00/0000",
        "0000-00-00",
        "NA",
        "N/A",
        "-",
    }
)
# Sentinelas de "sem data de encerramento" aceitas APENAS em colunas de competência final
# (ex.: CMTP_FIM em rlEstabSipac). Nunca tratar como ativas em CO_MOTIVO_DESAB/DT_DESABILITACAO.
_ACTIVE_COMP_FIM_SENTINELS: frozenset[str] = frozenset({"999999", "99/9999", "9999-99"})
_INACTIVE_STATUS_VALUES: frozenset[str] = frozenset({"N", "0", "NAO", "FALSE"})
_COMP_YYYYMM_RE = re.compile(r"\A(\d{6})\Z", re.ASCII)
_COMP_YYYY_MM_RE = re.compile(r"\A(\d{4})-(\d{2})\Z", re.ASCII)
_COMP_MM_YYYY_RE = re.compile(r"\A(\d{2})/(\d{4})\Z", re.ASCII)
_DATE_BR_RE = re.compile(r"\A(\d{2})/(\d{2})/(\d{4})\Z", re.ASCII)
_DATE_ISO_RE = re.compile(r"\A(\d{4})-(\d{2})-(\d{2})\Z", re.ASCII)
_DATE_COMPACT_RE = re.compile(r"\A(\d{4})(\d{2})(\d{2})\Z", re.ASCII)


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
MAX_ZIP_COMPRESSION_RATIO = 200
_ZIP_BOMB_MIN_BYTES = 16 * 1024 * 1024
_DEFAULT_ZIP_HINTS: tuple[str, ...] = ("estabelecimento", "ubs")
_HAB_ZIP_HINTS: tuple[str, ...] = ("sipac", "habilit", "servclass", "serv_class")
_HAB_RELATION_MEMBER_TOKENS: tuple[str, ...] = (
    "rlestabsipac",
    "rlestabhabilit",
    "rlestabservclass",
    "rlestabserv_class",
)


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


def _select_habilitacoes_zip_members(zf: zipfile.ZipFile) -> list[str]:
    """Seleciona todos os CSVs relacionais de habilitações/serviços (ignora tabelas ``tb*``).

    Em ``BASE_DE_DADOS_CNES_AAAAMM.ZIP``, CACON/UNACON e CER ficam em ``rlEstabSipac`` enquanto
    CRIE (174/002) e Hemocentro (128/001) ficam em ``rlEstabServClass``.
    """
    csv_names = [
        name for name in zf.namelist() if name.lower().endswith(".csv") and not name.endswith("/")
    ]
    if not csv_names:
        raise ValueError("Arquivo ZIP do CNES não contém nenhum CSV.")
    selected: list[str] = []
    for name in sorted(csv_names):
        base = name.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if base.startswith("tb"):
            continue
        if any(token in base for token in _HAB_RELATION_MEMBER_TOKENS):
            selected.append(name)
    if selected:
        return selected
    raise ValueError(
        "Arquivo ZIP do CNES não contém CSV relacional de habilitações/serviços "
        "(rlEstabSipac / rlEstabHabilit / rlEstabServClass). Tabelas tb* são rejeitadas (Zero-PII)."
    )


class _DecompressBudget:
    """Contador acumulado de bytes descomprimidos entre múltiplos membros ZIP."""

    def __init__(self, max_bytes: int) -> None:
        self.max_bytes = max_bytes
        self.total = 0

    def consume(self, size: int, label: str) -> None:
        self.total += size
        if self.total > self.max_bytes:
            raise ValueError(
                f"Leitura ZIP acumulada (incluindo '{label}') excedeu o limite real de "
                f"{self.max_bytes} bytes descomprimidos."
            )


class _BoundedBinaryStream(io.RawIOBase):
    """Wrapper de leitura binária com teto individual, acumulado e razão de compressão."""

    def __init__(
        self,
        inner: IO[bytes],
        max_bytes: int,
        label: str,
        *,
        compressed_size: int = 0,
        budget: _DecompressBudget | None = None,
    ) -> None:
        self._inner = inner
        self._max_bytes = max_bytes
        self._label = label
        self._compressed_size = compressed_size
        self._budget = budget
        self._total = 0

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        chunk = self._inner.read(size)
        if chunk:
            chunk_len = len(chunk)
            self._total += chunk_len
            if self._total > self._max_bytes:
                raise ValueError(
                    f"Entrada ZIP '{self._label}' excedeu o limite real de "
                    f"{self._max_bytes} bytes descomprimidos."
                )
            if (
                self._compressed_size > 0
                and self._total >= _ZIP_BOMB_MIN_BYTES
                and self._total > self._compressed_size * MAX_ZIP_COMPRESSION_RATIO
            ):
                raise ValueError(
                    f"Entrada ZIP '{self._label}' excedeu a razão máxima de compressão "
                    f"({MAX_ZIP_COMPRESSION_RATIO}:1)."
                )
            if self._budget is not None:
                self._budget.consume(chunk_len, self._label)
        return chunk


@contextmanager
def _open_binary_stream(
    path: Path,
    *,
    preferred_hints: tuple[str, ...] = _DEFAULT_ZIP_HINTS,
    member_name: str | None = None,
    budget: _DecompressBudget | None = None,
) -> Iterator[IO[bytes]]:
    if path.suffix.lower() == ".zip" or zipfile.is_zipfile(path):
        with zipfile.ZipFile(path, "r") as zf:
            member = (
                member_name if member_name is not None else _pick_zip_member(zf, preferred_hints)
            )
            info = zf.getinfo(member)
            if info.file_size > MAX_ZIP_UNCOMPRESSED_BYTES:
                raise ValueError(
                    f"Entrada ZIP '{member}' excede o limite de {MAX_ZIP_UNCOMPRESSED_BYTES} bytes."
                )
            if (
                info.compress_size > 0
                and info.file_size >= _ZIP_BOMB_MIN_BYTES
                and info.file_size > info.compress_size * MAX_ZIP_COMPRESSION_RATIO
            ):
                raise ValueError(
                    f"Entrada ZIP '{member}' excede a razão máxima de compressão "
                    f"({MAX_ZIP_COMPRESSION_RATIO}:1)."
                )
            with zf.open(member, "r") as member_stream:
                bounded = _BoundedBinaryStream(
                    member_stream,
                    MAX_ZIP_UNCOMPRESSED_BYTES,
                    member,
                    compressed_size=info.compress_size,
                    budget=budget,
                )
                yield bounded  # type: ignore[misc]
    else:
        with path.open("rb") as raw_fh:
            yield raw_fh


def _detect_encoding_and_delimiter_strict(
    path: Path,
    *,
    preferred_hints: tuple[str, ...] = _DEFAULT_ZIP_HINTS,
    member_name: str | None = None,
    budget: _DecompressBudget | None = None,
) -> tuple[str, str]:
    """Detecta encoding em passe único (utf-8-sig -> cp1252 -> latin-1) e delimitador.

    Percorre o membro completo em streaming para não classificar erroneamente como UTF-8 um
    arquivo que começa em ASCII puro e contém bytes cp1252/latin-1 apenas no final.
    """
    candidates: list[tuple[str, codecs.IncrementalDecoder]] = [
        ("utf-8-sig", codecs.getincrementaldecoder("utf-8-sig")(errors="strict")),
        ("cp1252", codecs.getincrementaldecoder("cp1252")(errors="strict")),
    ]
    header_bytes = bytearray()
    header_done = False

    with _open_binary_stream(
        path, preferred_hints=preferred_hints, member_name=member_name, budget=budget
    ) as bin_stream:
        while True:
            chunk = bin_stream.read(65_536)
            if not chunk:
                break
            if not header_done:
                nl_idx = chunk.find(b"\n")
                if nl_idx >= 0:
                    header_bytes.extend(chunk[: nl_idx + 1])
                    header_done = True
                elif len(header_bytes) < 65_536:
                    header_bytes.extend(chunk[: 65_536 - len(header_bytes)])
            alive: list[tuple[str, codecs.IncrementalDecoder]] = []
            for enc, decoder in candidates:
                try:
                    decoder.decode(chunk, final=False)
                    alive.append((enc, decoder))
                except UnicodeDecodeError:
                    continue
            candidates = alive
            if not candidates and header_done:
                break

    selected_encoding = "latin-1"
    for enc, decoder in candidates:
        try:
            decoder.decode(b"", final=True)
            selected_encoding = enc
            break
        except UnicodeDecodeError:
            continue

    header = bytes(header_bytes).decode(selected_encoding, errors="replace")
    delimiter = ";" if header.count(";") >= header.count(",") else ","
    return selected_encoding, delimiter


def normalize_cnes_key(raw: str, *, is_co_unidade: bool = False) -> str | None:
    """Normaliza ``CO_CNES`` (1..7 dígitos) ou ``CO_UNIDADE`` (13 dígitos IBGE+CNES)."""
    cleaned = raw.strip()
    if not cleaned or not cleaned.isascii() or not cleaned.isdigit():
        return None
    if is_co_unidade:
        if len(cleaned) == 13:
            key = cleaned[-7:]
        elif 1 <= len(cleaned) <= 7:
            key = cleaned.zfill(7)
        else:
            return None
    elif 1 <= len(cleaned) <= 7:
        key = cleaned.zfill(7)
    else:
        return None
    if int(key) == 0:
        return None
    return key


def _normalize_for_hab_text(text: str) -> str:
    return normalize_text(text.translate(_DASH_TRANSLATION))


def _match_habilitacao_text(text: str) -> int:
    if not text:
        return 0
    # Preserva separadores '-' para distinguir "CER-II" e "^CRIE-" antes de normalize_text.
    cleaned = " ".join(text.translate(_DASH_TRANSLATION).upper().split())
    norm = _normalize_for_hab_text(text)
    mask = 0
    if _CACON_TEXT_RE.search(norm):
        mask |= FLAG_CNES_CACON_UNACON
    if _CER_TEXT_RE.search(cleaned) or _CER_TEXT_RE.search(norm):
        mask |= FLAG_CNES_CER
    if _HEMO_TEXT_RE.search(norm):
        mask |= FLAG_CNES_HEMOCENTRO
    if _CRIE_TEXT_RE.search(cleaned) or _CRIE_TEXT_RE.search(norm):
        mask |= FLAG_CNES_CRIE
    return mask


def _is_disabled_value(raw: str) -> bool:
    return raw.strip().upper() not in _INACTIVE_SENTINELS


def _resolve_reference_competencia(reference_competencia: str | None) -> str:
    if reference_competencia is None:
        return datetime.now(tz=UTC).strftime("%Y%m")
    norm = _parse_competencia_yyyymm(reference_competencia)
    if norm is None:
        raise ValueError(
            f"reference_competencia inválida: {reference_competencia!r}. Use YYYYMM ou YYYY-MM."
        )
    return norm


def _valid_year_month(year: int, month: int) -> bool:
    return 1900 <= year <= 2199 and 1 <= month <= 12


def _parse_competencia_yyyymm(raw: str) -> str | None:
    """Aceita ``YYYYMM``, ``MMYYYY``, ``YYYY-MM`` e ``MM/YYYY`` (anos 1900-2199)."""
    cleaned = raw.strip()
    if _COMP_YYYYMM_RE.fullmatch(cleaned):
        y1, m1 = int(cleaned[:4]), int(cleaned[4:6])
        if _valid_year_month(y1, m1):
            return f"{y1:04d}{m1:02d}"
        m2, y2 = int(cleaned[:2]), int(cleaned[2:6])
        if _valid_year_month(y2, m2):
            return f"{y2:04d}{m2:02d}"
        return None
    m_dash = _COMP_YYYY_MM_RE.fullmatch(cleaned)
    if m_dash:
        year, month = int(m_dash.group(1)), int(m_dash.group(2))
        return f"{year:04d}{month:02d}" if _valid_year_month(year, month) else None
    m_slash = _COMP_MM_YYYY_RE.fullmatch(cleaned)
    if m_slash:
        month, year = int(m_slash.group(1)), int(m_slash.group(2))
        return f"{year:04d}{month:02d}" if _valid_year_month(year, month) else None
    return None


def _parse_date_yyyymm(raw: str) -> str | None:
    cleaned = raw.strip()
    m_br = _DATE_BR_RE.fullmatch(cleaned)
    if m_br:
        day, month, year = m_br.groups()
        if 1 <= int(month) <= 12 and 1 <= int(day) <= 31:
            return f"{year}{month}"
        return None
    m_iso = _DATE_ISO_RE.fullmatch(cleaned)
    if m_iso:
        year, month, day = m_iso.groups()
        if 1 <= int(month) <= 12 and 1 <= int(day) <= 31:
            return f"{year}{month}"
        return None
    m_cmp = _DATE_COMPACT_RE.fullmatch(cleaned)
    if m_cmp:
        year, month, day = m_cmp.groups()
        if 1 <= int(month) <= 12 and 1 <= int(day) <= 31:
            return f"{year}{month}"
        return None
    return _parse_competencia_yyyymm(cleaned)


def _is_disabled_habilitacao_row(
    row: dict[str, str],
    *,
    col_desab: str | None,
    col_dt_desab: str | None,
    col_comp_fin: str | None,
    ref_comp: str,
) -> bool:
    if col_desab is not None and _is_disabled_value(_get(row, col_desab)):
        return True
    if col_dt_desab is not None:
        raw_dt = _get(row, col_dt_desab)
        if _is_disabled_value(raw_dt):
            dt_comp = _parse_date_yyyymm(raw_dt)
            if dt_comp is None or dt_comp <= ref_comp:
                return True
    if col_comp_fin is not None:
        raw_cf = _get(row, col_comp_fin)
        if raw_cf.strip().upper() not in _ACTIVE_COMP_FIM_SENTINELS and _is_disabled_value(raw_cf):
            cf_comp = _parse_competencia_yyyymm(raw_cf)
            if cf_comp is None or cf_comp < ref_comp:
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
    reference_competencia: str | None = None,
) -> dict[str, int]:
    """Lê CSV ou ZIP de habilitações/serviços CNES e retorna ``{cnes_7d: mask_4bit}``."""
    ref_comp = _resolve_reference_competencia(reference_competencia)
    hab_map = HABILITACAO_CODE_TO_FLAG if habilitacao_code_map is None else habilitacao_code_map
    svc_map = SERVICO_CLASS_TO_FLAG if servico_class_map is None else servico_class_map

    norm_hab_map: dict[str, int] = {
        str(k).strip().zfill(4): _validate_mask_value(v) for k, v in hab_map.items()
    }
    norm_svc_map: dict[tuple[str, str], int] = {
        (str(s).strip().zfill(3), str(c).strip().zfill(3)): _validate_mask_value(v)
        for (s, c), v in svc_map.items()
    }

    targets: list[str | None]
    if path.suffix.lower() == ".zip" or zipfile.is_zipfile(path):
        with zipfile.ZipFile(path, "r") as zf:
            targets = list(_select_habilitacoes_zip_members(zf))
    else:
        targets = [None]

    result: dict[str, int] = {}
    detect_budget = _DecompressBudget(MAX_ZIP_UNCOMPRESSED_BYTES)
    parse_budget = _DecompressBudget(MAX_ZIP_UNCOMPRESSED_BYTES)
    for member_name in targets:
        encoding, delimiter = _detect_encoding_and_delimiter_strict(
            path,
            preferred_hints=_HAB_ZIP_HINTS,
            member_name=member_name,
            budget=detect_budget,
        )
        with _open_binary_stream(
            path,
            preferred_hints=_HAB_ZIP_HINTS,
            member_name=member_name,
            budget=parse_budget,
        ) as bin_stream:
            text_stream = io.TextIOWrapper(
                bin_stream, encoding=encoding, newline="", errors="strict"
            )
            reader = csv.DictReader(text_stream, delimiter=delimiter)
            if reader.fieldnames is None:
                continue

            fieldmap = {normalize_text(name).replace(" ", "_"): name for name in reader.fieldnames}
            col_cnes = resolve_column(fieldmap, "CO_CNES", "CNES")
            col_unidade = resolve_column(fieldmap, "CO_UNIDADE")
            col_hab = resolve_column(
                fieldmap, "COD_SUB_GRUPO_HABILITACAO", "CO_CODIGO_GRUPO", "CO_HABILITACAO"
            )
            col_serv = resolve_column(fieldmap, "CO_SERVICO")
            col_class = resolve_column(fieldmap, "CO_CLASSIFICACAO_SERVICO", "CO_CLASSIFICACAO")
            col_amb_sus = resolve_column(fieldmap, "CO_AMBULATORIAL_SUS")
            col_hosp_sus = resolve_column(fieldmap, "CO_HOSPITALAR_SUS")
            col_desab = resolve_column(fieldmap, "CO_MOTIVO_DESAB")
            col_dt_desab = resolve_column(fieldmap, "DT_DESABILITACAO")
            col_ativo = resolve_column(fieldmap, "ST_ATIVO_SN")
            col_comp_fin = resolve_column(
                fieldmap,
                "CMTP_FIM",
                "CMPT_FIM",
                "COMPETENCIA_FIM",
                "COMPETENCIA_FINAL",
                "DT_COMPETENCIA_FINAL",
                "NU_COMPETENCIA_FINAL",
            )
            col_ds_hab = resolve_column(fieldmap, "DS_HABILITACAO", "NO_HABILITACAO")
            col_ds_serv = resolve_column(fieldmap, "DS_SERVICO", "NO_SERVICO")
            col_ds_class = resolve_column(
                fieldmap, "DS_CLASSIFICACAO_SERVICO", "NO_CLASSIFICACAO_SERVICO"
            )

            for row in reader:
                if col_ativo is not None and (
                    normalize_text(_get(row, col_ativo)) in _INACTIVE_STATUS_VALUES
                ):
                    continue
                # Em rlEstabServClass, quando ambas as colunas SUS existem e ambas estão
                # explicitamente inativas ("0"/"N"), o serviço é privado e não entra na rede SUS.
                if (
                    col_amb_sus is not None
                    and col_hosp_sus is not None
                    and normalize_text(_get(row, col_amb_sus)) in _INACTIVE_STATUS_VALUES
                    and normalize_text(_get(row, col_hosp_sus)) in _INACTIVE_STATUS_VALUES
                ):
                    continue
                if _is_disabled_habilitacao_row(
                    row,
                    col_desab=col_desab,
                    col_dt_desab=col_dt_desab,
                    col_comp_fin=col_comp_fin,
                    ref_comp=ref_comp,
                ):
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
                raw_serv = _get(row, col_serv)
                raw_class = _get(row, col_class)
                has_numeric_code = bool(raw_hab or raw_serv or raw_class)

                if raw_hab and raw_hab.isascii() and raw_hab.isdigit() and len(raw_hab) <= 4:
                    row_mask |= norm_hab_map.get(raw_hab.zfill(4), 0)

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

                # Fallback textual SOMENTE quando nenhum código numérico foi informado na linha,
                # evitando burlar exclusões de escopo explícitas (ex.: 1714..1716 ou 2201..2207).
                if not has_numeric_code:
                    for ds_col in (col_ds_hab, col_ds_serv, col_ds_class):
                        if ds_col is not None:
                            row_mask |= _match_habilitacao_text(_get(row, ds_col))

                if row_mask:
                    result[cnes_key] = _validate_mask_value(result.get(cnes_key, 0) | row_mask)

    return result


@dataclass(slots=True)
class CnesMunicipioStats:
    """Contadores da resolução do nome do município (CSV `NO_MUNICIPIO` ou tabela IBGE)."""

    total: int = 0
    nome_do_csv: int = 0
    nome_da_tabela_ibge: int = 0
    sem_nome: int = 0
    uf_divergente: int = 0
    total_por_uf: Counter[str] = field(default_factory=Counter)
    sem_nome_por_uf: Counter[str] = field(default_factory=Counter)
    codigos_sem_nome: Counter[str] = field(default_factory=Counter)

    @property
    def resolvidos(self) -> int:
        return self.nome_do_csv + self.nome_da_tabela_ibge


def parse_cnes_input(
    path: Path,
    *,
    sus_only: bool = True,
    habilitacoes_map: Mapping[str, int] | None = None,
    municipio_lookup: Mapping[str, IbgeMunicipio] | None = None,
    municipio_stats: CnesMunicipioStats | None = None,
) -> Iterator[CnesRow]:
    """Lê CSV ou ZIP oficial do CNES produzindo estabelecimentos SUS ativos (incl. habilitados).

    O CSV de dados abertos não traz `NO_MUNICIPIO`: quando a coluna falta ou vem vazia, o nome é
    resolvido pelo código IBGE de 6 dígitos na tabela versionada (`municipio_lookup`; padrão:
    `load_ibge_municipios()`), desde que a UF do código bata com a UF da linha.
    """
    lookup = load_ibge_municipios() if municipio_lookup is None else municipio_lookup
    stats = municipio_stats if municipio_stats is not None else CnesMunicipioStats()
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
        col_cnes = resolve_column(fieldmap, "CO_CNES", "CNES")
        col_unidade = resolve_column(fieldmap, "CO_UNIDADE")
        col_nome = resolve_column(
            fieldmap, "NO_FANTASIA", "NOME_FANTASIA", "NOME", "NO_RAZAO_SOCIAL"
        )
        col_razao = resolve_column(fieldmap, "NO_RAZAO_SOCIAL", "RAZAO_SOCIAL")
        col_tipo = resolve_column(fieldmap, "TP_UNIDADE", "CO_TIPO_UNIDADE")
        col_uf = resolve_column(fieldmap, "SG_UF", "UF", "NO_UF")
        col_estado_num = resolve_column(fieldmap, "CO_ESTADO_GESTOR", "CO_UF")
        # Município de localização (`CO_IBGE`, igual ao prefixo de `CO_UNIDADE`) tem prioridade
        # sobre o município gestor dos layouts antigos.
        col_ibge = resolve_column(
            fieldmap, "CO_IBGE", "CO_MUNICIPIO", "IBGE", "CO_MUNICIPIO_GESTOR"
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
            if col_desab is not None and _is_disabled_value(_get(row, col_desab)):
                continue

            raw_tipo = _get(row, col_tipo)
            if not raw_tipo and is_ubs_dataset:
                raw_tipo = "02"
            tp_unidade = raw_tipo.zfill(2) if raw_tipo.isdigit() else raw_tipo

            co_cnes: str | None = None
            raw_cnes = _get(row, col_cnes)
            if raw_cnes:
                co_cnes = normalize_cnes_key(raw_cnes, is_co_unidade=False)
            elif col_unidade is not None:
                co_cnes = normalize_cnes_key(_get(row, col_unidade), is_co_unidade=True)
            if co_cnes is None or co_cnes in seen_cnes:
                continue

            habilitacoes_mask = norm_hab_lookup.get(co_cnes, 0)
            if tp_unidade == HEMOCENTRO_TP_UNIDADE:
                habilitacoes_mask |= FLAG_CNES_HEMOCENTRO
            habilitacoes_mask = _validate_mask_value(habilitacoes_mask)

            if tp_unidade in CNES_TARGET_TYPES:
                categoria, descricao_tipo = CNES_TARGET_TYPES[tp_unidade]
            elif habilitacoes_mask != 0 and tp_unidade not in CNES_EXCLUDED_FALLBACK_TYPES:
                if tp_unidade in CNES_HABILITADO_EXTRA_TYPES:
                    categoria, descricao_tipo = CNES_HABILITADO_EXTRA_TYPES[tp_unidade]
                else:
                    categoria = "servico_habilitado"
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

            municipio = _get(row, col_mun)
            stats.total += 1
            stats.total_por_uf[uf] += 1
            if municipio:
                stats.nome_do_csv += 1
            else:
                ref = lookup.get(codigo_ibge) if codigo_ibge else None
                if ref is not None and ref.uf == uf:
                    municipio = ref.nome
                    stats.nome_da_tabela_ibge += 1
                else:
                    if ref is not None:
                        stats.uf_divergente += 1
                    stats.sem_nome += 1
                    stats.sem_nome_por_uf[uf] += 1
                    stats.codigos_sem_nome[codigo_ibge or "(vazio)"] += 1

            yield CnesRow(
                co_cnes=co_cnes,
                nome_fantasia=nome_fantasia,
                nome_norm=normalize_text(nome_fantasia),
                tp_unidade=tp_unidade,
                categoria=categoria,
                descricao_tipo=descricao_tipo,
                uf=uf,
                codigo_ibge=codigo_ibge,
                municipio=municipio,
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
    "CnesMunicipioStats",
    "CnesRow",
    "normalize_cnes_key",
    "parse_cnes_habilitacoes_input",
    "parse_cnes_input",
]
