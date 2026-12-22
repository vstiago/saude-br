"""Testes de inclusão de RN/filho adotivo (30d) e urgência/emergência em carência/CPT (ANS)."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from saude_br.ans import (
    AvaliarRnUrgenciaCarenciaAnsInput,
    avaliar_rn_e_urgencia_carencia_ans,
)


@pytest.mark.parametrize(
    ("dias", "restantes"),
    [
        (29, 1),
        (30, 0),
    ],
)
def test_rn_dentro_prazo_com_obstetricia_e_carencia_cumprida(dias: int, restantes: int) -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_recem_nascido",
            data_evento_parto_ou_adocao=date(2026, 10, 1),
            dias_desde_evento=dias,
            possui_segmentacao_hospitalar_obstetricia=True,
            carencia_parto_titular_cumprida=True,
        )
    )
    assert res.status == "direito_configurado"
    assert res.modo == "inclusao_recem_nascido"
    assert res.direito_configurado is True
    assert res.prazo_limite_dias == 30
    assert res.dias_restantes_ou_excedidos == restantes
    assert res.data_limite_iso == "2026-10-31"
    assert res.cobertura_integral_obrigatoria is True
    assert res.limite_ambulatorial_horas is None
    assert res.obrigacao_remocao_segura_sus is False
    assert res.pendencias == []
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert res.canais_emergencia
    assert res.passos_praticos
    assert all(p.data_limite == date(2026, 10, 31) for p in res.prazos_legais)
    normas = " | ".join(c.norma for c in res.citacoes)
    assert "9.656/1998" in normas
    assert "CONSU nº 13/1998" in normas
    assert "597" in normas


def test_rn_dia_31_sem_data() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_recem_nascido",
            dias_desde_evento=31,
            possui_segmentacao_hospitalar_obstetricia=True,
            carencia_parto_titular_cumprida=True,
        )
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.direito_configurado is False
    assert res.prazo_limite_dias == 30
    assert res.dias_restantes_ou_excedidos == -1
    assert res.data_limite_iso is None
    assert res.cobertura_integral_obrigatoria is False
    assert any("expirado há 1 dia" in p for p in res.pendencias)


def test_rn_sem_obstetricia_nao_aplicavel() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_recem_nascido",
            dias_desde_evento=5,
            possui_segmentacao_hospitalar_obstetricia=False,
        )
    )
    assert res.status == "nao_aplicavel"
    assert res.direito_configurado is False
    assert res.cobertura_integral_obrigatoria is False
    assert any("obstetrícia" in p for p in res.pendencias)


def test_rn_sem_carencia_parto_titular_herda_remanescente() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_recem_nascido",
            dias_desde_evento=10,
            possui_segmentacao_hospitalar_obstetricia=True,
            carencia_parto_titular_cumprida=False,
        )
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.direito_configurado is True
    assert res.cobertura_integral_obrigatoria is False
    assert any("300 dias" in p for p in res.pendencias)
    assert any("restante" in a for a in res.alertas)


def test_filho_adotivo_11_anos_no_prazo() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_filho_adotivo",
            data_evento_parto_ou_adocao=date(2026, 2, 10),
            dias_desde_evento=30,
            idade_filho_adotivo_anos=11,
        )
    )
    assert res.status == "direito_configurado"
    assert res.direito_configurado is True
    assert res.prazo_limite_dias == 30
    assert res.dias_restantes_ou_excedidos == 0
    assert res.data_limite_iso == "2026-03-12"
    assert res.cobertura_integral_obrigatoria is True
    assert res.pendencias == []
    assert any("aproveitando" in c for c in res.criterios_atendidos)


def test_filho_adotivo_12_anos_nao_aplicavel() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_filho_adotivo",
            dias_desde_evento=5,
            idade_filho_adotivo_anos=12,
        )
    )
    assert res.status == "nao_aplicavel"
    assert res.direito_configurado is False
    assert res.cobertura_integral_obrigatoria is False
    assert any("menor de 12" in p for p in res.pendencias)


def test_filho_adotivo_31_dias_expirado() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_filho_adotivo",
            dias_desde_evento=31,
            idade_filho_adotivo_anos=8,
        )
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.direito_configurado is False
    assert res.dias_restantes_ou_excedidos == -1
    assert any("expirado há 1 dia" in p for p in res.pendencias)


def test_filho_adotivo_idade_none_pendente() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_filho_adotivo",
            dias_desde_evento=15,
            idade_filho_adotivo_anos=None,
        )
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.direito_configurado is False
    assert any("estritamente inferior a 12" in p for p in res.pendencias)


def test_urgencia_menor_24h_pendente_com_samu() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=23,
            em_carencia_geral_ou_cpt=True,
            motivo_urgencia="acidente_pessoal",
        )
    )
    assert res.status == "pendente_prazo"
    assert res.direito_configurado is False
    assert res.cobertura_integral_obrigatoria is False
    assert res.limite_ambulatorial_horas is None
    assert res.obrigacao_remocao_segura_sus is False
    assert any("SAMU" in a for a in res.alertas)
    assert any("597" in a for a in res.alertas)


def test_urgencia_acidente_pessoal_hospitalar_integral() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=24,
            em_carencia_geral_ou_cpt=True,
            motivo_urgencia="acidente_pessoal",
            possui_segmentacao_hospitalar=True,
            operadora_limitou_12h_ou_negou=False,
        )
    )
    assert res.status == "direito_configurado"
    assert res.direito_configurado is True
    assert res.cobertura_integral_obrigatoria is True
    assert res.limite_ambulatorial_horas is None
    assert res.obrigacao_remocao_segura_sus is False


def test_urgencia_acidente_pessoal_hospitalar_limitou_12h_abusivo() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=36,
            em_carencia_geral_ou_cpt=True,
            motivo_urgencia="acidente_pessoal",
            possui_segmentacao_hospitalar=True,
            operadora_limitou_12h_ou_negou=True,
        )
    )
    assert res.status == "atencao_ou_indicio_abusividade"
    assert res.direito_configurado is True
    assert res.cobertura_integral_obrigatoria is True
    assert any("ABUSIVIDADE" in a for a in res.alertas)
    assert any("597" in a for a in res.alertas)


def test_urgencia_acidente_pessoal_ambulatorial_12h_remocao_sus() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=48,
            em_carencia_geral_ou_cpt=True,
            motivo_urgencia="acidente_pessoal",
            possui_segmentacao_hospitalar=False,
        )
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.direito_configurado is True
    assert res.cobertura_integral_obrigatoria is False
    assert res.limite_ambulatorial_horas == 12
    assert res.obrigacao_remocao_segura_sus is True
    assert any("CONSU nº 13/1998" in a for a in res.alertas)


def test_urgencia_complicacao_gestacional_hospitalar() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=72,
            em_carencia_geral_ou_cpt=True,
            motivo_urgencia="complicacao_gestacional",
            possui_segmentacao_hospitalar=True,
            possui_segmentacao_hospitalar_obstetricia=True,
        )
    )
    assert res.status == "direito_configurado"
    assert res.cobertura_integral_obrigatoria is True
    assert res.limite_ambulatorial_horas is None
    assert any("obstetrícia" in c for c in res.criterios_atendidos)


def test_urgencia_complicacao_gestacional_sem_obstetricia() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=72,
            em_carencia_geral_ou_cpt=True,
            motivo_urgencia="complicacao_gestacional",
            possui_segmentacao_hospitalar=True,
            possui_segmentacao_hospitalar_obstetricia=False,
        )
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.direito_configurado is True
    assert res.cobertura_integral_obrigatoria is False
    assert res.limite_ambulatorial_horas == 12
    assert res.obrigacao_remocao_segura_sus is True
    assert any("risco iminente de vida" in a for a in res.alertas)
    assert any("CONSU nº 13/1998" in a for a in res.alertas)

    neg = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=72,
            em_carencia_geral_ou_cpt=True,
            motivo_urgencia="complicacao_gestacional",
            possui_segmentacao_hospitalar=True,
            possui_segmentacao_hospitalar_obstetricia=False,
            operadora_limitou_12h_ou_negou=True,
        )
    )
    assert neg.status == "elegivel_com_ressalvas"
    assert neg.cobertura_integral_obrigatoria is False
    assert neg.limite_ambulatorial_horas == 12
    assert neg.obrigacao_remocao_segura_sus is True
    assert any("NIP" in a for a in neg.alertas)


def test_urgencia_dias_desde_contratacao_sem_horas() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=0,
            dias_desde_contratacao=30,
            em_carencia_geral_ou_cpt=False,
        )
    )
    assert res.status == "direito_configurado"
    assert res.direito_configurado is True
    assert res.cobertura_integral_obrigatoria is True
    assert any("720 h" in c for c in res.criterios_atendidos)


def test_filho_adotivo_idade_none_e_31_dias() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_filho_adotivo",
            dias_desde_evento=31,
            idade_filho_adotivo_anos=None,
        )
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.direito_configurado is False
    assert res.dias_restantes_ou_excedidos == -1
    assert len(res.pendencias) == 2
    assert "expirado há 1 dia" in res.resumo


def test_rn_prazos_cobertura_e_inclusao_datas_separadas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from saude_br.ans import dependentes_urgencia as mod
    from saude_br.core.params import load_params

    base = load_params("2026-10")
    dep_mod = base.ans.dependentes_urgencia.model_copy(
        update={"cobertura_rn_pos_parto_dias": 15, "inclusao_rn_prazo_dias": 30}
    )
    custom = base.model_copy(
        update={"ans": base.ans.model_copy(update={"dependentes_urgencia": dep_mod})}
    )
    monkeypatch.setattr(mod, "load_params", lambda *a, **kw: custom)

    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="inclusao_recem_nascido",
            data_evento_parto_ou_adocao=date(2026, 10, 1),
            dias_desde_evento=10,
        )
    )
    assert res.prazos_legais[0].data_limite == date(2026, 10, 16)
    assert res.prazos_legais[1].data_limite == date(2026, 10, 31)
    assert res.data_limite_iso == "2026-10-31"


def test_urgencia_geral_em_carencia_cpt_12h_e_remocao_sus() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=48,
            dias_desde_contratacao=30,
            em_carencia_geral_ou_cpt=True,
            motivo_urgencia="urgencia_emergencia_geral",
            possui_segmentacao_hospitalar=True,
            operadora_limitou_12h_ou_negou=True,
        )
    )
    assert res.status == "elegivel_com_ressalvas"
    assert res.direito_configurado is True
    assert res.cobertura_integral_obrigatoria is False
    assert res.limite_ambulatorial_horas == 12
    assert res.obrigacao_remocao_segura_sus is True
    assert any("597" in a for a in res.alertas)
    assert any("NIP" in a for a in res.alertas)


def test_urgencia_fora_de_carencia_integral_e_negativa_abusiva() -> None:
    ok = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=5000,
            dias_desde_contratacao=200,
            em_carencia_geral_ou_cpt=False,
            motivo_urgencia="urgencia_emergencia_geral",
        )
    )
    assert ok.status == "direito_configurado"
    assert ok.cobertura_integral_obrigatoria is True
    assert ok.limite_ambulatorial_horas is None

    neg = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(
            modo="urgencia_em_carencia_cpt",
            horas_desde_contratacao=5000,
            dias_desde_contratacao=200,
            em_carencia_geral_ou_cpt=False,
            operadora_limitou_12h_ou_negou=True,
        )
    )
    assert neg.status == "atencao_ou_indicio_abusividade"
    assert neg.cobertura_integral_obrigatoria is True


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("data_nascimento", "2026-10-01"),
        ("cpf", "123.456.789-01"),
        ("cns", "700123456789012"),
        ("nome", "Fulano"),
        ("telefone", "11999998888"),
        ("email", "a@b.com"),
        ("numero_carteirinha", "1234567"),
        ("numero_protocolo", "202600001"),
        ("numero_contrato", "999888"),
        ("cid", "O80"),
    ],
)
def test_zero_pii_rejects_forbidden_keys(pii_key: str, pii_val: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        AvaliarRnUrgenciaCarenciaAnsInput.model_validate(
            {
                "modo": "inclusao_recem_nascido",
                "dias_desde_evento": 10,
                pii_key: pii_val,
            }
        )


def test_competencia_2027_01_provisional() -> None:
    res = avaliar_rn_e_urgencia_carencia_ans(
        AvaliarRnUrgenciaCarenciaAnsInput(dias_desde_evento=10),
        competencia="2027-01",
    )
    assert res.versao_parametros == "2027-01"
    assert res.provisional is True
