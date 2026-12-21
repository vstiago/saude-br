"""Testes do motor de Medicamentos (busca unificada, PMC por UF e auditor CMED)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from saude_br.medicamentos import (
    AuditarPrecoCmedInput,
    ConsultarMedicamentoInput,
    auditar_preco_cmed,
    consultar_medicamento_unificado,
    resolve_pmc_for_uf,
    search_meds_index,
)
from saude_br.medicamentos.engine import (
    FLAG_FARMACIA_POPULAR,
    FLAG_RENAME_CBAF,
    FLAG_TEM_GENERICO,
    FLAG_TEM_PRECO_CMED,
)

_INDEX = [
    [
        "LOSARTANA POTASSICA",
        "Losartana potássica",
        ["COZAAR", "ARADOIS"],
        "L",
        FLAG_FARMACIA_POPULAR | FLAG_RENAME_CBAF | FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
    ],
    [
        "DIPIRONA SODICA",
        "Dipirona sódica",
        ["NOVALGINA"],
        "D",
        FLAG_RENAME_CBAF | FLAG_TEM_GENERICO,
    ],
]

_SHARDS = {
    "L": {
        "items": {
            "LOSARTANA POTASSICA": {
                "a": [
                    ["LOSARTANA POTASSICA", "Genérico", "123", "EMS", "C9A", "Válido"],
                    ["COZAAR", "Novo", "456", "MSD", "C9A", "Válido"],
                ],
                "c": [
                    [
                        "LOSARTANA",
                        "50 MG",
                        "EMS",
                        "123",
                        1000,
                        {"17": 1665, "18": 1686, "20": 1728, "22": 1772},
                        785,
                        0,
                        0,
                        "Tarja Vermelha",
                    ]
                ],
                "r": [["CBAF", "50 mg", "Anexo I"]],
            }
        }
    }
}


def test_fuzzy_search_and_alias_lookup() -> None:
    hits = search_meds_index("cozaar", _INDEX)
    assert hits and hits[0][1][0] == "LOSARTANA POTASSICA"
    hits_no_accent = search_meds_index("dipirona sodica", _INDEX)
    assert hits_no_accent[0][1][0] == "DIPIRONA SODICA"


def test_resolve_pmc_for_uf_exact_and_nearest() -> None:
    cents_sp, aliq_sp = resolve_pmc_for_uf({"18": 1686, "22": 1772}, "SP")
    assert cents_sp == 1686 and aliq_sp == "18"
    cents_ma, aliq_ma = resolve_pmc_for_uf({"18": 1686, "22": 1772}, "MA")  # MA 23% -> nearest 22%
    assert cents_ma == 1772 and aliq_ma == "22"


def test_consultar_medicamento_unificado_with_shards() -> None:
    res = consultar_medicamento_unificado(
        ConsultarMedicamentoInput(consulta="losartana", uf="RJ"),
        index_items=_INDEX,
        shard_loader=lambda key: _SHARDS.get(key),
    )
    assert res.total_encontrados == 1
    item = res.resultados[0]
    assert item.farmacia_popular_gratuito is True
    assert item.rename_cbaf is True
    assert item.tem_generico is True
    assert item.pmc_uf_brl == "R$ 17,72"
    assert item.pmc_aliquota_usada == "22%"
    assert item.pmvg_0_brl == "R$ 7,85"
    assert "NÃO é ferramenta médica" in res.aviso_legal


def test_auditar_preco_cmed_overprice_and_within() -> None:
    above = auditar_preco_cmed(
        AuditarPrecoCmedInput(consulta="losartana", preco_cobrado=Decimal("20.00"), uf="SP"),
        index_items=_INDEX,
        shard_loader=lambda key: _SHARDS.get(key),
    )
    assert above.status == "acima_do_teto"
    assert above.teto_cmed_brl == "R$ 16,86"
    assert above.diferenca_brl == "R$ 3,14"
    assert above.percentual_acima == "18.62"

    within = auditar_preco_cmed(
        AuditarPrecoCmedInput(consulta="losartana", preco_cobrado=Decimal("15.00"), uf="SP"),
        index_items=_INDEX,
        shard_loader=lambda key: _SHARDS.get(key),
    )
    assert within.status == "dentro_do_teto"


def test_medicamentos_rejects_pii_and_invalid_uf() -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        ConsultarMedicamentoInput.model_validate({"consulta": "losartana", "cns": "123"})
    with pytest.raises(ValidationError, match="UF inválida"):
        ConsultarMedicamentoInput.model_validate({"consulta": "losartana", "uf": "XX"})
