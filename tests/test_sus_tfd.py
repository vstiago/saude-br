"""Testes unitários de elegibilidade ao TFD no SUS (PRC SAES/MS nº 1/2022)."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from saude_br.core.params import load_params
from saude_br.sus import (
    AvaliarTfdSusInput,
    avaliar_tfd_sus,
)


@pytest.mark.parametrize(
    ("distancia", "dist_fmt", "atendida", "status", "elegivel"),
    [
        (Decimal("-0"), "0.00", False, "fora_do_elenco_ou_criterio", False),
        (Decimal("-0.00"), "0.00", False, "fora_do_elenco_ou_criterio", False),
        (Decimal("0"), "0.00", False, "fora_do_elenco_ou_criterio", False),
        (Decimal("49.99"), "49.99", False, "fora_do_elenco_ou_criterio", False),
        (Decimal("49.999"), "49.999", False, "fora_do_elenco_ou_criterio", False),
        (Decimal("50"), "50.00", True, "direito_configurado", True),
        (Decimal("50.00"), "50.00", True, "direito_configurado", True),
        (Decimal("50.000"), "50.00", True, "direito_configurado", True),
        (Decimal("50.001"), "50.001", True, "direito_configurado", True),
        (Decimal("50.01"), "50.01", True, "direito_configurado", True),
        (Decimal("50.1"), "50.10", True, "direito_configurado", True),
        (Decimal("50.1000"), "50.10", True, "direito_configurado", True),
        (Decimal("51"), "51.00", True, "direito_configurado", True),
        (Decimal("10000"), "10000.00", True, "direito_configurado", True),
    ],
)
def test_tfd_distancia_limiar_50km_inclusivo(
    distancia: Decimal,
    dist_fmt: str,
    atendida: bool,
    status: str,
    elegivel: bool,
) -> None:
    res = avaliar_tfd_sus(AvaliarTfdSusInput(distancia_km=distancia))
    assert res.distancia_km == dist_fmt
    assert res.distancia_minima_km == 50
    assert res.distancia_atendida is atendida
    assert res.status == status
    assert res.elegivel is elegivel
    assert res.versao_parametros == "2026-10"
    assert res.provisional is False
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert {"192", "193", "188", "136", "0800 701 9656"}.issubset(
        {c.numero for c in res.canais_emergencia}
    )
    assert any("15.390/2026" in a and "16/04/2027" in a for a in res.alertas)
    if not atendida:
        assert res.beneficios_previstos == []
        assert res.acompanhante_elegivel is False
        assert any("exceç" in a.lower() for a in res.alertas)
        assert any("art. 135, § 5º" in p for p in res.pendencias)
        assert "art. 1º, § 1º" not in res.resumo
        assert "art. 135, § 5º" in res.resumo
        assert "Transporte Sanitário Eletivo" in res.passos_praticos[0].canal
        assert res.passos_praticos[0].url_oficial is not None
        assert "resolucao-consolidacao-cit-01-2021.pdf" in res.passos_praticos[0].url_oficial
        assert any("13/2017" in c.norma for c in res.citacoes)
    else:
        assert any("art. 135, § 5º" in c for c in res.criterios_atendidos)
        assert "art. 1º, § 1º" not in " ".join(
            c for c in res.criterios_atendidos if "Distância" in c
        )
        assert not any("13/2017" in c.norma for c in res.citacoes)


@pytest.mark.parametrize(
    "bad_dist",
    [
        Decimal("-0.01"),
        Decimal("10000.01"),
        Decimal("10001"),
        Decimal("NaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        True,
        False,
        50.01,
        1.0,
        0.0,
        "50abc",
        "",
        "   ",
        "1e2",
        "5E1",
        "5000e-2",
        "1_000",
        "1_0",
        "50.",
        "50,",
        ".5",
        ",5",
        "1.234,56",
        "1,234.56",
        "1.2.3",
        "\u0665\u0660",
        "\uff10",
    ],
)
def test_tfd_rejeita_distancias_invalidas(bad_dist: Any) -> None:
    with pytest.raises(ValidationError):
        AvaliarTfdSusInput.model_validate({"distancia_km": bad_dist})


@pytest.mark.parametrize(
    "field",
    [
        "deslocamento_regiao_metropolitana",
        "meios_tratamento_esgotados_municipio_origem",
        "atendimento_em_unidade_sus_ou_conveniada",
        "possui_agendamento_ou_referencia_sus",
        "necessita_pernoite",
        "necessita_acompanhante",
        "possui_justificativa_medica_acompanhante",
    ],
)
@pytest.mark.parametrize(
    "bad_bool",
    [1, 0, "true", "false", "1", "0", "yes", "no", "on", "off", 1.0, 0.0, None],
)
def test_tfd_rejeita_booleanos_frouxos(field: str, bad_bool: Any) -> None:
    with pytest.raises(ValidationError):
        AvaliarTfdSusInput.model_validate({"distancia_km": "80", field: bad_bool})


def test_tfd_regiao_metropolitana_vedada_sem_cobrancas_tfd() -> None:
    res = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("200"),
            deslocamento_regiao_metropolitana=True,
            necessita_acompanhante=True,
            possui_justificativa_medica_acompanhante=False,
            modal_transporte_indicado="aereo",
        )
    )
    assert res.status == "fora_do_elenco_ou_criterio"
    assert res.elegivel is False
    assert res.distancia_atendida is True
    assert res.acompanhante_elegivel is False
    assert res.beneficios_previstos == []
    assert any("metropolitana" in p.lower() for p in res.pendencias)
    assert any("art. 135, § 5º" in p for p in res.pendencias)
    assert not any("acompanhante" in p.lower() for p in res.pendencias)
    assert not any("laudo tfd" in a.lower() for a in res.alertas)
    assert not any("aéreo" in a.lower() for a in res.alertas)
    assert not any("acompanhante" in d.lower() for d in res.documentos_exigidos)
    assert not any("aéreo" in d.lower() for d in res.documentos_exigidos)
    assert not any("abertura do processo de tfd" in p.acao.lower() for p in res.passos_praticos)
    assert "Transporte Sanitário Eletivo" in res.passos_praticos[0].canal
    assert any("cit nº 13/2017" in a.lower() for a in res.alertas)
    assert "cit nº 13/2017" not in res.resumo.lower()
    assert any("13/2017" in c.norma for c in res.citacoes)
    assert "regiões metropolitanas" in res.resumo

    fora_rm = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("200"),
            deslocamento_regiao_metropolitana=False,
        )
    )
    assert fora_rm.status == "direito_configurado"
    assert fora_rm.elegivel is True
    assert any("fora de região metropolitana" in c.lower() for c in fora_rm.criterios_atendidos)


def test_tfd_atendimento_particular_nao_sus() -> None:
    res = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("120"),
            atendimento_em_unidade_sus_ou_conveniada=False,
            necessita_acompanhante=True,
            possui_justificativa_medica_acompanhante=False,
            modal_transporte_indicado="aereo",
        )
    )
    assert res.status == "fora_do_elenco_ou_criterio"
    assert res.elegivel is False
    assert res.acompanhante_elegivel is False
    assert res.beneficios_previstos == []
    assert any("particular" in p.lower() for p in res.pendencias)
    assert any("art. 135, § 2º" in p for p in res.pendencias)
    assert not any("acompanhante" in p.lower() for p in res.pendencias)
    assert not any("aéreo" in a.lower() for a in res.alertas)
    assert not any("aéreo" in d.lower() for d in res.documentos_exigidos)
    assert "UBS" in res.passos_praticos[0].canal


def test_tfd_meios_nao_esgotados_municipio_origem() -> None:
    res = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("120"),
            meios_tratamento_esgotados_municipio_origem=False,
            necessita_acompanhante=True,
            possui_justificativa_medica_acompanhante=False,
            modal_transporte_indicado="aereo",
        )
    )
    assert res.status == "fora_do_elenco_ou_criterio"
    assert res.elegivel is False
    assert res.acompanhante_elegivel is False
    assert res.beneficios_previstos == []
    assert any("esgotamento" in p.lower() for p in res.pendencias)
    assert any("art. 135, § 1º" in p for p in res.pendencias)
    assert not any("acompanhante" in p.lower() for p in res.pendencias)
    assert not any("aéreo" in a.lower() for a in res.alertas)
    assert "Regulação Municipal" in res.passos_praticos[0].canal


def test_tfd_sem_agendamento_ou_referencia_sus() -> None:
    res = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("85.5"),
            possui_agendamento_ou_referencia_sus=False,
            necessita_acompanhante=True,
            possui_justificativa_medica_acompanhante=True,
        )
    )
    assert res.status == "requer_documentacao"
    assert res.elegivel is False
    assert res.distancia_atendida is True
    assert res.acompanhante_elegivel is False
    assert res.beneficios_previstos == []
    assert not any("acompanhante elegível" in c.lower() for c in res.criterios_atendidos)
    assert any("condicionada à regularização" in c.lower() for c in res.criterios_atendidos)
    assert any("agendamento" in p.lower() for p in res.pendencias)
    assert "obter primeiro" in res.passos_praticos[0].acao.lower()


def test_tfd_bate_volta_vs_pernoite() -> None:
    bate_volta = avaliar_tfd_sus(
        AvaliarTfdSusInput(distancia_km=Decimal("90"), necessita_pernoite=False)
    )
    bv_lines = [b for b in bate_volta.beneficios_previstos if "bate-volta" in b.lower()]
    assert len(bv_lines) == 1
    assert "art. 142" in bv_lines[0]
    assert "portaria sas/ms nº 55/1999" not in bv_lines[0].lower()
    assert not any("pernoite/hospedagem" in b.lower() for b in bate_volta.beneficios_previstos)

    com_pernoite = avaliar_tfd_sus(
        AvaliarTfdSusInput(distancia_km=Decimal("250"), necessita_pernoite=True)
    )
    assert any("com pernoite" in b.lower() for b in com_pernoite.beneficios_previstos)
    assert any("pernoite/hospedagem" in b.lower() for b in com_pernoite.beneficios_previstos)
    assert any("art. 135, § 4º" in b for b in com_pernoite.beneficios_previstos)


def test_tfd_modal_fluvial_e_aereo() -> None:
    fluvial = avaliar_tfd_sus(
        AvaliarTfdSusInput(distancia_km=Decimal("180"), modal_transporte_indicado="fluvial")
    )
    assert any("fluvial" in b.lower() for b in fluvial.beneficios_previstos)
    assert not any("aéreo" in a.lower() for a in fluvial.alertas)

    aereo = avaliar_tfd_sus(
        AvaliarTfdSusInput(distancia_km=Decimal("600"), modal_transporte_indicado="aereo")
    )
    assert aereo.status == "direito_configurado"
    assert aereo.elegivel is True
    assert any("aéreo" in b.lower() for b in aereo.beneficios_previstos)
    assert any("art. 138" in b for b in aereo.beneficios_previstos)
    assert any("aéreo" in a.lower() for a in aereo.alertas)
    assert any("aéreo" in d.lower() for d in aereo.documentos_exigidos)


def test_tfd_acompanhante_com_e_sem_justificativa() -> None:
    com_just = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("150"),
            necessita_pernoite=True,
            necessita_acompanhante=True,
            possui_justificativa_medica_acompanhante=True,
        )
    )
    assert com_just.status == "direito_configurado"
    assert com_just.elegivel is True
    assert com_just.acompanhante_elegivel is True
    assert any("acompanhante" in b.lower() for b in com_just.beneficios_previstos)
    assert any("justificativa médica" in d.lower() for d in com_just.documentos_exigidos)

    sem_just = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("150"),
            necessita_acompanhante=True,
            possui_justificativa_medica_acompanhante=False,
        )
    )
    assert sem_just.status == "direito_configurado"
    assert sem_just.elegivel is True
    assert sem_just.acompanhante_elegivel is False
    assert not any("1 acompanhante" in b.lower() for b in sem_just.beneficios_previstos)
    assert any("art. 7º" in p for p in sem_just.pendencias)
    assert any("60+" in a for a in sem_just.alertas)

    just_sem_flag = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("150"),
            necessita_acompanhante=False,
            possui_justificativa_medica_acompanhante=True,
        )
    )
    assert just_sem_flag.acompanhante_elegivel is False
    assert any("desmarcada" in a.lower() for a in just_sem_flag.alertas)


def test_tfd_competencia_2027_provisoria_e_citacoes_verificadas() -> None:
    res = avaliar_tfd_sus(
        AvaliarTfdSusInput(distancia_km=Decimal("75")),
        reference_date=date(2027, 2, 1),
    )
    assert res.versao_parametros == "2027-01"
    assert res.provisional is True
    assert len(res.passos_praticos) == 3
    canais = " | ".join(p.canal for p in res.passos_praticos)
    assert "SMS/SES" in canais
    assert "136" in canais
    assert "Defensoria" in canais
    normas = " | ".join(c.norma for c in res.citacoes)
    assert "1/2022" in normas
    assert "55/1999" in normas
    assert "8.080/1990" in normas
    assert "15.390/2026" in normas
    assert "13.460/2017" in normas
    urls = " | ".join(c.url_oficial for c in res.citacoes)
    assert "in.gov.br/en/web/dou/-/portaria-de-consolidacao-n-1-de-22-de-fevereiro-de-2022" in urls
    assert "planalto.gov.br/ccivil_03/_ato2023-2026/2026/lei/l15390.htm" in urls


def test_tfd_parametros_dinamicos_e_flags_toml(monkeypatch: pytest.MonkeyPatch) -> None:
    base = load_params("2026-10")
    custom_tfd = base.tfd.model_copy(
        update={
            "distancia_minima_km": 80,
            "exige_esgotamento_meios_origem": False,
            "exige_atendimento_rede_sus": False,
            "ouvidoria_sus_telefone": "999",
        }
    )
    custom_params = base.model_copy(update={"tfd": custom_tfd})
    monkeypatch.setattr("saude_br.sus.tfd.load_params", lambda *a, **kw: custom_params)

    abaixo = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("79.99"),
            meios_tratamento_esgotados_municipio_origem=False,
            atendimento_em_unidade_sus_ou_conveniada=False,
        )
    )
    assert abaixo.distancia_minima_km == 80
    assert abaixo.distancia_atendida is False
    assert abaixo.status == "fora_do_elenco_ou_criterio"
    assert abaixo.elegivel is False
    assert any("80 km" in p for p in abaixo.pendencias)
    assert "80 km" in abaixo.resumo
    assert "50 km" not in abaixo.resumo
    assert "999" in abaixo.passos_praticos[1].canal
    assert "999" in abaixo.passos_praticos[2].documentos_sugeridos[0]
    assert any("Disque 999" in c.dispositivo for c in abaixo.citacoes)
    assert not any("136" in p.canal for p in abaixo.passos_praticos)
    assert not any("136" in c.dispositivo for c in abaixo.citacoes)

    elegivel_flex = avaliar_tfd_sus(
        AvaliarTfdSusInput(
            distancia_km=Decimal("80"),
            meios_tratamento_esgotados_municipio_origem=False,
            atendimento_em_unidade_sus_ou_conveniada=False,
        )
    )
    assert elegivel_flex.status == "direito_configurado"
    assert elegivel_flex.elegivel is True
    assert elegivel_flex.distancia_atendida is True


@pytest.mark.parametrize(
    ("pii_key", "pii_val"),
    [
        ("endereco", "Rua das Flores, 123"),
        ("cns", "700123456789012"),
        ("cpf", "123.456.789-01"),
        ("cid10", "C50.9"),
        ("nome", "Maria Silva"),
        ("data_nascimento", "1985-04-12"),
    ],
)
def test_tfd_rejeita_chaves_pii(pii_key: str, pii_val: str) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        AvaliarTfdSusInput.model_validate({"distancia_km": "80", pii_key: pii_val})


def test_tfd_rejeita_campo_desconhecido() -> None:
    with pytest.raises(ValidationError):
        AvaliarTfdSusInput.model_validate({"distancia_km": "80", "campo_inexistente": True})
