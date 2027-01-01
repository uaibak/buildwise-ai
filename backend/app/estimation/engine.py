from __future__ import annotations

import hashlib
import json
from datetime import date
from decimal import Decimal
from typing import Mapping

from app.core.enums import EstimateClassification
from app.core.errors import ValidationAppError
from app.estimation.config import (
    ENGINE_VERSION,
    FINANCIAL_RATES,
    FORMULA_VERSION,
    MATERIAL_KEYS,
    MATERIAL_QUANTITY_FIELD,
    MATERIAL_UNIT,
    QUALITY_COEFFICIENTS,
    SCENARIO_MULTIPLIERS,
    EQUIPMENT_SCHEDULE,
    LABOUR_TRADE_SPLIT,
)
from app.estimation.schemas import (
    BOQLineItem,
    BOQResult,
    BOQTotals,
    BudgetScenario,
    BudgetScenariosResult,
    ESTIMATE_DISCLAIMER,
    MaterialComparisonItem,
    MaterialComparisonResult,
    PriceEvidence,
    ProjectSpecInput,
    QuantityLine,
    QuantityTakeoff,
    QuotationResult,
)
from app.estimation.units import money, money_str, quantity, quantity_str, to_sq_ft

_ZERO = Decimal("0")


def _area_sq_ft(spec: ProjectSpecInput) -> Decimal:
    plot = to_sq_ft(spec.area, spec.area_unit)
    if plot <= _ZERO:
        raise ValidationAppError("Project area must be greater than zero")
    return plot


def _coefficients(spec: ProjectSpecInput):
    coefficients = QUALITY_COEFFICIENTS.get(spec.quality_tier)
    if coefficients is None:
        raise ValidationAppError("Unsupported quality tier")
    return coefficients


def compute_quantities(spec: ProjectSpecInput) -> QuantityTakeoff:
    """Pure deterministic quantity takeoff from versioned Pakistani coefficients."""
    plot_sq_ft = _area_sq_ft(spec)
    coeff = _coefficients(spec)
    coverage_ratio = (
        Decimal(str(spec.coverage_ratio_override))
        if spec.coverage_ratio_override is not None
        else coeff.coverage_ratio
    )
    if not (_ZERO < coverage_ratio <= Decimal("1")):
        raise ValidationAppError("Coverage ratio must be in (0, 1]")
    covered_per_floor = quantity(plot_sq_ft * coverage_ratio)
    total_covered = quantity(covered_per_floor * spec.floors)

    descriptions = {
        "cement": "Cement (OPC)",
        "steel_rebar": "Reinforcement steel (deformed bar)",
        "sand": "Fine sand",
        "aggregate_crush": "Crushed stone aggregate",
        "bricks": "Burnt clay bricks",
        "tiles": "Floor & wall tiles",
        "paint": "Interior & exterior paint coverage",
    }
    lines: list[QuantityLine] = []
    for key in MATERIAL_KEYS:
        factor_field = MATERIAL_QUANTITY_FIELD[key]
        factor = getattr(coeff, factor_field, None)
        if factor is None:
            factor = getattr(coeff, f"{factor_field}_per_sq_ft")
        lines.append(
            QuantityLine(
                key=key,
                description=descriptions[key],
                quantity=quantity_str(total_covered * factor),
                unit=MATERIAL_UNIT[key],
            )
        )
    return QuantityTakeoff(
        plot_area_sq_ft=quantity_str(plot_sq_ft),
        covered_area_per_floor_sq_ft=quantity_str(covered_per_floor),
        total_covered_area_sq_ft=quantity_str(total_covered),
        floors=spec.floors,
        quality_tier=spec.quality_tier,
        coverage_ratio=quantity_str(coverage_ratio),
        lines=lines,
    )


def _price_evidence_for(
    key: str,
    prices: Mapping[str, PriceEvidence],
    *,
    currency: str,
) -> PriceEvidence | None:
    evidence = prices.get(key)
    if evidence is None:
        return PriceEvidence(
            material_id=None,
            material_name=key,
            region="",
            unit=MATERIAL_UNIT[key],
            unit_price=None,
            currency=currency,
            freshness="UNAVAILABLE",
            note="No verified regional price record available",
        )
    if evidence.currency != currency:
        return PriceEvidence(
            material_id=evidence.material_id,
            material_name=evidence.material_name,
            region=evidence.region,
            unit=evidence.unit,
            unit_price=None,
            currency=currency,
            source=evidence.source,
            observation_date=evidence.observation_date,
            confidence_score=evidence.confidence_score,
            freshness="UNAVAILABLE",
            note="Price currency does not match project currency",
        )
    return evidence


def compute_boq(
    spec: ProjectSpecInput,
    *,
    prices: Mapping[str, PriceEvidence],
    currency: str,
    region: str,
    project_id: str | None = None,
    calculation_date: date | None = None,
) -> BOQResult:
    """Deterministic BOQ: materials from verified prices only; labour/equipment from versioned schedules.

    Formula order (all Decimal, ROUND_HALF_UP to 2dp):
      direct = materials + labour + equipment
      overhead = direct * overhead_rate
      profit = (direct + overhead) * contractor_profit_rate
      contingency = (direct + overhead + profit) * contingency_rate
      gst = (direct + overhead + profit + contingency) * gst_rate
      grand_total = direct + overhead + profit + contingency + gst
    Missing or stale prices never receive fabricated values; they are excluded from totals
    and reported in `pricing_complete` / `unavailable_items` / `stale_items`.
    """
    takeoff = compute_quantities(spec)
    coeff = _coefficients(spec)
    total_covered = Decimal(takeoff.total_covered_area_sq_ft)
    lines: list[BOQLineItem] = []
    unavailable: list[str] = []
    stale: list[str] = []
    materials_subtotal = _ZERO

    for qty_line in takeoff.lines:
        evidence = _price_evidence_for(qty_line.key, prices, currency=currency)
        quantity_value = Decimal(qty_line.quantity)
        if evidence.freshness == "FRESH" and evidence.unit_price is not None:
            unit_price = money(Decimal(evidence.unit_price))
            line_total = money(quantity_value * unit_price)
            materials_subtotal += line_total
            lines.append(
                BOQLineItem(
                    category="material",
                    key=qty_line.key,
                    description=qty_line.description,
                    quantity=qty_line.quantity,
                    unit=qty_line.unit,
                    unit_price=money_str(unit_price),
                    line_total=money_str(line_total),
                    pricing_status="FRESH",
                    evidence=evidence,
                )
            )
        else:
            if evidence.freshness == "STALE":
                stale.append(qty_line.key)
            else:
                unavailable.append(qty_line.key)
            lines.append(
                BOQLineItem(
                    category="material",
                    key=qty_line.key,
                    description=qty_line.description,
                    quantity=qty_line.quantity,
                    unit=qty_line.unit,
                    unit_price=None,
                    line_total=None,
                    pricing_status=evidence.freshness,
                    evidence=evidence,
                )
            )

    labour_base = money(total_covered * coeff.labour_rate_per_sq_ft)
    labour_subtotal = _ZERO
    for trade in LABOUR_TRADE_SPLIT:
        line_total = money(labour_base * trade.share)
        labour_subtotal += line_total
        lines.append(
            BOQLineItem(
                category="labour",
                key=trade.trade,
                description=f"Labour: {trade.trade.replace('_', ' ')}",
                quantity=qty_str_area(total_covered),
                unit="sq_ft",
                unit_price=money_str(money(coeff.labour_rate_per_sq_ft * trade.share)),
                line_total=money_str(line_total),
                pricing_status="FRESH",
                evidence=PriceEvidence(
                    material_name=f"Labour / {trade.trade}",
                    region="PK",
                    unit="sq_ft",
                    unit_price=money_str(money(coeff.labour_rate_per_sq_ft * trade.share)),
                    currency=currency,
                    source=f"BUILDWISE_VERSIONED_RATE_SCHEDULE:{FORMULA_VERSION}",
                    freshness="FRESH",
                    note="Planning rate assumption, not a live market quote",
                ),
            )
        )

    equipment_subtotal = _ZERO
    units_of_1000 = total_covered / Decimal("1000")
    for item in EQUIPMENT_SCHEDULE:
        qty = quantity(units_of_1000 * item.days_per_1000_sq_ft)
        line_total = money(qty * item.rate_per_day_pkr)
        equipment_subtotal += line_total
        lines.append(
            BOQLineItem(
                category="equipment",
                key=item.name.lower().replace(" ", "_"),
                description=f"Equipment: {item.name}",
                quantity=quantity_str(qty),
                unit=item.unit,
                unit_price=money_str(item.rate_per_day_pkr),
                line_total=money_str(line_total),
                pricing_status="FRESH",
                evidence=PriceEvidence(
                    material_name=f"Equipment / {item.name}",
                    region="PK",
                    unit=item.unit,
                    unit_price=money_str(item.rate_per_day_pkr),
                    currency=currency,
                    source=f"BUILDWISE_VERSIONED_RATE_SCHEDULE:{FORMULA_VERSION}",
                    freshness="FRESH",
                    note="Planning rate assumption, not a live market quote",
                ),
            )
        )

    # Reconcile rounding of split lines so totals equal the sum of displayed line totals.
    labour_subtotal = money(sum((Decimal(line.line_total or "0") for line in lines if line.category == "labour"), _ZERO))
    equipment_subtotal = money(sum((Decimal(line.line_total or "0") for line in lines if line.category == "equipment"), _ZERO))
    direct_cost = money(materials_subtotal + labour_subtotal + equipment_subtotal)
    overhead = money(direct_cost * FINANCIAL_RATES.overhead_rate)
    profit = money((direct_cost + overhead) * FINANCIAL_RATES.contractor_profit_rate)
    contingency = money((direct_cost + overhead + profit) * FINANCIAL_RATES.contingency_rate)
    gst = money((direct_cost + overhead + profit + contingency) * FINANCIAL_RATES.gst_rate)
    grand_total = money(direct_cost + overhead + profit + contingency + gst)

    return BOQResult(
        project_id=project_id,
        classification=EstimateClassification.PRELIMINARY,
        lines=lines,
        totals=BOQTotals(
            currency=currency,
            materials_subtotal=money_str(materials_subtotal),
            labour_subtotal=money_str(labour_subtotal),
            equipment_subtotal=money_str(equipment_subtotal),
            direct_cost=money_str(direct_cost),
            overhead=money_str(overhead),
            contractor_profit=money_str(profit),
            contingency=money_str(contingency),
            gst=money_str(gst),
            grand_total=money_str(grand_total),
            pricing_complete=not unavailable and not stale,
            unavailable_items=unavailable,
            stale_items=stale,
        ),
        engine_version=ENGINE_VERSION,
        formula_version=FORMULA_VERSION,
        calculation_date=calculation_date or date.today(),
        disclaimer=ESTIMATE_DISCLAIMER,
    )


def qty_str_area(value: Decimal) -> str:
    return quantity_str(value)


def compute_budget_scenarios(boq: BOQResult) -> BudgetScenariosResult:
    """Deterministic scenario banding around the base BOQ."""
    base_materials = Decimal(boq.totals.materials_subtotal)
    base_labour = Decimal(boq.totals.labour_subtotal)
    base_equipment = Decimal(boq.totals.equipment_subtotal)
    base_direct = money(base_materials + base_labour + base_equipment)
    base_grand = Decimal(boq.totals.grand_total)
    ratio = (base_grand / base_direct) if base_direct > _ZERO else Decimal("1")

    scenarios: list[BudgetScenario] = []
    for name, multiplier in SCENARIO_MULTIPLIERS.items():
        materials = money(base_materials * multiplier)
        labour = money(base_labour * multiplier)
        equipment = money(base_equipment * multiplier)
        grand_total = money(money(materials + labour + equipment) * ratio)
        scenarios.append(
            BudgetScenario(
                name=name,
                multiplier=f"{multiplier:.4f}",
                grand_total=money_str(grand_total),
                materials_subtotal=money_str(materials),
                labour_subtotal=money_str(labour),
                equipment_subtotal=money_str(equipment),
            )
        )
    return BudgetScenariosResult(
        project_id=boq.project_id,
        currency=boq.totals.currency,
        scenarios=scenarios,
        pricing_complete=boq.totals.pricing_complete,
        unavailable_items=list(boq.totals.unavailable_items),
        engine_version=ENGINE_VERSION,
        formula_version=FORMULA_VERSION,
        classification=boq.classification,
    )


def compare_materials(
    *,
    items: list[MaterialComparisonItem],
    region: str,
    currency: str,
    quantity_value: str | None = None,
    calculation_date: date | None = None,
) -> MaterialComparisonResult:
    """Deterministic comparison; only FRESH matching-currency evidence receives an estimated cost."""
    qty = Decimal(quantity_value) if quantity_value is not None else None
    if qty is not None and (not qty.is_finite() or qty <= _ZERO):
        raise ValidationAppError("Quantity must be greater than zero")
    available: list[MaterialComparisonItem] = []
    unavailable: list[str] = []
    for item in items:
        if item.evidence.freshness != "FRESH" or item.evidence.currency != currency or item.evidence.unit_price is None:
            unavailable.append(item.name)
            continue
        unit_price = money(Decimal(item.evidence.unit_price))
        cost = money_str(qty * unit_price) if qty is not None else None
        available.append(item.model_copy(update={"estimated_cost": cost}))
    available.sort(key=lambda x: (Decimal(x.estimated_cost) if x.estimated_cost is not None else Decimal("Infinity"), x.name, x.material_id))
    return MaterialComparisonResult(
        region=region,
        currency=currency,
        quantity=quantity_str(qty) if qty is not None else None,
        items=available,
        unavailable=unavailable,
        engine_version=ENGINE_VERSION,
        formula_version=FORMULA_VERSION,
        classification=EstimateClassification.PRELIMINARY,
    )


def build_quotation(
    boq: BOQResult,
    *,
    region: str,
    project_id: str | None = None,
    classification: EstimateClassification = EstimateClassification.PRELIMINARY,
    valid_for_days: int = 30,
) -> QuotationResult:
    """Deterministic quotation wrapper; never alters any BOQ financial figure."""
    canonical = json.dumps(
        {
            "project_id": project_id,
            "region": region,
            "totals": boq.totals.model_dump(),
            "calculation_date": boq.calculation_date.isoformat(),
            "engine_version": ENGINE_VERSION,
            "formula_version": FORMULA_VERSION,
        },
        sort_keys=True,
    )
    quotation_id = "QT-" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16].upper()
    scope = (
        f"{boq.lines[0].description} and associated works; "
        f"materials, labour and equipment per {boq.formula_version}."
    ) if boq.lines else "Construction works as agreed."
    return QuotationResult(
        quotation_id=quotation_id,
        project_id=project_id or boq.project_id,
        classification=classification,
        currency=boq.totals.currency,
        region=region,
        scope=scope,
        boq=boq,
        valid_for_days=valid_for_days,
        engine_version=ENGINE_VERSION,
        formula_version=FORMULA_VERSION,
    )
