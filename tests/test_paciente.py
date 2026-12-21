"""Testes do módulo Direitos do Paciente (Oncologia 30/60d e Direito a Acompanhante)."""

from __future__ import annotations

from datetime import date

import pytest
from pydantic import ValidationError

from saude_br.paciente import DireitosPacienteInput, avaliar_direitos_paciente
from saude_br.paciente.models import PerfilAcompanhante

EXPECTED_EMERGENCY_NUMBERS: set[str] = {"192", "193", "188", "136", "0800 701 9656"}


def test_oncologia_30d_e_60d_dentro_e_excedido() -> None:
    res_30_ok = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="oncologia_30_60",
            etapa_oncologia="suspeita_diagnostico_30d",
            dias_corridos_espera=15,
            data_solicitacao_ou_laudo=date(2026, 10, 1),
        )
    )
    assert res_30_ok.status == "direito_assegurado"
    assert res_30_ok.prazo_legal_dias == 30
    assert res_30_ok.dias_restantes_ou_excedidos == 15
    assert res_30_ok.data_limite_iso == "2026-10-31"
    assert "Lei nº 13.896/2019" in res_30_ok.citacoes[0].norma
    assert "NÃO é ferramenta médica" in res_30_ok.aviso_legal
    assert EXPECTED_EMERGENCY_NUMBERS.issubset({c.numero for c in res_30_ok.canais_emergencia})

    res_60_exc = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="oncologia_30_60",
            etapa_oncologia="pos_laudo_tratamento_60d",
            dias_corridos_espera=75,
            data_solicitacao_ou_laudo=date(2026, 10, 1),
            rede_atendimento="plano_saude",
        )
    )
    assert res_60_exc.status == "prazo_excedido"
    assert res_60_exc.prazo_legal_dias == 60
    assert res_60_exc.dias_restantes_ou_excedidos == -15
    assert res_60_exc.data_limite_iso == "2026-11-30"
    assert "Lei nº 12.732/2012" in res_60_exc.citacoes[0].norma
    assert any("RN 566/2022" in exc for exc in res_60_exc.excecoes_legais)
    assert any("NIP" in passo for passo in res_60_exc.passos_praticos)


@pytest.mark.parametrize(
    ("perfil", "norma_esperada"),
    [
        ("mulher_lei_14737", "14.737/2023"),
        ("gestante_parto_lei_11108", "11.108/2005"),
        ("crianca_adolescente_eca", "8.069/1990"),
        ("pessoa_idosa_60_mais", "10.741/2003"),
        ("pessoa_com_deficiencia_lbi", "13.146/2015"),
    ],
)
def test_acompanhante_todos_perfis(perfil: PerfilAcompanhante, norma_esperada: str) -> None:
    res = avaliar_direitos_paciente(
        DireitosPacienteInput(modo="direito_acompanhante", perfil_acompanhante=perfil)
    )
    assert res.status == "direito_assegurado"
    assert res.direito_acompanhante_garantido is True
    assert norma_esperada in res.citacoes[0].norma
    assert EXPECTED_EMERGENCY_NUMBERS.issubset({c.numero for c in res.canais_emergencia})


def test_acompanhante_sedacao_excecao_e_recusa() -> None:
    res_sedacao = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="mulher_lei_14737",
            envolve_sedacao_ou_rebaixamento=True,
        )
    )
    assert res_sedacao.status == "direito_assegurado"
    assert "sexo feminino" in res_sedacao.excecoes_legais[0]

    res_uti = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="mulher_lei_14737",
            ambiente_restrito_centro_cirurgico_uti=True,
            houve_recusa_unidade=True,
        )
    )
    assert res_uti.status == "atencao_excecao_tecnica"
    assert res_uti.direito_acompanhante_garantido is False

    res_recusa_sus = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="gestante_parto_lei_11108",
            tipo_servico="sus_publico",
            houve_recusa_unidade=True,
        )
    )
    assert res_recusa_sus.status == "recusa_irregular"
    assert any("OuvSUS 136" in p for p in res_recusa_sus.passos_praticos)

    res_recusa_priv = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="pessoa_idosa_60_mais",
            tipo_servico="privado_conveniado",
            houve_recusa_unidade=True,
        )
    )
    assert res_recusa_priv.status == "recusa_irregular"
    assert any("0800 701 9656" in p for p in res_recusa_priv.passos_praticos)


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("cpf", "123.456.789-01"),
        ("cid10", "C50"),
        ("nome_paciente", "Maria Silva"),
        ("data_nascimento", "1990-05-10"),
    ],
)
def test_paciente_rejeita_zero_pii(pii_key: str, pii_val: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        DireitosPacienteInput.model_validate({"modo": "oncologia_30_60", pii_key: pii_val})


def test_oncologia_fronteiras_e_acompanhante_restrito_outros_perfis() -> None:
    # Fronteiras exatas 30 e 60 dias ainda estão dentro do prazo legal.
    res_30_eq = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="oncologia_30_60",
            etapa_oncologia="suspeita_diagnostico_30d",
            dias_corridos_espera=30,
        )
    )
    assert res_30_eq.status == "direito_assegurado"
    assert res_30_eq.dias_restantes_ou_excedidos == 0
    assert res_30_eq.data_limite_iso is None

    res_60_eq = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="oncologia_30_60",
            etapa_oncologia="pos_laudo_tratamento_60d",
            dias_corridos_espera=60,
        )
    )
    assert res_60_eq.status == "direito_assegurado"
    assert res_60_eq.dias_restantes_ou_excedidos == 0

    # ambiente_restrito_centro_cirurgico_uti em perfil diferente de mulher_lei_14737 adiciona nota.
    res_idoso_restrito = avaliar_direitos_paciente(
        DireitosPacienteInput(
            modo="direito_acompanhante",
            perfil_acompanhante="pessoa_idosa_60_mais",
            ambiente_restrito_centro_cirurgico_uti=True,
        )
    )
    assert res_idoso_restrito.status == "direito_assegurado"
    assert "art. 19-J, § 2º" in res_idoso_restrito.excecoes_legais[0]

    # Validação negativa de faixa/enum.
    with pytest.raises(ValidationError):
        DireitosPacienteInput(dias_corridos_espera=-1)
    with pytest.raises(ValidationError):
        DireitosPacienteInput(dias_corridos_espera=3651)
    with pytest.raises(ValidationError):
        DireitosPacienteInput.model_validate({"modo": "invalido"})
    with pytest.raises(ValidationError):
        DireitosPacienteInput.model_validate({"tipo_servico": "invalido"})
