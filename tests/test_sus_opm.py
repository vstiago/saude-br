"""Testes do motor determinístico consultar_opm_sigtap (Grupo 07 OPM / roteador SUS)."""

from __future__ import annotations

import copy
import gzip
import json
import sqlite3
from pathlib import Path
from typing import Any

import pytest
from etl.common import init_saude_sqlite_schema
from etl.sigtap import SIGTAP_OPM_FILENAME, build_sigtap_opm_artifacts
from pydantic import ValidationError

from saude_br.cnes import CnesUnidadesInput, buscar_unidades_sus_cnes
from saude_br.sus import (
    AVISO_NAO_CLINICO_OPM,
    AVISO_VALORES_SIGTAP_OPM,
    CHECKLIST_DOCUMENTAL_OPM,
    ConsultarOpmSigtapInput,
    consultar_opm_sigtap,
    validate_opm_sigtap_payload,
)


def _sample_payload() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "dataset": "sigtap_opm",
        "snapshot_tag": "test-opm",
        "competencia": "2026-11",
        "subgrupos": [
            "Órteses, Próteses e Materiais Especiais Não Relacionados ao Ato Cirúrgico",
            "Órteses, Próteses e Materiais Especiais Relacionados ao Ato Cirúrgico",
        ],
        "formas_organizacao": [
            "Mobilidade e Cadeira de Rodas",
            "OPM Auditivas",
            "OPM para Ostomia",
            "Próteses Cirúrgicas",
        ],
        "modalidades_vocab": ["AMBULATORIAL", "HOSPITALAR"],
        "rows": [
            [
                "0701010010",
                "CADEIRA DE RODAS MONOBLOCO",
                "0701",
                0,
                "070101",
                0,
                [0],
                59400,
                0,
                0,
                "2026-10",
            ],
            [
                "0701030011",
                "APARELHO AUDITIVO DE AMPLIFICAÇÃO SONORA",
                "0701",
                0,
                "070103",
                1,
                [0],
                123456,
                0,
                0,
                "2026-10",
            ],
            [
                "0701060018",
                "BOLSA DE COLOSTOMIA DUAS PEÇAS",
                "0701",
                0,
                "070106",
                2,
                [0],
                2550,
                0,
                0,
                "2026-11",
            ],
            [
                "0702010015",
                "PRÓTESE ARTICULAR 100% CIRÚRGICA",
                "0702",
                1,
                "070201",
                3,
                [0, 1],
                0,
                250000,
                40000,
                "2026-10",
            ],
            [
                "0702010023",
                "DISPOSITIVO ESTOMAGO_TESTE",
                "0702",
                1,
                "070201",
                3,
                [1],
                0,
                10000,
                2000,
                "2026-10",
            ],
        ],
    }


def test_exact_code_and_folded_substring_search() -> None:
    payload = _sample_payload()

    exact = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="0701010010"), payload=payload)
    assert exact.fonte_dados == "payload_local"
    assert exact.total_encontrados == 1
    assert exact.procedimentos[0].co_procedimento == "0701010010"
    assert exact.procedimentos[0].valor_sa_centavos == 59400
    assert exact.procedimentos[0].valor_sa_brl == "R$ 594,00"
    assert exact.procedimentos[0].valor_sh_brl == "R$ 0,00"
    assert exact.procedimentos[0].valor_sp_brl == "R$ 0,00"
    assert exact.roteiro_acesso.via == "cer_oficina_ortopedica"
    assert exact.filtro_cnes_recomendado == "cer"
    assert exact.aviso_nao_clinico == AVISO_NAO_CLINICO_OPM
    assert exact.aviso_valores_sigtap == AVISO_VALORES_SIGTAP_OPM
    assert exact.checklist_documental == list(CHECKLIST_DOCUMENTAL_OPM)
    assert any("sigtap.datasus.gov.br" in c.url_oficial for c in exact.citacoes)
    assert any("l13146.htm" in c.url_oficial for c in exact.citacoes)

    accent = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="amplificacao"), payload=payload)
    assert accent.total_encontrados == 1
    assert accent.procedimentos[0].valor_sa_brl == "R$ 1.234,56"

    # Consulta apenas com caracteres sem decomposição ASCII não pode retornar o catálogo inteiro.
    empty_fold = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="€€"), payload=payload)
    assert empty_fold.total_encontrados == 0
    assert empty_fold.procedimentos == []


def test_subgrupo_filter_and_routing_ostomizados_vs_cer() -> None:
    payload = _sample_payload()

    sub_0702 = consultar_opm_sigtap(
        ConsultarOpmSigtapInput(consulta="07", subgrupo="0702"), payload=payload
    )
    assert sub_0702.total_encontrados == 2
    assert [p.co_procedimento for p in sub_0702.procedimentos] == ["0702010015", "0702010023"]

    ost = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="colostomia"), payload=payload)
    assert ost.total_encontrados == 1
    assert ost.procedimentos[0].via_roteamento == "servico_ostomizados"
    assert ost.roteiro_acesso.via == "servico_ostomizados"
    assert ost.roteiro_acesso.filtro_cnes_recomendado == "cer"

    # "ESTOMAGO" não deve ser classificado como ostomia.
    estomago = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="estomago"), payload=payload)
    assert estomago.total_encontrados == 1
    assert estomago.procedimentos[0].via_roteamento == "cer_oficina_ortopedica"

    # Integração direta com filtro `cer` do módulo CNES (WBS 7.1).
    cnes_shard = {
        "uf": "SP",
        "municipios": ["SAO PAULO"],
        "bairros": ["CENTRO"],
        "tipos": ["SERVICO ESPECIALIZADO"],
        "rows": [
            [
                "1234567",
                "CER IV MODELO",
                12,
                "36",
                0,
                "01001000",
                0,
                0,
                "R",
                "01001000",
                "11",
                -23.5,
                -46.6,
                2,
            ],
        ],
    }
    cnes_res = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="SP", habilitacao=ost.filtro_cnes_recomendado),
        shard_data=cnes_shard,
    )
    assert cnes_res.total_encontradas == 1
    assert "cer" in cnes_res.unidades[0].habilitacoes


def test_missing_dataset_and_ostomy_fallback() -> None:
    res = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="bolsa de ostomia"))
    assert res.fonte_dados == "catalogo_nao_baixado"
    assert res.total_encontrados == 0
    assert res.roteiro_acesso.via == "servico_ostomizados"
    assert res.filtro_cnes_recomendado == "cer"


def test_sqlite_escape_like_and_ordering(tmp_path: Path) -> None:
    csv_path = tmp_path / "opm.csv"
    csv_path.write_text(
        "CO_PROCEDIMENTO;NO_PROCEDIMENTO;NO_FORMA_ORGANIZACAO;MODALIDADES;VL_SA;VL_SH;VL_SP;DT_COMPETENCIA\n"
        "0702010023;DISPOSITIVO ESTOMAGO_TESTE;PROTESES;HOSPITALAR;0,00;100,00;20,00;202610\n"
        "0702010015;PROTESE ARTICULAR 100% CIRURGICA;PROTESES;"
        "AMBULATORIAL|HOSPITALAR;0,00;2500,00;400,00;202610\n"
        "0701010010;CADEIRA DE RODAS;MOBILIDADE;AMBULATORIAL;594,00;0,00;0,00;202610\n",
        encoding="utf-8",
    )
    db_path = tmp_path / "saude.sqlite"
    out_dir = tmp_path / "out"
    conn = sqlite3.connect(db_path)
    init_saude_sqlite_schema(conn)
    try:
        build_sigtap_opm_artifacts(
            input_path=csv_path, output_dir=out_dir, snapshot_tag="sq-test", sqlite_conn=conn
        )
    finally:
        conn.close()

    # Literal '%' e '_' não podem agir como curingas SQL.
    pct_res = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="100%"), sqlite_path=db_path)
    assert pct_res.fonte_dados == "sqlite_local"
    assert pct_res.total_encontrados == 1
    assert pct_res.procedimentos[0].co_procedimento == "0702010015"
    assert pct_res.procedimentos[0].valor_sh_brl == "R$ 2.500,00"
    assert pct_res.procedimentos[0].valor_sp_brl == "R$ 400,00"

    under_res = consultar_opm_sigtap(
        ConsultarOpmSigtapInput(consulta="ESTOMAGO_"), sqlite_path=db_path
    )
    assert under_res.total_encontrados == 1
    assert under_res.procedimentos[0].co_procedimento == "0702010023"

    # Round-trip do JSON compactado gerado pelo ETL.
    raw_gz = (out_dir / "sigtap" / SIGTAP_OPM_FILENAME).read_bytes()
    decoded = json.loads(gzip.decompress(raw_gz).decode("utf-8"))
    items, comp = validate_opm_sigtap_payload(decoded)
    assert comp == "2026-10"
    assert len(items) == 3


def test_payload_validation_rejects_bad_data() -> None:
    base = _sample_payload()

    dup = copy.deepcopy(base)
    dup["rows"].append(copy.deepcopy(dup["rows"][0]))
    with pytest.raises(ValueError, match="duplicado"):
        validate_opm_sigtap_payload(dup)

    neg_idx = copy.deepcopy(base)
    neg_idx["rows"][0][3] = -1
    with pytest.raises(ValueError, match="fora da faixa"):
        validate_opm_sigtap_payload(neg_idx)

    neg_cents = copy.deepcopy(base)
    neg_cents["rows"][0][7] = -10
    with pytest.raises(ValueError, match="fora da faixa"):
        validate_opm_sigtap_payload(neg_cents)

    bool_cents = copy.deepcopy(base)
    bool_cents["rows"][0][7] = True
    with pytest.raises(ValueError, match="inteiro estrito"):
        validate_opm_sigtap_payload(bool_cents)

    bad_comp = copy.deepcopy(base)
    bad_comp["competencia"] = "2026-13"
    with pytest.raises(ValueError, match=r"competencia.*inválida"):
        validate_opm_sigtap_payload(bad_comp)

    bad_sv = copy.deepcopy(base)
    bad_sv["schema_version"] = 2
    with pytest.raises(ValueError, match="fora da faixa"):
        validate_opm_sigtap_payload(bad_sv)


def test_zero_pii_and_strict_input_validation() -> None:
    for bad_input in (
        {"consulta": "cadeira", "cpf": "000.000.000-00"},
        {"consulta": "cadeira", "cns": "123456789012345"},
        {"consulta": "cadeira", "nome": "Fulano"},
        {"consulta": "cadeira", "cid": "M54.5"},
        {"consulta": "CPF 123.456.789-00"},
        {"consulta": "1134567890"},
        {"consulta": "07-1234-5678"},
        {"consulta": "11-3456-7890"},
        {"consulta": "CID-10: M54.5"},
        {"consulta": "a"},
        {"consulta": "cadeira\nrodas"},
        {"consulta": "cadeira", "subgrupo": "0703"},
        {"consulta": "cadeira", "limite": True},
        {"consulta": "cadeira", "limite": 10.0},
        {"consulta": "cadeira", "limite": "10"},
        {"consulta": "cadeira", "extra": 1},
    ):
        with pytest.raises((ValidationError, ValueError)):
            ConsultarOpmSigtapInput.model_validate(bad_input)

    # Exceção estrita SIGTAP: exatamente 10 dígitos iniciados por "07" (sem hífen)
    ok = ConsultarOpmSigtapInput.model_validate({"consulta": "0712345678"})
    assert ok.consulta == "0712345678"


def test_review_regressions_citations_regex_mixed_and_dup_modalidade() -> None:
    payload = _sample_payload()
    payload["rows"].append(
        [
            "0701070019",
            "BOLSA COLETORA DE URINA",
            "0701",
            0,
            "070107",
            0,
            [0],
            1000,
            0,
            0,
            "2026-10",
        ]
    )
    payload["rows"].append(
        [
            "0701070027",
            "DISPOSITIVO PARA ESTOMA",
            "0701",
            0,
            "070107",
            0,
            [0],
            1200,
            0,
            0,
            "2026-10",
        ]
    )

    urina = consultar_opm_sigtap(
        ConsultarOpmSigtapInput(consulta="coletora de urina"), payload=payload
    )
    assert urina.procedimentos[0].via_roteamento == "cer_oficina_ortopedica"

    estoma = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="estoma"), payload=payload)
    assert estoma.procedimentos[0].via_roteamento == "servico_ostomizados"
    assert "2208-2211" in estoma.roteiro_acesso.observacao_gratuidade
    assert any("Anexo VI" in c.norma for c in estoma.citacoes)
    assert any("400, de 16/11/2009" in c.norma for c in estoma.citacoes)

    mista = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="0701"), payload=payload)
    assert "fluxos administrativos distintos" in mista.resumo

    dup_mod = copy.deepcopy(_sample_payload())
    dup_mod["rows"][0][6] = [0, 0]
    with pytest.raises(ValueError, match="modalidade duplicado"):
        validate_opm_sigtap_payload(dup_mod)


def test_opm_nota_monitoramento_pl_1936() -> None:
    res = consultar_opm_sigtap(ConsultarOpmSigtapInput(consulta="ostomia"))
    assert "[projeto_de_lei_em_tramitacao]" in res.nota_monitoramento_normativo
    assert "PL nº 1.936/2024" in res.nota_monitoramento_normativo
    assert "não vigente" in res.nota_monitoramento_normativo
