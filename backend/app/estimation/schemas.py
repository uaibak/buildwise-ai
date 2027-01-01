from __future__ import annotations

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.core.enums import EstimateClassification
from app.estimation.config import DEFAULT_CURRENCY, ENGINE_VERSION, FORMULA_VERSION, UNIT_REGISTRY_VERSION

ESTIMATE_DISCLAIMER = (
    "AI-generated estimates are preliminary and are not certified engineering assessments. "
    "Authoritative quantities and financial figures are produced only by deterministic "
    f"BuildWise calculation services ({ENGINE_VERSION} / {FORMULA_VERSION})."
)


class ProjectSpecInput(BaseModel):
    area: float | int | str = Field(gt=0)
    area_unit: str = "sq_ft"
    floors: int = Field(default=1, ge=1, le=30)
    rooms: int = Field(default=0, ge=0, le=100)
    region: str = Field(default="Lahore", min_length=1, max_length=120)
    city: str | None = None
    quality_tier: Literal["economy", "standard", "premium"] = "standard"
    coverage_ratio_override: float | None = Field(default=None, gt=0, le=1)
    notes: str | None = Field(default=None, max_length=1000)


class ProjectDetailsResult(BaseModel):
    project_id: str
    name: str
    region: str | None
    city: str | None
    country_code: str
    currency: str
    specifications: dict[str, Any] = Field(default_factory=dict)
    specification_version: int = 0
    confirmed_by_user: bool = False


class MaterialCatalogueItemPublic(BaseModel):
    id: str
    name: str
    category: str
    unit: str
    brand_name: str | None = None
    specification_json: dict[str, Any] = Field(default_factory=dict)


class CatalogueResult(BaseModel):
    items: list[MaterialCatalogueItemPublic]
    count: int


FreshnessStatus = Literal["FRESH", "STALE", "UNAVAILABLE"]


class PriceEvidence(BaseModel):
    material_id: str | None = None
    material_name: str
    region: str
    unit: str
    unit_price: str | None
    currency: str
    source: str | None = None
    observation_date: date | None = None
    confidence_score: str | None = None
    freshness: FreshnessStatus
    note: str | None = None


class RegionalPriceResult(BaseModel):
    region: str
    currency: str
    prices: list[PriceEvidence]
    unavailable: list[str] = Field(default_factory=list)


class PriceRecordInput(BaseModel):
    material_id: str
    region: str = Field(min_length=1, max_length=120)
    unit: str = Field(min_length=1, max_length=40)
    unit_price: str
    currency: str = DEFAULT_CURRENCY
    source: str = Field(min_length=1, max_length=300)
    observation_date: date
    confidence_score: float = Field(default=1.0, ge=0.0, le=1.0)
    notes: str | None = Field(default=None, max_length=1000)


class QuantityLine(BaseModel):
    key: str
    description: str
    quantity: str
    unit: str


class QuantityTakeoff(BaseModel):
    plot_area_sq_ft: str
    covered_area_per_floor_sq_ft: str
    total_covered_area_sq_ft: str
    floors: int
    quality_tier: str
    coverage_ratio: str
    lines: list[QuantityLine]
    engine_version: str = ENGINE_VERSION
    formula_version: str = FORMULA_VERSION
    unit_registry_version: str = UNIT_REGISTRY_VERSION
    classification: EstimateClassification = EstimateClassification.PRELIMINARY
    is_deterministic: bool = True
    disclaimer: str = ESTIMATE_DISCLAIMER


class BOQLineItem(BaseModel):
    category: Literal["material", "labour", "equipment"]
    key: str
    description: str
    quantity: str
    unit: str
    unit_price: str | None = None
    line_total: str | None = None
    pricing_status: FreshnessStatus
    evidence: PriceEvidence | None = None


class BOQTotals(BaseModel):
    currency: str
    materials_subtotal: str
    labour_subtotal: str
    equipment_subtotal: str
    direct_cost: str
    overhead: str
    contractor_profit: str
    contingency: str
    gst: str
    grand_total: str
    pricing_complete: bool
    unavailable_items: list[str] = Field(default_factory=list)
    stale_items: list[str] = Field(default_factory=list)


class BOQResult(BaseModel):
    project_id: str | None = None
    boq_record_id: str | None = None
    classification: EstimateClassification = EstimateClassification.PRELIMINARY
    lines: list[BOQLineItem]
    totals: BOQTotals
    engine_version: str = ENGINE_VERSION
    formula_version: str = FORMULA_VERSION
    calculation_date: date
    is_deterministic: bool = True
    disclaimer: str = ESTIMATE_DISCLAIMER


class BudgetScenario(BaseModel):
    name: Literal["LOW", "BASE", "HIGH"]
    multiplier: str
    grand_total: str
    materials_subtotal: str
    labour_subtotal: str
    equipment_subtotal: str


class BudgetScenariosResult(BaseModel):
    project_id: str | None = None
    currency: str
    scenarios: list[BudgetScenario]
    pricing_complete: bool
    unavailable_items: list[str] = Field(default_factory=list)
    engine_version: str = ENGINE_VERSION
    formula_version: str = FORMULA_VERSION
    classification: EstimateClassification = EstimateClassification.PRELIMINARY
    is_deterministic: bool = True
    disclaimer: str = ESTIMATE_DISCLAIMER


class MaterialComparisonItem(BaseModel):
    material_id: str
    name: str
    category: str
    unit: str
    evidence: PriceEvidence
    estimated_cost: str | None = None


class MaterialComparisonResult(BaseModel):
    region: str
    currency: str
    quantity: str | None
    items: list[MaterialComparisonItem]
    unavailable: list[str] = Field(default_factory=list)
    engine_version: str = ENGINE_VERSION
    formula_version: str = FORMULA_VERSION
    classification: EstimateClassification = EstimateClassification.PRELIMINARY
    is_deterministic: bool = True
    disclaimer: str = ESTIMATE_DISCLAIMER


class QuotationResult(BaseModel):
    quotation_id: str
    project_id: str | None = None
    classification: EstimateClassification = EstimateClassification.PRELIMINARY
    currency: str
    region: str
    scope: str
    boq: BOQResult
    valid_for_days: int = 30
    engine_version: str = ENGINE_VERSION
    formula_version: str = FORMULA_VERSION
    is_deterministic: bool = True
    disclaimer: str = ESTIMATE_DISCLAIMER
