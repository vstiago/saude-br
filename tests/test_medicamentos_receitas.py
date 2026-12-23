"""Testes unitários do validador administrativo de receitas médicas e controlados."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

import pytest
from pydantic import ValidationError

from saude_br.core.params import load_params
from saude_br.medicamentos import (
    TipoReceita,
    ValidarReceitaInput,
    validar_receita_administrativa,
)


def test_todos_os_8_tipos_de_receita_regras_principais() -> None:
    expected: dict[TipoReceita, tuple[int | None, bool, bool, int | None, int | None, str]] = {
        "simples": (None, False, False, None, None, "valida"),
        "antimicrobiano": (10, True, True, None, None, "valida"),
        "controle_especial_c1": (30, True, True, 60, None, "valida"),
        "notificacao_b1_b2_azul": (30, True, True, None, None, "regular_com_ressalvas"),
        "notificacao_a_amarela": (30, True, True, 30, None, "valida"),
        "retinoide_c2": (30, True, True, 30, None, "regular_com_ressalvas"),
        "lista_c3": (20, True, True, None, None, "regular_com_ressalvas"),
        "lista_c5": (30, True, True, None, 5, "regular_com_ressalvas"),
        "retencao_glp1": (90, True, True, None, None, "valida"),
        "farmacia_popular_geral": (180, False, True, None, None, "valida"),
        "farmacia_popular_anticoncepcional": (365, False, True, None, None, "valida"),
    }

    for tipo, (val_dias, retencao, icp, max_trat, guarda_anos, status) in expected.items():
        res = validar_receita_administrativa(ValidarReceitaInput(tipo_receita=tipo))
        assert res.tipo_receita == tipo
        assert res.validade_dias == val_dias
        assert res.retencao_via_obrigatoria is retencao
        assert res.exige_assinatura_icp_brasil is icp
        assert res.quantidade_maxima_tratamento_dias == max_trat
        assert res.guarda_farmacia_anos == guarda_anos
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
        # Formato físico não deve incluir passo do Validador ITI.
        assert not any("validar.iti.gov.br" in (p.url_oficial or "") for p in res.passos_praticos)
        assert [p.ordem for p in res.passos_praticos] == [1, 2, 3]
        normas = " | ".join(c.norma for c in res.citacoes)
        assert "344/1998" in normas
        assert "471/2021" in normas
        assert "13.732/2018" in normas
        assert "14.063/2020" in normas
        cit_344 = res.citacoes[0]
        assert cit_344.dispositivo == (
            "Arts. 41, 43, 45, 46, 50, 52 (§ 1º) e 59 (notificações e controle especial)"
        )
        assert "RDC ANVISA nº 58/2007" in cit_344.resumo
        cit_471 = res.citacoes[1]
        assert cit_471.dispositivo == "Arts. 6º e 9º (receita de antimicrobianos)"
        assert "art. 6º" in cit_471.resumo
        assert "art. 9º, § 1º" in cit_471.resumo
        cit_14063 = res.citacoes[3]
        assert cit_14063.dispositivo == (
            "Arts. 13, 14 e 15 (altera Lei nº 5.991/1973, art. 35, §§ 1º a 3º)"
        )
        if tipo == "notificacao_b1_b2_azul":
            assert any("58/2007" in c.norma and "689/2022" in c.norma for c in res.citacoes)
            assert any(
                "anvisa-regulamenta-validade-dos-receituarios-de-anorexigenos" in c.url_oficial
                for c in res.citacoes
            )
        if tipo in ("farmacia_popular_geral", "farmacia_popular_anticoncepcional"):
            assert any("farmacia-popular/legislacao" in c.url_oficial for c in res.citacoes)


@pytest.mark.parametrize(
    ("tipo", "limite_valido"),
    [
        ("antimicrobiano", 10),
        ("controle_especial_c1", 30),
        ("notificacao_b1_b2_azul", 30),
        ("notificacao_a_amarela", 30),
        ("retinoide_c2", 30),
        ("lista_c3", 20),
        ("lista_c5", 30),
        ("retencao_glp1", 90),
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
    assert any(
        "art. 9º, § 1º" in c and "dispensação parcial para cada 30 dias" in c
        for c in res_antimicro.criterios_atendidos
    )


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
    assert any(
        "validar.iti.gov.br" in (p.url_oficial or "") for p in res_c1_sem_icp.passos_praticos
    )
    assert [p.ordem for p in res_c1_sem_icp.passos_praticos] == [1, 2, 3, 4]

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
    assert "VENCIDA há 2 dia(s)" in res_antimicro_sem_icp.resumo
    assert "Profissional Prescritor" in res_antimicro_sem_icp.passos_praticos[0].canal
    assert "também está vencida" in res_antimicro_sem_icp.passos_praticos[0].acao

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
    assert any(
        "validar.iti.gov.br" in (p.url_oficial or "") for p in res_simples_sem_icp.passos_praticos
    )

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
        assert any(
            "validar.iti.gov.br" in (p.url_oficial or "") for p in res_notif_dig.passos_praticos
        )

        res_notif_sem_icp = validar_receita_administrativa(
            ValidarReceitaInput(
                tipo_receita=tipo_notif,
                formato_receita="digital_sem_icp_brasil",
            )
        )
        assert res_notif_sem_icp.status == "formato_invalido"
        assert any("SNCR" in p for p in res_notif_sem_icp.pendencias)
        assert "SNCR" in res_notif_sem_icp.resumo
        assert "SNCR" in res_notif_sem_icp.passos_praticos[0].acao


def test_alertas_especificos_b2_e_c2() -> None:
    res_b = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="notificacao_b1_b2_azul")
    )
    assert res_b.quantidade_maxima_tratamento_dias is None
    assert any("RDC ANVISA nº 58/2007" in a and "689/2022" in a for a in res_b.alertas)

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
    assert any("justificativa do uso" in a for a in res.alertas)

    res_venc = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="notificacao_a_amarela",
            dias_desde_emissao=40,
            uso_em_outra_uf=True,
        )
    )
    assert res_venc.status == "vencida"
    assert any("somente após regularizar com nova receita válida" in a for a in res_venc.alertas)
    assert not any(a.startswith("Uso em outra UF: confirme previamente") for a in res_venc.alertas)
    assert any("justificativa do uso" in a for a in res_venc.alertas)

    res_fmt_outra_uf = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="controle_especial_c1",
            dias_desde_emissao=2,
            formato_receita="digital_sem_icp_brasil",
            uso_em_outra_uf=True,
        )
    )
    assert res_fmt_outra_uf.status == "formato_invalido"
    assert any(
        "somente após regularizar com nova receita válida" in a for a in res_fmt_outra_uf.alertas
    )
    assert not any(
        a.startswith("Uso em outra UF: confirme previamente") for a in res_fmt_outra_uf.alertas
    )


def test_calculo_data_limite_utc_e_bissexto() -> None:
    res_antimicro = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="antimicrobiano",
            data_emissao=date(2026, 10, 25),
            dias_desde_emissao=5,
        ),
        reference_date=date(2026, 10, 30),
    )
    assert res_antimicro.data_limite_iso == "2026-11-04"
    assert res_antimicro.dias_restantes_ou_vencidos == 5

    res_bissexto = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="farmacia_popular_anticoncepcional",
            data_emissao=date(2028, 2, 29),
            dias_desde_emissao=10,
        ),
        competencia="2026-10",
        reference_date=date(2028, 3, 10),
    )
    assert res_bissexto.data_limite_iso == "2029-02-28"

    res_simples = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="simples",
            data_emissao=date(2026, 10, 25),
        ),
        reference_date=date(2026, 10, 25),
    )
    assert res_simples.data_limite_iso is None
    assert res_simples.dias_restantes_ou_vencidos is None


def test_derivacao_e_consistencia_data_emissao_dias_desde_emissao() -> None:
    # Derivação automática a partir de data_emissao (omitindo dias_desde_emissao)
    res_deriv = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="antimicrobiano", data_emissao=date(2020, 1, 1)),
        reference_date=date(2026, 10, 15),
    )
    assert res_deriv.status == "vencida"
    assert res_deriv.data_limite_iso == "2020-01-11"
    assert res_deriv.dias_restantes_ou_vencidos == 10 - (date(2026, 10, 15) - date(2020, 1, 1)).days

    # Sem reference_date, data_emissao + dias_desde_emissao=0 é aceito (sem fallback effective_from)
    res_sem_ref_com_dias = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="antimicrobiano",
            data_emissao=date(2026, 10, 15),
            dias_desde_emissao=0,
        )
    )
    assert res_sem_ref_com_dias.status == "valida"
    assert res_sem_ref_com_dias.dias_restantes_ou_vencidos == 10
    assert res_sem_ref_com_dias.data_limite_iso == "2026-10-25"

    # Sem reference_date e sem dias_desde_emissao, data_emissao é rejeitada
    with pytest.raises(ValueError, match="reference_date"):
        validar_receita_administrativa(
            ValidarReceitaInput(tipo_receita="antimicrobiano", data_emissao=date(2026, 10, 15))
        )

    # Data posterior a effective_from (2026-10-01) com reference_date explícita funciona
    res_dez = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="antimicrobiano", data_emissao=date(2026, 12, 20)),
        reference_date=date(2026, 12, 22),
    )
    assert res_dez.status == "valida"
    assert res_dez.dias_restantes_ou_vencidos == 8

    # Diferença > 3650 dias rejeitada na derivação
    with pytest.raises(ValueError, match="3650"):
        validar_receita_administrativa(
            ValidarReceitaInput(tipo_receita="antimicrobiano", data_emissao=date(2010, 1, 1)),
            reference_date=date(2026, 10, 15),
        )

    # Data futura rejeitada
    with pytest.raises(ValueError, match="futura"):
        validar_receita_administrativa(
            ValidarReceitaInput(tipo_receita="antimicrobiano", data_emissao=date(2030, 1, 1)),
            reference_date=date(2026, 10, 15),
        )

    # Divergência entre data_emissao e dias_desde_emissao rejeitada
    with pytest.raises(ValueError, match="Inconsistência"):
        validar_receita_administrativa(
            ValidarReceitaInput(
                tipo_receita="antimicrobiano",
                data_emissao=date(2020, 1, 1),
                dias_desde_emissao=0,
            ),
            reference_date=date(2026, 10, 15),
        )

    # dias_desde_emissao=None sem data_emissao assume 0
    res_default = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="antimicrobiano", dias_desde_emissao=None)
    )
    assert res_default.dias_restantes_ou_vencidos == 10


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
    for bad_date in (
        "2026-02-30",
        "2026-02-29",
        " 2026-10-25 ",
        "2026-10-25\n",
        "1899-12-31",
        "9999-12-31",
        date(1899, 12, 31),
        date(9999, 12, 31),
        datetime(2026, 10, 25, 12, 0),
        20261025,
        2026.1,
        True,
        False,
    ):
        with pytest.raises(ValidationError):
            ValidarReceitaInput.model_validate(
                {"tipo_receita": "antimicrobiano", "data_emissao": bad_date}
            )
    with pytest.raises(ValidationError):
        ValidarReceitaInput.model_validate(
            {"tipo_receita": "antimicrobiano", "dias_desde_emissao": -1}
        )
    with pytest.raises(ValidationError):
        ValidarReceitaInput.model_validate(
            {"tipo_receita": "antimicrobiano", "dias_desde_emissao": 3651}
        )


def test_capitalizacao_exata_resumo_todos_os_8_tipos() -> None:
    expected_prefixes: dict[TipoReceita, str] = {
        "simples": "Receita simples VÁLIDA",
        "antimicrobiano": "Receita de antimicrobiano VÁLIDA",
        "controle_especial_c1": "Receita de controle especial (Lista C1) VÁLIDA",
        "notificacao_b1_b2_azul": "Notificação de receita B1/B2 (azul) REGULAR COM RESSALVAS",
        "notificacao_a_amarela": "Notificação de receita A (amarela) VÁLIDA",
        "retinoide_c2": (
            "Notificação de receita especial para retinoides (Lista C2) REGULAR COM RESSALVAS"
        ),
        "lista_c3": "Notificação de receita de talidomida (Lista C3) REGULAR COM RESSALVAS",
        "lista_c5": (
            "Receita de controle especial para anabolizantes (Lista C5) REGULAR COM RESSALVAS"
        ),
        "retencao_glp1": "Receita de agonista GLP-1 com retenção VÁLIDA",
        "farmacia_popular_geral": "Receita para Farmácia Popular (geral) VÁLIDA",
        "farmacia_popular_anticoncepcional": (
            "Receita para Farmácia Popular (anticoncepcional) VÁLIDA"
        ),
    }
    for tipo, prefix in expected_prefixes.items():
        res = validar_receita_administrativa(ValidarReceitaInput(tipo_receita=tipo))
        assert res.resumo.startswith(prefix), f"{tipo}: {res.resumo!r}"


def test_max_dias_tratamento_dinamicos_retinoide_c2_b2_e_ouvidoria(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = load_params("2026-10")
    custom_receitas = base.receitas.model_copy(
        update={
            "max_dias_tratamento_retinoide_c2": 45,
            "max_dias_tratamento_lista_b2": 20,
        }
    )
    custom_falta = base.falta_sus.model_copy(update={"ouvidoria_sus_telefone": "0800-TEST"})
    custom = base.model_copy(update={"receitas": custom_receitas, "falta_sus": custom_falta})
    monkeypatch.setattr("saude_br.medicamentos.receitas.load_params", lambda *a, **kw: custom)

    res_c2 = validar_receita_administrativa(ValidarReceitaInput(tipo_receita="retinoide_c2"))
    res_a = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="notificacao_a_amarela")
    )
    res_b = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="notificacao_b1_b2_azul")
    )
    assert res_c2.quantidade_maxima_tratamento_dias == 45
    assert any("45 dias de tratamento" in c for c in res_c2.criterios_atendidos)
    assert res_a.quantidade_maxima_tratamento_dias == 30
    assert res_b.quantidade_maxima_tratamento_dias is None
    assert any("20 dias" in c for c in res_b.criterios_atendidos)
    assert any("0800-TEST" in p.canal for p in res_b.passos_praticos)


def test_citacoes_artigos_especificos_por_lista() -> None:
    res_a = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="notificacao_a_amarela")
    )
    assert any("art. 41" in c and "art. 43" in c for c in res_a.criterios_atendidos)

    res_b = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="notificacao_b1_b2_azul")
    )
    assert any("art. 45" in c and "art. 46" in c for c in res_b.criterios_atendidos)

    res_c1 = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="controle_especial_c1")
    )
    assert any("art. 52, § 1º" in c for c in res_c1.criterios_atendidos)
    assert any("art. 59" in c for c in res_c1.criterios_atendidos)

    res_c2 = validar_receita_administrativa(ValidarReceitaInput(tipo_receita="retinoide_c2"))
    assert any("art. 50" in c for c in res_c2.criterios_atendidos)


@pytest.mark.parametrize(
    "tipo",
    [
        "simples",
        "notificacao_b1_b2_azul",
        "notificacao_a_amarela",
        "retinoide_c2",
        "lista_c3",
        "lista_c5",
        "retencao_glp1",
        "farmacia_popular_geral",
        "farmacia_popular_anticoncepcional",
    ],
)
def test_uso_prolongado_em_tipo_nao_aplicavel_gera_alerta(tipo: TipoReceita) -> None:
    res = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita=tipo, uso_prolongado_ou_anticonvulsivante=True)
    )
    assert res.status == "regular_com_ressalvas"
    assert res.receita_valida is True
    assert any("não altera o prazo de validade" in a for a in res.alertas)


def test_passos_nao_contraditorios_para_receita_vencida_e_formato_invalido() -> None:
    res_venc = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="antimicrobiano", dias_desde_emissao=15)
    )
    assert res_venc.status == "vencida"
    assert res_venc.receita_valida is False
    assert "Profissional Prescritor" in res_venc.passos_praticos[0].canal
    assert "vencida" in res_venc.passos_praticos[0].acao
    assert not any("validar.iti.gov.br" in (p.url_oficial or "") for p in res_venc.passos_praticos)

    res_fmt = validar_receita_administrativa(
        ValidarReceitaInput(
            tipo_receita="controle_especial_c1",
            dias_desde_emissao=2,
            formato_receita="digital_sem_icp_brasil",
        )
    )
    assert res_fmt.status == "formato_invalido"
    assert res_fmt.receita_valida is False
    assert "Profissional Prescritor" in res_fmt.passos_praticos[0].canal
    assert "também está vencida" not in res_fmt.passos_praticos[0].acao
    assert any("validar.iti.gov.br" in (p.url_oficial or "") for p in res_fmt.passos_praticos)


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"dias_desde_emissao": True},
        {"dias_desde_emissao": False},
        {"dias_desde_emissao": "10"},
        {"dias_desde_emissao": 10.0},
        {"dias_desde_emissao": 10.5},
        {"uso_em_outra_uf": 0},
        {"uso_em_outra_uf": 1},
        {"uso_em_outra_uf": "true"},
        {"uso_em_outra_uf": "false"},
        {"uso_prolongado_ou_anticonvulsivante": 0},
        {"uso_prolongado_ou_anticonvulsivante": 1},
        {"uso_prolongado_ou_anticonvulsivante": "true"},
        {"uso_prolongado_ou_anticonvulsivante": "false"},
        {"campo_desconhecido": "valor"},
    ],
)
def test_strict_bool_strict_int_e_extra_forbid(bad_payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ValidarReceitaInput.model_validate(bad_payload)


def test_wbs83_c3_c5_glp1_detalhes_e_zero_hardcode(monkeypatch: pytest.MonkeyPatch) -> None:
    c3 = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="lista_c3", dias_desde_emissao=0)
    )
    assert c3.validade_dias == 20
    assert c3.guarda_farmacia_anos is None
    assert any("RDC ANVISA nº 11/2011" in c.norma for c in c3.citacoes)
    assert any("unidade pública credenciada" in a for a in c3.alertas)
    assert any("Anexo VI" in c for c in c3.criterios_atendidos)

    c5 = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="lista_c5", dias_desde_emissao=0)
    )
    assert c5.validade_dias == 30
    assert c5.guarda_farmacia_anos == 5
    assert any("9.965/2000" in c.norma for c in c5.citacoes)
    assert any("CID" in a and "5 anos" in a for a in c5.alertas)

    glp1 = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="retencao_glp1", dias_desde_emissao=0)
    )
    assert glp1.validade_dias == 90
    assert glp1.guarda_farmacia_anos is None
    assert any("973/2025" in c.norma for c in glp1.citacoes)
    assert any("360/2025" in c.norma for c in glp1.citacoes)
    crit_glp1 = " ".join(glp1.criterios_atendidos)
    assert "2 vias" in crit_glp1
    assert "2ª via" in crit_glp1
    assert "23/06/2025" in crit_glp1
    assert "art. 2º, § 1º" in crit_glp1

    # IN 360/2025 art. 2º: exatamente as 5 substâncias do catálogo (sem exenatida incluída).
    from saude_br.core.params import load_controlados_antimicrobianos

    tbl_glp1 = load_controlados_antimicrobianos().substancias["retencao_glp1"]
    assert len(tbl_glp1) == 5
    for subst in tbl_glp1:
        assert subst.lower() in glp1.criterios_atendidos[0].lower()
    assert "exenatida" not in glp1.criterios_atendidos[0].lower()
    assert "não integra a lista publicada de 5 substâncias" in glp1.criterios_atendidos[1]
    assert "exenatida não consta" in next(
        c.resumo for c in glp1.citacoes if c.norma == "IN ANVISA nº 360/2025"
    )

    # URLs oficiais verificadas (MINOR #4).
    cit_c3 = next(c for c in c3.citacoes if c.norma == "RDC ANVISA nº 11/2011")
    assert cit_c3.url_oficial == (
        "https://www.gov.br/saude/pt-br/assuntos/saude-de-a-a-z/h/hanseniase/talidomida"
    )
    cit_c5 = next(c for c in c5.citacoes if c.norma == "Lei nº 9.965/2000")
    assert cit_c5.url_oficial == (
        "https://portaldalegislacao.presidencia.gov.br/ccivil_03/leis/l9965.htm"
    )
    cit_in360 = next(c for c in glp1.citacoes if c.norma == "IN ANVISA nº 360/2025")
    assert cit_in360.url_oficial == (
        "https://www.gov.br/anvisa/pt-br/assuntos/noticias-anvisa/2025/"
        "entra-em-vigor-norma-que-preve-retencao-de-receita-para-medicamentos-agonistas-glp-1"
    )
    cit_rdc973 = next(c for c in glp1.citacoes if c.norma == "RDC ANVISA nº 973/2025")
    assert cit_rdc973.url_oficial == (
        "https://www.gov.br/anvisa/pt-br/assuntos/medicamentos/controlados"
    )

    # Lista C3 não menciona farmácia privada ou compra em nenhum fluxo (MAJOR #3).
    for fmt in ("fisica", "digital_icp_brasil", "digital_sem_icp_brasil"):
        for outra_uf in (False, True):
            for dias in (0, 25):
                r_c3 = validar_receita_administrativa(
                    ValidarReceitaInput(
                        tipo_receita="lista_c3",
                        formato_receita=fmt,
                        uso_em_outra_uf=outra_uf,
                        dias_desde_emissao=dias,
                    )
                )
                blob_c3 = " ".join(
                    [
                        r_c3.resumo,
                        *r_c3.criterios_atendidos,
                        *r_c3.alertas,
                        *r_c3.pendencias,
                        *(p.canal + " " + p.acao for p in r_c3.passos_praticos),
                    ]
                ).lower()
                assert "farmácia / drogaria" not in blob_c3
                assert "antes da compra" not in blob_c3
                assert "na farmácia" not in blob_c3
                assert "à farmácia" not in blob_c3
                assert "unidade pública credenciada no sus" in blob_c3

    # Monkeypatch garante que nenhum prazo/guarda está hardcoded no motor.
    base = load_params("2026-10")
    custom_receitas = base.receitas.model_copy(
        update={
            "validade_lista_c3_dias": 15,
            "validade_lista_c5_dias": 25,
            "guarda_farmacia_lista_c5_anos": 7,
            "validade_retencao_glp1_dias": 60,
        }
    )
    custom = base.model_copy(update={"receitas": custom_receitas})
    monkeypatch.setattr("saude_br.medicamentos.receitas.load_params", lambda *a, **kw: custom)

    assert (
        validar_receita_administrativa(
            ValidarReceitaInput(tipo_receita="lista_c3", dias_desde_emissao=16)
        ).status
        == "vencida"
    )
    c5_mod = validar_receita_administrativa(
        ValidarReceitaInput(tipo_receita="lista_c5", dias_desde_emissao=25)
    )
    assert c5_mod.validade_dias == 25
    assert c5_mod.guarda_farmacia_anos == 7
    assert c5_mod.receita_valida is True
    assert any("7 anos" in a for a in c5_mod.alertas)
    assert (
        validar_receita_administrativa(
            ValidarReceitaInput(tipo_receita="retencao_glp1", dias_desde_emissao=61)
        ).status
        == "vencida"
    )
