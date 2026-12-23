"""Testes unitários de Acesso ao Prontuário Médico (Lei 13.787/2018 e LGPD art. 19)."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from pydantic import ValidationError

from saude_br.core.params import load_params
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
    cit_13460 = [c for c in res.citacoes if "13.460/2017" in c.norma]
    assert len(cit_13460) == 1
    assert cit_13460[0].dispositivo == "Arts. 13 e 16 — Ouvidoria-Geral do SUS (Disque 136)"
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

    assert all("Parecer CFM" not in c.norma for c in res_rep.citacoes)
    assert all("portal.cfm.org.br" not in c.url_oficial for c in res_rep.citacoes)
    assert any(c.norma == "Resolução CFM nº 1.821/2007" for c in res_rep.citacoes)
    assert any("2.217/2018" in c.norma for c in res_rep.citacoes)

    res_fam = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            perfil_solicitante="familiar_paciente_falecido",
            tipo_servico="sus_publico",
        )
    )
    assert res_fam.status == "direito_assegurado"
    assert res_fam.acesso_garantido is True
    assert any("Recomendação CFM nº 3/2014" in c for c in res_fam.criterios_atendidos)
    assert any("4º grau" in c for c in res_fam.criterios_atendidos)
    assert any("óbito" in a for a in res_fam.alertas)
    cit_rec = [c for c in res_fam.citacoes if c.norma == "Recomendação CFM nº 3/2014"]
    assert len(cit_rec) == 1
    assert (
        cit_rec[0].url_oficial
        == "https://sistemas.cfm.org.br/normas/visualizar/recomendacoes/BR/2014/3"
    )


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
    assert res.prazo_lgpd_excedido is False
    assert any("Sigilo médico" in a for a in res.alertas)
    assert any("não afastam o impedimento de sigilo" in a for a in res.alertas)
    assert all("RECUSA GRAVE" not in a for a in res.alertas)
    assert all("custo razoável" not in a for a in res.alertas)
    assert all("Prazo legal da LGPD excedido" not in a for a in res.alertas)
    assert any("não confere direito de acesso a terceiro" in c for c in res.criterios_atendidos)
    assert all("13.460/2017" not in c.norma for c in res.citacoes)
    assert all(c.norma != "Recomendação CFM nº 3/2014" for c in res.citacoes)
    cit_lgpd = [c for c in res.citacoes if "LGPD" in c.norma]
    assert len(cit_lgpd) == 1
    assert "não confere prazo ou acesso a terceiro sem autorização" in cit_lgpd[0].resumo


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
    assert "Ressalva: o prazo mínimo legal de guarda de 20 anos já foi cumprido" in res_ret.resumo
    assert any("inadimplência" in a for a in res_ret.alertas)

    res_prazo_guarda = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            anos_desde_ultimo_registro=22,
            dias_corridos_desde_pedido=20,
        )
    )
    assert res_prazo_guarda.status == "prazo_excedido"
    assert res_prazo_guarda.dentro_prazo_guarda is False
    assert (
        "Ressalva: o prazo mínimo legal de guarda de 20 anos já foi cumprido"
        in res_prazo_guarda.resumo
    )

    res_cob = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            tipo_servico="privado_clinica_hospital",
            houve_recusa_ou_cobranca_abusiva=True,
        )
    )
    assert res_cob.status == "recusa_irregular"
    assert any("custo razoável" in a for a in res_cob.alertas)


def test_prontuario_dynamic_params_no_hardcoded_136_or_deadlines(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = load_params("2026-10")
    custom = base.model_copy(
        update={
            "prontuario": base.prontuario.model_copy(
                update={"guarda_minima_anos": 25, "lgpd_prazo_declaracao_completa_dias": 30}
            ),
            "falta_sus": base.falta_sus.model_copy(update={"ouvidoria_sus_telefone": "999"}),
        }
    )
    monkeypatch.setattr(
        "saude_br.paciente.prontuario.load_params",
        lambda competencia=None, reference_date=None: custom,
    )
    res = avaliar_acesso_prontuario(
        AcessoProntuarioInput(
            perfil_solicitante="proprio_paciente",
            tipo_servico="sus_publico",
            anos_desde_ultimo_registro=22,
            dias_corridos_desde_pedido=20,
        )
    )
    assert res.guarda_minima_anos == 25
    assert res.dentro_prazo_guarda is True
    assert res.lgpd_prazo_dias == 30
    assert res.prazo_lgpd_excedido is False
    assert "25 anos" in res.resumo
    assert "30 dias" in res.resumo
    assert all("136" not in p for p in res.passos_praticos)
    assert any("999" in p for p in res.passos_praticos)
    cit_13460 = [c for c in res.citacoes if "13.460/2017" in c.norma]
    assert len(cit_13460) == 1
    assert cit_13460[0].dispositivo == "Arts. 13 e 16 — Ouvidoria-Geral do SUS (Disque 999)"
    assert all("136" not in c.dispositivo for c in res.citacoes)
    cit_13787 = [c for c in res.citacoes if "13.787/2018" in c.norma]
    assert "25 anos" in cit_13787[0].resumo
    assert "20 anos" not in cit_13787[0].resumo
    cit_cfm_1821 = [c for c in res.citacoes if "1.821/2007" in c.norma]
    assert cit_cfm_1821[0].dispositivo == "Arts. 7º e 8º"
    assert "suporte de papel não digitalizados (art. 8º)" in cit_cfm_1821[0].resumo
    assert "art. 7º" in cit_cfm_1821[0].resumo
    assert "25 anos" in cit_cfm_1821[0].resumo
    assert "20 anos" not in cit_cfm_1821[0].resumo
    cit_lgpd = [c for c in res.citacoes if "LGPD" in c.norma]
    assert "30 dias" in cit_lgpd[0].resumo
    assert "15 dias" not in cit_lgpd[0].resumo


def test_prontuario_competencia_2027_provisional() -> None:
    res = avaliar_acesso_prontuario(
        AcessoProntuarioInput(),
        reference_date=date(2027, 2, 1),
    )
    assert res.versao_parametros == "2027-01"
    assert res.provisional is True


@pytest.mark.parametrize(
    ("payload"),
    [
        {"anos_desde_ultimo_registro": "20"},
        {"anos_desde_ultimo_registro": 10.5},
        {"anos_desde_ultimo_registro": True},
        {"anos_desde_ultimo_registro": False},
        {"anos_desde_ultimo_registro": None},
        {"dias_corridos_desde_pedido": "15"},
        {"dias_corridos_desde_pedido": 15.2},
        {"dias_corridos_desde_pedido": True},
        {"dias_corridos_desde_pedido": False},
        {"dias_corridos_desde_pedido": None},
        {"houve_recusa_ou_cobranca_abusiva": 1},
        {"houve_recusa_ou_cobranca_abusiva": 0},
        {"houve_recusa_ou_cobranca_abusiva": "true"},
        {"houve_recusa_ou_cobranca_abusiva": "false"},
        {"houve_recusa_ou_cobranca_abusiva": None},
        {"retencao_por_inadimplencia": 1},
        {"retencao_por_inadimplencia": 0},
        {"retencao_por_inadimplencia": "true"},
        {"retencao_por_inadimplencia": "false"},
        {"retencao_por_inadimplencia": None},
        {"campo_extra": 1},
    ],
)
def test_prontuario_strict_types_and_extra_keys(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AcessoProntuarioInput.model_validate(payload)


def test_prontuario_reference_date_strict() -> None:
    inp = AcessoProntuarioInput()
    with pytest.raises(ValueError, match="datetime"):
        avaliar_acesso_prontuario(inp, reference_date=datetime(2026, 10, 1, 12, 0))
    with pytest.raises(ValueError, match="1900"):
        avaliar_acesso_prontuario(inp, reference_date=date(1899, 12, 31))
    with pytest.raises(ValueError, match="9998"):
        avaliar_acesso_prontuario(inp, reference_date=date(9999, 1, 1))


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


def test_prontuario_nota_monitoramento_pl_5875() -> None:
    res = avaliar_acesso_prontuario(AcessoProntuarioInput())
    assert "[projeto_de_lei_em_tramitacao]" in res.nota_monitoramento_normativo
    assert "PL nº 5.875/2013" in res.nota_monitoramento_normativo
    assert "não vigente" in res.nota_monitoramento_normativo
