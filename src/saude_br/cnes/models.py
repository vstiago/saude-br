"""Modelos Pydantic v2 Zero-PII para busca offline de unidades SUS no CNES."""

from __future__ import annotations

import math
from decimal import ROUND_HALF_UP, Decimal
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
    "hemocentro",
    "clinica_especializada",
    "servico_habilitado",
]

CnesHabilitacao = Literal[
    "todas",
    "cacon_unacon",
    "cer",
    "hemocentro",
    "crie",
]


class CnesUnidadesInput(StrictZeroPIIModel):
    """Entrada anônima para localização de unidades SUS (coordenadas quantizadas em 0,01°)."""

    uf: str | None = Field(default=None, min_length=2, max_length=2)
    codigo_ibge: str | None = Field(default=None, pattern=r"^\d{6,7}$")
    municipio: str | None = Field(default=None, min_length=2, max_length=80)
    categoria: CnesCategoria = "todas"
    habilitacao: CnesHabilitacao = "todas"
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
        if not isinstance(value, str):
            raise ValueError(f"UF inválida: '{value}'. Informe sigla brasileira em texto.")
        uf = value.strip().upper()
        if not uf:
            return None
        if uf not in load_icms_uf().ufs:
            raise ValueError(f"UF inválida: '{value}'. Informe sigla brasileira válida.")
        return uf

    @field_validator("limite", mode="before")
    @classmethod
    def _strict_limite(cls, value: object) -> int:
        if isinstance(value, bool) or type(value) is not int:
            raise ValueError("`limite` deve ser um número inteiro estrito entre 1 e 50.")
        return value

    @field_validator("latitude", "longitude", mode="before")
    @classmethod
    def _strict_optional_coord(cls, value: object) -> float | None:
        if value is None:
            return None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("Coordenadas devem ser numéricas (sem booleanos ou strings).")
        fval = float(value)
        if not math.isfinite(fval):
            raise ValueError("Coordenadas devem ser números finitos.")
        return fval

    @field_validator("raio_km", mode="before")
    @classmethod
    def _strict_raio(cls, value: object) -> float:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("`raio_km` deve ser numérico (sem booleanos ou strings).")
        fval = float(value)
        if not math.isfinite(fval):
            raise ValueError("`raio_km` deve ser um número finito.")
        return fval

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
            # Quantização estrita Zero-PII (~1,1 km) com ROUND_HALF_UP (paridade com JS)
            q_lat = float(Decimal(str(self.latitude)).quantize(Decimal("0.01"), ROUND_HALF_UP))
            q_lon = float(Decimal(str(self.longitude)).quantize(Decimal("0.01"), ROUND_HALF_UP))
            self.latitude = 0.0 if q_lat == 0.0 else q_lat
            self.longitude = 0.0 if q_lon == 0.0 else q_lon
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
    habilitacoes: list[str] = Field(default_factory=list)
    # Derivados apenas de dados públicos do estabelecimento (nunca da localização do usuário).
    endereco_completo: str = ""
    link_mapa: str | None = None


class CnesUnidadesResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    unidades: list[CnesUnidadeItem]
    total_encontradas: int
    categoria_filtrada: CnesCategoria
    habilitacao_filtrada: CnesHabilitacao = "todas"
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
    "CnesHabilitacao",
    "CnesUnidadeItem",
    "CnesUnidadesInput",
    "CnesUnidadesResult",
]
