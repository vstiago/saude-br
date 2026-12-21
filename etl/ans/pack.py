"""Compilador offline do Rol ANS/TUSS/DUT para `rol-ans.json.gz`, manifesto SHA-256 e SQLite."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from etl.ans.parse import RolAnsRow, parse_rol_ans_input
from etl.common import SCHEMA_VERSION, StrTable, write_gzip_json

ROL_ANS_FILENAME = "rol-ans.json.gz"
ROL_ANS_MANIFEST_FILENAME = "rol-ans-manifest.json"


def _insert_rol_ans_sqlite(conn: sqlite3.Connection, rows: list[RolAnsRow]) -> None:
    sql = (
        "INSERT INTO rol_ans ("
        "codigo_tuss, procedimento, procedimento_norm, segmentacoes, dut, "
        "grupo, subgrupo, vigencia, rn_alteracao"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [
            (
                r.codigo_tuss,
                r.procedimento,
                r.procedimento_norm,
                ",".join(r.segmentacoes),
                r.dut,
                r.grupo,
                r.subgrupo,
                r.vigencia,
                r.rn_alteracao,
            )
            for r in rows
        ],
    )


def build_rol_ans_artifacts(
    *,
    rol_input: Path,
    output_dir: Path,
    snapshot_tag: str,
    versao_rol: str = "RN 465/2021 (atualizado)",
    tuss_input: Path | None = None,
    sqlite_conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """Compila `ans/rol-ans.json.gz`, `ans/rol-ans-manifest.json` e insere na tabela `rol_ans`."""
    ans_dir = output_dir / "ans"
    ans_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    grupos = StrTable()
    subgrupos = StrTable()
    packed_rows: list[list[Any]] = []
    sqlite_batch: list[RolAnsRow] = []
    total_count = 0
    total_com_dut = 0

    for row in parse_rol_ans_input(rol_input, tuss_path=tuss_input):
        total_count += 1
        if row.dut:
            total_com_dut += 1
        g_idx = grupos.intern(row.grupo)
        sg_idx = subgrupos.intern(row.subgrupo)
        packed_rows.append(
            [
                row.codigo_tuss,
                row.procedimento,
                ",".join(row.segmentacoes),
                row.dut,
                g_idx,
                sg_idx,
                row.vigencia,
                row.rn_alteracao,
            ]
        )
        if sqlite_conn is not None:
            sqlite_batch.append(row)
            if len(sqlite_batch) >= 2000:
                with sqlite_conn:
                    _insert_rol_ans_sqlite(sqlite_conn, sqlite_batch)
                sqlite_batch.clear()

    if sqlite_conn is not None and sqlite_batch:
        with sqlite_conn:
            _insert_rol_ans_sqlite(sqlite_conn, sqlite_batch)
        sqlite_batch.clear()

    if sqlite_conn is not None:
        meta_tbl = sqlite_conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'"
        ).fetchone()
        if meta_tbl:
            with sqlite_conn:
                sqlite_conn.execute(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                    ("versao_rol", versao_rol),
                )

    payload = {
        "schema_version": SCHEMA_VERSION,
        "snapshot_tag": snapshot_tag,
        "versao_rol": versao_rol,
        "grupos": grupos.items,
        "subgrupos": subgrupos.items,
        "rows": packed_rows,
    }
    gz_path = ans_dir / ROL_ANS_FILENAME
    sha, size = write_gzip_json(gz_path, payload)

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset": "rol_ans",
        "snapshot_tag": snapshot_tag,
        "generated_at": generated_at,
        "versao_rol": versao_rol,
        "filename": ROL_ANS_FILENAME,
        "total_procedimentos": total_count,
        "total_com_dut": total_com_dut,
        "sha256": sha,
        "size_bytes": size,
    }
    manifest_path = ans_dir / ROL_ANS_MANIFEST_FILENAME
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


__all__ = ["ROL_ANS_FILENAME", "ROL_ANS_MANIFEST_FILENAME", "build_rol_ans_artifacts"]
