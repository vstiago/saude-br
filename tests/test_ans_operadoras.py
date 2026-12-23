"""Testes unitários do motor offline de operadoras ANS (CADOP, IDSS e IGR/NIP)."""

from __future__ import annotations

import gzip
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from etl.ans.operadoras import build_operadoras_ans_artifacts
from etl.common import init_saude_sqlite_schema
from pydantic import ValidationError

from saude_br.ans import (
    AVISO_NAO_COMERCIAL_OPERADORAS_ANS,
    ConsultarOperadoraAnsInput,
    consultar_operadora_ans,
)


def _sample_payload() -> dict[str, Any]:
    return {
        "schema_version": 2,
        "snapshot_tag": "test-2026-12",
        "ano_base_idss": "2024",
        "competencia_igr": "2026-11",
        "modalidades": [
            "Seguradora Especializada em Saúde",
            "Medicina de Grupo",
            "Odontologia de Grupo",
        ],
        "ufs": ["SP", "RJ", "MG"],
        "municipios": ["São Paulo", "Rio de Janeiro", "Belo Horizonte"],
        "rows": [
            [
                "000582",
                "PORTO SEGURO - SEGURO SAÚDE S/A",
                "Porto Saúde",
                0,
                0,
                0,
                1,
                "0.7891",
                "2024",
                "76.93",
                "88.50",
                "2026-11",
                "2000-01-15",
                None,
            ],
            [
                "005711",
                "BRADESCO SAÚDE S.A.",
                "Bradesco Saúde",
                0,
                1,
                1,
                1,
                "0.8123",
                "2024",
                "86.97",
                "91.00",
                "2026-11",
                "1999-12-01",
                None,
            ],
            [
                "300730",
                "SAÚDE VIDA ASSISTÊNCIA LTDA.",
                "União Médica",
                1,
                0,
                0,
                1,
                "0.6100",
                "2024",
                "12.50",
                "79.25",
                "2026-11",
                "2008-03-10",
                None,
            ],
            [
                "410942",
                "PORTO SEGURO ANTIGO S/C LTDA",
                "Porto Seguro Antigo",
                1,
                0,
                0,
                0,
                None,
                None,
                None,
                None,
                None,
                "2000-03-23",
                "2003-12-19",
            ],
            [
                "420001",
                "OPERADORA NUMERICA 000582 LTDA",
                "Vida 000582",
                1,
                2,
                2,
                1,
                "0.7000",
                "2024",
                "20.00",
                "80.00",
                "2026-11",
                "2012-07-01",
                None,
            ],
        ],
    }


@pytest.mark.parametrize(
    "bad_data",
    [
        {"consulta": "a"},
        {"consulta": "x" * 121},
        {"consulta": "amil\n"},
        {"consulta": "am\x00il"},
        {"consulta": "amil\x7f"},
        {"consulta": 123456},
        {"consulta": True},
        {"consulta": "porto", "uf": "sp"},
        {"consulta": "porto", "uf": " SP"},
        {"consulta": "porto", "uf": "XX"},
        {"consulta": "porto", "situacao": "ativa "},
        {"consulta": "porto", "situacao": "inativa"},
        {"consulta": "porto", "limite": 0},
        {"consulta": "porto", "limite": 51},
        {"consulta": "porto", "limite": True},
        {"consulta": "porto", "limite": "10"},
        {"consulta": "porto", "limite": 10.0},
        {"consulta": "porto", "extra_field": "nope"},
        {"consulta": "porto", "cpf": "123.456.789-01"},
        {"consulta": "porto", "data_nascimento": "1990-01-01"},
        {"consulta": "paciente 123.456.789-01"},
        {"consulta": "CID-10: E11.9"},
    ],
)
def test_input_validation_strict(bad_data: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ConsultarOperadoraAnsInput.model_validate(bad_data)


def test_exact_registro_ans_ranks_first() -> None:
    res = consultar_operadora_ans(
        ConsultarOperadoraAnsInput(consulta="000582"),
        payload=_sample_payload(),
    )
    assert res.fonte_dados == "catalogo_local"
    assert res.total_encontrado == 2
    assert [r.registro_ans for r in res.resultados] == ["000582", "420001"]
    assert res.resultados[0].nota_idss == "0.7891"
    assert res.resultados[0].igr == "76.93"
    assert res.resultados[0].resolutividade_nip_pct == "88.50"


def test_accent_case_insensitive_and_ranking_order() -> None:
    res = consultar_operadora_ans(
        ConsultarOperadoraAnsInput(consulta="Saúde"),
        payload=_sample_payload(),
    )
    # Ativas antes de cancelada; match em nome_fantasia antes de apenas razao_social;
    # empate desempata por registro_ans crescente.
    assert [r.registro_ans for r in res.resultados] == ["000582", "005711", "300730"]

    res_porto = consultar_operadora_ans(
        ConsultarOperadoraAnsInput(consulta="porto seguro"),
        payload=_sample_payload(),
    )
    # 000582 (ativa, razao_social) antes de 410942 (cancelada, nome_fantasia)
    assert [r.registro_ans for r in res_porto.resultados] == ["000582", "410942"]


def test_filters_uf_situacao_limite_and_metadata() -> None:
    res = consultar_operadora_ans(
        ConsultarOperadoraAnsInput(consulta="porto", uf="SP", situacao="cancelada", limite=1),
        payload=_sample_payload(),
    )
    assert res.total_encontrado == 1
    assert len(res.resultados) == 1
    assert res.resultados[0].registro_ans == "410942"
    assert res.resultados[0].data_cancelamento == "2003-12-19"
    assert res.ano_base_idss == "2024"
    assert res.competencia_igr == "2026-11"
    assert res.aviso_nao_comercial == AVISO_NAO_COMERCIAL_OPERADORAS_ANS
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert len(res.citacoes) == 4
    normas = " | ".join(c.norma for c in res.citacoes)
    assert "Dados Abertos" in normas
    assert "IDSS" in normas
    assert "RN ANS nº 641" in normas
    assert "RN ANS nº 489/2022" in normas
    assert "RN ANS nº 623/2024" in normas
    assert {c.numero for c in res.canais_emergencia} >= {
        "192",
        "193",
        "188",
        "136",
        "0800 701 9656",
    }

    # Zero-PII nos itens retornados
    dumped_keys = set(res.resultados[0].model_dump().keys())
    for forbidden in ("cpf", "cns", "telefone", "email", "endereco", "cnpj", "representante"):
        assert forbidden not in dumped_keys


def test_missing_dataset_returns_structured_status(tmp_path: Path) -> None:
    res_none = consultar_operadora_ans(ConsultarOperadoraAnsInput(consulta="porto"))
    assert res_none.fonte_dados == "catalogo_nao_baixado"
    assert res_none.total_encontrado == 0
    assert res_none.resultados == []
    assert res_none.aviso_nao_comercial == AVISO_NAO_COMERCIAL_OPERADORAS_ANS

    res_missing_file = consultar_operadora_ans(
        ConsultarOperadoraAnsInput(consulta="porto"),
        sqlite_path=tmp_path / "nao_existe.sqlite",
    )
    assert res_missing_file.fonte_dados == "catalogo_nao_baixado"

    empty_db = tmp_path / "empty.sqlite"
    conn = sqlite3.connect(str(empty_db))
    conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.close()
    res_missing_tbl = consultar_operadora_ans(
        ConsultarOperadoraAnsInput(consulta="porto"),
        sqlite_path=empty_db,
    )
    assert res_missing_tbl.fonte_dados == "catalogo_nao_baixado"


def test_sqlite_matches_json_payload_and_escapes_like(tmp_path: Path) -> None:
    ativas = tmp_path / "ativas.csv"
    ativas.write_text(
        "REGISTRO_OPERADORA;RAZAO_SOCIAL;NOME_FANTASIA;MODALIDADE;CIDADE;UF;DATA_REGISTRO_ANS\n"
        '"000582";"PORTO SEGURO - SEGURO SAÚDE S/A";"Porto Saúde";'
        '"Seguradora Especializada em Saúde";"São Paulo";"SP";"2000-01-15"\n'
        '"005711";"BRADESCO SAÚDE S.A.";"Bradesco Saúde";'
        '"Seguradora Especializada em Saúde";"Rio de Janeiro";"RJ";"1999-12-01"\n',
        encoding="utf-8",
    )
    idss = tmp_path / "idss.csv"
    idss.write_text(
        'REGISTRO_OPERADORA;IDSS_2025_2024\n"000582";"0,7891"\n"005711";"0,8123"\n',
        encoding="utf-8",
    )
    igr = tmp_path / "igr.csv"
    igr.write_text(
        "REGISTRO_OPERADORA;COBERTURA;IGR;RESOLUTIVIDADE_NIP_PCT;COMPETENCIA\n"
        '"000582";"Assistência médica";"76,93";"88,50";"2026-11"\n'
        '"005711";"Assistência médica";"86,97";"91,00";"2026-11"\n',
        encoding="utf-8",
    )
    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(str(db_path))
    try:
        init_saude_sqlite_schema(conn)
        manifest = build_operadoras_ans_artifacts(
            cadop_ativas_input=ativas,
            idss_input=idss,
            igr_input=igr,
            output_dir=tmp_path,
            snapshot_tag="test-sq",
            sqlite_conn=conn,
        )
    finally:
        conn.close()

    payload = json.loads(gzip.decompress((tmp_path / "ans" / manifest["filename"]).read_bytes()))
    res_json = consultar_operadora_ans(
        ConsultarOperadoraAnsInput(consulta="saude"),
        payload=payload,
    )
    res_sq = consultar_operadora_ans(
        ConsultarOperadoraAnsInput(consulta="saude"),
        sqlite_path=db_path,
    )
    assert res_sq.fonte_dados == "sqlite_local"
    assert res_sq.resultados == res_json.resultados
    assert res_sq.ano_base_idss == res_json.ano_base_idss == "2024"
    assert res_sq.competencia_igr == res_json.competencia_igr == "2026-11"

    # LIKE wildcard escaping
    res_wild = consultar_operadora_ans(
        ConsultarOperadoraAnsInput(consulta="%_\\"),
        sqlite_path=db_path,
    )
    assert res_wild.total_encontrado == 0


def test_malformed_payload_rejected_strictly() -> None:
    with pytest.raises(ValueError):
        consultar_operadora_ans(ConsultarOperadoraAnsInput(consulta="porto"), payload="bad")

    bad_extra = _sample_payload()
    bad_extra["extra"] = 1
    with pytest.raises(ValueError, match="desconhecida"):
        consultar_operadora_ans(ConsultarOperadoraAnsInput(consulta="porto"), payload=bad_extra)

    bad_idss = _sample_payload()
    bad_idss["rows"][0][7] = "1.5000"
    with pytest.raises(ValueError, match="nota_idss"):
        consultar_operadora_ans(ConsultarOperadoraAnsInput(consulta="porto"), payload=bad_idss)

    bad_nip = _sample_payload()
    bad_nip["rows"][0][10] = "100.01"
    with pytest.raises(ValueError, match="resolutividade_nip_pct"):
        consultar_operadora_ans(ConsultarOperadoraAnsInput(consulta="porto"), payload=bad_nip)

    bad_date = _sample_payload()
    bad_date["rows"][0][12] = "2025-02-29"
    with pytest.raises(ValueError, match="calendário"):
        consultar_operadora_ans(ConsultarOperadoraAnsInput(consulta="porto"), payload=bad_date)
