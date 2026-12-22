"""Modelos Pydantic v2 Zero-PII para consulta unificada de medicamentos e auditoria CMED."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, field_validator

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    ActionStep,
    EmergencyChannel,
    LegalCitation,
)
from saude_br.core.params import load_icms_uf
from saude_br.core.zero_pii import StrictZeroPIIModel


class _OutModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _validate_uf(value: str) -> str:
    uf = value.strip().upper()
    valid = set(load_icms_uf().ufs.keys())
    if uf not in valid:
        raise ValueError(f"UF inválida: '{value}'. Informe uma sigla brasileira válida (ex.: SP).")
    return uf


class ConsultarMedicamentoInput(StrictZeroPIIModel):
    """Entrada anônima para busca unificada ANVISA + CMED + RENAME + Farmácia Popular."""

    consulta: str = Field(..., min_length=2, max_length=120)
    uf: str = Field(default="SP", min_length=2, max_length=2)
    limite: int = Field(default=10, ge=1, le=30)

    @field_validator("uf")
    @classmethod
    def _check_uf(cls, value: str) -> str:
        return _validate_uf(value)


class AuditarPrecoCmedInput(StrictZeroPIIModel):
    """Entrada anônima para auditoria de sobrepreço frente ao teto CMED (PMC/PMVG)."""

    consulta: str = Field(..., min_length=2, max_length=120)
    preco_cobrado: Decimal = Field(..., gt=0)
    uf: str = Field(default="SP", min_length=2, max_length=2)
    compra_publica_pmvg: bool = False
    pmc_teto_override: Decimal | None = Field(default=None, gt=0)

    @field_validator("uf")
    @classmethod
    def _check_uf(cls, value: str) -> str:
        return _validate_uf(value)


class MedicamentoMatchItem(_OutModel):
    principio_ativo: str
    principio_ativo_norm: str
    shard_key: str
    score: int
    farmacia_popular_gratuito: bool
    rename_cbaf: bool
    rename_cesaf: bool
    rename_ceaf: bool
    tem_generico: bool
    tem_preco_cmed: bool
    genericos_amostra: list[str] = Field(default_factory=list)
    similares_amostra: list[str] = Field(default_factory=list)
    pmc_uf_brl: str | None = None
    pmc_aliquota_usada: str | None = None
    pmvg_0_brl: str | None = None
    rename_componentes: list[str] = Field(default_factory=list)


class ConsultarMedicamentoResult(_OutModel):
    consulta_normalizada: str
    uf: str
    icms_uf_pct: str
    resultados: list[MedicamentoMatchItem]
    total_encontrados: int
    resumo: str
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


class AuditarPrecoCmedResult(_OutModel):
    status: Literal["dentro_do_teto", "acima_do_teto", "sem_referencia_cmed"]
    consulta_normalizada: str
    uf: str
    tipo_teto: Literal["PMC", "PMVG"]
    aliquota_icms_usada: str | None = None
    preco_cobrado_brl: str
    teto_cmed_brl: str | None = None
    diferenca_brl: str | None = None
    percentual_acima: str | None = None
    resumo: str
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


TipoReceita = Literal[
    "simples",
    "antimicrobiano",
    "controle_especial_c1",
    "notificacao_b1_b2_azul",
    "notificacao_a_amarela",
    "retinoide_c2",
    "farmacia_popular_geral",
    "farmacia_popular_anticoncepcional",
]

FormatoReceita = Literal[
    "fisica",
    "digital_icp_brasil",
    "digital_sem_icp_brasil",
]

StatusValidacaoReceita = Literal[
    "valida",
    "vencida",
    "formato_invalido",
    "regular_com_ressalvas",
]


_STRICT_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MIN_SAFE_YEAR = 1900
_MAX_SAFE_YEAR = 9998


class ValidarReceitaInput(StrictZeroPIIModel):
    """Entrada anônima para validação administrativa de regras e validade de receitas."""

    tipo_receita: TipoReceita = "simples"
    data_emissao: date | None = None
    dias_desde_emissao: StrictInt | None = Field(default=None, ge=0, le=3650)
    formato_receita: FormatoReceita = "fisica"
    uso_em_outra_uf: StrictBool = False
    uso_prolongado_ou_anticonvulsivante: StrictBool = False

    @field_validator("data_emissao", mode="before")
    @classmethod
    def _validate_strict_data_emissao(cls, value: Any) -> date | None:
        if value is None:
            return None
        if isinstance(value, datetime):
            raise ValueError(
                "data_emissao não aceita datetime; use date ou string ISO AAAA-MM-DD."
            )
        if isinstance(value, date):
            parsed = value
        elif isinstance(value, str):
            if not _STRICT_ISO_DATE_RE.fullmatch(value):
                raise ValueError(
                    "data_emissao deve seguir formato ISO estrito AAAA-MM-DD sem espaços extras."
                )
            parsed = date.fromisoformat(value)
        else:
            raise ValueError("data_emissao deve ser date ou string ISO AAAA-MM-DD.")
        if parsed.year < _MIN_SAFE_YEAR or parsed.year > _MAX_SAFE_YEAR:
            raise ValueError(
                f"data_emissao deve estar entre os anos {_MIN_SAFE_YEAR} e {_MAX_SAFE_YEAR}."
            )
        return parsed


class ValidarReceitaResult(_OutModel):
    """Resultado determinístico e estritamente administrativo da validação da receita."""

    status: StatusValidacaoReceita
    tipo_receita: TipoReceita
    receita_valida: bool
    validade_dias: int | None = None
    dias_restantes_ou_vencidos: int | None = None
    data_limite_iso: str | None = None
    quantidade_maxima_tratamento_dias: int | None = None
    retencao_via_obrigatoria: bool
    validade_nacional_outra_uf: bool
    exige_assinatura_icp_brasil: bool
    criterios_atendidos: list[str]
    alertas: list[str]
    pendencias: list[str]
    resumo: str
    passos_praticos: list[ActionStep]
    citacoes: list[LegalCitation]
    versao_parametros: str
    provisional: bool
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


__all__ = [
    "AuditarPrecoCmedInput",
    "AuditarPrecoCmedResult",
    "ConsultarMedicamentoInput",
    "ConsultarMedicamentoResult",
    "FormatoReceita",
    "MedicamentoMatchItem",
    "StatusValidacaoReceita",
    "TipoReceita",
    "ValidarReceitaInput",
    "ValidarReceitaResult",
]
