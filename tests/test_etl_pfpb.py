"""Testes do ETL e motor de busca de farmácias credenciadas do Farmácia Popular (PFPB)."""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path

import pytest
from etl.common import init_saude_sqlite_schema, sha256_file
from etl.pfpb import build_pfpb_artifacts, parse_pfpb_input
from pydantic import ValidationError

from saude_br.sus import (
    AVISO_ESTOQUE_RECEITA_PFPB,
    BuscarFarmaciasPfpbInput,
    buscar_farmacias_credenciadas_pfpb,
)


def _write_pfpb_csv(path: Path) -> Path:
    rows = [
        "CNPJ;NOME_FANTASIA;UF;MUNICIPIO;BAIRRO;LOGRADOURO;NUMERO;CEP;DDD;TELEFONE;SITUACAO",
        (
            "11.222.333/0001-44;DROGARIA POPULAR CENTRO;PI;TERESINA;CENTRO;"
            "RUA A;100;64000-000;86;3222-1111;CREDENCIADA"
        ),
        (
            "11.222.333/0001-44;DROGARIA POPULAR DUPLICADA;PI;TERESINA;CENTRO;"
            "RUA A;100;64000-000;86;3222-1111;CREDENCIADA"
        ),
        (
            "22.333.444/0001-55;FARMACIA DESCREDENCIADA;PI;TERESINA;FATIMA;"
            "AV B;20;64001-000;86;3222-2222;DESCREDENCIADA"
        ),
        (
            "33.444.555/0001-66;FARMACIA INATIVA;SP;SAO PAULO;SE;"
            "PRACA C;1;01001-000;11;3333-4444;INATIVA"
        ),
        (
            "44.555.666/0001-77;DROGARIA SAUDE PAULISTA;SP;SAO PAULO;PINHEIROS;"
            "RUA D;45;05422-000;11;3030-9090;ATIVA"
        ),
        "55.666.777/0001-88;UF INVALIDA;XX;CIDADE;CENTRO;RUA E;5;00000-000;00;0000-0000;ATIVA",
    ]
    path.write_text("\n".join(rows) + "\n", encoding="utf-8")
    return path


def test_parse_pfpb_excludes_inactive_and_deduplicates(tmp_path: Path) -> None:
    csv_path = _write_pfpb_csv(tmp_path / "pfpb.csv")
    rows = list(parse_pfpb_input(csv_path))
    assert len(rows) == 2
    assert {r.uf for r in rows} == {"PI", "SP"}
    assert {r.cnpj for r in rows} == {"11222333000144", "44555666000177"}
    pi_row = next(r for r in rows if r.uf == "PI")
    assert pi_row.endereco == "RUA A, 100"
    assert pi_row.telefone == "8632221111"


def test_build_pfpb_artifacts_and_query_shard_and_sqlite(tmp_path: Path) -> None:
    csv_path = _write_pfpb_csv(tmp_path / "pfpb.csv")
    out_dir = tmp_path / "etl_out"
    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(str(db_path))
    init_saude_sqlite_schema(conn)

    manifest = build_pfpb_artifacts(
        pfpb_input=csv_path,
        output_dir=out_dir,
        snapshot_tag="data-saude-test",
        sqlite_conn=conn,
    )
    conn.close()

    assert manifest["total_ufs"] == 27
    assert manifest["total_farmacias"] == 2
    assert manifest["ufs"]["PI"]["total_farmacias"] == 1
    assert manifest["ufs"]["SP"]["total_farmacias"] == 1
    assert manifest["ufs"]["AC"]["total_farmacias"] == 0

    pi_gz = out_dir / "pfpb" / "pfpb-PI.json.gz"
    assert sha256_file(pi_gz) == manifest["ufs"]["PI"]["sha256"]
    pi_shard = json.loads(gzip.decompress(pi_gz.read_bytes()).decode("utf-8"))

    res_shard = buscar_farmacias_credenciadas_pfpb(
        BuscarFarmaciasPfpbInput(uf="pi", municipio="teresina"),
        shard_data=pi_shard,
    )
    assert res_shard.fonte_dados == "shard_local"
    assert res_shard.total_encontradas == 1
    assert res_shard.farmacias[0].nome_fantasia == "DROGARIA POPULAR CENTRO"
    assert res_shard.aviso_estoque_e_receita == AVISO_ESTOQUE_RECEITA_PFPB
    assert "NÃO é ferramenta médica" in res_shard.aviso_legal

    res_sqlite = buscar_farmacias_credenciadas_pfpb(
        BuscarFarmaciasPfpbInput(uf="SP", busca_nome="paulista"),
        sqlite_path=db_path,
    )
    assert res_sqlite.fonte_dados == "sqlite_local"
    assert res_sqlite.total_encontradas == 1
    assert res_sqlite.farmacias[0].cnpj == "44555666000177"

    res_empty = buscar_farmacias_credenciadas_pfpb(BuscarFarmaciasPfpbInput(uf="RJ"))
    assert res_empty.fonte_dados == "catalogo_nao_baixado"
    assert res_empty.total_encontradas == 0
    assert res_empty.aviso_estoque_e_receita == AVISO_ESTOQUE_RECEITA_PFPB


def test_buscar_farmacias_pfpb_rejects_pii_and_bad_uf() -> None:
    with pytest.raises(ValidationError, match="UF inválida"):
        BuscarFarmaciasPfpbInput(uf="ZZ")
    with pytest.raises(ValidationError, match="Zero-PII"):
        BuscarFarmaciasPfpbInput.model_validate({"uf": "SP", "cpf": "123.456.789-01"})


def test_pfpb_edge_cases_xlsx_uf_like_and_build_all(tmp_path: Path) -> None:
    from etl.build_all import build_all_snapshots
    from etl.pfpb.parse import _format_xlsx_cell

    # Float inteiro vindo do XLSX não pode virar ".0".
    assert _format_xlsx_cell(11222333000144.0) == "11222333000144"
    assert _format_xlsx_cell(1234567) == "1234567"
    assert _format_xlsx_cell(None) == ""

    # Nome completo "PARAIBA" não deve ser truncado para "PA".
    bad_uf_csv = tmp_path / "bad_uf.csv"
    bad_uf_csv.write_text(
        "CNPJ;NOME_FANTASIA;UF;MUNICIPIO;SITUACAO\n"
        "12345678901234;FARMACIA PB;PARAIBA;JOAO PESSOA;ATIVA\n"
        "12345678901235;FARMACIA NAO CRED;PI;TERESINA;NAO CREDENCIADA\n",
        encoding="utf-8",
    )
    assert list(parse_pfpb_input(bad_uf_csv)) == []

    # build_all_snapshots com pfpb_file e escape de %/_ no LIKE.
    anvisa = tmp_path / "anvisa.csv"
    anvisa.write_text(
        "NOME_PRODUTO;PRINCIPIO_ATIVO;CATEGORIA_REGULATORIA;NUMERO_REGISTRO_PRODUTO;"
        "SITUACAO_REGISTRO;CLASSE_TERAPEUTICA;EMPRESA_DETENTORA_REGISTRO;DATA_VENCIMENTO_REGISTRO\n"
        "LOSARTANA;LOSARTANA POTASSICA;Generico;111110001;Valido;C9A;EMS;12/2030\n",
        encoding="utf-8",
    )
    cmed = tmp_path / "cmed.csv"
    cmed.write_text(
        "SUBSTANCIA;LABORATORIO;REGISTRO;EAN 1;PRODUTO;APRESENTACAO;CLASSE TERAPEUTICA;"
        "TIPO DE PRODUTO;PF Sem Impostos;PMC 18%;PMVG Sem Impostos;CAP;CONFAZ 87;"
        "RESTRICAO HOSPITALAR;TARJA\n"
        "LOSARTANA POTASSICA;EMS;111110001;7890001;LOSARTANA;50 MG;C9A;Generico;"
        "10,00;16,86;7,85;Nao;Nao;Nao;Vermelha\n",
        encoding="utf-8",
    )
    cnes = tmp_path / "cnes.csv"
    cnes.write_text(
        "CO_CNES;NO_FANTASIA;TP_UNIDADE;SG_UF;CO_MUNICIPIO_GESTOR;NO_MUNICIPIO;NO_BAIRRO;"
        "NO_LOGRADOURO;NU_ENDERECO;CO_CEP;NU_TELEFONE;ST_ATENDIMENTO_SUS;NU_LATITUDE;NU_LONGITUDE\n"
        "9000001;UBS TESTE;02;PI;221100;TERESINA;CENTRO;RUA X;1;64000000;86;S;-5.09;-42.80\n",
        encoding="utf-8",
    )
    pfpb = _write_pfpb_csv(tmp_path / "pfpb.csv")
    out_dir = tmp_path / "out"
    manifest = build_all_snapshots(
        output_dir=out_dir,
        snapshot_tag="data-saude-pfpb",
        anvisa_csv=anvisa,
        cmed_file=cmed,
        cnes_input=cnes,
        pfpb_file=pfpb,
    )
    assert manifest["counts"]["pfpb_farmacias"] == 2
    assert manifest["manifests"]["pfpb"] == "pfpb/pfpb-manifest.json"

    res_wildcard = buscar_farmacias_credenciadas_pfpb(
        BuscarFarmaciasPfpbInput(uf="PI", busca_nome="%"),
        sqlite_path=out_dir / "saude.sqlite",
    )
    assert res_wildcard.total_encontradas == 0
