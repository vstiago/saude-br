"""Domínio Vacinas: Calendário Nacional de Vacinação (PNI/MS 2026) e exportação .ics Zero-PII."""

from saude_br.vacinas.engine import build_zero_pii_ics, consultar_calendario_vacinal_pni
from saude_br.vacinas.models import (
    CalendarioVacinalInput,
    CalendarioVacinalResult,
    VacinaItem,
)

__all__ = [
    "CalendarioVacinalInput",
    "CalendarioVacinalResult",
    "VacinaItem",
    "build_zero_pii_ics",
    "consultar_calendario_vacinal_pni",
]
