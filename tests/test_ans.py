"""Testes dos auditores ANS (teto 5,11%, RN 563 / Tema 1.016, RN 566/623/ADI 7.265 e RN 438)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from saude_br.ans import (
    CarenciasPortabilidadeAnsInput,
    PrazosCoberturaAnsInput,
    ReajustePlanoSaudeInput,
    auditar_reajuste_plano_saude,
    avaliar_carencias_e_portabilidade_ans,
    avaliar_prazos_e_cobertura_ans,
)


def test_reajuste_individual_ceiling_and_rn563_tema1016() -> None:
    ok = auditar_reajuste_plano_saude(
        ReajustePlanoSaudeInput(
            tipo_plano="individual_familiar",
            periodo_referencia="2026-2027",
            percentual_aplicado=Decimal("5.11"),
        )
    )
    assert ok.status == "regular"
    assert ok.teto_ans_pct == "5.11"
    assert "RN ANS nº 659/2025" in ok.nota_fiscalizacao_ans
    assert "01/05/2026" in ok.nota_fiscalizacao_ans
    assert "489/2022" in ok.nota_fiscalizacao_ans

    abusive = auditar_reajuste_plano_saude(
        ReajustePlanoSaudeInput(
            tipo_plano="individual_familiar",
            periodo_referencia="2026-2027",
            percentual_aplicado=Decimal("10.11"),
            idade_beneficiario=62,
            reajuste_por_idade_aplicado=True,
            valor_primeira_faixa=Decimal("200.00"),
            valor_setima_faixa=Decimal("400.00"),  # 1->7: +100%
            valor_decima_faixa=Decimal("1300.00"),  # 10/1: 6.5x (>6x) e 7->10: +225% (>100%)
        )
    )
    assert abusive.status == "atencao_ou_indicio_abusividade"
    assert abusive.excesso_sobre_teto_pp == "5.00"
    assert abusive.razao_10a_1a == "6.50"
    assert abusive.variacao_1a_7a_pct == "100.00"
    assert abusive.variacao_7a_10a_pct == "225.00"
    assert len(abusive.violacoes_detectadas) == 4


def test_prazos_rn566_rn623_and_adi7265() -> None:
    atraso = avaliar_prazos_e_cobertura_ans(
        PrazosCoberturaAnsInput(
            tipo_demanda="prazo_atendimento",
            categoria_atendimento="consulta_especialidade",
            dias_uteis_espera=20,
            dias_uteis_sem_resposta_operadora=8,
        )
    )
    assert atraso.status == "direito_configurado"
    assert atraso.prazo_rn566_excedido is True
    assert atraso.prazo_rn623_excedido is True
    assert "RN ANS nº 659/2025" in atraso.nota_fiscalizacao_ans

    extra_rol = avaliar_prazos_e_cobertura_ans(
        PrazosCoberturaAnsInput(
            tipo_demanda="negativa_fora_do_rol",
            prescricao_profissional_habilitado=True,
            sem_negativa_expressa_ou_par_ans=True,
            sem_alternativa_adequada_no_rol=True,
            evidencia_cientifica_alto_nivel=True,
            registro_anvisa=True,
        )
    )
    assert extra_rol.status == "direito_configurado"
    assert extra_rol.criterios_adi7265_atendidos == 5


def test_carencias_and_portabilidade_rn438_rn585() -> None:
    car = avaliar_carencias_e_portabilidade_ans(
        CarenciasPortabilidadeAnsInput(
            modo="carencia",
            tipo_procedimento_carencia="urgencia_emergencia",
            horas_desde_contratacao=30,
        )
    )
    assert car.elegivel is True

    port_ok = avaliar_carencias_e_portabilidade_ans(
        CarenciasPortabilidadeAnsInput(
            modo="portabilidade",
            primeira_portabilidade=True,
            anos_no_plano_origem=Decimal("2.5"),
        )
    )
    assert port_ok.elegivel is True
    assert port_ok.permanencia_minima_exigida_anos == 2

    rn585 = avaliar_carencias_e_portabilidade_ans(
        CarenciasPortabilidadeAnsInput(
            modo="portabilidade",
            descredenciamento_hospital_rn585=True,
            dias_desde_descredenciamento=45,
            anos_no_plano_origem=Decimal("0.3"),
        )
    )
    assert rn585.elegivel is True
    assert rn585.exige_faixa_preco_compativel is False

    with pytest.raises(ValidationError, match="Zero-PII"):
        ReajustePlanoSaudeInput.model_validate(
            {"percentual_aplicado": "5.0", "numero_carteirinha": "999"}
        )
