"""Orquestrador ETL unificado `python -m etl.build_all`: ANVISA + CMED + RENAME + CNES."""

from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.parse import urlparse, urlunparse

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
from etl.cnes.habilitacoes import fetch_cnes_habilitacoes_live
from etl.cnes.parse import CNES_DEFAULT_URL, CNES_UBS_FALLBACK_URL
from etl.common import (
    SCHEMA_VERSION,
    LiveSourceError,
    download_file,
    init_saude_sqlite_schema,
    sha256_file,
)
from etl.conitec.pcdts import build_conitec_pcdts_artifacts, fetch_conitec_pcdts_live
from etl.meds.anvisa import ANVISA_DEFAULT_URL
from etl.meds.build import build_meds_artifacts
from etl.meds.cmed import CMED_DEFAULT_URL
from etl.pfpb.build import build_pfpb_artifacts
from etl.sigtap.opm import build_sigtap_opm_artifacts, fetch_sigtap_opm_live


def _sanitize_log_origin(origin: str | None) -> str:
    """Remove userinfo/query/fragment de URLs e reduz caminhos locais a ``.name`` no log."""
    if not origin:
        return "none"
    parsed = urlparse(origin)
    if parsed.scheme.lower() in {"http", "https", "ftp"}:
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = f"{host}:{parsed.port}" if parsed.port is not None else host
        return urlunparse((parsed.scheme, netloc, parsed.path, "", "", ""))
    return Path(origin).name


def build_all_snapshots(
    *,
    output_dir: Path,
    snapshot_tag: str,
    anvisa_csv: Path | None = None,
    cmed_file: Path | None = None,
    cnes_input: Path | None = None,
    cnes_habilitacoes_input: Path | None = None,
    cnes_habilitacoes_url: str | None = None,
    auto_discover_cnes_habilitacoes: bool = False,
    min_cnes_cacon_unacon: int = 0,
    min_cnes_cer: int = 0,
    min_cnes_crie: int = 0,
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
    sigtap_opm_file: Path | None = None,
    sigtap_opm_url: str | None = None,
    sigtap_opm_competencia: str | None = None,
    auto_discover_sigtap: bool = False,
    conitec_pcdts_file: Path | None = None,
    conitec_pcdts_url: str | None = None,
    conitec_data_atualizacao: str | None = None,
    auto_discover_conitec: bool = False,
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
    """Compila SQLite (`saude.sqlite.gz`), `meds/`, `cnes/` e opcionais.

    Suporta `pfpb/`, `ans/`, `sigtap/` e `conitec/` conforme entradas informadas.
    """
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

        resolved_cnes_hab: Path | None = None
        cnes_hab_sha256: str | None = None
        cnes_hab_origin: str | None = None
        cnes_hab_competencia: str | None = None
        cnes_hab_downloaded = False
        cnes_hab_status = "not_requested"
        clean_cnes_hab_url = (cnes_habilitacoes_url or "").strip()
        if cnes_habilitacoes_input is not None:
            resolved_cnes_hab = cnes_habilitacoes_input
            cnes_hab_sha256 = sha256_file(resolved_cnes_hab)
            cnes_hab_origin = str(cnes_habilitacoes_input)
            cnes_hab_status = "ok_file"
        elif clean_cnes_hab_url:
            if clean_cnes_hab_url.lower().startswith("ftp://"):
                resolved_cnes_hab = tmp_dir / "cnes_habilitacoes.zip"
                cnes_hab_origin, cnes_hab_sha256, cnes_hab_competencia = (
                    fetch_cnes_habilitacoes_live(
                        dest_path=resolved_cnes_hab,
                        ftp_url=clean_cnes_hab_url,
                    )
                )
            else:
                hab_ext = (
                    ".zip" if urlparse(clean_cnes_hab_url).path.lower().endswith(".zip") else ".csv"
                )
                resolved_cnes_hab = tmp_dir / f"cnes_habilitacoes{hab_ext}"
                cnes_hab_sha256 = download_file(clean_cnes_hab_url, resolved_cnes_hab)
                cnes_hab_origin = clean_cnes_hab_url
            cnes_hab_downloaded = True
            cnes_hab_status = "ok_url"
        elif auto_discover_cnes_habilitacoes:
            candidate_hab = tmp_dir / "cnes_habilitacoes_live.zip"
            try:
                cnes_hab_origin, cnes_hab_sha256, cnes_hab_competencia = (
                    fetch_cnes_habilitacoes_live(dest_path=candidate_hab)
                )
                resolved_cnes_hab = candidate_hab
                cnes_hab_downloaded = True
                cnes_hab_status = "ok_auto_discovered"
            except LiveSourceError as exc:
                candidate_hab.unlink(missing_ok=True)
                resolved_cnes_hab = None
                cnes_hab_sha256 = None
                cnes_hab_origin = None
                cnes_hab_competencia = None
                cnes_hab_status = f"skipped: {exc}"
                sys.stderr.write(
                    f"[saude-br-etl] AVISO: auto-descoberta de habilitações CNES indisponível "
                    f"({exc}); camada omitida sem dados sintéticos.\n"
                )

        resolved_sigtap_opm: Path | None = None
        sigtap_opm_sha256: str | None = None
        sigtap_opm_origin: str | None = None
        sigtap_opm_status = "not_requested"
        clean_sigtap_opm_url = (sigtap_opm_url or "").strip()
        if sigtap_opm_file is not None:
            resolved_sigtap_opm = sigtap_opm_file
            sigtap_opm_sha256 = sha256_file(resolved_sigtap_opm)
            sigtap_opm_origin = str(sigtap_opm_file)
            sigtap_opm_status = "ok_file"
        elif clean_sigtap_opm_url:
            sigtap_ext = (
                ".csv" if urlparse(clean_sigtap_opm_url).path.lower().endswith(".csv") else ".zip"
            )
            resolved_sigtap_opm = tmp_dir / f"sigtap_opm{sigtap_ext}"
            sigtap_opm_origin, sigtap_opm_sha256, _sigtap_rows = fetch_sigtap_opm_live(
                dest_path=resolved_sigtap_opm,
                sigtap_url=clean_sigtap_opm_url,
                default_competencia=sigtap_opm_competencia,
            )
            sigtap_opm_status = "ok_url"
        elif auto_discover_sigtap:
            candidate_sigtap = tmp_dir / "sigtap_opm_live.zip"
            try:
                sigtap_opm_origin, sigtap_opm_sha256, _sigtap_rows = fetch_sigtap_opm_live(
                    dest_path=candidate_sigtap,
                    default_competencia=sigtap_opm_competencia,
                )
                resolved_sigtap_opm = candidate_sigtap
                sigtap_opm_status = "ok_auto_discovered"
            except LiveSourceError as exc:
                candidate_sigtap.unlink(missing_ok=True)
                resolved_sigtap_opm = None
                sigtap_opm_sha256 = None
                sigtap_opm_origin = None
                sigtap_opm_status = f"skipped: {exc}"
                sys.stderr.write(
                    f"[saude-br-etl] AVISO: auto-descoberta SIGTAP OPM indisponível ({exc}); "
                    "camada omitida sem dados sintéticos.\n"
                )

        resolved_conitec: Path | None = None
        conitec_sha256: str | None = None
        conitec_origin: str | None = None
        conitec_status = "not_requested"
        clean_conitec_url = (conitec_pcdts_url or "").strip()
        if conitec_pcdts_file is not None:
            resolved_conitec = conitec_pcdts_file
            conitec_sha256 = sha256_file(resolved_conitec)
            conitec_origin = str(conitec_pcdts_file)
            conitec_status = "ok_file"
        elif clean_conitec_url:
            resolved_conitec, conitec_origin, conitec_sha256, _conitec_rows = (
                fetch_conitec_pcdts_live(
                    dest_dir=tmp_dir,
                    conitec_url=clean_conitec_url,
                )
            )
            conitec_status = "ok_url"
        elif auto_discover_conitec:
            try:
                resolved_conitec, conitec_origin, conitec_sha256, _conitec_rows = (
                    fetch_conitec_pcdts_live(dest_dir=tmp_dir)
                )
                conitec_status = "ok_auto_discovered"
            except LiveSourceError as exc:
                resolved_conitec = None
                conitec_sha256 = None
                conitec_origin = None
                conitec_status = f"skipped: {exc}"
                sys.stderr.write(
                    f"[saude-br-etl] AVISO: auto-descoberta CONITEC PCDTs indisponível ({exc}); "
                    "camada omitida sem dados sintéticos.\n"
                )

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
                habilitacoes_input=resolved_cnes_hab,
                reference_competencia=cnes_hab_competencia,
                min_cacon_unacon=min_cnes_cacon_unacon if resolved_cnes_hab is not None else 0,
                min_cer=min_cnes_cer if resolved_cnes_hab is not None else 0,
                min_crie=min_cnes_crie if resolved_cnes_hab is not None else 0,
                require_non_empty_habilitacoes=resolved_cnes_hab is not None,
            )
            if resolved_cnes_hab is not None:
                safe_origin = _sanitize_log_origin(cnes_hab_origin)
                sys.stderr.write(
                    f"[saude-br-etl] CNES habilitações concluído: status={cnes_hab_status} "
                    f"origin={safe_origin} competencia={cnes_hab_competencia or 'default'} "
                    f"counts={cnes_manifest.get('habilitacoes_counts')}\n"
                )
            if cnes_hab_downloaded and resolved_cnes_hab is not None:
                resolved_cnes_hab.unlink(missing_ok=True)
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

            sigtap_opm_manifest: dict[str, Any] | None = None
            sigtap_opm_count = 0
            if resolved_sigtap_opm is not None:
                sigtap_opm_manifest = build_sigtap_opm_artifacts(
                    input_path=resolved_sigtap_opm,
                    output_dir=output_dir,
                    snapshot_tag=snapshot_tag,
                    default_competencia=sigtap_opm_competencia,
                    sqlite_conn=conn,
                )
                sigtap_opm_count = int(sigtap_opm_manifest["record_count"])

            conitec_pcdts_manifest: dict[str, Any] | None = None
            conitec_pcdts_count = 0
            if resolved_conitec is not None:
                conitec_pcdts_manifest = build_conitec_pcdts_artifacts(
                    input_path=resolved_conitec,
                    output_dir=output_dir,
                    snapshot_tag=snapshot_tag,
                    data_atualizacao=conitec_data_atualizacao,
                    sqlite_conn=conn,
                )
                conitec_pcdts_count = int(conitec_pcdts_manifest["record_count"])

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
                ("total_sigtap_opm", str(sigtap_opm_count)),
                ("total_conitec_pcdts", str(conitec_pcdts_count)),
            ]
            if cnes_hab_origin is not None and cnes_hab_sha256 is not None:
                meta_rows.extend(
                    [
                        ("cnes_habilitacoes_source", cnes_hab_origin),
                        ("cnes_habilitacoes_source_sha256", cnes_hab_sha256),
                    ]
                )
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
            if sigtap_opm_origin is not None and sigtap_opm_sha256 is not None:
                meta_rows.extend(
                    [
                        ("sigtap_opm_source", sigtap_opm_origin),
                        ("sigtap_opm_source_sha256", sigtap_opm_sha256),
                    ]
                )
            if conitec_origin is not None and conitec_sha256 is not None:
                meta_rows.extend(
                    [
                        ("conitec_pcdts_source", conitec_origin),
                        ("conitec_pcdts_source_sha256", conitec_sha256),
                    ]
                )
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
        if cnes_hab_origin is not None and cnes_hab_sha256 is not None:
            sources_map["cnes_habilitacoes"] = cnes_hab_origin
            sources_map["cnes_habilitacoes_sha256"] = cnes_hab_sha256
        if operadoras_manifest is not None:
            manifests_map["operadoras_ans"] = "ans/operadoras-ans-manifest.json"
            counts_map["ans_operadoras"] = operadoras_count
            if cadop_ativas_origin is not None:
                sources_map["operadoras_ans"] = cadop_ativas_origin
            if cadop_ativas_sha256 is not None:
                sources_map["operadoras_ans_sha256"] = cadop_ativas_sha256
        if sigtap_opm_manifest is not None:
            manifests_map["sigtap_opm"] = "sigtap/opm-sigtap-manifest.json"
            counts_map["sigtap_opm"] = sigtap_opm_count
            if sigtap_opm_origin is not None and sigtap_opm_sha256 is not None:
                sources_map["sigtap_opm"] = sigtap_opm_origin
                sources_map["sigtap_opm_sha256"] = sigtap_opm_sha256
        if conitec_pcdts_manifest is not None:
            manifests_map["conitec_pcdts"] = "conitec/conitec-pcdts-manifest.json"
            counts_map["conitec_pcdts"] = conitec_pcdts_count
            if conitec_origin is not None and conitec_sha256 is not None:
                sources_map["conitec_pcdts"] = conitec_origin
                sources_map["conitec_pcdts_sha256"] = conitec_sha256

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
            "has_cnes_habilitacoes": resolved_cnes_hab is not None,
            "has_sigtap_opm": sigtap_opm_manifest is not None,
            "has_conitec_pcdts": conitec_pcdts_manifest is not None,
            "source_status": {
                "cnes_habilitacoes": cnes_hab_status,
                "cnes_municipios": {
                    "resolvidos": int(cnes_manifest.get("municipios_resolvidos", 0)),
                    "sem_nome": int(cnes_manifest.get("municipios_sem_nome", 0)),
                    "resolvidos_tabela_ibge": int(
                        cnes_manifest.get("municipios_resolvidos_tabela_ibge", 0)
                    ),
                },
                "sigtap_opm": sigtap_opm_status,
                "conitec_pcdts": conitec_status,
            },
        }
        if pfpb_manifest is not None:
            manifest["pfpb"] = pfpb_manifest
        if rol_ans_manifest is not None:
            manifest["rol_ans"] = rol_ans_manifest
        if operadoras_manifest is not None:
            manifest["operadoras_ans"] = operadoras_manifest
        if sigtap_opm_manifest is not None:
            manifest["sigtap_opm"] = sigtap_opm_manifest
        if conitec_pcdts_manifest is not None:
            manifest["conitec_pcdts"] = conitec_pcdts_manifest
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
    parser.add_argument("--cnes-habilitacoes", type=Path, default=None)
    parser.add_argument("--cnes-habilitacoes-url", default="")
    parser.add_argument(
        "--auto-discover-cnes-habilitacoes",
        action="store_true",
        help=(
            "Tenta auto-descoberta oficial de habilitações CNES via FTP passivo "
            "ftp://ftp.datasus.gov.br/cnes/BASE_DE_DADOS_CNES_AAAAMM.ZIP (M, M-1, M-2)."
        ),
    )
    parser.add_argument("--min-cnes-cacon-unacon", type=int, default=0)
    parser.add_argument("--min-cnes-cer", type=int, default=0)
    parser.add_argument("--min-cnes-crie", type=int, default=0)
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
    parser.add_argument(
        "--sigtap-opm-file",
        type=Path,
        default=None,
        help="Arquivo local oficial da Tabela SIGTAP (.zip posicional ou .csv).",
    )
    parser.add_argument(
        "--sigtap-opm-url",
        default="",
        help=(
            "URL oficial da Tabela SIGTAP (https://*.gov.br, http:// restrito a "
            "sigtap/ftp2.datasus.gov.br ou ftp://ftp2.datasus.gov.br/pub/sistemas/tup/downloads/). "
            "Use quando a auto-descoberta estiver indisponível."
        ),
    )
    parser.add_argument("--sigtap-opm-competencia", default=None)
    parser.add_argument(
        "--auto-discover-sigtap",
        action="store_true",
        help=(
            "Tenta auto-descoberta oficial SIGTAP (HTTPS -> HTTP/80 restrito a "
            "sigtap.datasus.gov.br -> FTP passivo ftp2.datasus.gov.br)."
        ),
    )
    parser.add_argument(
        "--conitec-pcdts-file",
        type=Path,
        default=None,
        help="Arquivo local oficial do índice CONITEC PCDTs (.json ou .csv).",
    )
    parser.add_argument(
        "--conitec-pcdts-url",
        default="",
        help=(
            "URL oficial HTTPS (*.gov.br) do índice CONITEC PCDTs (.json ou .csv). "
            "Use quando a auto-descoberta estiver indisponível."
        ),
    )
    parser.add_argument(
        "--conitec-data-atualizacao",
        default=None,
        help="Data ISO YYYY-MM-DD opcional de atualização do catálogo CONITEC.",
    )
    parser.add_argument(
        "--auto-discover-conitec",
        action="store_true",
        help=(
            "Tenta auto-descoberta oficial CONITEC (links JSON/CSV gov.br com fallback "
            "para as tabelas HTML oficiais /pcdt, /ddt, /protocolos-de-uso-pu e "
            "/diretrizes-brasileiras-db)."
        ),
    )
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
        cnes_habilitacoes_input=args.cnes_habilitacoes,
        cnes_habilitacoes_url=args.cnes_habilitacoes_url.strip() or None,
        auto_discover_cnes_habilitacoes=args.auto_discover_cnes_habilitacoes,
        min_cnes_cacon_unacon=args.min_cnes_cacon_unacon,
        min_cnes_cer=args.min_cnes_cer,
        min_cnes_crie=args.min_cnes_crie,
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
        sigtap_opm_file=args.sigtap_opm_file,
        sigtap_opm_url=args.sigtap_opm_url.strip() or None,
        sigtap_opm_competencia=args.sigtap_opm_competencia,
        auto_discover_sigtap=args.auto_discover_sigtap,
        conitec_pcdts_file=args.conitec_pcdts_file,
        conitec_pcdts_url=args.conitec_pcdts_url.strip() or None,
        conitec_data_atualizacao=args.conitec_data_atualizacao,
        auto_discover_conitec=args.auto_discover_conitec,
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
