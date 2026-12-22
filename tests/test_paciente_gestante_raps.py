"""Testes unitários de direitos da gestante, parto, triagem neonatal e roteador RAPS."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from saude_br.paciente import AvaliarGestanteRapsInput, avaliar_gestante_e_raps
from saude_br.paciente.models import PublicoRaps

EXPECTED_EMERGENCY_NUMBERS: set[str] = {"192", "193", "188", "136", "0800 701 9656"}


def test_gestante_pre_natal() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="pre_natal",
        )
    )
    assert res.modo == "gestante_parto_neonatal"
    assert res.status == "direito_assegurado"
    assert res.porta_entrada_recomendada is None
    assert res.exige_encaminhamento_previo is None
    assert res.prazo_comunicacao_mp_horas is None
    assert res.prazo_mp_excedido is None
    assert res.testes_neonatais_gratuitos == []
    assert res.alertas == []
    normas = " ".join(c.norma for c in res.citacoes)
    assert "14.721/2023" in normas
    assert "14.737/2023" in normas
    assert "11.634/2007" in normas
    assert any("psicológica" in d for d in res.direitos_garantidos)
    assert any("acompanhante maior de idade" in d for d in res.direitos_garantidos)
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert EXPECTED_EMERGENCY_NUMBERS.issubset({c.numero for c in res.canais_emergencia})


def test_gestante_vinculacao_maternidade_informada_e_ausente() -> None:
    res_ok = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="vinculacao_maternidade",
            maternidade_vinculada_informada=True,
        )
    )
    assert res_ok.status == "direito_assegurado"
    assert res_ok.alertas == []
    assert any("vaga sempre" in d for d in res_ok.direitos_garantidos)
    assert any("visita antecipada" in d for d in res_ok.direitos_garantidos)

    res_sem = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="vinculacao_maternidade",
            maternidade_vinculada_informada=False,
        )
    )
    assert res_sem.status == "atencao_ou_irregularidade"
    assert any("11.634/2007" in a for a in res_sem.alertas)
    assert any("136" in p for p in res_sem.passos_praticos)


def test_gestante_parto_pos_parto() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="parto_pos_parto",
        )
    )
    assert res.status == "direito_assegurado"
    normas = " ".join(c.norma for c in res.citacoes)
    assert "11.108/2005" in normas
    assert "14.721/2023" in normas
    assert any("10 dias" in d for d in res.direitos_garantidos)
    assert any("2.418/2005" in d for d in res.direitos_garantidos)


def test_gestante_triagem_neonatal_5_testes() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="triagem_neonatal",
        )
    )
    assert res.status == "direito_assegurado"
    assert len(res.testes_neonatais_gratuitos) == 5
    joined = " | ".join(res.testes_neonatais_gratuitos)
    assert "Teste do Pezinho ampliado" in joined
    assert "14.154/2021" in joined
    assert "Teste da Orelhinha" in joined
    assert "12.303/2010" in joined
    assert "Teste do Olhinho" in joined
    assert "Teste do Coraçãozinho" in joined
    assert "Teste da Linguinha" in joined
    assert "13.002/2014" in joined


def test_gestante_recusa_vaga_ou_acompanhante() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="gestante_parto_neonatal",
            etapa_gestacao="parto_pos_parto",
            houve_recusa_vaga_ou_acompanhante=True,
        )
    )
    assert res.status == "atencao_ou_irregularidade"
    assert any("RECUSA IRREGULAR" in a for a in res.alertas)
    passos = " ".join(res.passos_praticos)
    assert "por escrito" in passos
    assert "136" in passos
    assert "DPE/DPU" in passos
    assert "Ministério Público" in passos
    assert "0800 701 9656" in passos
    assert "possível irregularidade" in res.resumo


@pytest.mark.parametrize(
    ("publico", "trecho_esperado"),
    [
        ("adulto_geral", "CAPS I / II / III"),
        ("crianca_adolescente", "CAPS i"),
        ("alcool_outras_drogas", "CAPS AD / CAPS AD III"),
        ("urgencia_crise", "CVV 188"),
    ],
)
def test_raps_todos_publicos_porta_aberta(publico: PublicoRaps, trecho_esperado: str) -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            publico_raps=publico,
        )
    )
    assert res.modo == "saude_mental_raps"
    assert res.status == "direito_assegurado"
    assert res.exige_encaminhamento_previo is False
    assert res.porta_entrada_recomendada is not None
    assert trecho_esperado in res.porta_entrada_recomendada
    assert res.testes_neonatais_gratuitos == []
    assert res.prazo_comunicacao_mp_horas is None
    assert res.prazo_mp_excedido is None
    assert EXPECTED_EMERGENCY_NUMBERS.issubset({c.numero for c in res.canais_emergencia})
    passos = " ".join(res.passos_praticos)
    assert "188" in passos
    assert "192" in passos
    assert "193" in passos
    assert "136" in passos
    if publico == "urgencia_crise":
        alertas = " ".join(res.alertas)
        assert "188" in alertas
        assert "192" in alertas
        assert "193" in alertas


def test_raps_exigencia_indevida_encaminhamento_caps() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            publico_raps="adulto_geral",
            unidade_exigiu_encaminhamento_caps=True,
        )
    )
    assert res.status == "atencao_ou_irregularidade"
    assert res.exige_encaminhamento_previo is False
    assert any("porta aberta" in a for a in res.alertas)
    assert any("3/2017" in a for a in res.alertas)


def test_raps_modalidades_voluntaria_e_compulsoria() -> None:
    res_vol = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="voluntaria",
        )
    )
    assert res_vol.status == "direito_assegurado"
    assert res_vol.prazo_comunicacao_mp_horas is None
    assert res_vol.prazo_mp_excedido is None
    assert any("consentimento expresso" in d for d in res_vol.direitos_garantidos)
    assert any("art. 7º" in d for d in res_vol.direitos_garantidos)

    res_comp = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="compulsoria",
        )
    )
    assert res_comp.status == "direito_assegurado"
    assert res_comp.prazo_comunicacao_mp_horas is None
    assert res_comp.prazo_mp_excedido is None
    assert any("exclusivamente pela Justiça" in d for d in res_comp.direitos_garantidos)
    assert any("art. 9º" in d for d in res_comp.direitos_garantidos)


@pytest.mark.parametrize(
    ("horas", "comunicada", "esperado_excedido", "esperado_status"),
    [
        (71, False, False, "direito_assegurado"),
        (72, False, False, "direito_assegurado"),
        (73, False, True, "prazo_excedido"),
        (71, True, False, "direito_assegurado"),
        (72, True, False, "direito_assegurado"),
        (73, True, False, "direito_assegurado"),
    ],
)
def test_raps_internacao_involuntaria_prazo_72h(
    horas: int,
    comunicada: bool,
    esperado_excedido: bool,
    esperado_status: str,
) -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="involuntaria",
            horas_desde_internacao_involuntaria=horas,
            comunicacao_mp_realizada=comunicada,
        )
    )
    assert res.prazo_comunicacao_mp_horas == 72
    assert res.prazo_mp_excedido is esperado_excedido
    assert res.status == esperado_status
    assert any("laudo médico circunstanciado" in d for d in res.direitos_garantidos)
    if esperado_excedido:
        assert any("PRAZO EXCEDIDO" in a for a in res.alertas)
        assert any("Ministério Público estadual" in p for p in res.passos_praticos)


def test_raps_precedencia_prazo_excedido_sobre_encaminhamento() -> None:
    res = avaliar_gestante_e_raps(
        AvaliarGestanteRapsInput(
            modo="saude_mental_raps",
            modalidade_internacao="involuntaria",
            horas_desde_internacao_involuntaria=73,
            comunicacao_mp_realizada=False,
            unidade_exigiu_encaminhamento_caps=True,
        )
    )
    assert res.status == "prazo_excedido"
    assert len(res.alertas) == 2


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("data_nascimento", "1990-01-01"),
        ("cid10", "F32.1"),
        ("cpf", "123.456.789-01"),
        ("nome", "Maria Silva"),
        ("cns", "700123456789012"),
        ("telefone", "(11) 98765-4321"),
        ("email", "paciente@example.com"),
        ("numero_carteirinha", "000123456789"),
        ("numero_protocolo", "PROT-123"),
        ("numero_contrato", "CONT-456"),
    ],
)
def test_gestante_raps_rejeita_zero_pii(pii_key: str, pii_val: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        AvaliarGestanteRapsInput.model_validate({pii_key: pii_val})


def test_gestante_raps_rejeita_faixas_e_extras_invalidos() -> None:
    with pytest.raises(ValidationError):
        AvaliarGestanteRapsInput(horas_desde_internacao_involuntaria=-1)
    with pytest.raises(ValidationError):
        AvaliarGestanteRapsInput(horas_desde_internacao_involuntaria=8761)
    with pytest.raises(ValidationError):
        AvaliarGestanteRapsInput.model_validate({"campo_desconhecido": 1})
