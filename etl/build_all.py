"""Orquestrador ETL unificado `python -m etl.build_all`: ANVISA + CMED + RENAME + CNES."""

from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import sqlite3
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse

from etl.cnes.build import build_cnes_artifacts
from etl.cnes.parse import CNES_DEFAULT_URL, CNES_UBS_FALLBACK_URL
from etl.common import SCHEMA_VERSION, download_file, init_saude_sqlite_schema, sha256_file
from etl.meds.anvisa import ANVISA_DEFAULT_URL
from etl.meds.build import build_meds_artifacts
from etl.meds.cmed import CMED_DEFAULT_URL


def build_all_snapshots(
    *,
    output_dir: Path,
    snapshot_tag: str,
    anvisa_csv: Path | None = None,
    cmed_file: Path | None = None,
    cnes_input: Path | None = None,
    rename_file: Path | None = None,
    anvisa_url: str = ANVISA_DEFAULT_URL,
    cmed_url: str = CMED_DEFAULT_URL,
    cnes_url: str = CNES_DEFAULT_URL,
    cnes_fallback_url: str = CNES_UBS_FALLBACK_URL,
    include_inactive: bool = False,
    min_anvisa_rows: int = 0,
    min_cmed_rows: int = 0,
    min_cnes_rows: int = 0,
) -> dict[str, Any]:
    """Compila SQLite (`saude.sqlite.gz`), shards `meds/` e `cnes/` e `manifest.json`."""
    output_dir.mkdir(parents=True, exist_ok=True)
    built_at_utc = datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    with tempfile.TemporaryDirectory(prefix="saude-br-etl-") as tmp_str:
        tmp_dir = Path(tmp_str)

        if anvisa_csv is not None:
            resolved_anvisa = anvisa_csv
            anvisa_sha256 = sha256_file(resolved_anvisa)
            anvisa_origin = str(anvisa_csv)
        else:
            resolved_anvisa = tmp_dir / "DADOS_ABERTOS_MEDICAMENTOS.csv"
            anvisa_sha256 = download_file(anvisa_url, resolved_anvisa)
            anvisa_origin = anvisa_url

        if cmed_file is not None:
            resolved_cmed = cmed_file
            cmed_sha256 = sha256_file(resolved_cmed)
            cmed_origin = str(cmed_file)
        else:
            cmed_path = urlparse(cmed_url).path.lower()
            if cmed_path.endswith(".xls") and not cmed_path.endswith(".xlsx"):
                raise ValueError(
                    "Formato CMED .xls (BIFF8 legado) não é suportado diretamente; "
                    "forneça um arquivo .xlsx ou .csv."
                )
            ext = ".xlsx" if cmed_path.endswith((".xlsx", ".xlsm")) else ".csv"
            resolved_cmed = tmp_dir / f"TA_PRECO_MEDICAMENTO{ext}"
            cmed_sha256 = download_file(cmed_url, resolved_cmed)
            cmed_origin = cmed_url

        if cnes_input is not None:
            resolved_cnes = cnes_input
            cnes_sha256 = sha256_file(resolved_cnes)
            cnes_origin = str(cnes_input)
        else:
            resolved_cnes = tmp_dir / "cnes_estabelecimentos_csv.zip"
            try:
                cnes_sha256 = download_file(cnes_url, resolved_cnes)
                cnes_origin = cnes_url
            except (URLError, OSError):
                resolved_cnes = tmp_dir / "Unidades_Basicas_Saude-UBS_csv.zip"
                cnes_sha256 = download_file(cnes_fallback_url, resolved_cnes)
                cnes_origin = cnes_fallback_url

        tmp_db = tmp_dir / "saude.sqlite.tmp"
        conn = sqlite3.connect(str(tmp_db))
        try:
            init_saude_sqlite_schema(conn)

            meds_manifest = build_meds_artifacts(
                anvisa_csv=resolved_anvisa,
                cmed_path=resolved_cmed,
                output_dir=output_dir,
                snapshot_tag=snapshot_tag,
                rename_path=rename_file,
                sqlite_conn=conn,
                include_inactive=include_inactive,
            )
            cnes_manifest = build_cnes_artifacts(
                cnes_input=resolved_cnes,
                output_dir=output_dir,
                snapshot_tag=snapshot_tag,
                sqlite_conn=conn,
            )

            anvisa_count = int(meds_manifest["counts"]["anvisa_medicamentos"])
            cmed_count = int(meds_manifest["counts"]["cmed_precos"])
            cnes_count = int(cnes_manifest["total_unidades"])

            if anvisa_count < min_anvisa_rows:
                raise RuntimeError(
                    f"Contagem ANVISA abaixo do mínimo ({anvisa_count} < {min_anvisa_rows})."
                )
            if cmed_count < min_cmed_rows:
                raise RuntimeError(
                    f"Contagem CMED abaixo do mínimo ({cmed_count} < {min_cmed_rows})."
                )
            if cnes_count < min_cnes_rows:
                raise RuntimeError(
                    f"Contagem CNES abaixo do mínimo ({cnes_count} < {min_cnes_rows})."
                )

            meta_rows = [
                ("schema_version", str(SCHEMA_VERSION)),
                ("dataset", "saude"),
                ("snapshot_tag", snapshot_tag),
                ("built_at_utc", built_at_utc),
                ("anvisa_url", anvisa_origin),
                ("cmed_url", cmed_origin),
                ("cnes_url", cnes_origin),
                ("anvisa_source_sha256", anvisa_sha256),
                ("cmed_source_sha256", cmed_sha256),
                ("cnes_source_sha256", cnes_sha256),
                ("total_medicamentos_anvisa", str(anvisa_count)),
                ("total_precos_cmed", str(cmed_count)),
                ("total_unidades_cnes", str(cnes_count)),
            ]
            with conn:
                conn.executemany("INSERT INTO meta (key, value) VALUES (?, ?)", meta_rows)

            conn.execute("ANALYZE")
            conn.execute("VACUUM")
        finally:
            conn.close()

        sqlite_path = output_dir / "saude.sqlite"
        shutil.copyfile(tmp_db, sqlite_path)
        sqlite_sha256 = sha256_file(sqlite_path)
        sqlite_bytes = sqlite_path.stat().st_size

        archive_path = output_dir / "saude.sqlite.gz"
        tmp_gz = tmp_dir / "saude.sqlite.gz.tmp"
        with (
            sqlite_path.open("rb") as src_fh,
            tmp_gz.open("wb") as raw_gz,
            gzip.GzipFile(
                filename="saude.sqlite",
                mode="wb",
                fileobj=raw_gz,
                compresslevel=9,
                mtime=0,
            ) as gz_fh,
        ):
            shutil.copyfileobj(src_fh, gz_fh, length=1_048_576)

        os.replace(tmp_gz, archive_path)
        archive_sha256 = sha256_file(archive_path)
        archive_bytes = archive_path.stat().st_size

        manifest: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "dataset": "saude",
            "snapshot_tag": snapshot_tag,
            "built_at_utc": built_at_utc,
            "sqlite_filename": "saude.sqlite",
            "archive_filename": "saude.sqlite.gz",
            "sqlite_bytes": sqlite_bytes,
            "archive_bytes": archive_bytes,
            "sqlite_sha256": sqlite_sha256,
            "archive_sha256": archive_sha256,
            "counts": {
                "anvisa_medicamentos": anvisa_count,
                "cmed_precos": cmed_count,
                "rename_itens": int(meds_manifest["counts"]["rename_itens"]),
                "principios_ativos": int(meds_manifest["counts"]["principios_ativos"]),
                "cnes_estabelecimentos": cnes_count,
            },
            "sources": {
                "anvisa": anvisa_origin,
                "cmed": cmed_origin,
                "cnes": cnes_origin,
                "anvisa_sha256": anvisa_sha256,
                "cmed_sha256": cmed_sha256,
                "cnes_sha256": cnes_sha256,
            },
            "manifests": {
                "meds": "meds/meds-manifest.json",
                "cnes": "cnes/cnes-manifest.json",
            },
        }
        manifest_path = output_dir / "manifest.json"
        manifest_path.write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return manifest


def main(argv: Sequence[str] | None = None) -> int:
    """CLI `python -m etl.build_all`."""
    parser = argparse.ArgumentParser(
        prog="python -m etl.build_all",
        description="Compila snapshots oficiais ANVISA + CMED + RENAME + CNES (SQLite + shards).",
    )
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--snapshot-tag",
        default=f"data-saude-{datetime.now(tz=UTC).strftime('%Y-%m')}",
    )
    parser.add_argument("--anvisa-csv", type=Path, default=None)
    parser.add_argument("--cmed-file", type=Path, default=None)
    parser.add_argument("--cnes-input", type=Path, default=None)
    parser.add_argument("--rename-file", type=Path, default=None)
    parser.add_argument("--anvisa-url", default=ANVISA_DEFAULT_URL)
    parser.add_argument("--cmed-url", default=CMED_DEFAULT_URL)
    parser.add_argument("--cmed-xls-url", default="")
    parser.add_argument("--cnes-url", default=CNES_DEFAULT_URL)
    parser.add_argument("--include-inactive", action="store_true")
    parser.add_argument("--min-anvisa-rows", type=int, default=0)
    parser.add_argument("--min-cmed-rows", type=int, default=0)
    parser.add_argument("--min-cnes-rows", type=int, default=0)
    args = parser.parse_args(list(argv) if argv is not None else None)

    effective_cmed_url = args.cmed_xls_url.strip() or args.cmed_url
    manifest = build_all_snapshots(
        output_dir=args.output_dir,
        snapshot_tag=args.snapshot_tag,
        anvisa_csv=args.anvisa_csv,
        cmed_file=args.cmed_file,
        cnes_input=args.cnes_input,
        rename_file=args.rename_file,
        anvisa_url=args.anvisa_url,
        cmed_url=effective_cmed_url,
        cnes_url=args.cnes_url,
        include_inactive=args.include_inactive,
        min_anvisa_rows=args.min_anvisa_rows,
        min_cmed_rows=args.min_cmed_rows,
        min_cnes_rows=args.min_cnes_rows,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
