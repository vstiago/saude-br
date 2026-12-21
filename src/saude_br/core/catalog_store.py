"""Gerenciamento local do snapshot SQLite (`saude.sqlite`) com verificação SHA-256."""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_REPO = "vstiago/saude-br"
DEFAULT_SNAPSHOT_TAG = "data-saude-2026-12"


def get_data_dir() -> Path:
    """Resolve diretório local XDG para o snapshot offline do saude-br."""
    env_dir = os.environ.get("SAUDE_BR_DATA_DIR", "").strip()
    if env_dir:
        return Path(env_dir).expanduser()
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    if xdg:
        return Path(xdg).expanduser() / "saude-br"
    return Path.home() / ".cache" / "saude-br"


def get_sqlite_path() -> Path:
    """Resolve caminho do `saude.sqlite` local (honra `SAUDE_BR_DB`)."""
    env_db = os.environ.get("SAUDE_BR_DB", "").strip()
    if env_db:
        return Path(env_db).expanduser()
    return get_data_dir() / "saude.sqlite"


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1_048_576), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _download_bytes_or_file(url: str, dest: Path, *, timeout: float = 180.0) -> str:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f"{dest.name}.part")
    req = urllib.request.Request(url, headers={"User-Agent": "saude-br-cli/0.1.0"})
    digest = hashlib.sha256()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, tmp.open("wb") as out:
            while True:
                chunk = resp.read(1_048_576)
                if not chunk:
                    break
                out.write(chunk)
                digest.update(chunk)
        os.replace(tmp, dest)
    except Exception:
        tmp.unlink(missing_ok=True)
        raise
    return digest.hexdigest()


def get_catalog_status(sqlite_path: Path | None = None) -> dict[str, Any]:
    """Inspeciona integridade e metadados do snapshot SQLite offline local."""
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
    conn = sqlite3.connect(str(resolved))
    try:
        for key, val in conn.execute("SELECT key, value FROM meta").fetchall():
            meta[str(key)] = str(val)
        for tbl in ("anvisa_medicamentos", "cmed_precos", "rename_itens", "cnes_estabelecimentos"):
            row = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()
            counts[tbl] = int(row[0]) if row else 0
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
    """Lê manifesto auxiliar (`meds-manifest.json` ou `cnes-manifest.json`) no diretório local."""
    candidate = get_data_dir() / filename
    if candidate.exists():
        return dict(json.loads(candidate.read_text(encoding="utf-8")))
    return None


def sync_catalog(
    *,
    base_url: str | None = None,
    repo: str = DEFAULT_REPO,
    tag: str = DEFAULT_SNAPSHOT_TAG,
    dest_dir: Path | None = None,
) -> dict[str, Any]:
    """Baixa `manifest.json` + `saude.sqlite.gz`, valida SHA-256 e instala atomicamente."""
    target_dir = dest_dir or get_data_dir()
    target_dir.mkdir(parents=True, exist_ok=True)
    origin = (
        base_url.rstrip("/") if base_url else f"https://github.com/{repo}/releases/download/{tag}"
    )

    manifest_tmp = target_dir / "manifest.json.tmp"
    _download_bytes_or_file(f"{origin}/manifest.json", manifest_tmp)
    manifest: dict[str, Any] = dict(json.loads(manifest_tmp.read_text(encoding="utf-8")))

    archive_name = str(manifest.get("archive_filename", "saude.sqlite.gz"))
    sqlite_name = str(manifest.get("sqlite_filename", "saude.sqlite"))
    expected_arch_sha = str(manifest["archive_sha256"])
    expected_db_sha = str(manifest["sqlite_sha256"])

    archive_tmp = target_dir / f"{archive_name}.tmp"
    actual_arch_sha = _download_bytes_or_file(f"{origin}/{archive_name}", archive_tmp)
    if actual_arch_sha != expected_arch_sha:
        archive_tmp.unlink(missing_ok=True)
        manifest_tmp.unlink(missing_ok=True)
        raise ValueError(
            f"Hash SHA-256 divergente para {archive_name}: "
            f"esperado {expected_arch_sha}, obtido {actual_arch_sha}."
        )

    sqlite_tmp = target_dir / f"{sqlite_name}.tmp"
    try:
        with gzip.open(archive_tmp, "rb") as gz_in, sqlite_tmp.open("wb") as raw_out:
            shutil.copyfileobj(gz_in, raw_out, length=1_048_576)
        actual_db_sha = _sha256_file(sqlite_tmp)
        if actual_db_sha != expected_db_sha:
            raise ValueError(
                f"Hash SHA-256 divergente para {sqlite_name}: "
                f"esperado {expected_db_sha}, obtido {actual_db_sha}."
            )
    except Exception:
        sqlite_tmp.unlink(missing_ok=True)
        archive_tmp.unlink(missing_ok=True)
        manifest_tmp.unlink(missing_ok=True)
        raise

    final_db = target_dir / sqlite_name
    final_manifest = target_dir / "manifest.json"
    os.replace(sqlite_tmp, final_db)
    os.replace(manifest_tmp, final_manifest)
    archive_tmp.unlink(missing_ok=True)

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
    "get_catalog_status",
    "get_data_dir",
    "get_sqlite_path",
    "read_local_submanifest",
    "sync_catalog",
]
