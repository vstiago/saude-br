"""Compilador unificado ANVISA + CMED + RENAME + PFPB em índice global, 27 shards e SQLite."""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from etl.common import SCHEMA_VERSION, normalize_text, write_gzip_json
from etl.meds.anvisa import AnvisaRow, parse_anvisa_csv
from etl.meds.cmed import CmedRow, parse_cmed_input
from etl.meds.controlados import (
    CONTROLADOS_FLAGS_MASK,
    CONTROLADOS_FLAGS_VERSION,
    FLAG_ANTIMICROBIANO,
    FLAG_CONTROLADO_LISTA_A,
    FLAG_CONTROLADO_LISTA_B1,
    FLAG_CONTROLADO_LISTA_B2,
    FLAG_CONTROLADO_LISTA_C1,
    FLAG_CONTROLADO_LISTA_C2,
    FLAG_CONTROLADO_LISTA_C3,
    FLAG_CONTROLADO_LISTA_C5,
    FLAG_RETENCAO_GLP1,
    classify_dcb,
    insert_controlados_sqlite,
    load_controlados_catalog,
)
from etl.meds.rename import RenameItem, load_rename_items
from saude_br.core.params import load_farmacia_popular_elenco

FLAG_FARMACIA_POPULAR = 1
FLAG_RENAME_CBAF = 2
FLAG_RENAME_CESAF = 4
FLAG_RENAME_CEAF = 8
FLAG_TEM_GENERICO = 16
FLAG_TEM_PRECO_CMED = 32

SHARD_KEYS: tuple[str, ...] = (*(chr(c) for c in range(ord("A"), ord("Z") + 1)), "0")


def shard_key_for(principio_norm: str) -> str:
    """Mapeia princípio ativo normalizado para um dos 27 shards alfabéticos (`A`..`Z`, `0`)."""
    if principio_norm and "A" <= principio_norm[0] <= "Z":
        return principio_norm[0]
    return "0"


def _rename_flag(componente: str) -> int:
    comp = componente.upper()
    if comp.startswith("CBAF"):
        return FLAG_RENAME_CBAF
    if comp.startswith("CESAF"):
        return FLAG_RENAME_CESAF
    if comp.startswith("CEAF"):
        return FLAG_RENAME_CEAF
    return 0


def _build_pfpb_set() -> dict[str, list[dict[str, str]]]:
    elenco = load_farmacia_popular_elenco()
    out: dict[str, list[dict[str, str]]] = defaultdict(list)
    for item in elenco.itens:
        if item.tipo != "medicamento":
            continue
        out[normalize_text(item.principio_ativo_norm)].append(
            {
                "indicacao": item.indicacao,
                "apresentacao": item.apresentacao,
            }
        )
    return out


def _ensure_bucket(
    buckets: dict[str, dict[str, Any]],
    pa_norm: str,
    pa_label: str,
) -> dict[str, Any]:
    bucket = buckets.get(pa_norm)
    if bucket is None:
        bucket = {
            "p": pa_label,
            "pn": pa_norm,
            "aliases": set(),
            "flags": 0,
            "anvisa": [],
            "cmed": [],
            "rename": [],
            "pfpb": [],
        }
        buckets[pa_norm] = bucket
    return bucket


def _insert_anvisa_sqlite(conn: sqlite3.Connection, rows: list[AnvisaRow]) -> None:
    sql = (
        "INSERT INTO anvisa_medicamentos ("
        "nome_produto, nome_produto_norm, principio_ativo, principio_ativo_norm, "
        "categoria_regulatoria, categoria_norm, numero_registro, situacao_registro, "
        "classe_terapeutica, empresa_detentora, data_vencimento"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [
            (
                r.nome_produto,
                r.nome_produto_norm,
                r.principio_ativo,
                r.principio_ativo_norm,
                r.categoria_regulatoria,
                r.categoria_norm,
                r.numero_registro,
                r.situacao_registro,
                r.classe_terapeutica,
                r.empresa_detentora,
                r.data_vencimento,
            )
            for r in rows
        ],
    )


def _insert_cmed_sqlite(conn: sqlite3.Connection, rows: list[CmedRow]) -> None:
    sql = (
        "INSERT INTO cmed_precos ("
        "substancia, substancia_norm, laboratorio, numero_registro, ean1, produto, "
        "produto_norm, apresentacao, classe_terapeutica, tipo_produto, pf_0_cents, "
        "pmc_json, pmvg_0_cents, cap, confaz_87, restricao_hospitalar, tarja"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [
            (
                r.substancia,
                r.substancia_norm,
                r.laboratorio,
                r.numero_registro,
                r.ean1,
                r.produto,
                r.produto_norm,
                r.apresentacao,
                r.classe_terapeutica,
                r.tipo_produto,
                r.pf_0_cents,
                json.dumps(r.pmc_by_icms_cents, separators=(",", ":"), sort_keys=True),
                r.pmvg_0_cents,
                1 if r.cap else 0,
                1 if r.confaz_87 else 0,
                1 if r.restricao_hospitalar else 0,
                r.tarja,
            )
            for r in rows
        ],
    )


def _insert_rename_sqlite(conn: sqlite3.Connection, items: list[RenameItem]) -> None:
    sql = (
        "INSERT INTO rename_itens (dcb, dcb_norm, apresentacao, componente, anexo) "
        "VALUES (?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [(i.dcb, i.dcb_norm, i.apresentacao, i.componente, i.anexo) for i in items],
    )


def build_meds_artifacts(
    *,
    anvisa_csv: Path,
    cmed_path: Path,
    output_dir: Path,
    snapshot_tag: str,
    rename_path: Path | None = None,
    controlados_path: Path | None = None,
    sqlite_conn: sqlite3.Connection | None = None,
    include_inactive: bool = False,
) -> dict[str, Any]:
    """Compila `meds-index.json.gz`, 27 shards `meds-*.json.gz` e `meds-manifest.json`."""
    meds_dir = output_dir / "meds"
    meds_dir.mkdir(parents=True, exist_ok=True)
    generated_at = datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    pfpb_map = _build_pfpb_set()
    controlados_catalog = load_controlados_catalog(controlados_path)
    rename_items = load_rename_items(rename_path)
    rename_by_pa: dict[str, list[RenameItem]] = defaultdict(list)
    for r_item in rename_items:
        rename_by_pa[r_item.dcb_norm].append(r_item)

    buckets: dict[str, dict[str, Any]] = {}
    anvisa_batch: list[AnvisaRow] = []
    anvisa_count = 0
    reg_to_pa: dict[str, str] = {}

    for a_row in parse_anvisa_csv(anvisa_csv, include_inactive=include_inactive):
        anvisa_count += 1
        pa_norm = a_row.principio_ativo_norm or a_row.nome_produto_norm
        if not pa_norm:
            continue
        if a_row.numero_registro:
            reg_to_pa.setdefault(a_row.numero_registro, pa_norm)
        b = _ensure_bucket(buckets, pa_norm, a_row.principio_ativo or a_row.nome_produto)
        if a_row.nome_produto_norm:
            b["aliases"].add(a_row.nome_produto_norm)
        if "GENERIC" in a_row.categoria_norm:
            b["flags"] |= FLAG_TEM_GENERICO
        b["anvisa"].append(
            [
                a_row.nome_produto,
                a_row.categoria_regulatoria,
                a_row.numero_registro,
                a_row.empresa_detentora,
                a_row.classe_terapeutica,
                a_row.situacao_registro,
            ]
        )
        if sqlite_conn is not None:
            anvisa_batch.append(a_row)
            if len(anvisa_batch) >= 5000:
                with sqlite_conn:
                    _insert_anvisa_sqlite(sqlite_conn, anvisa_batch)
                anvisa_batch.clear()

    if sqlite_conn is not None and anvisa_batch:
        with sqlite_conn:
            _insert_anvisa_sqlite(sqlite_conn, anvisa_batch)
        anvisa_batch.clear()

    cmed_batch: list[CmedRow] = []
    cmed_count = 0
    for c_row in parse_cmed_input(cmed_path):
        cmed_count += 1
        pa_norm = reg_to_pa.get(c_row.numero_registro) or c_row.substancia_norm
        if not pa_norm:
            continue
        b = _ensure_bucket(buckets, pa_norm, c_row.substancia or c_row.produto)
        if c_row.produto_norm:
            b["aliases"].add(c_row.produto_norm)
        b["flags"] |= FLAG_TEM_PRECO_CMED
        b["cmed"].append(
            [
                c_row.produto,
                c_row.apresentacao,
                c_row.laboratorio,
                c_row.numero_registro,
                c_row.pf_0_cents,
                c_row.pmc_by_icms_cents,
                c_row.pmvg_0_cents,
                1 if c_row.cap else 0,
                1 if c_row.confaz_87 else 0,
                c_row.tarja,
            ]
        )
        if sqlite_conn is not None:
            cmed_batch.append(c_row)
            if len(cmed_batch) >= 5000:
                with sqlite_conn:
                    _insert_cmed_sqlite(sqlite_conn, cmed_batch)
                cmed_batch.clear()

    if sqlite_conn is not None and cmed_batch:
        with sqlite_conn:
            _insert_cmed_sqlite(sqlite_conn, cmed_batch)
        cmed_batch.clear()

    if sqlite_conn is not None and rename_items:
        with sqlite_conn:
            _insert_rename_sqlite(sqlite_conn, rename_items)

    if sqlite_conn is not None and controlados_catalog.rows:
        with sqlite_conn:
            insert_controlados_sqlite(sqlite_conn, controlados_catalog)

    # Enriquecer flags com RENAME, Farmácia Popular e listas regulatórias (controlados/GLP-1/ATB)
    for pa_norm, r_list in rename_by_pa.items():
        b = _ensure_bucket(buckets, pa_norm, r_list[0].dcb)
        for ri in r_list:
            b["flags"] |= _rename_flag(ri.componente)
            b["rename"].append([ri.componente, ri.apresentacao, ri.anexo])

    for pa_norm, p_list in pfpb_map.items():
        b = _ensure_bucket(buckets, pa_norm, pa_norm.title())
        b["flags"] |= FLAG_FARMACIA_POPULAR
        b["pfpb"].extend(p_list)

    for pa_norm, b in buckets.items():
        ctrl_info = classify_dcb(pa_norm, controlados_catalog)
        b["flags"] |= ctrl_info.flags_bitmask

    # Montar índice global + 27 shards alfabéticos
    index_entries: list[list[Any]] = []
    shards_data: dict[str, dict[str, Any]] = {k: {} for k in SHARD_KEYS}

    for pa_norm in sorted(buckets.keys()):
        b = buckets[pa_norm]
        s_key = shard_key_for(pa_norm)
        aliases_sorted = sorted(a for a in b["aliases"] if a != pa_norm)[:12]
        index_entries.append([pa_norm, b["p"], aliases_sorted, s_key, b["flags"]])
        shards_data[s_key][pa_norm] = {
            "p": b["p"],
            "f": b["flags"],
            "a": b["anvisa"],
            "c": b["cmed"],
            "r": b["rename"],
            "fp": b["pfpb"],
        }

    index_path = meds_dir / "meds-index.json.gz"
    index_sha, index_bytes = write_gzip_json(
        index_path,
        {
            "schema_version": SCHEMA_VERSION,
            "snapshot_tag": snapshot_tag,
            "items": index_entries,
        },
    )

    shards_manifest: dict[str, dict[str, Any]] = {}
    for s_key in SHARD_KEYS:
        filename = f"meds-{s_key}.json.gz"
        shard_path = meds_dir / filename
        sha, size = write_gzip_json(
            shard_path,
            {
                "schema_version": SCHEMA_VERSION,
                "snapshot_tag": snapshot_tag,
                "shard": s_key,
                "items": shards_data[s_key],
            },
        )
        shards_manifest[s_key] = {
            "shard": s_key,
            "filename": filename,
            "count": len(shards_data[s_key]),
            "sha256": sha,
            "size_bytes": size,
        }

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset": "meds",
        "snapshot_tag": snapshot_tag,
        "generated_at": generated_at,
        "counts": {
            "anvisa_medicamentos": anvisa_count,
            "cmed_precos": cmed_count,
            "rename_itens": len(rename_items),
            "anvisa_controlados": len(controlados_catalog.rows),
            "principios_ativos": len(index_entries),
        },
        "versao_lista_controlados": controlados_catalog.versao_lista,
        "data_atualizacao_controlados": controlados_catalog.data_atualizacao,
        "controlados_flags_version": CONTROLADOS_FLAGS_VERSION,
        "index": {
            "filename": "meds-index.json.gz",
            "count": len(index_entries),
            "sha256": index_sha,
            "size_bytes": index_bytes,
        },
        "shards": shards_manifest,
    }
    manifest_path = meds_dir / "meds-manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


__all__ = [
    "CONTROLADOS_FLAGS_MASK",
    "CONTROLADOS_FLAGS_VERSION",
    "FLAG_ANTIMICROBIANO",
    "FLAG_CONTROLADO_LISTA_A",
    "FLAG_CONTROLADO_LISTA_B1",
    "FLAG_CONTROLADO_LISTA_B2",
    "FLAG_CONTROLADO_LISTA_C1",
    "FLAG_CONTROLADO_LISTA_C2",
    "FLAG_CONTROLADO_LISTA_C3",
    "FLAG_CONTROLADO_LISTA_C5",
    "FLAG_FARMACIA_POPULAR",
    "FLAG_RENAME_CBAF",
    "FLAG_RENAME_CEAF",
    "FLAG_RENAME_CESAF",
    "FLAG_RETENCAO_GLP1",
    "FLAG_TEM_GENERICO",
    "FLAG_TEM_PRECO_CMED",
    "SHARD_KEYS",
    "build_meds_artifacts",
    "shard_key_for",
]
