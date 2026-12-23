"""Testes unitários e de borda para Filas de Regulação SUS e Doação de Sangue/Medula (WBS 7.4)."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from saude_br.core.params import (
    DoacaoSangueMedulaParams,
    FilasRegulacaoParams,
    load_params,
)
from saude_br.paciente import (
    DoacaoSangueMedulaInput,
    FilaRegulacaoSusInput,
    avaliar_direitos_doacao_sangue_medula,
    avaliar_fila_regulacao_sus,
)


def test_params_filas_and_doacao_loaded_both_competencias() -> None:
    for comp, expected_prov in (("2026-10", False), ("2027-01", True)):
        p = load_params(comp)
        assert p.meta.version == comp
        assert p.meta.provisional is expected_prov
        assert p.filas_regulacao.prazo_lai_dias == 20
        assert p.filas_regulacao.prorrogacao_lai_dias == 10
        assert p.filas_regulacao.prazo_ouvsus_dias == 30
        assert p.filas_regulacao.prorrogacao_ouvsus_dias == 30
        assert "12.527/2011" in p.filas_regulacao.legal_basis
        assert "13.460/2017" in p.filas_regulacao.legal_basis

        ds = p.doacao_sangue_medula
        assert ds.intervalo_sangue_masculino_dias == 60
        assert ds.max_doacoes_ano_masculino == 4
        assert ds.intervalo_sangue_feminino_dias == 90
        assert ds.max_doacoes_ano_feminino == 3
        assert ds.idade_minima_sangue_anos == 16
        assert ds.idade_maxima_primeira_doacao_anos == 60
        assert ds.idade_maxima_sangue_anos == 69
        assert ds.idade_minima_redome_anos == 18
        assert ds.idade_maxima_cadastro_redome_anos == 35
        assert ds.idade_permanencia_redome_anos == 60
        assert ds.folga_clt_dias_por_12_meses == 1
        assert ds.folga_servidor_federal_dias == 1
        assert "11.685" in ds.legal_basis
        assert "ADI 5.543" in ds.legal_basis


def test_params_cross_field_and_strict_validation() -> None:
    with pytest.raises(ValidationError):
        FilasRegulacaoParams(
            prazo_lai_dias=0,
            prorrogacao_lai_dias=10,
            prazo_ouvsus_dias=30,
            prorrogacao_ouvsus_dias=30,
            legal_basis="ok",
        )
    with pytest.raises(ValidationError):
        FilasRegulacaoParams(
            prazo_lai_dias=20,
            prorrogacao_lai_dias=10,
            prazo_ouvsus_dias=30,
            prorrogacao_ouvsus_dias=30,
            legal_basis="   ",
        )

    base_ds: dict[str, Any] = {
        "intervalo_sangue_masculino_dias": 60,
        "max_doacoes_ano_masculino": 4,
        "intervalo_sangue_feminino_dias": 90,
        "max_doacoes_ano_feminino": 3,
        "idade_minima_sangue_anos": 16,
        "idade_maxima_primeira_doacao_anos": 60,
        "idade_maxima_sangue_anos": 69,
        "idade_minima_redome_anos": 18,
        "idade_maxima_cadastro_redome_anos": 35,
        "idade_permanencia_redome_anos": 60,
        "folga_clt_dias_por_12_meses": 1,
        "folga_servidor_federal_dias": 1,
        "legal_basis": "Base normativa válida",
    }
    with pytest.raises(ValidationError, match="intervalo_sangue_masculino_dias"):
        DoacaoSangueMedulaParams(**{**base_ds, "intervalo_sangue_masculino_dias": 91})
    with pytest.raises(ValidationError, match="Idades de sangue"):
        DoacaoSangueMedulaParams(**{**base_ds, "idade_maxima_primeira_doacao_anos": 70})
    with pytest.raises(ValidationError, match="Idades de sangue"):
        DoacaoSangueMedulaParams(**{**base_ds, "idade_minima_sangue_anos": 60})
    with pytest.raises(ValidationError, match="Idades REDOME"):
        DoacaoSangueMedulaParams(**{**base_ds, "idade_maxima_cadastro_redome_anos": 61})
    with pytest.raises(ValidationError, match="Idades REDOME"):
        DoacaoSangueMedulaParams(**{**base_ds, "idade_minima_redome_anos": 36})
    with pytest.raises(ValidationError):
        DoacaoSangueMedulaParams(**{**base_ds, "folga_clt_dias_por_12_meses": True})
    with pytest.raises(ValidationError):
        DoacaoSangueMedulaParams(**{**base_ds, "legal_basis": ""})


@pytest.mark.parametrize(
    ("data_ref", "prorrogado", "expected_total", "expected_limit", "expected_atraso", "expected"),
    [
        ("2026-10-01", False, 20, "2026-10-21", 0, "no_prazo"),
        ("2026-10-21", False, 20, "2026-10-21", 0, "no_prazo"),
        ("2026-10-22", False, 20, "2026-10-21", 1, "vencido"),
        ("2026-10-31", True, 30, "2026-10-31", 0, "no_prazo"),
        ("2026-11-01", True, 30, "2026-10-31", 1, "vencido"),
    ],
)
def test_fila_lai_boundaries(
    data_ref: str,
    prorrogado: bool,
    expected_total: int,
    expected_limit: str,
    expected_atraso: int,
    expected: str,
) -> None:
    res = avaliar_fila_regulacao_sus(
        FilaRegulacaoSusInput(
            competencia="2026-10",
            tipo_demanda="consulta_especializada",
            data_solicitacao_fila="2026-09-01",
            data_protocolo_pedido_info="2026-10-01",
            canal_pedido="lai_esic",
            houve_prorrogacao_justificada=prorrogado,
            data_referencia=data_ref,
        )
    )
    assert res.prazo_lai_total_dias == expected_total
    assert res.data_limite_lai == expected_limit
    assert res.dias_atraso_lai == expected_atraso
    assert res.status_lai == expected
    assert res.status_ouvsus == "nao_aplicavel"
    assert res.data_limite_ouvsus is None
    assert res.dias_atraso_ouvsus is None
    assert res.alerta_oncologia_sus is None
    assert [step.ordem for step in res.escalonamento_administrativo] == [1, 2, 3, 4]


@pytest.mark.parametrize(
    ("data_ref", "prorrogado", "expected_total", "expected_limit", "expected_atraso", "expected"),
    [
        ("2026-10-01", False, 30, "2026-10-31", 0, "no_prazo"),
        ("2026-10-31", False, 30, "2026-10-31", 0, "no_prazo"),
        ("2026-11-01", False, 30, "2026-10-31", 1, "vencido"),
        ("2026-11-30", True, 60, "2026-11-30", 0, "no_prazo"),
        ("2026-12-01", True, 60, "2026-11-30", 1, "vencido"),
    ],
)
def test_fila_ouvsus_boundaries(
    data_ref: str,
    prorrogado: bool,
    expected_total: int,
    expected_limit: str,
    expected_atraso: int,
    expected: str,
) -> None:
    res = avaliar_fila_regulacao_sus(
        FilaRegulacaoSusInput(
            competencia="2026-10",
            tipo_demanda="cirurgia_eletiva",
            data_solicitacao_fila="01/09/2026",
            data_protocolo_pedido_info="01/10/2026",
            canal_pedido="ouvsus_136",
            houve_prorrogacao_justificada=prorrogado,
            data_referencia=data_ref,
        )
    )
    assert res.prazo_ouvsus_total_dias == expected_total
    assert res.data_limite_ouvsus == expected_limit
    assert res.dias_atraso_ouvsus == expected_atraso
    assert res.status_ouvsus == expected
    assert res.status_lai == "nao_aplicavel"
    assert res.dias_na_fila == (date.fromisoformat(data_ref) - date(2026, 9, 1)).days


def test_fila_oncologia_and_nenhum_and_competencia_auto() -> None:
    res = avaliar_fila_regulacao_sus(
        FilaRegulacaoSusInput(
            tipo_demanda="oncologia_suspeita_ou_confirmada",
            canal_pedido="nenhum",
            data_referencia="2027-01-15",
        )
    )
    assert res.competencia == "2027-01"
    assert res.provisional is True
    assert res.dias_na_fila is None
    assert res.status_lai == "nao_aplicavel"
    assert res.status_ouvsus == "nao_aplicavel"
    assert res.prazo_lai_maximo_dias == 30
    assert res.prazo_lai_total_dias is None
    assert res.prazo_ouvsus_maximo_dias == 60
    assert res.prazo_ouvsus_total_dias is None
    assert res.alerta_oncologia_sus is not None
    assert res.alerta_oncologia_sus.prazo_diagnostico_dias == 30
    assert res.alerta_oncologia_sus.prazo_inicio_tratamento_dias == 60
    assert res.alerta_oncologia_sus.filtro_cnes_recomendado == "cacon_unacon"
    normas = [c.norma for c in res.citacoes]
    assert "Lei nº 13.896/2019" in normas
    assert "Lei nº 12.732/2012" in normas


def test_fila_leap_year_and_invalid_inputs() -> None:
    res_leap = avaliar_fila_regulacao_sus(
        FilaRegulacaoSusInput(
            tipo_demanda="exame_diagnostico",
            data_solicitacao_fila="29/02/2024",
            data_protocolo_pedido_info="29/02/2024",
            canal_pedido="lai_esic",
            data_referencia="20/03/2024",
        )
    )
    assert res_leap.dias_na_fila == 20
    assert res_leap.data_limite_lai == "2024-03-20"
    assert res_leap.status_lai == "no_prazo"

    for bad_date in ("31/02/2026", "29/02/2026", "2026-10-01T00:00:00", "2026/10/01"):
        with pytest.raises(ValidationError):
            FilaRegulacaoSusInput(
                tipo_demanda="cirurgia_eletiva",
                data_referencia=bad_date,
            )

    with pytest.raises(ValidationError, match="houve_prorrogacao_justificada"):
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            canal_pedido="nenhum",
            houve_prorrogacao_justificada=True,
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError, match="data_protocolo_pedido_info requer"):
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            canal_pedido="nenhum",
            data_protocolo_pedido_info="2026-10-01",
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError, match="obrigatório"):
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            canal_pedido="lai_esic",
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError, match="posterior"):
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            data_solicitacao_fila="2026-10-20",
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError, match="posterior"):
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            canal_pedido="lai_esic",
            data_protocolo_pedido_info="2026-10-20",
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError, match="controle"):
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            data_referencia="2026-10-15\x85",
        )
    with pytest.raises(ValidationError):
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            houve_prorrogacao_justificada=1,  # type: ignore[arg-type]
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError):
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            data_referencia="2026-10-15",
            extra_field="nope",  # type: ignore[call-arg]
        )
    with pytest.raises(ValueError, match="Competência normativa inválida"):
        avaliar_fila_regulacao_sus(
            FilaRegulacaoSusInput(
                competencia="2099-01",
                tipo_demanda="cirurgia_eletiva",
                data_referencia="2026-10-15",
            )
        )


@pytest.mark.parametrize(
    ("idade", "ja_doou", "expected_status", "expected_auth"),
    [
        (15, False, "menor_idade_administrativa", False),
        (16, False, "elegivel_etariamente", True),
        (17, True, "elegivel_etariamente", True),
        (18, False, "elegivel_etariamente", False),
        (60, False, "elegivel_etariamente", False),
        (60, True, "elegivel_etariamente", False),
        (61, False, "primeira_doacao_acima_limite_etaria", False),
        (61, True, "elegivel_etariamente", False),
        (69, False, "primeira_doacao_acima_limite_etaria", False),
        (69, True, "elegivel_etariamente", False),
        (70, False, "acima_idade_maxima_administrativa", False),
        (70, True, "acima_idade_maxima_administrativa", False),
    ],
)
def test_doacao_sangue_age_boundaries(
    idade: int,
    ja_doou: bool,
    expected_status: str,
    expected_auth: bool,
) -> None:
    res = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            competencia="2026-10",
            categoria_intervalo="masculino",
            idade_anos=idade,
            ja_doou_sangue_antes=ja_doou,
            data_referencia="2026-10-15",
        )
    )
    assert res.sangue.enquadramento_etaria_administrativo == expected_status
    assert res.sangue.requer_autorizacao_responsavel is expected_auth


@pytest.mark.parametrize(
    ("categoria", "ultima", "ref", "expected_next", "expected_ok", "intervalo", "cap"),
    [
        ("masculino", "2026-08-01", "2026-09-29", "2026-09-30", False, 60, 4),
        ("masculino", "2026-08-01", "2026-09-30", "2026-09-30", True, 60, 4),
        ("feminino", "2026-07-01", "2026-09-28", "2026-09-29", False, 90, 3),
        ("feminino", "2026-07-01", "2026-09-29", "2026-09-29", True, 90, 3),
        # Leap year vs non-leap year 60d interval
        ("masculino", "2024-01-01", "2024-03-01", "2024-03-01", True, 60, 4),
        ("masculino", "2026-01-01", "2026-03-01", "2026-03-02", False, 60, 4),
    ],
)
def test_doacao_sangue_intervals_and_leap_years(
    categoria: str,
    ultima: str,
    ref: str,
    expected_next: str,
    expected_ok: bool,
    intervalo: int,
    cap: int,
) -> None:
    res = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            competencia="2026-10",
            categoria_intervalo=categoria,  # type: ignore[arg-type]
            idade_anos=30,
            ja_doou_sangue_antes=True,
            data_ultima_doacao_sangue=ultima,
            doacoes_sangue_ultimos_12_meses=1,
            data_referencia=ref,
        )
    )
    assert res.sangue.intervalo_minimo_dias == intervalo
    assert res.sangue.max_doacoes_12_meses == cap
    assert res.sangue.data_proxima_janela_administrativa == expected_next
    assert res.sangue.janela_intervalo_liberada is expected_ok


@pytest.mark.parametrize(
    ("idade", "cadastrado", "expected"),
    [
        (17, False, "fora_faixa_etaria_cadastro"),
        (18, False, "elegivel_cadastro"),
        (35, False, "elegivel_cadastro"),
        (36, False, "fora_faixa_etaria_cadastro"),
        (36, True, "permanencia_ativa"),
        (60, True, "permanencia_ativa"),
        (61, True, "fora_faixa_etaria_cadastro"),
    ],
)
def test_redome_age_boundaries(idade: int, cadastrado: bool, expected: str) -> None:
    res = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            competencia="2026-10",
            categoria_intervalo="feminino",
            idade_anos=idade,
            ja_cadastrado_redome=cadastrado,
            data_referencia="2026-10-15",
        )
    )
    assert res.medula_ossea_redome.enquadramento_etaria_cadastro == expected
    assert "Lei nº 13.656/2018" in res.medula_ossea_redome.isencao_concurso_federal_referencia


def test_doacao_caps_vinculos_and_notes() -> None:
    res_clt = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=30,
            ja_doou_sangue_antes=True,
            doacoes_sangue_ultimos_12_meses=4,
            vinculo_trabalhista="clt",
            data_referencia="2026-10-15",
        )
    )
    assert res_clt.sangue.doacoes_restantes_12_meses == 0
    assert res_clt.sangue.limite_anual_atingido is True
    assert res_clt.direitos_trabalhistas.folga_dias_por_12_meses == 1
    assert "473, IV" in res_clt.direitos_trabalhistas.base_legal_folga
    assert res_clt.filtro_cnes_recomendado == "hemocentro"
    assert "ADI 5.543" in res_clt.nota_nao_discriminacao_adi_5543
    assert "[em_transicao]" in res_clt.nota_transicao_normativa_2026
    assert "11.685" in res_clt.nota_transicao_normativa_2026
    assert "em período de transição" in res_clt.nota_transicao_normativa_2026
    assert "ZERO triagem clínica" in res_clt.aviso_nao_medico

    res_fed = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            categoria_intervalo="feminino",
            idade_anos=30,
            ja_doou_sangue_antes=True,
            doacoes_sangue_ultimos_12_meses=2,
            vinculo_trabalhista="servidor_federal",
            data_referencia="2026-10-15",
        )
    )
    assert res_fed.sangue.doacoes_restantes_12_meses == 1
    assert res_fed.sangue.limite_anual_atingido is False
    assert res_fed.direitos_trabalhistas.folga_dias_por_12_meses == 1
    assert "8.112/1990" in res_fed.direitos_trabalhistas.base_legal_folga

    res_outro = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            categoria_intervalo="feminino",
            idade_anos=30,
            vinculo_trabalhista="outro_regime",
            data_referencia="2027-01-10",
        )
    )
    assert res_outro.competencia == "2027-01"
    assert res_outro.direitos_trabalhistas.folga_dias_por_12_meses is None


def test_doacao_invalid_inputs_and_consistency() -> None:
    with pytest.raises(ValidationError, match="ja_doou_sangue_antes=False"):
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=25,
            ja_doou_sangue_antes=False,
            data_ultima_doacao_sangue="2026-08-01",
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError, match="ja_doou_sangue_antes=False"):
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=25,
            ja_doou_sangue_antes=False,
            doacoes_sangue_ultimos_12_meses=1,
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError, match="posterior"):
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=25,
            ja_doou_sangue_antes=True,
            data_ultima_doacao_sangue="2026-10-20",
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError):
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=True,
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError):
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=25.0,  # type: ignore[arg-type]
            data_referencia="2026-10-15",
        )
    with pytest.raises(ValidationError, match="controle"):
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=25,
            data_referencia="2026-10-15\x85",
        )
    with pytest.raises(ValueError, match="Competência normativa inválida"):
        avaliar_direitos_doacao_sangue_medula(
            DoacaoSangueMedulaInput(
                competencia="2099-01",
                categoria_intervalo="masculino",
                idade_anos=25,
                data_referencia="2026-10-15",
            )
        )


def test_engines_read_params_dynamically(monkeypatch: pytest.MonkeyPatch) -> None:
    base = load_params("2026-10")
    custom_filas = base.filas_regulacao.model_copy(
        update={
            "prazo_lai_dias": 15,
            "prorrogacao_lai_dias": 5,
            "prazo_ouvsus_dias": 25,
            "prorrogacao_ouvsus_dias": 10,
        }
    )
    custom_doacao = base.doacao_sangue_medula.model_copy(
        update={
            "intervalo_sangue_masculino_dias": 45,
            "max_doacoes_ano_masculino": 5,
            "idade_permanencia_redome_anos": 65,
            "folga_clt_dias_por_12_meses": 2,
        }
    )
    custom_bundle = base.model_copy(
        update={
            "filas_regulacao": custom_filas,
            "doacao_sangue_medula": custom_doacao,
        }
    )
    monkeypatch.setattr(
        "saude_br.paciente.filas_doacao.load_params",
        lambda *_a, **_kw: custom_bundle,
    )

    res_f = avaliar_fila_regulacao_sus(
        FilaRegulacaoSusInput(
            tipo_demanda="consulta_especializada",
            canal_pedido="lai_esic",
            data_protocolo_pedido_info="2026-10-01",
            houve_prorrogacao_justificada=True,
            data_referencia="2026-10-22",
        )
    )
    assert res_f.prazo_lai_dias == 15
    assert res_f.prorrogacao_lai_dias == 5
    assert res_f.prazo_lai_maximo_dias == 20
    assert res_f.prazo_lai_total_dias == 20
    assert res_f.dias_atraso_lai == 1
    assert res_f.prazo_ouvsus_dias == 25
    assert res_f.prazo_ouvsus_maximo_dias == 35
    assert res_f.prazo_ouvsus_total_dias is None
    assert "por igual período" not in next(
        c.resumo for c in res_f.citacoes if "13.460/2017" in c.norma
    )
    assert "por até +10 dias" in next(c.resumo for c in res_f.citacoes if "13.460/2017" in c.norma)

    res_d = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=64,
            ja_doou_sangue_antes=True,
            data_ultima_doacao_sangue="2026-09-01",
            doacoes_sangue_ultimos_12_meses=2,
            ja_cadastrado_redome=True,
            vinculo_trabalhista="clt",
            data_referencia="2026-10-16",
        )
    )
    assert res_d.sangue.intervalo_minimo_dias == 45
    assert res_d.sangue.max_doacoes_12_meses == 5
    assert res_d.sangue.doacoes_restantes_12_meses == 3
    assert res_d.sangue.janela_intervalo_liberada is True
    assert res_d.medula_ossea_redome.enquadramento_etaria_cadastro == "permanencia_ativa"
    assert res_d.direitos_trabalhistas.folga_dias_por_12_meses == 2
    assert "2 dias" in res_d.direitos_trabalhistas.observacao

    # Testa singular com 1 dia de prorrogação
    singular_filas = base.filas_regulacao.model_copy(
        update={
            "prazo_lai_dias": 1,
            "prorrogacao_lai_dias": 1,
            "prazo_ouvsus_dias": 1,
            "prorrogacao_ouvsus_dias": 1,
        }
    )
    monkeypatch.setattr(
        "saude_br.paciente.filas_doacao.load_params",
        lambda *_a, **_kw: base.model_copy(update={"filas_regulacao": singular_filas}),
    )
    res_sing = avaliar_fila_regulacao_sus(
        FilaRegulacaoSusInput(
            tipo_demanda="consulta_especializada",
            canal_pedido="nenhum",
            data_referencia="2026-10-15",
        )
    )
    assert "1 dia" in res_sing.escalonamento_administrativo[1].acao
    assert "1 dias" not in res_sing.escalonamento_administrativo[1].acao
    assert "por até +1 dia" in next(c.resumo for c in res_sing.citacoes if "13.460/2017" in c.norma)


def test_round1_regressions_mapping_bom_365d_and_ineligible_age() -> None:
    from types import MappingProxyType

    # MAJOR #1: MappingProxyType rejeita C1 \x85 e \n antes de str_strip_whitespace
    for bad_ref in ("2026-10-15\x85", "2026-10-15\n", "2026-10-15\r"):
        with pytest.raises(ValidationError, match="controle"):
            FilaRegulacaoSusInput.model_validate(
                MappingProxyType(
                    {
                        "tipo_demanda": "cirurgia_eletiva",
                        "data_referencia": bad_ref,
                    }
                )
            )
        with pytest.raises(ValidationError, match="controle"):
            DoacaoSangueMedulaInput.model_validate(
                MappingProxyType(
                    {
                        "categoria_intervalo": "masculino",
                        "idade_anos": 30,
                        "data_referencia": bad_ref,
                    }
                )
            )

    # MAJOR #3: U+FEFF (BOM) rejeitado em data_referencia e competencia
    with pytest.raises(ValidationError, match="controle"):
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            data_referencia="\ufeff2026-10-15",
        )
    with pytest.raises(ValidationError, match="controle"):
        FilaRegulacaoSusInput(
            competencia="\ufeff2026-10",
            tipo_demanda="cirurgia_eletiva",
            data_referencia="2026-10-15",
        )

    # MAJOR #4a: 0 <= (ref - ult).days < 365 exige doacoes_sangue_ultimos_12_meses >= 1
    with pytest.raises(ValidationError, match="últimos 365 dias"):
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=30,
            ja_doou_sangue_antes=True,
            data_ultima_doacao_sangue="2025-10-16",  # 364 dias antes de 2026-10-15
            doacoes_sangue_ultimos_12_meses=0,
            data_referencia="2026-10-15",
        )
    # Fronteira exata: 365 dias permite 0 doações nos últimos 12 meses
    res_365 = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=30,
            ja_doou_sangue_antes=True,
            data_ultima_doacao_sangue="2025-10-15",  # 365 dias antes de 2026-10-15
            doacoes_sangue_ultimos_12_meses=0,
            data_referencia="2026-10-15",
        )
    )
    assert res_365.sangue.janela_intervalo_liberada is True

    # MAJOR #4b: faixa etária inelegível zera doacoes_restantes e anula janela
    res_menor = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=15,
            ja_doou_sangue_antes=False,
            data_referencia="2026-10-15",
        )
    )
    assert res_menor.sangue.enquadramento_etaria_administrativo == "menor_idade_administrativa"
    assert res_menor.sangue.doacoes_restantes_12_meses == 0
    assert res_menor.sangue.data_proxima_janela_administrativa is None
    assert res_menor.sangue.janela_intervalo_liberada is None

    res_prim_61 = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            categoria_intervalo="feminino",
            idade_anos=61,
            ja_doou_sangue_antes=False,
            data_referencia="2026-10-15",
        )
    )
    assert (
        res_prim_61.sangue.enquadramento_etaria_administrativo
        == "primeira_doacao_acima_limite_etaria"
    )
    assert res_prim_61.sangue.doacoes_restantes_12_meses == 0
    assert res_prim_61.sangue.data_proxima_janela_administrativa is None
    assert res_prim_61.sangue.janela_intervalo_liberada is None

    res_70 = avaliar_direitos_doacao_sangue_medula(
        DoacaoSangueMedulaInput(
            categoria_intervalo="masculino",
            idade_anos=70,
            ja_doou_sangue_antes=True,
            data_ultima_doacao_sangue="2026-08-01",
            doacoes_sangue_ultimos_12_meses=1,
            data_referencia="2026-10-15",
        )
    )
    assert res_70.sangue.enquadramento_etaria_administrativo == "acima_idade_maxima_administrativa"
    assert res_70.sangue.doacoes_restantes_12_meses == 0
    assert res_70.sangue.data_proxima_janela_administrativa is None
    assert res_70.sangue.janela_intervalo_liberada is None

    # MINOR #9: pedido geral LAI antes de encaminhamento específico é aceito
    res_geral = avaliar_fila_regulacao_sus(
        FilaRegulacaoSusInput(
            tipo_demanda="cirurgia_eletiva",
            data_solicitacao_fila="2026-10-10",
            data_protocolo_pedido_info="2026-10-01",
            canal_pedido="lai_esic",
            data_referencia="2026-10-15",
        )
    )
    assert res_geral.dias_na_fila == 5
    assert res_geral.status_lai == "no_prazo"
