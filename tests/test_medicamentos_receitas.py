"""Testes unitários do validador administrativo de receitas médicas e controlados."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from saude_br.medicamentos import (
    TipoReceita,
    ValidarReceitaInput,
    validar_receita_administrativa,
)


def test_todos_os_8_tipos_de_receita_regras_principais() -> None:
    expected: dict[TipoReceita, tuple[int | None, bool, bool, int | None, str]] = {
        "simples": (None, False, False, None, "valida"),
        "antimicrobiano": (10, True, True, None, "valida"),
        "controle_especial_c1": (30, True, True, 60, "valida"),
        "notificacao_b1_b2_azul": (30, True, True, 60, "regular_com_ressalvas"),
        "notificacao_a_amarela": (30, True, True, 30, "valida"),
        "retinoide_c2": (30, True, True, 30, "regular_com_ressalvas"),
        "farmacia_popular_geral": (180, False, True, None, "valida"),
        "farmacia_popular_anticoncepcional": (365, False, True, None, "valida"),
    }

    for tipo, (val_dias, retencao, icp, max_trat, status) in expected.items():
        res = validar_receita_administrativa(ValidarReceitaInput(tipo_receita=tipo))
        assert res.tipo_receita == tipo
        assert res.validade_dias == val_dias
        assert res.retencao_via_obrigatoria is retencao
        assert res.exige_assinatura_icp_brasil is icp
        assert res.quantidade_maxima_tratamento_dias == max_trat
        assert res.validade_nacional_outra_uf is True
        assert res.status == status
        assert res.receita_valida is True
        assert res.versao_parametros == "2026-10"
        assert res.provisional is False
        assert "NÃO é ferramenta médica" in res.aviso_legal
        assert {c.numero for c in res.canais_emergencia} >= {
            "192",
            "193",
            "188",
            "136",
            "0800 701 9656",
        }
        assert any("validar.iti.gov.br" in (p.url_oficial or "") for p in res.passos_praticos)
        normas = " | ".join(c.norma for c in res.citacoes)
        assert "344/1998" in normas
        assert "471/2021" in normas
        assert "13.732/2018" in normas
        assert "14.063/2020" in normas


@pytest.mark.parametrize(
    ("tipo", "limite_valido"),
    [
        ("antimicrobiano", 10),
        ("controle_especial_c1", 30),
        ("notificacao_b1_b2_azul", 30),
        ("notificacao_a_amarela", 30),
        ("retinoide_c2", 30),
        ("farmacia_popular_geral", 180),
        ("farmacia_popular_anticoncepcional", 365),
    ],
)
def test_fronteiras_exatas_de_validade(tipo: TipoReceita, limite_valido: int) -> None:
    res_limite = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita=tipo, dias_desde_emissao=limite_valido)
    )
    assert res_limite.receita_valida is True
    assert res_limite.status in ("valida", "regular_com_ressalvas")
    assert res_limite.dias_restantes_ou_vencidos == 0

    res_vencida = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita=tipo, dias_desde_emissao=limite_valido + 1)
    )
    assert res_vencida.receita_valida is False
    assert res_vencida.status == "vencida"
    assert res_vencida.dias_restantes_ou_vencidos == -1
    assert "VENCIDA há 1 dia(s)" in res_vencida.resumo


def test_uso_prolongado_e_anticonvulsivante() -> None:
    res_c1 = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="controle_especial_c1",
            uso_prolongado_ou_anticonvulsivante=True,
        )
    )
    assert res_c1.quantidade_maxima_tratamento_dias == 180
    assert any("180 dias" in c for c in res_c1.criterios_atendidos)

    res_antimicro = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="antimicrobiano",
            uso_prolongado_ou_anticonvulsivante=True,
        )
    )
    assert res_antimicro.quantidade_maxima_tratamento_dias == 90
    assert any("dispensação parcial a cada 30 dias" in c for c in res_antimicro.criterios_atendidos)


def test_formatos_digitais_icp_brasil_e_sem_icp() -> None:
    res_c1_sem_icp = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="controle_especial_c1",
            formato_receita="digital_sem_icp_brasil",
        )
    )
    assert res_c1_sem_icp.status == "formato_invalido"
    assert res_c1_sem_icp.receita_valida is False
    assert any("validar.iti.gov.br" in p for p in res_c1_sem_icp.pendencias)

    res_antimicro_sem_icp = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="antimicrobiano",
            dias_desde_emissao=12,
            formato_receita="digital_sem_icp_brasil",
        )
    )
    assert res_antimicro_sem_icp.status == "formato_invalido"
    assert res_antimicro_sem_icp.receita_valida is False
    assert len(res_antimicro_sem_icp.pendencias) == 2

    res_pfpb_sem_icp = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="farmacia_popular_geral",
            formato_receita="digital_sem_icp_brasil",
        )
    )
    assert res_pfpb_sem_icp.status == "formato_invalido"
    assert res_pfpb_sem_icp.receita_valida is False

    res_simples_sem_icp = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="simples",
            formato_receita="digital_sem_icp_brasil",
        )
    )
    assert res_simples_sem_icp.status == "regular_com_ressalvas"
    assert res_simples_sem_icp.receita_valida is True
    assert any("ICP-Brasil" in a for a in res_simples_sem_icp.alertas)

    for tipo_notif in ("notificacao_a_amarela", "notificacao_b1_b2_azul", "retinoide_c2"):
        res_notif_dig = validar_receita_administrativa(
            ValidarReceitaInput(
                tipo_receita=tipo_notif,
                formato_receita="digital_icp_brasil",
            )
        )
        assert res_notif_dig.status == "regular_com_ressalvas"
        assert res_notif_dig.receita_valida is True
        assert any("SNCR" in a for a in res_notif_dig.alertas)


def test_alertas_especificos_b2_e_c2() -> None:
    res_b = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="notificacao_b1_b2_azul")
    )
    assert any("RDC ANVISA nº 58/2007" in a for a in res_b.alertas)

    res_c2 = validar_receita_administrativa(ValidarReceitaInput(tipo_receita="retinoide_c2"))
    assert any("termo de consentimento pós-informação" in a for a in res_c2.alertas)


def test_uso_em_outra_uf_lei_13732() -> None:
    res = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="notificacao_a_amarela", uso_em_outra_uf=True)
    )
    assert res.validade_nacional_outra_uf is True
    assert res.status == "regular_com_ressalvas"
    assert res.receita_valida is True
    assert any("13.732/2018" in c for c in res.criterios_atendidos)
    assert any("escrituração" in a for a in res.alertas)


def test_calculo_data_limite_utc_e_bissexto() -> None:
    res_antimicro = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="antimicrobiano",
            data_emissao=date(2026, 10, 25),
            dias_desde_emissao=5,
        )
    )
    assert res_antimicro.data_limite_iso == "2026-11-04"
    assert res_antimicro.dias_restantes_ou_vencidos == 5

    res_bissexto = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="farmacia_popular_anticoncepcional",
            data_emissao=date(2028, 2, 29),
            dias_desde_emissao=10,
        )
    )
    assert res_bissexto.data_limite_iso == "2029-02-28"

    res_simples = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="simples",
            data_emissao=date(2026, 10, 25),
        )
    )
    assert res_simples.data_limite_iso is None
    assert res_simples.dias_restantes_ou_vencidos is None


def test_competencia_2027_provisoria() -> None:
    res_comp = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="antimicrobiano"),
        competencia="2027-01",
    )
    assert res_comp.versao_parametros == "2027-01"
    assert res_comp.provisional is True

    res_ref = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="antimicrobiano"),
        reference_date=date(2027, 2, 1),
    )
    assert res_ref.versao_parametros == "2027-01"
    assert res_ref.provisional is True


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("numero_receita", "RX-2026-001"),
        ("crm", "12345-SP"),
        ("cro", "9999-RJ"),
        ("coren", "5555-MG"),
        ("data_nascimento", "1990-01-15"),
        ("cpf", "123.456.789-01"),
        ("cid10", "F32.1"),
        ("nome", "João Silva"),
    ],
)
def test_rejeita_chaves_zero_pii(pii_key: str, pii_val: Any) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        ValidarReceitaInput.model_validate({"tipo_receita": "antimicrobiano", pii_key: pii_val})


def test_rejeita_data_invalida_e_dias_fora_da_faixa() -> None:
    with pytest.raises(ValidationError):
        ValidarReceitaInput.model_validate(
            {"tipo_receita": "antimicrobiano", "data_emissao": "2026-02-30"}
        )
    with pytest.raises(ValidationError):
        ValidarReceitaInput.model_validate(
            {"tipo_receita": "antimicrobiano", "dias_desde_emissao": -1}
        )
    with pytest.raises(ValidationError):
        ValidarReceitaInput.model_validate(
            {"tipo_receita": "antimicrobiano", "dias_desde_emissao": 3651}
        )
