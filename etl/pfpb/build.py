"""Compilador PFPB para 27 shards estaduais `.json.gz` + manifesto SHA-256 + SQLite."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from etl.common import SCHEMA_VERSION, VALID_UFS, StrTable, write_gzip_json
from etl.pfpb.parse import PfpbRow, parse_pfpb_input

SORTED_UFS: tuple[str, ...] = tuple(sorted(VALID_UFS))


def _insert_pfpb_sqlite(conn: sqlite3.Connection, rows: list[PfpbRow]) -> None:
    sql = (
        "INSERT OR REPLACE INTO pfpb_farmacias ("
        "cnpj, nome_fantasia, nome_norm, uf, municipio, municipio_norm, "
        "bairro, endereco, cep, telefone"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [
            (
                r.cnpj,
                r.nome_fantasia,
                r.nome_norm,
                r.uf,
                r.municipio,
                r.municipio_norm,
                r.bairro,
                r.endereco,
                r.cep,
                r.telefone,
            )
            for r in rows
        ],
    )


def build_pfpb_artifacts(
    *,
    pfpb_input: Path,
    output_dir: Path,
    snapshot_tag: str,
    sqlite_conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Compila 27 shards `pfpb-{UF}.json.gz`, `pfpb-manifest.json` e insere no SQLite."""
    pfpb_dir = output_dir / "pfpb"
    pfpb_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    per_uf_rows: dict[str, list[list[Any]]] = {uf: [] for uf in SORTED_UFS}
    per_uf_tables: dict[str, dict[str, StrTable]] = {
        uf: {"m": StrTable(), "b": StrTable()} for uf in SORTED_UFS
    }
    sqlite_batch: list[PfpbRow] = []
    total_count = 0

    for row in parse_pfpb_input(pfpb_input):
        total_count += 1
        tables = per_uf_tables[row.uf]
        mun_idx = tables["m"].intern(row.municipio)
        bairro_idx = tables["b"].intern(row.bairro)
        per_uf_rows[row.uf].append(
            [
                row.cnpj,
                row.nome_fantasia,
                mun_idx,
                bairro_idx,
                row.endereco,
                row.cep,
                row.telefone,
            ]
        )
        if sqlite_conn is not None:
            sqlite_batch.append(row)
            if len(sqlite_batch) >= 5000:
                with sqlite_conn:
                    _insert_pfpb_sqlite(sqlite_conn, sqlite_batch)
                sqlite_batch.clear()

    if sqlite_conn is not None and sqlite_batch:
        with sqlite_conn:
            _insert_pfpb_sqlite(sqlite_conn, sqlite_batch)
        sqlite_batch.clear()

    ufs_manifest: dict[str, dict[str, Any]] = {}
    for uf in SORTED_UFS:
        filename = f"pfpb-{uf}.json.gz"
        shard_path = pfpb_dir / filename
        tables = per_uf_tables[uf]
        payload = {
            "schema_version": SCHEMA_VERSION,
            "snapshot_tag": snapshot_tag,
            "uf": uf,
            "municipios": tables["m"].items,
            "bairros": tables["b"].items,
            "rows": per_uf_rows[uf],
        }
        sha, size = write_gzip_json(shard_path, payload)
        ufs_manifest[uf] = {
            "uf": uf,
            "filename": filename,
            "total_farmacias": len(per_uf_rows[uf]),
            "sha256": sha,
            "size_bytes": size,
        }

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset": "pfpb",
        "snapshot_tag": snapshot_tag,
        "generated_at": generated_at,
        "total_farmacias": total_count,
        "total_ufs": len(SORTED_UFS),
        "ufs": ufs_manifest,
    }
    manifest_path = pfpb_dir / "pfpb-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


__all__ = ["SORTED_UFS", "build_pfpb_artifacts"]
