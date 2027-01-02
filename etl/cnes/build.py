"""Compilador CNES/DataSUS para 27 shards estaduais `.json.gz` + manifesto SHA-256 + SQLite."""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from collections.abc import Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from etl.cnes.municipios import IbgeMunicipio
from etl.cnes.parse import (
    HABILITACAO_FLAG_LABELS,
    CnesMunicipioStats,
    CnesRow,
    parse_cnes_habilitacoes_input,
    parse_cnes_input,
)
from etl.common import SCHEMA_VERSION, VALID_UFS, StrTable, write_gzip_json

CATEGORY_CODES: dict[str, int] = {
    "ubs": 1,
    "upa": 2,
    "caps": 3,
    "ceo": 4,
    "farmacia_sus": 5,
    "policlinica": 6,
    "hospital": 7,
    "pronto_socorro": 8,
    "unidade_mista": 9,
    "hemocentro": 10,
    "clinica_especializada": 11,
    "servico_habilitado": 12,
}

CODE_TO_CATEGORY: dict[int, str] = {v: k for k, v in CATEGORY_CODES.items()}

HABILITACAO_FLAGS: dict[str, str] = {
    str(bit): label for bit, label in HABILITACAO_FLAG_LABELS.items()
}

SORTED_UFS: tuple[str, ...] = tuple(sorted(VALID_UFS))

# Falha explícita do ETL quando o nome do município não puder ser resolvido (antes: silencioso).
MAX_MUNICIPIO_SEM_NOME_RATIO = 0.005


def check_municipio_resolution(
    stats: CnesMunicipioStats, *, max_ratio: float = MAX_MUNICIPIO_SEM_NOME_RATIO
) -> None:
    """Exige nome de município em >= 99,5% das linhas e em toda UF com unidades."""
    if stats.total == 0:
        return
    problems: list[str] = []
    ratio = stats.sem_nome / stats.total
    if ratio > max_ratio:
        problems.append(
            f"{stats.sem_nome} de {stats.total} linhas ({ratio:.2%}) sem nome de município "
            f"(limite {max_ratio:.2%})"
        )
    ufs_vazias = sorted(
        uf
        for uf, total in stats.total_por_uf.items()
        if total and stats.sem_nome_por_uf[uf] == total
    )
    if ufs_vazias:
        problems.append(f"UF(s) com 100% das linhas sem município: {', '.join(ufs_vazias)}")
    if problems:
        top = ", ".join(f"{cod} ({n})" for cod, n in stats.codigos_sem_nome.most_common(10))
        raise ValueError(
            "Resolução de município CNES abaixo do mínimo: "
            + "; ".join(problems)
            + f". Códigos IBGE mais frequentes sem nome: {top}. "
            "Atualize src/saude_br/data/ibge_municipios.csv "
            "(scripts/update_ibge_municipios.py) ou verifique o layout do CSV CNES."
        )


def check_habilitacoes_quality(
    habilitacoes_counts: Mapping[str, int],
    *,
    has_habilitacoes_layer: bool,
    min_cacon_unacon: int = 0,
    min_cer: int = 0,
    min_crie: int = 0,
    require_non_empty: bool = False,
) -> None:
    """Valida contagens mínimas quando a camada externa de habilitações foi fornecida."""
    if not has_habilitacoes_layer:
        return
    cacon = int(habilitacoes_counts.get("cacon_unacon", 0))
    cer = int(habilitacoes_counts.get("cer", 0))
    hemocentro = int(habilitacoes_counts.get("hemocentro", 0))
    crie = int(habilitacoes_counts.get("crie", 0))
    problems: list[str] = []
    if require_non_empty and cacon == 0 and cer == 0 and crie == 0:
        problems.append(
            "camada de habilitações presente, mas sem nenhum registro de CACON/UNACON, CER ou CRIE"
        )
    if cacon < min_cacon_unacon:
        problems.append(f"cacon_unacon={cacon} < mínimo {min_cacon_unacon}")
    if cer < min_cer:
        problems.append(f"cer={cer} < mínimo {min_cer}")
    if crie < min_crie:
        problems.append(f"crie={crie} < mínimo {min_crie}")
    if problems:
        summary = (
            f"contagens=(cacon_unacon={cacon}, cer={cer}, hemocentro={hemocentro}, crie={crie})"
        )
        raise ValueError(
            "Guarda de qualidade de habilitações CNES falhou: "
            + "; ".join(problems)
            + f" [{summary}]. Verifique os arquivos rlEstabSipac/rlEstabServClass e os códigos "
            "mapeados."
        )


def _insert_cnes_sqlite(conn: sqlite3.Connection, rows: list[CnesRow]) -> None:
    sql = (
        "INSERT OR REPLACE INTO cnes_estabelecimentos ("
        "co_cnes, nome_fantasia, nome_norm, tp_unidade, categoria, descricao_tipo, "
        "uf, codigo_ibge, municipio, bairro, logradouro, numero, cep_unidade, "
        "telefone_unidade, atende_sus, latitude, longitude, habilitacoes_mask"
        ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    conn.executemany(
        sql,
        [
            (
                r.co_cnes,
                r.nome_fantasia,
                r.nome_norm,
                r.tp_unidade,
                r.categoria,
                r.descricao_tipo,
                r.uf,
                r.codigo_ibge,
                r.municipio,
                r.bairro,
                r.logradouro,
                r.numero,
                r.cep_unidade,
                r.telefone_unidade,
                r.atende_sus,
                r.latitude,
                r.longitude,
                r.habilitacoes_mask,
            )
            for r in rows
        ],
    )


def build_cnes_artifacts(
    *,
    cnes_input: Path,
    output_dir: Path,
    snapshot_tag: str,
    sus_only: bool = True,
    sqlite_conn: sqlite3.Connection | None = None,
    habilitacoes_input: Path | None = None,
    habilitacao_code_map: Mapping[str, int] | None = None,
    servico_class_map: Mapping[tuple[str, str], int] | None = None,
    reference_competencia: str | None = None,
    municipio_lookup: Mapping[str, IbgeMunicipio] | None = None,
    min_cacon_unacon: int = 0,
    min_cer: int = 0,
    min_crie: int = 0,
    require_non_empty_habilitacoes: bool = False,
) -> dict[str, Any]:
    """Compila 27 shards `cnes-{UF}.json.gz`, `cnes-manifest.json` e insere no SQLite."""
    cnes_dir = output_dir / "cnes"
    generated_at = datetime.now(tz=UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")

    has_habilitacoes_layer = habilitacoes_input is not None
    habilitacoes_map: dict[str, int] | None = None
    if has_habilitacoes_layer and habilitacoes_input is not None:
        habilitacoes_map = parse_cnes_habilitacoes_input(
            habilitacoes_input,
            habilitacao_code_map=habilitacao_code_map,
            servico_class_map=servico_class_map,
            reference_competencia=reference_competencia,
        )

    per_uf_rows: dict[str, list[list[Any]]] = {uf: [] for uf in SORTED_UFS}
    per_uf_tables: dict[str, dict[str, StrTable]] = {
        uf: {"m": StrTable(), "b": StrTable(), "t": StrTable()} for uf in SORTED_UFS
    }
    sqlite_batch: list[CnesRow] = []
    total_count = 0
    habilitacoes_counts: dict[str, int] = {label: 0 for label in HABILITACAO_FLAG_LABELS.values()}

    municipio_stats = CnesMunicipioStats()
    for row in parse_cnes_input(
        cnes_input,
        sus_only=sus_only,
        habilitacoes_map=habilitacoes_map,
        municipio_lookup=municipio_lookup,
        municipio_stats=municipio_stats,
    ):
        total_count += 1
        for bit, label in HABILITACAO_FLAG_LABELS.items():
            if row.habilitacoes_mask & bit:
                habilitacoes_counts[label] += 1

        tables = per_uf_tables[row.uf]
        mun_idx = tables["m"].intern(row.municipio)
        bairro_idx = tables["b"].intern(row.bairro)
        tipo_idx = tables["t"].intern(row.descricao_tipo)
        cat_code = CATEGORY_CODES.get(row.categoria, 1)
        endereco = f"{row.logradouro}, {row.numero}".strip(", ") if row.numero else row.logradouro
        per_uf_rows[row.uf].append(
            [
                row.co_cnes,
                row.nome_fantasia,
                cat_code,
                row.tp_unidade,
                tipo_idx,
                row.codigo_ibge,
                mun_idx,
                bairro_idx,
                endereco,
                row.cep_unidade,
                row.telefone_unidade,
                row.latitude,
                row.longitude,
                row.habilitacoes_mask,
            ]
        )
        if sqlite_conn is not None:
            sqlite_batch.append(row)

    if has_habilitacoes_layer and habilitacoes_input is not None:
        mapped_cnes = len(habilitacoes_map) if habilitacoes_map is not None else 0
        comp_label = reference_competencia or "default"
        sys.stderr.write(
            f"[saude-br-etl] CNES habilitações: source={habilitacoes_input.name} "
            f"competencia={comp_label} mapped_cnes={mapped_cnes} "
            f"cacon_unacon={habilitacoes_counts['cacon_unacon']} "
            f"cer={habilitacoes_counts['cer']} "
            f"hemocentro={habilitacoes_counts['hemocentro']} "
            f"crie={habilitacoes_counts['crie']}\n"
        )

    # Antes de qualquer escrita no SQLite/shards: snapshot inválido não deve ser publicado.
    check_municipio_resolution(municipio_stats)
    check_habilitacoes_quality(
        habilitacoes_counts,
        has_habilitacoes_layer=has_habilitacoes_layer,
        min_cacon_unacon=min_cacon_unacon,
        min_cer=min_cer,
        min_crie=min_crie,
        require_non_empty=require_non_empty_habilitacoes,
    )

    if sqlite_conn is not None:
        for start in range(0, len(sqlite_batch), 5000):
            with sqlite_conn:
                _insert_cnes_sqlite(sqlite_conn, sqlite_batch[start : start + 5000])
        sqlite_batch.clear()

    cnes_dir.mkdir(parents=True, exist_ok=True)
    ufs_manifest: dict[str, dict[str, Any]] = {}
    for uf in SORTED_UFS:
        filename = f"cnes-{uf}.json.gz"
        shard_path = cnes_dir / filename
        tables = per_uf_tables[uf]
        payload = {
            "schema_version": SCHEMA_VERSION,
            "snapshot_tag": snapshot_tag,
            "uf": uf,
            "has_habilitacoes": has_habilitacoes_layer,
            "municipios": tables["m"].items,
            "bairros": tables["b"].items,
            "tipos": tables["t"].items,
            "rows": per_uf_rows[uf],
        }
        sha, size = write_gzip_json(shard_path, payload)
        ufs_manifest[uf] = {
            "uf": uf,
            "filename": filename,
            "total_unidades": len(per_uf_rows[uf]),
            "sha256": sha,
            "size_bytes": size,
            "municipios_sem_nome": municipio_stats.sem_nome_por_uf[uf],
        }

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "dataset": "cnes",
        "snapshot_tag": snapshot_tag,
        "generated_at": generated_at,
        "total_unidades": total_count,
        "total_ufs": len(SORTED_UFS),
        "categories": CODE_TO_CATEGORY,
        "has_habilitacoes": has_habilitacoes_layer,
        "habilitacoes_flags": HABILITACAO_FLAGS,
        "habilitacoes_counts": habilitacoes_counts,
        "municipios_resolvidos": municipio_stats.resolvidos,
        "municipios_sem_nome": municipio_stats.sem_nome,
        "municipios_resolvidos_tabela_ibge": municipio_stats.nome_da_tabela_ibge,
        "ufs": ufs_manifest,
    }
    manifest_path = cnes_dir / "cnes-manifest.json"
    manifest_text = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=cnes_dir,
            prefix=f".{manifest_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as fh:
            tmp_path = Path(fh.name)
            fh.write(manifest_text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, manifest_path)
        tmp_path = None
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
    return manifest


__all__ = [
    "CATEGORY_CODES",
    "CODE_TO_CATEGORY",
    "HABILITACAO_FLAGS",
    "MAX_MUNICIPIO_SEM_NOME_RATIO",
    "SORTED_UFS",
    "build_cnes_artifacts",
    "check_habilitacoes_quality",
    "check_municipio_resolution",
]
