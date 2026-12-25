"""ETL streaming da Tabela SIGTAP/DataSUS — Grupo 07 (OPM).

Suporta dois formatos de entrada:
1. **Layout posicional oficial DataSUS** (diretório ou arquivo ``.zip`` contendo
   ``tb_procedimento.txt`` + ``tb_procedimento_layout.txt`` e tabelas auxiliares opcionais:
   ``tb_sub_grupo.txt``, ``tb_forma_organizacao.txt``, ``rl_procedimento_modalidade.txt`` e
   ``tb_modalidade.txt`` com respectivos ``*_layout.txt``).
2. **Fixture/export tabular CSV** (delimitador ``;`` ou ``,``, resolução estrita de colunas).

Políticas determinísticas e de segurança:
- Filtra exclusivamente procedimentos do **Grupo 07** (``^07\\d{8}$`` — 10 dígitos ASCII).
- Valores monetários em **centavos inteiros exatos** (zero ponto flutuante binário).
- Detecção de encoding em streaming estrito de memória limitada (passe 1 valida
  ``utf-8-sig`` -> ``cp1252`` -> ``latin-1`` sobre todo o fluxo; passe 2 decodifica com
  ``errors="strict"``, zero corrupção ``\\ufffd``).
- Proteção ``_BoundedBinaryStream`` contra ZIP bombs ao ler entradas ``.zip``.
- Deduplicação determinística por ``co_procedimento`` (primeiro registro válido prevalece).
- Validação estrita de competência ``YYYY-MM`` (aceita também ``YYYYMM`` do DataSUS).
"""

from __future__ import annotations

import codecs
import csv
import ftplib
import hashlib
import io
import ipaddress
import itertools
import json
import os
import random
import re
import sqlite3
import sys
import tempfile
import time
import unicodedata
import urllib.parse
import zipfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import IO, Any

from etl.common import (
    DEFAULT_MAX_REDIRECTS,
    DEFAULT_MAX_ZIP_MEMBERS,
    DEFAULT_MAX_ZIP_RATIO,
    OFFICIAL_GOV_HOST_SUFFIXES,
    LiveSourceError,
    StrTable,
    download_file,
    download_url_resilient,
    extract_html_hrefs,
    fetch_url_resilient,
    looks_like_html_payload,
    normalize_text,
    resolve_column,
    validate_safe_remote_url,
    validate_zip_archive,
    write_gzip_json,
)

csv.field_size_limit(min(sys.maxsize, 10_000_000))

SIGTAP_OPM_SCHEMA_VERSION = 1
SIGTAP_OPM_DATASET = "sigtap_opm"
SIGTAP_OPM_FILENAME = "opm-sigtap.json.gz"
SIGTAP_OPM_MANIFEST_FILENAME = "opm-sigtap-manifest.json"
SIGTAP_OPM_MAX_GZIP_BYTES = 250 * 1024
SAFE_SIGTAP_OPM_FILENAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*\.json\.gz$")

MAX_ZIP_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_CENTAVOS = 999_999_999_999

SIGTAP_ALLOWED_HTTP_HOSTS: frozenset[str] = frozenset(
    {
        "sigtap.datasus.gov.br",
        "ftp2.datasus.gov.br",
    }
)
SIGTAP_OFFICIAL_FTP_HOST = "ftp2.datasus.gov.br"
SIGTAP_OFFICIAL_FTP_DIR = "/pub/sistemas/tup/downloads"
SIGTAP_ALLOWED_FTP_HOSTS: frozenset[str] = frozenset({SIGTAP_OFFICIAL_FTP_HOST})

SIGTAP_DISCOVERY_URLS: tuple[str, ...] = (
    "https://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",
    "https://sigtap.datasus.gov.br/tabela-unificada/app/sec/inicio.jsp",
    "http://sigtap.datasus.gov.br/tabela-unificada/app/download.jsp",
    "http://sigtap.datasus.gov.br/tabela-unificada/app/sec/inicio.jsp",
    "https://dadosabertos.saude.gov.br/dataset?q=sigtap",
)
SIGTAP_OPM_MIN_LIVE_ROWS = 50
SIGTAP_MAX_LIVE_DOWNLOAD_BYTES = 128 * 1024 * 1024
SIGTAP_MAX_DISCOVERY_HTML_BYTES = 2 * 1024 * 1024
_SIGTAP_FTP_CTRL_RE = re.compile(
    r"[\x00-\x1f\x7f-\x9f\ufeff\u200b-\u200f\u202a-\u202e\u2060-\u206f]"
)
_SIGTAP_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_SIGTAP_ZIP_NAME_RE = re.compile(
    r"(?:^|/)TabelaUnificada_([0-9]{4}(?:0[1-9]|1[0-2]))(?:_v([0-9]+))?[^/?#]*\.zip$",
    re.I,
)

_CO_PROCEDIMENTO_RE = re.compile(r"^07[0-9]{8}$")
_ANY_10_DIGITS_RE = re.compile(r"^[0-9]{10}$")
_CO_SUBGRUPO_RE = re.compile(r"^07[0-9]{2}$")
_CO_FORMA_RE = re.compile(r"^07[0-9]{4}$")
_COMP_YYYY_MM_RE = re.compile(r"^([0-9]{4})-(0[1-9]|1[0-2])$")
_COMP_YYYYMM_RE = re.compile(r"^([0-9]{4})(0[1-9]|1[0-2])$")
_FIXED_INT_RE = re.compile(r"^[0-9]+$")
_CSV_PT_BR_DEC_RE = re.compile(r"^([0-9]{1,3}(?:\.[0-9]{3})*),([0-9]{1,2})$")
_CSV_EN_DEC_RE = re.compile(r"^([0-9]{1,3}(?:,[0-9]{3})*)\.([0-9]{1,2})$")
_CSV_COMMA_DEC_RE = re.compile(r"^([0-9]+),([0-9]{1,2})$")
_CSV_DOT_DEC_RE = re.compile(r"^([0-9]+)\.([0-9]{1,2})$")

DEFAULT_SUBGRUPO_NOMES: dict[str, str] = {
    "0701": "Órteses, Próteses e Materiais Especiais Não Relacionados ao Ato Cirúrgico",
    "0702": "Órteses, Próteses e Materiais Especiais Relacionados ao Ato Cirúrgico",
}


@dataclass(frozen=True, slots=True)
class SigtapLayoutField:
    """Campo do layout posicional oficial DataSUS (índices 1-based inclusivos)."""

    coluna: str
    tamanho: int
    inicio: int
    fim: int
    tipo: str

    def slice_line(self, line: str) -> str:
        return line[self.inicio - 1 : self.fim]


@dataclass(frozen=True, slots=True)
class SigtapOpmRow:
    """Procedimento validado do Grupo 07 da Tabela SIGTAP (valores em centavos inteiros)."""

    co_procedimento: str
    no_procedimento: str
    no_procedimento_norm: str
    subgrupo: str
    no_subgrupo: str
    no_subgrupo_norm: str
    co_forma_organizacao: str
    no_forma_organizacao: str
    no_forma_organizacao_norm: str
    modalidades: tuple[str, ...]
    valor_sa_centavos: int
    valor_sh_centavos: int
    valor_sp_centavos: int
    competencia: str


@dataclass(slots=True)
class SigtapOpmEtlStats:
    """Estatísticas auditáveis de parsing e filtragem do ETL SIGTAP Grupo 07."""

    total_rows_read: int = 0
    skipped_non_group_07: int = 0
    rejected_codes: int = 0
    rejected_names: int = 0
    rejected_values: int = 0
    rejected_competencia: int = 0
    rejected_lines: int = 0
    duplicates_skipped: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "total_rows_read": self.total_rows_read,
            "skipped_non_group_07": self.skipped_non_group_07,
            "rejected_codes": self.rejected_codes,
            "rejected_names": self.rejected_names,
            "rejected_values": self.rejected_values,
            "rejected_competencia": self.rejected_competencia,
            "rejected_lines": self.rejected_lines,
            "duplicates_skipped": self.duplicates_skipped,
        }


class _BoundedBinaryStream(io.RawIOBase):
    """Wrapper de leitura binária que impõe limite real de bytes descomprimidos."""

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


def _clean_text(value: str) -> str:
    return " ".join(value.strip().split())


def _fold_norm(value: str) -> str:
    return normalize_text(value)


def normalize_competencia(raw: str) -> str | None:
    """Normaliza competência ``YYYYMM`` ou ``YYYY-MM`` para ``YYYY-MM`` estrito."""
    clean = raw.strip()
    if not clean:
        return None
    m_iso = _COMP_YYYY_MM_RE.fullmatch(clean)
    if m_iso:
        return f"{m_iso.group(1)}-{m_iso.group(2)}"
    m_compact = _COMP_YYYYMM_RE.fullmatch(clean)
    if m_compact:
        return f"{m_compact.group(1)}-{m_compact.group(2)}"
    return None


def parse_centavos_fixed(raw: str) -> int:
    """Converte campo posicional SIGTAP de centavos inteiros (ex.: ``0000059400`` -> ``59400``).

    Campos vazios/apenas espaços retornam ``0``. Rejeita negativos, não-ASCII e overflow.
    """
    clean = raw.strip()
    if not clean:
        return 0
    if not _FIXED_INT_RE.fullmatch(clean):
        raise ValueError(f"Valor monetário posicional SIGTAP inválido: {raw!r}.")
    cents = int(clean)
    if cents > MAX_CENTAVOS:
        raise ValueError(f"Valor monetário posicional excede o limite ({MAX_CENTAVOS}): {raw!r}.")
    return cents


def parse_centavos_csv(raw: str) -> int:
    """Converte string monetária CSV (vírgula/ponto decimal em reais) para centavos inteiros.

    Zero ponto flutuante binário. Rejeita negativos, NaN, Inf, notação científica,
    mais de 2 casas decimais ou overflow.
    """
    clean = _clean_text(raw)
    if not clean:
        return 0
    upper = clean.upper()
    if "NAN" in upper or "INF" in upper or "E" in upper or clean.startswith(("-", "+")):
        raise ValueError(f"Valor monetário CSV inválido: {raw!r}.")

    int_str: str
    frac_str: str
    if "," in clean and "." in clean:
        m_br = _CSV_PT_BR_DEC_RE.fullmatch(clean)
        m_en = _CSV_EN_DEC_RE.fullmatch(clean)
        if m_br:
            int_str = m_br.group(1).replace(".", "")
            frac_str = m_br.group(2)
        elif m_en:
            int_str = m_en.group(1).replace(",", "")
            frac_str = m_en.group(2)
        else:
            raise ValueError(f"Valor monetário CSV inválido: {raw!r}.")
    elif "," in clean:
        m_comma = _CSV_COMMA_DEC_RE.fullmatch(clean)
        if not m_comma:
            raise ValueError(f"Valor monetário CSV inválido: {raw!r}.")
        int_str, frac_str = m_comma.group(1), m_comma.group(2)
    elif "." in clean:
        m_dot = _CSV_DOT_DEC_RE.fullmatch(clean)
        if not m_dot:
            raise ValueError(f"Valor monetário CSV inválido: {raw!r}.")
        int_str, frac_str = m_dot.group(1), m_dot.group(2)
    elif _FIXED_INT_RE.fullmatch(clean):
        int_str, frac_str = clean, ""
    else:
        raise ValueError(f"Valor monetário CSV inválido: {raw!r}.")

    cents = int(int_str) * 100 + int(frac_str.ljust(2, "0"))
    if cents > MAX_CENTAVOS:
        raise ValueError(f"Valor monetário CSV excede o limite ({MAX_CENTAVOS}): {raw!r}.")
    return cents


def _detect_encoding_from_stream_factory(
    open_bin: Any,
) -> str:
    """Detecta encoding validando o fluxo inteiro com memória limitada (passe 1 de 2).

    Ordem estrita: ``utf-8-sig`` -> ``cp1252`` -> ``latin-1``. O chamador relê o stream
    com o encoding selecionado e ``errors="strict"`` (evita bufferizar arquivos grandes em RAM).
    """
    candidates: list[tuple[str, codecs.IncrementalDecoder]] = [
        ("utf-8-sig", codecs.getincrementaldecoder("utf-8-sig")(errors="strict")),
        ("cp1252", codecs.getincrementaldecoder("cp1252")(errors="strict")),
    ]
    with open_bin() as bin_stream:
        while True:
            chunk = bin_stream.read(65_536)
            if not chunk:
                break
            alive: list[tuple[str, codecs.IncrementalDecoder]] = []
            for enc, decoder in candidates:
                try:
                    decoder.decode(chunk, final=False)
                    alive.append((enc, decoder))
                except UnicodeDecodeError:
                    continue
            candidates = alive
            if not candidates:
                return "latin-1"

    for enc, decoder in candidates:
        try:
            decoder.decode(b"", final=True)
            return enc
        except UnicodeDecodeError:
            continue
    return "latin-1"


@contextmanager
def _open_zip_member_bounded(
    zf: zipfile.ZipFile,
    member: str,
    *,
    max_bytes: int = MAX_ZIP_UNCOMPRESSED_BYTES,
) -> Iterator[IO[bytes]]:
    info = zf.getinfo(member)
    if info.file_size > max_bytes:
        raise ValueError(f"Entrada ZIP '{member}' excede o limite declarado de {max_bytes} bytes.")
    with zf.open(member, "r") as raw_stream:
        bounded = _BoundedBinaryStream(raw_stream, max_bytes, member)
        yield bounded  # type: ignore[misc]


def _find_zip_member(zf: zipfile.ZipFile, target_basename: str) -> str | None:
    target = target_basename.lower()
    for name in zf.namelist():
        if name.endswith("/"):
            continue
        base = name.replace("\\", "/").rsplit("/", 1)[-1].lower()
        if base == target:
            return name
    return None


def _find_dir_file(base_dir: Path, target_basename: str) -> Path | None:
    target = target_basename.lower()
    for child in sorted(base_dir.iterdir()):
        if child.is_file() and child.name.lower() == target:
            return child
    return None


@contextmanager
def _iter_source_lines(
    open_bin: Any,
) -> Iterator[Iterator[str]]:
    encoding = _detect_encoding_from_stream_factory(open_bin)
    with open_bin() as bin_stream:
        text_stream = io.TextIOWrapper(bin_stream, encoding=encoding, errors="strict", newline=None)
        try:
            yield text_stream
        finally:
            text_stream.detach()


def parse_sigtap_layout(
    lines: Iterator[str],
    *,
    label: str,
    required_columns: tuple[str, ...] = (),
) -> dict[str, SigtapLayoutField]:
    """Faz parsing estrito de um arquivo ``*_layout.txt`` do DataSUS SIGTAP.

    Formato esperado: ``Coluna,Tamanho,Inicio,Fim,Tipo`` (índices 1-based inclusivos).
    """
    fields: dict[str, SigtapLayoutField] = {}
    header_seen = False

    for line_no, raw_line in enumerate(lines, start=1):
        clean = raw_line.lstrip("\ufeff").strip()
        if not clean:
            continue
        delimiter = ";" if clean.count(";") > clean.count(",") else ","
        parts = [p.strip() for p in clean.split(delimiter)]
        if not header_seen:
            norm_head = [normalize_text(p) for p in parts]
            if norm_head and norm_head[0] in {"COLUNA", "CAMPO", "NOME"}:
                header_seen = True
                continue
            header_seen = True

        if len(parts) < 4:
            raise ValueError(
                f"Linha {line_no} malformada no layout SIGTAP '{label}': {raw_line!r}."
            )
        coluna = parts[0].strip().upper()
        if not coluna:
            raise ValueError(f"Nome de coluna vazio na linha {line_no} do layout '{label}'.")
        if coluna in fields:
            raise ValueError(f"Coluna duplicada '{coluna}' no layout SIGTAP '{label}'.")

        for coord_label, coord_raw in (
            ("Tamanho", parts[1]),
            ("Inicio", parts[2]),
            ("Fim", parts[3]),
        ):
            if not _FIXED_INT_RE.fullmatch(coord_raw):
                raise ValueError(
                    f"Coordenada '{coord_label}' inválida (exige dígitos ASCII estritos) "
                    f"na linha {line_no} do layout '{label}': {coord_raw!r}."
                )

        tamanho = int(parts[1])
        inicio = int(parts[2])
        fim = int(parts[3])

        if tamanho <= 0 or inicio <= 0 or fim < inicio or (fim - inicio + 1) != tamanho:
            raise ValueError(
                f"Span inválido para coluna '{coluna}' no layout '{label}': "
                f"tamanho={tamanho}, inicio={inicio}, fim={fim}."
            )

        tipo = parts[4].strip().upper() if len(parts) >= 5 else ""
        fields[coluna] = SigtapLayoutField(
            coluna=coluna,
            tamanho=tamanho,
            inicio=inicio,
            fim=fim,
            tipo=tipo,
        )

    if not fields:
        raise ValueError(f"Layout SIGTAP '{label}' vazio ou sem campos válidos.")

    ordered = sorted(fields.values(), key=lambda f: (f.inicio, f.fim, f.coluna))
    for prev, cur in itertools.pairwise(ordered):
        if prev.fim >= cur.inicio:
            raise ValueError(
                f"Sobreposição de colunas no layout SIGTAP '{label}': "
                f"'{prev.coluna}' ({prev.inicio}-{prev.fim}) e "
                f"'{cur.coluna}' ({cur.inicio}-{cur.fim})."
            )

    missing = [col for col in required_columns if col not in fields]
    if missing:
        raise ValueError(
            f"Coluna(s) obrigatória(s) ausente(s) no layout SIGTAP '{label}': {', '.join(missing)}."
        )
    return fields


def _layout_max_end(layout: dict[str, SigtapLayoutField], cols: tuple[str, ...]) -> int:
    return max(layout[c].fim for c in cols if c in layout)


def _strip_line_ending(line: str) -> str:
    return line.rstrip("\r\n")


def _load_subgrupos_from_source(
    open_file: Any,
    has_file: Any,
) -> dict[str, str]:
    nomes: dict[str, str] = dict(DEFAULT_SUBGRUPO_NOMES)
    if not (has_file("tb_sub_grupo.txt") and has_file("tb_sub_grupo_layout.txt")):
        return nomes
    with _iter_source_lines(open_file("tb_sub_grupo_layout.txt")) as lines:
        layout = parse_sigtap_layout(
            lines,
            label="tb_sub_grupo_layout.txt",
            required_columns=("CO_GRUPO", "CO_SUB_GRUPO", "NO_SUB_GRUPO"),
        )
    min_len = _layout_max_end(layout, ("CO_GRUPO", "CO_SUB_GRUPO", "NO_SUB_GRUPO"))
    with _iter_source_lines(open_file("tb_sub_grupo.txt")) as lines:
        for raw_line in lines:
            line = _strip_line_ending(raw_line)
            if not line.strip() or len(line) < min_len:
                continue
            co_grupo = layout["CO_GRUPO"].slice_line(line).strip()
            co_sub = layout["CO_SUB_GRUPO"].slice_line(line).strip()
            no_sub = _clean_text(layout["NO_SUB_GRUPO"].slice_line(line))
            key = f"{co_grupo}{co_sub}"
            if _CO_SUBGRUPO_RE.fullmatch(key) and no_sub:
                nomes[key] = no_sub
    return nomes


def _load_formas_from_source(
    open_file: Any,
    has_file: Any,
) -> dict[str, str]:
    nomes: dict[str, str] = {}
    if not (has_file("tb_forma_organizacao.txt") and has_file("tb_forma_organizacao_layout.txt")):
        return nomes
    with _iter_source_lines(open_file("tb_forma_organizacao_layout.txt")) as lines:
        layout = parse_sigtap_layout(
            lines,
            label="tb_forma_organizacao_layout.txt",
            required_columns=(
                "CO_GRUPO",
                "CO_SUB_GRUPO",
                "CO_FORMA_ORGANIZACAO",
                "NO_FORMA_ORGANIZACAO",
            ),
        )
    min_len = _layout_max_end(
        layout, ("CO_GRUPO", "CO_SUB_GRUPO", "CO_FORMA_ORGANIZACAO", "NO_FORMA_ORGANIZACAO")
    )
    with _iter_source_lines(open_file("tb_forma_organizacao.txt")) as lines:
        for raw_line in lines:
            line = _strip_line_ending(raw_line)
            if not line.strip() or len(line) < min_len:
                continue
            key = (
                layout["CO_GRUPO"].slice_line(line).strip()
                + layout["CO_SUB_GRUPO"].slice_line(line).strip()
                + layout["CO_FORMA_ORGANIZACAO"].slice_line(line).strip()
            )
            no_forma = _clean_text(layout["NO_FORMA_ORGANIZACAO"].slice_line(line))
            if _CO_FORMA_RE.fullmatch(key) and no_forma:
                nomes[key] = no_forma
    return nomes


def _load_modalidades_by_proc_from_source(
    open_file: Any,
    has_file: Any,
) -> dict[str, tuple[str, ...]]:
    if not (
        has_file("rl_procedimento_modalidade.txt")
        and has_file("rl_procedimento_modalidade_layout.txt")
        and has_file("tb_modalidade.txt")
        and has_file("tb_modalidade_layout.txt")
    ):
        return {}

    mod_nomes: dict[str, str] = {}
    with _iter_source_lines(open_file("tb_modalidade_layout.txt")) as lines:
        mod_layout = parse_sigtap_layout(
            lines,
            label="tb_modalidade_layout.txt",
            required_columns=("CO_MODALIDADE", "NO_MODALIDADE"),
        )
    mod_min_len = _layout_max_end(mod_layout, ("CO_MODALIDADE", "NO_MODALIDADE"))
    with _iter_source_lines(open_file("tb_modalidade.txt")) as lines:
        for raw_line in lines:
            line = _strip_line_ending(raw_line)
            if not line.strip() or len(line) < mod_min_len:
                continue
            co_mod = mod_layout["CO_MODALIDADE"].slice_line(line).strip()
            no_mod = _clean_text(mod_layout["NO_MODALIDADE"].slice_line(line))
            if co_mod and no_mod:
                mod_nomes[co_mod] = no_mod

    rel_map: dict[str, set[str]] = {}
    with _iter_source_lines(open_file("rl_procedimento_modalidade_layout.txt")) as lines:
        rl_layout = parse_sigtap_layout(
            lines,
            label="rl_procedimento_modalidade_layout.txt",
            required_columns=("CO_PROCEDIMENTO", "CO_MODALIDADE"),
        )
    rl_min_len = _layout_max_end(rl_layout, ("CO_PROCEDIMENTO", "CO_MODALIDADE"))
    with _iter_source_lines(open_file("rl_procedimento_modalidade.txt")) as lines:
        for raw_line in lines:
            line = _strip_line_ending(raw_line)
            if not line.strip() or len(line) < rl_min_len:
                continue
            co_proc = rl_layout["CO_PROCEDIMENTO"].slice_line(line).strip()
            if not _CO_PROCEDIMENTO_RE.fullmatch(co_proc):
                continue
            co_mod = rl_layout["CO_MODALIDADE"].slice_line(line).strip()
            nome_mod = mod_nomes.get(co_mod)
            if nome_mod:
                rel_map.setdefault(co_proc, set()).add(nome_mod)

    return {co: tuple(sorted(mods)) for co, mods in rel_map.items()}


def _parse_fixed_width_from_accessors(
    open_file: Any,
    has_file: Any,
    *,
    default_competencia: str | None = None,
    stats: SigtapOpmEtlStats,
) -> tuple[list[SigtapOpmRow], str | None]:
    if not has_file("tb_procedimento.txt"):
        raise ValueError(
            "Arquivo obrigatório 'tb_procedimento.txt' não encontrado na fonte SIGTAP."
        )
    if not has_file("tb_procedimento_layout.txt"):
        raise ValueError(
            "Arquivo obrigatório 'tb_procedimento_layout.txt' não encontrado na fonte SIGTAP."
        )

    default_comp_norm: str | None = None
    if default_competencia is not None:
        default_comp_norm = normalize_competencia(default_competencia)
        if default_comp_norm is None:
            raise ValueError(f"default_competencia inválida: {default_competencia!r}.")

    with _iter_source_lines(open_file("tb_procedimento_layout.txt")) as lines:
        layout = parse_sigtap_layout(
            lines,
            label="tb_procedimento_layout.txt",
            required_columns=("CO_PROCEDIMENTO", "NO_PROCEDIMENTO"),
        )

    subgrupos = _load_subgrupos_from_source(open_file, has_file)
    formas = _load_formas_from_source(open_file, has_file)
    mod_by_proc = _load_modalidades_by_proc_from_source(open_file, has_file)

    co_field = layout["CO_PROCEDIMENTO"]
    no_field = layout["NO_PROCEDIMENTO"]
    sa_field = layout.get("VL_SA")
    sh_field = layout.get("VL_SH")
    sp_field = layout.get("VL_SP")
    comp_field = layout.get("DT_COMPETENCIA")
    min_len = max(
        f.fim
        for f in (co_field, no_field, sa_field, sh_field, sp_field, comp_field)
        if f is not None
    )

    seen: dict[str, SigtapOpmRow] = {}
    max_comp: str | None = default_comp_norm

    with _iter_source_lines(open_file("tb_procedimento.txt")) as lines:
        for raw_line in lines:
            line = _strip_line_ending(raw_line)
            if not line.strip():
                continue
            stats.total_rows_read += 1
            if len(line) < min_len:
                stats.rejected_lines += 1
                continue
            co_proc = co_field.slice_line(line).strip()
            if not _ANY_10_DIGITS_RE.fullmatch(co_proc):
                stats.rejected_codes += 1
                continue
            if not co_proc.startswith("07"):
                stats.skipped_non_group_07 += 1
                continue
            if co_proc in seen:
                stats.duplicates_skipped += 1
                continue

            no_proc = _clean_text(no_field.slice_line(line))
            if not no_proc:
                stats.rejected_names += 1
                continue

            try:
                vl_sa = parse_centavos_fixed(sa_field.slice_line(line)) if sa_field else 0
                vl_sh = parse_centavos_fixed(sh_field.slice_line(line)) if sh_field else 0
                vl_sp = parse_centavos_fixed(sp_field.slice_line(line)) if sp_field else 0
            except ValueError:
                stats.rejected_values += 1
                continue

            comp_raw = comp_field.slice_line(line).strip() if comp_field else ""
            if comp_raw:
                comp = normalize_competencia(comp_raw)
                if comp is None:
                    stats.rejected_competencia += 1
                    continue
            elif default_comp_norm is not None:
                comp = default_comp_norm
            else:
                stats.rejected_competencia += 1
                continue

            if max_comp is None or comp > max_comp:
                max_comp = comp

            subgrupo = co_proc[:4]
            no_subgrupo = subgrupos.get(subgrupo, "")
            co_forma = co_proc[:6]
            no_forma = formas.get(co_forma, "")
            modalidades = mod_by_proc.get(co_proc, ())

            seen[co_proc] = SigtapOpmRow(
                co_procedimento=co_proc,
                no_procedimento=no_proc,
                no_procedimento_norm=_fold_norm(no_proc),
                subgrupo=subgrupo,
                no_subgrupo=no_subgrupo,
                no_subgrupo_norm=_fold_norm(no_subgrupo),
                co_forma_organizacao=co_forma,
                no_forma_organizacao=no_forma,
                no_forma_organizacao_norm=_fold_norm(no_forma),
                modalidades=modalidades,
                valor_sa_centavos=vl_sa,
                valor_sh_centavos=vl_sh,
                valor_sp_centavos=vl_sp,
                competencia=comp,
            )

    rows = [seen[k] for k in sorted(seen.keys())]
    return rows, max_comp


def parse_sigtap_fixed_width(
    source_path: Path,
    *,
    default_competencia: str | None = None,
    stats: SigtapOpmEtlStats | None = None,
    max_zip_uncompressed_bytes: int = MAX_ZIP_UNCOMPRESSED_BYTES,
) -> tuple[list[SigtapOpmRow], str | None]:
    """Lê tabela SIGTAP oficial em layout posicional (diretório ou arquivo ``.zip``)."""
    etl_stats = stats if stats is not None else SigtapOpmEtlStats()
    if source_path.is_dir():

        def has_dir_file(name: str) -> bool:
            return _find_dir_file(source_path, name) is not None

        def open_dir_file(name: str) -> Any:
            target = _find_dir_file(source_path, name)
            if target is None:
                raise FileNotFoundError(f"Arquivo '{name}' ausente em {source_path}.")
            return lambda: target.open("rb")

        return _parse_fixed_width_from_accessors(
            open_dir_file,
            has_dir_file,
            default_competencia=default_competencia,
            stats=etl_stats,
        )

    if not zipfile.is_zipfile(source_path):
        raise ValueError(
            f"Fonte posicional SIGTAP deve ser diretório ou arquivo ZIP: {source_path}."
        )

    with zipfile.ZipFile(source_path, "r") as zf:

        def has_zip_file(name: str) -> bool:
            return _find_zip_member(zf, name) is not None

        def open_zip_file(name: str) -> Any:
            member = _find_zip_member(zf, name)
            if member is None:
                raise FileNotFoundError(f"Membro '{name}' ausente no ZIP {source_path.name}.")
            return lambda: _open_zip_member_bounded(
                zf, member, max_bytes=max_zip_uncompressed_bytes
            )

        return _parse_fixed_width_from_accessors(
            open_zip_file,
            has_zip_file,
            default_competencia=default_competencia,
            stats=etl_stats,
        )


def _build_fieldmap(headers: list[str]) -> dict[str, str]:
    fmap: dict[str, str] = {}
    for h in headers:
        norm = normalize_text(h)
        if norm:
            fmap.setdefault(norm, h)
            fmap.setdefault(norm.replace(" ", "_"), h)
    return fmap


def _get(row: dict[str, str], col: str | None) -> str:
    if col is None:
        return ""
    val = row.get(col)
    return val if val is not None else ""


def _parse_modalidades_csv_cell(raw: str) -> tuple[str, ...]:
    clean = raw.strip()
    if not clean:
        return ()
    parts = {_clean_text(p) for p in re.split(r"[|/]", clean) if _clean_text(p)}
    return tuple(sorted(parts))


def parse_sigtap_csv(
    csv_path: Path,
    *,
    default_competencia: str | None = None,
    stats: SigtapOpmEtlStats | None = None,
) -> tuple[list[SigtapOpmRow], str | None]:
    """Lê fixture/export tabular CSV SIGTAP (delimitador ``;`` ou ``,``) via streaming."""
    etl_stats = stats if stats is not None else SigtapOpmEtlStats()
    default_comp_norm: str | None = None
    if default_competencia is not None:
        default_comp_norm = normalize_competencia(default_competencia)
        if default_comp_norm is None:
            raise ValueError(f"default_competencia inválida: {default_competencia!r}.")

    encoding = _detect_encoding_from_stream_factory(lambda: csv_path.open("rb"))
    with csv_path.open("r", encoding=encoding, errors="strict", newline="") as fh:
        first_line = fh.readline()
    delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","

    seen: dict[str, SigtapOpmRow] = {}
    max_comp: str | None = default_comp_norm

    with csv_path.open("r", encoding=encoding, errors="strict", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        if not reader.fieldnames:
            return [], max_comp
        fmap = _build_fieldmap([str(h) for h in reader.fieldnames if h is not None])
        co_col = resolve_column(fmap, "CO_PROCEDIMENTO", "CODIGO_SIGTAP", "CODIGO", "PROCEDIMENTO")
        no_col = resolve_column(fmap, "NO_PROCEDIMENTO", "NOME_PROCEDIMENTO", "NOME", "DESCRICAO")
        sub_nome_col = resolve_column(fmap, "NO_SUB_GRUPO", "NO_SUBGRUPO", "SUBGRUPO_NOME")
        forma_nome_col = resolve_column(
            fmap, "NO_FORMA_ORGANIZACAO", "FORMA_ORGANIZACAO", "NO_FORMA"
        )
        mod_col = resolve_column(fmap, "MODALIDADES", "NO_MODALIDADE", "MODALIDADE")
        sa_col = resolve_column(fmap, "VL_SA", "VALOR_SA", "VALOR_SA_BRL")
        sh_col = resolve_column(fmap, "VL_SH", "VALOR_SH", "VALOR_SH_BRL")
        sp_col = resolve_column(fmap, "VL_SP", "VALOR_SP", "VALOR_SP_BRL")
        sa_cents_col = resolve_column(fmap, "VALOR_SA_CENTAVOS", "VL_SA_CENTAVOS")
        sh_cents_col = resolve_column(fmap, "VALOR_SH_CENTAVOS", "VL_SH_CENTAVOS")
        sp_cents_col = resolve_column(fmap, "VALOR_SP_CENTAVOS", "VL_SP_CENTAVOS")
        comp_col = resolve_column(fmap, "DT_COMPETENCIA", "COMPETENCIA", "COMP")

        if co_col is None or no_col is None:
            raise ValueError(
                f"Colunas obrigatórias (CO_PROCEDIMENTO/NO_PROCEDIMENTO) ausentes em "
                f"{csv_path.name}."
            )

        present_cols = tuple(
            c
            for c in (
                co_col,
                no_col,
                sa_col,
                sh_col,
                sp_col,
                sa_cents_col,
                sh_cents_col,
                sp_cents_col,
                comp_col,
            )
            if c is not None
        )

        for raw_row in reader:
            etl_stats.total_rows_read += 1
            extra_cells = raw_row.get(None)
            if extra_cells:
                etl_stats.rejected_lines += 1
                continue
            if any(raw_row.get(col) is None for col in present_cols):
                etl_stats.rejected_lines += 1
                continue
            row = {str(k): (v or "") for k, v in raw_row.items() if k is not None}
            co_proc = _get(row, co_col).strip()
            if not _ANY_10_DIGITS_RE.fullmatch(co_proc):
                etl_stats.rejected_codes += 1
                continue
            if not co_proc.startswith("07"):
                etl_stats.skipped_non_group_07 += 1
                continue
            if co_proc in seen:
                etl_stats.duplicates_skipped += 1
                continue

            no_proc = _clean_text(_get(row, no_col))
            if not no_proc:
                etl_stats.rejected_names += 1
                continue

            try:
                if sa_cents_col is not None:
                    vl_sa = parse_centavos_fixed(_get(row, sa_cents_col))
                elif sa_col is not None:
                    vl_sa = parse_centavos_csv(_get(row, sa_col))
                else:
                    vl_sa = 0

                if sh_cents_col is not None:
                    vl_sh = parse_centavos_fixed(_get(row, sh_cents_col))
                elif sh_col is not None:
                    vl_sh = parse_centavos_csv(_get(row, sh_col))
                else:
                    vl_sh = 0

                if sp_cents_col is not None:
                    vl_sp = parse_centavos_fixed(_get(row, sp_cents_col))
                elif sp_col is not None:
                    vl_sp = parse_centavos_csv(_get(row, sp_col))
                else:
                    vl_sp = 0
            except ValueError:
                etl_stats.rejected_values += 1
                continue

            comp_raw = _get(row, comp_col).strip() if comp_col else ""
            if comp_raw:
                comp = normalize_competencia(comp_raw)
                if comp is None:
                    etl_stats.rejected_competencia += 1
                    continue
            elif default_comp_norm is not None:
                comp = default_comp_norm
            else:
                etl_stats.rejected_competencia += 1
                continue

            if max_comp is None or comp > max_comp:
                max_comp = comp

            subgrupo = co_proc[:4]
            no_subgrupo = _clean_text(_get(row, sub_nome_col)) or DEFAULT_SUBGRUPO_NOMES.get(
                subgrupo, ""
            )
            co_forma = co_proc[:6]
            no_forma = _clean_text(_get(row, forma_nome_col))
            modalidades = _parse_modalidades_csv_cell(_get(row, mod_col))

            seen[co_proc] = SigtapOpmRow(
                co_procedimento=co_proc,
                no_procedimento=no_proc,
                no_procedimento_norm=_fold_norm(no_proc),
                subgrupo=subgrupo,
                no_subgrupo=no_subgrupo,
                no_subgrupo_norm=_fold_norm(no_subgrupo),
                co_forma_organizacao=co_forma,
                no_forma_organizacao=no_forma,
                no_forma_organizacao_norm=_fold_norm(no_forma),
                modalidades=modalidades,
                valor_sa_centavos=vl_sa,
                valor_sh_centavos=vl_sh,
                valor_sp_centavos=vl_sp,
                competencia=comp,
            )

    rows = [seen[k] for k in sorted(seen.keys())]
    return rows, max_comp


def _insert_sigtap_opm_sqlite(conn: sqlite3.Connection, rows: list[SigtapOpmRow]) -> None:
    sql = (
        "INSERT INTO sigtap_opm ("
        "co_procedimento, no_procedimento, no_procedimento_norm, "
        "subgrupo, no_subgrupo, no_subgrupo_norm, "
        "co_forma_organizacao, no_forma_organizacao, no_forma_organizacao_norm, "
        "modalidades, valor_sa_centavos, valor_sh_centavos, valor_sp_centavos, competencia"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [
            (
                r.co_procedimento,
                r.no_procedimento,
                r.no_procedimento_norm,
                r.subgrupo,
                r.no_subgrupo,
                r.no_subgrupo_norm,
                r.co_forma_organizacao,
                r.no_forma_organizacao,
                r.no_forma_organizacao_norm,
                "|".join(r.modalidades),
                r.valor_sa_centavos,
                r.valor_sh_centavos,
                r.valor_sp_centavos,
                r.competencia,
            )
            for r in rows
        ],
    )


def build_sigtap_opm_artifacts(
    *,
    input_path: Path,
    output_dir: Path,
    snapshot_tag: str,
    default_competencia: str | None = None,
    sqlite_conn: sqlite3.Connection | None = None,
    enforce_max_bytes: bool = True,
    max_gzip_bytes: int = SIGTAP_OPM_MAX_GZIP_BYTES,
) -> dict[str, Any]:
    """Compila ``sigtap/opm-sigtap.json.gz``, manifesto SHA-256 e tabela ``sigtap_opm``."""
    stats = SigtapOpmEtlStats()
    if input_path.is_dir() or zipfile.is_zipfile(input_path):
        rows, competencia = parse_sigtap_fixed_width(
            input_path,
            default_competencia=default_competencia,
            stats=stats,
        )
    else:
        rows, competencia = parse_sigtap_csv(
            input_path,
            default_competencia=default_competencia,
            stats=stats,
        )

    subgrupos = StrTable()
    formas = StrTable()
    modalidades_vocab = StrTable()
    packed_rows: list[list[Any]] = []
    for r in rows:
        packed_rows.append(
            [
                r.co_procedimento,
                r.no_procedimento,
                r.subgrupo,
                subgrupos.intern(r.no_subgrupo),
                r.co_forma_organizacao,
                formas.intern(r.no_forma_organizacao),
                [modalidades_vocab.intern(m) for m in r.modalidades],
                r.valor_sa_centavos,
                r.valor_sh_centavos,
                r.valor_sp_centavos,
                r.competencia,
            ]
        )

    payload: dict[str, Any] = {
        "schema_version": SIGTAP_OPM_SCHEMA_VERSION,
        "dataset": SIGTAP_OPM_DATASET,
        "snapshot_tag": snapshot_tag,
        "competencia": competencia,
        "subgrupos": subgrupos.items,
        "formas_organizacao": formas.items,
        "modalidades_vocab": modalidades_vocab.items,
        "rows": packed_rows,
    }

    sigtap_dir = output_dir / "sigtap"
    sigtap_dir.mkdir(parents=True, exist_ok=True)
    if not SAFE_SIGTAP_OPM_FILENAME_RE.match(SIGTAP_OPM_FILENAME):
        raise ValueError(f"Nome de artefato inseguro: {SIGTAP_OPM_FILENAME!r}.")
    gz_path = sigtap_dir / SIGTAP_OPM_FILENAME
    sha, byte_size = write_gzip_json(gz_path, payload)
    if enforce_max_bytes and byte_size > max_gzip_bytes:
        gz_path.unlink(missing_ok=True)
        raise ValueError(
            f"Artefato {SIGTAP_OPM_FILENAME} excedeu o orçamento compacto de "
            f"{max_gzip_bytes} bytes (obtido: {byte_size} bytes)."
        )

    if sqlite_conn is not None:
        with sqlite_conn:
            _insert_sigtap_opm_sqlite(sqlite_conn, rows)
            meta_tbl = sqlite_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
            ).fetchone()
            if meta_tbl and competencia is not None:
                sqlite_conn.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                    ("competencia_sigtap_opm", competencia),
                )

    generated_at = datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    manifest: dict[str, Any] = {
        "schema_version": SIGTAP_OPM_SCHEMA_VERSION,
        "dataset": SIGTAP_OPM_DATASET,
        "snapshot_tag": snapshot_tag,
        "generated_at": generated_at,
        "filename": SIGTAP_OPM_FILENAME,
        "sha256": sha,
        "byte_size": byte_size,
        "record_count": len(rows),
        "competencia": competencia,
        "stats": stats.to_dict(),
    }
    manifest_path = sigtap_dir / SIGTAP_OPM_MANIFEST_FILENAME
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def _ftp_retry_delay(
    attempt: int,
    initial_backoff: float,
    max_backoff: float,
    jitter: float,
) -> float:
    base_delay = min(max_backoff, initial_backoff * (2 ** (attempt - 1)))
    extra = random.uniform(0.0, base_delay * jitter) if jitter > 0 else 0.0
    return base_delay + extra


def _has_unsafe_ftp_char(raw: str) -> bool:
    if _SIGTAP_FTP_CTRL_RE.search(raw):
        return True
    return any(ch.isspace() or ch == "\\" or unicodedata.category(ch) in {"Cc", "Cf"} for ch in raw)


def _normalize_ftp_dir(raw_dir: str) -> str:
    if not raw_dir or _has_unsafe_ftp_char(raw_dir):
        raise LiveSourceError(f"Diretório FTP SIGTAP inválido: {raw_dir!r}.")
    if not raw_dir.startswith("/") or ".." in PurePosixPath(raw_dir).parts:
        raise LiveSourceError(f"Diretório FTP SIGTAP inseguro: {raw_dir!r}.")
    normalized = "/" + "/".join(p for p in PurePosixPath(raw_dir).parts if p not in {"/", ".", ""})
    return normalized


def validate_safe_sigtap_ftp_url(
    url: str,
    *,
    allowed_ftp_hosts: frozenset[str] = SIGTAP_ALLOWED_FTP_HOSTS,
    allowed_dir: str = SIGTAP_OFFICIAL_FTP_DIR,
) -> tuple[str, str, str]:
    """Valida URL ``ftp://`` estritamente restrita ao repositório oficial DATASUS SIGTAP."""
    if not url or _has_unsafe_ftp_char(url):
        raise LiveSourceError(f"URL FTP SIGTAP inválida ou com caracteres inseguros: {url!r}.")
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise LiveSourceError(f"URL FTP SIGTAP malformada: {url!r}.") from exc

    if parsed.scheme.lower() != "ftp" or not url.lower().startswith("ftp://"):
        raise LiveSourceError(f"Esquema FTP inválido em URL SIGTAP: {url!r}.")
    if parsed.query or parsed.fragment:
        raise LiveSourceError(f"Query string ou fragmento não permitidos em URL FTP: {url!r}.")

    raw_authority = re.split(r"[/?#]", url[len("ftp://") :], maxsplit=1)[0]
    if not raw_authority or "@" in raw_authority:
        raise LiveSourceError(f"Credenciais ou autoridade inválida em URL FTP: {url!r}.")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise LiveSourceError(f"Credenciais embutidas não permitidas em URL FTP: {url!r}.")
    if "[" in raw_authority or "]" in raw_authority:
        raise LiveSourceError(f"Literal IPv6 não permitido em URL FTP: {url!r}.")

    if ":" in raw_authority:
        raw_host_part, raw_port_part = raw_authority.split(":", 1)
        if ":" in raw_port_part or raw_port_part != "21":
            raise LiveSourceError(
                f"Porta FTP não permitida ({raw_port_part!r}) em URL SIGTAP: {url!r}."
            )
    else:
        raw_host_part = raw_authority

    host = parsed.hostname
    if not host:
        raise LiveSourceError(f"Hostname ausente em URL FTP SIGTAP: {url!r}.")
    host_l = host.lower()
    if host_l.startswith(".") or host_l.endswith(".") or raw_host_part.lower() != host_l:
        raise LiveSourceError(f"Hostname FTP inválido: {host!r}.")
    try:
        ipaddress.ip_address(host_l)
    except ValueError:
        pass
    else:
        raise LiveSourceError(f"Literal IP não permitido em URL FTP SIGTAP: {host!r}.")
    if (
        host_l == "localhost"
        or host_l.endswith(".localhost")
        or host_l.endswith(".local")
        or host_l.endswith(".internal")
    ):
        raise LiveSourceError(f"Host local/interno não permitido em URL FTP: {host!r}.")
    labels = host_l.split(".")
    if len(labels) < 2 or any(not _SIGTAP_DNS_LABEL_RE.fullmatch(lbl) for lbl in labels):
        raise LiveSourceError(f"Hostname DNS inválido em URL FTP SIGTAP: {host!r}.")

    norm_hosts = {h.strip().lower() for h in allowed_ftp_hosts if h.strip()}
    if not norm_hosts:
        raise LiveSourceError("Allowlist FTP SIGTAP vazia; recusando conexão.")
    gov_match = any(
        host_l == suffix or host_l.endswith(f".{suffix}") for suffix in OFFICIAL_GOV_HOST_SUFFIXES
    )
    if host_l not in norm_hosts or not gov_match:
        raise LiveSourceError(f"Host FTP fora da allowlist oficial DATASUS: {host!r}.")

    norm_dir = _normalize_ftp_dir(allowed_dir)
    raw_path = parsed.path
    if not raw_path or "\x00" in raw_path or "\\" in raw_path or ";" in raw_path:
        raise LiveSourceError(f"Caminho FTP SIGTAP inválido: {url!r}.")
    posix_path = PurePosixPath(raw_path)
    if not posix_path.is_absolute() or ".." in posix_path.parts:
        raise LiveSourceError(f"Path traversal detectado em URL FTP SIGTAP: {url!r}.")
    if posix_path.parent != PurePosixPath(norm_dir):
        raise LiveSourceError(f"Diretório FTP fora do caminho oficial ({norm_dir}): {raw_path!r}.")
    filename = posix_path.name
    if not _SIGTAP_ZIP_NAME_RE.fullmatch(filename):
        raise LiveSourceError(
            f"Nome de arquivo FTP não corresponde a TabelaUnificada_YYYYMM*.zip: {filename!r}."
        )
    return host_l, norm_dir, filename


def _close_ftp_quietly(ftp: ftplib.FTP | None) -> None:
    if ftp is None:
        return
    try:
        ftp.quit()
    except Exception:
        with suppress(Exception):
            ftp.close()


def discover_latest_sigtap_ftp_url(
    *,
    ftp_host: str = SIGTAP_OFFICIAL_FTP_HOST,
    ftp_dir: str = SIGTAP_OFFICIAL_FTP_DIR,
    allowed_ftp_hosts: frozenset[str] = SIGTAP_ALLOWED_FTP_HOSTS,
    timeout: float = 30.0,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    sleep_fn: Callable[[float], None] = time.sleep,
    ftp_factory: Callable[[], ftplib.FTP] | None = None,
) -> str:
    """Descobre o ZIP ``TabelaUnificada_YYYYMM*.zip`` mais recente no FTP oficial do DATASUS."""
    if max_attempts < 1:
        raise ValueError("max_attempts deve ser >= 1.")
    if timeout <= 0:
        raise ValueError("timeout deve ser > 0.")

    host_l = ftp_host.strip().lower()
    norm_dir = _normalize_ftp_dir(ftp_dir)
    # Reaproveita validação estrita de host oficial DATASUS.
    validate_safe_sigtap_ftp_url(
        f"ftp://{host_l}{norm_dir}/TabelaUnificada_202601.zip",
        allowed_ftp_hosts=allowed_ftp_hosts,
        allowed_dir=norm_dir,
    )

    last_exc: Exception | None = None
    entries: list[str] = []
    for attempt in range(1, max_attempts + 1):
        ftp: ftplib.FTP | None = None
        try:
            ftp = ftp_factory() if ftp_factory is not None else ftplib.FTP()
            ftp.connect(host_l, 21, timeout=timeout)
            ftp.login("anonymous", "anonymous@")
            ftp.set_pasv(True)
            entries = list(ftp.nlst(norm_dir))
            last_exc = None
            break
        except (OSError, EOFError, ftplib.Error) as exc:
            last_exc = exc
            if attempt >= max_attempts:
                break
            wait = _ftp_retry_delay(attempt, initial_backoff, max_backoff, jitter)
            sys.stderr.write(
                f"[saude-br-etl] tentativa FTP {attempt}/{max_attempts} falhou "
                f"({type(exc).__name__}: {exc}) em ftp://{host_l}{norm_dir}; "
                f"aguardando {wait:.1f}s...\n"
            )
            sleep_fn(wait)
        finally:
            _close_ftp_quietly(ftp)

    if last_exc is not None:
        raise LiveSourceError(
            f"Falha ao listar FTP oficial DATASUS ftp://{host_l}{norm_dir}: "
            f"{type(last_exc).__name__}: {last_exc}."
        ) from last_exc

    candidates: list[tuple[str, int, str, str]] = []
    for raw_entry in entries:
        entry = str(raw_entry).strip()
        if not entry or _has_unsafe_ftp_char(entry) or "\\" in entry:
            continue
        p = PurePosixPath(entry)
        if ".." in p.parts:
            continue
        if p.is_absolute() and p.parent != PurePosixPath(norm_dir):
            continue
        filename = p.name
        zip_match = _SIGTAP_ZIP_NAME_RE.fullmatch(filename)
        if not zip_match:
            continue
        candidate_url = f"ftp://{host_l}{norm_dir}/{filename}"
        try:
            validate_safe_sigtap_ftp_url(
                candidate_url,
                allowed_ftp_hosts=allowed_ftp_hosts,
                allowed_dir=norm_dir,
            )
        except LiveSourceError:
            continue
        version_num = int(zip_match.group(2)) if zip_match.group(2) is not None else -1
        candidates.append((zip_match.group(1), version_num, filename, candidate_url))

    if not candidates:
        raise LiveSourceError(
            f"Nenhum arquivo TabelaUnificada_YYYYMM*.zip encontrado em ftp://{host_l}{norm_dir}."
        )

    candidates.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return candidates[0][3]


def download_sigtap_ftp_file(
    url: str,
    dest: Path,
    *,
    allowed_ftp_hosts: frozenset[str] = SIGTAP_ALLOWED_FTP_HOSTS,
    allowed_dir: str = SIGTAP_OFFICIAL_FTP_DIR,
    timeout: float = 60.0,
    max_bytes: int = SIGTAP_MAX_LIVE_DOWNLOAD_BYTES,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    sleep_fn: Callable[[float], None] = time.sleep,
    ftp_factory: Callable[[], ftplib.FTP] | None = None,
) -> str:
    """Baixa ``TabelaUnificada_YYYYMM*.zip`` via FTP passivo oficial com limite e SHA-256."""
    if max_attempts < 1:
        raise ValueError("max_attempts deve ser >= 1.")
    if timeout <= 0:
        raise ValueError("timeout deve ser > 0.")
    if max_bytes < 1:
        raise ValueError("max_bytes deve ser >= 1.")

    host_l, norm_dir, filename = validate_safe_sigtap_ftp_url(
        url,
        allowed_ftp_hosts=allowed_ftp_hosts,
        allowed_dir=allowed_dir,
    )
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_name(f"{dest.name}.part")

    for attempt in range(1, max_attempts + 1):
        ftp: ftplib.FTP | None = None
        digest = hashlib.sha256()
        total = 0
        tmp_path.unlink(missing_ok=True)
        try:
            ftp = ftp_factory() if ftp_factory is not None else ftplib.FTP()
            ftp.connect(host_l, 21, timeout=timeout)
            ftp.login("anonymous", "anonymous@")
            ftp.set_pasv(True)
            ftp.cwd(norm_dir)
            try:
                remote_size = ftp.size(filename)
            except (OSError, EOFError, ftplib.Error):
                remote_size = None
            if isinstance(remote_size, int) and remote_size > max_bytes:
                raise LiveSourceError(
                    f"Tamanho FTP ({remote_size}) excede o limite de {max_bytes} bytes para {url}."
                )

            with tmp_path.open("wb") as out_fh:

                def _write_chunk(
                    chunk: bytes,
                    _out: IO[bytes] = out_fh,
                    _digest: Any = digest,
                ) -> None:
                    nonlocal total
                    if not chunk:
                        return
                    total += len(chunk)
                    if total > max_bytes:
                        raise LiveSourceError(
                            f"Download FTP excedeu o limite máximo de {max_bytes} bytes para {url}."
                        )
                    _out.write(chunk)
                    _digest.update(chunk)

                ftp.retrbinary(f"RETR {filename}", _write_chunk, blocksize=65_536)

            if total == 0:
                tmp_path.unlink(missing_ok=True)
                raise LiveSourceError(f"Resposta FTP vazia recebida de {url}.")
            os.replace(tmp_path, dest)
            return digest.hexdigest()
        except LiveSourceError:
            tmp_path.unlink(missing_ok=True)
            raise
        except (OSError, EOFError, ftplib.Error) as exc:
            tmp_path.unlink(missing_ok=True)
            if attempt >= max_attempts:
                raise LiveSourceError(
                    f"Falha FTP após {max_attempts} tentativa(s) ao baixar {url}: "
                    f"{type(exc).__name__}: {exc}."
                ) from exc
            wait = _ftp_retry_delay(attempt, initial_backoff, max_backoff, jitter)
            sys.stderr.write(
                f"[saude-br-etl] tentativa FTP {attempt}/{max_attempts} falhou "
                f"({type(exc).__name__}: {exc}) para {url}; aguardando {wait:.1f}s...\n"
            )
            sleep_fn(wait)
        finally:
            _close_ftp_quietly(ftp)

    raise LiveSourceError(f"Falha inesperada ao baixar {url}.")


def _scheme_priority(url: str) -> int:
    scheme = urllib.parse.urlsplit(url).scheme.lower()
    if scheme == "https":
        return 2
    if scheme == "http":
        return 1
    return 0


def discover_latest_sigtap_url(
    *,
    index_urls: tuple[str, ...] = SIGTAP_DISCOVERY_URLS,
    allowed_host_suffixes: tuple[str, ...] = OFFICIAL_GOV_HOST_SUFFIXES,
    allow_http_hosts: frozenset[str] = SIGTAP_ALLOWED_HTTP_HOSTS,
    allowed_ftp_hosts: frozenset[str] = SIGTAP_ALLOWED_FTP_HOSTS,
    timeout: float = 30.0,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    """Descobre a URL oficial mais recente de ``TabelaUnificada_YYYYMM*.zip`` em portais gov.br.

    Prioriza HTTPS, permite HTTP/80 estritamente para ``sigtap.datasus.gov.br`` /
    ``ftp2.datasus.gov.br`` por padrão e aceita links FTP oficiais de ``ftp2.datasus.gov.br``.
    Nunca fabrica URLs ou registros quando o portal está indisponível ou alterado.
    """
    candidates: list[tuple[str, int, int, str]] = []
    errors: list[str] = []

    for index_url in index_urls:
        try:
            body = fetch_url_resilient(
                index_url,
                allowed_host_suffixes=allowed_host_suffixes,
                allow_http_hosts=allow_http_hosts,
                timeout=timeout,
                max_bytes=SIGTAP_MAX_DISCOVERY_HTML_BYTES,
                max_attempts=max_attempts,
                initial_backoff=initial_backoff,
                max_backoff=max_backoff,
                jitter=jitter,
                max_redirects=max_redirects,
                accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
                sleep_fn=sleep_fn,
            )
        except LiveSourceError as exc:
            errors.append(f"{index_url}: {exc}")
            continue

        page_text = body.decode("utf-8", errors="replace")
        for raw_href in extract_html_hrefs(page_text):
            resolved = urllib.parse.urljoin(index_url, raw_href)
            if resolved.lower().startswith("ftp://"):
                try:
                    _host, _dir, ftp_name = validate_safe_sigtap_ftp_url(
                        resolved,
                        allowed_ftp_hosts=allowed_ftp_hosts,
                    )
                except LiveSourceError:
                    continue
                zip_match = _SIGTAP_ZIP_NAME_RE.fullmatch(ftp_name)
                if zip_match:
                    version_num = int(zip_match.group(2)) if zip_match.group(2) is not None else -1
                    candidates.append((zip_match.group(1), version_num, 0, resolved))
                continue

            try:
                safe_url = validate_safe_remote_url(
                    resolved,
                    allowed_host_suffixes=allowed_host_suffixes,
                    allow_http_hosts=allow_http_hosts,
                )
            except LiveSourceError:
                continue
            path_part = urllib.parse.urlsplit(safe_url).path
            zip_match = _SIGTAP_ZIP_NAME_RE.search(path_part)
            if zip_match:
                version_num = int(zip_match.group(2)) if zip_match.group(2) is not None else -1
                candidates.append(
                    (zip_match.group(1), version_num, _scheme_priority(safe_url), safe_url)
                )

    if not candidates:
        detail = "; ".join(errors) if errors else "nenhum link TabelaUnificada_YYYYMM*.zip válido"
        raise LiveSourceError(
            f"Não foi possível descobrir pacote SIGTAP oficial nos portais consultados ({detail})."
        )

    candidates.sort(key=lambda item: (item[0], item[1], item[2], item[3]), reverse=True)
    return candidates[0][3]


def fetch_sigtap_opm_live(
    *,
    dest_path: Path,
    sigtap_url: str | None = None,
    index_urls: tuple[str, ...] = SIGTAP_DISCOVERY_URLS,
    allowed_host_suffixes: tuple[str, ...] = OFFICIAL_GOV_HOST_SUFFIXES,
    allow_http_hosts: frozenset[str] = SIGTAP_ALLOWED_HTTP_HOSTS,
    allowed_ftp_hosts: frozenset[str] = SIGTAP_ALLOWED_FTP_HOSTS,
    enable_ftp_fallback: bool = True,
    ftp_factory: Callable[[], ftplib.FTP] | None = None,
    timeout: float = 60.0,
    max_bytes: int = SIGTAP_MAX_LIVE_DOWNLOAD_BYTES,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    max_zip_members: int = DEFAULT_MAX_ZIP_MEMBERS,
    max_zip_uncompressed_bytes: int = MAX_ZIP_UNCOMPRESSED_BYTES,
    max_zip_ratio: int = DEFAULT_MAX_ZIP_RATIO,
    min_rows: int = SIGTAP_OPM_MIN_LIVE_ROWS,
    default_competencia: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[str, str, int]:
    """Baixa e valida pacote SIGTAP Grupo 07 live; retorna ``(url, sha256, row_count)``."""
    if min_rows < 1:
        raise ValueError("min_rows deve ser >= 1.")

    explicit_url = sigtap_url.strip() if sigtap_url is not None else ""
    if explicit_url:
        if explicit_url.lower().startswith("ftp://"):
            validate_safe_sigtap_ftp_url(explicit_url, allowed_ftp_hosts=allowed_ftp_hosts)
            resolved_url = explicit_url
        else:
            resolved_url = validate_safe_remote_url(
                explicit_url,
                allowed_host_suffixes=allowed_host_suffixes,
                allow_http_hosts=allow_http_hosts,
            )
    else:
        try:
            resolved_url = discover_latest_sigtap_url(
                index_urls=index_urls,
                allowed_host_suffixes=allowed_host_suffixes,
                allow_http_hosts=allow_http_hosts,
                allowed_ftp_hosts=allowed_ftp_hosts,
                timeout=timeout,
                max_attempts=max_attempts,
                initial_backoff=initial_backoff,
                max_backoff=max_backoff,
                jitter=jitter,
                max_redirects=max_redirects,
                sleep_fn=sleep_fn,
            )
        except LiveSourceError as web_exc:
            if not enable_ftp_fallback:
                raise
            try:
                resolved_url = discover_latest_sigtap_ftp_url(
                    allowed_ftp_hosts=allowed_ftp_hosts,
                    timeout=timeout,
                    max_attempts=max_attempts,
                    initial_backoff=initial_backoff,
                    max_backoff=max_backoff,
                    jitter=jitter,
                    sleep_fn=sleep_fn,
                    ftp_factory=ftp_factory,
                )
            except LiveSourceError as ftp_exc:
                raise LiveSourceError(
                    f"Auto-descoberta SIGTAP falhou via HTTP(S) ({web_exc}) e FTP ({ftp_exc}). "
                    "Informe manualmente --sigtap-opm-url ou --sigtap-opm-file."
                ) from ftp_exc

    if resolved_url.lower().startswith("ftp://"):
        sha256_hex = download_sigtap_ftp_file(
            resolved_url,
            dest_path,
            allowed_ftp_hosts=allowed_ftp_hosts,
            timeout=timeout,
            max_bytes=max_bytes,
            max_attempts=max_attempts,
            initial_backoff=initial_backoff,
            max_backoff=max_backoff,
            jitter=jitter,
            sleep_fn=sleep_fn,
            ftp_factory=ftp_factory,
        )
    else:
        sha256_hex = download_url_resilient(
            resolved_url,
            dest_path,
            allowed_host_suffixes=allowed_host_suffixes,
            allow_http_hosts=allow_http_hosts,
            timeout=timeout,
            max_bytes=max_bytes,
            max_attempts=max_attempts,
            initial_backoff=initial_backoff,
            max_backoff=max_backoff,
            jitter=jitter,
            max_redirects=max_redirects,
            sleep_fn=sleep_fn,
        )

    try:
        if not dest_path.exists() or dest_path.stat().st_size == 0:
            raise LiveSourceError(f"Pacote SIGTAP baixado está vazio: {resolved_url}.")
        with dest_path.open("rb") as fh:
            sample = fh.read(512)
        if looks_like_html_payload(sample):
            raise LiveSourceError(
                f"Resposta HTML de erro recebida no lugar de pacote SIGTAP: {resolved_url}."
            )

        url_path = urllib.parse.urlsplit(resolved_url).path.lower()
        is_zip = zipfile.is_zipfile(dest_path)
        if is_zip:
            validate_zip_archive(
                dest_path,
                max_members=max_zip_members,
                max_member_bytes=max_zip_uncompressed_bytes,
                max_total_uncompressed_bytes=max_zip_uncompressed_bytes,
                max_ratio=max_zip_ratio,
            )
            rows, _comp = parse_sigtap_fixed_width(
                dest_path,
                default_competencia=default_competencia,
                max_zip_uncompressed_bytes=max_zip_uncompressed_bytes,
            )
        elif dest_path.suffix.lower() == ".csv" or url_path.endswith(".csv"):
            rows, _comp = parse_sigtap_csv(
                dest_path,
                default_competencia=default_competencia,
            )
        else:
            raise LiveSourceError(
                f"Payload SIGTAP baixado não é um ZIP válido nem CSV: {resolved_url}."
            )

        if len(rows) < min_rows:
            raise LiveSourceError(
                f"SIGTAP Grupo 07 abaixo do mínimo esperado ({len(rows)} < {min_rows}) "
                f"em {resolved_url}."
            )
        return resolved_url, sha256_hex, len(rows)
    except LiveSourceError:
        dest_path.unlink(missing_ok=True)
        raise
    except (ValueError, OSError, zipfile.BadZipFile, UnicodeDecodeError) as exc:
        dest_path.unlink(missing_ok=True)
        raise LiveSourceError(f"Pacote SIGTAP inválido em {resolved_url}: {exc}") from exc


def download_and_build_sigtap_opm(
    *,
    sigtap_url: str,
    output_dir: Path,
    snapshot_tag: str,
    default_competencia: str | None = None,
    sqlite_conn: sqlite3.Connection | None = None,
    allow_file: bool = False,
) -> dict[str, Any]:
    """Baixa pacote SIGTAP (allowlist HTTPS + retry/backoff) e compila os artefatos OPM."""
    with tempfile.TemporaryDirectory(prefix="saude-br-sigtap-opm-") as tmp:
        dest = Path(tmp) / "sigtap_input.zip"
        download_file(sigtap_url, dest, allow_file=allow_file)
        return build_sigtap_opm_artifacts(
            input_path=dest,
            output_dir=output_dir,
            snapshot_tag=snapshot_tag,
            default_competencia=default_competencia,
            sqlite_conn=sqlite_conn,
        )


__all__ = [
    "DEFAULT_SUBGRUPO_NOMES",
    "MAX_CENTAVOS",
    "MAX_ZIP_UNCOMPRESSED_BYTES",
    "SAFE_SIGTAP_OPM_FILENAME_RE",
    "SIGTAP_ALLOWED_FTP_HOSTS",
    "SIGTAP_ALLOWED_HTTP_HOSTS",
    "SIGTAP_DISCOVERY_URLS",
    "SIGTAP_MAX_DISCOVERY_HTML_BYTES",
    "SIGTAP_MAX_LIVE_DOWNLOAD_BYTES",
    "SIGTAP_OFFICIAL_FTP_DIR",
    "SIGTAP_OFFICIAL_FTP_HOST",
    "SIGTAP_OPM_DATASET",
    "SIGTAP_OPM_FILENAME",
    "SIGTAP_OPM_MANIFEST_FILENAME",
    "SIGTAP_OPM_MAX_GZIP_BYTES",
    "SIGTAP_OPM_MIN_LIVE_ROWS",
    "SIGTAP_OPM_SCHEMA_VERSION",
    "SigtapLayoutField",
    "SigtapOpmEtlStats",
    "SigtapOpmRow",
    "build_sigtap_opm_artifacts",
    "discover_latest_sigtap_ftp_url",
    "discover_latest_sigtap_url",
    "download_and_build_sigtap_opm",
    "download_sigtap_ftp_file",
    "fetch_sigtap_opm_live",
    "normalize_competencia",
    "parse_centavos_csv",
    "parse_centavos_fixed",
    "parse_sigtap_csv",
    "parse_sigtap_fixed_width",
    "parse_sigtap_layout",
    "validate_safe_sigtap_ftp_url",
]
