"""Testes unitários do planejador de cesta de medicamentos (WBS 6.2)."""

from __future__ import annotations

import json
import sqlite3
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from saude_br.medicamentos import (
    AVISO_NAO_SUBSTITUICAO,
    ROTEIRO_CANAL_ORDEM,
    ItemCestaMedicamentoInput,
    PlanejarCestaMedicamentosInput,
    planejar_cesta_medicamentos,
)
from saude_br.medicamentos.engine import (
    FLAG_FARMACIA_POPULAR,
    FLAG_RENAME_CBAF,
    FLAG_RENAME_CEAF,
    FLAG_RENAME_CESAF,
    FLAG_TEM_GENERICO,
    FLAG_TEM_PRECO_CMED,
)

_MIXED_INDEX: list[list[Any]] = [
    [
        "LOSARTANA POTASSICA",
        "Losartana potássica",
        ["COZAAR"],
        "L",
        FLAG_FARMACIA_POPULAR | FLAG_RENAME_CBAF | FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
    ],
    [
        "AMOXICILINA",
        "Amoxicilina",
        ["AMOXIL"],
        "A",
        FLAG_RENAME_CBAF | FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
    ],
    [
        "ADALIMUMABE",
        "Adalimumabe",
        ["HUMIRA"],
        "A",
        FLAG_RENAME_CEAF | FLAG_TEM_PRECO_CMED,
    ],
    [
        "OSELTAMIVIR",
        "Oseltamivir",
        ["TAMIFLU"],
        "O",
        FLAG_RENAME_CESAF | FLAG_TEM_PRECO_CMED,
    ],
    [
        "VAREJO COM GENERICO",
        "Varejo com genérico",
        ["MARCA REF"],
        "V",
        FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
    ],
    [
        "VAREJO SO MARCA",
        "Varejo só marca",
        ["MARCA UNICA"],
        "V",
        FLAG_TEM_PRECO_CMED,
    ],
]

_MIXED_SHARDS: dict[str, dict[str, Any]] = {
    "L": {
        "items": {
            "LOSARTANA POTASSICA": {
                "a": [
                    ["LOSARTANA GEN", "Genérico", "1001", "EMS", "C9A", "Válido"],
                    ["COZAAR", "Novo", "1002", "MSD", "C9A", "Válido"],
                ],
                "c": [
                    [
                        "COZAAR",
                        "50 MG COM X 30",
                        "MSD",
                        "1002",
                        3000,
                        {"17": 4300, "18": 4500, "20": 4700, "20.5": 4750, "22": 4900},
                        2000,
                        0,
                        0,
                        "Tarja Vermelha",
                    ],
                    [
                        "LOSARTANA GEN",
                        "50 MG COM X 30",
                        "EMS",
                        "1001",
                        900,
                        {"17": 1500, "18": 1686, "20": 1728, "20.5": 1750, "22": 1800},
                        700,
                        0,
                        0,
                        "Tarja Vermelha",
                    ],
                    [
                        "LOSARTANA CANCELADO",
                        "50 MG COM X 30",
                        "FAKE",
                        "1999",
                        100,
                        {"18": 500},
                        100,
                        0,
                        0,
                        "Tarja Vermelha",
                    ],
                ],
                "r": [["CBAF", "50 mg", "Anexo I"]],
            }
        }
    },
    "A": {
        "items": {
            "AMOXICILINA": {
                "a": [["AMOXICILINA", "Genérico", "2001", "MEDLEY", "J1C", "Válido"]],
                "c": [
                    [
                        "AMOXIL",
                        "500 MG CAP X 21",
                        "GSK",
                        "2002",
                        2000,
                        {"17": 3100, "18": 3200, "22": 3500},
                        1500,
                        0,
                        0,
                        "Tarja Vermelha",
                    ],
                    [
                        "AMOXICILINA",
                        "500 MG CAP X 21",
                        "MEDLEY",
                        "2001",
                        1000,
                        {"17": 1900, "18": 1999, "22": 2150},
                        900,
                        0,
                        0,
                        "Tarja Vermelha",
                    ],
                ],
                "r": [["CBAF", "500 mg", "Anexo I"]],
            },
            "ADALIMUMABE": {
                "a": [["HUMIRA", "Biológico", "3001", "ABBVIE", "L4A", "Ativo"]],
                "c": [
                    [
                        "HUMIRA",
                        "40 MG SOL INJ",
                        "ABBVIE",
                        "3001",
                        400000,
                        {"18": 500000, "22": 525000},
                        380000,
                        1,
                        1,
                        "Tarja Vermelha",
                    ]
                ],
                "r": [["CEAF", "40 mg", "Anexo III"]],
            },
        }
    },
    "O": {
        "items": {
            "OSELTAMIVIR": {
                "a": [["TAMIFLU", "Novo", "4001", "ROCHE", "J5B", "Válido"]],
                "c": [
                    [
                        "TAMIFLU",
                        "75 MG CAP X 10",
                        "ROCHE",
                        "4001",
                        15000,
                        {"18": 20000, "22": 21000},
                        12000,
                        0,
                        0,
                        "Tarja Vermelha",
                    ]
                ],
                "r": [["CESAF", "75 mg", "Anexo II"]],
            }
        }
    },
    "V": {
        "items": {
            "VAREJO COM GENERICO": {
                "a": [
                    ["GENERICO BETA", "Genérico", "5001", "LAB B", "X1", "Válido"],
                    ["GENERICO ALFA", "Genérico", "5002", "LAB A", "X1", "Válido"],
                    ["MARCA REF", "Novo", "5003", "LAB M", "X1", "Válido"],
                ],
                "c": [
                    [
                        "MARCA REF",
                        "10 MG COM X 30",
                        "LAB M",
                        "5003",
                        2000,
                        {"18": 3000, "22": 3200},
                        1500,
                        0,
                        0,
                        "Tarja Vermelha",
                    ],
                    [
                        "GENERICO BETA",
                        "10 MG COM X 30",
                        "LAB B",
                        "5001",
                        1000,
                        {"18": 1500, "22": 1600},
                        800,
                        0,
                        0,
                        "Tarja Vermelha",
                    ],
                    [
                        "GENERICO ALFA",
                        "10 MG COM X 30",
                        "LAB A",
                        "5002",
                        900,
                        {"18": 1200, "22": 1280},
                        700,
                        0,
                        0,
                        "Tarja Vermelha",
                    ],
                ],
                "r": [],
            },
            "VAREJO SO MARCA": {
                "a": [["MARCA UNICA", "Novo", "6001", "LAB U", "X2", "Válido"]],
                "c": [
                    [
                        "MARCA UNICA",
                        "20 MG COM X 30",
                        "LAB U",
                        "6001",
                        3000,
                        {"18": 4000, "22": 4200},
                        2500,
                        0,
                        0,
                        "Tarja Vermelha",
                    ]
                ],
                "r": [],
            },
        }
    },
}


def test_mixed_basket_all_channels_and_exact_totals() -> None:
    inp = PlanejarCestaMedicamentosInput(
        uf="SP",
        meses_projecao=12,
        itens=[
            ItemCestaMedicamentoInput(consulta="losartana", caixas_por_mes=2),
            ItemCestaMedicamentoInput(consulta="amoxicilina", caixas_por_mes=1),
            ItemCestaMedicamentoInput(consulta="adalimumabe", caixas_por_mes=1),
            ItemCestaMedicamentoInput(consulta="oseltamivir", caixas_por_mes=1),
            ItemCestaMedicamentoInput(consulta="varejo com generico", caixas_por_mes=1),
            ItemCestaMedicamentoInput(consulta="varejo so marca", caixas_por_mes=1),
            ItemCestaMedicamentoInput(consulta="substancia inexistente xyz", caixas_por_mes=1),
        ],
    )
    res = planejar_cesta_medicamentos(
        inp,
        index_items=_MIXED_INDEX,
        shard_loader=lambda key: _MIXED_SHARDS.get(key),
    )

    assert res.uf == "SP"
    assert res.icms_uf_pct == "18.0"
    assert res.cmed_aliquota_coluna == "18"
    assert res.total_itens == 7
    assert res.itens_encontrados == 6
    assert res.itens_nao_encontrados == 1
    assert res.itens_gratuitos_sus_pfpb == 4
    assert res.itens_com_generico == 3
    assert res.itens_sem_generico == 3
    assert res.itens_com_preco_cmed == 6
    assert res.itens_sem_preco_cmed == 1
    assert res.itens_com_preco_pago == 0
    assert res.itens_excluidos_soma_custo == 1
    assert res.base_calculo_economia == "teto_cmed_pmc"

    # Roteiro segue exatamente a ordem determinística especificada
    assert tuple(g.canal for g in res.roteiro_canais) == ROTEIRO_CANAL_ORDEM

    # Multi-canal PFPB + CBAF reporta todos e prioriza PFPB
    los = res.itens[0]
    assert los.canal_principal == "Farmácia Credenciada PFPB"
    assert los.canais_disponiveis == ["Farmácia Credenciada PFPB", "UBS / CBAF"]
    assert los.menor_generico_produto == "LOSARTANA GEN"
    assert los.menor_generico_unitario_brl == "R$ 16,86"
    assert los.pmc_unitario_brl == "R$ 45,00"

    # Totais mensais exatos em centavos:
    # PMC: 4500*2 + 3200 + 500000 + 20000 + 3000 + 4000 = 539200 -> R$ 5.392,00
    # Genérico (fallback PMC onde não há genérico): 1686*2 + 1999 + 500000 + 20000 + 1200 + 4000
    #   = 530571 -> R$ 5.305,71
    # SUS/PFPB (4 gratuitos = 0): 0 + 0 + 0 + 0 + 1200 + 4000 = 5200 -> R$ 52,00
    # Econ genérico: 539200 - 530571 = 8629 -> R$ 86,29
    # Econ SUS/PFPB: 539200 - 5200 = 534000 -> R$ 5.340,00
    assert res.total_mensal_pmc_brl == "R$ 5.392,00"
    assert res.total_projetado_pmc_brl == "R$ 64.704,00"
    assert res.total_mensal_menor_generico_brl == "R$ 5.305,71"
    assert res.total_projetado_menor_generico_brl == "R$ 63.668,52"
    assert res.total_mensal_sus_pfpb_brl == "R$ 52,00"
    assert res.total_projetado_sus_pfpb_brl == "R$ 624,00"
    assert res.economia_mensal_generico_brl == "R$ 86,29"
    assert res.economia_projetada_generico_brl == "R$ 1.035,48"
    assert res.economia_mensal_sus_pfpb_brl == "R$ 5.340,00"
    assert res.economia_projetada_sus_pfpb_brl == "R$ 64.080,00"
    assert res.total_mensal_referencia_pago_brl is None

    # Item não encontrado nunca é tratado como gratuito
    missing = res.itens[6]
    assert missing.status == "nao_encontrado"
    assert missing.custo_mensal_sus_pfpb_brl is None
    assert missing.economia_mensal_sus_pfpb_brl is None

    # Avisos e citações legais obrigatórias
    assert res.aviso_nao_substituicao == AVISO_NAO_SUBSTITUICAO
    assert "NÃO é ferramenta médica" in res.aviso_legal
    assert len(res.canais_emergencia) >= 5
    normas = " | ".join(c.norma for c in res.citacoes)
    assert "CMED/ANVISA" in normas
    assert "6.212/2024" in normas
    assert "6.613/2025" in normas and "12.091/2026" in normas
    assert "9.787/1999" in normas


def test_different_icms_uf_rates_and_nearest_column() -> None:
    for uf, expected_pct, expected_col, expected_pmc, expected_aliq in [
        ("SC", "17.0", "17", "R$ 43,00", "17%"),
        ("SP", "18.0", "18", "R$ 45,00", "18%"),
        ("MG", "18.0", "18", "R$ 45,00", "18%"),
        ("AM", "20.0", "20", "R$ 47,00", "20%"),
        ("AL", "20.5", "20.5", "R$ 47,50", "20.5%"),
        ("RJ", "22.0", "22", "R$ 49,00", "22%"),
        ("MA", "23.0", "23", "R$ 49,00", "22%"),  # nearest column to 23 is 22
    ]:
        res = planejar_cesta_medicamentos(
            PlanejarCestaMedicamentosInput(
                uf=uf,  # type: ignore[arg-type]
                meses_projecao=6,
                itens=[ItemCestaMedicamentoInput(consulta="losartana", caixas_por_mes=1)],
            ),
            index_items=_MIXED_INDEX,
            shard_loader=lambda key: _MIXED_SHARDS.get(key),
        )
        assert res.icms_uf_pct == expected_pct
        assert res.cmed_aliquota_coluna == expected_col
        assert res.itens[0].pmc_unitario_brl == expected_pmc
        assert res.itens[0].pmc_aliquota_usada == expected_aliq


def test_exact_decimal_centavos_no_float_drift() -> None:
    index = [["TESTE FLOAT", "Teste Float", [], "T", FLAG_TEM_PRECO_CMED]]
    shards = {
        "T": {
            "items": {
                "TESTE FLOAT": {
                    "a": [["TESTE", "Novo", "1", "LAB", "X", "Válido"]],
                    "c": [
                        [
                            "TESTE",
                            "10 MG",
                            "LAB",
                            "1",
                            10,
                            {"18": 1999},
                            10,
                            0,
                            0,
                            "Tarja Vermelha",
                        ]
                    ],
                }
            }
        }
    }
    res = planejar_cesta_medicamentos(
        PlanejarCestaMedicamentosInput.model_validate(
            {
                "uf": "SP",
                "meses_projecao": 12,
                "itens": [
                    {
                        "consulta": "teste float",
                        "caixas_por_mes": 3,
                        "preco_referencia_pago_brl": "0,10",
                    },
                    {
                        "consulta": "inexistente",
                        "caixas_por_mes": 1,
                        "preco_referencia_pago_brl": "0.20",
                    },
                ],
            }
        ),
        index_items=index,
        shard_loader=lambda key: shards.get(key),
    )
    # 0.10*3 + 0.20*1 = 0.50 exact; PMC 19.99 * 3 * 12 = 719.64 exact
    assert res.total_mensal_referencia_pago_brl == "R$ 0,50"
    assert res.total_projetado_referencia_pago_brl == "R$ 6,00"
    assert res.total_mensal_pmc_brl == "R$ 59,97"
    assert res.total_projetado_pmc_brl == "R$ 719,64"
    # Item 1 pago (0.10) < PMC (19.99) -> economia = 0.00 (nunca negativa)
    assert res.itens[0].alerta_acima_pmc is False
    assert res.itens[0].economia_mensal_sus_pfpb_brl == "R$ 0,00"


def test_cross_ingredient_never_substituted() -> None:
    index = [
        [
            "LOSARTANA POTASSICA",
            "Losartana potássica",
            [],
            "L",
            FLAG_TEM_PRECO_CMED,
        ],
        [
            "VALSARTANA",
            "Valsartana",
            [],
            "V",
            FLAG_TEM_GENERICO | FLAG_TEM_PRECO_CMED,
        ],
    ]
    shards = {
        "L": {
            "items": {
                "LOSARTANA POTASSICA": {
                    "a": [["COZAAR", "Novo", "10", "MSD", "C9", "Válido"]],
                    "c": [
                        [
                            "COZAAR",
                            "50 MG COM X 30",
                            "MSD",
                            "10",
                            3000,
                            {"18": 4500},
                            2000,
                            0,
                            0,
                            "Tarja Vermelha",
                        ]
                    ],
                }
            }
        },
        "V": {
            "items": {
                "VALSARTANA": {
                    "a": [["VALSARTANA GEN", "Genérico", "20", "EMS", "C9", "Válido"]],
                    "c": [
                        [
                            "VALSARTANA GEN",
                            "50 MG COM X 30",
                            "EMS",
                            "20",
                            500,
                            {"18": 1000},
                            400,
                            0,
                            0,
                            "Tarja Vermelha",
                        ]
                    ],
                }
            }
        },
    }
    res = planejar_cesta_medicamentos(
        PlanejarCestaMedicamentosInput(
            uf="SP",
            itens=[ItemCestaMedicamentoInput(consulta="sartana", caixas_por_mes=1)],
        ),
        index_items=index,
        shard_loader=lambda key: shards.get(key),
    )
    item = res.itens[0]
    assert item.principio_ativo_norm == "LOSARTANA POTASSICA"
    assert item.menor_generico_produto is None
    assert item.menor_generico_unitario_brl is None
    assert item.outros_principios_encontrados == ["Valsartana"]
    assert any("não houve substituição" in obs for obs in item.observacoes)


def test_concentration_matching_and_no_cross_dose_comparison() -> None:
    index = [
        ["LOSARTANA POTASSICA", "Losartana potássica", [], "L", FLAG_TEM_PRECO_CMED],
    ]
    shards = {
        "L": {
            "items": {
                "LOSARTANA POTASSICA": {
                    "a": [["LOSARTANA GEN", "Genérico", "10", "EMS", "C9", "Válido"]],
                    "c": [
                        [
                            "COZAAR",
                            "50 MG COM X 30",
                            "MSD",
                            "11",
                            3000,
                            {"18": 4500},
                            2000,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                        [
                            "LOSARTANA GEN",
                            "100 MG COM X 30",
                            "EMS",
                            "10",
                            1200,
                            {"18": 2200},
                            900,
                            0,
                            0,
                            "Tarja Vermelha",
                        ],
                    ],
                }
            }
        }
    }
    res_50 = planejar_cesta_medicamentos(
        PlanejarCestaMedicamentosInput(
            uf="SP",
            itens=[ItemCestaMedicamentoInput(consulta="losartana 50 mg", caixas_por_mes=1)],
        ),
        index_items=index,
        shard_loader=lambda key: shards.get(key),
    )
    assert res_50.itens[0].apresentacao_correspondencia == "exata_concentracao"
    assert res_50.itens[0].pmc_unitario_brl == "R$ 45,00"
    assert res_50.itens[0].menor_generico_unitario_brl is None

    res_missing_dose = planejar_cesta_medicamentos(
        PlanejarCestaMedicamentosInput(
            uf="SP",
            itens=[ItemCestaMedicamentoInput(consulta="losartana 250 mg", caixas_por_mes=1)],
        ),
        index_items=index,
        shard_loader=lambda key: shards.get(key),
    )
    assert res_missing_dose.itens[0].apresentacao_correspondencia == "concentracao_nao_encontrada"
    assert res_missing_dose.itens[0].pmc_unitario_brl is None


def test_paid_reference_above_equal_below_pmc_and_mixed_base() -> None:
    res = planejar_cesta_medicamentos(
        PlanejarCestaMedicamentosInput.model_validate(
            {
                "uf": "SP",
                "meses_projecao": 12,
                "itens": [
                    {
                        "consulta": "varejo com generico",
                        "caixas_por_mes": 2,
                        "preco_referencia_pago_brl": "35.00",  # acima PMC 30.00
                    },
                    {
                        "consulta": "varejo so marca",
                        "caixas_por_mes": 1,
                        "preco_referencia_pago_brl": "40.00",  # igual PMC 40.00
                    },
                    {
                        "consulta": "amoxicilina",
                        "caixas_por_mes": 1,
                        "preco_referencia_pago_brl": "10,00",  # abaixo genérico 19.99 e PMC 32.00
                    },
                    {
                        "consulta": "losartana",
                        "caixas_por_mes": 1,
                        # sem preco_referencia_pago_brl -> usa PMC 45.00 (misto!)
                    },
                ],
            }
        ),
        index_items=_MIXED_INDEX,
        shard_loader=lambda key: _MIXED_SHARDS.get(key),
    )

    assert res.base_calculo_economia == "misto"
    assert res.itens_com_preco_pago == 3
    assert res.itens_acima_pmc == 1
    assert res.total_mensal_referencia_pago_brl == "R$ 120,00"  # 70 + 40 + 10 (sem losartana!)

    i0, i1, i2, i3 = res.itens
    assert i0.alerta_acima_pmc is True
    assert i0.excesso_unitario_pmc_brl == "R$ 5,00"
    assert i0.excesso_mensal_pmc_brl == "R$ 10,00"
    assert i0.economia_mensal_generico_brl == "R$ 46,00"  # (35 - 12) * 2

    assert i1.alerta_acima_pmc is False
    assert i1.excesso_unitario_pmc_brl is None
    assert i1.economia_mensal_generico_brl == "R$ 0,00"

    assert i2.alerta_acima_pmc is False
    assert i2.economia_mensal_generico_brl == "R$ 0,00"  # clamped, paid 10 < generic 19.99
    assert i2.economia_mensal_sus_pfpb_brl == "R$ 10,00"  # CBAF gratuito

    assert i3.referencia_fonte == "teto_cmed_pmc"
    assert i3.economia_mensal_sus_pfpb_brl == "R$ 45,00"


def test_multichannel_priority_cesaf_over_ceaf() -> None:
    index = [
        ["MULTI SUS", "Multi SUS", [], "M", FLAG_RENAME_CESAF | FLAG_RENAME_CEAF],
        ["MULTI CBAF", "Multi CBAF", [], "M", FLAG_RENAME_CBAF | FLAG_RENAME_CESAF],
    ]
    res = planejar_cesta_medicamentos(
        PlanejarCestaMedicamentosInput(
            uf="SP",
            itens=[
                ItemCestaMedicamentoInput(consulta="multi sus", caixas_por_mes=1),
                ItemCestaMedicamentoInput(consulta="multi cbaf", caixas_por_mes=1),
            ],
        ),
        index_items=index,
    )
    assert res.itens[0].canal_principal == "CESAF"
    assert res.itens[0].canais_disponiveis == ["CESAF", "CEAF / LME"]
    assert res.itens[1].canal_principal == "UBS / CBAF"
    assert res.itens[1].canais_disponiveis == ["UBS / CBAF", "CESAF"]


def test_sqlite_catalog_lookup_with_tipo_produto_and_rename(tmp_path: Path) -> None:
    db_path = tmp_path / "saude.sqlite"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE anvisa_medicamentos (
            nome_produto TEXT, nome_produto_norm TEXT, principio_ativo TEXT,
            principio_ativo_norm TEXT, categoria_regulatoria TEXT, categoria_norm TEXT,
            numero_registro TEXT, situacao_registro TEXT, classe_terapeutica TEXT,
            empresa_detentora TEXT, data_vencimento TEXT
        );
        CREATE TABLE cmed_precos (
            substancia TEXT, substancia_norm TEXT, laboratorio TEXT,
            numero_registro TEXT, ean1 TEXT, produto TEXT, produto_norm TEXT,
            apresentacao TEXT, classe_terapeutica TEXT, tipo_produto TEXT,
            pf_0_cents INTEGER, pmc_json TEXT, pmvg_0_cents INTEGER,
            cap INTEGER, confaz_87 INTEGER, restricao_hospitalar INTEGER, tarja TEXT
        );
        CREATE TABLE rename_itens (
            dcb TEXT, dcb_norm TEXT, apresentacao TEXT, componente TEXT, anexo TEXT
        );
        """
    )
    conn.execute(
        "INSERT INTO cmed_precos VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "Losartana potássica",
            "LOSARTANA POTASSICA",
            "EMS",
            "9999",
            "123",
            "LOSARTANA GEN",
            "LOSARTANA GEN",
            "50 MG COM X 30",
            "C9A",
            "Genérico",
            900,
            json.dumps({"18": 1686}),
            700,
            0,
            0,
            0,
            "Tarja Vermelha",
        ),
    )
    conn.execute(
        "INSERT INTO rename_itens VALUES (?,?,?,?,?)",
        ("Losartana potássica", "LOSARTANA POTASSICA", "50 mg", "CBAF", "Anexo I"),
    )
    conn.commit()
    conn.close()

    res = planejar_cesta_medicamentos(
        PlanejarCestaMedicamentosInput(
            uf="SP",
            itens=[ItemCestaMedicamentoInput(consulta="losartana", caixas_por_mes=2)],
        ),
        sqlite_path=db_path,
    )
    item = res.itens[0]
    assert item.status == "encontrado"
    assert item.farmacia_popular_gratuito is True
    assert item.rename_cbaf is True
    assert item.menor_generico_unitario_brl == "R$ 16,86"
    assert item.economia_mensal_sus_pfpb_brl == "R$ 33,72"


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"uf": "SP", "itens": []},
        {"uf": "SP", "itens": [{"consulta": "losartana", "caixas_por_mes": 1}] * 26},
        {"uf": "XX", "itens": [{"consulta": "losartana", "caixas_por_mes": 1}]},
        {"uf": "sp", "itens": [{"consulta": "losartana", "caixas_por_mes": 1}]},
        {"uf": " SP ", "itens": [{"consulta": "losartana", "caixas_por_mes": 1}]},
        {
            "uf": "SP",
            "meses_projecao": 0,
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1}],
        },
        {
            "uf": "SP",
            "meses_projecao": 25,
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1}],
        },
        {
            "uf": "SP",
            "meses_projecao": True,
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1}],
        },
        {
            "uf": "SP",
            "meses_projecao": 12.0,
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1}],
        },
        {
            "uf": "SP",
            "meses_projecao": None,
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1}],
        },
        {"uf": "SP", "itens": [{"consulta": "a", "caixas_por_mes": 1}]},
        {"uf": "SP", "itens": [{"consulta": "a" * 121, "caixas_por_mes": 1}]},
        {"uf": "SP", "itens": [{"consulta": "losartana\n", "caixas_por_mes": 1}]},
        {"uf": "SP", "itens": [{"consulta": "losartana\x00", "caixas_por_mes": 1}]},
        {"uf": "SP", "itens": [{"consulta": "losartana", "caixas_por_mes": 0}]},
        {"uf": "SP", "itens": [{"consulta": "losartana", "caixas_por_mes": 31}]},
        {"uf": "SP", "itens": [{"consulta": "losartana", "caixas_por_mes": True}]},
        {"uf": "SP", "itens": [{"consulta": "losartana", "caixas_por_mes": 1.5}]},
        {"uf": "SP", "itens": [{"consulta": "losartana", "caixas_por_mes": "2"}]},
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": -1,
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "-0",
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "-0.00",
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": Decimal("-0.00"),
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": 12.5,
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": True,
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": Decimal("NaN"),
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": Decimal("Infinity"),
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "1e2",
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "\u0661\u0660.\u0660\u0660",
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "10.123",
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": Decimal("10.000"),
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "1.234,56",
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": " 10.00",
                }
            ],
        },
        {
            "uf": "SP",
            "itens": [
                {
                    "consulta": "losartana",
                    "caixas_por_mes": 1,
                    "preco_referencia_pago_brl": "1000000.01",
                }
            ],
        },
        {
            "uf": "SP",
            "extra": "nope",
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1}],
        },
        {
            "uf": "SP",
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1, "extra": 1}],
        },
        {
            "uf": "SP",
            "cpf": "123.456.789-01",
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1}],
        },
        {
            "uf": "SP",
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1, "cid10": "I10"}],
        },
        {
            "uf": "SP",
            "itens": [{"consulta": "losartana", "caixas_por_mes": 1, "numero_receita": "RX-1"}],
        },
        {
            "uf": "SP",
            "itens": [{"consulta": "123.456.789-01", "caixas_por_mes": 1}],
        },
    ],
)
def test_validation_rejects_malformed_and_pii_inputs(bad_payload: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        PlanejarCestaMedicamentosInput.model_validate(bad_payload)
