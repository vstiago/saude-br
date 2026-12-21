"""Núcleo compartilhado do saude-br (Zero-PII, Decimal, citações e canais de emergência)."""

from saude_br.core.citations import (
    AVISO_LEGAL_SAUDE,
    CANAIS_EMERGENCIA,
    ActionStep,
    EmergencyChannel,
    LegalCitation,
    StatutoryDeadline,
)
from saude_br.core.money import (
    CENTAVOS,
    format_brl,
    format_brl_from_cents,
    from_cents,
    quantize_brl,
    to_cents,
)
from saude_br.core.zero_pii import (
    FORBIDDEN_PII_KEYS,
    StrictZeroPIIModel,
    validate_no_pii_text,
)

__all__ = [
    "AVISO_LEGAL_SAUDE",
    "CANAIS_EMERGENCIA",
    "CENTAVOS",
    "FORBIDDEN_PII_KEYS",
    "ActionStep",
    "EmergencyChannel",
    "LegalCitation",
    "StatutoryDeadline",
    "StrictZeroPIIModel",
    "format_brl",
    "format_brl_from_cents",
    "from_cents",
    "quantize_brl",
    "to_cents",
    "validate_no_pii_text",
]
