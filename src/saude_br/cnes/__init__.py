"""Domínio CNES: localizador offline da rede pública SUS e habilitações especializadas."""

from saude_br.cnes.engine import (
    FLAG_CNES_CACON_UNACON,
    FLAG_CNES_CER,
    FLAG_CNES_CRIE,
    FLAG_CNES_HEMOCENTRO,
    HABILITACAO_BIT_BY_NAME,
    HABILITACAO_FLAGS,
    MAPA_SEARCH_BASE_URL,
    MAX_HABILITACOES_MASK,
    build_mapa_url,
    buscar_unidades_sus_cnes,
    formatar_cep_cnes,
    haversine_km,
    montar_endereco_completo,
)
from saude_br.cnes.models import (
    CnesCategoria,
    CnesHabilitacao,
    CnesUnidadeItem,
    CnesUnidadesInput,
    CnesUnidadesResult,
)

__all__ = [
    "FLAG_CNES_CACON_UNACON",
    "FLAG_CNES_CER",
    "FLAG_CNES_CRIE",
    "FLAG_CNES_HEMOCENTRO",
    "HABILITACAO_BIT_BY_NAME",
    "HABILITACAO_FLAGS",
    "MAPA_SEARCH_BASE_URL",
    "MAX_HABILITACOES_MASK",
    "CnesCategoria",
    "CnesHabilitacao",
    "CnesUnidadeItem",
    "CnesUnidadesInput",
    "CnesUnidadesResult",
    "build_mapa_url",
    "buscar_unidades_sus_cnes",
    "formatar_cep_cnes",
    "haversine_km",
    "montar_endereco_completo",
]
