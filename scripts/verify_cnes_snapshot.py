"""Verifica integridade de um snapshot CNES (`cnes-manifest.json` + 27 shards `.json.gz`).

Uso:
    uv run python scripts/verify_cnes_snapshot.py --cnes-dir etl_out/cnes
    uv run python scripts/verify_cnes_snapshot.py --cnes-dir etl_out/cnes \\
        --require-habilitacoes --min-cacon-unacon 200 --min-cer 200
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

EXPECTED_UFS: frozenset[str] = frozenset(
    {
        "AC",
        "AL",
        "AM",
        "AP",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MG",
        "MS",
        "MT",
        "PA",
        "PB",
        "PE",
        "PI",
        "PR",
        "RJ",
        "RN",
        "RO",
        "RR",
        "RS",
        "SC",
        "SE",
        "SP",
        "TO",
    }
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65_536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_cnes_snapshot(
    cnes_dir: Path,
    *,
    min_rows: int = 65_000,
    min_municipio_pct: float = 99.5,
    require_habilitacoes: bool = False,
    min_cacon_unacon: int = 0,
    min_cer: int = 0,
    min_crie: int = 0,
) -> dict[str, Any]:
    """Valida manifesto, 27 shards, SHA-256, municípios e habilitações opcionais.

    Lança ``ValueError`` com todas as inconsistências encontradas.
    """
    errors: list[str] = []
    if not cnes_dir.exists() or not cnes_dir.is_dir():
        raise ValueError(f"Diretório CNES inválido: {cnes_dir}")
    if cnes_dir.is_symlink():
        raise ValueError(f"Diretório CNES não pode ser symlink: {cnes_dir}")

    root = cnes_dir.resolve()
    manifest_path = cnes_dir / "cnes-manifest.json"
    if manifest_path.is_symlink():
        raise ValueError(f"Manifesto CNES não pode ser symlink: {manifest_path}")
    if not manifest_path.is_file():
        raise ValueError(f"Manifesto CNES ausente: {manifest_path}")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Manifesto CNES ilegível: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("Manifesto CNES deve ser um objeto JSON.")

    ufs_map = manifest.get("ufs")
    if not isinstance(ufs_map, dict):
        raise ValueError("Manifesto CNES sem campo 'ufs' válido.")

    manifest_ufs = set(ufs_map.keys())
    missing_manifest_ufs = sorted(EXPECTED_UFS - manifest_ufs)
    extra_manifest_ufs = sorted(manifest_ufs - EXPECTED_UFS)
    if missing_manifest_ufs:
        errors.append(f"UFs ausentes no manifesto: {', '.join(missing_manifest_ufs)}")
    if extra_manifest_ufs:
        errors.append(f"UFs inesperadas no manifesto: {', '.join(extra_manifest_ufs)}")

    expected_files = {f"cnes-{uf}.json.gz" for uf in EXPECTED_UFS}
    actual_files: set[str] = set()
    for entry in cnes_dir.iterdir():
        if entry.name.startswith("cnes-") and entry.name.endswith(".json.gz"):
            if entry.is_symlink():
                errors.append(f"Shard symlink rejeitado: {entry.name}")
                continue
            actual_files.add(entry.name)

    missing_files = sorted(expected_files - actual_files)
    extra_files = sorted(actual_files - expected_files)
    if missing_files:
        errors.append(f"Shards ausentes: {', '.join(missing_files)}")
    if extra_files:
        errors.append(f"Shards inesperados: {', '.join(extra_files)}")

    if require_habilitacoes and manifest.get("has_habilitacoes") is not True:
        errors.append("Manifesto CNES não tem has_habilitacoes=true.")

    hab_counts_raw = manifest.get("habilitacoes_counts")
    hab_counts: dict[str, int] = {}
    if isinstance(hab_counts_raw, dict):
        for key, val in hab_counts_raw.items():
            if isinstance(val, int) and not isinstance(val, bool):
                hab_counts[str(key)] = val
    elif require_habilitacoes or min_cacon_unacon > 0 or min_cer > 0 or min_crie > 0:
        errors.append("Manifesto CNES sem habilitacoes_counts válido.")

    for label, minimum in (
        ("cacon_unacon", min_cacon_unacon),
        ("cer", min_cer),
        ("crie", min_crie),
    ):
        if minimum > 0:
            got = hab_counts.get(label, 0)
            if got < minimum:
                errors.append(f"habilitacoes_counts.{label}={got} < mínimo {minimum}.")

    total_rows = 0
    total_municipios_resolvidos = 0
    per_uf_stats: dict[str, dict[str, Any]] = {}

    for uf in sorted(EXPECTED_UFS):
        meta = ufs_map.get(uf)
        if not isinstance(meta, dict):
            continue
        raw_filename = meta.get("filename")
        expected_name = f"cnes-{uf}.json.gz"
        if raw_filename != expected_name:
            errors.append(
                f"{uf}: filename inesperado no manifesto ({raw_filename!r} != {expected_name!r})."
            )
            continue

        shard_path = cnes_dir / expected_name
        if shard_path.is_symlink() or not shard_path.is_file():
            continue
        if shard_path.resolve().parent != root:
            errors.append(f"{uf}: caminho de shard fora do diretório CNES.")
            continue

        actual_size = shard_path.stat().st_size
        expected_size = meta.get("size_bytes")
        if (
            isinstance(expected_size, int)
            and not isinstance(expected_size, bool)
            and actual_size != expected_size
        ):
            errors.append(f"{uf}: size_bytes divergente ({actual_size} != {expected_size}).")

        actual_sha = _sha256_file(shard_path)
        expected_sha = meta.get("sha256")
        if not isinstance(expected_sha, str) or actual_sha != expected_sha.lower():
            errors.append(f"{uf}: SHA-256 divergente ({actual_sha} != {expected_sha!r}).")

        try:
            shard = json.loads(gzip.decompress(shard_path.read_bytes()).decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            errors.append(f"{uf}: shard ilegível ({exc}).")
            continue
        if not isinstance(shard, dict):
            errors.append(f"{uf}: conteúdo do shard não é um objeto JSON.")
            continue

        if shard.get("uf") != uf:
            errors.append(f"{uf}: campo 'uf' divergente ({shard.get('uf')!r}).")

        if require_habilitacoes and shard.get("has_habilitacoes") is not True:
            errors.append(f"{uf}: shard sem has_habilitacoes=true.")

        municipios = shard.get("municipios")
        rows = shard.get("rows")
        if not isinstance(municipios, list) or not isinstance(rows, list):
            errors.append(f"{uf}: 'municipios' ou 'rows' inválidos.")
            continue

        meta_count = meta.get("total_unidades")
        if (
            isinstance(meta_count, int)
            and not isinstance(meta_count, bool)
            and len(rows) != meta_count
        ):
            errors.append(f"{uf}: total_unidades divergente ({len(rows)} != {meta_count}).")

        non_empty_muns = [m for m in municipios if isinstance(m, str) and m.strip()]
        if rows and not non_empty_muns:
            errors.append(f"{uf}: lista 'municipios' vazia apesar de {len(rows)} linhas.")

        uf_resolved = 0
        for row in rows:
            if not isinstance(row, list) or len(row) < 7:
                errors.append(f"{uf}: linha malformada no shard.")
                break
            mun_idx = row[6]
            if (
                isinstance(mun_idx, int)
                and not isinstance(mun_idx, bool)
                and 0 <= mun_idx < len(municipios)
            ):
                mun_name = municipios[mun_idx]
                if isinstance(mun_name, str) and mun_name.strip():
                    uf_resolved += 1

        uf_pct = (uf_resolved / len(rows) * 100.0) if rows else 100.0
        if rows and uf_pct < min_municipio_pct:
            errors.append(
                f"{uf}: cobertura de municípios {uf_pct:.2f}% < mínimo {min_municipio_pct:.2f}% "
                f"({uf_resolved}/{len(rows)})."
            )

        total_rows += len(rows)
        total_municipios_resolvidos += uf_resolved
        per_uf_stats[uf] = {
            "rows": len(rows),
            "municipios_unicos": len(non_empty_muns),
            "municipios_resolvidos": uf_resolved,
            "municipio_pct": round(uf_pct, 4),
            "has_habilitacoes": shard.get("has_habilitacoes"),
        }

    manifest_total = manifest.get("total_unidades")
    if (
        isinstance(manifest_total, int)
        and not isinstance(manifest_total, bool)
        and total_rows != manifest_total
    ):
        errors.append(
            f"total_unidades no manifesto ({manifest_total}) != soma dos shards ({total_rows})."
        )
    if total_rows < min_rows:
        errors.append(f"total_unidades={total_rows} < mínimo {min_rows}.")

    global_pct = (total_municipios_resolvidos / total_rows * 100.0) if total_rows else 0.0
    if total_rows and global_pct < min_municipio_pct:
        errors.append(
            f"Cobertura global de municípios {global_pct:.2f}% < mínimo {min_municipio_pct:.2f}% "
            f"({total_municipios_resolvidos}/{total_rows})."
        )

    if errors:
        raise ValueError("Verificação do snapshot CNES falhou:\n- " + "\n- ".join(errors))

    return {
        "snapshot_tag": manifest.get("snapshot_tag"),
        "total_ufs": len(per_uf_stats),
        "total_unidades": total_rows,
        "municipios_resolvidos": total_municipios_resolvidos,
        "municipio_pct": round(global_pct, 4),
        "has_habilitacoes": manifest.get("has_habilitacoes"),
        "habilitacoes_counts": hab_counts,
        "ufs": per_uf_stats,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cnes-dir", type=Path, required=True)
    parser.add_argument("--min-rows", type=int, default=65_000)
    parser.add_argument("--min-municipio-pct", type=float, default=99.5)
    parser.add_argument("--require-habilitacoes", action="store_true")
    parser.add_argument("--min-cacon-unacon", type=int, default=0)
    parser.add_argument("--min-cer", type=int, default=0)
    parser.add_argument("--min-crie", type=int, default=0)
    args = parser.parse_args(argv)

    try:
        report = verify_cnes_snapshot(
            args.cnes_dir,
            min_rows=args.min_rows,
            min_municipio_pct=args.min_municipio_pct,
            require_habilitacoes=args.require_habilitacoes,
            min_cacon_unacon=args.min_cacon_unacon,
            min_cer=args.min_cer,
            min_crie=args.min_crie,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
