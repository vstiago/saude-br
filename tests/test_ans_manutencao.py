"""Testes de manutenção (arts. 30-31), inadimplência (RN 593/Tema 1.082) e cancelamento (RN 561)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from saude_br.ans import (
    AvaliarManutencaoRescisaoAnsInput,
    avaliar_manutencao_rescisao_ans,
)


@pytest.mark.parametrize(
    ("meses", "esperado_meses"),
    [
        (12, 6),
        (18, 6),
        (19, 6),
        (20, 7),
        (36, 12),
        (72, 24),
        (120, 24),
    ],
)
def test_demitido_sem_justa_causa_boundary_months(meses: int, esperado_meses: int) -> None:
    res = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            modo="demitido_aposentado",
            tipo_desligamento="demissao_sem_justa_causa",
            meses_contribuicao_titular=meses,
            dias_desde_comunicacao_empregador=10,
        )
    )
    assert res.status == "direito_configurado"
    assert res.elegivel_ou_regular is True
    assert res.tempo_permanencia_meses == esperado_meses
    assert res.permanencia_vitalicia is False
    assert res.prazo_opcao_dias == 30
    assert res.dias_restantes_opcao == 20
    assert res.pendencias == []
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert res.canais_emergencia
    direitos_step = next(p for p in res.passos_praticos if "direitos-br" in p.canal)
    assert direitos_step.url_oficial == "https://vstiago.github.io/direitos-br/"
    opcao_deadline = res.prazos_legais[0]
    assert opcao_deadline.base_legal == "Lei nº 9.656/1998, arts. 30 e 31; RN ANS nº 488/2022"
    normas = " | ".join(c.norma for c in res.citacoes)
    assert "9.656/1998" in normas
    assert "488/2022" in normas
    assert "561/2022" in normas
    assert "593/2023" in normas
    assert "989 e 1.082" in normas


def test_demitido_zero_meses_not_eligible() -> None:
    res = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            tipo_desligamento="demissao_sem_justa_causa",
            meses_contribuicao_titular=0,
        )
    )
    assert res.status == "nao_aplicavel"
    assert res.elegivel_ou_regular is False
    assert res.tempo_permanencia_meses is None
    assert any("0 meses" in p for p in res.pendencias)


@pytest.mark.parametrize(
    "tipo",
    ["demissao_justa_causa", "pedido_demissao"],
)
def test_justa_causa_e_pedido_demissao_nao_aplicavel(tipo: str) -> None:
    res = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput.model_validate(
            {
                "tipo_desligamento": tipo,
                "meses_contribuicao_titular": 60,
            }
        )
    )
    assert res.status == "nao_aplicavel"
    assert res.elegivel_ou_regular is False
    assert res.tempo_permanencia_meses is None
    assert res.permanencia_vitalicia is False
    assert res.prazo_opcao_dias is None
    assert any("438/2018" in a for a in res.alertas)


@pytest.mark.parametrize(
    ("meses", "vitalicio", "esperado_meses"),
    [
        (60, False, 60),
        (119, False, 119),
        (120, True, None),
        (180, True, None),
    ],
)
def test_aposentado_boundary_months(
    meses: int,
    vitalicio: bool,
    esperado_meses: int | None,
) -> None:
    res = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            tipo_desligamento="aposentadoria",
            meses_contribuicao_titular=meses,
        )
    )
    assert res.status == "direito_configurado"
    assert res.elegivel_ou_regular is True
    assert res.permanencia_vitalicia is vitalicio
    assert res.tempo_permanencia_meses == esperado_meses


def test_tema_989_coparticipacao_bloqueia_elegibilidade() -> None:
    res = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            tipo_desligamento="demissao_sem_justa_causa",
            meses_contribuicao_titular=48,
            contribuicao_apenas_coparticipacao_ou_franquia=True,
        )
    )
    assert res.status == "nao_aplicavel"
    assert res.elegivel_ou_regular is False
    assert res.tempo_permanencia_meses is None
    assert any("Tema 989" in a and "art. 30, § 6º" in a for a in res.alertas)
    assert any("Tema 989" in p for p in res.pendencias)


def test_prazo_opcao_30_vs_31_e_sem_comunicacao() -> None:
    dia30 = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            meses_contribuicao_titular=36,
            dias_desde_comunicacao_empregador=30,
            houve_comunicacao_inequivoca=True,
        )
    )
    assert dia30.status == "direito_configurado"
    assert dia30.dias_restantes_opcao == 0

    dia31 = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            meses_contribuicao_titular=36,
            dias_desde_comunicacao_empregador=31,
            houve_comunicacao_inequivoca=True,
        )
    )
    assert dia31.status == "elegivel_com_ressalvas"
    assert dia31.elegivel_ou_regular is False
    assert dia31.dias_restantes_opcao == -1
    assert any("expirado" in p for p in dia31.pendencias)

    sem_com = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            meses_contribuicao_titular=36,
            dias_desde_comunicacao_empregador=90,
            houve_comunicacao_inequivoca=False,
        )
    )
    assert sem_com.status == "direito_configurado"
    assert sem_com.dias_restantes_opcao is None
    assert any("488/2022" in a for a in sem_com.alertas)


def test_novo_emprego_e_pagamento_integral() -> None:
    extinto = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            meses_contribuicao_titular=36,
            admitido_novo_emprego_com_plano=True,
        )
    )
    assert extinto.status == "nao_aplicavel"
    assert extinto.elegivel_ou_regular is False
    assert extinto.tempo_permanencia_meses is None
    assert any("EXTINÇÃO" in a and "art. 30, § 5º" in a for a in extinto.alertas)

    sem_integral = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            meses_contribuicao_titular=36,
            assume_pagamento_integral=False,
        )
    )
    assert sem_integral.status == "elegivel_com_ressalvas"
    assert sem_integral.elegivel_ou_regular is False
    assert sem_integral.tempo_permanencia_meses == 12
    assert any("integral" in p for p in sem_integral.pendencias)


def test_inadimplencia_limites_59_60_61_e_notificacao() -> None:
    for dias in (59, 60):
        res = avaliar_manutencao_rescisao_ans(
            AvaliarManutencaoRescisaoAnsInput(
                modo="inadimplencia_rescisao",
                tipo_contrato_rescisao="individual_familiar",
                dias_inadimplencia_ultimos_12m=dias,
                notificacao_previa_valida=True,
                notificacao_ate_50_dia=True,
            )
        )
        assert res.status == "atencao_ou_indicio_abusividade"
        assert res.elegivel_ou_regular is False

    coletivo_60 = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            modo="inadimplencia_rescisao",
            tipo_contrato_rescisao="coletivo_adesao",
            dias_inadimplencia_ultimos_12m=60,
        )
    )
    assert coletivo_60.status == "elegivel_com_ressalvas"
    assert any("coletivo por adesão" in a.lower() for a in coletivo_60.alertas)

    sem_notif = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            modo="inadimplencia_rescisao",
            tipo_contrato_rescisao="individual_familiar",
            dias_inadimplencia_ultimos_12m=61,
            notificacao_previa_valida=False,
            notificacao_ate_50_dia=False,
        )
    )
    assert sem_notif.status == "atencao_ou_indicio_abusividade"
    assert sem_notif.elegivel_ou_regular is False
    assert len(sem_notif.pendencias) == 2

    tardia = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            modo="inadimplencia_rescisao",
            tipo_contrato_rescisao="individual_familiar",
            dias_inadimplencia_ultimos_12m=61,
            notificacao_previa_valida=True,
            notificacao_ate_50_dia=False,
        )
    )
    assert tardia.status == "atencao_ou_indicio_abusividade"
    assert tardia.elegivel_ou_regular is False
    assert any("50º" in p for p in tardia.pendencias)

    regular = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            modo="inadimplencia_rescisao",
            tipo_contrato_rescisao="individual_familiar",
            dias_inadimplencia_ultimos_12m=61,
            notificacao_previa_valida=True,
            notificacao_ate_50_dia=True,
        )
    )
    assert regular.status == "regular"
    assert regular.elegivel_ou_regular is True


def test_inadimplencia_stj_tema_1082_bloqueia_rescisao() -> None:
    res = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            modo="inadimplencia_rescisao",
            tipo_contrato_rescisao="coletivo_empresarial",
            dias_inadimplencia_ultimos_12m=90,
            notificacao_previa_valida=True,
            notificacao_ate_50_dia=True,
            em_internacao_ou_tratamento_doenca_grave=True,
        )
    )
    assert res.status == "atencao_ou_indicio_abusividade"
    assert res.elegivel_ou_regular is False
    assert any("Tema 1.082" in a for a in res.alertas)
    assert any("Tema 1.082" in p for p in res.pendencias)


def test_cancelamento_pedido_rn561() -> None:
    ok = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            modo="cancelamento_pedido",
            canal_solicitacao="digital",
            operadora_emitiu_comprovante=True,
            operadora_condicionou_a_quitacao=False,
        )
    )
    assert ok.status == "regular"
    assert ok.elegivel_ou_regular is True
    assert ok.pendencias == []

    irregular = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(
            modo="cancelamento_pedido",
            canal_solicitacao="telefone",
            operadora_emitiu_comprovante=False,
            operadora_condicionou_a_quitacao=True,
        )
    )
    assert irregular.status == "atencao_ou_indicio_abusividade"
    assert irregular.elegivel_ou_regular is False
    assert len(irregular.pendencias) == 2
    assert any("561/2022" in p for p in irregular.pendencias)


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("cpf", "123.456.789-01"),
        ("nome", "Fulano"),
        ("data_nascimento", "1980-01-01"),
        ("numero_protocolo", "202600001"),
        ("numero_contrato", "999888"),
        ("cid", "C50"),
    ],
)
def test_zero_pii_rejects_forbidden_keys(pii_key: str, pii_val: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        AvaliarManutencaoRescisaoAnsInput.model_validate(
            {
                "modo": "demitido_aposentado",
                "meses_contribuicao_titular": 24,
                pii_key: pii_val,
            }
        )


def test_competencia_2027_01_provisional() -> None:
    res = avaliar_manutencao_rescisao_ans(
        AvaliarManutencaoRescisaoAnsInput(meses_contribuicao_titular=36),
        competencia="2027-01",
    )
    assert res.versao_parametros == "2027-01"
    assert res.provisional is True
