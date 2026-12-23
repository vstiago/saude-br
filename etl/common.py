"""Utilitários compartilhados de ETL (normalização, SHA-256, gzip JSON, SQLite e download)."""

from __future__ import annotations

import email.utils
import gzip
import hashlib
import http.client
import json
import math
import os
import random
import sqlite3
import ssl
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 2
RETRYABLE_HTTP_STATUSES: frozenset[int] = frozenset({408, 429, 500, 502, 503, 504})
MAX_RETRY_AFTER_SECONDS: float = 300.0

IBGE_UF_BY_PREFIX: dict[str, str] = {
    "11": "RO",
    "12": "AC",
    "13": "AM",
    "14": "RR",
    "15": "PA",
    "16": "AP",
    "17": "TO",
    "21": "MA",
    "22": "PI",
    "23": "CE",
    "24": "RN",
    "25": "PB",
    "26": "PE",
    "27": "AL",
    "28": "SE",
    "29": "BA",
    "31": "MG",
    "32": "ES",
    "33": "RJ",
    "35": "SP",
    "41": "PR",
    "42": "SC",
    "43": "RS",
    "50": "MS",
    "51": "MT",
    "52": "GO",
    "53": "DF",
}

VALID_UFS: frozenset[str] = frozenset(IBGE_UF_BY_PREFIX.values())


def normalize_text(value: str) -> str:
    """Remove acentos, padroniza caixa alta e colapsa espaços múltiplos."""
    decomposed = unicodedata.normalize("NFKD", value)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    return " ".join(ascii_only.upper().split())


def sha256_bytes(data: bytes) -> str:
    """Calcula SHA-256 hexadecimal em minúsculas para bytes em memória."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Calcula SHA-256 hexadecimal via streaming em arquivo."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1_048_576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_gzip_json(path: Path, payload: Any) -> tuple[str, int]:
    """Grava JSON compacto determinístico com gzip (mtime=0) e retorna (sha256, size_bytes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode(
        "utf-8"
    )
    tmp_path = path.with_name(f"{path.name}.part")
    try:
        with (
            tmp_path.open("wb") as raw_fh,
            gzip.GzipFile(
                filename="",
                mode="wb",
                fileobj=raw_fh,
                compresslevel=9,
                mtime=0,
            ) as gz_fh,
        ):
            gz_fh.write(raw)
        os.replace(tmp_path, path)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return sha256_file(path), path.stat().st_size


class StrTable:
    """Tabela de interning de strings para compactação de shards JSON."""

    def __init__(self) -> None:
        self._index: dict[str, int] = {}
        self.items: list[str] = []

    def intern(self, raw: str) -> int:
        clean = " ".join(str(raw).strip().split())
        idx = self._index.get(clean)
        if idx is None:
            idx = len(self.items)
            self._index[clean] = idx
            self.items.append(clean)
        return idx


MAX_DOWNLOAD_BYTES = 512 * 1024 * 1024


def detect_encoding_and_delimiter(sample: bytes) -> tuple[str, str]:
    """Detecta encoding provável e delimitador (';' vs ',') a partir de amostra do cabeçalho."""
    # Evita que corte de amostra no meio de caractere UTF-8 multibyte force fallback para cp1252.
    last_nl = sample.rfind(b"\n")
    probe = sample[:last_nl] if last_nl > 0 else sample
    selected_encoding = "latin-1"
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            probe.decode(encoding)
            selected_encoding = encoding
            break
        except UnicodeDecodeError:
            continue
    first_lines = probe.decode(selected_encoding, errors="replace").splitlines()
    header = first_lines[0] if first_lines else ""
    delimiter = ";" if header.count(";") >= header.count(",") else ","
    return selected_encoding, delimiter


def resolve_column(fieldmap: dict[str, str], *candidates: str) -> str | None:
    """Retorna o nome original da primeira coluna normalizada encontrada."""
    for cand in candidates:
        if cand in fieldmap:
            return fieldmap[cand]
    return None


class _HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Bloqueia redirecionamentos HTTP(S) para esquemas diferentes de HTTPS."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        scheme = urllib.parse.urlparse(newurl).scheme.lower()
        if scheme != "https":
            raise ValueError(
                f"Redirecionamento para esquema não permitido: {scheme!r} ({newurl}). "
                "Use exclusivamente HTTPS."
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _parse_retry_after(
    header_value: str | None,
    *,
    max_wait: float = MAX_RETRY_AFTER_SECONDS,
) -> float | None:
    """Interpreta cabeçalho HTTP Retry-After (segundos ou HTTP-date) com teto seguro."""
    if not header_value:
        return None
    raw = header_value.strip()
    if not raw:
        return None
    try:
        seconds = float(raw)
    except ValueError:
        try:
            dt = email.utils.parsedate_to_datetime(raw)
        except (TypeError, ValueError, IndexError, OverflowError):
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        seconds = (dt - datetime.now(tz=UTC)).total_seconds()
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return min(max_wait, seconds)


def _compute_backoff(
    attempt: int,
    initial_backoff: float,
    max_backoff: float,
    jitter: float,
) -> float:
    base_delay = min(max_backoff, initial_backoff * (2 ** (attempt - 1)))
    extra = random.uniform(0.0, base_delay * jitter) if jitter > 0 else 0.0
    return base_delay + extra


def download_file(
    url: str,
    dest: Path,
    *,
    timeout: float = 180.0,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    allow_file: bool = False,
    max_attempts: int = 4,
    initial_backoff: float = 5.0,
    max_backoff: float = 60.0,
    jitter: float = 0.2,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    """Baixa arquivo via streaming (stdlib urllib) com allowlist HTTPS, retry/backoff e SHA-256."""
    if max_attempts < 1:
        raise ValueError("max_attempts deve ser >= 1.")
    if initial_backoff < 0 or max_backoff < 0 or jitter < 0:
        raise ValueError("initial_backoff, max_backoff e jitter devem ser >= 0.")
    parsed = urllib.parse.urlparse(url)
    scheme = parsed.scheme.lower()
    allowed_schemes = {"https", "file"} if allow_file else {"https"}
    if scheme not in allowed_schemes:
        raise ValueError(
            f"Esquema de URL não permitido em download_file: {parsed.scheme!r}. "
            "Use exclusivamente HTTPS."
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_name(f"{dest.name}.part")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "saude-br-etl/0.1.0 (+https://github.com/vstiago/saude-br)"},
    )
    attempts = 1 if scheme == "file" else max_attempts

    for attempt in range(1, attempts + 1):
        digest = hashlib.sha256()
        total = 0
        try:
            resp_cm = (
                urllib.request.build_opener(_HttpsOnlyRedirectHandler).open(req, timeout=timeout)
                if scheme == "https"
                else urllib.request.urlopen(req, timeout=timeout)
            )
            with resp_cm as resp, tmp_path.open("wb") as out_fh:
                while True:
                    chunk = resp.read(1_048_576)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise ValueError(
                            f"Download excedeu limite máximo de {max_bytes} bytes para {url}."
                        )
                    out_fh.write(chunk)
                    digest.update(chunk)
            os.replace(tmp_path, dest)
            return digest.hexdigest()
        except urllib.error.HTTPError as exc:
            tmp_path.unlink(missing_ok=True)
            code = exc.code
            retry_after_header = exc.headers.get("Retry-After") if exc.headers else None
            exc.close()
            if code not in RETRYABLE_HTTP_STATUSES or attempt >= attempts:
                raise
            wait = _compute_backoff(attempt, initial_backoff, max_backoff, jitter)
            retry_after = _parse_retry_after(retry_after_header)
            if retry_after is not None:
                wait = max(wait, retry_after)
            sys.stderr.write(
                f"[saude-br-etl] tentativa {attempt}/{attempts} falhou (HTTP {code}) "
                f"para {url}; aguardando {wait:.1f}s...\n"
            )
            sleep_fn(wait)
        except (
            urllib.error.URLError,
            TimeoutError,
            http.client.HTTPException,
            ConnectionError,
        ) as exc:
            tmp_path.unlink(missing_ok=True)
            if isinstance(exc, urllib.error.URLError) and isinstance(
                exc.reason, ssl.SSLCertVerificationError
            ):
                raise
            if attempt >= attempts:
                raise
            wait = _compute_backoff(attempt, initial_backoff, max_backoff, jitter)
            sys.stderr.write(
                f"[saude-br-etl] tentativa {attempt}/{attempts} falhou "
                f"({type(exc).__name__}: {exc}) para {url}; aguardando {wait:.1f}s...\n"
            )
            sleep_fn(wait)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    raise RuntimeError(f"Falha inesperada ao baixar {url}.")


def init_saude_sqlite_schema(conn: sqlite3.Connection) -> None:
    """Inicializa schema SQLite v2 (ANVISA + CMED + RENAME + CNES)."""
    conn.executescript(
        """
        DROP TABLE IF EXISTS meta;
        DROP TABLE IF EXISTS anvisa_medicamentos;
        DROP TABLE IF EXISTS cmed_precos;
        DROP TABLE IF EXISTS rename_itens;
        DROP TABLE IF EXISTS cnes_estabelecimentos;

        CREATE TABLE meta (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE anvisa_medicamentos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            nome_produto TEXT NOT NULL,
            nome_produto_norm TEXT NOT NULL,
            principio_ativo TEXT NOT NULL,
            principio_ativo_norm TEXT NOT NULL,
            categoria_regulatoria TEXT NOT NULL,
            categoria_norm TEXT NOT NULL,
            numero_registro TEXT NOT NULL,
            situacao_registro TEXT NOT NULL,
            classe_terapeutica TEXT NOT NULL,
            empresa_detentora TEXT NOT NULL,
            data_vencimento TEXT NOT NULL
        );

        CREATE INDEX idx_anvisa_pa_norm ON anvisa_medicamentos(principio_ativo_norm);
        CREATE INDEX idx_anvisa_nome_norm ON anvisa_medicamentos(nome_produto_norm);
        CREATE INDEX idx_anvisa_reg ON anvisa_medicamentos(numero_registro);

        CREATE TABLE cmed_precos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            substancia TEXT NOT NULL,
            substancia_norm TEXT NOT NULL,
            laboratorio TEXT NOT NULL,
            numero_registro TEXT NOT NULL,
            ean1 TEXT NOT NULL,
            produto TEXT NOT NULL,
            produto_norm TEXT NOT NULL,
            apresentacao TEXT NOT NULL,
            classe_terapeutica TEXT NOT NULL,
            tipo_produto TEXT NOT NULL,
            pf_0_cents INTEGER,
            pmc_json TEXT NOT NULL,
            pmvg_0_cents INTEGER,
            cap INTEGER NOT NULL,
            confaz_87 INTEGER NOT NULL,
            restricao_hospitalar INTEGER NOT NULL,
            tarja TEXT NOT NULL
        );

        CREATE INDEX idx_cmed_subst_norm ON cmed_precos(substancia_norm);
        CREATE INDEX idx_cmed_reg ON cmed_precos(numero_registro);
        CREATE INDEX idx_cmed_prod_norm ON cmed_precos(produto_norm);

        CREATE TABLE rename_itens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            dcb TEXT NOT NULL,
            dcb_norm TEXT NOT NULL,
            apresentacao TEXT NOT NULL,
            componente TEXT NOT NULL,
            anexo TEXT NOT NULL
        );

        CREATE INDEX idx_rename_dcb_norm ON rename_itens(dcb_norm);

        CREATE TABLE cnes_estabelecimentos (
            co_cnes TEXT PRIMARY KEY,
            nome_fantasia TEXT NOT NULL,
            nome_norm TEXT NOT NULL,
            tp_unidade TEXT NOT NULL,
            categoria TEXT NOT NULL,
            descricao_tipo TEXT NOT NULL,
            uf TEXT NOT NULL,
            codigo_ibge TEXT NOT NULL,
            municipio TEXT NOT NULL,
            bairro TEXT NOT NULL,
            logradouro TEXT NOT NULL,
            numero TEXT NOT NULL,
            cep_unidade TEXT NOT NULL,
            telefone_unidade TEXT NOT NULL,
            atende_sus INTEGER NOT NULL,
            latitude REAL,
            longitude REAL,
            habilitacoes_mask INTEGER NOT NULL DEFAULT 0
        );

        CREATE INDEX idx_cnes_uf_cat ON cnes_estabelecimentos(uf, categoria);
        CREATE INDEX idx_cnes_ibge_cat ON cnes_estabelecimentos(codigo_ibge, categoria);
        CREATE INDEX idx_cnes_lat_lon ON cnes_estabelecimentos(latitude, longitude);
        CREATE INDEX idx_cnes_uf_hab ON cnes_estabelecimentos(uf, habilitacoes_mask);

        DROP TABLE IF EXISTS pfpb_farmacias;
        CREATE TABLE pfpb_farmacias (
            cnpj TEXT PRIMARY KEY,
            nome_fantasia TEXT NOT NULL,
            nome_norm TEXT NOT NULL,
            uf TEXT NOT NULL,
            municipio TEXT NOT NULL,
            municipio_norm TEXT NOT NULL,
            bairro TEXT NOT NULL,
            endereco TEXT NOT NULL,
            cep TEXT NOT NULL,
            telefone TEXT NOT NULL
        );

        CREATE INDEX idx_pfpb_uf_mun ON pfpb_farmacias(uf, municipio_norm);
        CREATE INDEX idx_pfpb_nome ON pfpb_farmacias(nome_norm);

        DROP TABLE IF EXISTS rol_ans;
        CREATE TABLE rol_ans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            codigo_tuss TEXT NOT NULL,
            procedimento TEXT NOT NULL,
            procedimento_norm TEXT NOT NULL,
            segmentacoes TEXT NOT NULL,
            dut TEXT NOT NULL,
            grupo TEXT NOT NULL,
            subgrupo TEXT NOT NULL,
            vigencia TEXT NOT NULL,
            rn_alteracao TEXT NOT NULL
        );

        CREATE INDEX idx_rol_ans_tuss ON rol_ans(codigo_tuss);
        CREATE INDEX idx_rol_ans_proc_norm ON rol_ans(procedimento_norm);

        DROP TABLE IF EXISTS ans_operadoras;
        CREATE TABLE ans_operadoras (
            registro_ans TEXT PRIMARY KEY,
            razao_social TEXT NOT NULL,
            razao_social_norm TEXT NOT NULL,
            nome_fantasia TEXT NOT NULL,
            nome_fantasia_norm TEXT NOT NULL,
            modalidade TEXT NOT NULL,
            uf TEXT NOT NULL,
            municipio TEXT NOT NULL,
            situacao TEXT NOT NULL,
            nota_idss TEXT,
            ano_base_idss TEXT,
            igr TEXT,
            competencia_igr TEXT,
            resolutividade_nip_pct TEXT,
            competencia_nip TEXT,
            data_registro_ans TEXT,
            data_cancelamento TEXT
        );

        CREATE INDEX idx_ans_op_uf_sit ON ans_operadoras(uf, situacao);
        CREATE INDEX idx_ans_op_razao_norm ON ans_operadoras(razao_social_norm);
        CREATE INDEX idx_ans_op_fantasia_norm ON ans_operadoras(nome_fantasia_norm);

        DROP TABLE IF EXISTS anvisa_controlados;
        CREATE TABLE anvisa_controlados (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            substancia_norm TEXT NOT NULL UNIQUE,
            classe_regulatoria TEXT NOT NULL,
            flag_bit INTEGER NOT NULL,
            tipo_receita_wbs52 TEXT,
            validade_dias INTEGER,
            retencao_receita INTEGER NOT NULL,
            norma_base TEXT NOT NULL,
            versao_lista TEXT NOT NULL,
            data_atualizacao TEXT NOT NULL,
            origem TEXT NOT NULL
        );

        CREATE INDEX idx_anvisa_ctrl_classe ON anvisa_controlados(classe_regulatoria);

        DROP TABLE IF EXISTS sigtap_opm;
        CREATE TABLE sigtap_opm (
            co_procedimento TEXT PRIMARY KEY,
            no_procedimento TEXT NOT NULL,
            no_procedimento_norm TEXT NOT NULL,
            subgrupo TEXT NOT NULL,
            no_subgrupo TEXT NOT NULL,
            no_subgrupo_norm TEXT NOT NULL,
            co_forma_organizacao TEXT NOT NULL,
            no_forma_organizacao TEXT NOT NULL,
            no_forma_organizacao_norm TEXT NOT NULL,
            modalidades TEXT NOT NULL,
            valor_sa_centavos INTEGER NOT NULL DEFAULT 0,
            valor_sh_centavos INTEGER NOT NULL DEFAULT 0,
            valor_sp_centavos INTEGER NOT NULL DEFAULT 0,
            competencia TEXT NOT NULL
        );

        CREATE INDEX idx_sigtap_opm_subgrupo ON sigtap_opm(subgrupo);
        CREATE INDEX idx_sigtap_opm_proc_norm ON sigtap_opm(no_procedimento_norm);
        CREATE INDEX idx_sigtap_opm_forma_norm ON sigtap_opm(no_forma_organizacao_norm);

        DROP TABLE IF EXISTS conitec_pcdts;
        CREATE TABLE conitec_pcdts (
            id_registro TEXT PRIMARY KEY,
            titulo TEXT NOT NULL,
            titulo_norm TEXT NOT NULL,
            tipo_documento TEXT NOT NULL,
            portaria_vigente TEXT NOT NULL,
            portaria_norm TEXT NOT NULL,
            data_publicacao TEXT,
            status_recomendacao TEXT NOT NULL,
            tecnologia_ou_condicao TEXT NOT NULL,
            tecnologia_norm TEXT NOT NULL,
            url_oficial TEXT NOT NULL
        );

        CREATE INDEX idx_conitec_pcdts_status_tipo
            ON conitec_pcdts(status_recomendacao, tipo_documento);
        CREATE INDEX idx_conitec_pcdts_data ON conitec_pcdts(data_publicacao);
        CREATE INDEX idx_conitec_pcdts_titulo_norm ON conitec_pcdts(titulo_norm);
        CREATE INDEX idx_conitec_pcdts_tec_norm ON conitec_pcdts(tecnologia_norm);
        """
    )
    conn.commit()


__all__ = [
    "IBGE_UF_BY_PREFIX",
    "SCHEMA_VERSION",
    "VALID_UFS",
    "StrTable",
    "detect_encoding_and_delimiter",
    "download_file",
    "init_saude_sqlite_schema",
    "normalize_text",
    "resolve_column",
    "sha256_bytes",
    "sha256_file",
    "write_gzip_json",
]
