"""Testes unitários e Zero-PII do gerador local de requerimentos administrativos."""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, get_args

import pytest
from pydantic import ValidationError

from saude_br.core.params import load_params
from saude_br.paciente import (
    GerarRequerimentoInput,
    TipoModeloRequerimento,
    gerar_requerimento_administrativo,
)

ALL_MODELOS: tuple[TipoModeloRequerimento, ...] = get_args(TipoModeloRequerimento)
PLACEHOLDER_RE = re.compile(r"\[[A-ZÁÀÂÃÉÊÍÓÔÕÚÇ0-9ºª /\-]+\]")


def test_all_six_templates_available_and_valid() -> None:
    assert len(ALL_MODELOS) == 6
    expected_emergency = {"192", "193", "188", "136", "0800 701 9656"}

    for modelo in ALL_MODELOS:
        res = gerar_requerimento_administrativo(GerarRequerimentoInput(tipo_modelo=modelo))
        assert res.tipo_modelo == modelo
        assert res.titulo
        assert res.destinatario_sugerido
        assert res.base_legal
        assert res.texto_modelo
        assert res.checklist_anexos
        assert res.orientacao_envio
        assert res.placeholders_utilizados
        assert res.resumo
        assert res.citacoes
        assert "NÃO é ferramenta médica" in res.aviso_legal
        assert expected_emergency.issubset({c.numero for c in res.canais_emergencia})

        found = set(PLACEHOLDER_RE.findall(res.texto_modelo))
        assert found == set(res.placeholders_utilizados), (
            f"Placeholders divergentes em {modelo}: found={found}, "
            f"listed={set(res.placeholders_utilizados)}"
        )
        # Garante que nenhum CPF/CNS numérico real ou e-mail aparece no texto modelo
        assert not re.search(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b", res.texto_modelo)
        assert not re.search(r"\b\d{11}\b", res.texto_modelo)
        assert not re.search(r"\b\d{3}\s?\d{4}\s?\d{4}\s?\d{4}\b", res.texto_modelo)
        assert "@" not in res.texto_modelo


def test_templates_normative_precision() -> None:
    tfd = gerar_requerimento_administrativo(GerarRequerimentoInput(tipo_modelo="solicitacao_tfd"))
    tfd_blob = " ".join(
        [
            tfd.titulo,
            tfd.base_legal,
            tfd.texto_modelo,
            *tfd.checklist_anexos,
            tfd.orientacao_envio,
            tfd.resumo,
            *(f"{c.norma} {c.dispositivo} {c.resumo}" for c in tfd.citacoes),
        ]
    )
    assert "PRC SAES/MS nº 1/2022" in tfd_blob
    assert "art. 135, § 5º" in tfd_blob
    assert "Portaria SAS/MS nº 55/1999" in tfd_blob
    assert ">= 50 km" in tfd_blob
    assert "Lei nº 15.390/2026" in tfd_blob
    assert "Resolução CIT nº 13/2017" in tfd_blob
    assert "Resolução de Consolidação CIT nº 1/2021" in tfd_blob
    assert "> 50 km" not in tfd_blob
    assert "supera 50 km" not in tfd_blob
    assert "superiores a 50 km" not in tfd_blob

    pront = gerar_requerimento_administrativo(
        GerarRequerimentoInput(tipo_modelo="copia_prontuario_lgpd")
    )
    pront_blob = " ".join(
        [
            pront.titulo,
            pront.base_legal,
            pront.texto_modelo,
            *pront.checklist_anexos,
            pront.resumo,
            *(f"{c.norma} {c.dispositivo} {c.resumo}" for c in pront.citacoes),
        ]
    )
    assert "Recomendação CFM nº 3/2014" in pront_blob
    assert "Resolução CFM nº 1.821/2007" in pront_blob
    assert "Resolução CFM nº 2.217/2018" in pront_blob
    assert "Lei nº 13.787/2018" in pront_blob
    assert "LGPD" in pront_blob
    assert "Parecer CFM" not in pront_blob

    falta = gerar_requerimento_administrativo(
        GerarRequerimentoInput(tipo_modelo="falta_medicamento_sus")
    )
    cit_13460 = [c for c in falta.citacoes if c.norma == "Lei nº 13.460/2017"]
    assert len(cit_13460) == 1
    assert cit_13460[0].dispositivo == "Arts. 13 e 16 — Ouvidoria-Geral do SUS (Disque 136)"


def test_dynamic_ouvidoria_sus_telefone_interpolation(monkeypatch: pytest.MonkeyPatch) -> None:
    base = load_params("2026-10")
    custom = base.model_copy(
        update={
            "falta_sus": base.falta_sus.model_copy(update={"ouvidoria_sus_telefone": "999"}),
        }
    )
    monkeypatch.setattr(
        "saude_br.paciente.requerimentos.load_params",
        lambda competencia=None, reference_date=None: custom,
    )
    res = gerar_requerimento_administrativo(
        GerarRequerimentoInput(tipo_modelo="falta_medicamento_sus")
    )
    blob = " | ".join(
        [
            res.titulo,
            res.destinatario_sugerido,
            res.base_legal,
            res.orientacao_envio,
            res.resumo,
            *(f"{c.dispositivo} {c.resumo}" for c in res.citacoes),
        ]
    )
    assert "999" in blob
    assert "136" not in blob


def test_reference_date_validation() -> None:
    inp = GerarRequerimentoInput(tipo_modelo="nip_ans")
    res = gerar_requerimento_administrativo(inp, reference_date=date(2026, 10, 1))
    assert res.tipo_modelo == "nip_ans"
    with pytest.raises(ValueError, match="date exato"):
        gerar_requerimento_administrativo(inp, reference_date=datetime(2026, 10, 1, 12, 0))
    with pytest.raises(ValueError, match="1900"):
        gerar_requerimento_administrativo(inp, reference_date=date(1800, 1, 1))


@pytest.mark.parametrize("modelo", ALL_MODELOS)
def test_incluir_checklist_anexos_false_returns_empty_list(
    modelo: TipoModeloRequerimento,
) -> None:
    res = gerar_requerimento_administrativo(
        GerarRequerimentoInput(tipo_modelo=modelo, incluir_checklist_anexos=False)
    )
    assert res.checklist_anexos == []
    assert res.texto_modelo


@pytest.mark.parametrize(
    "bad_payload",
    [
        {},
        {"tipo_modelo": "modelo_inexistente"},
        {"tipo_modelo": "nip_ans", "incluir_checklist_anexos": "sim"},
        {"tipo_modelo": "nip_ans", "incluir_checklist_anexos": "true"},
        {"tipo_modelo": "nip_ans", "incluir_checklist_anexos": 1},
        {"tipo_modelo": "nip_ans", "incluir_checklist_anexos": 0},
        {"tipo_modelo": "nip_ans", "incluir_checklist_anexos": None},
        {"tipo_modelo": "nip_ans", "cpf": "123.456.789-01"},
        {"tipo_modelo": "nip_ans", "nome": "Maria Silva"},
        {"tipo_modelo": "nip_ans", "numero_protocolo": "12345"},
        {"tipo_modelo": "nip_ans", "campo_livre": "texto"},
        {"tipo_modelo": "copia_prontuario_lgpd", "prontuario": "PR-123"},
        {"tipo_modelo": "solicitacao_tfd", "data_nascimento": "1990-01-01"},
    ],
)
def test_input_rejects_pii_and_extra_fields(bad_payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        GerarRequerimentoInput.model_validate(bad_payload)
