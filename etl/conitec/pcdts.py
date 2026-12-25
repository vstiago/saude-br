"""ETL streaming do índice oficial de PCDTs e recomendações CONITEC (Ministério da Saúde).

Suporta dois formatos de entrada (extensão estrita ``.csv`` ou ``.json``):
1. **CSV tabular** (delimitador ``;`` ou ``,``): rejeita linhas com colunas extras
   (``raw_row.get(None)``) ou linhas truncadas com colunas ausentes.
2. **JSON** (lista de objetos ou objeto contendo ``records``/``rows``/``itens``):
   rejeita coerção de campos não-string.

Políticas determinísticas e de segurança:
- Metadados estritamente regulatórios/portarias (zero recomendação terapêutica, zero PII).
- Detecção de encoding em streaming estrito de memória limitada (passe 1 valida
  ``utf-8-sig`` -> ``cp1252`` -> ``latin-1``; passe 2 decodifica com ``errors="strict"``,
  zero corrupção ``\\ufffd``).
- Enums normalizados estritos:
  - ``tipo_documento`` ∈ ``{"pcdt", "ddt", "protocolo_uso", "diretriz", "recomendacao_tecnologia"}``
  - ``status_recomendacao`` ∈ ``{"incorporado", "nao_incorporado", "em_analise",
    "excluido", "vigente"}``
- Datas ``data_publicacao`` (aceita ``YYYY-MM-DD`` e ``dd/mm/aaaa``, normalizando para ISO
  estrito; anulável quando ausente/em análise) e ``data_atualizacao`` (ISO estrito) validadas
  contra calendário gregoriano real.
- ``url_oficial`` exige ``https://`` estrito em domínio oficial ``gov.br`` (rejeita ``http://``,
  ``//``, ``javascript:``, ``data:``, credenciais embutidas, barras invertidas, caracteres de
  controle e domínios não oficiais).
- ``id_registro``: identificador ASCII seguro; somente quando a coluna/chave ``id_registro``
  estiver ausente no arquivo de entrada é aplicado fallback determinístico por prefixo SHA-256
  (``conitec-<16 hex>``) derivado dos campos canônicos do registro.
- Deduplicação determinística por ``id_registro`` (primeiro registro válido prevalece).
- Verifica orçamento ``max_gzip_bytes`` (< 250 KB) ANTES de gravar no SQLite e remove o
  ``.json.gz`` excedente em caso de falha.
"""

from __future__ import annotations

import codecs
import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import sys
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

from etl.common import (
    DEFAULT_MAX_REDIRECTS,
    OFFICIAL_GOV_HOST_SUFFIXES,
    LiveSourceError,
    StrTable,
    download_url_resilient,
    extract_html_hrefs,
    fetch_url_resilient,
    looks_like_html_payload,
    normalize_text,
    resolve_column,
    validate_safe_remote_url,
    write_gzip_json,
)

csv.field_size_limit(min(sys.maxsize, 10_000_000))

CONITEC_PCDTS_SCHEMA_VERSION = 1
CONITEC_PCDTS_DATASET = "conitec_pcdts"
CONITEC_PCDTS_FILENAME = "conitec-pcdts.json.gz"
CONITEC_PCDTS_MANIFEST_FILENAME = "conitec-pcdts-manifest.json"
CONITEC_PCDTS_MAX_GZIP_BYTES = 250 * 1024
SAFE_CONITEC_PCDTS_FILENAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]*\.json\.gz$")

_CONITEC_PCDT_BASE = (
    "https://www.gov.br/conitec/pt-br/assuntos/avaliacao-de-tecnologias-em-saude/"
    "protocolos-clinicos-e-diretrizes-terapeuticas"
)
CONITEC_HTML_CATALOG_PAGES: tuple[tuple[str, str], ...] = (
    (f"{_CONITEC_PCDT_BASE}/pcdt", "pcdt"),
    (f"{_CONITEC_PCDT_BASE}/ddt", "ddt"),
    (f"{_CONITEC_PCDT_BASE}/protocolos-de-uso-pu", "protocolo_uso"),
    (f"{_CONITEC_PCDT_BASE}/diretrizes-brasileiras-db", "diretriz"),
)
CONITEC_DISCOVERY_URLS: tuple[str, ...] = (
    f"{_CONITEC_PCDT_BASE}/pcdt",
    f"{_CONITEC_PCDT_BASE}/ddt",
    _CONITEC_PCDT_BASE,
    "https://dadosabertos.saude.gov.br/dataset?q=conitec",
)
CONITEC_PCDTS_MIN_LIVE_ROWS = 20
CONITEC_MAX_LIVE_DOWNLOAD_BYTES = 16 * 1024 * 1024
CONITEC_MAX_DISCOVERY_HTML_BYTES = 4 * 1024 * 1024
_CONITEC_DATA_HINT_RE = re.compile(r"(?:pcdt|protocolo|conitec|diretriz|recomendac)", re.I)
_CONITEC_PUB_DATE_RE = re.compile(
    r"(?:publicada|republicada)\s*(?:em)?\s*(\d{1,2})\s*[º°]?\s*/\s*(\d{1,2})\s*/\s*(\d{4})",
    re.I,
)
_CONITEC_PAREN_DATE_RE = re.compile(r"\((\d{1,2})\s*[º°]?\s*/\s*(\d{1,2})\s*/\s*(\d{4})\)?")
_CONITEC_ANY_DATE_RE = re.compile(r"\b(\d{1,2})\s*[º°]?\s*/\s*(\d{1,2})\s*/\s*(\d{4})\b")
_CONITEC_NORMATIVE_HINT_RE = re.compile(
    r"\b(?:portaria|resolu[çc][ãa]o|delibera[çc][ãa]o|decreto)\b", re.I
)
_CONITEC_HEADER_COL0_RE = re.compile(
    r"^(?:condi[çc][ãa]o|protocolo|t[íi]tulo|documento|diretriz|pcdt|ddt)$", re.I
)
_CONITEC_HEADER_COL1_RE = re.compile(r"^(?:portaria|ato\s+normativo|norma|publica[çc][ãa]o)$", re.I)
_CONITEC_EDITORIAL_SUFFIX_RE = re.compile(
    r"\s*(?:\((?:anexo|portaria|veja|alterad|atualizad)[^)]*\)|"
    r"-\s*(?:anexo|portaria|alterad|atualizad).*)$",
    re.I,
)
_CONITEC_BACKEND_ERROR_MARKERS: tuple[str, ...] = (
    "o backend não está respondendo",
    "o backend nao esta respondendo",
)

TIPO_DOCUMENTO_VALUES: tuple[str, ...] = (
    "pcdt",
    "ddt",
    "protocolo_uso",
    "diretriz",
    "recomendacao_tecnologia",
)
STATUS_RECOMENDACAO_VALUES: tuple[str, ...] = (
    "incorporado",
    "nao_incorporado",
    "em_analise",
    "excluido",
    "vigente",
)

_CTRL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,63}$")
_ISO_DATE_RE = re.compile(r"^([0-9]{4})-([0-9]{2})-([0-9]{2})$")
_BR_DATE_RE = re.compile(r"^([0-9]{2})/([0-9]{2})/([0-9]{4})$")
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_MIN_YEAR = 1900
_MAX_YEAR = 2100

_TIPO_DOCUMENTO_ALIASES: dict[str, str] = {
    "PCDT": "pcdt",
    "PROTOCOLO CLINICO": "pcdt",
    "PROTOCOLO CLINICO E DIRETRIZ TERAPEUTICA": "pcdt",
    "PROTOCOLO CLINICO E DIRETRIZES TERAPEUTICAS": "pcdt",
    "PROTOCOLOS CLINICOS E DIRETRIZES TERAPEUTICAS": "pcdt",
    "DDT": "ddt",
    "DIRETRIZ DIAGNOSTICA E TERAPEUTICA": "ddt",
    "DIRETRIZES DIAGNOSTICAS E TERAPEUTICAS": "ddt",
    "PROTOCOLO USO": "protocolo_uso",
    "PROTOCOLO DE USO": "protocolo_uso",
    "PROTOCOLO DE USO NO SUS": "protocolo_uso",
    "DIRETRIZ": "diretriz",
    "DIRETRIZES": "diretriz",
    "DIRETRIZ CLINICA": "diretriz",
    "DIRETRIZ DE ATENCAO": "diretriz",
    "DIRETRIZ METODOLOGICA": "diretriz",
    "DIRETRIZ NACIONAL": "diretriz",
    "DIRETRIZES NACIONAIS": "diretriz",
    "DIRETRIZ BRASILEIRA": "diretriz",
    "DIRETRIZES BRASILEIRAS": "diretriz",
    "RECOMENDACAO TECNOLOGIA": "recomendacao_tecnologia",
    "RECOMENDACAO DE TECNOLOGIA": "recomendacao_tecnologia",
    "RECOMENDACAO": "recomendacao_tecnologia",
    "RECOMENDACAO CONITEC": "recomendacao_tecnologia",
    "RELATORIO DE RECOMENDACAO": "recomendacao_tecnologia",
    "RELATORIO DE RECOMENDACOES": "recomendacao_tecnologia",
    "DECISAO DE INCORPORACAO": "recomendacao_tecnologia",
}

_STATUS_RECOMENDACAO_ALIASES: dict[str, str] = {
    "INCORPORADO": "incorporado",
    "INCORPORADA": "incorporado",
    "INCORPORADO AO SUS": "incorporado",
    "INCORPORADA AO SUS": "incorporado",
    "INCORPORACAO": "incorporado",
    "INCORPORADO COM ALTERACAO": "incorporado",
    "AMPLIACAO DE USO": "incorporado",
    "FAVORAVEL": "incorporado",
    "RECOMENDACAO FAVORAVEL": "incorporado",
    "APROVADO": "incorporado",
    "APROVADA": "incorporado",
    "NAO INCORPORADO": "nao_incorporado",
    "NAO INCORPORADA": "nao_incorporado",
    "NAO INCORPORADO AO SUS": "nao_incorporado",
    "NAO INCORPORADA AO SUS": "nao_incorporado",
    "NAO INCORPORACAO": "nao_incorporado",
    "DESFAVORAVEL": "nao_incorporado",
    "RECOMENDACAO DESFAVORAVEL": "nao_incorporado",
    "NAO RECOMENDADO": "nao_incorporado",
    "NAO RECOMENDADA": "nao_incorporado",
    "REJEITADO": "nao_incorporado",
    "INDEFERIDO": "nao_incorporado",
    "EM ANALISE": "em_analise",
    "EM AVALIACAO": "em_analise",
    "CONSULTA PUBLICA": "em_analise",
    "EM CONSULTA PUBLICA": "em_analise",
    "EM ELABORACAO": "em_analise",
    "EM ATUALIZACAO": "em_analise",
    "EM DELIBERACAO": "em_analise",
    "PENDENTE": "em_analise",
    "AGUARDANDO DECISAO": "em_analise",
    "PRELIMINAR": "em_analise",
    "EXCLUIDO": "excluido",
    "EXCLUIDA": "excluido",
    "EXCLUIDO DO SUS": "excluido",
    "EXCLUIDA DO SUS": "excluido",
    "EXCLUSAO": "excluido",
    "REVOGADO": "excluido",
    "REVOGADA": "excluido",
    "DESINCORPORADO": "excluido",
    "DESINCORPORADA": "excluido",
    "VIGENTE": "vigente",
    "ATIVO": "vigente",
    "ATIVA": "vigente",
    "EM VIGOR": "vigente",
    "PUBLICADO": "vigente",
    "PUBLICADA": "vigente",
    "ATUALIZADO": "vigente",
    "ATUALIZADA": "vigente",
}

_ALLOWED_ID_KEYS = ("id_registro", "id", "codigo", "co_registro", "numero_registro")
_ALLOWED_TITULO_KEYS = ("titulo", "nome_documento", "protocolo", "pcdt", "documento", "no_titulo")
_ALLOWED_TIPO_KEYS = ("tipo_documento", "tipo", "categoria", "classificacao")
_ALLOWED_PORTARIA_KEYS = (
    "portaria_vigente",
    "portaria",
    "ato_normativo",
    "norma",
    "portaria_publicacao",
)
_ALLOWED_DATA_KEYS = (
    "data_publicacao",
    "dt_publicacao",
    "data",
    "data_portaria",
    "publicacao",
)
_ALLOWED_STATUS_KEYS = (
    "status_recomendacao",
    "status",
    "situacao",
    "recomendacao",
    "decisao",
)
_ALLOWED_TECNOLOGIA_KEYS = (
    "tecnologia_ou_condicao",
    "tecnologia",
    "condicao",
    "condicao_clinica",
    "medicamento",
    "patologia",
    "agravo",
    "assunto",
    "doenca",
)
_ALLOWED_URL_KEYS = ("url_oficial", "url", "link", "link_oficial", "endereco_oficial")


@dataclass(frozen=True, slots=True)
class ConitecPcdtRow:
    """Registro validado do índice oficial de PCDTs e recomendações CONITEC."""

    id_registro: str
    titulo: str
    titulo_norm: str
    tipo_documento: str
    portaria_vigente: str
    portaria_norm: str
    data_publicacao: str | None
    status_recomendacao: str
    tecnologia_ou_condicao: str
    tecnologia_norm: str
    url_oficial: str


@dataclass(slots=True)
class ConitecPcdtsEtlStats:
    """Estatísticas auditáveis de parsing e validação do ETL CONITEC/PCDTs."""

    total_rows_read: int = 0
    rejected_lines: int = 0
    rejected_ids: int = 0
    rejected_text: int = 0
    rejected_tipo: int = 0
    rejected_status: int = 0
    rejected_dates: int = 0
    rejected_urls: int = 0
    duplicates_skipped: int = 0
    generated_ids: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "total_rows_read": self.total_rows_read,
            "rejected_lines": self.rejected_lines,
            "rejected_ids": self.rejected_ids,
            "rejected_text": self.rejected_text,
            "rejected_tipo": self.rejected_tipo,
            "rejected_status": self.rejected_status,
            "rejected_dates": self.rejected_dates,
            "rejected_urls": self.rejected_urls,
            "duplicates_skipped": self.duplicates_skipped,
            "generated_ids": self.generated_ids,
        }


def _clean_text(raw: str) -> str:
    return " ".join(raw.strip().split())


def _has_ctrl(raw: str) -> bool:
    return bool(_CTRL_CHAR_RE.search(raw))


def _fold_label(raw: str) -> str:
    return normalize_text(raw.replace("_", " ").replace("-", " "))


def normalize_tipo_documento(raw: str) -> str | None:
    """Normaliza rótulo oficial de tipo documental CONITEC para enum estrito."""
    if _has_ctrl(raw):
        return None
    norm = _fold_label(raw)
    if not norm:
        return None
    return _TIPO_DOCUMENTO_ALIASES.get(norm)


def normalize_status_recomendacao(raw: str) -> str | None:
    """Normaliza status/decisão oficial CONITEC para enum estrito."""
    if _has_ctrl(raw):
        return None
    norm = _fold_label(raw)
    if not norm:
        return None
    return _STATUS_RECOMENDACAO_ALIASES.get(norm)


def validate_strict_iso_date(raw: str) -> str | None:
    """Valida data estrita ``YYYY-MM-DD`` contra calendário gregoriano real."""
    if _has_ctrl(raw):
        return None
    clean = raw.strip()
    m = _ISO_DATE_RE.fullmatch(clean)
    if not m:
        return None
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if year < _MIN_YEAR or year > _MAX_YEAR:
        return None
    try:
        parsed = date(year, month, day)
    except ValueError:
        return None
    return parsed.isoformat()


def normalize_data_publicacao(raw: str) -> str | None:
    """Normaliza ``YYYY-MM-DD`` ou ``dd/mm/aaaa`` para ISO ``YYYY-MM-DD`` estrito."""
    if _has_ctrl(raw):
        return None
    clean = raw.strip()
    if not clean:
        return None
    iso = validate_strict_iso_date(clean)
    if iso is not None:
        return iso
    m_br = _BR_DATE_RE.fullmatch(clean)
    if not m_br:
        return None
    day, month, year = int(m_br.group(1)), int(m_br.group(2)), int(m_br.group(3))
    if year < _MIN_YEAR or year > _MAX_YEAR:
        return None
    try:
        parsed = date(year, month, day)
    except ValueError:
        return None
    return parsed.isoformat()


def validate_official_conitec_url(raw: str) -> str | None:
    """Valida ``https://`` estrito em domínio oficial ``gov.br`` sem credenciais/controle."""
    if not raw or _has_ctrl(raw) or any(ch.isspace() for ch in raw) or "\\" in raw:
        return None
    if not raw.lower().startswith("https://"):
        return None
    raw_authority = re.split(r"[/?#]", raw[len("https://") :], maxsplit=1)[0]
    if not raw_authority or "@" in raw_authority:
        return None
    try:
        parsed = urllib.parse.urlsplit(raw)
    except ValueError:
        return None
    if parsed.scheme.lower() != "https":
        return None
    if parsed.username or parsed.password or "@" in parsed.netloc:
        return None
    if ":" in raw_authority:
        raw_host_part, raw_port_part = raw_authority.split(":", 1)
        if ":" in raw_port_part or raw_port_part != "443":
            return None
    else:
        raw_host_part = raw_authority
    host = parsed.hostname
    if not host:
        return None
    host_l = host.lower()
    if host_l.endswith(".") or host_l.startswith("."):
        return None
    if raw_host_part.lower() != host_l:
        return None
    labels = host_l.split(".")
    if any(not _DNS_LABEL_RE.fullmatch(lbl) for lbl in labels):
        return None
    if host_l != "gov.br" and not host_l.endswith(".gov.br"):
        return None
    return raw


def _derive_deterministic_id(
    tipo_documento: str,
    titulo: str,
    tecnologia_ou_condicao: str,
    portaria_vigente: str,
    data_publicacao: str | None,
    status_recomendacao: str,
    url_oficial: str,
) -> str:
    canonical = json.dumps(
        [
            tipo_documento,
            normalize_text(titulo),
            normalize_text(tecnologia_ou_condicao),
            normalize_text(portaria_vigente),
            data_publicacao,
            status_recomendacao,
            url_oficial,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return f"conitec-{digest}"


def _detect_encoding_from_stream_factory(open_bin: Any) -> str:
    """Detecta encoding validando o fluxo inteiro com memória limitada (passe 1 de 2).

    Ordem estrita: ``utf-8-sig`` -> ``cp1252`` -> ``latin-1``.
    Rejeita BOM UTF-8 (``\\xef\\xbb\\xbf``) combinado com bytes UTF-8 inválidos.
    """
    candidates: list[tuple[str, codecs.IncrementalDecoder]] = [
        ("utf-8-sig", codecs.getincrementaldecoder("utf-8-sig")(errors="strict")),
        ("cp1252", codecs.getincrementaldecoder("cp1252")(errors="strict")),
    ]
    starts_with_utf8_bom = False
    first_chunk = True
    with open_bin() as bin_stream:
        while True:
            chunk = bin_stream.read(65_536)
            if not chunk:
                break
            if first_chunk:
                starts_with_utf8_bom = chunk.startswith(b"\xef\xbb\xbf")
                first_chunk = False
            alive: list[tuple[str, codecs.IncrementalDecoder]] = []
            for enc, decoder in candidates:
                try:
                    decoder.decode(chunk, final=False)
                    alive.append((enc, decoder))
                except UnicodeDecodeError:
                    continue
            candidates = alive
            if not candidates:
                if starts_with_utf8_bom:
                    raise ValueError(
                        "Encoding inconsistente: BOM UTF-8 detectado com bytes inválidos em UTF-8."
                    )
                return "latin-1"

    for enc, decoder in candidates:
        try:
            decoder.decode(b"", final=True)
            if starts_with_utf8_bom and enc != "utf-8-sig":
                raise ValueError(
                    "Encoding inconsistente: BOM UTF-8 detectado com bytes inválidos em UTF-8."
                )
            return enc
        except UnicodeDecodeError:
            continue
    if starts_with_utf8_bom:
        raise ValueError(
            "Encoding inconsistente: BOM UTF-8 detectado com bytes inválidos em UTF-8."
        )
    return "latin-1"


def _build_fieldmap(headers: list[str]) -> dict[str, str]:
    fmap: dict[str, str] = {}
    for h in headers:
        norm = normalize_text(h)
        if norm:
            fmap.setdefault(norm, h)
            fmap.setdefault(norm.replace(" ", "_"), h)
    return fmap


def _resolve_upper_candidates(keys: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(k.upper() for k in keys)


def _validate_and_build_row(
    *,
    id_present: bool,
    raw_id: str,
    raw_titulo: str,
    raw_tipo: str,
    raw_portaria: str,
    raw_data: str | None,
    raw_status: str,
    raw_tecnologia: str,
    raw_url: str,
    seen: dict[str, ConitecPcdtRow],
    stats: ConitecPcdtsEtlStats,
) -> None:
    if (
        _has_ctrl(raw_titulo)
        or _has_ctrl(raw_tecnologia)
        or _has_ctrl(raw_portaria)
        or (id_present and _has_ctrl(raw_id))
    ):
        stats.rejected_text += 1
        return

    titulo = _clean_text(raw_titulo)
    tecnologia = _clean_text(raw_tecnologia)
    portaria = _clean_text(raw_portaria)
    if not titulo or not tecnologia:
        stats.rejected_text += 1
        return

    tipo = normalize_tipo_documento(raw_tipo)
    if tipo is None:
        stats.rejected_tipo += 1
        return

    status = normalize_status_recomendacao(raw_status)
    if status is None:
        stats.rejected_status += 1
        return

    data_pub: str | None
    if raw_data is None or not raw_data.strip():
        data_pub = None
    else:
        data_pub = normalize_data_publicacao(raw_data)
        if data_pub is None:
            stats.rejected_dates += 1
            return

    url_oficial = validate_official_conitec_url(raw_url)
    if url_oficial is None:
        stats.rejected_urls += 1
        return

    if id_present:
        id_reg = raw_id.strip()
        if not id_reg or ".." in id_reg or not _SAFE_ID_RE.fullmatch(id_reg):
            stats.rejected_ids += 1
            return
    else:
        id_reg = _derive_deterministic_id(
            tipo,
            titulo,
            tecnologia,
            portaria,
            data_pub,
            status,
            url_oficial,
        )
        stats.generated_ids += 1

    if id_reg in seen:
        stats.duplicates_skipped += 1
        return

    seen[id_reg] = ConitecPcdtRow(
        id_registro=id_reg,
        titulo=titulo,
        titulo_norm=normalize_text(titulo),
        tipo_documento=tipo,
        portaria_vigente=portaria,
        portaria_norm=normalize_text(portaria),
        data_publicacao=data_pub,
        status_recomendacao=status,
        tecnologia_ou_condicao=tecnologia,
        tecnologia_norm=normalize_text(tecnologia),
        url_oficial=url_oficial,
    )


def _check_extension(input_path: Path) -> str:
    ext = input_path.suffix.lower()
    if ext not in {".csv", ".json"}:
        raise ValueError(
            f"Extensão não suportada para ETL CONITEC/PCDTs: {input_path.name!r}. "
            "Use apenas '.csv' ou '.json'."
        )
    return ext


def _resolve_validated_data_atualizacao(
    explicit: str | None,
    embedded: str | None,
    rows: list[ConitecPcdtRow],
) -> str | None:
    if explicit is not None:
        valid = validate_strict_iso_date(explicit)
        if valid is None:
            raise ValueError(
                f"data_atualizacao inválida (exige ISO YYYY-MM-DD real): {explicit!r}."
            )
        return valid
    if embedded is not None:
        valid = validate_strict_iso_date(embedded)
        if valid is None:
            raise ValueError(
                f"data_atualizacao embutida inválida (exige ISO YYYY-MM-DD real): {embedded!r}."
            )
        return valid
    dates = [r.data_publicacao for r in rows if r.data_publicacao is not None]
    return max(dates) if dates else None


def parse_conitec_csv(
    csv_path: Path,
    *,
    stats: ConitecPcdtsEtlStats | None = None,
) -> list[ConitecPcdtRow]:
    """Lê export/fixture CSV CONITEC/PCDTs via streaming com detecção estrita de encoding."""
    if _check_extension(csv_path) != ".csv":
        raise ValueError(f"Esperado arquivo .csv: {csv_path.name!r}.")
    etl_stats = stats if stats is not None else ConitecPcdtsEtlStats()

    encoding = _detect_encoding_from_stream_factory(lambda: csv_path.open("rb"))
    with csv_path.open("r", encoding=encoding, errors="strict", newline="") as fh:
        first_line = fh.readline()
    delimiter = ";" if first_line.count(";") >= first_line.count(",") else ","

    seen: dict[str, ConitecPcdtRow] = {}
    with csv_path.open("r", encoding=encoding, errors="strict", newline="") as fh:
        reader = csv.DictReader(fh, delimiter=delimiter)
        if not reader.fieldnames:
            return []
        raw_headers = [str(h) for h in reader.fieldnames if h is not None]
        fmap = _build_fieldmap(raw_headers)

        id_col = resolve_column(fmap, *_resolve_upper_candidates(_ALLOWED_ID_KEYS))
        titulo_col = resolve_column(fmap, *_resolve_upper_candidates(_ALLOWED_TITULO_KEYS))
        tipo_col = resolve_column(fmap, *_resolve_upper_candidates(_ALLOWED_TIPO_KEYS))
        portaria_col = resolve_column(fmap, *_resolve_upper_candidates(_ALLOWED_PORTARIA_KEYS))
        data_col = resolve_column(fmap, *_resolve_upper_candidates(_ALLOWED_DATA_KEYS))
        status_col = resolve_column(fmap, *_resolve_upper_candidates(_ALLOWED_STATUS_KEYS))
        tec_col = resolve_column(fmap, *_resolve_upper_candidates(_ALLOWED_TECNOLOGIA_KEYS))
        url_col = resolve_column(fmap, *_resolve_upper_candidates(_ALLOWED_URL_KEYS))

        missing = [
            label
            for label, col in (
                ("titulo", titulo_col),
                ("tipo_documento", tipo_col),
                ("status_recomendacao", status_col),
                ("tecnologia_ou_condicao", tec_col),
                ("url_oficial", url_col),
            )
            if col is None
        ]
        if missing:
            raise ValueError(
                f"Coluna(s) obrigatória(s) ausente(s) em {csv_path.name}: {', '.join(missing)}."
            )

        assert titulo_col is not None
        assert tipo_col is not None
        assert status_col is not None
        assert tec_col is not None
        assert url_col is not None

        present_cols = tuple(
            c
            for c in (
                id_col,
                titulo_col,
                tipo_col,
                portaria_col,
                data_col,
                status_col,
                tec_col,
                url_col,
            )
            if c is not None
        )

        for raw_row in reader:
            etl_stats.total_rows_read += 1
            if raw_row.get(None):
                etl_stats.rejected_lines += 1
                continue
            if any(raw_row.get(col) is None for col in present_cols):
                etl_stats.rejected_lines += 1
                continue

            _validate_and_build_row(
                id_present=id_col is not None,
                raw_id=str(raw_row[id_col]) if id_col is not None else "",
                raw_titulo=str(raw_row[titulo_col]),
                raw_tipo=str(raw_row[tipo_col]),
                raw_portaria=str(raw_row[portaria_col]) if portaria_col is not None else "",
                raw_data=str(raw_row[data_col]) if data_col is not None else None,
                raw_status=str(raw_row[status_col]),
                raw_tecnologia=str(raw_row[tec_col]),
                raw_url=str(raw_row[url_col]),
                seen=seen,
                stats=etl_stats,
            )

    return [seen[k] for k in sorted(seen.keys())]


def _extract_json_str(
    obj: dict[str, Any],
    key: str | None,
    *,
    allow_none: bool = False,
) -> tuple[bool, str | None]:
    if key is None:
        return True, None if allow_none else ""
    val = obj.get(key)
    if val is None:
        if allow_none:
            return True, None
        return False, None
    if not isinstance(val, str):
        return False, None
    return True, val


def _find_json_key(key_map: dict[str, str], candidates: tuple[str, ...]) -> str | None:
    for cand in candidates:
        cand_norm = normalize_text(cand).replace(" ", "_")
        if cand_norm in key_map:
            return key_map[cand_norm]
    return None


def _parse_json_with_meta(
    json_path: Path,
    *,
    stats: ConitecPcdtsEtlStats,
) -> tuple[list[ConitecPcdtRow], str | None]:
    if _check_extension(json_path) != ".json":
        raise ValueError(f"Esperado arquivo .json: {json_path.name!r}.")

    encoding = _detect_encoding_from_stream_factory(lambda: json_path.open("rb"))
    with json_path.open("rb") as bin_stream:
        text_stream = io.TextIOWrapper(bin_stream, encoding=encoding, errors="strict")
        try:
            doc = json.load(text_stream)
        finally:
            text_stream.detach()

    embedded_data_atualizacao: str | None = None
    if isinstance(doc, list):
        records = doc
    elif isinstance(doc, dict):
        if "data_atualizacao" in doc and doc["data_atualizacao"] is not None:
            raw_da = doc["data_atualizacao"]
            if not isinstance(raw_da, str):
                raise ValueError("Campo 'data_atualizacao' no JSON deve ser string ISO YYYY-MM-DD.")
            embedded_data_atualizacao = raw_da
        raw_list: Any = None
        for list_key in ("records", "rows", "itens"):
            if list_key in doc:
                raw_list = doc[list_key]
                break
        if not isinstance(raw_list, list):
            raise ValueError(
                f"Estrutura JSON inválida em {json_path.name}: esperado lista ou objeto "
                "com 'records'/'rows'/'itens'."
            )
        records = raw_list
    else:
        raise ValueError(
            f"Estrutura JSON inválida em {json_path.name}: esperado lista ou objeto JSON."
        )

    seen: dict[str, ConitecPcdtRow] = {}
    for entry in records:
        stats.total_rows_read += 1
        if not isinstance(entry, dict):
            stats.rejected_lines += 1
            continue
        key_map: dict[str, str] = {}
        for k in entry:
            norm = normalize_text(str(k)).replace(" ", "_")
            if norm:
                key_map.setdefault(norm, str(k))

        id_key = _find_json_key(key_map, _ALLOWED_ID_KEYS)
        titulo_key = _find_json_key(key_map, _ALLOWED_TITULO_KEYS)
        tipo_key = _find_json_key(key_map, _ALLOWED_TIPO_KEYS)
        portaria_key = _find_json_key(key_map, _ALLOWED_PORTARIA_KEYS)
        data_key = _find_json_key(key_map, _ALLOWED_DATA_KEYS)
        status_key = _find_json_key(key_map, _ALLOWED_STATUS_KEYS)
        tec_key = _find_json_key(key_map, _ALLOWED_TECNOLOGIA_KEYS)
        url_key = _find_json_key(key_map, _ALLOWED_URL_KEYS)

        if any(k is None for k in (titulo_key, tipo_key, status_key, tec_key, url_key)):
            stats.rejected_lines += 1
            continue

        ok_id, raw_id = _extract_json_str(entry, id_key, allow_none=False)
        ok_tit, raw_titulo = _extract_json_str(entry, titulo_key, allow_none=False)
        ok_tipo, raw_tipo = _extract_json_str(entry, tipo_key, allow_none=False)
        ok_port, raw_portaria = _extract_json_str(entry, portaria_key, allow_none=True)
        ok_data, raw_data = _extract_json_str(entry, data_key, allow_none=True)
        ok_stat, raw_status = _extract_json_str(entry, status_key, allow_none=False)
        ok_tec, raw_tec = _extract_json_str(entry, tec_key, allow_none=False)
        ok_url, raw_url = _extract_json_str(entry, url_key, allow_none=False)

        if not (
            ok_id and ok_tit and ok_tipo and ok_port and ok_data and ok_stat and ok_tec and ok_url
        ):
            stats.rejected_lines += 1
            continue

        assert raw_id is not None
        assert raw_titulo is not None
        assert raw_tipo is not None
        assert raw_status is not None
        assert raw_tec is not None
        assert raw_url is not None

        _validate_and_build_row(
            id_present=id_key is not None,
            raw_id=raw_id,
            raw_titulo=raw_titulo,
            raw_tipo=raw_tipo,
            raw_portaria=raw_portaria or "",
            raw_data=raw_data,
            raw_status=raw_status,
            raw_tecnologia=raw_tec,
            raw_url=raw_url,
            seen=seen,
            stats=stats,
        )

    return [seen[k] for k in sorted(seen.keys())], embedded_data_atualizacao


def parse_conitec_json(
    json_path: Path,
    *,
    stats: ConitecPcdtsEtlStats | None = None,
) -> list[ConitecPcdtRow]:
    """Lê export/fixture JSON CONITEC/PCDTs rejeitando coerção de campos não-string."""
    etl_stats = stats if stats is not None else ConitecPcdtsEtlStats()
    rows, _embedded = _parse_json_with_meta(json_path, stats=etl_stats)
    return rows


def _insert_conitec_pcdts_sqlite(conn: sqlite3.Connection, rows: list[ConitecPcdtRow]) -> None:
    sql = (
        "INSERT INTO conitec_pcdts ("
        "id_registro, titulo, titulo_norm, tipo_documento, "
        "portaria_vigente, portaria_norm, data_publicacao, status_recomendacao, "
        "tecnologia_ou_condicao, tecnologia_norm, url_oficial"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [
            (
                r.id_registro,
                r.titulo,
                r.titulo_norm,
                r.tipo_documento,
                r.portaria_vigente,
                r.portaria_norm,
                r.data_publicacao,
                r.status_recomendacao,
                r.tecnologia_ou_condicao,
                r.tecnologia_norm,
                r.url_oficial,
            )
            for r in rows
        ],
    )


def build_conitec_pcdts_artifacts(
    *,
    input_path: Path,
    output_dir: Path,
    snapshot_tag: str,
    data_atualizacao: str | None = None,
    sqlite_conn: sqlite3.Connection | None = None,
    enforce_max_bytes: bool = True,
    max_gzip_bytes: int = CONITEC_PCDTS_MAX_GZIP_BYTES,
) -> dict[str, Any]:
    """Compila ``conitec/conitec-pcdts.json.gz``, manifesto SHA-256 e tabela ``conitec_pcdts``."""
    ext = _check_extension(input_path)
    stats = ConitecPcdtsEtlStats()
    embedded_da: str | None = None
    if ext == ".csv":
        rows = parse_conitec_csv(input_path, stats=stats)
    else:
        rows, embedded_da = _parse_json_with_meta(input_path, stats=stats)

    resolved_da = _resolve_validated_data_atualizacao(data_atualizacao, embedded_da, rows)

    tipos_table = StrTable()
    statuses_table = StrTable()
    packed_rows: list[list[Any]] = []
    for r in rows:
        packed_rows.append(
            [
                r.id_registro,
                r.titulo,
                tipos_table.intern(r.tipo_documento),
                r.portaria_vigente,
                r.data_publicacao,
                statuses_table.intern(r.status_recomendacao),
                r.tecnologia_ou_condicao,
                r.url_oficial,
            ]
        )

    payload: dict[str, Any] = {
        "schema_version": CONITEC_PCDTS_SCHEMA_VERSION,
        "dataset": CONITEC_PCDTS_DATASET,
        "snapshot_tag": snapshot_tag,
        "data_atualizacao": resolved_da,
        "tipos_documento": tipos_table.items,
        "statuses_recomendacao": statuses_table.items,
        "rows": packed_rows,
    }

    conitec_dir = output_dir / "conitec"
    conitec_dir.mkdir(parents=True, exist_ok=True)
    if not SAFE_CONITEC_PCDTS_FILENAME_RE.match(CONITEC_PCDTS_FILENAME):
        raise ValueError(f"Nome de artefato inseguro: {CONITEC_PCDTS_FILENAME!r}.")
    gz_path = conitec_dir / CONITEC_PCDTS_FILENAME
    sha, byte_size = write_gzip_json(gz_path, payload)
    if enforce_max_bytes and byte_size > max_gzip_bytes:
        gz_path.unlink(missing_ok=True)
        raise ValueError(
            f"Artefato {CONITEC_PCDTS_FILENAME} excedeu o orçamento compacto de "
            f"{max_gzip_bytes} bytes (obtido: {byte_size} bytes)."
        )

    if sqlite_conn is not None:
        with sqlite_conn:
            _insert_conitec_pcdts_sqlite(sqlite_conn, rows)
            meta_tbl = sqlite_conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
            ).fetchone()
            if meta_tbl and resolved_da is not None:
                sqlite_conn.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                    ("data_atualizacao_conitec_pcdts", resolved_da),
                )

    generated_at = datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    manifest: dict[str, Any] = {
        "schema_version": CONITEC_PCDTS_SCHEMA_VERSION,
        "dataset": CONITEC_PCDTS_DATASET,
        "snapshot_tag": snapshot_tag,
        "generated_at": generated_at,
        "filename": CONITEC_PCDTS_FILENAME,
        "sha256": sha,
        "byte_size": byte_size,
        "record_count": len(rows),
        "data_atualizacao": resolved_da,
        "stats": stats.to_dict(),
    }
    manifest_path = conitec_dir / CONITEC_PCDTS_MANIFEST_FILENAME
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def discover_conitec_pcdts_live(
    *,
    index_urls: tuple[str, ...] = CONITEC_DISCOVERY_URLS,
    allowed_host_suffixes: tuple[str, ...] = OFFICIAL_GOV_HOST_SUFFIXES,
    allow_http_hosts: frozenset[str] = frozenset(),
    timeout: float = 30.0,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    """Descobre URL oficial JSON/CSV de PCDTs CONITEC em portais gov.br allowlisted.

    Cada página de índice e cada link descoberto é validado contra a allowlist oficial.
    Nunca fabrica URLs ou registros quando o portal está indisponível ou alterado.
    """
    candidates: list[tuple[int, str]] = []
    seen_urls: set[str] = set()
    errors: list[str] = []

    for index_url in index_urls:
        try:
            body = fetch_url_resilient(
                index_url,
                allowed_host_suffixes=allowed_host_suffixes,
                allow_http_hosts=allow_http_hosts,
                timeout=timeout,
                max_bytes=CONITEC_MAX_DISCOVERY_HTML_BYTES,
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
            try:
                safe_url = validate_safe_remote_url(
                    resolved,
                    allowed_host_suffixes=allowed_host_suffixes,
                    allow_http_hosts=allow_http_hosts,
                )
            except LiveSourceError:
                continue
            if safe_url in seen_urls:
                continue
            path_lower = urllib.parse.urlsplit(safe_url).path.lower()
            if not path_lower.endswith((".json", ".csv")):
                continue
            filename_lower = path_lower.rsplit("/", 1)[-1]
            if not _CONITEC_DATA_HINT_RE.search(filename_lower):
                continue
            seen_urls.add(safe_url)
            # Prefere JSON estruturado (prioridade 0) sobre CSV tabular (prioridade 1).
            priority = 0 if path_lower.endswith(".json") else 1
            candidates.append((priority, safe_url))

    if not candidates:
        detail = "; ".join(errors) if errors else "nenhum link JSON/CSV oficial de PCDTs encontrado"
        raise LiveSourceError(
            f"Não foi possível descobrir índice CONITEC PCDTs nos portais consultados ({detail})."
        )

    candidates.sort(key=lambda item: (item[0], item[1]))
    return candidates[0][1]


def _format_br_date_match(day_s: str, month_s: str, year_s: str) -> str | None:
    candidate = f"{int(day_s):02d}/{int(month_s):02d}/{year_s}"
    return normalize_data_publicacao(candidate)


def _extract_conitec_table_date(text: str) -> str | None:
    """Extrai data de publicação/portaria das tabelas HTML oficiais do portal CONITEC."""
    clean = _clean_text(text)
    if not clean:
        return None
    pub_match = _CONITEC_PUB_DATE_RE.search(clean)
    if pub_match:
        parsed = _format_br_date_match(*pub_match.groups())
        if parsed is not None:
            return parsed
    paren_match = _CONITEC_PAREN_DATE_RE.search(clean)
    if paren_match:
        parsed = _format_br_date_match(*paren_match.groups())
        if parsed is not None:
            return parsed
    any_match = _CONITEC_ANY_DATE_RE.search(clean)
    if any_match:
        return _format_br_date_match(*any_match.groups())
    return None


def _clean_conitec_condicao(titulo: str) -> str:
    """Remove notas editoriais de atualização/alteração de anexo da condição clínica."""
    cleaned = _clean_text(titulo)
    while cleaned:
        updated = _CONITEC_EDITORIAL_SUFFIX_RE.sub("", cleaned).strip(" -\u2013\u2014")
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned or _clean_text(titulo)


class _ConitecHtmlTableParser(HTMLParser):
    """Coleta linhas e células ``<td>/<th>`` com texto e links ``<a href>`` de tabelas HTML."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._table_depth = 0
        self._in_row = False
        self._in_cell = False
        self._cell_is_th = False
        self._cell_text: list[str] = []
        self._cell_hrefs: list[str] = []
        self._current_row: list[tuple[str, list[str], bool]] = []
        self.rows: list[list[tuple[str, list[str], bool]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t = tag.lower()
        if t == "table":
            self._table_depth += 1
        elif t == "tr" and self._table_depth >= 1:
            self._in_row = True
            self._current_row = []
        elif t in {"td", "th"} and self._in_row:
            self._in_cell = True
            self._cell_is_th = t == "th"
            self._cell_text = []
            self._cell_hrefs = []
        elif t == "a" and self._in_cell:
            for key, value in attrs:
                if key.lower() == "href" and value is not None:
                    cleaned = value.strip()
                    if cleaned:
                        self._cell_hrefs.append(cleaned)
        elif t == "br" and self._in_cell:
            self._cell_text.append(" ")

    def handle_data(self, data: str) -> None:
        if self._in_cell:
            self._cell_text.append(data)

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in {"td", "th"} and self._in_cell:
            self._current_row.append(
                (_clean_text("".join(self._cell_text)), list(self._cell_hrefs), self._cell_is_th)
            )
            self._in_cell = False
        elif t == "tr" and self._in_row:
            if self._current_row:
                self.rows.append(self._current_row)
            self._current_row = []
            self._in_row = False
        elif t == "table" and self._table_depth > 0:
            self._table_depth -= 1


def _upgrade_exact_www_gov_br_http(url: str) -> str:
    """Atualiza ``http://www.gov.br/...`` legado para ``https://www.gov.br/...``."""
    if not url.lower().startswith("http://"):
        return url
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError:
        return url
    raw_authority = re.split(r"[/?#]", url[len("http://") :], maxsplit=1)[0]
    if raw_authority.lower() == "www.gov.br" and parsed.hostname == "www.gov.br":
        return "https://" + url[len("http://") :]
    return url


def _resolve_conitec_row_url(candidate_hrefs: list[str], page_url: str) -> str:
    for raw_href in candidate_hrefs:
        resolved = urllib.parse.urljoin(page_url, raw_href)
        upgraded = _upgrade_exact_www_gov_br_http(resolved)
        valid = validate_official_conitec_url(upgraded)
        if valid is not None:
            return valid
    return page_url


def parse_conitec_html_table(
    html_text: str,
    *,
    page_url: str,
    tipo_documento: str,
    default_status: str = "vigente",
    stats: ConitecPcdtsEtlStats | None = None,
) -> list[ConitecPcdtRow]:
    """Extrai registros canônicos das tabelas HTML oficiais do portal ``www.gov.br/conitec``."""
    valid_page_url = validate_official_conitec_url(page_url)
    if valid_page_url is None:
        raise ValueError(f"page_url oficial inválida para tabela CONITEC: {page_url!r}.")
    norm_tipo = normalize_tipo_documento(tipo_documento)
    if norm_tipo is None:
        raise ValueError(f"tipo_documento inválido para tabela CONITEC: {tipo_documento!r}.")
    norm_status = normalize_status_recomendacao(default_status)
    if norm_status is None:
        raise ValueError(f"default_status inválido para tabela CONITEC: {default_status!r}.")

    etl_stats = stats if stats is not None else ConitecPcdtsEtlStats()
    parser = _ConitecHtmlTableParser()
    parser.feed(html_text)
    parser.close()

    seen: dict[str, ConitecPcdtRow] = {}
    for cells in parser.rows:
        if all(is_th for _txt, _hrefs, is_th in cells):
            continue
        if len(cells) < 2:
            continue
        col0_text, col0_hrefs, _ = cells[0]
        col1_text, col1_hrefs, _ = cells[1]
        if not col0_text:
            continue
        # Ignora divisórias alfabéticas ("A", "c", "D", ...).
        if len(col0_text) <= 2 and not col1_text:
            continue
        # Ignora cabeçalhos de tabela.
        if _CONITEC_HEADER_COL0_RE.fullmatch(col0_text) and _CONITEC_HEADER_COL1_RE.fullmatch(
            col1_text
        ):
            continue
        # Garante que apenas linhas normativas (Portaria/Resolução/etc.) sejam indexadas.
        if not _CONITEC_NORMATIVE_HINT_RE.search(col1_text):
            continue

        etl_stats.total_rows_read += 1
        data_pub = _extract_conitec_table_date(col1_text)
        condicao = _clean_conitec_condicao(col0_text)
        url_oficial = _resolve_conitec_row_url(col0_hrefs + col1_hrefs, valid_page_url)

        _validate_and_build_row(
            id_present=False,
            raw_id="",
            raw_titulo=col0_text,
            raw_tipo=norm_tipo,
            raw_portaria=col1_text,
            raw_data=data_pub,
            raw_status=norm_status,
            raw_tecnologia=condicao,
            raw_url=url_oficial,
            seen=seen,
            stats=etl_stats,
        )

    return [seen[k] for k in sorted(seen.keys())]


def fetch_conitec_pcdts_from_html_pages(
    *,
    dest_dir: Path,
    html_pages: tuple[tuple[str, str], ...] = CONITEC_HTML_CATALOG_PAGES,
    allowed_host_suffixes: tuple[str, ...] = OFFICIAL_GOV_HOST_SUFFIXES,
    allow_http_hosts: frozenset[str] = frozenset(),
    timeout: float = 30.0,
    max_bytes: int = CONITEC_MAX_DISCOVERY_HTML_BYTES,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    min_rows: int = CONITEC_PCDTS_MIN_LIVE_ROWS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[Path, str, str, int]:
    """Lê tabelas HTML oficiais HTTPS de ``www.gov.br/conitec`` e grava JSON canônico."""
    if min_rows < 1:
        raise ValueError("min_rows deve ser >= 1.")

    seen_rows: dict[str, ConitecPcdtRow] = {}
    errors: list[str] = []
    first_ok_url: str | None = None

    for page_url, tipo_doc in html_pages:
        try:
            body = fetch_url_resilient(
                page_url,
                allowed_host_suffixes=allowed_host_suffixes,
                allow_http_hosts=allow_http_hosts,
                timeout=timeout,
                max_bytes=max_bytes,
                max_attempts=max_attempts,
                initial_backoff=initial_backoff,
                max_backoff=max_backoff,
                jitter=jitter,
                max_redirects=max_redirects,
                accept="text/html,application/xhtml+xml;q=0.9,*/*;q=0.1",
                sleep_fn=sleep_fn,
            )
        except LiveSourceError as exc:
            errors.append(f"{page_url}: {exc}")
            continue

        page_text = body.decode("utf-8", errors="replace")
        page_lower = page_text.lower()
        if any(marker in page_lower for marker in _CONITEC_BACKEND_ERROR_MARKERS):
            errors.append(f"{page_url}: backend gov.br indisponível")
            continue

        try:
            parsed_rows = parse_conitec_html_table(
                page_text,
                page_url=page_url,
                tipo_documento=tipo_doc,
            )
        except ValueError as exc:
            errors.append(f"{page_url}: {exc}")
            continue

        if not parsed_rows:
            errors.append(f"{page_url}: tabela sem registros válidos")
            continue

        if first_ok_url is None:
            first_ok_url = page_url
        for row in parsed_rows:
            seen_rows.setdefault(row.id_registro, row)

    if len(seen_rows) < min_rows or first_ok_url is None:
        detail = "; ".join(errors) if errors else "nenhum registro válido encontrado"
        raise LiveSourceError(
            f"CONITEC HTML abaixo do mínimo esperado ({len(seen_rows)} < {min_rows}): {detail}."
        )

    ordered_rows = [seen_rows[k] for k in sorted(seen_rows.keys())]
    dates = [r.data_publicacao for r in ordered_rows if r.data_publicacao is not None]
    data_atualizacao = max(dates) if dates else None
    canonical_doc: dict[str, Any] = {
        "data_atualizacao": data_atualizacao,
        "records": [
            {
                "id_registro": r.id_registro,
                "titulo": r.titulo,
                "tipo_documento": r.tipo_documento,
                "portaria_vigente": r.portaria_vigente,
                "data_publicacao": r.data_publicacao,
                "status_recomendacao": r.status_recomendacao,
                "tecnologia_ou_condicao": r.tecnologia_ou_condicao,
                "url_oficial": r.url_oficial,
            }
            for r in ordered_rows
        ],
    }
    raw_bytes = json.dumps(canonical_doc, ensure_ascii=False, indent=2, sort_keys=True).encode(
        "utf-8"
    )
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / "conitec_pcdts.json"
    tmp_path = dest_dir / "conitec_pcdts.json.part"
    try:
        tmp_path.write_bytes(raw_bytes)
        os.replace(tmp_path, dest_path)
        verified_rows = parse_conitec_json(dest_path)
        if len(verified_rows) < min_rows:
            raise LiveSourceError(
                f"Round-trip CONITEC HTML abaixo do mínimo ({len(verified_rows)} < {min_rows})."
            )
    except Exception:
        tmp_path.unlink(missing_ok=True)
        dest_path.unlink(missing_ok=True)
        raise

    sha256_hex = hashlib.sha256(raw_bytes).hexdigest()
    return dest_path, first_ok_url, sha256_hex, len(verified_rows)


def fetch_conitec_pcdts_live(
    *,
    dest_dir: Path,
    conitec_url: str | None = None,
    index_urls: tuple[str, ...] = CONITEC_DISCOVERY_URLS,
    html_pages: tuple[tuple[str, str], ...] = CONITEC_HTML_CATALOG_PAGES,
    enable_html_catalog_fallback: bool = True,
    allowed_host_suffixes: tuple[str, ...] = OFFICIAL_GOV_HOST_SUFFIXES,
    allow_http_hosts: frozenset[str] = frozenset(),
    timeout: float = 30.0,
    max_bytes: int = CONITEC_MAX_LIVE_DOWNLOAD_BYTES,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    min_rows: int = CONITEC_PCDTS_MIN_LIVE_ROWS,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[Path, str, str, int]:
    """Baixa e valida índice oficial CONITEC PCDTs; retorna ``(path, url, sha256, count)``."""
    if min_rows < 1:
        raise ValueError("min_rows deve ser >= 1.")

    explicit_url = conitec_url.strip() if conitec_url is not None else ""
    if explicit_url:
        resolved_url = validate_safe_remote_url(
            explicit_url,
            allowed_host_suffixes=allowed_host_suffixes,
            allow_http_hosts=allow_http_hosts,
        )
    else:
        try:
            resolved_url = discover_conitec_pcdts_live(
                index_urls=index_urls,
                allowed_host_suffixes=allowed_host_suffixes,
                allow_http_hosts=allow_http_hosts,
                timeout=timeout,
                max_attempts=max_attempts,
                initial_backoff=initial_backoff,
                max_backoff=max_backoff,
                jitter=jitter,
                max_redirects=max_redirects,
                sleep_fn=sleep_fn,
            )
        except LiveSourceError as index_exc:
            if not enable_html_catalog_fallback:
                raise
            try:
                return fetch_conitec_pcdts_from_html_pages(
                    dest_dir=dest_dir,
                    html_pages=html_pages,
                    allowed_host_suffixes=allowed_host_suffixes,
                    allow_http_hosts=allow_http_hosts,
                    timeout=timeout,
                    max_bytes=CONITEC_MAX_DISCOVERY_HTML_BYTES,
                    max_attempts=max_attempts,
                    initial_backoff=initial_backoff,
                    max_backoff=max_backoff,
                    jitter=jitter,
                    max_redirects=max_redirects,
                    min_rows=min_rows,
                    sleep_fn=sleep_fn,
                )
            except LiveSourceError as html_exc:
                raise LiveSourceError(
                    f"Auto-descoberta CONITEC falhou em links JSON/CSV ({index_exc}) e nas "
                    f"tabelas HTML oficiais ({html_exc}). Informe manualmente "
                    "--conitec-pcdts-url ou --conitec-pcdts-file."
                ) from html_exc

    path_lower = urllib.parse.urlsplit(resolved_url).path.lower()
    if path_lower.endswith(".json"):
        suffix = ".json"
    elif path_lower.endswith(".csv"):
        suffix = ".csv"
    else:
        raise LiveSourceError(
            f"URL CONITEC PCDTs deve apontar para '.json' ou '.csv': {resolved_url}."
        )

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / f"conitec_pcdts{suffix}"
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
        accept="application/json,text/csv;q=0.9,*/*;q=0.1",
        sleep_fn=sleep_fn,
    )

    try:
        if not dest_path.exists() or dest_path.stat().st_size == 0:
            raise LiveSourceError(f"Arquivo CONITEC PCDTs baixado está vazio: {resolved_url}.")
        with dest_path.open("rb") as fh:
            sample = fh.read(512)
        if looks_like_html_payload(sample):
            raise LiveSourceError(
                f"Resposta HTML de erro recebida no lugar de índice CONITEC: {resolved_url}."
            )

        rows = parse_conitec_json(dest_path) if suffix == ".json" else parse_conitec_csv(dest_path)

        if len(rows) < min_rows:
            raise LiveSourceError(
                f"CONITEC PCDTs abaixo do mínimo esperado ({len(rows)} < {min_rows}) "
                f"em {resolved_url}."
            )
        return dest_path, resolved_url, sha256_hex, len(rows)
    except LiveSourceError:
        dest_path.unlink(missing_ok=True)
        raise
    except (ValueError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        dest_path.unlink(missing_ok=True)
        raise LiveSourceError(f"Arquivo CONITEC PCDTs inválido em {resolved_url}: {exc}") from exc


__all__ = [
    "CONITEC_DISCOVERY_URLS",
    "CONITEC_HTML_CATALOG_PAGES",
    "CONITEC_MAX_DISCOVERY_HTML_BYTES",
    "CONITEC_MAX_LIVE_DOWNLOAD_BYTES",
    "CONITEC_PCDTS_DATASET",
    "CONITEC_PCDTS_FILENAME",
    "CONITEC_PCDTS_MANIFEST_FILENAME",
    "CONITEC_PCDTS_MAX_GZIP_BYTES",
    "CONITEC_PCDTS_MIN_LIVE_ROWS",
    "CONITEC_PCDTS_SCHEMA_VERSION",
    "SAFE_CONITEC_PCDTS_FILENAME_RE",
    "STATUS_RECOMENDACAO_VALUES",
    "TIPO_DOCUMENTO_VALUES",
    "ConitecPcdtRow",
    "ConitecPcdtsEtlStats",
    "build_conitec_pcdts_artifacts",
    "discover_conitec_pcdts_live",
    "fetch_conitec_pcdts_from_html_pages",
    "fetch_conitec_pcdts_live",
    "normalize_data_publicacao",
    "normalize_status_recomendacao",
    "normalize_tipo_documento",
    "parse_conitec_csv",
    "parse_conitec_html_table",
    "parse_conitec_json",
    "validate_official_conitec_url",
    "validate_strict_iso_date",
]
