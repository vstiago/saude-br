"""Testes de validação das tabelas normativas TOML e sincronismo com web/data/params.json."""

from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest
from pydantic import ValidationError
from scripts.export_web_params import DEFAULT_OUTPUT, render_web_params_json

from saude_br.core.params import (
    MonitoramentoNormativoParams,
    list_competencias,
    load_calendario_pni,
    load_farmacia_popular_elenco,
    load_icms_uf,
    load_params,
)

ALL_UFS = frozenset(
    {
        "AC",
        "AL",
        "AP",
        "AM",
        "BA",
        "CE",
        "DF",
        "ES",
        "GO",
        "MA",
        "MT",
        "MS",
        "MG",
        "PA",
        "PB",
        "PR",
        "PE",
        "PI",
        "RJ",
        "RN",
        "RS",
        "RO",
        "RR",
        "SC",
        "SP",
        "SE",
        "TO",
    }
)


def test_competencias_and_reference_date_selection() -> None:
    versoes = list_competencias()
    assert "2026-10" in versoes
    assert "2027-01" in versoes

    p_2026 = load_params(reference_date=date(2026, 12, 20))
    assert p_2026.meta.version == "2026-10"
    assert p_2026.meta.provisional is False
    assert p_2026.salario_minimo.valor == Decimal("1621.00")
    assert p_2026.ans.teto_reajuste_individual_pct == Decimal("5.11")
    assert p_2026.ans.historico_tetos["2025-2026"] == Decimal("6.06")
    assert len(p_2026.ans.rn563_faixas) == 10
    assert p_2026.ans.rn563_max_razao_10a_1a == Decimal("6.0")

    p_2027 = load_params(reference_date=date(2027, 1, 15))
    assert p_2027.meta.version == "2027-01"
    assert p_2027.meta.provisional is True
    assert p_2027.salario_minimo.valor == Decimal("1743.00")


def test_icms_uf_covers_all_27_states() -> None:
    icms = load_icms_uf()
    assert set(icms.ufs.keys()) == ALL_UFS
    assert icms.ufs["SP"].aliquota_pct == Decimal("18.0")
    assert icms.ufs["RJ"].aliquota_pct == Decimal("22.0")
    assert icms.ufs["MA"].aliquota_pct == Decimal("23.0")
    assert icms.ufs["AL"].aliquota_pct == Decimal("20.5")


def test_farmacia_popular_elenco_has_41_free_items() -> None:
    elenco = load_farmacia_popular_elenco()
    assert elenco.meta.total_itens == 41
    assert len(elenco.itens) == 41
    assert all(item.gratuidade_pct == 100 for item in elenco.itens)
    assert len({item.indicacao for item in elenco.itens}) == 12
    assert len({item.id for item in elenco.itens}) == 41


def test_calendario_pni_has_all_6_groups() -> None:
    pni = load_calendario_pni()
    assert pni.meta.edicao == "2026"
    expected_groups = {
        "crianca",
        "adolescente",
        "adulto",
        "idoso",
        "gestante",
        "povos_indigenas",
    }
    assert set(pni.grupos.keys()) == expected_groups
    assert all(len(items) >= 2 for items in pni.grupos.values())


def test_web_params_json_is_in_sync() -> None:
    assert DEFAULT_OUTPUT.exists(), "Execute scripts/export_web_params.py"
    assert DEFAULT_OUTPUT.read_text(encoding="utf-8") == render_web_params_json()


def test_receitas_c3_c5_glp1_e_monitoramento_normativo() -> None:
    for comp in ("2026-10", "2027-01"):
        p = load_params(comp)
        assert p.receitas.validade_lista_c3_dias == 20
        assert p.receitas.validade_lista_c5_dias == 30
        assert p.receitas.guarda_farmacia_lista_c5_anos == 5
        assert p.receitas.validade_retencao_glp1_dias == 90

        mn = p.monitoramento_normativo
        assert mn.rn_ans_659_2025.status == "vigente"
        assert mn.rn_ans_659_2025.vigencia_inicio == date(2026, 5, 1)
        assert "489/2022" in mn.rn_ans_659_2025.resumo
        assert mn.cp_anvisa_1439_2026.status == "consulta_publica_nao_vigente"
        assert mn.cp_anvisa_1439_2026.publicacao_dou == "30/11/2026"
        assert "07/12/2026\u201304/02/2027" in (mn.cp_anvisa_1439_2026.periodo_contribuicoes or "")
        assert mn.portaria_gm_ms_11685_2026.status == "em_transicao"
        assert mn.pl_5875_2013.status == "projeto_de_lei_em_tramitacao"
        assert mn.pl_1936_2024.status == "projeto_de_lei_em_tramitacao"

    # Garante falha fechada se CP/PL/transição forem marcados como norma vigente.
    base_mn = load_params("2026-10").monitoramento_normativo.model_dump()
    for field_name in (
        "cp_anvisa_1439_2026",
        "portaria_gm_ms_11685_2026",
        "pl_5875_2013",
        "pl_1936_2024",
    ):
        bad = {k: dict(v) for k, v in base_mn.items()}
        bad[field_name]["status"] = "vigente"
        with pytest.raises(ValidationError):
            MonitoramentoNormativoParams.model_validate(bad)

    # Campos opcionais não aceitam strings vazias ou apenas espaços.
    for opt_field in ("data_ato", "publicacao_dou", "periodo_contribuicoes"):
        for blank in ("", "   "):
            bad = {k: dict(v) for k, v in base_mn.items()}
            bad["cp_anvisa_1439_2026"][opt_field] = blank
            with pytest.raises(ValidationError):
                MonitoramentoNormativoParams.model_validate(bad)


def test_normativa_salario_minimo_and_icms_uf_parity() -> None:
    from ecobr_core.normativa import load_federal_normativa
    from ecobr_core.normativa import load_icms_uf as core_load_icms_uf

    assert (
        load_params("2026-10").salario_minimo.valor
        == load_federal_normativa("2026-10").salario_minimo.valor
    )
    assert (
        load_params("2027-01").salario_minimo.valor
        == load_federal_normativa("2027-01").salario_minimo.valor
    )

    local_icms = load_icms_uf().ufs
    core_icms = core_load_icms_uf().ufs
    assert set(local_icms.keys()) == set(core_icms.keys()) == ALL_UFS
    for uf in ALL_UFS:
        assert local_icms[uf].aliquota_pct == core_icms[uf].aliquota_efetiva_pct, uf  # type: ignore[index]
        assert local_icms[uf].cmed_aliquota_coluna == core_icms[uf].cmed_aliquota_coluna, uf  # type: ignore[index]
