"""Testes dos motores Farmácia Popular (41 itens) e RENAME/CEAF/Falta no SUS."""

from __future__ import annotations

from decimal import Decimal

import pytest
from pydantic import ValidationError

from saude_br.sus import (
    AcessoRenameFaltaSusInput,
    FarmaciaPopularInput,
    avaliar_acesso_rename_e_falta_sus,
    avaliar_farmacia_popular,
)


def test_farmacia_popular_tracks() -> None:
    ok_med = avaliar_farmacia_popular(
        FarmaciaPopularInput(indicacao_clinica="hipertensao", dias_desde_emissao_receita=30)
    )
    assert ok_med.status == "direito_configurado"
    assert ok_med.gratuidade_percentual == 100
    assert ok_med.total_itens_gratuitos_programa == 41
    assert len(ok_med.itens_relacionados) == 10

    anti = avaliar_farmacia_popular(
        FarmaciaPopularInput(tipo_solicitacao="anticoncepcional", dias_desde_emissao_receita=300)
    )
    assert anti.elegivel is True
    assert anti.validade_documento_dias == 365

    terc = avaliar_farmacia_popular(
        FarmaciaPopularInput(
            retirada_por_terceiro=True, possui_procuracao_ou_responsavel_legal=False
        )
    )
    assert terc.status == "requer_documentacao"

    dign = avaliar_farmacia_popular(
        FarmaciaPopularInput(
            tipo_solicitacao="dignidade_menstrual",
            pessoa_que_menstrua=True,
            idade=20,
            cadunico_ativo=True,
            renda_familiar_total=Decimal("400.00"),
            numero_membros_familia=2,
            possui_autorizacao_meu_sus=True,
        )
    )
    assert dign.elegivel is True


def test_rename_and_falta_sus_stf_routing() -> None:
    ceaf = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(
            componente_suspeito="ceaf_especializado",
            grupo_ceaf="grupo_1a",
            possui_lme_preenchido=True,
            dias_desde_emissao_lme=20,
            possui_exames_pcdt=True,
            possui_tcle=True,
        )
    )
    assert ceaf.status == "direito_configurado"
    assert ceaf.exige_lme is True
    assert ceaf.lme_valido is True

    # > 210 SM anuais em 2026 (210 * 1621 = 340.410) -> Justiça Federal (SV 60)
    fed = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(
            consta_na_rename=False,
            possui_registro_anvisa=True,
            custo_anual_estimado=Decimal("400000.00"),
            houve_falta_ou_negativa=True,
        )
    )
    assert fed.status == "via_judicial_excepcional"
    assert fed.competencia_judicial_sugerida is not None
    assert "Justiça Federal" in fed.competencia_judicial_sugerida

    tema500 = avaliar_acesso_rename_e_falta_sus(
        AcessoRenameFaltaSusInput(consta_na_rename=False, possui_registro_anvisa=False)
    )
    assert tema500.status == "fora_do_elenco_ou_criterio"
    assert tema500.competencia_judicial_sugerida is not None
    assert "Tema 500" in tema500.competencia_judicial_sugerida

    with pytest.raises(ValidationError, match="Zero-PII"):
        AcessoRenameFaltaSusInput.model_validate({"numero_lme": "12345"})
