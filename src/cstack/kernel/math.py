"""Fail-closed Decimal financial math enforcing 'actuals vs null' integrity."""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Iterable, Optional

QUANT_RATE = Decimal("0.0001")
QUANT_MONEY = Decimal("0.01")


class MathIntegrityError(ValueError):
    """Raised when an invalid, float-tainted, or incomplete numeric value is provided."""


def to_decimal(value: object, *, allow_none: bool = False) -> Optional[Decimal]:
    """Convert an exact numeric representation to Decimal.

    Rejects booleans, NaN/Infinity, and raw binary floats to prevent silent
    rounding drift in financial ledgers.
    """
    if value is None:
        if allow_none:
            return None
        raise MathIntegrityError("missing value (null cannot be coerced to 0)")
    if isinstance(value, bool):
        raise MathIntegrityError("boolean is not a valid numeric value")
    if isinstance(value, float):
        raise MathIntegrityError("raw float forbidden in financial math; pass str, int, or Decimal")
    if isinstance(value, Decimal):
        dec = value
    elif isinstance(value, (int, str)):
        raw = str(value).strip()
        if not raw:
            raise MathIntegrityError("empty numeric string")
        try:
            dec = Decimal(raw)
        except InvalidOperation as exc:
            raise MathIntegrityError(f"invalid decimal: {raw!r}") from exc
    else:
        raise MathIntegrityError(f"unsupported numeric type: {type(value).__name__}")
    if not dec.is_finite():
        raise MathIntegrityError("non-finite decimal forbidden (NaN/Infinity)")
    return dec


def safe_sum_decimal(values: Iterable[object]) -> Optional[Decimal]:
    """Sum exact values, failing closed (returning None) if any element is null."""
    total = Decimal("0")
    saw_any = False
    for item in values:
        if item is None:
            return None
        dec = to_decimal(item)
        assert dec is not None
        total += dec
        saw_any = True
    return total if saw_any else Decimal("0")


def gross_margin(revenue: object, cogs: object) -> Optional[Decimal]:
    """Compute (revenue - cogs) / revenue. Returns None if inputs are null or revenue == 0."""
    rev = to_decimal(revenue, allow_none=True)
    cost = to_decimal(cogs, allow_none=True)
    if rev is None or cost is None or rev <= 0:
        return None
    return ((rev - cost) / rev).quantize(QUANT_RATE, rounding=ROUND_HALF_UP)


def ltv_cac_ratio(ltv: object, cac: object) -> Optional[Decimal]:
    """Compute LTV / CAC. Returns None if inputs are null or cac <= 0."""
    ltv_d = to_decimal(ltv, allow_none=True)
    cac_d = to_decimal(cac, allow_none=True)
    if ltv_d is None or cac_d is None or cac_d <= 0:
        return None
    return (ltv_d / cac_d).quantize(QUANT_RATE, rounding=ROUND_HALF_UP)
