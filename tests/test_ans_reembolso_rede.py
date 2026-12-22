"""Testes de reembolso (30d/integral), coparticipação (CONSU 8) e descredenciamento (RN 585)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from saude_br.ans import (
    AvaliarReembolsoDescredenciamentoAnsInput,
    avaliar_reembolso_descredenciamento_ans,
)


@pytest.mark.parametrize(
    "motivo",
    [
        "indisponibilidade_rede_rn566",
        "urgencia_emergencia_sem_rede",
    ],
)
@pytest.mark.parametrize(
    ("dias", "esperado_status", "esperado_regular", "excedido"),
    [
        (30, "direito_configurado", True, False),
        (31, "atencao_ou_indicio_abusividade", False, True),
    ],
)
def test_reembolso_integral_obrigatorio(
    motivo: str,
    dias: int,
    esperado_status: str,
    esperado_regular: bool,
    excedido: bool,
) -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput.model_validate(
            {
                "modo": "reembolso",
                "motivo_reembolso": motivo,
                "valor_pago_brl": Decimal("450.50"),
                "dias_corridos_desde_protocolo": dias,
            }
        )
    )
    assert res.status == esperado_status
    assert res.modo == "reembolso"
    assert res.regular is esperado_regular
    assert res.valor_reembolso_estimado_brl == "R$ 450,50"
    assert res.diferenca_nao_reembolsada_brl == "R$ 0,00"
    assert res.prazo_reembolso_excedido is excedido
    assert res.percentual_coparticipacao is None
    assert res.portabilidade_especial_rn585_disponivel is None
    assert res.dias_restantes_portabilidade_rn585 is None
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert res.canais_emergencia
    assert res.passos_praticos
    normas = " | ".join(c.norma for c in res.citacoes)
    assert "9.656/1998" in normas
    assert "CONSU nº 8/1998" in normas
    assert "566/2022" in normas
    assert "585/2023" in normas


def test_reembolso_integral_sem_valor_pago() -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="reembolso",
            motivo_reembolso="indisponibilidade_rede_rn566",
            dias_corridos_desde_protocolo=10,
        )
    )
    assert res.status == "direito_configurado"
    assert res.regular is True
    assert res.valor_reembolso_estimado_brl is None
    assert res.diferenca_nao_reembolsada_brl is None
    assert res.prazo_reembolso_excedido is False
    assert any("valor_pago_brl" in p for p in res.pendencias)


def test_reembolso_livre_escolha_limitado_tabela_com_decimais() -> None:
    # 0.555 * 2.5 * 10 = 13.875 -> ROUND_HALF_UP -> R$ 13,88
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="reembolso",
            motivo_reembolso="livre_escolha_contratual",
            valor_unidade_servico_brl=Decimal("0.555"),
            multiplo_reembolso=Decimal("2.5"),
            quantidade_us=Decimal("10"),
            valor_pago_brl=Decimal("50.00"),
            dias_corridos_desde_protocolo=15,
        )
    )
    assert res.status == "regular"
    assert res.regular is True
    assert res.valor_reembolso_estimado_brl == "R$ 13,88"
    assert res.diferenca_nao_reembolsada_brl == "R$ 36,12"
    assert res.prazo_reembolso_excedido is False
    assert any("limitado à tabela" in a for a in res.alertas)


def test_reembolso_livre_escolha_pago_abaixo_tabela() -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="reembolso",
            motivo_reembolso="livre_escolha_contratual",
            valor_unidade_servico_brl=Decimal("1.25"),
            multiplo_reembolso=Decimal("4"),
            quantidade_us=Decimal("40"),
            valor_pago_brl=Decimal("150.00"),
            dias_corridos_desde_protocolo=30,
        )
    )
    assert res.status == "regular"
    assert res.regular is True
    assert res.valor_reembolso_estimado_brl == "R$ 150,00"
    assert res.diferenca_nao_reembolsada_brl == "R$ 0,00"
    assert res.prazo_reembolso_excedido is False
    assert any("dentro do teto" in c for c in res.criterios_atendidos)


def test_reembolso_livre_escolha_sem_valor_pago() -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="reembolso",
            motivo_reembolso="livre_escolha_contratual",
            valor_unidade_servico_brl=Decimal("1.20"),
            multiplo_reembolso=Decimal("3"),
            quantidade_us=Decimal("25"),
        )
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.regular is True
    assert res.valor_reembolso_estimado_brl == "R$ 90,00"
    assert res.diferenca_nao_reembolsada_brl is None
    assert any("valor_pago_brl" in p for p in res.pendencias)


def test_reembolso_livre_escolha_sem_tabela_e_atrasado() -> None:
    ok_prazo = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="reembolso",
            motivo_reembolso="livre_escolha_contratual",
            valor_pago_brl=Decimal("200.00"),
            dias_corridos_desde_protocolo=30,
        )
    )
    assert ok_prazo.status == "elegivel_com_ressalvas"
    assert ok_prazo.regular is True
    assert ok_prazo.valor_reembolso_estimado_brl is None
    assert any("valor_unidade_servico_brl" in p for p in ok_prazo.pendencias)

    atrasado = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="reembolso",
            motivo_reembolso="livre_escolha_contratual",
            valor_unidade_servico_brl=Decimal("1.00"),
            multiplo_reembolso=Decimal("2"),
            quantidade_us=Decimal("50"),
            valor_pago_brl=Decimal("120.00"),
            dias_corridos_desde_protocolo=31,
        )
    )
    assert atrasado.status == "atencao_ou_indicio_abusividade"
    assert atrasado.regular is False
    assert atrasado.prazo_reembolso_excedido is True
    assert atrasado.valor_reembolso_estimado_brl == "R$ 100,00"
    assert atrasado.diferenca_nao_reembolsada_brl == "R$ 20,00"


@pytest.mark.parametrize(
    ("copart", "esperado_pct", "esperado_status", "esperado_regular"),
    [
        (Decimal("0"), "0.00", "regular", True),
        (Decimal("99.99"), "99.99", "regular", True),
        (Decimal("99.995"), "100.00", "regular", True),
        (Decimal("100.00"), "100.00", "atencao_ou_indicio_abusividade", False),
        (Decimal("125.00"), "125.00", "atencao_ou_indicio_abusividade", False),
    ],
)
def test_coparticipacao_limites_financiamento_integral(
    copart: Decimal,
    esperado_pct: str,
    esperado_status: str,
    esperado_regular: bool,
) -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="coparticipacao_franquia",
            valor_procedimento_brl=Decimal("100.00"),
            valor_coparticipacao_cobrado_brl=copart,
            possui_teto_contratual_claro=True,
            internacao_cobranca_percentual=False,
        )
    )
    assert res.status == esperado_status
    assert res.regular is esperado_regular
    assert res.percentual_coparticipacao == esperado_pct
    assert res.prazo_reembolso_excedido is None


def test_coparticipacao_internacao_percentual_e_sem_teto() -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="coparticipacao_franquia",
            valor_procedimento_brl=Decimal("1000.00"),
            valor_coparticipacao_cobrado_brl=Decimal("200.00"),
            possui_teto_contratual_claro=False,
            internacao_cobranca_percentual=True,
        )
    )
    assert res.status == "atencao_ou_indicio_abusividade"
    assert res.regular is False
    assert res.percentual_coparticipacao == "20.00"
    assert any("psiquiátrica após o 30º dia" in a for a in res.alertas)
    assert any("teto financeiro" in a for a in res.alertas)


def test_coparticipacao_sem_valores() -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(modo="coparticipacao_franquia")
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.regular is True
    assert res.percentual_coparticipacao is None
    assert len(res.pendencias) == 1


def test_descredenciamento_regular_e_portabilidade_180_vs_181() -> None:
    res_180 = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="descredenciamento_hospitalar",
            dias_aviso_previo_operadora=30,
            substituto_equivalente_informado=True,
            substituto_mesmo_municipio_ou_limitrofe=True,
            beneficiario_internado_no_hospital=False,
            dias_desde_descredenciamento=180,
        )
    )
    assert res_180.status == "regular"
    assert res_180.regular is True
    assert res_180.portabilidade_especial_rn585_disponivel is True
    assert res_180.dias_restantes_portabilidade_rn585 == 0
    assert any(
        "sem exigência de faixa de preço compatível" in c for c in res_180.criterios_atendidos
    )
    assert any("avaliar_carencias_e_portabilidade_ans" in c for c in res_180.criterios_atendidos)

    res_181 = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="descredenciamento_hospitalar",
            dias_aviso_previo_operadora=30,
            dias_desde_descredenciamento=181,
        )
    )
    assert res_181.status == "regular"
    assert res_181.regular is True
    assert res_181.portabilidade_especial_rn585_disponivel is False
    assert res_181.dias_restantes_portabilidade_rn585 == -1
    assert any("expirado há 1 dia" in p for p in res_181.pendencias)


@pytest.mark.parametrize(
    "overrides",
    [
        {"dias_aviso_previo_operadora": 29},
        {"substituto_equivalente_informado": False},
        {"substituto_mesmo_municipio_ou_limitrofe": False},
    ],
)
def test_descredenciamento_irregular_rede(overrides: dict[str, object]) -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput.model_validate(
            {
                "modo": "descredenciamento_hospitalar",
                "dias_desde_descredenciamento": 10,
                **overrides,
            }
        )
    )
    assert res.status == "atencao_ou_indicio_abusividade"
    assert res.regular is False
    assert res.portabilidade_especial_rn585_disponivel is True
    assert res.dias_restantes_portabilidade_rn585 == 170


def test_descredenciamento_beneficiario_internado() -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(
            modo="descredenciamento_hospitalar",
            dias_aviso_previo_operadora=30,
            substituto_equivalente_informado=True,
            substituto_mesmo_municipio_ou_limitrofe=True,
            beneficiario_internado_no_hospital=True,
            dias_desde_descredenciamento=5,
        )
    )
    assert res.status == "direito_configurado"
    assert res.regular is True
    assert any("ALTA MÉDICA" in c for c in res.criterios_atendidos)
    assert any("art. 17, § 2º" in a for a in res.alertas)


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("cpf", "123.456.789-01"),
        ("cns", "700123456789012"),
        ("crm", "123456/SP"),
        ("nome", "Fulano"),
        ("telefone", "11999998888"),
        ("email", "a@b.com"),
        ("numero_carteirinha", "1234567"),
        ("numero_protocolo", "202600001"),
        ("numero_contrato", "999888"),
        ("cid", "I10"),
    ],
)
def test_zero_pii_rejects_forbidden_keys(pii_key: str, pii_val: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        AvaliarReembolsoDescredenciamentoAnsInput.model_validate(
            {
                "modo": "reembolso",
                pii_key: pii_val,
            }
        )


def test_reembolso_rede_rejeita_valores_invalidos() -> None:
    for payload in [
        {"valor_pago_brl": Decimal("0")},
        {"valor_pago_brl": Decimal("-10.00")},
        {"valor_pago_brl": Decimal("NaN")},
        {"valor_unidade_servico_brl": Decimal("Infinity")},
        {"valor_coparticipacao_cobrado_brl": Decimal("-0.01")},
        {"dias_corridos_desde_protocolo": -1},
        {"dias_aviso_previo_operadora": 3651},
    ]:
        with pytest.raises(ValidationError):
            AvaliarReembolsoDescredenciamentoAnsInput.model_validate(payload)


def test_competencia_2027_01_provisional() -> None:
    res = avaliar_reembolso_descredenciamento_ans(
        AvaliarReembolsoDescredenciamentoAnsInput(modo="reembolso"),
        competencia="2027-01",
    )
    assert res.versao_parametros == "2027-01"
    assert res.provisional is True
