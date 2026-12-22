"""Testes unitários e Zero-PII do gerador local de requerimentos administrativos."""

from __future__ import annotations

import re
from typing import Any, get_args

import pytest
from pydantic import ValidationError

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
