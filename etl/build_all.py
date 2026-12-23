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

from etl.ans.operadoras import (
    CADOP_ATIVAS_URL,
    CADOP_CANCELADAS_URL,
    IDSS_HISTORICO_URL,
    IGR_URL,
    NIP_TR_URL,
    build_operadoras_ans_artifacts,
    download_and_build_operadoras_ans,
)
from etl.ans.pack import build_rol_ans_artifacts
from etl.cnes.build import build_cnes_artifacts
from etl.cnes.parse import CNES_DEFAULT_URL, CNES_UBS_FALLBACK_URL
from etl.common import SCHEMA_VERSION, download_file, init_saude_sqlite_schema, sha256_file
from etl.meds.anvisa import ANVISA_DEFAULT_URL
from etl.meds.build import build_meds_artifacts
from etl.meds.cmed import CMED_DEFAULT_URL
from etl.pfpb.build import build_pfpb_artifacts


def build_all_snapshots(
    *,
    output_dir: Path,
    snapshot_tag: str,
    anvisa_csv: Path | None = None,
    cmed_file: Path | None = None,
    cnes_input: Path | None = None,
    rename_file: Path | None = None,
    pfpb_file: Path | None = None,
    rol_ans_file: Path | None = None,
    rol_ans_tuss_file: Path | None = None,
    versao_rol: str = "RN 465/2021 (atualizado)",
    include_operadoras_ans: bool = False,
    cadop_ativas_file: Path | None = None,
    cadop_canceladas_file: Path | None = None,
    idss_file: Path | None = None,
    igr_file: Path | None = None,
    nip_file: Path | None = None,
    cadop_ativas_url: str = CADOP_ATIVAS_URL,
    cadop_canceladas_url: str | None = CADOP_CANCELADAS_URL,
    idss_url: str | None = IDSS_HISTORICO_URL,
    igr_url: str | None = IGR_URL,
    nip_url: str | None = NIP_TR_URL,
    anvisa_url: str = ANVISA_DEFAULT_URL,
    cmed_url: str = CMED_DEFAULT_URL,
    cnes_url: str = CNES_DEFAULT_URL,
    cnes_fallback_url: str = CNES_UBS_FALLBACK_URL,
    pfpb_url: str | None = None,
    include_inactive: bool = False,
    min_anvisa_rows: int = 0,
    min_cmed_rows: int = 0,
    min_cnes_rows: int = 0,
) -> dict[str, Any]:
    """Compila SQLite (`saude.sqlite.gz`), `meds/`, `cnes/` e opcionais `pfpb/`/`ans/`."""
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

        resolved_pfpb: Path | None = None
        pfpb_sha256: str | None = None
        pfpb_origin: str | None = None
        clean_pfpb_url = (pfpb_url or "").strip()
        if pfpb_file is not None:
            resolved_pfpb = pfpb_file
            pfpb_sha256 = sha256_file(resolved_pfpb)
            pfpb_origin = str(pfpb_file)
        elif clean_pfpb_url:
            pfpb_ext = (
                ".xlsx" if urlparse(clean_pfpb_url).path.lower().endswith(".xlsx") else ".csv"
            )
            resolved_pfpb = tmp_dir / f"pfpb_credenciadas{pfpb_ext}"
            pfpb_sha256 = download_file(clean_pfpb_url, resolved_pfpb)
            pfpb_origin = clean_pfpb_url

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
            pfpb_manifest: dict[str, Any] | None = None
            pfpb_count = 0
            if resolved_pfpb is not None:
                pfpb_manifest = build_pfpb_artifacts(
                    pfpb_input=resolved_pfpb,
                    output_dir=output_dir,
                    snapshot_tag=snapshot_tag,
                    sqlite_conn=conn,
                )
                pfpb_count = int(pfpb_manifest["total_farmacias"])

            rol_ans_manifest: dict[str, Any] | None = None
            rol_ans_count = 0
            rol_ans_sha256: str | None = None
            if rol_ans_file is not None:
                rol_ans_sha256 = sha256_file(rol_ans_file)
                rol_ans_manifest = build_rol_ans_artifacts(
                    rol_input=rol_ans_file,
                    tuss_input=rol_ans_tuss_file,
                    output_dir=output_dir,
                    snapshot_tag=snapshot_tag,
                    versao_rol=versao_rol,
                    sqlite_conn=conn,
                )
                rol_ans_count = int(rol_ans_manifest["total_procedimentos"])

            operadoras_manifest: dict[str, Any] | None = None
            operadoras_count = 0
            cadop_ativas_sha256: str | None = None
            cadop_ativas_origin: str | None = None
            if cadop_ativas_file is not None:
                cadop_ativas_sha256 = sha256_file(cadop_ativas_file)
                cadop_ativas_origin = str(cadop_ativas_file)
                operadoras_manifest = build_operadoras_ans_artifacts(
                    cadop_ativas_input=cadop_ativas_file,
                    cadop_canceladas_input=cadop_canceladas_file,
                    idss_input=idss_file,
                    igr_input=igr_file,
                    nip_input=nip_file,
                    output_dir=output_dir,
                    snapshot_tag=snapshot_tag,
                    sqlite_conn=conn,
                )
                operadoras_count = int(operadoras_manifest["record_count"])
            elif include_operadoras_ans:
                cadop_ativas_origin = cadop_ativas_url
                operadoras_manifest = download_and_build_operadoras_ans(
                    output_dir=output_dir,
                    snapshot_tag=snapshot_tag,
                    cadop_ativas_url=cadop_ativas_url,
                    cadop_canceladas_url=cadop_canceladas_url,
                    idss_url=idss_url,
                    igr_url=igr_url,
                    nip_url=nip_url,
                    sqlite_conn=conn,
                )
                operadoras_count = int(operadoras_manifest["record_count"])

            anvisa_count = int(meds_manifest["counts"]["anvisa_medicamentos"])
            cmed_count = int(meds_manifest["counts"]["cmed_precos"])
            cnes_count = int(cnes_manifest["total_unidades"])
            controlados_count = int(meds_manifest["counts"].get("anvisa_controlados", 0))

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
                ("total_farmacias_pfpb", str(pfpb_count)),
                ("total_procedimentos_rol_ans", str(rol_ans_count)),
                ("total_operadoras_ans", str(operadoras_count)),
                ("total_anvisa_controlados", str(controlados_count)),
            ]
            if pfpb_origin is not None and pfpb_sha256 is not None:
                meta_rows.extend(
                    [
                        ("pfpb_url", pfpb_origin),
                        ("pfpb_source_sha256", pfpb_sha256),
                    ]
                )
            if rol_ans_file is not None and rol_ans_sha256 is not None:
                meta_rows.extend(
                    [
                        ("rol_ans_source", str(rol_ans_file)),
                        ("rol_ans_source_sha256", rol_ans_sha256),
                        ("versao_rol", versao_rol),
                    ]
                )
            if cadop_ativas_origin is not None:
                meta_rows.append(("cadop_ativas_source", cadop_ativas_origin))
            if cadop_ativas_sha256 is not None:
                meta_rows.append(("cadop_ativas_source_sha256", cadop_ativas_sha256))
            with conn:
                conn.executemany(
                    "INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                    meta_rows,
                )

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

        manifests_map: dict[str, str] = {
            "meds": "meds/meds-manifest.json",
            "cnes": "cnes/cnes-manifest.json",
        }
        sources_map: dict[str, str] = {
            "anvisa": anvisa_origin,
            "cmed": cmed_origin,
            "cnes": cnes_origin,
            "anvisa_sha256": anvisa_sha256,
            "cmed_sha256": cmed_sha256,
            "cnes_sha256": cnes_sha256,
        }
        counts_map: dict[str, int] = {
            "anvisa_medicamentos": anvisa_count,
            "anvisa_controlados": controlados_count,
            "cmed_precos": cmed_count,
            "rename_itens": int(meds_manifest["counts"]["rename_itens"]),
            "principios_ativos": int(meds_manifest["counts"]["principios_ativos"]),
            "cnes_estabelecimentos": cnes_count,
        }
        if pfpb_manifest is not None:
            manifests_map["pfpb"] = "pfpb/pfpb-manifest.json"
            counts_map["pfpb_farmacias"] = pfpb_count
            if pfpb_origin is not None and pfpb_sha256 is not None:
                sources_map["pfpb"] = pfpb_origin
                sources_map["pfpb_sha256"] = pfpb_sha256
        if rol_ans_manifest is not None:
            manifests_map["rol_ans"] = "ans/rol-ans-manifest.json"
            counts_map["rol_ans_procedimentos"] = rol_ans_count
            if rol_ans_file is not None and rol_ans_sha256 is not None:
                sources_map["rol_ans"] = str(rol_ans_file)
                sources_map["rol_ans_sha256"] = rol_ans_sha256
        if operadoras_manifest is not None:
            manifests_map["operadoras_ans"] = "ans/operadoras-ans-manifest.json"
            counts_map["ans_operadoras"] = operadoras_count
            if cadop_ativas_origin is not None:
                sources_map["operadoras_ans"] = cadop_ativas_origin
            if cadop_ativas_sha256 is not None:
                sources_map["operadoras_ans_sha256"] = cadop_ativas_sha256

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
            "counts": counts_map,
            "sources": sources_map,
            "manifests": manifests_map,
        }
        if pfpb_manifest is not None:
            manifest["pfpb"] = pfpb_manifest
        if rol_ans_manifest is not None:
            manifest["rol_ans"] = rol_ans_manifest
        if operadoras_manifest is not None:
            manifest["operadoras_ans"] = operadoras_manifest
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
        description=(
            "Compila snapshots oficiais ANVISA + CMED + RENAME + CNES (+ PFPB/Rol ANS opcionais)."
        ),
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
    parser.add_argument("--pfpb-file", type=Path, default=None)
    parser.add_argument("--rol-ans", type=Path, default=None)
    parser.add_argument("--rol-ans-tuss", type=Path, default=None)
    parser.add_argument("--versao-rol", default="RN 465/2021 (atualizado)")
    parser.add_argument("--include-operadoras-ans", action="store_true")
    parser.add_argument("--cadop-ativas", type=Path, default=None)
    parser.add_argument("--cadop-canceladas", type=Path, default=None)
    parser.add_argument("--idss-file", type=Path, default=None)
    parser.add_argument("--igr-file", type=Path, default=None)
    parser.add_argument("--nip-file", type=Path, default=None)
    parser.add_argument("--anvisa-url", default=ANVISA_DEFAULT_URL)
    parser.add_argument("--cmed-url", default=CMED_DEFAULT_URL)
    parser.add_argument("--cmed-xls-url", default="")
    parser.add_argument("--cnes-url", default=CNES_DEFAULT_URL)
    parser.add_argument("--pfpb-url", default="")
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
        pfpb_file=args.pfpb_file,
        rol_ans_file=args.rol_ans,
        rol_ans_tuss_file=args.rol_ans_tuss,
        versao_rol=args.versao_rol,
        include_operadoras_ans=args.include_operadoras_ans,
        cadop_ativas_file=args.cadop_ativas,
        cadop_canceladas_file=args.cadop_canceladas,
        idss_file=args.idss_file,
        igr_file=args.igr_file,
        nip_file=args.nip_file,
        anvisa_url=args.anvisa_url,
        cmed_url=effective_cmed_url,
        cnes_url=args.cnes_url,
        pfpb_url=args.pfpb_url.strip() or None,
        include_inactive=args.include_inactive,
        min_anvisa_rows=args.min_anvisa_rows,
        min_cmed_rows=args.min_cmed_rows,
        min_cnes_rows=args.min_cnes_rows,
    )
    print(json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
