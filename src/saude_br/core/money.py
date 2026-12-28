"""Helpers monetários exatos delegados a ``ecobr_core.money`` (sem ponto flutuante)."""

from __future__ import annotations

from decimal import Decimal

from ecobr_core.money import (
    CENTAVOS,
    format_brl,
    format_brl_from_cents,
    quantize_brl,
)
from ecobr_core.money import (
    from_cents as _core_from_cents,
)
from ecobr_core.money import (
    to_cents as _core_to_cents,
)


def to_cents(value: Decimal | str | int) -> int:
    """Converte Decimal/str/int (em reais) para centavos inteiros (``ROUND_HALF_UP``)."""
    if isinstance(value, bool):
        raise ValueError("Valor booleano não é aceito como quantia monetária.")
    if isinstance(value, float):
        raise ValueError("Valor float não é aceito como quantia monetária; use Decimal ou str.")
    try:
        return _core_to_cents(value)
    except TypeError as exc:
        raise ValueError(f"Valor monetário inválido: {value!r}") from exc
    except ValueError as exc:
        msg = str(exc)
        if "finito" in msg:
            raise ValueError(f"Valor monetário não finito: {value!r}") from exc
        raise ValueError(f"Valor monetário inválido: {value!r}") from exc


def from_cents(cents: int) -> Decimal:
    """Converte centavos inteiros para ``Decimal`` exato com 2 casas decimais."""
    if isinstance(cents, bool):
        raise ValueError("Valor booleano não é aceito como centavos.")
    if isinstance(cents, float):
        raise ValueError("Valor float não é aceito como centavos; use int.")
    try:
        return _core_from_cents(cents)
    except TypeError as exc:
        raise ValueError(f"Valor inválido como centavos: {cents!r}") from exc


__all__ = [
    "CENTAVOS",
    "format_brl",
    "format_brl_from_cents",
    "from_cents",
    "quantize_brl",
    "to_cents",
]
