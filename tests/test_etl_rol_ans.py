"""Testes do ETL e consulta offline do Rol de Procedimentos ANS (TUSS / segmentações / DUT)."""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from etl.ans.pack import build_rol_ans_artifacts
from etl.ans.parse import parse_rol_ans_input
from etl.common import init_saude_sqlite_schema
from pydantic import ValidationError

from saude_br.ans import (
    ConsultarRolAnsInput,
    PrazosCoberturaAnsInput,
    avaliar_prazos_e_cobertura_ans,
    consultar_rol_ans_tuss,
)
from saude_br.core.catalog_store import get_catalog_status


def _write_sample_rol_csv(path: Path) -> None:
    path.write_text(
        "CODIGO TUSS;PROCEDIMENTO;AMB;HCO;HSO;OD;REF;PAC;DUT;GRUPO;SUBGRUPO;VIGENCIA;RN\n"
        "41101014;Ressonância Magnética de Crânio;AMB;HCO;HSO;;REF;;65;SADT;Imagem;01/04/2021;465\n"
        ";Consulta Médica Ambulatorial;AMB;;;OD;REF;;;Consultas;Basicas;01/04/2021;465\n"
        "41101014;Ressonância Magnética de Crânio;AMB;HCO;HSO;;REF;;65;SADT;Imagem;01/04/2021;465\n"
        "31309054;Cirurgia Videolaparoscópica;;HCO;HSO;;REF;;;Cirurgia;Geral;01/01/2022;500\n",
        encoding="utf-8",
    )


def _write_sample_tuss_csv(path: Path) -> None:
    path.write_text(
        "CODIGO DO TERMO;TERMO\n10101012;Consulta Médica Ambulatorial\n",
        encoding="utf-8",
    )


def test_parse_rol_csv_tuss_join_and_dedup(tmp_path: Path) -> None:
    rol_csv = tmp_path / "rol.csv"
    tuss_csv = tmp_path / "tuss.csv"
    _write_sample_rol_csv(rol_csv)
    _write_sample_tuss_csv(tuss_csv)

    rows = list(parse_rol_ans_input(rol_csv, tuss_path=tuss_csv))
    assert len(rows) == 3
    by_tuss = {r.codigo_tuss: r for r in rows}
    assert "41101014" in by_tuss
    assert by_tuss["41101014"].dut == "65"
    assert by_tuss["41101014"].segmentacoes == ("AMB", "HCO", "HSO", "REF")
    assert "10101012" in by_tuss
    assert by_tuss["10101012"].procedimento == "Consulta Médica Ambulatorial"


def test_reject_legacy_xls(tmp_path: Path) -> None:
    for ext in (".xls", ".xlsm"):
        bad_path = tmp_path / f"rol{ext}"
        bad_path.write_bytes(b"fake")
        with pytest.raises(ValueError, match="legado"):
            list(parse_rol_ans_input(bad_path))


def test_parse_rol_xlsx(tmp_path: Path) -> None:
    openpyxl: Any = pytest.importorskip("openpyxl")
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["CODIGO TUSS", "PROCEDIMENTO", "AMB", "HCO", "DUT", "GRUPO"])
    ws.append([41101014, "Tomografia Computadorizada", "SIM", "SIM", "DUT 12", "SADT"])
    xlsx_path = tmp_path / "rol.xlsx"
    wb.save(xlsx_path)

    rows = list(parse_rol_ans_input(xlsx_path))
    assert len(rows) == 1
    assert rows[0].codigo_tuss == "41101014"
    assert rows[0].dut == "12"
    assert rows[0].segmentacoes == ("AMB", "HCO")


def test_pack_rol_ans_gzip_sqlite_and_queries(tmp_path: Path) -> None:
    rol_csv = tmp_path / "rol.csv"
    tuss_csv = tmp_path / "tuss.csv"
    _write_sample_rol_csv(rol_csv)
    _write_sample_tuss_csv(tuss_csv)

    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(str(db_path))
    try:
        init_saude_sqlite_schema(conn)
        manifest = build_rol_ans_artifacts(
            rol_input=rol_csv,
            tuss_input=tuss_csv,
            output_dir=tmp_path,
            snapshot_tag="data-saude-test",
            versao_rol="RN 465/2021 (teste)",
            sqlite_conn=conn,
        )
    finally:
        conn.close()

    assert manifest["total_procedimentos"] == 3
    assert manifest["total_com_dut"] == 1
    gz_path = tmp_path / "ans" / manifest["filename"]
    rol_data = json.loads(gzip.decompress(gz_path.read_bytes()).decode("utf-8"))

    status = get_catalog_status(db_path)
    assert status["counts"]["rol_ans"] == 3

    # Verifica que versao_rol foi persistido automaticamente no SQLite meta
    res_sq_meta = consultar_rol_ans_tuss(
        ConsultarRolAnsInput(consulta="ressonancia"),
        sqlite_path=db_path,
    )
    assert res_sq_meta.versao_rol == "RN 465/2021 (teste)"

    # Escaping seguro de curingas LIKE (% e _)
    res_wild = consultar_rol_ans_tuss(
        ConsultarRolAnsInput(consulta="%_\\"),
        sqlite_path=db_path,
    )
    assert res_wild.total_encontrados == 0

    # Fallback quando tabela rol_ans não existe no SQLite
    empty_db = tmp_path / "empty.sqlite"
    conn_empty = sqlite3.connect(str(empty_db))
    conn_empty.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn_empty.close()
    res_missing_tbl = consultar_rol_ans_tuss(
        ConsultarRolAnsInput(consulta="ressonancia"),
        sqlite_path=empty_db,
    )
    assert res_missing_tbl.fonte_dados == "catalogo_nao_baixado"

    # Busca por nome sem acento (JSON e SQLite)
    res_json = consultar_rol_ans_tuss(
        ConsultarRolAnsInput(consulta="ressonancia", apenas_com_dut=True),
        rol_data=rol_data,
    )
    res_sq = consultar_rol_ans_tuss(
        ConsultarRolAnsInput(consulta="ressonancia", apenas_com_dut=True),
        sqlite_path=db_path,
    )
    assert res_json.total_encontrados == 1
    assert res_sq.total_encontrados == 1
    assert res_json.procedimentos[0].codigo_tuss == "41101014"
    assert res_sq.procedimentos[0].codigo_tuss == "41101014"

    # Filtro por segmentação OD
    res_od = consultar_rol_ans_tuss(
        ConsultarRolAnsInput(consulta="consulta", segmentacao="OD"),
        sqlite_path=db_path,
    )
    assert res_od.total_encontrados == 1
    assert res_od.procedimentos[0].codigo_tuss == "10101012"

    # Integração com avaliar_prazos_e_cobertura_ans (no Rol com DUT)
    audit_in = avaliar_prazos_e_cobertura_ans(
        PrazosCoberturaAnsInput(
            tipo_demanda="negativa_cobertura_rol",
            codigo_tuss_ou_procedimento="41101014",
            segmentacao_plano="OD",
        ),
        sqlite_path=db_path,
    )
    assert audit_in.rol_ans_verificacao is not None
    assert audit_in.rol_ans_verificacao.encontrado_no_rol is True
    assert audit_in.rol_ans_verificacao.possui_dut is True
    assert audit_in.rol_ans_verificacao.compativel_com_segmentacao is False

    # Integração extra-Rol (encaminha para ADI 7.265)
    audit_out = avaliar_prazos_e_cobertura_ans(
        PrazosCoberturaAnsInput(
            tipo_demanda="negativa_fora_do_rol",
            codigo_tuss_ou_procedimento="terapia inexistente",
        ),
        rol_data=rol_data,
    )
    assert audit_out.rol_ans_verificacao is not None
    assert audit_out.rol_ans_verificacao.encontrado_no_rol is False
    assert audit_out.rol_ans_verificacao.encaminhamento_extra_rol is not None
    assert "ADI 7.265" in audit_out.rol_ans_verificacao.encaminhamento_extra_rol


@pytest.mark.parametrize(
    "payload",
    [
        {"consulta": "ressonancia", "cpf": "123.456.789-01"},
        {"consulta": "ressonancia", "numero_carteirinha": "000123456"},
        {"consulta": "123.456.789-01"},
        {"consulta": "CID-10: M54.5"},
    ],
)
def test_rol_ans_rejects_pii(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        ConsultarRolAnsInput.model_validate(payload)
