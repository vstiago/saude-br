"""Política estrutural Zero-PII (LGPD by design) compartilhada em todos os módulos."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, model_validator

FORBIDDEN_PII_KEYS: frozenset[str] = frozenset(
    {
        "cpf",
        "cns",
        "cartao_sus",
        "numero_cns",
        "numero_carteirinha",
        "carteirinha",
        "prontuario",
        "cid",
        "cid10",
        "cid11",
        "numero_receita",
        "numero_lme",
        "crm",
        "cro",
        "coren",
        "nome",
        "nome_completo",
        "nome_paciente",
        "name",
        "full_name",
        "primeiro_nome",
        "sobrenome",
        "mae",
        "nome_mae",
        "pai",
        "nome_pai",
        "rg",
        "nis",
        "pis",
        "pasep",
        "nit",
        "telefone",
        "celular",
        "phone",
        "email",
        "endereco",
        "address",
        "logradouro",
        "cep",
        "data_nascimento",
        "birth_date",
        "numero_protocolo",
        "numero_contrato",
        "laudo_numero",
        "senha",
        "token",
    }
)

_PII_VALUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("CPF formatado", re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")),
    ("CNS (15 dígitos)", re.compile(r"\b\d{3}\s?\d{4}\s?\d{4}\s?\d{4}\b")),
    ("CPF numérico (11 dígitos)", re.compile(r"\b\d{11}\b")),
    ("NIS/PIS formatado", re.compile(r"\b\d{3}\.\d{5}\.\d{2}-\d\b")),
    ("RG formatado", re.compile(r"\b\d{1,2}\.\d{3}\.\d{3}-[\dxX]\b")),
    ("e-mail", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    (
        "telefone/celular",
        re.compile(r"\b(?:\+?55\s?)?\(?\d{2}\)?[-\s]{0,3}9?\d{4}[-\s]?\d{4}\b"),
    ),
    (
        "código CID",
        re.compile(r"\bCID[-_\s]?(?:10|11)?\s*:?\s*[A-Z]\d{2}(?:\.\d{1,2})?\b", re.IGNORECASE),
    ),
)

_ALLOWED_NON_PII_KEYS: frozenset[str] = frozenset({"cpf_regular"})

_FORBIDDEN_KEY_PREFIXES: tuple[str, ...] = (
    "cpf_",
    "cns_",
    "cid_",
    "rg_",
    "prontuario_",
    "carteirinha_",
)


def _normalize_key(raw_key: Any) -> str:
    return re.sub(r"[-\s.]+", "_", str(raw_key).strip().lower()).strip("_")


def _is_forbidden_key(raw_key: Any) -> bool:
    normalized = _normalize_key(raw_key)
    if normalized in _ALLOWED_NON_PII_KEYS:
        return False
    collapsed = normalized.replace("_", "")
    if normalized in FORBIDDEN_PII_KEYS or collapsed in FORBIDDEN_PII_KEYS:
        return True
    return normalized.startswith(_FORBIDDEN_KEY_PREFIXES)


def validate_no_pii_text(value: str, field_name: str = "entrada") -> str:
    """Valida que uma string não contém padrões estruturados de PII ou código CID."""
    for label, pattern in _PII_VALUE_PATTERNS:
        if pattern.search(value):
            raise ValueError(
                f"Possível dado pessoal ({label}) detectado no campo '{field_name}' "
                "e rejeitado pela política Zero-PII. Nunca informe CPF, CNS, "
                "carteirinha, prontuário, CID, receita, nome, telefone ou e-mail."
            )
    return value


def _scan_payload(value: Any, path: str = "entrada") -> None:
    if isinstance(value, str):
        validate_no_pii_text(value, field_name=path)
        return
    if isinstance(value, BaseModel):
        _scan_payload(value.model_dump(), path=path)
        return
    if isinstance(value, Mapping):
        for raw_key, item in value.items():
            if _is_forbidden_key(raw_key):
                raise ValueError(
                    f"Campo de dado pessoal (PII) rejeitado pela política Zero-PII: "
                    f"'{raw_key}'. Nunca informe CPF, CNS, carteirinha, prontuário, CID, "
                    "receita, LME, nome, telefone, endereço ou data de nascimento."
                )
            _scan_payload(item, path=f"{path}.{raw_key}")
        return
    if isinstance(value, (list, tuple, set, frozenset)):
        for idx, item in enumerate(value):
            _scan_payload(item, path=f"{path}[{idx}]")


class StrictZeroPIIModel(BaseModel):
    """Base estrita que proíbe campos extras, chaves PII e padrões de PII em strings."""

    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True,
        validate_default=True,
    )

    @model_validator(mode="before")
    @classmethod
    def _reject_pii(cls, data: Any) -> Any:
        if isinstance(data, BaseModel):
            _scan_payload(data.model_dump())
        elif isinstance(data, Mapping):
            _scan_payload(data)
        return data


def scan_payload_zero_pii(value: Any, path: str = "entrada") -> None:
    """Valida recursivamente ausência de chaves ou padrões PII em payloads arbitrários."""
    _scan_payload(value, path=path)


__all__ = [
    "FORBIDDEN_PII_KEYS",
    "StrictZeroPIIModel",
    "scan_payload_zero_pii",
    "validate_no_pii_text",
]
