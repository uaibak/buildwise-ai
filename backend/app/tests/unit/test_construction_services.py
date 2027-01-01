from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.catalogue.models import MaterialBrand, MaterialCatalogueItem, RegionalPriceRecord
from app.core.enums import EstimateClassification
from app.core.errors import ValidationAppError
from app.estimation.config import (
    ENGINE_VERSION,
    FORMULA_VERSION,
    MATERIAL_CATEGORY,
    MATERIAL_UNIT,
)
from app.estimation.engine import compute_boq
from app.estimation.schemas import PriceRecordInput
from app.estimation.services import (
    CalculationPersistenceService,
    CatalogueService,
    RegionalPricingService,
    SpecificationService,
)

FIXTURE_PRICES = {
    "cement": Decimal("1450.00"),
    "steel_rebar": Decimal("230.00"),
    "sand": Decimal("65.00"),
    "aggregate_crush": Decimal("85.00"),
    "bricks": Decimal("14.00"),
    "tiles": Decimal("320.00"),
    "paint": Decimal("950.00"),
}


@pytest.fixture
async def construction_seed(seeded):
    session = seeded["session"]
    org = seeded["org"]
    brand = MaterialBrand(organization_id=org.id, name="Synthetic Test Brand", country_code="PK")
    session.add(brand)
    await session.flush()
    items = {}
    for key, category in MATERIAL_CATEGORY.items():
        item = MaterialCatalogueItem(
            organization_id=org.id,
            brand_id=brand.id,
            name=f"Synthetic {key}",
            category=category,
            unit=MATERIAL_UNIT[key],
            specification_json={"fixture": True},
        )
        session.add(item)
        items[key] = item
    await session.flush()
    today = date.today()
    prices = {}
    for key, item in items.items():
        record = RegionalPriceRecord(
            organization_id=org.id,
            material_id=item.id,
            region="Lahore",
            unit=item.unit,
            unit_price=FIXTURE_PRICES[key],
            currency="PKR",
            source="SYNTHETIC_TEST_FIXTURE",
            observation_date=today,
            confidence_score=Decimal("0.9500"),
        )
        session.add(record)
        prices[key] = record
    await session.commit()
    return {"items": items, "prices": prices, "brand": brand}


@pytest.mark.asyncio
async def test_specification_versioning(seeded):
    service = SpecificationService(seeded["session"])
    first = await service.set_specification(
        organization_id=seeded["org"].id, project_id=seeded["project"].id,
        user_id=seeded["user"].id, key="area", value={"value": 10, "unit": "marla"},
        unit="marla", confirmed_by_user=False,
    )
    assert first.specification_version == 1 and first.confirmed_by_user is False
    second = await service.set_specification(
        organization_id=seeded["org"].id, project_id=seeded["project"].id,
        user_id=seeded["user"].id, key="area", value={"value": 12, "unit": "marla"},
        unit="marla", confirmed_by_user=True,
    )
    assert second.specification_version == 2
    assert second.specifications["area"] == {"value": 12, "unit": "marla"}
    assert second.confirmed_by_user is True


@pytest.mark.asyncio
async def test_catalogue_and_pricing_tenant_isolation(construction_seed, seeded):
    catalogue = await CatalogueService(seeded["session"]).search(
        organization_id=seeded["org"].id, category="cement"
    )
    assert catalogue.count == 1
    assert catalogue.items[0].name == "Synthetic cement"
    assert catalogue.items[0].brand_name == "Synthetic Test Brand"

    outsider = await CatalogueService(seeded["session"]).search(
        organization_id=seeded["other_org"].id
    )
    assert outsider.count == 0

    search = await RegionalPricingService(seeded["session"]).search(
        organization_id=seeded["org"].id, region="Lahore", currency="PKR"
    )
    assert len(search.prices) == 7
    assert search.unavailable == []
    assert all(p.freshness == "FRESH" for p in search.prices)


@pytest.mark.asyncio
async def test_price_freshness_confidence_and_currency(construction_seed, seeded):
    service = RegionalPricingService(seeded["session"])
    stale = construction_seed["prices"]["cement"]
    stale.observation_date = date.today() - timedelta(days=200)
    low_conf = construction_seed["prices"]["steel_rebar"]
    low_conf.confidence_score = Decimal("0.2000")
    await seeded["session"].flush()

    assert service.classify(stale, currency="PKR").freshness == "STALE"
    assert service.classify(low_conf, currency="PKR").freshness == "STALE"
    assert service.classify(construction_seed["prices"]["sand"], currency="USD").freshness == "UNAVAILABLE"

    evidence = await service.evidence_map(
        organization_id=seeded["org"].id,
        material_keys=MATERIAL_CATEGORY,
        region="Lahore",
        currency="PKR",
    )
    assert evidence["cement"].freshness == "STALE"
    assert evidence["steel_rebar"].freshness == "STALE"
    assert evidence["bricks"].freshness == "FRESH"
    assert evidence["tiles"].unit_price is not None


@pytest.mark.asyncio
async def test_record_price_validation(construction_seed, seeded):
    service = RegionalPricingService(seeded["session"])
    material = construction_seed["items"]["cement"]
    good = await service.record_price(
        organization_id=seeded["org"].id,
        payload=PriceRecordInput(
            material_id=material.id, region="Karachi", unit=material.unit,
            unit_price="1500.00", source="SYNTHETIC_TEST_FIXTURE",
            observation_date=date.today(),
        ),
    )
    assert good.currency == "PKR"
    with pytest.raises(ValidationAppError):
        await service.record_price(
            organization_id=seeded["org"].id,
            payload=PriceRecordInput(
                material_id=material.id, region="Karachi", unit=material.unit,
                unit_price="1500.00", source="SYNTHETIC_TEST_FIXTURE",
                observation_date=date.today() + timedelta(days=1),
            ),
        )
    with pytest.raises(ValidationAppError):
        await service.record_price(
            organization_id=seeded["org"].id,
            payload=PriceRecordInput(
                material_id=material.id, region="Karachi", unit="ton",
                unit_price="1500.00", source="SYNTHETIC_TEST_FIXTURE",
                observation_date=date.today(),
            ),
        )


@pytest.mark.asyncio
async def test_boq_and_calculation_persistence(construction_seed, seeded):
    from app.estimation.schemas import ProjectSpecInput

    prices = await RegionalPricingService(seeded["session"]).evidence_map(
        organization_id=seeded["org"].id,
        material_keys=MATERIAL_CATEGORY,
        region="Lahore",
        currency="PKR",
    )
    boq = compute_boq(
        ProjectSpecInput(area=10, area_unit="marla", floors=2),
        prices=prices, currency="PKR", region="Lahore",
        project_id=seeded["project"].id,
    )
    service = CalculationPersistenceService(seeded["session"])
    record = await service.save_boq(
        organization_id=seeded["org"].id,
        user_id=seeded["user"].id,
        project_id=seeded["project"].id,
        boq=boq,
        classification=EstimateClassification.PRELIMINARY,
    )
    assert record.calculation_engine_version == ENGINE_VERSION
    assert record.classification == EstimateClassification.PRELIMINARY
    boqs = await service.list_boqs(organization_id=seeded["org"].id, project_id=seeded["project"].id)
    assert len(boqs) == 1
    calcs = await service.list_calculations(organization_id=seeded["org"].id, project_id=seeded["project"].id)
    assert len(calcs) == 1
    assert calcs[0].formula_version == FORMULA_VERSION
    assert calcs[0].is_deterministic is True
