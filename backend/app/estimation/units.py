from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from app.core.errors import ValidationAppError
from app.estimation.config import MONEY_QUANTUM, QUANTITY_QUANTUM, UNIT_ALIASES

AREA_UNITS = sorted({unit.canonical for unit in UNIT_ALIASES.values()})


def canonical_area_unit(unit: str) -> str:
    key = (unit or "").strip().lower()
    definition = UNIT_ALIASES.get(key)
    if definition is None:
        raise ValidationAppError(
            "Unsupported area unit",
            details={"unit": unit, "supported_units": AREA_UNITS},
        )
    return definition.canonical


def to_sq_ft(value: Decimal | int | float | str, unit: str) -> Decimal:
    amount = _non_negative_decimal(value, "area")
    definition = UNIT_ALIASES.get((unit or "").strip().lower())
    if definition is None:
        raise ValidationAppError(
            "Unsupported area unit",
            details={"unit": unit, "supported_units": AREA_UNITS},
        )
    return (amount * definition.to_sq_ft).quantize(QUANTITY_QUANTUM, rounding=ROUND_HALF_UP)


def from_sq_ft(value: Decimal, target_unit: str) -> Decimal:
    amount = _non_negative_decimal(value, "area")
    definition = UNIT_ALIASES.get((target_unit or "").strip().lower())
    if definition is None:
        raise ValidationAppError(
            "Unsupported area unit",
            details={"unit": target_unit, "supported_units": AREA_UNITS},
        )
    return (amount / definition.to_sq_ft).quantize(QUANTITY_QUANTUM, rounding=ROUND_HALF_UP)


def _non_negative_decimal(value: Decimal | int | float | str, label: str) -> Decimal:
    try:
        amount = Decimal(str(value))
    except Exception as exc:
        raise ValidationAppError(f"Invalid {label} value") from exc
    if not amount.is_finite() or amount < 0:
        raise ValidationAppError(f"{label} must be a finite non-negative number")
    return amount


def money(value: Decimal) -> Decimal:
    return value.quantize(MONEY_QUANTUM, rounding=ROUND_HALF_UP)


def quantity(value: Decimal) -> Decimal:
    return value.quantize(QUANTITY_QUANTUM, rounding=ROUND_HALF_UP)


def money_str(value: Decimal) -> str:
    return format(money(value), "f")


def quantity_str(value: Decimal) -> str:
    return format(quantity(value), "f")
