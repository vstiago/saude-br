"""Gerenciamento local do snapshot SQLite (`saude.sqlite`) com verificação SHA-256."""

from __future__ import annotations

import gzip
import hashlib
import hmac
import json
import os
import re
import sqlite3
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_REPO = "vstiago/saude-br"
DEFAULT_SNAPSHOT_TAG = "data-saude-2026-12"
MAX_DOWNLOAD_BYTES = 512 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 1024 * 1024 * 1024
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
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


def _safe_child_path(base_dir: Path, filename: str) -> Path:
    name = str(filename).strip()
    if not name or ".." in name or "/" in name or "\\" in name or not _SAFE_FILENAME_RE.match(name):
        raise ValueError(f"Nome de arquivo inválido ou inseguro no manifesto: {filename!r}.")
    root = base_dir.resolve()
    candidate = (root / name).resolve()
    if not candidate.is_relative_to(root):
        raise ValueError(f"Caminho fora do diretório de destino rejeitado: {filename!r}.")
    return candidate


def _validate_sha256_hex(expected: str, label: str) -> str:
    norm = str(expected).strip().lower()
    if not _SHA256_RE.match(norm):
        raise ValueError(f"Hash SHA-256 inválido para {label}: {expected!r}.")
    return norm


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1_048_576), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
    allowed_schemes = {"https", "file"} if allow_file else {"https"}
    if scheme not in allowed_schemes:
        raise ValueError(
            f"Esquema de URL não permitido em sync_catalog: {parsed.scheme!r}. "
            "Use exclusivamente HTTPS."
        )
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f"{dest.name}.part")
    req = urllib.request.Request(url, headers={"User-Agent": "saude-br-cli/0.6.0"})
    digest = hashlib.sha256()
    total = 0
    try:
        resp_cm = (
            urllib.request.build_opener(_HttpsOnlyRedirectHandler).open(req, timeout=timeout)
            if scheme == "https"
            else urllib.request.urlopen(req, timeout=timeout)
        )
        with resp_cm as resp, tmp.open("wb") as out:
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
        tmp.unlink(missing_ok=True)
        raise
    return digest.hexdigest()


def _extract_gzip_bounded(archive_path: Path, dest_path: Path, *, max_bytes: int) -> None:
    written = 0
    with gzip.open(archive_path, "rb") as gz_in, dest_path.open("wb") as raw_out:
        while True:
            chunk = gz_in.read(1_048_576)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                raise ValueError(
                    f"Arquivo descomprimido excedeu limite máximo de {max_bytes} bytes."
                )
            raw_out.write(chunk)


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
    target_dir = (dest_dir or get_data_dir()).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    origin = (
        base_url.rstrip("/") if base_url else f"https://github.com/{repo}/releases/download/{tag}"
    )
    allow_file = bool(base_url and urllib.parse.urlparse(origin).scheme.lower() == "file")

    manifest_tmp = target_dir / "manifest.json.tmp"
    _download_bytes_or_file(f"{origin}/manifest.json", manifest_tmp, allow_file=allow_file)
    try:
        manifest: dict[str, Any] = dict(json.loads(manifest_tmp.read_text(encoding="utf-8")))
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
    for subname in _SUBMANIFEST_NAMES:
        sub_tmp = target_dir / f"{subname}.tmp"
        try:
            _download_bytes_or_file(f"{origin}/{subname}", sub_tmp, allow_file=allow_file)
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
