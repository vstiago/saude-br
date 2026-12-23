"""Testes do motor de Medicamentos (busca unificada, PMC por UF e auditor CMED)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from saude_br.medicamentos import (
    AuditarPrecoCmedInput,
    ConsultarMedicamentoInput,
    auditar_preco_cmed,
    consultar_medicamento_unificado,
    resolve_pmc_for_uf,
    search_meds_index,
)
from saude_br.medicamentos.engine import (
    FLAG_FARMACIA_POPULAR,
    FLAG_RENAME_CBAF,
    FLAG_TEM_GENERICO,
    FLAG_TEM_PRECO_CMED,
)

_INDEX = [
    [
        "LOSARTANA POTASSICA",
        "Losartana potássica",
        ["COZAAR", "ARADOIS"],
        "L",
        FLAG_FARMACIA_POPULAR | FLAG_RENAME_CBAF | FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
    ],
    [
        "DIPIRONA SODICA",
        "Dipirona sódica",
        ["NOVALGINA"],
        "D",
        FLAG_RENAME_CBAF | FLAG_TEM_GENERICO,
    ],
]

_SHARDS = {
    "L": {
        "items": {
            "LOSARTANA POTASSICA": {
                "a": [
                    ["LOSARTANA POTASSICA", "Genérico", "123", "EMS", "C9A", "Válido"],
                    ["COZAAR", "Novo", "456", "MSD", "C9A", "Válido"],
                ],
                "c": [
                    [
                        "LOSARTANA",
                        "50 MG",
                        "EMS",
                        "123",
                        1000,
                        {"17": 1665, "18": 1686, "20": 1728, "22": 1772},
                        785,
                        0,
                        0,
                        "Tarja Vermelha",
                    ]
                ],
                "r": [["CBAF", "50 mg", "Anexo I"]],
            }
        }
    }
}


def test_fuzzy_search_and_alias_lookup() -> None:
    hits = search_meds_index("cozaar", _INDEX)
    assert hits and hits[0][1][0] == "LOSARTANA POTASSICA"
    hits_no_accent = search_meds_index("dipirona sodica", _INDEX)
    assert hits_no_accent[0][1][0] == "DIPIRONA SODICA"


def test_resolve_pmc_for_uf_exact_and_nearest() -> None:
    cents_sp, aliq_sp = resolve_pmc_for_uf({"18": 1686, "22": 1772}, "SP")
    assert cents_sp == 1686 and aliq_sp == "18"
    cents_ma, aliq_ma = resolve_pmc_for_uf({"18": 1686, "22": 1772}, "MA")  # MA 23% -> nearest 22%
    assert cents_ma == 1772 and aliq_ma == "22"


def test_consultar_medicamento_unificado_with_shards() -> None:
    res = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta="losartana", uf="RJ"),
        index_items=_INDEX,
        shard_loader=lambda key: _SHARDS.get(key),
    )
    assert res.total_encontrados == 1
    item = res.resultados[0]
    assert item.farmacia_popular_gratuito is True
    assert item.rename_cbaf is True
    assert item.tem_generico is True
    assert item.pmc_uf_brl == "R$ 17,72"
    assert item.pmc_aliquota_usada == "22%"
    assert item.pmvg_0_brl == "R$ 7,85"
    assert "NÃO é ferramenta médica" in res.aviso_legal


def test_auditar_preco_cmed_overprice_and_within() -> None:
    above = auditar_preco_cmed(
        AuditarPrecoCmedInput(consulta="losartana", preco_cobrado=Decimal("20.00"), uf="SP"),
        index_items=_INDEX,
        shard_loader=lambda key: _SHARDS.get(key),
    )
    assert above.status == "acima_do_teto"
    assert above.teto_cmed_brl == "R$ 16,86"
    assert above.diferenca_brl == "R$ 3,14"
    assert above.percentual_acima == "18.62"

    within = auditar_preco_cmed(
        AuditarPrecoCmedInput(consulta="losartana", preco_cobrado=Decimal("15.00"), uf="SP"),
        index_items=_INDEX,
        shard_loader=lambda key: _SHARDS.get(key),
    )
    assert within.status == "dentro_do_teto"


def test_medicamentos_rejects_pii_and_invalid_uf() -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        ConsultarMedicamentoInput.model_validate({"consulta": "losartana", "cns": "123"})
    with pytest.raises(ValidationError, match="UF inválida"):
        ConsultarMedicamentoInput.model_validate({"consulta": "losartana", "uf": "XX"})


def test_consultar_medicamento_unificado_classificacao_receita() -> None:
    from saude_br.medicamentos.engine import (
        FLAG_ANTIMICROBIANO,
        FLAG_CONTROLADO_LISTA_B1,
        FLAG_RETENCAO_GLP1,
    )

    idx = [
        ["LOSARTANA POTASSICA", "Losartana potássica", [], "L", FLAG_FARMACIA_POPULAR],
        ["SEMAGLUTIDA", "Semaglutida", ["OZEMPIC"], "S", FLAG_RETENCAO_GLP1],
        ["AMOXICILINA + CLAVULANATO DE POTASSIO", "Amoxicilina + clavulanato", [], "A", 0],
        ["SUBSTANCIA CUSTOM B1", "Substância custom B1", [], "S", FLAG_CONTROLADO_LISTA_B1],
        ["COMBO CUSTOM", "Combo custom", [], "C", FLAG_CONTROLADO_LISTA_B1 | FLAG_ANTIMICROBIANO],
    ]

    r_los = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta="losartana", uf="SP"), index_items=idx
    ).resultados[0]
    assert r_los.classificacao_receita.classe_regulatoria == "isento_ou_simples"
    assert r_los.classificacao_receita.retencao_receita is False
    assert r_los.classificacao_receita.rota_validador_receitas == "/validador-receitas/"
    assert "NÃO comprova" in r_los.classificacao_receita.nota_dispensacao

    r_sema = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta="ozempic", uf="SP"), index_items=idx
    ).resultados[0]
    assert r_sema.classificacao_receita.classe_regulatoria == "retencao_glp1"
    assert r_sema.classificacao_receita.validade_dias == 90
    assert r_sema.classificacao_receita.retencao_receita is True
    assert r_sema.classificacao_receita.tipo_receita_wbs52 is None
    assert r_sema.classificacao_receita.versao_lista_regulatoria == "2026-12"

    r_amox = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta="amoxicilina", uf="SP"), index_items=idx
    ).resultados[0]
    assert r_amox.classificacao_receita.classe_regulatoria == "antimicrobiano"
    assert r_amox.classificacao_receita.validade_dias == 10
    assert r_amox.classificacao_receita.tipo_receita_wbs52 == "antimicrobiano"

    r_flag = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta="substancia custom", uf="SP"), index_items=idx
    ).resultados[0]
    assert r_flag.classificacao_receita.classe_regulatoria == "lista_b1"
    assert r_flag.classificacao_receita.tipo_receita_wbs52 == "notificacao_b1_b2_azul"

    r_combo = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta="combo custom", uf="SP"), index_items=idx
    ).resultados[0]
    assert r_combo.classificacao_receita.classe_regulatoria == "lista_b1"
    assert r_combo.classificacao_receita.classes_detectadas == ["lista_b1", "antimicrobiano"]


@pytest.mark.parametrize(
    "bad_flags",
    [-1, -64, True, False, 64.9, "128", [256], {}, None, 32768, 2**32 + 64],
)
def test_flags_strict_validation_rejects_invalid_values(bad_flags: object) -> None:
    from saude_br.medicamentos.controlados import (
        classes_from_flags,
        classificar_receita_medicamento,
    )

    with pytest.raises(ValueError, match="flags"):
        classes_from_flags(bad_flags)
    with pytest.raises(ValueError, match="flags"):
        classificar_receita_medicamento("LOSARTANA POTASSICA", bad_flags)
    with pytest.raises(ValueError, match="flags"):
        consultar_medicamento_unificado(
            ConsultarMedicamentoInput(consulta="losartana", uf="SP"),
            index_items=[["LOSARTANA POTASSICA", "Losartana", [], "L", bad_flags]],
        )
