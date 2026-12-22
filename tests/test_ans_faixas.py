"""Testes do auditor completo de faixas etárias ANS (RN 563/2022 e CONSU nº 6/1998)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from saude_br.ans import (
    AuditarFaixasEtariasAnsInput,
    ReajustePlanoSaudeInput,
    auditar_faixas_etarias_ans,
    auditar_reajuste_plano_saude,
)

_RN563_REGULAR = [
    Decimal("200.00"),
    Decimal("240.00"),
    Decimal("280.00"),
    Decimal("320.00"),
    Decimal("370.00"),
    Decimal("430.00"),
    Decimal("500.00"),  # 1->7: +150.00%
    Decimal("650.00"),
    Decimal("900.00"),
    Decimal("1200.00"),  # 10/1: 6.00x; 7->10: +140.00% (<= 150.00%)
]

_CONSU6_REGULAR = [
    Decimal("300.00"),
    Decimal("420.00"),
    Decimal("550.00"),
    Decimal("700.00"),
    Decimal("950.00"),
    Decimal("1300.00"),
    Decimal("1800.00"),  # 7/1: 6.00x
]


def test_rn563_regular_table_and_metadata() -> None:
    res = auditar_faixas_etarias_ans(AuditarFaixasEtariasAnsInput(valores_faixas=_RN563_REGULAR))
    assert res.status == "regular"
    assert res.regime == "rn563_10_faixas"
    assert res.razao_ultima_primeira == "6.00"
    assert res.limite_razao_ultima_primeira == "6.00"
    assert res.variacao_1a_7a_pct == "150.00"
    assert res.variacao_7a_10a_pct == "140.00"
    assert res.teto_ultima_faixa_brl == "R$ 1.200,00"
    assert res.excesso_mensal_estimado_brl == "R$ 0,00"
    assert res.excesso_anual_estimado_brl == "R$ 0,00"
    assert res.violacoes_detectadas == []
    assert len(res.tabela_faixas) == 10
    assert res.tabela_faixas[0].indice == 1
    assert res.tabela_faixas[0].rotulo == "0-18"
    assert res.tabela_faixas[0].variacao_anterior_pct is None
    assert res.tabela_faixas[0].razao_sobre_primeira == "1.00"
    assert res.tabela_faixas[0].teto_legal_referencia_brl is None
    assert res.tabela_faixas[0].excesso_mensal_brl is None
    assert res.tabela_faixas[9].indice == 10
    assert res.tabela_faixas[9].rotulo == "59+"
    assert res.tabela_faixas[9].teto_legal_referencia_brl == "R$ 1.200,00"
    assert res.tabela_faixas[9].excesso_mensal_brl == "R$ 0,00"
    assert len(res.passos_praticos) == 3
    normas = " | ".join(c.norma for c in res.citacoes)
    assert "563/2022" in normas
    assert "CONSU nº 6/1998" in normas
    assert "952 e 1.016" in normas
    assert "10.741/2003" in normas
    assert "9.656/1998" in normas
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert res.canais_emergencia
    assert res.versao_parametros == "2026-10"
    assert res.provisional is False


def test_rn563_6x_violation_including_exact_cent_boundary() -> None:
    vals = list(_RN563_REGULAR)
    vals[9] = Decimal("1350.00")  # 6.75x e 7->10 = +170% > +150%
    res = auditar_faixas_etarias_ans(AuditarFaixasEtariasAnsInput(valores_faixas=vals))
    assert res.status == "atencao_ou_indicio_abusividade"
    assert res.razao_ultima_primeira == "6.75"
    assert res.teto_ultima_faixa_brl == "R$ 1.200,00"
    assert res.excesso_mensal_estimado_brl == "R$ 150,00"
    assert res.excesso_anual_estimado_brl == "R$ 1.800,00"
    assert any("art. 3º, I" in v for v in res.violacoes_detectadas)
    assert any("Tema 1.016" in v for v in res.violacoes_detectadas)

    # Edge case exato sem viés de arredondamento: 1200.01 / 200.00 arredonda para 6.00x,
    # mas excede 6x exato (1200.01 > 1200.00).
    edge = list(_RN563_REGULAR)
    edge[9] = Decimal("1200.01")
    res_edge = auditar_faixas_etarias_ans(AuditarFaixasEtariasAnsInput(valores_faixas=edge))
    assert res_edge.status == "atencao_ou_indicio_abusividade"
    assert res_edge.razao_ultima_primeira == "6.00"
    assert res_edge.excesso_mensal_estimado_brl == "R$ 0,01"
    assert res_edge.excesso_anual_estimado_brl == "R$ 0,12"
    assert any("art. 3º, I" in v for v in res_edge.violacoes_detectadas)
    assert any(
        "comparação exata em centavos: R$ 1.200,01 > teto de R$ 1.200,00" in v
        for v in res_edge.violacoes_detectadas
    )


def test_rn563_subcent_geometric_floor_regression() -> None:
    vals = [
        Decimal("300.00"),
        Decimal("330.00"),
        Decimal("360.00"),
        Decimal("390.00"),
        Decimal("425.00"),
        Decimal("460.00"),
        Decimal("500.01"),  # 1->7: 66.67%; v7^2 / v1 = 83336.6667 cents -> floor 83336
        Decimal("600.00"),
        Decimal("710.00"),
        Decimal("833.37"),  # 7->10: arredonda para 66.67%, mas v10*v1 > v7*v7
    ]
    res = auditar_faixas_etarias_ans(AuditarFaixasEtariasAnsInput(valores_faixas=vals))
    assert res.status == "atencao_ou_indicio_abusividade"
    assert res.variacao_1a_7a_pct == "66.67"
    assert res.variacao_7a_10a_pct == "66.67"
    assert res.teto_ultima_faixa_brl == "R$ 833,36"
    assert res.excesso_mensal_estimado_brl == "R$ 0,01"
    assert res.excesso_anual_estimado_brl == "R$ 0,12"
    assert len(res.violacoes_detectadas) == 1
    assert (
        "comparação exata em centavos: R$ 833,37 > teto de R$ 833,36" in res.violacoes_detectadas[0]
    )


def test_rn563_geometric_violation_even_when_ratio_under_6x() -> None:
    vals = [
        Decimal("200.00"),
        Decimal("230.00"),
        Decimal("260.00"),
        Decimal("290.00"),
        Decimal("320.00"),
        Decimal("360.00"),
        Decimal("400.00"),  # 1->7: +100.00%; teto geom = 400^2/200 = 800.00
        Decimal("550.00"),
        Decimal("750.00"),
        Decimal("1000.00"),  # 10/1: 5.00x (<= 6x), mas 7->10: +150.00% (> 100.00%)
    ]
    res = auditar_faixas_etarias_ans(AuditarFaixasEtariasAnsInput(valores_faixas=vals))
    assert res.status == "atencao_ou_indicio_abusividade"
    assert res.razao_ultima_primeira == "5.00"
    assert res.variacao_1a_7a_pct == "100.00"
    assert res.variacao_7a_10a_pct == "150.00"
    assert res.teto_ultima_faixa_brl == "R$ 800,00"
    assert res.excesso_mensal_estimado_brl == "R$ 200,00"
    assert res.excesso_anual_estimado_brl == "R$ 2.400,00"
    assert len(res.violacoes_detectadas) == 1
    assert "Tema 1.016" in res.violacoes_detectadas[0]


def test_consu6_valid_and_6x_violation() -> None:
    ok = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(regime="consu6_7_faixas", valores_faixas=_CONSU6_REGULAR)
    )
    assert ok.status == "regular"
    assert ok.regime == "consu6_7_faixas"
    assert ok.razao_ultima_primeira == "6.00"
    assert ok.variacao_1a_7a_pct is None
    assert ok.variacao_7a_10a_pct is None
    assert len(ok.tabela_faixas) == 7
    assert [f.rotulo for f in ok.tabela_faixas] == [
        "0-17",
        "18-29",
        "30-39",
        "40-49",
        "50-59",
        "60-69",
        "70+",
    ]

    bad_vals = list(_CONSU6_REGULAR)
    bad_vals[6] = Decimal("1950.00")
    bad = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(regime="consu6_7_faixas", valores_faixas=bad_vals)
    )
    assert bad.status == "atencao_ou_indicio_abusividade"
    assert bad.razao_ultima_primeira == "6.50"
    assert bad.teto_ultima_faixa_brl == "R$ 1.800,00"
    assert bad.excesso_mensal_estimado_brl == "R$ 150,00"
    assert bad.excesso_anual_estimado_brl == "R$ 1.800,00"
    assert any("CONSU nº 6/1998" in v for v in bad.violacoes_detectadas)


def test_non_monotonic_table_flagged() -> None:
    vals = list(_RN563_REGULAR)
    vals[4] = Decimal("300.00")  # menor que a 4ª faixa (320.00)
    res = auditar_faixas_etarias_ans(AuditarFaixasEtariasAnsInput(valores_faixas=vals))
    assert res.status == "atencao_ou_indicio_abusividade"
    assert any("Inconsistência na tabela: 5ª faixa" in v for v in res.violacoes_detectadas)


def test_elderly_prohibition_and_pre2004_10_years_rule() -> None:
    # RN 563: 59 anos não viola Estatuto da Pessoa Idosa
    ok59 = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(
            valores_faixas=_RN563_REGULAR,
            idade_beneficiario=59,
            reajuste_por_idade_aplicado=True,
        )
    )
    assert ok59.status == "regular"

    # RN 563: 60 anos viola Estatuto da Pessoa Idosa
    bad60 = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(
            valores_faixas=_RN563_REGULAR,
            idade_beneficiario=60,
            reajuste_por_idade_aplicado=True,
        )
    )
    assert bad60.status == "atencao_ou_indicio_abusividade"
    assert len(bad60.violacoes_detectadas) == 1
    assert "10.741/2003" in bad60.violacoes_detectadas[0]

    # CONSU 6: exatamente 60 anos com >10 anos dispara apenas Estatuto da Pessoa Idosa (>= 60),
    # pois o art. 15, p.u. da Lei 9.656/1998 refere-se literalmente a "mais de 60 anos" (> 60).
    eq60 = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(
            regime="consu6_7_faixas",
            valores_faixas=_CONSU6_REGULAR,
            idade_beneficiario=60,
            reajuste_por_idade_aplicado=True,
            anos_no_plano_pre2004=12,
        )
    )
    assert len(eq60.violacoes_detectadas) == 1
    assert "10.741/2003" in eq60.violacoes_detectadas[0]

    # CONSU 6: mais de 60 anos (61+) com >10 anos adiciona vedação específica do art. 15 p.u.
    bad_consu = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(
            regime="consu6_7_faixas",
            valores_faixas=_CONSU6_REGULAR,
            idade_beneficiario=61,
            reajuste_por_idade_aplicado=True,
            anos_no_plano_pre2004=12,
        )
    )
    assert bad_consu.status == "atencao_ou_indicio_abusividade"
    assert len(bad_consu.violacoes_detectadas) == 2
    assert any("10.741/2003" in v for v in bad_consu.violacoes_detectadas)
    assert any(
        "mais de 60 anos" in v and "9.656/1998, art. 15, parágrafo único" in v
        for v in bad_consu.violacoes_detectadas
    )

    # CONSU 6: exatamente 10 anos não dispara a cláusula >10 anos
    eq10 = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(
            regime="consu6_7_faixas",
            valores_faixas=_CONSU6_REGULAR,
            idade_beneficiario=65,
            reajuste_por_idade_aplicado=True,
            anos_no_plano_pre2004=10,
        )
    )
    assert len(eq10.violacoes_detectadas) == 1
    assert "10.741/2003" in eq10.violacoes_detectadas[0]


def test_faixa_atual_indice_controls_estimated_excess() -> None:
    vals = list(_RN563_REGULAR)
    vals[9] = Decimal("1400.00")

    mid = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(valores_faixas=vals, faixa_atual_indice=5)
    )
    assert mid.excesso_mensal_estimado_brl == "R$ 0,00"
    assert mid.excesso_anual_estimado_brl == "R$ 0,00"
    assert mid.tabela_faixas[9].excesso_mensal_brl == "R$ 200,00"

    last = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(valores_faixas=vals, faixa_atual_indice=10)
    )
    assert last.excesso_mensal_estimado_brl == "R$ 200,00"
    assert last.excesso_anual_estimado_brl == "R$ 2.400,00"


@pytest.mark.parametrize(
    ("regime", "valores", "indice"),
    [
        ("rn563_10_faixas", _RN563_REGULAR[:9], None),
        ("rn563_10_faixas", [*_RN563_REGULAR, Decimal("1300.00")], None),
        ("consu6_7_faixas", _CONSU6_REGULAR[:6], None),
        ("consu6_7_faixas", [*_CONSU6_REGULAR, Decimal("1900.00")], None),
        ("rn563_10_faixas", [Decimal("0"), *_RN563_REGULAR[1:]], None),
        ("rn563_10_faixas", [Decimal("-10.00"), *_RN563_REGULAR[1:]], None),
        ("rn563_10_faixas", [Decimal("0.001"), *_RN563_REGULAR[1:]], None),
        ("rn563_10_faixas", _RN563_REGULAR, 0),
        ("rn563_10_faixas", _RN563_REGULAR, 11),
        ("consu6_7_faixas", _CONSU6_REGULAR, 8),
    ],
)
def test_invalid_inputs_rejected(
    regime: str,
    valores: list[Decimal],
    indice: int | None,
) -> None:
    with pytest.raises(ValidationError):
        AuditarFaixasEtariasAnsInput.model_validate(
            {
                "regime": regime,
                "valores_faixas": valores,
                "faixa_atual_indice": indice,
            }
        )


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("cpf", "123.456.789-01"),
        ("numero_carteirinha", "000123456"),
        ("data_nascimento", "1960-01-01"),
        ("cid10", "I10"),
        ("nome_paciente", "João Silva"),
    ],
)
def test_zero_pii_rejects_forbidden_keys(pii_key: str, pii_val: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        AuditarFaixasEtariasAnsInput.model_validate(
            {
                "valores_faixas": [str(v) for v in _RN563_REGULAR],
                pii_key: pii_val,
            }
        )


def test_backwards_compatibility_and_2027_params() -> None:
    res_2027 = auditar_faixas_etarias_ans(
        AuditarFaixasEtariasAnsInput(valores_faixas=_RN563_REGULAR),
        competencia="2027-01",
    )
    assert res_2027.versao_parametros == "2027-01"
    assert res_2027.provisional is True

    reaj = auditar_reajuste_plano_saude(
        ReajustePlanoSaudeInput(
            tipo_plano="individual_familiar",
            periodo_referencia="2026-2027",
            percentual_aplicado=Decimal("5.11"),
        )
    )
    assert reaj.status == "regular"
