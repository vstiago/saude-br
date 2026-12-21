"""Helpers monetários exatos com Decimal e centavos inteiros (sem ponto flutuante)."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

CENTAVOS = Decimal("0.01")


def quantize_brl(value: Decimal) -> Decimal:
    """Arredonda um valor monetário em reais para 2 casas decimais (ROUND_HALF_UP)."""
    return value.quantize(CENTAVOS, rounding=ROUND_HALF_UP)


def to_cents(value: Decimal | str | int) -> int:
    """Converte Decimal/string/int (em reais) para centavos inteiros com ROUND_HALF_UP."""
    if isinstance(value, bool):
        raise ValueError("Valor booleano não é aceito como quantia monetária.")
    try:
        dec = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except InvalidOperation as exc:
        raise ValueError(f"Valor monetário inválido: {value!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"Valor monetário não finito: {value!r}")
    return int((dec * Decimal("100")).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def from_cents(cents: int) -> Decimal:
    """Converte centavos inteiros para Decimal exato com 2 casas decimais."""
    if isinstance(cents, bool):
        raise ValueError("Valor booleano não é aceito como centavos.")
    return (Decimal(cents) / Decimal("100")).quantize(CENTAVOS, rounding=ROUND_HALF_UP)


def format_brl(value: Decimal) -> str:
    """Formata um Decimal no padrão monetário brasileiro (ex.: R$ 1.621,00)."""
    quantized = quantize_brl(value)
    en_formatted = f"{quantized:,.2f}"
    pt_formatted = en_formatted.replace(",", "_").replace(".", ",").replace("_", ".")
    return f"R$ {pt_formatted}"


def format_brl_from_cents(cents: int) -> str:
    """Formata um inteiro em centavos no padrão monetário brasileiro."""
    return format_brl(from_cents(cents))


__all__ = [
    "CENTAVOS",
    "format_brl",
    "format_brl_from_cents",
    "from_cents",
    "quantize_brl",
    "to_cents",
]
