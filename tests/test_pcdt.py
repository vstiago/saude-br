"""Testes dos checklists documentais de LME/exames por PCDT (estritamente burocrático)."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from saude_br.core.params import load_pcdt_lme_checklists
from saude_br.sus import (
    AcessoRenameFaltaSusInput,
    ConsultarChecklistPcdtInput,
    avaliar_acesso_rename_e_falta_sus,
    consultar_checklist_lme_pcdt,
)


def test_pcdt_toml_catalog_integrity_and_official_sources() -> None:
    catalog = load_pcdt_lme_checklists()
    assert len(catalog.pcdts) == 12
    assert catalog.meta.lme_validade_protocolo_dias == 90
    assert catalog.meta.lme_vigencia_meses == 6
    assert "burocrático" in catalog.meta.aviso_etico.lower()

    slugs = [p.slug for p in catalog.pcdts]
    assert len(slugs) == len(set(slugs))

    for entry in catalog.pcdts:
        assert entry.portaria_oficial.strip()
        assert entry.url_oficial.startswith("https://www.gov.br/conitec/")
        assert entry.documentos_especificos
        assert entry.exames_previstos_protocolo
        assert entry.documentos_renovacao


def test_consultar_checklist_list_all_and_lookup_by_slug() -> None:
    all_res = consultar_checklist_lme_pcdt(ConsultarChecklistPcdtInput())
    assert all_res.total_encontrados == 12
    assert [c.slug for c in all_res.checklists] == sorted(c.slug for c in all_res.checklists)

    asma = consultar_checklist_lme_pcdt(
        ConsultarChecklistPcdtInput(pcdt_slug="asma", tipo_solicitacao="abertura")
    )
    assert asma.total_encontrados == 1
    item = asma.checklists[0]
    assert item.slug == "asma"
    assert "Abertura de protocolo" in item.checklist_imprimivel_texto
    assert "[ ] " in item.checklist_imprimivel_texto
    assert item.portaria_oficial in item.checklist_imprimivel_texto

    dm1 = consultar_checklist_lme_pcdt(
        ConsultarChecklistPcdtInput(
            pcdt_slug="diabetes_melito_tipo_1", tipo_solicitacao="renovacao"
        )
    )
    assert dm1.total_encontrados == 1
    assert "Renovação" in dm1.checklists[0].checklist_imprimivel_texto
    assert "Documentos para renovação:" in dm1.checklists[0].checklist_imprimivel_texto


def test_consultar_checklist_accent_insensitive_search_and_unknown_slug() -> None:
    psoriase = consultar_checklist_lme_pcdt(ConsultarChecklistPcdtInput(consulta="psoriase"))
    assert psoriase.total_encontrados == 1
    assert psoriase.checklists[0].slug == "psoriase"

    alz = consultar_checklist_lme_pcdt(ConsultarChecklistPcdtInput(consulta="ALZHEIMER"))
    assert alz.total_encontrados == 1
    assert alz.checklists[0].slug == "doenca_de_alzheimer"

    missing = consultar_checklist_lme_pcdt(ConsultarChecklistPcdtInput(pcdt_slug="inexistente"))
    assert missing.total_encontrados == 0
    assert missing.checklists == []


def test_avaliar_acesso_rename_attaches_pcdt_checklist_and_citation() -> None:
    res = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(
            componente_suspeito="ceaf_especializado",
            grupo_ceaf="grupo_1a",
            pcdt_slug="artrite_reumatoide",
        )
    )
    assert res.checklist_pcdt is not None
    assert res.checklist_pcdt.slug == "artrite_reumatoide"
    assert any(
        "Artrite Reumatoide" in c.dispositivo or res.checklist_pcdt.portaria_oficial in c.norma
        for c in res.citacoes
    )
    for doc in res.checklist_pcdt.documentos_especificos:
        assert doc in res.documentos_exigidos


@pytest.mark.parametrize(
    "payload",
    [
        {"cpf": "123.456.789-01"},
        {"cns": "700123456789012"},
        {"cid10": "J45"},
        {"numero_lme": "LME-999"},
        {"consulta": "CID-10: J45"},
        {"consulta": "123.456.789-01"},
    ],
)
def test_pcdt_rejects_pii_and_cid(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError, match="Zero-PII"):
        ConsultarChecklistPcdtInput.model_validate(payload)
