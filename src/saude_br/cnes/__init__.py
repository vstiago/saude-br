"""Domínio CNES: localizador offline da rede pública SUS (UBS, UPA, CAPS, CEO, Farmácia)."""

from saude_br.cnes.engine import buscar_unidades_sus_cnes, haversine_km
from saude_br.cnes.models import (
    CnesCategoria,
    CnesUnidadeItem,
    CnesUnidadesInput,
    CnesUnidadesResult,
)

__all__ = [
    "CnesCategoria",
    "CnesUnidadeItem",
    "CnesUnidadesInput",
    "CnesUnidadesResult",
    "buscar_unidades_sus_cnes",
    "haversine_km",
]
