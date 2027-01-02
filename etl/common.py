"""Utilitários compartilhados de ETL (normalização, SHA-256, gzip JSON, SQLite e download)."""

from __future__ import annotations

import email.utils
import gzip
import hashlib
import http.client
import ipaddress
import json
import math
import os
import random
import re
import sqlite3
import ssl
import stat
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import zlib
from collections.abc import Callable
from datetime import UTC, datetime
from html.parser import HTMLParser
from pathlib import Path, PurePosixPath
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
            if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, ssl.SSLError):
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


OFFICIAL_GOV_HOST_SUFFIXES: tuple[str, ...] = ("gov.br",)
DEFAULT_MAX_REDIRECTS = 5
DEFAULT_MAX_ZIP_MEMBERS = 256
DEFAULT_MAX_ZIP_RATIO = 100
_CTRL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\ufeff\u200b-\u200f\u202a-\u202e\u2060-\u206f]")
_DNS_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_WINDOWS_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_HTML_SNIFF_RE = re.compile(rb"^(?:<!doctype\s+html|<html\b|<head\b|<body\b|<title\b)", re.I)
_HTML_LEADING_WS = b" \t\r\n\f\v"
_UTF8_BOM = b"\xef\xbb\xbf"
_STREAM_CHUNK_BYTES = 65_536
_ZIP_RATIO_MIN_BYTES = 4096
_CROSS_ORIGIN_SENSITIVE_HEADERS: frozenset[str] = frozenset({"authorization", "cookie"})


class LiveSourceError(RuntimeError):
    """Erro tipado para falha limpa em conectores ETL live (sem dados sintéticos)."""


class _HrefCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.hrefs: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        for key, value in attrs:
            if key.lower() == "href" and value is not None:
                cleaned = value.strip()
                if cleaned:
                    self.hrefs.append(cleaned)


def extract_html_hrefs(page_text: str) -> list[str]:
    """Extrai valores ``href`` de tags ``<a>`` preservando query strings sem aspas."""
    parser = _HrefCollector()
    parser.feed(page_text)
    parser.close()
    return parser.hrefs


def looks_like_html_payload(sample: bytes) -> bool:
    """Detecta página HTML de erro/portal (mesmo com BOM após whitespace ou comentários)."""
    head = sample[:1024]
    while head:
        prev = head
        head = head.lstrip(_HTML_LEADING_WS)
        if head.startswith(_UTF8_BOM):
            head = head[len(_UTF8_BOM) :]
            continue
        if head.startswith(b"<!--"):
            end_idx = head.find(b"-->", 4)
            if end_idx == -1:
                return True
            head = head[end_idx + 3 :]
            continue
        if head == prev:
            break
    return bool(_HTML_SNIFF_RE.search(head))


def _has_unsafe_url_char(url: str) -> bool:
    if _CTRL_CHAR_RE.search(url):
        return True
    return any(ch.isspace() or ch == "\\" or unicodedata.category(ch) in {"Cc", "Cf"} for ch in url)


def _normalize_host_suffixes(suffixes: tuple[str, ...]) -> tuple[str, ...]:
    cleaned: list[str] = []
    for raw in suffixes:
        s = raw.strip().lower().lstrip(".")
        if s and not s.endswith(".") and ".." not in s:
            cleaned.append(s)
    if not cleaned:
        raise LiveSourceError("Allowlist de hosts vazia; recusando conexão remota.")
    return tuple(cleaned)


def _host_matches_suffixes(host: str, suffixes: tuple[str, ...]) -> bool:
    return any(host == suffix or host.endswith(f".{suffix}") for suffix in suffixes)


def validate_safe_remote_url(
    url: str,
    *,
    allowed_host_suffixes: tuple[str, ...] = OFFICIAL_GOV_HOST_SUFFIXES,
    allow_http_hosts: frozenset[str] = frozenset(),
    exact_hosts: frozenset[str] | None = None,
) -> str:
    """Valida esquema, host allowlist (fronteira de ponto), porta, credenciais e IP literal."""
    if not url or _has_unsafe_url_char(url):
        raise LiveSourceError(f"URL remota inválida ou com caracteres inseguros: {url!r}.")
    try:
        parsed = urllib.parse.urlsplit(url)
    except ValueError as exc:
        raise LiveSourceError(f"URL remota malformada: {url!r}.") from exc

    scheme = parsed.scheme.lower()
    if scheme not in {"https", "http"}:
        raise LiveSourceError(
            f"Esquema de URL não permitido: {parsed.scheme!r}. Use exclusivamente HTTPS."
        )

    scheme_prefix = f"{scheme}://"
    if not url.lower().startswith(scheme_prefix):
        raise LiveSourceError(f"URL remota malformada: {url!r}.")
    raw_authority = re.split(r"[/?#]", url[len(scheme_prefix) :], maxsplit=1)[0]
    if not raw_authority or "@" in raw_authority:
        raise LiveSourceError(f"URL remota com autoridade inválida ou credenciais: {url!r}.")
    if parsed.username is not None or parsed.password is not None or "@" in parsed.netloc:
        raise LiveSourceError(f"URL remota com credenciais embutidas não é permitida: {url!r}.")

    if "[" in raw_authority or "]" in raw_authority:
        raise LiveSourceError(f"Literal IPv6 não permitido em URL remota: {url!r}.")

    expected_port = "443" if scheme == "https" else "80"
    if ":" in raw_authority:
        raw_host_part, raw_port_part = raw_authority.split(":", 1)
        if ":" in raw_port_part or raw_port_part != expected_port:
            raise LiveSourceError(
                f"Porta não permitida em URL remota ({raw_port_part!r}): {url!r}."
            )
    else:
        raw_host_part = raw_authority

    host = parsed.hostname
    if not host:
        raise LiveSourceError(f"Hostname ausente em URL remota: {url!r}.")
    host_l = host.lower()
    if host_l.startswith(".") or host_l.endswith(".") or raw_host_part.lower() != host_l:
        raise LiveSourceError(f"Hostname inválido em URL remota: {host!r}.")

    try:
        ipaddress.ip_address(host_l)
    except ValueError:
        pass
    else:
        raise LiveSourceError(f"Literal IP não é permitido em URL remota: {host!r}.")

    if (
        host_l == "localhost"
        or host_l.endswith(".localhost")
        or host_l.endswith(".local")
        or host_l.endswith(".internal")
    ):
        raise LiveSourceError(f"Host local/interno não é permitido: {host!r}.")

    labels = host_l.split(".")
    if len(labels) < 2 or any(not _DNS_LABEL_RE.fullmatch(lbl) for lbl in labels):
        raise LiveSourceError(f"Hostname DNS inválido em URL remota: {host!r}.")

    norm_suffixes = _normalize_host_suffixes(allowed_host_suffixes)
    if not _host_matches_suffixes(host_l, norm_suffixes):
        raise LiveSourceError(
            f"Host fora da allowlist oficial ({', '.join(norm_suffixes)}): {host!r}."
        )
    if exact_hosts is not None:
        norm_exact = {h.strip().lower() for h in exact_hosts if h.strip()}
        if host_l not in norm_exact:
            raise LiveSourceError(
                f"Host fora da allowlist exata ({', '.join(sorted(norm_exact))}): {host!r}."
            )

    if scheme == "http":
        norm_http_hosts = {h.strip().lower() for h in allow_http_hosts if h.strip()}
        if host_l not in norm_http_hosts:
            raise LiveSourceError(
                f"Esquema HTTP não permitido para {host!r}. Use exclusivamente HTTPS."
            )
    return url


class _SafeAllowlistedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Valida cada salto de redirecionamento contra allowlist, esquema e limite de saltos."""

    def __init__(
        self,
        *,
        allowed_host_suffixes: tuple[str, ...],
        allow_http_hosts: frozenset[str],
        max_redirects: int = DEFAULT_MAX_REDIRECTS,
        exact_hosts: frozenset[str] | None = None,
    ) -> None:
        super().__init__()
        self._allowed_host_suffixes = allowed_host_suffixes
        self._allow_http_hosts = allow_http_hosts
        self._max_redirects = max_redirects
        self._exact_hosts = exact_hosts
        self._hops = 0

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        self._hops += 1
        if self._hops > self._max_redirects:
            raise LiveSourceError(
                f"Limite máximo de redirecionamentos ({self._max_redirects}) excedido "
                f"para {newurl}."
            )
        validate_safe_remote_url(
            newurl,
            allowed_host_suffixes=self._allowed_host_suffixes,
            allow_http_hosts=self._allow_http_hosts,
            exact_hosts=self._exact_hosts,
        )
        new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
        if new_req is not None:
            orig_parsed = urllib.parse.urlsplit(req.full_url)
            new_parsed = urllib.parse.urlsplit(newurl)
            orig_origin = (
                orig_parsed.scheme.lower(),
                (orig_parsed.hostname or "").lower(),
                orig_parsed.port or (443 if orig_parsed.scheme.lower() == "https" else 80),
            )
            new_origin = (
                new_parsed.scheme.lower(),
                (new_parsed.hostname or "").lower(),
                new_parsed.port or (443 if new_parsed.scheme.lower() == "https" else 80),
            )
            if new_origin != orig_origin:
                for hdr_dict in (new_req.headers, new_req.unredirected_hdrs):
                    for key in list(hdr_dict):
                        if key.lower() in _CROSS_ORIGIN_SENSITIVE_HEADERS:
                            hdr_dict.pop(key, None)
        return new_req


def _stream_url_resilient(
    url: str,
    *,
    write_chunk: Callable[[bytes], None],
    reset_sink: Callable[[], None],
    allowed_host_suffixes: tuple[str, ...] = OFFICIAL_GOV_HOST_SUFFIXES,
    allow_http_hosts: frozenset[str] = frozenset(),
    exact_hosts: frozenset[str] | None = None,
    timeout: float = 30.0,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    accept: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> tuple[str, int]:
    """Lê URL oficial validada com streaming limitado, retry exponencial e SHA-256."""
    if max_attempts < 1:
        raise ValueError("max_attempts deve ser >= 1.")
    if timeout <= 0:
        raise ValueError("timeout deve ser > 0.")
    if max_bytes < 1:
        raise ValueError("max_bytes deve ser >= 1.")
    if max_redirects < 0:
        raise ValueError("max_redirects deve ser >= 0.")
    if initial_backoff < 0 or max_backoff < 0 or jitter < 0:
        raise ValueError("initial_backoff, max_backoff e jitter devem ser >= 0.")

    validate_safe_remote_url(
        url,
        allowed_host_suffixes=allowed_host_suffixes,
        allow_http_hosts=allow_http_hosts,
        exact_hosts=exact_hosts,
    )

    headers = {"User-Agent": "saude-br-etl/0.1.0 (+https://github.com/vstiago/saude-br)"}
    if accept:
        headers["Accept"] = accept
    req = urllib.request.Request(url, headers=headers)

    for attempt in range(1, max_attempts + 1):
        digest = hashlib.sha256()
        total = 0
        reset_sink()
        handler = _SafeAllowlistedRedirectHandler(
            allowed_host_suffixes=allowed_host_suffixes,
            allow_http_hosts=allow_http_hosts,
            max_redirects=max_redirects,
            exact_hosts=exact_hosts,
        )
        try:
            with urllib.request.build_opener(handler).open(req, timeout=timeout) as resp:
                resp_headers = getattr(resp, "headers", None)
                raw_cl = resp_headers.get("Content-Length") if resp_headers is not None else None
                if raw_cl is not None:
                    cl_clean = str(raw_cl).strip()
                    if cl_clean.isascii() and cl_clean.isdigit() and int(cl_clean) > max_bytes:
                        raise LiveSourceError(
                            f"Content-Length ({cl_clean}) excede o limite de "
                            f"{max_bytes} bytes para {url}."
                        )
                while True:
                    chunk = resp.read(_STREAM_CHUNK_BYTES)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        raise LiveSourceError(
                            f"Download excedeu o limite máximo de {max_bytes} bytes para {url}."
                        )
                    write_chunk(chunk)
                    digest.update(chunk)
            return digest.hexdigest(), total
        except LiveSourceError:
            reset_sink()
            raise
        except urllib.error.HTTPError as exc:
            reset_sink()
            code = exc.code
            retry_after_header = exc.headers.get("Retry-After") if exc.headers else None
            exc.close()
            if code not in RETRYABLE_HTTP_STATUSES or attempt >= max_attempts:
                raise LiveSourceError(f"Falha HTTP {code} ao consultar {url}.") from exc
            wait = _compute_backoff(attempt, initial_backoff, max_backoff, jitter)
            retry_after = _parse_retry_after(retry_after_header)
            if retry_after is not None:
                wait = max(wait, retry_after)
            sys.stderr.write(
                f"[saude-br-etl] tentativa {attempt}/{max_attempts} falhou (HTTP {code}) "
                f"para {url}; aguardando {wait:.1f}s...\n"
            )
            sleep_fn(wait)
        except (
            urllib.error.URLError,
            TimeoutError,
            http.client.HTTPException,
            ConnectionError,
        ) as exc:
            reset_sink()
            if isinstance(exc, urllib.error.URLError) and isinstance(exc.reason, ssl.SSLError):
                raise LiveSourceError(
                    f"Erro de verificação TLS ao consultar {url}: {exc.reason}."
                ) from exc
            if attempt >= max_attempts:
                raise LiveSourceError(
                    f"Falha de rede após {max_attempts} tentativa(s) ao consultar {url}: "
                    f"{type(exc).__name__}: {exc}."
                ) from exc
            wait = _compute_backoff(attempt, initial_backoff, max_backoff, jitter)
            sys.stderr.write(
                f"[saude-br-etl] tentativa {attempt}/{max_attempts} falhou "
                f"({type(exc).__name__}: {exc}) para {url}; aguardando {wait:.1f}s...\n"
            )
            sleep_fn(wait)

    raise LiveSourceError(f"Falha inesperada ao consultar {url}.")


def fetch_url_resilient(
    url: str,
    *,
    allowed_host_suffixes: tuple[str, ...] = OFFICIAL_GOV_HOST_SUFFIXES,
    allow_http_hosts: frozenset[str] = frozenset(),
    exact_hosts: frozenset[str] | None = None,
    timeout: float = 30.0,
    max_bytes: int = 4 * 1024 * 1024,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    accept: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> bytes:
    """Baixa bytes em memória de URL oficial allowlisted com limite rígido e retry exponencial."""
    buf = bytearray()

    def _write(chunk: bytes) -> None:
        buf.extend(chunk)

    def _reset() -> None:
        buf.clear()

    _stream_url_resilient(
        url,
        write_chunk=_write,
        reset_sink=_reset,
        allowed_host_suffixes=allowed_host_suffixes,
        allow_http_hosts=allow_http_hosts,
        exact_hosts=exact_hosts,
        timeout=timeout,
        max_bytes=max_bytes,
        max_attempts=max_attempts,
        initial_backoff=initial_backoff,
        max_backoff=max_backoff,
        jitter=jitter,
        max_redirects=max_redirects,
        accept=accept,
        sleep_fn=sleep_fn,
    )
    return bytes(buf)


def download_url_resilient(
    url: str,
    dest: Path,
    *,
    allowed_host_suffixes: tuple[str, ...] = OFFICIAL_GOV_HOST_SUFFIXES,
    allow_http_hosts: frozenset[str] = frozenset(),
    timeout: float = 60.0,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    accept: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> str:
    """Baixa arquivo via streaming de URL oficial allowlisted com escrita atômica e SHA-256."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_name(f"{dest.name}.part")
    fh_holder: list[Any] = [None]

    def _close_tmp() -> None:
        fh = fh_holder[0]
        if fh is not None:
            fh.close()
            fh_holder[0] = None

    def _reset() -> None:
        _close_tmp()
        tmp_path.unlink(missing_ok=True)

    def _write(chunk: bytes) -> None:
        if fh_holder[0] is None:
            fh_holder[0] = tmp_path.open("wb")
        fh_holder[0].write(chunk)

    try:
        sha256_hex, total = _stream_url_resilient(
            url,
            write_chunk=_write,
            reset_sink=_reset,
            allowed_host_suffixes=allowed_host_suffixes,
            allow_http_hosts=allow_http_hosts,
            timeout=timeout,
            max_bytes=max_bytes,
            max_attempts=max_attempts,
            initial_backoff=initial_backoff,
            max_backoff=max_backoff,
            jitter=jitter,
            max_redirects=max_redirects,
            accept=accept,
            sleep_fn=sleep_fn,
        )
        _close_tmp()
        if total == 0:
            tmp_path.unlink(missing_ok=True)
            raise LiveSourceError(f"Resposta vazia recebida de {url}.")
        os.replace(tmp_path, dest)
        return sha256_hex
    except Exception:
        _reset()
        raise


def _validate_zip_member_name(name: str) -> PurePosixPath:
    if not name or "\x00" in name or "\\" in name:
        raise LiveSourceError(f"Nome de membro ZIP inseguro: {name!r}.")
    if _WINDOWS_DRIVE_RE.match(name):
        raise LiveSourceError(f"Caminho ZIP com letra de drive não é permitido: {name!r}.")
    rel = PurePosixPath(name)
    if rel.is_absolute() or ".." in rel.parts:
        raise LiveSourceError(f"Path traversal detectado em membro ZIP: {name!r}.")
    return rel


def validate_zip_archive(
    zip_path: Path,
    *,
    max_members: int = DEFAULT_MAX_ZIP_MEMBERS,
    max_member_bytes: int = MAX_DOWNLOAD_BYTES,
    max_total_uncompressed_bytes: int = MAX_DOWNLOAD_BYTES,
    max_ratio: int = DEFAULT_MAX_ZIP_RATIO,
) -> list[zipfile.ZipInfo]:
    """Valida metadados de ZIP contra ZIP-slip, symlinks, cifragem e bombas de descompressão."""
    try:
        archive_size = zip_path.stat().st_size
        zf_ctx = zipfile.ZipFile(zip_path, "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise LiveSourceError(f"Arquivo ZIP inválido ou corrompido: {zip_path.name}.") from exc

    with zf_ctx as zf:
        infos = zf.infolist()
        if not infos:
            raise LiveSourceError(f"Arquivo ZIP vazio: {zip_path.name}.")
        if len(infos) > max_members:
            raise LiveSourceError(
                f"Arquivo ZIP excedeu o limite de membros ({len(infos)} > {max_members})."
            )
        total_declared = 0
        total_compressed = 0
        for info in infos:
            _validate_zip_member_name(info.filename)
            if info.flag_bits & 0x1:
                raise LiveSourceError(
                    f"Membro ZIP criptografado não é permitido: {info.filename!r}."
                )
            unix_mode = info.external_attr >> 16
            file_type = stat.S_IFMT(unix_mode)
            if file_type != 0 and file_type not in {stat.S_IFREG, stat.S_IFDIR}:
                raise LiveSourceError(
                    f"Tipo de arquivo especial/symlink não permitido no ZIP: {info.filename!r}."
                )
            if info.file_size < 0 or info.compress_size < 0:
                raise LiveSourceError(f"Tamanhos inválidos no membro ZIP: {info.filename!r}.")
            if info.compress_size > archive_size:
                raise LiveSourceError(
                    f"Tamanho comprimido declarado excede o arquivo ZIP em '{info.filename}'."
                )
            total_compressed += info.compress_size
            if total_compressed > archive_size:
                raise LiveSourceError(
                    f"Soma de tamanhos comprimidos excede o arquivo ZIP: {zip_path.name}."
                )
            if info.file_size > max_member_bytes:
                raise LiveSourceError(
                    f"Membro ZIP '{info.filename}' excede o limite de {max_member_bytes} bytes."
                )
            total_declared += info.file_size
            if total_declared > max_total_uncompressed_bytes:
                raise LiveSourceError(
                    f"ZIP excede o limite total descomprimido de "
                    f"{max_total_uncompressed_bytes} bytes."
                )
            effective_compress = min(info.compress_size, archive_size)
            if info.file_size > _ZIP_RATIO_MIN_BYTES and (
                effective_compress <= 0 or info.file_size > effective_compress * max_ratio
            ):
                raise LiveSourceError(
                    f"Taxa de compressão suspeita (possível ZIP bomb) em '{info.filename}'."
                )
        if total_declared > _ZIP_RATIO_MIN_BYTES and total_declared > (
            max(1, archive_size) * max_ratio
        ):
            raise LiveSourceError(
                f"Taxa global de compressão suspeita (possível ZIP bomb) em {zip_path.name}."
            )
        return infos


def safe_extract_zip(
    zip_path: Path,
    dest_dir: Path,
    *,
    max_members: int = DEFAULT_MAX_ZIP_MEMBERS,
    max_member_bytes: int = MAX_DOWNLOAD_BYTES,
    max_total_uncompressed_bytes: int = MAX_DOWNLOAD_BYTES,
    max_ratio: int = DEFAULT_MAX_ZIP_RATIO,
) -> list[Path]:
    """Extrai ZIP com validação de path traversal, symlinks, cifragem e teto real de bytes."""
    validate_zip_archive(
        zip_path,
        max_members=max_members,
        max_member_bytes=max_member_bytes,
        max_total_uncompressed_bytes=max_total_uncompressed_bytes,
        max_ratio=max_ratio,
    )
    try:
        archive_size = zip_path.stat().st_size
    except OSError as exc:
        raise LiveSourceError(f"Arquivo ZIP inacessível: {zip_path.name}.") from exc

    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_root = dest_dir.resolve()
    extracted: list[Path] = []
    total_written = 0

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            for info in zf.infolist():
                rel = _validate_zip_member_name(info.filename)
                target = (dest_root / Path(*rel.parts)).resolve()
                if target != dest_root and not target.is_relative_to(dest_root):
                    raise LiveSourceError(
                        f"Path traversal bloqueado ao extrair membro ZIP: {info.filename!r}."
                    )
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                member_written = 0
                effective_compress = min(info.compress_size, archive_size)
                try:
                    with zf.open(info, "r") as src_fh, target.open("wb") as dst_fh:
                        while True:
                            chunk = src_fh.read(_STREAM_CHUNK_BYTES)
                            if not chunk:
                                break
                            member_written += len(chunk)
                            total_written += len(chunk)
                            if member_written > max_member_bytes:
                                raise LiveSourceError(
                                    f"Membro ZIP '{info.filename}' excedeu o limite real de "
                                    f"{max_member_bytes} bytes descomprimidos."
                                )
                            if total_written > max_total_uncompressed_bytes:
                                raise LiveSourceError(
                                    f"Extração ZIP excedeu o limite real total de "
                                    f"{max_total_uncompressed_bytes} bytes."
                                )
                            if member_written > _ZIP_RATIO_MIN_BYTES and (
                                effective_compress <= 0
                                or member_written > effective_compress * max_ratio
                            ):
                                raise LiveSourceError(
                                    f"Taxa real de compressão suspeita em '{info.filename}'."
                                )
                            if total_written > _ZIP_RATIO_MIN_BYTES and total_written > (
                                max(1, archive_size) * max_ratio
                            ):
                                raise LiveSourceError(
                                    f"Taxa real global de compressão suspeita em {zip_path.name}."
                                )
                            dst_fh.write(chunk)
                except Exception:
                    target.unlink(missing_ok=True)
                    raise
                extracted.append(target)
    except LiveSourceError:
        raise
    except (zipfile.BadZipFile, zlib.error, OSError, EOFError) as exc:
        raise LiveSourceError(f"Falha ao extrair arquivo ZIP '{zip_path.name}': {exc}") from exc
    return extracted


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
    "DEFAULT_MAX_REDIRECTS",
    "DEFAULT_MAX_ZIP_MEMBERS",
    "DEFAULT_MAX_ZIP_RATIO",
    "IBGE_UF_BY_PREFIX",
    "OFFICIAL_GOV_HOST_SUFFIXES",
    "SCHEMA_VERSION",
    "VALID_UFS",
    "LiveSourceError",
    "StrTable",
    "detect_encoding_and_delimiter",
    "download_file",
    "download_url_resilient",
    "extract_html_hrefs",
    "fetch_url_resilient",
    "init_saude_sqlite_schema",
    "looks_like_html_payload",
    "normalize_text",
    "resolve_column",
    "safe_extract_zip",
    "sha256_bytes",
    "sha256_file",
    "validate_safe_remote_url",
    "validate_zip_archive",
    "write_gzip_json",
]
