"""Testes do ETL de medicamentos (ANVISA + CMED + RENAME + PFPB) com fixtures sintéticas."""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path

from etl.common import init_saude_sqlite_schema, sha256_file
from etl.meds.build import (
    FLAG_FARMACIA_POPULAR,
    FLAG_RENAME_CBAF,
    FLAG_RENAME_CEAF,
    FLAG_TEM_GENERICO,
    FLAG_TEM_PRECO_CMED,
    SHARD_KEYS,
    build_meds_artifacts,
    shard_key_for,
)
from etl.meds.cmed import parse_cmed_price_cents


def test_parse_cmed_price_cents_exact() -> None:
    assert parse_cmed_price_cents("12,34") == 1234
    assert parse_cmed_price_cents("1.234,56") == 123456
    assert parse_cmed_price_cents("R$ 99,90") == 9990
    assert parse_cmed_price_cents("10.50") == 1050
    assert parse_cmed_price_cents("-") is None
    assert parse_cmed_price_cents("") is None
    assert parse_cmed_price_cents("0,00") is None


def test_shard_key_for() -> None:
    assert shard_key_for("LOSARTANA POTASSICA") == "L"
    assert shard_key_for("ADALIMUMABE") == "A"
    assert shard_key_for("5-FLUOROURACILA") == "0"
    assert shard_key_for("") == "0"


def test_build_meds_artifacts_cross_join_and_sha256(tmp_path: Path) -> None:
    anvisa_csv = tmp_path / "DADOS_ABERTOS_MEDICAMENTOS.csv"
    anvisa_csv.write_text(
        "NOME_PRODUTO;PRINCIPIO_ATIVO;CATEGORIA_REGULATORIA;NUMERO_REGISTRO_PRODUTO;"
        "SITUACAO_REGISTRO;CLASSE_TERAPEUTICA;EMPRESA_DETENTORA_REGISTRO;DATA_VENCIMENTO_REGISTRO\n"
        "LOSARTANA POTASSICA;LOSARTANA POTÁSSICA;Genérico;1234567890011;Válido;"
        "ANTI-HIPERTENSIVOS;EMS S/A;10/2030\n"
        "COZAAR;LOSARTANA POTÁSSICA;Novo;1000000000012;Válido;"
        "ANTI-HIPERTENSIVOS;MSD;10/2030\n"
        "INATIVO TESTE;SUBSTANCIA INATIVA;Similar;9999999999999;Inativo;"
        "OUTROS;LAB X;01/2020\n",
        encoding="utf-8",
    )

    cmed_csv = tmp_path / "TA_PRECO_MEDICAMENTO.csv"
    cmed_csv.write_text(
        "SUBSTÂNCIA;LABORATÓRIO;REGISTRO;EAN 1;PRODUTO;APRESENTAÇÃO;CLASSE TERAPÊUTICA;"
        "TIPO DE PRODUTO (STATUS DO PRODUTO);PF Sem Impostos;PMC 17%;PMC 18%;PMC 20%;PMC 22%;"
        "PMVG Sem Impostos;CAP;CONFAZ 87;RESTRIÇÃO HOSPITALAR;TARJA\n"
        "LOSARTANA POTÁSSICA;EMS S/A;1234567890011;7891234567890;LOSARTANA POTASSICA;"
        "50 MG COM REV CT BL X 30;C9A;Genérico;10,00;16,65;16,86;17,28;17,72;7,85;Não;Não;Não;"
        "Tarja Vermelha\n"
        "ADALIMUMABE;ABBVIE;5555555550011;7890000000001;HUMIRA;40 MG SOL INJ;L4B;Biológico;"
        "1.000,00;1.665,00;1.686,00;1.728,00;1.772,00;785,00;Sim;Sim;Não;Tarja Vermelha\n",
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    conn = sqlite3.connect(":memory:")
    init_saude_sqlite_schema(conn)
    manifest = build_meds_artifacts(
        anvisa_csv=anvisa_csv,
        cmed_path=cmed_csv,
        output_dir=out_dir,
        snapshot_tag="data-saude-test",
        sqlite_conn=conn,
    )

    assert manifest["counts"]["anvisa_medicamentos"] == 2
    assert manifest["counts"]["cmed_precos"] == 2
    assert len(manifest["shards"]) == len(SHARD_KEYS) == 27

    # Verificar SHA-256 do índice global
    idx_path = out_dir / "meds" / manifest["index"]["filename"]
    assert sha256_file(idx_path) == manifest["index"]["sha256"]
    idx_payload = json.loads(gzip.decompress(idx_path.read_bytes()).decode("utf-8"))
    by_norm = {row[0]: row for row in idx_payload["items"]}

    los = by_norm["LOSARTANA POTASSICA"]
    assert los[3] == "L"
    flags_los = los[4]
    assert flags_los & FLAG_FARMACIA_POPULAR
    assert flags_los & FLAG_RENAME_CBAF
    assert flags_los & FLAG_TEM_GENERICO
    assert flags_los & FLAG_TEM_PRECO_CMED

    ada = by_norm["ADALIMUMABE"]
    assert ada[4] & FLAG_RENAME_CEAF
    assert ada[4] & FLAG_TEM_PRECO_CMED

    # Verificar shard L e preços em centavos inteiros
    shard_l_meta = manifest["shards"]["L"]
    shard_l_path = out_dir / "meds" / shard_l_meta["filename"]
    assert sha256_file(shard_l_path) == shard_l_meta["sha256"]
    shard_l = json.loads(gzip.decompress(shard_l_path.read_bytes()).decode("utf-8"))
    cmed_entry = shard_l["items"]["LOSARTANA POTASSICA"]["c"][0]
    assert cmed_entry[4] == 1000  # PF 0% em centavos
    assert cmed_entry[5]["18"] == 1686  # PMC 18% em centavos
    assert cmed_entry[5]["22"] == 1772  # PMC 22% em centavos
    assert cmed_entry[6] == 785  # PMVG 0% em centavos

    # Verificar contagens no SQLite
    assert conn.execute("SELECT COUNT(*) FROM anvisa_medicamentos").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM cmed_precos").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM rename_itens").fetchone()[0] >= 50
    conn.close()
