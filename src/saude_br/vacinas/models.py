"""Modelos Pydantic v2 Zero-PII para o Calendário Nacional de Vacinação (PNI/MS 2026)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    EmergencyChannel,
    LegalCitation,
)
from saude_br.core.params import PniGrupo
from saude_br.core.zero_pii import StrictZeroPIIModel


class CalendarioVacinalInput(StrictZeroPIIModel):
    """Entrada anônima por ciclo de vida/grupo (sem nome ou data de nascimento)."""

    grupo: PniGrupo = "adulto"
    gerar_ics: bool = False
    ano_referencia: int = Field(default=2026, ge=2025, le=2035)
    mes_referencia: int = Field(default=1, ge=1, le=12)


class VacinaItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vacina: str
    doencas_protegidas: str
    momento_rotina: str
    doses: str
    mes_offset: int | None = None
    observacao_oficial: str


class CalendarioVacinalResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edicao_pni: str
    grupo: PniGrupo
    vacinas: list[VacinaItem]
    total_vacinas: int
    ics_conteudo: str | None = None
    aviso_pni: str
    resumo: str
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


__all__ = [
    "CalendarioVacinalInput",
    "CalendarioVacinalResult",
    "VacinaItem",
]
