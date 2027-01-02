"""Tabela IBGE código → nome de município usada pelo ETL CNES.

O CSV de dados abertos do CNES (`cnes_estabelecimentos_csv.zip`) traz só o código IBGE de
6 dígitos (`CO_IBGE`; em layouts antigos `CO_MUNICIPIO_GESTOR`), sem `NO_MUNICIPIO`. A tabela
versionada `src/saude_br/data/ibge_municipios.csv` (regerada por
`scripts/update_ibge_municipios.py` a partir da API IBGE Localidades) resolve o nome offline.
"""

from __future__ import annotations

import csv
import io
import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from types import MappingProxyType

from etl.common import IBGE_UF_BY_PREFIX

IBGE_MUNICIPIOS_RESOURCE = "ibge_municipios.csv"
_EXPECTED_HEADER = ["codigo_ibge6", "codigo_ibge7", "nome", "uf"]


@dataclass(frozen=True, slots=True)
class IbgeMunicipio:
    codigo_ibge6: str
    codigo_ibge7: str
    nome: str
    uf: str


_CSV_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@")


def _has_control_char(value: str) -> bool:
    return any(unicodedata.category(ch) in {"Cc", "Cf"} for ch in value)


def parse_ibge_municipios_csv(text: str) -> Mapping[str, IbgeMunicipio]:
    """Valida o CSV (`codigo_ibge6,codigo_ibge7,nome,uf`) e indexa pelo código de 6 dígitos."""
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if header != _EXPECTED_HEADER:
        raise ValueError(f"Cabeçalho inválido na tabela IBGE de municípios: {header!r}.")
    out: dict[str, IbgeMunicipio] = {}
    for line in reader:
        if len(line) != 4:
            raise ValueError(f"Linha inválida na tabela IBGE de municípios: {line!r}.")
        cod6, cod7, nome, uf = line
        if (
            len(cod6) != 6
            or not (cod6.isascii() and cod6.isdigit())
            or len(cod7) != 7
            or not (cod7.isascii() and cod7.isdigit())
            or cod7[:6] != cod6
        ):
            raise ValueError(f"Código IBGE inválido na tabela de municípios: {line!r}.")
        if IBGE_UF_BY_PREFIX.get(cod6[:2]) != uf:
            raise ValueError(f"UF não corresponde ao prefixo IBGE: {line!r}.")
        if not nome.strip():
            raise ValueError(f"Nome de município vazio na tabela IBGE: {line!r}.")
        if _has_control_char(nome):
            raise ValueError(
                f"Nome de município contém caractere de controle na tabela IBGE: {line!r}."
            )
        if nome.lstrip().startswith(_CSV_FORMULA_PREFIXES):
            raise ValueError(
                f"Nome de município contém prefixo de fórmula CSV na tabela IBGE: {line!r}."
            )
        if cod6 in out:
            raise ValueError(f"Código IBGE duplicado na tabela de municípios: {cod6}.")
        out[cod6] = IbgeMunicipio(cod6, cod7, nome, uf)
    return MappingProxyType(out)


@lru_cache(maxsize=1)
def load_ibge_municipios() -> Mapping[str, IbgeMunicipio]:
    """Carrega a tabela versionada empacotada em `saude_br.data`."""
    text = resources.files("saude_br.data").joinpath(IBGE_MUNICIPIOS_RESOURCE).read_text("utf-8")
    return parse_ibge_municipios_csv(text)


__all__ = [
    "IBGE_MUNICIPIOS_RESOURCE",
    "IbgeMunicipio",
    "load_ibge_municipios",
    "parse_ibge_municipios_csv",
]
