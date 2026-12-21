"""Testes do ETL CNES/DataSUS (CSV, ZIP, deduplicação, tipo 40 CEO e shards por UF)."""

from __future__ import annotations

import gzip
import json
import sqlite3
import zipfile
from pathlib import Path

from etl.cnes.build import CATEGORY_CODES, build_cnes_artifacts
from etl.common import init_saude_sqlite_schema, sha256_file

_SAMPLE_CNES_CSV = (
    "CO_CNES;NO_FANTASIA;NO_RAZAO_SOCIAL;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;"
    "NO_MUNICIPIO;NO_BAIRRO;NO_LOGRADOURO;NU_ENDERECO;CO_CEP;NU_TELEFONE;"
    "ST_ATENDIMENTO_SUS;CO_MOTIVO_DESAB;NU_LATITUDE;NU_LONGITUDE\n"
    "1111111;UBS CENTRO;PREF SP;02;SP;355030;SAO PAULO;SE;RUA A;100;01001000;1133334444;"
    "S;;-23,55052;-46,63331\n"
    "1111111;UBS CENTRO DUPLICADA;PREF SP;02;SP;355030;SAO PAULO;SE;RUA A;100;01001000;"
    "1133334444;S;;-23,55052;-46,63331\n"
    "2222222;CEO MUNICIPAL;PREF TERESINA;40;PI;221100;TERESINA;CENTRO;AV B;200;64000000;"
    "8633334444;S;;-5,08921;-42,80160\n"
    "3333333;UPA DESATIVADA;PREF SP;73;SP;355030;SAO PAULO;LAPA;RUA C;10;05000000;"
    "1122223333;S;01;-23,52;-46,70\n"
    "4444444;CLINICA PRIVADA;PARTICULAR;02;SP;355030;SAO PAULO;JARDINS;RUA D;5;01400000;"
    "1199990000;N;;-23,56;-46,66\n"
)


def test_build_cnes_artifacts_zip_and_ceo_type_40(tmp_path: Path) -> None:
    zip_path = tmp_path / "cnes_estabelecimentos_csv.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("tbEstabelecimento.csv", _SAMPLE_CNES_CSV.encode("utf-8"))

    out_dir = tmp_path / "out"
    conn = sqlite3.connect(":memory:")
    init_saude_sqlite_schema(conn)
    manifest = build_cnes_artifacts(
        cnes_input=zip_path,
        output_dir=out_dir,
        snapshot_tag="data-saude-test",
        sqlite_conn=conn,
    )

    assert manifest["total_ufs"] == 27
    assert manifest["total_unidades"] == 2  # dedup + exclui desativada + exclui não-SUS
    assert manifest["ufs"]["SP"]["total_unidades"] == 1
    assert manifest["ufs"]["PI"]["total_unidades"] == 1

    pi_meta = manifest["ufs"]["PI"]
    pi_path = out_dir / "cnes" / pi_meta["filename"]
    assert sha256_file(pi_path) == pi_meta["sha256"]
    pi_shard = json.loads(gzip.decompress(pi_path.read_bytes()).decode("utf-8"))
    row = pi_shard["rows"][0]
    assert row[0] == "2222222"
    assert row[2] == CATEGORY_CODES["ceo"]
    assert row[3] == "40"
    assert pi_shard["municipios"][row[6]] == "TERESINA"
    assert "CEO" in pi_shard["tipos"][row[4]]

    assert conn.execute("SELECT COUNT(*) FROM cnes_estabelecimentos").fetchone()[0] == 2
    assert (
        conn.execute(
            "SELECT categoria FROM cnes_estabelecimentos WHERE co_cnes = '2222222'"
        ).fetchone()[0]
        == "ceo"
    )
    conn.close()


def test_cnes_noronha_and_missing_sus_col(tmp_path: Path) -> None:
    from etl.cnes.parse import parse_cnes_input

    csv_path = tmp_path / "cnes_noronha.csv"
    csv_path.write_text(
        "CO_CNES;NO_FANTASIA;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;NO_MUNICIPIO;"
        "NU_LATITUDE;NU_LONGITUDE\n"
        "9000001;USF NORONHA;02;PE;260545;FERNANDO DE NORONHA;-3.8400;-32.4300\n"
        "9000002;FARMACIA PRIVADA;43;PE;260545;FERNANDO DE NORONHA;-3.8500;-32.4200\n",
        encoding="utf-8",
    )
    rows = list(parse_cnes_input(csv_path, sus_only=True))
    assert len(rows) == 1
    assert rows[0].co_cnes == "9000001"
    assert rows[0].longitude == -32.43
