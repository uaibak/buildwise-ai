from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

ENGINE_VERSION = "bw-engine-pk-2.0.0"
FORMULA_VERSION = "pk-residential-2026.1"
UNIT_REGISTRY_VERSION = "units-pk-2026.1"

DEFAULT_COUNTRY = "PK"
DEFAULT_CURRENCY = "PKR"
DEFAULT_REGION = "Lahore"

MONEY_QUANTUM = Decimal("0.01")
QUANTITY_QUANTUM = Decimal("0.0001")

# Freshness and confidence policy for regional market prices.
MAX_PRICE_AGE_DAYS = 90
MIN_PRICE_CONFIDENCE = Decimal("0.5000")


class UnitDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)

    canonical: str
    aliases: frozenset[str]
    to_sq_ft: Decimal
    dimension: str = "area"


UNITS: tuple[UnitDefinition, ...] = (
    UnitDefinition(canonical="sq_ft", aliases=frozenset({"sq_ft", "sqft", "sq.ft", "sq ft", "ft2", "square_feet", "square feet"}), to_sq_ft=Decimal("1")),
    UnitDefinition(canonical="sq_m", aliases=frozenset({"sq_m", "sqm", "sq.m", "m2", "square_meters"}), to_sq_ft=Decimal("10.7639104167097")),
    UnitDefinition(canonical="sq_yd", aliases=frozenset({"sq_yd", "sqyd", "sq.yd", "yd2"}), to_sq_ft=Decimal("9")),
    UnitDefinition(canonical="marla", aliases=frozenset({"marla", "marlas"}), to_sq_ft=Decimal("272.25")),
    UnitDefinition(canonical="kanal", aliases=frozenset({"kanal", "kanals"}), to_sq_ft=Decimal("5445")),
)

UNIT_ALIASES: dict[str, UnitDefinition] = {
    alias: unit for unit in UNITS for alias in unit.aliases
}

# Material quantities expressed per square foot of total covered (built-up) floor area.
# Values are versioned planning coefficients, NOT market prices.
class QualityCoefficients(BaseModel):
    model_config = ConfigDict(frozen=True)

    coverage_ratio: Decimal
    cement_bags_per_sq_ft: Decimal
    steel_kg_per_sq_ft: Decimal
    sand_cft_per_sq_ft: Decimal
    aggregate_cft_per_sq_ft: Decimal
    bricks_per_sq_ft: Decimal
    tiles_sq_ft_per_sq_ft: Decimal
    paint_sq_ft_per_sq_ft: Decimal
    labour_rate_per_sq_ft: Decimal
    equipment_rate_per_sq_ft: Decimal


QUALITY_COEFFICIENTS: dict[str, QualityCoefficients] = {
    "economy": QualityCoefficients(
        coverage_ratio=Decimal("0.60"),
        cement_bags_per_sq_ft=Decimal("0.42"),
        steel_kg_per_sq_ft=Decimal("3.20"),
        sand_cft_per_sq_ft=Decimal("1.60"),
        aggregate_cft_per_sq_ft=Decimal("1.10"),
        bricks_per_sq_ft=Decimal("5.50"),
        tiles_sq_ft_per_sq_ft=Decimal("0.85"),
        paint_sq_ft_per_sq_ft=Decimal("2.40"),
        labour_rate_per_sq_ft=Decimal("780.00"),
        equipment_rate_per_sq_ft=Decimal("95.00"),
    ),
    "standard": QualityCoefficients(
        coverage_ratio=Decimal("0.65"),
        cement_bags_per_sq_ft=Decimal("0.52"),
        steel_kg_per_sq_ft=Decimal("4.20"),
        sand_cft_per_sq_ft=Decimal("1.90"),
        aggregate_cft_per_sq_ft=Decimal("1.30"),
        bricks_per_sq_ft=Decimal("6.50"),
        tiles_sq_ft_per_sq_ft=Decimal("1.05"),
        paint_sq_ft_per_sq_ft=Decimal("2.80"),
        labour_rate_per_sq_ft=Decimal("1050.00"),
        equipment_rate_per_sq_ft=Decimal("135.00"),
    ),
    "premium": QualityCoefficients(
        coverage_ratio=Decimal("0.70"),
        cement_bags_per_sq_ft=Decimal("0.62"),
        steel_kg_per_sq_ft=Decimal("5.30"),
        sand_cft_per_sq_ft=Decimal("2.20"),
        aggregate_cft_per_sq_ft=Decimal("1.50"),
        bricks_per_sq_ft=Decimal("7.50"),
        tiles_sq_ft_per_sq_ft=Decimal("1.25"),
        paint_sq_ft_per_sq_ft=Decimal("3.20"),
        labour_rate_per_sq_ft=Decimal("1420.00"),
        equipment_rate_per_sq_ft=Decimal("185.00"),
    ),
}


class TradeRate(BaseModel):
    model_config = ConfigDict(frozen=True)

    trade: str
    share: Decimal
    unit: str = "sq_ft"


LABOUR_TRADE_SPLIT: tuple[TradeRate, ...] = (
    TradeRate(trade="masonry", share=Decimal("0.28")),
    TradeRate(trade="steel_fixing", share=Decimal("0.14")),
    TradeRate(trade="carpentry", share=Decimal("0.18")),
    TradeRate(trade="electrical", share=Decimal("0.13")),
    TradeRate(trade="plumbing", share=Decimal("0.11")),
    TradeRate(trade="painting", share=Decimal("0.08")),
    TradeRate(trade="unskilled", share=Decimal("0.08")),
)


class EquipmentItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    unit: str
    rate_per_day_pkr: Decimal
    days_per_1000_sq_ft: Decimal


EQUIPMENT_SCHEDULE: tuple[EquipmentItem, ...] = (
    EquipmentItem(name="Concrete Mixer", unit="day", rate_per_day_pkr=Decimal("3500.00"), days_per_1000_sq_ft=Decimal("6")),
    EquipmentItem(name="Tower Crane / Hoist", unit="day", rate_per_day_pkr=Decimal("12000.00"), days_per_1000_sq_ft=Decimal("3")),
    EquipmentItem(name="Diesel Generator", unit="day", rate_per_day_pkr=Decimal("6000.00"), days_per_1000_sq_ft=Decimal("8")),
    EquipmentItem(name="Scaffolding Rental", unit="set", rate_per_day_pkr=Decimal("1800.00"), days_per_1000_sq_ft=Decimal("10")),
)


class FinancialRates(BaseModel):
    model_config = ConfigDict(frozen=True)

    gst_rate: Decimal = Field(default=Decimal("0.0000"))
    contractor_profit_rate: Decimal = Field(default=Decimal("0.1000"))
    contingency_rate: Decimal = Field(default=Decimal("0.0500"))
    overhead_rate: Decimal = Field(default=Decimal("0.0300"))


FINANCIAL_RATES = FinancialRates()

SCENARIO_MULTIPLIERS: dict[str, Decimal] = {
    "LOW": Decimal("0.8500"),
    "BASE": Decimal("1.0000"),
    "HIGH": Decimal("1.2000"),
}

# Canonical material keys used by the deterministic engine and catalogue matching.
MATERIAL_KEYS: tuple[str, ...] = (
    "cement",
    "steel_rebar",
    "sand",
    "aggregate_crush",
    "bricks",
    "tiles",
    "paint",
)

MATERIAL_QUANTITY_FIELD: dict[str, str] = {
    "cement": "cement_bags",
    "steel_rebar": "steel_kg",
    "sand": "sand_cft",
    "aggregate_crush": "aggregate_cft",
    "bricks": "bricks",
    "tiles": "tiles_sq_ft",
    "paint": "paint_sq_ft",
}

MATERIAL_CATEGORY: dict[str, str] = {
    "cement": "cement",
    "steel_rebar": "steel",
    "sand": "sand",
    "aggregate_crush": "aggregate",
    "bricks": "bricks",
    "tiles": "tiles",
    "paint": "paint",
}

MATERIAL_UNIT: dict[str, str] = {
    "cement": "bag",
    "steel_rebar": "kg",
    "sand": "cft",
    "aggregate_crush": "cft",
    "bricks": "piece",
    "tiles": "sq_ft",
    "paint": "sq_ft",
}
