"""Gerenciamento local do snapshot SQLite (`saude.sqlite`) com verificação SHA-256."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import sqlite3
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from ecobr_core.snapshots import (
    GITHUB_RELEASE_ALLOWED_HOSTS,
    download_https_to_file,
    extract_gzip_file_bounded,
    get_cache_dir,
    read_regular_file_nofollow,
    safe_child_path,
)
from ecobr_core.snapshots import (
    compute_file_sha256 as _sha256_file,
)
from ecobr_core.snapshots import (
    validate_sha256_hex as _validate_sha256_hex_core,
)

logger = logging.getLogger(__name__)

DEFAULT_REPO = "vstiago/saude-br"
DEFAULT_SNAPSHOT_TAG = "data-saude-2026-12"
MAX_DOWNLOAD_BYTES = 512 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
_SUBMANIFEST_NAMES = (
    "meds-manifest.json",
    "cnes-manifest.json",
    "pfpb-manifest.json",
    "operadoras-ans-manifest.json",
    "opm-sigtap-manifest.json",
    "conitec-pcdts-manifest.json",
)


def get_data_dir() -> Path:
    """Resolve diretório local XDG para o snapshot offline do saude-br."""
    return get_cache_dir("saude-br", env_var="SAUDE_BR_DATA_DIR")


def get_sqlite_path() -> Path:
    """Resolve caminho do `saude.sqlite` local (honra `SAUDE_BR_DB`)."""
    env_db = os.environ.get("SAUDE_BR_DB", "").strip()
    if env_db:
        return Path(env_db).expanduser()
    return get_data_dir() / "saude.sqlite"


def _safe_child_path(base_dir: Path, filename: str) -> Path:
    return safe_child_path(base_dir, filename)


def _validate_sha256_hex(expected: str, label: str) -> str:
    return _validate_sha256_hex_core(expected, label=label)


def _download_bytes_or_file(
    url: str,
    dest: Path,
    *,
    timeout: float = 180.0,
    max_bytes: int = MAX_DOWNLOAD_BYTES,
    allow_file: bool = False,
) -> str:
    parsed = urllib.parse.urlparse(url)
    scheme = parsed.scheme.lower()
    if scheme == "https":
        _, digest_hex = download_https_to_file(
            url,
            dest,
            headers={"User-Agent": "saude-br-cli/0.10.0"},
            timeout=timeout,
            max_bytes=max_bytes,
            allowed_hosts=GITHUB_RELEASE_ALLOWED_HOSTS,
            redirect_policy="https_allowlisted_redirects",
        )
        return digest_hex
    if scheme != "file" or not allow_file:
        raise ValueError(
            f"Esquema de URL não permitido em sync_catalog: {parsed.scheme!r}. "
            "Use exclusivamente HTTPS."
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".tmp", dir=dest.parent)
    tmp = Path(tmp_name)
    req = urllib.request.Request(url, headers={"User-Agent": "saude-br-cli/0.10.0"})
    digest = hashlib.sha256()
    total = 0
    closed = False
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, os.fdopen(fd, "wb") as out:
            closed = True
            while True:
                chunk = resp.read(1_048_576)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError(
                        f"Download excedeu limite máximo de {max_bytes} bytes para {url}."
                    )
                out.write(chunk)
                digest.update(chunk)
        os.replace(tmp, dest)
    except Exception:
        if not closed:
            os.close(fd)
        tmp.unlink(missing_ok=True)
        raise
    return digest.hexdigest()


def _extract_gzip_bounded(archive_path: Path, dest_path: Path, *, max_bytes: int) -> None:
    extract_gzip_file_bounded(archive_path, dest_path, max_bytes=max_bytes)


def get_catalog_status(sqlite_path: Path | None = None) -> dict[str, Any]:
    """Inspeciona integridade e metadados do snapshot SQLite offline local (somente leitura)."""
    resolved = sqlite_path or get_sqlite_path()
    instrucao = "Execute `saude-br data sync` para baixar o catálogo offline verificado (SHA-256)."
    if not resolved.exists():
        return {
            "disponivel": False,
            "sqlite_path": str(resolved),
            "snapshot_tag": None,
            "built_at_utc": None,
            "schema_version": None,
            "counts": {},
            "instrucao_sync": instrucao,
        }

    meta: dict[str, str] = {}
    counts: dict[str, int] = {}
    ro_uri = f"file:{urllib.parse.quote(str(resolved.resolve()))}?mode=ro"
    conn = sqlite3.connect(ro_uri, uri=True)
    try:
        for key, val in conn.execute("SELECT key, value FROM meta").fetchall():
            meta[str(key)] = str(val)
        for tbl in (
            "anvisa_medicamentos",
            "cmed_precos",
            "rename_itens",
            "cnes_estabelecimentos",
        ):
            row = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()
            counts[tbl] = int(row[0]) if row else 0
        for opt_tbl in (
            "pfpb_farmacias",
            "rol_ans",
            "ans_operadoras",
            "anvisa_controlados",
            "sigtap_opm",
            "conitec_pcdts",
        ):
            opt_exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                (opt_tbl,),
            ).fetchone()
            if opt_exists:
                row = conn.execute(f"SELECT COUNT(*) FROM {opt_tbl}").fetchone()
                counts[opt_tbl] = int(row[0]) if row else 0
    finally:
        conn.close()

    return {
        "disponivel": True,
        "sqlite_path": str(resolved),
        "snapshot_tag": meta.get("snapshot_tag"),
        "built_at_utc": meta.get("built_at_utc"),
        "schema_version": meta.get("schema_version"),
        "counts": counts,
        "instrucao_sync": instrucao,
    }


def read_local_submanifest(filename: str) -> dict[str, Any] | None:
    """Lê manifesto auxiliar (`meds-`, `cnes-` ou `pfpb-manifest.json`) com confinamento."""
    candidate = _safe_child_path(get_data_dir(), filename)
    try:
        raw = read_regular_file_nofollow(candidate, 10 * 1024 * 1024)
    except FileNotFoundError:
        return None
    except ValueError as exc:
        if isinstance(exc.__cause__, FileNotFoundError):
            return None
        raise
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"Submanifesto '{filename}' deve conter objeto JSON raiz.")
    return dict(data)


def sync_catalog(
    *,
    base_url: str | None = None,
    repo: str = DEFAULT_REPO,
    tag: str = DEFAULT_SNAPSHOT_TAG,
    dest_dir: Path | None = None,
) -> dict[str, Any]:
    """Baixa `manifest.json` + `saude.sqlite.gz`, valida SHA-256 e instala atomicamente."""
    target_dir = (dest_dir or get_data_dir()).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    origin = (
        base_url.rstrip("/") if base_url else f"https://github.com/{repo}/releases/download/{tag}"
    )
    allow_file = bool(base_url and urllib.parse.urlparse(origin).scheme.lower() == "file")

    manifest_tmp = target_dir / "manifest.json.tmp"
    _download_bytes_or_file(f"{origin}/manifest.json", manifest_tmp, allow_file=allow_file)
    try:
        manifest_raw = read_regular_file_nofollow(manifest_tmp, 10 * 1024 * 1024).decode("utf-8")
        loaded_manifest = json.loads(manifest_raw)
        if not isinstance(loaded_manifest, dict):
            raise ValueError("manifest.json deve conter objeto JSON raiz.")
        manifest: dict[str, Any] = dict(loaded_manifest)
        archive_name = str(manifest.get("archive_filename", "saude.sqlite.gz"))
        sqlite_name = str(manifest.get("sqlite_filename", "saude.sqlite"))
        # Valida nomes seguros e confinamento dentro de target_dir.
        _safe_child_path(target_dir, archive_name)
        final_db = _safe_child_path(target_dir, sqlite_name)
        expected_arch_sha = _validate_sha256_hex(str(manifest["archive_sha256"]), archive_name)
        expected_db_sha = _validate_sha256_hex(str(manifest["sqlite_sha256"]), sqlite_name)
    except Exception:
        manifest_tmp.unlink(missing_ok=True)
        raise

    archive_tmp = _safe_child_path(target_dir, f"{archive_name}.tmp")
    sqlite_tmp = _safe_child_path(target_dir, f"{sqlite_name}.tmp")
    try:
        actual_arch_sha = _download_bytes_or_file(
            f"{origin}/{archive_name}", archive_tmp, allow_file=allow_file
        )
        if not hmac.compare_digest(actual_arch_sha, expected_arch_sha):
            raise ValueError(
                f"Hash SHA-256 divergente para {archive_name}: "
                f"esperado {expected_arch_sha}, obtido {actual_arch_sha}."
            )

        _extract_gzip_bounded(archive_tmp, sqlite_tmp, max_bytes=MAX_UNCOMPRESSED_BYTES)
        actual_db_sha = _sha256_file(sqlite_tmp)
        if not hmac.compare_digest(actual_db_sha, expected_db_sha):
            raise ValueError(
                f"Hash SHA-256 divergente para {sqlite_name}: "
                f"esperado {expected_db_sha}, obtido {actual_db_sha}."
            )
    except Exception:
        sqlite_tmp.unlink(missing_ok=True)
        archive_tmp.unlink(missing_ok=True)
        manifest_tmp.unlink(missing_ok=True)
        raise

    final_manifest = target_dir / "manifest.json"
    os.replace(sqlite_tmp, final_db)
    os.replace(manifest_tmp, final_manifest)
    archive_tmp.unlink(missing_ok=True)

    # Baixa manifestos auxiliares opcionais para os resources MCP de catálogo.
    submanifest_hashes = manifest.get("submanifest_sha256")
    raw_hashes = submanifest_hashes if isinstance(submanifest_hashes, dict) else {}
    for subname in _SUBMANIFEST_NAMES:
        sub_tmp = target_dir / f"{subname}.tmp"
        try:
            actual_sub_sha = _download_bytes_or_file(
                f"{origin}/{subname}", sub_tmp, allow_file=allow_file
            )
            if subname in raw_hashes:
                expected_sub_sha = _validate_sha256_hex(str(raw_hashes[subname]), subname)
                if not hmac.compare_digest(actual_sub_sha, expected_sub_sha):
                    logger.warning(
                        "Submanifesto opcional %s descartado por SHA-256 divergente.", subname
                    )
                    raise ValueError(f"Hash SHA-256 divergente para submanifesto {subname}.")
            os.replace(sub_tmp, target_dir / subname)
        except Exception:
            sub_tmp.unlink(missing_ok=True)

    return {
        "snapshot_tag": str(manifest.get("snapshot_tag", tag)),
        "origem": origin,
        "sqlite_path": str(final_db),
        "manifest_path": str(final_manifest),
        "archive_sha256": actual_arch_sha,
        "sqlite_sha256": actual_db_sha,
        "counts": manifest.get("counts", {}),
    }


__all__ = [
    "DEFAULT_REPO",
    "DEFAULT_SNAPSHOT_TAG",
    "MAX_DOWNLOAD_BYTES",
    "MAX_UNCOMPRESSED_BYTES",
    "get_catalog_status",
    "get_data_dir",
    "get_sqlite_path",
    "read_local_submanifest",
    "sync_catalog",
]
