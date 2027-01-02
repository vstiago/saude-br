"""Auto-descoberta e download FTP oficial das habilitações CNES (WBS 10.3).

Fonte oficial DATASUS: ``ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_AAAAMM.ZIP``,
publicada mensalmente com os CSVs relacionais ``rlEstabSipacAAAAMM.csv`` (CACON/UNACON e CER)
e ``rlEstabServClassAAAAMM.csv`` (CRIE 174/002 e Hemocentro 128/001), delimitador ``;`` e
codificação ``latin-1``.

O módulo segue o mesmo contrato resiliente de ``etl.sigtap.opm``: allowlist estrita de
host/diretório/nome de arquivo, tentativa das competências ``M``, ``M-1`` e ``M-2``,
streaming para disco com limite real de bytes, SHA-256 incremental e ``LiveSourceError``
em caso de indisponibilidade.

Limitação conhecida de transporte (FTP sem TLS): o servidor oficial DATASUS
(``ftp.datasus.gov.br``) disponibiliza o arquivo mensal apenas via FTP anônimo sem TLS.
Controles compensatórios aplicados neste pipeline: allowlist estrita de host/diretório/nome
``BASE_DE_DADOS_CNES_AAAAMM.ZIP``, modo passivo, teto de download de 1 GiB, arquivo
temporário aleatório com escrita atômica, leitura ZIP em streaming sem extração em disco
(rejeitando tabelas ``tb*`` para proteção Zero-PII) e validação estrita de esquema/contagens.
"""

from __future__ import annotations

import ftplib
import hashlib
import random
import re
import sys
import tempfile
import time
import unicodedata
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, date, datetime
from pathlib import Path, PurePosixPath
from typing import IO, Any
from urllib.parse import urlparse

from etl.common import LiveSourceError

CNES_HAB_OFFICIAL_FTP_HOST = "ftp.datasus.gov.br"
CNES_HAB_OFFICIAL_FTP_DIR = "/cnes"
CNES_HAB_ALLOWED_FTP_HOSTS: frozenset[str] = frozenset({CNES_HAB_OFFICIAL_FTP_HOST})
CNES_HAB_ARCHIVE_RE = re.compile(
    r"\ABASE_DE_DADOS_CNES_(\d{4}(?:0[1-9]|1[0-2]))\.ZIP\Z",
    re.IGNORECASE | re.ASCII,
)
# O ZIP mensal completo do CNES costuma ficar entre ~400 MB e ~700 MB.
CNES_HAB_MAX_LIVE_DOWNLOAD_BYTES = 1024 * 1024 * 1024
# Guardas nacionais conservadoras (referência: CACON/UNACON ~300+, CER ~300+).
CNES_HAB_DEFAULT_MIN_CACON_UNACON = 200
CNES_HAB_DEFAULT_MIN_CER = 200


def _has_unsafe_ftp_char(value: str) -> bool:
    return any(
        ord(ch) < 32 or 0x7F <= ord(ch) <= 0x9F or unicodedata.category(ch) in {"Cc", "Cf"}
        for ch in value
    )


def _normalize_ftp_dir(ftp_dir: str) -> str:
    if _has_unsafe_ftp_char(ftp_dir) or "\\" in ftp_dir:
        raise LiveSourceError(f"Diretório FTP CNES inválido: {ftp_dir!r}.")
    cleaned = ftp_dir.strip()
    if not cleaned:
        raise LiveSourceError(f"Diretório FTP CNES inválido: {ftp_dir!r}.")
    if not cleaned.startswith("/"):
        cleaned = f"/{cleaned}"
    parts = PurePosixPath(cleaned).parts
    if ".." in parts:
        raise LiveSourceError(f"Diretório FTP CNES não pode conter '..': {ftp_dir!r}.")
    normalized = "/" + "/".join(p for p in parts if p not in {"/", "."})
    return normalized


def _retry_delay(attempt: int, initial_backoff: float, max_backoff: float, jitter: float) -> float:
    base = min(max_backoff, initial_backoff * (2 ** max(0, attempt - 1)))
    if jitter <= 0:
        return base
    return max(0.0, base * (1.0 + random.uniform(-jitter, jitter)))


def _close_ftp_quietly(ftp: ftplib.FTP | None) -> None:
    if ftp is None:
        return
    try:
        ftp.quit()
    except Exception:
        with suppress(Exception):
            ftp.close()


def candidate_competencias(
    reference_date: date | None = None,
    *,
    months_back: int = 2,
) -> tuple[str, ...]:
    """Retorna competências ``YYYYMM`` em ordem decrescente: ``M``, ``M-1``, ..., ``M-k``."""
    if months_back < 0:
        raise ValueError("months_back deve ser >= 0.")
    ref = reference_date if reference_date is not None else datetime.now(tz=UTC).date()
    year, month = ref.year, ref.month
    out: list[str] = []
    for _ in range(months_back + 1):
        out.append(f"{year:04d}{month:02d}")
        month -= 1
        if month == 0:
            month = 12
            year -= 1
    return tuple(out)


def validate_safe_cnes_ftp_url(
    url: str,
    *,
    allowed_ftp_hosts: frozenset[str] = CNES_HAB_ALLOWED_FTP_HOSTS,
    allowed_dir: str = CNES_HAB_OFFICIAL_FTP_DIR,
) -> tuple[str, str, str, str]:
    """Valida URL ``ftp://`` oficial e devolve ``(host, dir, filename, competencia_yyyymm)``."""
    cleaned = url.strip()
    if not cleaned or _has_unsafe_ftp_char(cleaned):
        raise LiveSourceError(f"URL FTP CNES inválida: {url!r}.")
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "ftp":
        raise LiveSourceError(f"Esquema FTP obrigatório para CNES habilitações: {url!r}.")
    if parsed.username is not None or parsed.password is not None:
        raise LiveSourceError(f"Credenciais embutidas não são permitidas na URL FTP: {url!r}.")
    if parsed.query or parsed.fragment:
        raise LiveSourceError(f"Query/fragment não são permitidos na URL FTP CNES: {url!r}.")
    if parsed.port not in (None, 21):
        raise LiveSourceError(f"Porta FTP não permitida para CNES: {url!r}.")
    host_l = (parsed.hostname or "").strip().lower()
    allowed_l = {h.strip().lower() for h in allowed_ftp_hosts if h.strip()}
    if not host_l or host_l not in allowed_l:
        raise LiveSourceError(f"Host FTP não autorizado para CNES habilitações: {host_l!r}.")

    norm_dir = _normalize_ftp_dir(allowed_dir)
    path_str = parsed.path or ""
    if _has_unsafe_ftp_char(path_str) or "\\" in path_str:
        raise LiveSourceError(f"Caminho FTP CNES inválido: {url!r}.")
    posix_path = PurePosixPath(path_str)
    if ".." in posix_path.parts or not posix_path.is_absolute():
        raise LiveSourceError(f"Caminho FTP CNES inseguro: {url!r}.")
    if str(posix_path.parent) != norm_dir:
        raise LiveSourceError(
            f"Diretório FTP CNES não autorizado ({posix_path.parent!s} != {norm_dir})."
        )
    filename = posix_path.name
    match = CNES_HAB_ARCHIVE_RE.fullmatch(filename)
    if not match:
        raise LiveSourceError(
            f"Nome de arquivo FTP CNES não corresponde a BASE_DE_DADOS_CNES_AAAAMM.ZIP: "
            f"{filename!r}."
        )
    return host_l, norm_dir, filename, match.group(1)


def discover_cnes_habilitacoes_ftp_url(
    *,
    ftp_host: str = CNES_HAB_OFFICIAL_FTP_HOST,
    ftp_dir: str = CNES_HAB_OFFICIAL_FTP_DIR,
    allowed_ftp_hosts: frozenset[str] = CNES_HAB_ALLOWED_FTP_HOSTS,
    reference_date: date | None = None,
    months_back: int = 2,
    timeout: float = 30.0,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    sleep_fn: Callable[[float], None] = time.sleep,
    ftp_factory: Callable[[], ftplib.FTP] | None = None,
) -> tuple[str, str]:
    """Localiza ``BASE_DE_DADOS_CNES_AAAAMM.ZIP`` tentando ``M``, ``M-1`` e ``M-2``.

    Retorna ``(ftp_url, competencia_yyyymm)``. Lança ``LiveSourceError`` se o FTP estiver
    inacessível ou nenhuma competência esperada existir.
    """
    if max_attempts < 1:
        raise ValueError("max_attempts deve ser >= 1.")
    if timeout <= 0:
        raise ValueError("timeout deve ser > 0.")

    host_l = ftp_host.strip().lower()
    norm_dir = _normalize_ftp_dir(ftp_dir)
    validate_safe_cnes_ftp_url(
        f"ftp://{host_l}{norm_dir}/BASE_DE_DADOS_CNES_202601.ZIP",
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
            wait = _retry_delay(attempt, initial_backoff, max_backoff, jitter)
            sys.stderr.write(
                f"[saude-br-etl] tentativa FTP CNES {attempt}/{max_attempts} falhou "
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

    by_comp: dict[str, str] = {}
    for raw_entry in entries:
        raw_str = str(raw_entry)
        if _has_unsafe_ftp_char(raw_str) or "\\" in raw_str:
            continue
        entry = raw_str.strip()
        if not entry:
            continue
        p = PurePosixPath(entry)
        if ".." in p.parts:
            continue
        if p.is_absolute():
            if p.parent != PurePosixPath(norm_dir):
                continue
        elif "/" in entry:
            continue
        filename = p.name
        match = CNES_HAB_ARCHIVE_RE.fullmatch(filename)
        if not match:
            continue
        candidate_url = f"ftp://{host_l}{norm_dir}/{filename}"
        try:
            _, _, _, comp = validate_safe_cnes_ftp_url(
                candidate_url,
                allowed_ftp_hosts=allowed_ftp_hosts,
                allowed_dir=norm_dir,
            )
        except LiveSourceError:
            continue
        by_comp.setdefault(comp, candidate_url)

    competencias = candidate_competencias(reference_date, months_back=months_back)
    for comp in competencias:
        if comp in by_comp:
            return by_comp[comp], comp

    raise LiveSourceError(
        f"Nenhum BASE_DE_DADOS_CNES_AAAAMM.ZIP encontrado em ftp://{host_l}{norm_dir} "
        f"para as competências {', '.join(competencias)}."
    )


def download_cnes_habilitacoes_ftp(
    url: str,
    dest: Path,
    *,
    allowed_ftp_hosts: frozenset[str] = CNES_HAB_ALLOWED_FTP_HOSTS,
    allowed_dir: str = CNES_HAB_OFFICIAL_FTP_DIR,
    timeout: float = 120.0,
    max_bytes: int = CNES_HAB_MAX_LIVE_DOWNLOAD_BYTES,
    max_attempts: int = 3,
    initial_backoff: float = 1.0,
    max_backoff: float = 16.0,
    jitter: float = 0.2,
    sleep_fn: Callable[[float], None] = time.sleep,
    ftp_factory: Callable[[], ftplib.FTP] | None = None,
) -> str:
    """Baixa ``BASE_DE_DADOS_CNES_AAAAMM.ZIP`` via FTP passivo com limite e SHA-256."""
    if max_attempts < 1:
        raise ValueError("max_attempts deve ser >= 1.")
    if timeout <= 0:
        raise ValueError("timeout deve ser > 0.")
    if max_bytes < 1:
        raise ValueError("max_bytes deve ser >= 1.")

    host_l, norm_dir, filename, _comp = validate_safe_cnes_ftp_url(
        url,
        allowed_ftp_hosts=allowed_ftp_hosts,
        allowed_dir=allowed_dir,
    )
    dest.parent.mkdir(parents=True, exist_ok=True)

    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        ftp: ftplib.FTP | None = None
        digest = hashlib.sha256()
        total = 0
        tmp_path: Path | None = None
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

            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=dest.parent,
                prefix=f".{dest.name}.",
                suffix=".part",
                delete=False,
            ) as out_fh:
                tmp_path = Path(out_fh.name)

                def _write_chunk(
                    chunk: bytes,
                    _out: IO[bytes] = out_fh,
                    _digest: Any = digest,
                ) -> None:
                    nonlocal total
                    total += len(chunk)
                    if total > max_bytes:
                        raise LiveSourceError(
                            f"Download FTP excedeu o limite de {max_bytes} bytes para {url}."
                        )
                    _out.write(chunk)
                    _digest.update(chunk)

                ftp.retrbinary(f"RETR {filename}", _write_chunk, blocksize=65_536)

            if total == 0:
                raise LiveSourceError(f"Download FTP retornou arquivo vazio: {url}.")
            tmp_path.replace(dest)
            tmp_path = None
            return digest.hexdigest()
        except LiveSourceError:
            raise
        except (OSError, EOFError, ftplib.Error) as exc:
            last_exc = exc
            if attempt >= max_attempts:
                break
            wait = _retry_delay(attempt, initial_backoff, max_backoff, jitter)
            sys.stderr.write(
                f"[saude-br-etl] tentativa download FTP CNES {attempt}/{max_attempts} falhou "
                f"({type(exc).__name__}: {exc}) em {url}; aguardando {wait:.1f}s...\n"
            )
            sleep_fn(wait)
        finally:
            if tmp_path is not None:
                tmp_path.unlink(missing_ok=True)
            _close_ftp_quietly(ftp)

    raise LiveSourceError(
        f"Falha ao baixar {url} após {max_attempts} tentativa(s): "
        f"{type(last_exc).__name__}: {last_exc}."
    ) from last_exc


def fetch_cnes_habilitacoes_live(
    *,
    dest_path: Path,
    ftp_url: str | None = None,
    reference_date: date | None = None,
    months_back: int = 2,
    timeout: float = 120.0,
    max_bytes: int = CNES_HAB_MAX_LIVE_DOWNLOAD_BYTES,
    max_attempts: int = 3,
    sleep_fn: Callable[[float], None] = time.sleep,
    ftp_factory: Callable[[], ftplib.FTP] | None = None,
) -> tuple[str, str, str]:
    """Descobre (quando ``ftp_url`` ausente) e baixa ``BASE_DE_DADOS_CNES_AAAAMM.ZIP``.

    Retorna ``(origin_url, sha256_hex, competencia_yyyymm)``.
    """
    clean_url = (ftp_url or "").strip()
    if clean_url:
        _, _, _, comp = validate_safe_cnes_ftp_url(clean_url)
        resolved_url = clean_url
    else:
        resolved_url, comp = discover_cnes_habilitacoes_ftp_url(
            reference_date=reference_date,
            months_back=months_back,
            timeout=min(timeout, 30.0),
            max_attempts=max_attempts,
            sleep_fn=sleep_fn,
            ftp_factory=ftp_factory,
        )
    sha256_hex = download_cnes_habilitacoes_ftp(
        resolved_url,
        dest_path,
        timeout=timeout,
        max_bytes=max_bytes,
        max_attempts=max_attempts,
        sleep_fn=sleep_fn,
        ftp_factory=ftp_factory,
    )
    return resolved_url, sha256_hex, comp


__all__ = [
    "CNES_HAB_ALLOWED_FTP_HOSTS",
    "CNES_HAB_ARCHIVE_RE",
    "CNES_HAB_DEFAULT_MIN_CACON_UNACON",
    "CNES_HAB_DEFAULT_MIN_CER",
    "CNES_HAB_MAX_LIVE_DOWNLOAD_BYTES",
    "CNES_HAB_OFFICIAL_FTP_DIR",
    "CNES_HAB_OFFICIAL_FTP_HOST",
    "candidate_competencias",
    "discover_cnes_habilitacoes_ftp_url",
    "download_cnes_habilitacoes_ftp",
    "fetch_cnes_habilitacoes_live",
    "validate_safe_cnes_ftp_url",
]
