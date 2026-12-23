"""Testes unitários e de fronteira para Importação Excepcional PF (WBS 6.4)."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from pydantic import ValidationError

from saude_br.core.params import load_params
from saude_br.medicamentos import (
    AVISO_ETICO_IMPORTACAO_PF,
    AvaliarImportacaoPfInput,
    avaliar_importacao_excepcional_pf,
)


def test_importacao_medicamento_sem_registro_remessa_com_cp_1439_e_falabr() -> None:
    inp = AvaliarImportacaoPfInput(
        categoria_produto="medicamento_sem_registro",
        modalidade_transporte="remessa_expressa_ou_postal",
        valor_estimado_usd=Decimal("250.50"),
        possui_prescricao_valida=True,
    )
    res = avaliar_importacao_excepcional_pf(inp)
    assert res.status == "regular_checklist_completo"
    assert res.aliquota_zero_ii_aplicavel is True
    assert res.excede_limite_aliquota_zero_ii is False
    assert res.valor_estimado_usd == "US$ 250,50"
    assert res.limite_aliquota_zero_ii_usd == "US$ 10.000,00"
    assert res.status_autorizacao_cannabis == "nao_aplicavel"
    assert res.aviso_etico == AVISO_ETICO_IMPORTACAO_PF
    assert "NÃO é ferramenta médica" in res.aviso_legal

    blob = " ".join(res.alertas) + " " + " ".join(c.resumo for c in res.citacoes)
    assert "RDC ANVISA nº 81/2008" in res.regime_regulatorio
    assert "1.439/2026" in blob
    assert "NÃO está vigente" in blob
    assert "Fala.BR" in blob
    assert "ICMS" in blob
    assert "veterinário" in blob
    assert "suplementos" in blob
    assert "cosméticos" in blob
    assert "[consulta_publica_nao_vigente]" in res.nota_monitoramento_normativo
    assert "1.439/2026" in res.nota_monitoramento_normativo
    assert "07/12/2026\u201304/02/2027" in res.nota_monitoramento_normativo
    assert "RDC ANVISA nº 81/2008 continua vigente" in res.nota_monitoramento_normativo


def test_importacao_controlada_344_exige_autorizacao_previa() -> None:
    sem_aut = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput(
            categoria_produto="substancia_controlada_344",
            modalidade_transporte="remessa_expressa_ou_postal",
            possui_prescricao_valida=True,
            possui_autorizacao_anvisa=False,
        )
    )
    assert sem_aut.status == "atencao_pendencias"
    assert sem_aut.aliquota_zero_ii_aplicavel is None
    assert any("autorização prévia" in p.lower() for p in sem_aut.pendencias)

    com_aut = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput.model_validate(
            {
                "categoria_produto": "substancia_controlada_344",
                "modalidade_transporte": "remessa_expressa_ou_postal",
                "valor_estimado_usd": "100.00",
                "possui_prescricao_valida": True,
                "possui_autorizacao_anvisa": True,
            }
        )
    )
    assert com_aut.status == "regular_checklist_completo"
    assert "Portaria SVS/MS nº 344/1998" in com_aut.regime_regulatorio


def test_importacao_pj_redireciona_para_rdc_488() -> None:
    res = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput.model_validate(
            {
                "categoria_produto": "derivado_cannabis_rdc660",
                "modalidade_transporte": "remessa_expressa_ou_postal",
                "valor_estimado_usd": "500.00",
                "destino_uso": "unidade_saude_pj",
                "possui_prescricao_valida": True,
                "possui_autorizacao_anvisa": True,
                "data_emissao_autorizacao_cannabis": "01/06/2025",
                "data_referencia": "20/12/2026",
            }
        )
    )
    assert res.status == "redirecionar_pj_rdc488"
    assert "RDC ANVISA nº 488/2021" in res.regime_regulatorio
    assert res.aliquota_zero_ii_aplicavel is False
    assert res.excede_limite_aliquota_zero_ii is None
    assert res.status_autorizacao_cannabis == "nao_aplicavel"
    assert any("14/11/2026" in a for a in res.alertas)


def test_importacao_cannabis_validade_2_anos_e_bissexto() -> None:
    # 2024-02-29 + 2 anos => 2026-02-28 (bissexto -> não bissexto)
    vigente = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput.model_validate(
            {
                "categoria_produto": "derivado_cannabis_rdc660",
                "modalidade_transporte": "remessa_expressa_ou_postal",
                "valor_estimado_usd": "300,00",
                "possui_prescricao_valida": True,
                "possui_autorizacao_anvisa": True,
                "data_emissao_autorizacao_cannabis": "29/02/2024",
                "data_referencia": "28/02/2026",
            }
        )
    )
    assert vigente.status == "regular_checklist_completo"
    assert vigente.status_autorizacao_cannabis == "vigente"
    assert vigente.data_emissao_autorizacao_cannabis_iso == "2024-02-29"
    assert vigente.data_validade_autorizacao_cannabis_iso == "2026-02-28"
    assert vigente.dias_restantes_ou_vencidos_cannabis == 0
    assert any("in natura" in a and "flores" in a for a in vigente.alertas)

    expirada = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput.model_validate(
            {
                "categoria_produto": "derivado_cannabis_rdc660",
                "modalidade_transporte": "remessa_expressa_ou_postal",
                "valor_estimado_usd": "300.00",
                "possui_prescricao_valida": True,
                "possui_autorizacao_anvisa": True,
                "data_emissao_autorizacao_cannabis": "2024-02-29",
                "data_referencia": "2026-03-01",
            }
        )
    )
    assert expirada.status == "atencao_pendencias"
    assert expirada.status_autorizacao_cannabis == "expirada"
    assert expirada.data_validade_autorizacao_cannabis_iso == "2026-02-28"
    assert expirada.dias_restantes_ou_vencidos_cannabis == -1

    sem_data = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput(
            categoria_produto="derivado_cannabis_rdc660",
            modalidade_transporte="remessa_expressa_ou_postal",
            possui_prescricao_valida=True,
            possui_autorizacao_anvisa=True,
        )
    )
    assert sem_data.status_autorizacao_cannabis == "sem_data_emissao"

    ausente = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput(
            categoria_produto="derivado_cannabis_rdc660",
            modalidade_transporte="remessa_expressa_ou_postal",
            possui_prescricao_valida=True,
            possui_autorizacao_anvisa=False,
        )
    )
    assert ausente.status_autorizacao_cannabis == "ausente"
    assert ausente.status == "atencao_pendencias"


@pytest.mark.parametrize(
    ("valor", "aplicavel", "excede", "status"),
    [
        ("9999.99", True, False, "regular_checklist_completo"),
        ("10000.00", True, False, "regular_checklist_completo"),
        ("10000,01", False, True, "atencao_pendencias"),
    ],
)
def test_importacao_limite_exato_centavos_usd(
    valor: str,
    aplicavel: bool,
    excede: bool,
    status: str,
) -> None:
    res = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput.model_validate(
            {
                "categoria_produto": "medicamento_sem_registro",
                "modalidade_transporte": "remessa_expressa_ou_postal",
                "valor_estimado_usd": valor,
            }
        )
    )
    assert res.aliquota_zero_ii_aplicavel is aplicavel
    assert res.excede_limite_aliquota_zero_ii is excede
    assert res.status == status


def test_importacao_bagagem_acompanhada_in_rfb_1059() -> None:
    res = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput.model_validate(
            {
                "categoria_produto": "medicamento_sem_registro",
                "modalidade_transporte": "bagagem_acompanhada",
                "valor_estimado_usd": "500.00",
            }
        )
    )
    assert res.aliquota_zero_ii_aplicavel is False
    assert res.excede_limite_aliquota_zero_ii is None
    assert "IN RFB nº 1.059/2010" in res.regime_aduaneiro
    assert any("NÃO se aplica à bagagem acompanhada" in a for a in res.alertas)


@pytest.mark.parametrize(
    "bad_kwargs",
    [
        {"valor_estimado_usd": True},
        {"valor_estimado_usd": 100.5},
        {"valor_estimado_usd": "-1"},
        {"valor_estimado_usd": "-0"},
        {"valor_estimado_usd": "-0.00"},
        {"valor_estimado_usd": Decimal("-0.0")},
        {"valor_estimado_usd": Decimal("NaN")},
        {"valor_estimado_usd": Decimal("Infinity")},
        {"valor_estimado_usd": "1e3"},
        {"valor_estimado_usd": "10.001"},
        {"valor_estimado_usd": "1000000.01"},
        {"valor_estimado_usd": "\u0661\u0660\u0660"},
        {"possui_prescricao_valida": "true"},
        {"possui_autorizacao_anvisa": 1},
        {"data_emissao_autorizacao_cannabis": "2025-02-29", "data_referencia": "2026-01-01"},
        {"data_emissao_autorizacao_cannabis": "01/06/2025"},
        {"data_emissao_autorizacao_cannabis": "2026-12-25", "data_referencia": "2026-12-20"},
        {"data_emissao_autorizacao_cannabis": " 2025-06-01", "data_referencia": "2026-01-01"},
        {"data_emissao_autorizacao_cannabis": "1899-12-31", "data_referencia": "2026-01-01"},
        {"competencia": "2099-99"},
        {"cpf": "123.456.789-01"},
        {"extra_key": "x"},
    ],
)
def test_importacao_validacao_estrita_rejeita_invalidos(bad_kwargs: dict[str, Any]) -> None:
    payload: dict[str, Any] = {
        "categoria_produto": "medicamento_sem_registro",
        "modalidade_transporte": "remessa_expressa_ou_postal",
        **bad_kwargs,
    }
    with pytest.raises((ValidationError, ValueError)):
        AvaliarImportacaoPfInput.model_validate(payload)


def test_importacao_usa_parametros_toml_dinamicos(monkeypatch: pytest.MonkeyPatch) -> None:
    base = load_params("2026-10")
    custom_ip = base.importacao_pf.model_copy(
        update={"validade_autorizacao_cannabis_anos": 3, "limite_aliquota_zero_ii_usd": 5000}
    )
    custom = base.model_copy(update={"importacao_pf": custom_ip})
    monkeypatch.setattr("saude_br.medicamentos.importacao.load_params", lambda _c=None: custom)

    res = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput.model_validate(
            {
                "categoria_produto": "derivado_cannabis_rdc660",
                "modalidade_transporte": "remessa_expressa_ou_postal",
                "valor_estimado_usd": "5000.01",
                "possui_autorizacao_anvisa": True,
                "data_emissao_autorizacao_cannabis": "2024-02-29",
                "data_referencia": "2026-03-01",
            }
        )
    )
    assert res.validade_autorizacao_cannabis_anos == 3
    assert res.data_validade_autorizacao_cannabis_iso == "2027-02-28"
    assert res.status_autorizacao_cannabis == "vigente"
    assert res.limite_aliquota_zero_ii_usd == "US$ 5.000,00"
    assert res.excede_limite_aliquota_zero_ii is True
    assert res.status == "atencao_pendencias"
    rdc660 = next(c for c in res.citacoes if c.norma == "RDC ANVISA nº 660/2022")
    assert "cadastro válido por 3 anos" in rdc660.dispositivo
    assert "2 anos" not in rdc660.dispositivo

    custom_1 = base.model_copy(
        update={
            "importacao_pf": base.importacao_pf.model_copy(
                update={"validade_autorizacao_cannabis_anos": 1}
            )
        }
    )
    monkeypatch.setattr("saude_br.medicamentos.importacao.load_params", lambda _c=None: custom_1)
    res_1 = avaliar_importacao_excepcional_pf(
        AvaliarImportacaoPfInput(
            categoria_produto="derivado_cannabis_rdc660",
            modalidade_transporte="remessa_expressa_ou_postal",
        )
    )
    rdc660_1 = next(c for c in res_1.citacoes if c.norma == "RDC ANVISA nº 660/2022")
    assert "cadastro válido por 1 ano)" in rdc660_1.dispositivo


def test_lista_c5_inclui_nome_e_endereco_paciente() -> None:
    from saude_br.core.params import load_controlados_antimicrobianos

    tbl = load_controlados_antimicrobianos()
    assert "nome e endereço do paciente" in tbl.classes["lista_c5"].exigencia_documental
