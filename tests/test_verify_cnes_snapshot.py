"""Testes unitários de scripts/verify_cnes_snapshot.py (WBS 10.4)."""

from __future__ import annotations

import gzip
import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from scripts.verify_cnes_snapshot import EXPECTED_UFS, main, verify_cnes_snapshot


def _write_fake_cnes_snapshot(
    cnes_dir: Path,
    *,
    municipios_sp: list[str] | None = None,
    has_habilitacoes: bool = True,
    habilitacoes_counts: dict[str, int] | None = None,
    corrupt_uf: str | None = None,
    omit_uf: str | None = None,
) -> Path:
    cnes_dir.mkdir(parents=True, exist_ok=True)
    ufs_meta: dict[str, dict[str, Any]] = {}
    total = 0
    for uf in sorted(EXPECTED_UFS):
        if uf == omit_uf:
            continue
        muns = municipios_sp if uf == "SP" and municipios_sp is not None else [f"Cidade {uf}"]
        rows = [
            [
                f"10000{i}",
                f"UBS {uf} {i}",
                1,
                "02",
                0,
                "355030",
                0,
                0,
                "RUA A, 1",
                "01001000",
                "",
                -23.5,
                -46.6,
                0,
            ]
            for i in range(2)
        ]
        payload = {
            "schema_version": 2,
            "snapshot_tag": "data-saude-2027-01",
            "uf": uf,
            "has_habilitacoes": has_habilitacoes,
            "municipios": muns,
            "bairros": ["CENTRO"],
            "tipos": ["UBS"],
            "rows": rows,
        }
        raw = gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        filename = f"cnes-{uf}.json.gz"
        shard_path = cnes_dir / filename
        shard_path.write_bytes(raw)
        sha = hashlib.sha256(raw).hexdigest()
        if uf == corrupt_uf:
            sha = "0" * 64
        ufs_meta[uf] = {
            "uf": uf,
            "filename": filename,
            "total_unidades": len(rows),
            "sha256": sha,
            "size_bytes": len(raw),
        }
        total += len(rows)

    manifest = {
        "schema_version": 2,
        "dataset": "cnes",
        "snapshot_tag": "data-saude-2027-01",
        "total_unidades": total,
        "total_ufs": len(ufs_meta),
        "has_habilitacoes": has_habilitacoes,
        "habilitacoes_counts": (
            habilitacoes_counts
            if habilitacoes_counts is not None
            else {"cacon_unacon": 310, "cer": 320, "hemocentro": 630, "crie": 52}
        ),
        "ufs": ufs_meta,
    }
    (cnes_dir / "cnes-manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return cnes_dir


def test_verify_cnes_snapshot_ok(tmp_path: Path) -> None:
    cnes_dir = _write_fake_cnes_snapshot(tmp_path / "cnes")
    report = verify_cnes_snapshot(
        cnes_dir,
        min_rows=50,
        require_habilitacoes=True,
        min_cacon_unacon=200,
        min_cer=200,
    )
    assert report["total_ufs"] == 27
    assert report["total_unidades"] == 54
    assert report["municipio_pct"] == 100.0
    assert report["has_habilitacoes"] is True
    assert (
        main(
            [
                "--cnes-dir",
                str(cnes_dir),
                "--min-rows",
                "50",
                "--require-habilitacoes",
                "--min-cacon-unacon",
                "200",
                "--min-cer",
                "200",
            ]
        )
        == 0
    )


def test_verify_cnes_snapshot_detects_empty_municipios_and_sha_mismatch(tmp_path: Path) -> None:
    bad_mun = _write_fake_cnes_snapshot(tmp_path / "bad_mun", municipios_sp=[""])
    with pytest.raises(ValueError, match=r"SP: lista 'municipios' vazia"):
        verify_cnes_snapshot(bad_mun, min_rows=10)

    bad_sha = _write_fake_cnes_snapshot(tmp_path / "bad_sha", corrupt_uf="AC")
    with pytest.raises(ValueError, match="AC: SHA-256 divergente"):
        verify_cnes_snapshot(bad_sha, min_rows=10)


def test_verify_cnes_snapshot_detects_missing_uf_and_low_hab_and_symlink(tmp_path: Path) -> None:
    missing = _write_fake_cnes_snapshot(tmp_path / "missing", omit_uf="TO")
    with pytest.raises(ValueError, match=r"UFs ausentes.*TO"):
        verify_cnes_snapshot(missing, min_rows=10)

    low_hab = _write_fake_cnes_snapshot(
        tmp_path / "low_hab",
        has_habilitacoes=False,
        habilitacoes_counts={"cacon_unacon": 10, "cer": 0, "hemocentro": 600, "crie": 0},
    )
    with pytest.raises(
        ValueError,
        match=r"(?s)has_habilitacoes=true.*cacon_unacon=10 < mínimo 200.*cer=0 < mínimo 200",
    ):
        verify_cnes_snapshot(
            low_hab,
            min_rows=10,
            require_habilitacoes=True,
            min_cacon_unacon=200,
            min_cer=200,
        )

    sym_dir = _write_fake_cnes_snapshot(tmp_path / "sym")
    target = sym_dir / "cnes-AC.json.gz"
    real_copy = tmp_path / "real-AC.json.gz"
    real_copy.write_bytes(target.read_bytes())
    target.unlink()
    target.symlink_to(real_copy)
    with pytest.raises(ValueError, match="symlink rejeitado"):
        verify_cnes_snapshot(sym_dir, min_rows=10)
    assert main(["--cnes-dir", str(sym_dir), "--min-rows", "10"]) == 1


def test_verify_cnes_snapshot_rejects_oversized_gzip_and_manifest(tmp_path: Path) -> None:
    snap = _write_fake_cnes_snapshot(tmp_path / "bomb")
    with pytest.raises(ValueError, match="excedeu o limite de 128 bytes descomprimidos"):
        verify_cnes_snapshot(snap, min_rows=10, max_decompressed_bytes=128)
    with pytest.raises(ValueError, match="Manifesto CNES inválido ou ilegível"):
        verify_cnes_snapshot(snap, min_rows=10, max_manifest_bytes=64)


def test_verify_cnes_snapshot_rejects_bad_manifest_counts_and_sizes(tmp_path: Path) -> None:
    snap = _write_fake_cnes_snapshot(tmp_path / "meta")
    manifest_path = snap / "cnes-manifest.json"
    base = json.loads(manifest_path.read_text(encoding="utf-8"))

    bad_size = json.loads(json.dumps(base))
    bad_size["ufs"]["AC"]["size_bytes"] = 999999
    manifest_path.write_text(json.dumps(bad_size), encoding="utf-8")
    with pytest.raises(ValueError, match="AC: size_bytes divergente"):
        verify_cnes_snapshot(snap, min_rows=10)

    missing_size = json.loads(json.dumps(base))
    del missing_size["ufs"]["AC"]["size_bytes"]
    manifest_path.write_text(json.dumps(missing_size), encoding="utf-8")
    with pytest.raises(ValueError, match="AC: size_bytes ausente ou inválido"):
        verify_cnes_snapshot(snap, min_rows=10)

    bool_total = json.loads(json.dumps(base))
    bool_total["ufs"]["AC"]["total_unidades"] = True
    bool_total["total_unidades"] = False
    manifest_path.write_text(json.dumps(bool_total), encoding="utf-8")
    with pytest.raises(
        ValueError,
        match=r"(?s)AC: total_unidades ausente ou inválido.*total_unidades ausente ou inválido",
    ):
        verify_cnes_snapshot(snap, min_rows=10)

    bad_hab = json.loads(json.dumps(base))
    bad_hab["habilitacoes_counts"] = {
        "cacon_unacon": True,
        "cer": -1,
        "hemocentro": "10",
        "crie": 1.5,
    }
    manifest_path.write_text(json.dumps(bad_hab), encoding="utf-8")
    with pytest.raises(
        ValueError,
        match=(
            r"(?s)habilitacoes_counts\.cacon_unacon inválido"
            r".*habilitacoes_counts\.cer inválido"
            r".*habilitacoes_counts\.hemocentro inválido"
            r".*habilitacoes_counts\.crie inválido"
        ),
    ):
        verify_cnes_snapshot(snap, min_rows=10)

    non_dict_hab = json.loads(json.dumps(base))
    non_dict_hab["habilitacoes_counts"] = []
    manifest_path.write_text(json.dumps(non_dict_hab), encoding="utf-8")
    with pytest.raises(ValueError, match="habilitacoes_counts inválido"):
        verify_cnes_snapshot(snap, min_rows=10)


def test_verify_cnes_snapshot_handles_bad_mun_idx_non_string_and_empty_shard(
    tmp_path: Path,
) -> None:
    snap = _write_fake_cnes_snapshot(tmp_path / "shards")
    manifest_path = snap / "cnes-manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    def _rewrite_uf(uf: str, mutator: Any) -> None:
        shard_path = snap / f"cnes-{uf}.json.gz"
        payload = json.loads(gzip.decompress(shard_path.read_bytes()).decode("utf-8"))
        mutator(payload)
        raw = gzip.compress(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        shard_path.write_bytes(raw)
        manifest["ufs"][uf]["sha256"] = hashlib.sha256(raw).hexdigest()
        manifest["ufs"][uf]["size_bytes"] = len(raw)
        manifest["ufs"][uf]["total_unidades"] = len(payload["rows"])
        manifest["total_unidades"] = sum(m["total_unidades"] for m in manifest["ufs"].values())
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    _rewrite_uf("AC", lambda p: p["rows"][0].__setitem__(6, True))
    with pytest.raises(ValueError, match=r"AC: cobertura de municípios 50\.00%"):
        verify_cnes_snapshot(snap, min_rows=10)

    _rewrite_uf("AC", lambda p: p["rows"][0].__setitem__(6, 99))
    with pytest.raises(ValueError, match=r"AC: cobertura de municípios 50\.00%"):
        verify_cnes_snapshot(snap, min_rows=10)

    _rewrite_uf(
        "AC",
        lambda p: (p["rows"][0].__setitem__(6, 0), p.__setitem__("municipios", [123])),
    )
    with pytest.raises(ValueError, match="AC: lista 'municipios' vazia"):
        verify_cnes_snapshot(snap, min_rows=10)

    _rewrite_uf("AC", lambda p: (p.__setitem__("municipios", []), p.__setitem__("rows", [])))
    report = verify_cnes_snapshot(snap, min_rows=10)
    assert report["ufs"]["AC"]["rows"] == 0
    assert report["ufs"]["AC"]["municipio_pct"] == 100.0


def test_verify_cnes_snapshot_rejects_invalid_thresholds(tmp_path: Path) -> None:
    snap = _write_fake_cnes_snapshot(tmp_path / "args")
    with pytest.raises(ValueError, match="min_rows"):
        verify_cnes_snapshot(snap, min_rows=-1)
    with pytest.raises(ValueError, match="min_municipio_pct"):
        verify_cnes_snapshot(snap, min_municipio_pct=101.0)
    with pytest.raises(ValueError, match="min_cacon_unacon"):
        verify_cnes_snapshot(snap, min_cacon_unacon=-5)
    with pytest.raises(ValueError, match="min_cer"):
        verify_cnes_snapshot(snap, min_cer=True)
    with pytest.raises(ValueError, match="min_crie"):
        verify_cnes_snapshot(snap, min_crie=-1)
