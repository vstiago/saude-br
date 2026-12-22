"""Testes unitários de Acesso ao Prontuário Médico (Lei 13.787/2018 e LGPD art. 19)."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from saude_br.paciente import AcessoProntuarioInput, avaliar_acesso_prontuario


def test_prontuario_proprio_paciente_regular() -> None:
    res = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            perfil_solicitante="proprio_paciente",
            tipo_servico="sus_publico",
            anos_desde_ultimo_registro=5,
            dias_corridos_desde_pedido=10,
        )
    )
    assert res.status == "direito_assegurado"
    assert res.acesso_garantido is True
    assert res.guarda_minima_anos == 20
    assert res.dentro_prazo_guarda is True
    assert res.lgpd_prazo_dias == 15
    assert res.prazo_lgpd_excedido is False
    assert any("136" in p for p in res.passos_praticos)
    assert any("CRM" in p for p in res.passos_praticos)
    assert any("ANPD" in p for p in res.passos_praticos)
    assert any("Defensoria" in p for p in res.passos_praticos)
    assert any("13.460/2017" in c.norma for c in res.citacoes)
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert {c.numero for c in res.canais_emergencia} >= {
        "192",
        "193",
        "188",
        "136",
        "0800 701 9656",
    }


def test_prontuario_representante_e_familiar_falecido() -> None:
    res_rep = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            perfil_solicitante="representante_legal",
            tipo_servico="privado_clinica_hospital",
        )
    )
    assert res_rep.status == "direito_assegurado"
    assert res_rep.acesso_garantido is True
    assert any("Procon" in p for p in res_rep.passos_praticos)
    assert all("13.460/2017" not in c.norma for c in res_rep.citacoes)

    res_fam = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            perfil_solicitante="familiar_paciente_falecido",
            tipo_servico="sus_publico",
        )
    )
    assert res_fam.status == "direito_assegurado"
    assert res_fam.acesso_garantido is True
    assert any("4º grau" in c for c in res_fam.criterios_atendidos)
    assert any("óbito" in a for a in res_fam.alertas)


def test_prontuario_terceiro_sem_procuracao_negado_sigilo() -> None:
    res = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            perfil_solicitante="terceiro_sem_procuracao",
            dias_corridos_desde_pedido=30,
            houve_recusa_ou_cobranca_abusiva=True,
            retencao_por_inadimplencia=True,
        )
    )
    assert res.status == "negado_sigilo"
    assert res.acesso_garantido is False
    assert any("Sigilo médico" in a for a in res.alertas)


@pytest.mark.parametrize(
    ("anos", "esperado_dentro", "esperado_status"),
    [
        (19, True, "direito_assegurado"),
        (20, False, "fora_prazo_guarda"),
        (21, False, "fora_prazo_guarda"),
    ],
)
def test_prontuario_limite_guarda_20_anos(
    anos: int, esperado_dentro: bool, esperado_status: str
) -> None:
    res = avaliar_acesso_prontuario(AcessoProntuarioInput(anos_desde_ultimo_registro=anos))
    assert res.dentro_prazo_guarda is esperado_dentro
    assert res.status == esperado_status
    assert res.acesso_garantido is True
    if not esperado_dentro:
        assert any("se o arquivo ainda existir" in a for a in res.alertas)


@pytest.mark.parametrize(
    ("dias", "esperado_excedido", "esperado_status"),
    [
        (15, False, "direito_assegurado"),
        (16, True, "prazo_excedido"),
    ],
)
def test_prontuario_limite_lgpd_15_dias(
    dias: int, esperado_excedido: bool, esperado_status: str
) -> None:
    res = avaliar_acesso_prontuario(AcessoProntuarioInput(dias_corridos_desde_pedido=dias))
    assert res.prazo_lgpd_excedido is esperado_excedido
    assert res.status == esperado_status


def test_prontuario_retencao_inadimplencia_e_cobranca_abusiva() -> None:
    res_ret = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            tipo_servico="privado_clinica_hospital",
            anos_desde_ultimo_registro=22,
            retencao_por_inadimplencia=True,
        )
    )
    assert res_ret.status == "recusa_irregular"
    assert res_ret.acesso_garantido is True
    assert res_ret.dentro_prazo_guarda is False
    assert any("inadimplência" in a for a in res_ret.alertas)

    res_cob = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            tipo_servico="privado_clinica_hospital",
            houve_recusa_ou_cobranca_abusiva=True,
        )
    )
    assert res_cob.status == "recusa_irregular"
    assert any("custo razoável" in a for a in res_cob.alertas)


def test_prontuario_competencia_2027_provisional() -> None:
    res = avaliar_acesso_prontuario(
        AcessoProntuarioInput(),
        reference_date=date(2027, 2, 1),
    )
    assert res.versao_parametros == "2027-01"
    assert res.provisional is True


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("prontuario", "PR-9988"),
        ("prontuario_numero", "12345"),
        ("data_nascimento", "1990-01-01"),
        ("cpf", "123.456.789-01"),
        ("cns", "700123456789012"),
        ("cid10", "E11.9"),
        ("nome", "Maria Silva"),
        ("telefone", "(11) 98765-4321"),
        ("email", "paciente@example.com"),
    ],
)
def test_prontuario_rejects_forbidden_pii_keys(pii_key: str, pii_val: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        AcessoProntuarioInput.model_validate({pii_key: pii_val})
