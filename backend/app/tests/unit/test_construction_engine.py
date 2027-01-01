from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest

from app.core.enums import EstimateClassification
from app.core.errors import ValidationAppError
from app.estimation.config import (
    ENGINE_VERSION,
    FINANCIAL_RATES,
    FORMULA_VERSION,
    MATERIAL_CATEGORY,
    QUALITY_COEFFICIENTS,
)
from app.estimation.engine import (
    build_quotation,
    compare_materials,
    compute_budget_scenarios,
    compute_boq,
    compute_quantities,
)
from app.estimation.schemas import (
    MaterialComparisonItem,
    PriceEvidence,
    ProjectSpecInput,
)
from app.estimation.units import to_sq_ft

TODAY = date(2026, 12, 31)


def _fresh_prices(region: str = "Lahore", currency: str = "PKR") -> dict[str, PriceEvidence]:
    unit_prices = {
        "cement": "1450.00", "steel_rebar": "230.00", "sand": "65.00",
        "aggregate_crush": "85.00", "bricks": "14.00", "tiles": "320.00", "paint": "950.00",
    }
    return {
        key: PriceEvidence(
            material_id=key,
            material_name=key,
            region=region,
            unit="bag" if key == "cement" else "kg" if key == "steel_rebar" else "cft" if key in ("sand", "aggregate_crush") else "piece" if key == "bricks" else "sq_ft",
            unit_price=price,
            currency=currency,
            source="SYNTHETIC_TEST_FIXTURE",
            observation_date=TODAY,
            confidence_score="0.9500",
            freshness="FRESH",
        )
        for key, price in unit_prices.items()
    }


def _spec(**overrides) -> ProjectSpecInput:
    return ProjectSpecInput.model_validate(
        {"area": 10, "area_unit": "marla", "floors": 2, "region": "Lahore", **overrides}
    )


def test_unit_conversions_and_aliases():
    assert to_sq_ft(1, "kanal") == Decimal("5445.0000")
    assert to_sq_ft(20, "marla") == Decimal("5445.0000")
    assert to_sq_ft(1, "sq_m") == Decimal("10.7639")
    assert to_sq_ft(1, "sqft") == to_sq_ft(1, "sq_ft")
    assert to_sq_ft(1, "Sq Ft") == Decimal("1.0000")
    with pytest.raises(ValidationAppError):
        to_sq_ft(10, "hectare")
    with pytest.raises(ValidationAppError):
        to_sq_ft(-1, "marla")


def test_quantities_are_deterministic_and_versioned():
    spec = _spec()
    q1 = compute_quantities(spec)
    q2 = compute_quantities(spec)
    assert q1.model_dump() == q2.model_dump()
    assert q1.engine_version == ENGINE_VERSION
    assert q1.formula_version == FORMULA_VERSION
    assert q1.classification == EstimateClassification.PRELIMINARY
    assert q1.is_deterministic is True
    coeff = QUALITY_COEFFICIENTS[spec.quality_tier]
    assert Decimal(q1.total_covered_area_sq_ft) == Decimal("3539.2500")
    cement = next(line for line in q1.lines if line.key == "cement")
    assert Decimal(cement.quantity) == Decimal(q1.total_covered_area_sq_ft) * coeff.cement_bags_per_sq_ft
    # 10 marla expressed in sq_ft must yield identical quantities
    assert compute_quantities(_spec(area=2722.5, area_unit="sq_ft")).model_dump() == q1.model_dump()


def test_boq_exact_deterministic_totals():
    prices = _fresh_prices()
    boq = compute_boq(_spec(), prices=prices, currency="PKR", region="Lahore", project_id="p1")
    assert boq.engine_version == ENGINE_VERSION
    assert boq.formula_version == FORMULA_VERSION
    assert boq.totals.pricing_complete is True
    assert boq.totals.unavailable_items == []
    assert boq.totals.stale_items == []
    assert sum(Decimal(line.line_total) for line in boq.lines if line.line_total) == Decimal(boq.totals.direct_cost)
    assert Decimal(boq.totals.materials_subtotal) > 0
    assert Decimal(boq.totals.labour_subtotal) > 0
    assert Decimal(boq.totals.equipment_subtotal) > 0
    assert Decimal(boq.totals.overhead) == (Decimal(boq.totals.direct_cost) * FINANCIAL_RATES.overhead_rate).quantize(Decimal("0.01"))
    assert Decimal(boq.totals.grand_total) >= Decimal(boq.totals.direct_cost)
    assert compute_boq(_spec(), prices=prices, currency="PKR", region="Lahore", project_id="p1").model_dump() == boq.model_dump()


def test_boq_never_fabricates_missing_stale_or_wrong_currency_prices():
    prices = _fresh_prices()
    del prices["cement"]
    prices["steel_rebar"] = prices["steel_rebar"].model_copy(update={"freshness": "STALE"})
    prices["sand"] = prices["sand"].model_copy(update={"currency": "USD"})
    boq = compute_boq(_spec(), prices=prices, currency="PKR", region="Lahore")
    assert boq.totals.pricing_complete is False
    assert boq.totals.unavailable_items == ["cement", "sand"]
    assert boq.totals.stale_items == ["steel_rebar"]
    by_key = {line.key: line for line in boq.lines if line.category == "material"}
    for key in ("cement", "steel_rebar", "sand"):
        assert by_key[key].unit_price is None
        assert by_key[key].line_total is None
    assert by_key["bricks"].unit_price is not None
    assert boq.totals.grand_total == compute_boq(
        _spec(), prices={k: v for k, v in prices.items() if k not in ("cement", "steel_rebar", "sand")},
        currency="PKR", region="Lahore",
    ).totals.grand_total


def test_budget_scenarios_and_quotation_determinism():
    boq = compute_boq(_spec(), prices=_fresh_prices(), currency="PKR", region="Lahore", project_id="p1")
    scenarios = compute_budget_scenarios(boq)
    totals = [Decimal(s.grand_total) for s in scenarios.scenarios]
    assert [s.name for s in scenarios.scenarios] == ["LOW", "BASE", "HIGH"]
    assert totals[0] < totals[1] < totals[2]
    assert compute_budget_scenarios(boq).model_dump() == scenarios.model_dump()
    q1 = build_quotation(boq, region="Lahore", project_id="p1")
    q2 = build_quotation(boq, region="Lahore", project_id="p1")
    assert q1.quotation_id == q2.quotation_id
    assert q1.boq.totals.grand_total == boq.totals.grand_total
    assert q1.classification == EstimateClassification.PRELIMINARY


def test_compare_materials_excludes_unverified_evidence():
    prices = _fresh_prices()
    items = [
        MaterialComparisonItem(
            material_id=key, name=key, category=MATERIAL_CATEGORY[key],
            unit="bag", evidence=prices[key],
        )
        for key in ("cement", "steel_rebar")
    ]
    items.append(
        MaterialComparisonItem(
            material_id="bad", name="Unknown Brand", category="cement", unit="bag",
            evidence=PriceEvidence(
                material_name="Unknown Brand", region="Lahore", unit="bag",
                unit_price=None, currency="PKR", freshness="UNAVAILABLE",
            ),
        )
    )
    result = compare_materials(items=items, region="Lahore", currency="PKR", quantity_value="100")
    assert len(result.items) == 2
    assert result.unavailable == ["Unknown Brand"]
    assert all(item.estimated_cost is not None for item in result.items)
    assert [Decimal(item.estimated_cost) for item in result.items] == sorted(
        Decimal(item.estimated_cost) for item in result.items
    )
