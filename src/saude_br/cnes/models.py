"""Modelos Pydantic v2 Zero-PII para busca offline de unidades SUS no CNES."""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    EmergencyChannel,
    LegalCitation,
)
from saude_br.core.params import load_icms_uf
from saude_br.core.zero_pii import StrictZeroPIIModel

CnesCategoria = Literal[
    "todas",
    "ubs",
    "upa",
    "caps",
    "ceo",
    "farmacia_sus",
    "policlinica",
    "hospital",
    "pronto_socorro",
    "unidade_mista",
]


class CnesUnidadesInput(StrictZeroPIIModel):
    """Entrada anônima para localização de unidades SUS (coordenadas quantizadas em 0,01°)."""

    uf: str | None = Field(default=None, min_length=2, max_length=2)
    codigo_ibge: str | None = Field(default=None, pattern=r"^\d{6,7}$")
    municipio: str | None = Field(default=None, min_length=2, max_length=80)
    categoria: CnesCategoria = "todas"
    busca_nome: str | None = Field(default=None, min_length=2, max_length=80)
    latitude: float | None = Field(default=None, ge=-34.5, le=6.0)
    longitude: float | None = Field(default=None, ge=-74.5, le=-32.0)
    raio_km: float = Field(default=10.0, gt=0.0, le=100.0)
    limite: int = Field(default=15, ge=1, le=50)

    @field_validator("uf", mode="before")
    @classmethod
    def _normalize_uf(cls, value: object) -> str | None:
        if value is None:
            return None
        uf = str(value).strip().upper()
        if not uf:
            return None
        if uf not in load_icms_uf().ufs:
            raise ValueError(f"UF inválida: '{value}'. Informe sigla brasileira válida.")
        return uf

    @model_validator(mode="after")
    def _check_location_and_quantize(self) -> CnesUnidadesInput:
        has_lat = self.latitude is not None
        has_lon = self.longitude is not None
        if has_lat != has_lon:
            raise ValueError("Informe `latitude` e `longitude` juntas, ou omita ambas.")
        if self.uf is None and self.codigo_ibge is None and not has_lat:
            raise ValueError(
                "Informe ao menos `uf`, `codigo_ibge` ou o par aproximado "
                "(`latitude`, `longitude`)."
            )
        if self.latitude is not None and self.longitude is not None:
            # Quantização estrita Zero-PII: ~1,1 km de precisão
            self.latitude = round(self.latitude, 2)
            self.longitude = round(self.longitude, 2)
        return self


class CnesUnidadeItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    co_cnes: str
    nome_fantasia: str
    categoria: str
    tp_unidade: str
    descricao_tipo: str
    uf: str
    codigo_ibge: str
    municipio: str
    bairro: str
    endereco: str
    cep_unidade: str
    telefone_unidade: str
    latitude: float | None = None
    longitude: float | None = None
    distancia_km: Decimal | None = None


class CnesUnidadesResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unidades: list[CnesUnidadeItem]
    total_encontradas: int
    categoria_filtrada: CnesCategoria
    uf_filtrada: str | None = None
    codigo_ibge_filtrado: str | None = None
    precisao_coordenadas: str | None = None
    alerta_emergencia: str
    resumo: str
    citacoes: list[LegalCitation]
    canais_emergencia: list[EmergencyChannel] = Field(
        default_factory=lambda: list(CANAIS_EMERGENCIA)
    )
    aviso_legal: str = AVISO_LEGAL_SAUDE


__all__ = [
    "CnesCategoria",
    "CnesUnidadeItem",
    "CnesUnidadesInput",
    "CnesUnidadesResult",
]
