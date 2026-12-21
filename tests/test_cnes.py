"""Testes do localizador offline CNES (shards, CEO tipo 40, quantização 0,01° e Zero-PII)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from saude_br.cnes import CnesUnidadesInput, buscar_unidades_sus_cnes

_SHARD_PI = {
    "uf": "PI",
    "municipios": ["TERESINA", "PARNAIBA"],
    "bairros": ["CENTRO", "FATIMA"],
    "tipos": [
        "Centro de Saúde / Unidade Básica (UBS)",
        "Centro de Especialidades Odontológicas (CEO)",
        "Centro de Atenção Psicossocial (CAPS)",
    ],
    "rows": [
        [
            "1000001",
            "UBS CENTRO",
            1,
            "02",
            0,
            "221100",
            0,
            0,
            "RUA A, 10",
            "64000000",
            "8633330001",
            -5.09,
            -42.80,
        ],
        [
            "1000002",
            "CEO TERESINA",
            4,
            "40",
            1,
            "221100",
            0,
            0,
            "AV B, 20",
            "64000000",
            "8633330002",
            -5.08,
            -42.81,
        ],
        [
            "1000003",
            "CAPS II",
            3,
            "70",
            2,
            "221100",
            0,
            1,
            "RUA C, 30",
            "64001000",
            "8633330003",
            -5.10,
            -42.79,
        ],
    ],
}


def test_cnes_quantizes_coords_to_0_01_deg() -> None:
    inp = CnesUnidadesInput(uf="PI", latitude=-5.089432, longitude=-42.804981, raio_km=5.0)
    assert inp.latitude == -5.09
    assert inp.longitude == -42.8

    res = buscar_unidades_sus_cnes(inp, shard_data=_SHARD_PI)
    assert res.total_encontradas == 3
    assert res.unidades[0].co_cnes == "1000001"
    assert res.precisao_coordenadas is not None


def test_cnes_filter_ceo_and_caps_cvv_alert() -> None:
    ceo = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", categoria="ceo"),
        shard_data=_SHARD_PI,
    )
    assert ceo.total_encontradas == 1
    assert ceo.unidades[0].tp_unidade == "40"
    assert "SAMU 192" in ceo.alerta_emergencia

    caps = buscar_unidades_sus_cnes(
        CnesUnidadesInput(uf="PI", categoria="caps"),
        shard_data=_SHARD_PI,
    )
    assert caps.total_encontradas == 1
    assert "CVV 188" in caps.alerta_emergencia


def test_cnes_validation_and_zero_pii() -> None:
    with pytest.raises(ValidationError, match="juntas"):
        CnesUnidadesInput(uf="PI", latitude=-5.09)
    with pytest.raises(ValidationError, match="Zero-PII"):
        CnesUnidadesInput.model_validate({"uf": "PI", "endereco": "Rua X"})
