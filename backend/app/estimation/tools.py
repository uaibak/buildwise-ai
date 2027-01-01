from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_tools.confirmation import ConfirmationService
from app.ai_tools.registry import ToolContext, ToolRegistry, ToolSpec
from app.catalogue.models import RegionalPriceRecord
from app.core.enums import Permission
from app.core.errors import TenantAccessError
from app.db.audit import AuditService
from app.estimation.config import DEFAULT_CURRENCY, MATERIAL_CATEGORY
from app.estimation.engine import (
    build_quotation,
    compare_materials as compare_materials_engine,
    compute_budget_scenarios,
    compute_boq,
    compute_quantities,
)
from app.estimation.schemas import (
    MaterialComparisonItem,
    PriceEvidence,
    ProjectSpecInput,
)
from app.estimation.services import (
    CalculationPersistenceService,
    CatalogueService,
    RegionalPricingService,
    SpecificationService,
)
from app.projects.models import Project


class GetProjectDetailsArgs(BaseModel):
    project_id: str = Field(min_length=1, max_length=36)


class GetMaterialCatalogueArgs(BaseModel):
    category: str | None = None
    name_query: str | None = None
    limit: int = Field(default=50, ge=1, le=200)


class SearchRegionalPricesArgs(BaseModel):
    region: str = Field(min_length=1, max_length=120)
    currency: str = Field(default=DEFAULT_CURRENCY, min_length=3, max_length=3)
    category: str | None = None


class CalculateConstructionQuantitiesArgs(BaseModel):
    area: float = Field(gt=0)
    area_unit: str = "sq_ft"
    floors: int = Field(default=1, ge=1, le=30)
    rooms: int = Field(default=0, ge=0, le=100)
    quality_tier: Literal["economy", "standard", "premium"] = "standard"
    coverage_ratio_override: float | None = Field(default=None, gt=0, le=1)
    project_id: str | None = None


class GenerateBOQArgs(BaseModel):
    area: float = Field(gt=0)
    area_unit: str = "sq_ft"
    floors: int = Field(default=1, ge=1, le=30)
    rooms: int = Field(default=0, ge=0, le=100)
    quality_tier: Literal["economy", "standard", "premium"] = "standard"
    coverage_ratio_override: float | None = Field(default=None, gt=0, le=1)
    region: str = Field(default="Lahore", min_length=1, max_length=120)
    currency: str = Field(default=DEFAULT_CURRENCY, min_length=3, max_length=3)
    project_id: str = Field(min_length=1, max_length=36)


class CompareMaterialsArgs(BaseModel):
    category: str = Field(min_length=1, max_length=100)
    region: str = Field(default="Lahore", min_length=1, max_length=120)
    currency: str = Field(default=DEFAULT_CURRENCY, min_length=3, max_length=3)
    quantity: str | None = None


class CalculateBudgetScenariosArgs(BaseModel):
    area: float = Field(gt=0)
    area_unit: str = "sq_ft"
    floors: int = Field(default=1, ge=1, le=30)
    quality_tier: Literal["economy", "standard", "premium"] = "standard"
    coverage_ratio_override: float | None = Field(default=None, gt=0, le=1)
    region: str = Field(default="Lahore", min_length=1, max_length=120)
    currency: str = Field(default=DEFAULT_CURRENCY, min_length=3, max_length=3)
    project_id: str | None = None


class GenerateQuotationArgs(GenerateBOQArgs):
    valid_for_days: int = Field(default=30, ge=1, le=365)


async def _verify_project(session: AsyncSession, *, organization_id: str, project_id: str | None) -> None:
    if project_id is None:
        return
    project = await session.get(Project, project_id)
    if project is None or project.organization_id != organization_id:
        raise TenantAccessError("Project does not belong to this organization")


def _spec(args: BaseModel) -> ProjectSpecInput:
    return ProjectSpecInput.model_validate(args.model_dump(exclude_none=True))


async def _prices(
    session: AsyncSession, *, organization_id: str, region: str, currency: str
) -> dict[str, PriceEvidence]:
    return await RegionalPricingService(session).evidence_map(
        organization_id=organization_id,
        material_keys=MATERIAL_CATEGORY,
        region=region,
        currency=currency,
    )


async def _handle_get_project_details(args: GetProjectDetailsArgs, context: ToolContext) -> dict[str, Any]:
    return (
        await SpecificationService(context.session).get_details(
            organization_id=context.organization_id, project_id=args.project_id
        )
    ).model_dump(mode="json")


async def _handle_get_material_catalogue(args: GetMaterialCatalogueArgs, context: ToolContext) -> dict[str, Any]:
    return (
        await CatalogueService(context.session).search(
            organization_id=context.organization_id,
            category=args.category,
            name_query=args.name_query,
            limit=args.limit,
        )
    ).model_dump(mode="json")


async def _handle_search_regional_prices(args: SearchRegionalPricesArgs, context: ToolContext) -> dict[str, Any]:
    return (
        await RegionalPricingService(context.session).search(
            organization_id=context.organization_id,
            region=args.region,
            currency=args.currency,
            category=args.category,
        )
    ).model_dump(mode="json")


async def _handle_calculate_quantities(
    args: CalculateConstructionQuantitiesArgs, context: ToolContext
) -> dict[str, Any]:
    await _verify_project(context.session, organization_id=context.organization_id, project_id=args.project_id)
    return compute_quantities(_spec(args)).model_dump(mode="json")


async def _handle_generate_boq(args: GenerateBOQArgs, context: ToolContext) -> dict[str, Any]:
    await _verify_project(context.session, organization_id=context.organization_id, project_id=args.project_id)
    price_map = await _prices(
        context.session,
        organization_id=context.organization_id,
        region=args.region,
        currency=args.currency,
    )
    boq = compute_boq(
        _spec(args),
        prices=price_map,
        currency=args.currency,
        region=args.region,
        project_id=args.project_id,
    )
    record = await CalculationPersistenceService(context.session).save_boq(
        organization_id=context.organization_id,
        user_id=context.user_id,
        project_id=args.project_id,
        boq=boq,
    )
    await AuditService(context.session).record(
        action="construction.boq.generated",
        resource_type="boq_record",
        resource_id=record.id,
        organization_id=context.organization_id,
        actor_user_id=context.user_id,
        metadata={"project_id": args.project_id, "engine_version": boq.engine_version},
    )
    return boq.model_copy(update={"boq_record_id": record.id}).model_dump(mode="json")


async def _handle_compare_materials(args: CompareMaterialsArgs, context: ToolContext) -> dict[str, Any]:
    catalogue = await CatalogueService(context.session).search(
        organization_id=context.organization_id, category=args.category
    )
    pricing = RegionalPricingService(context.session)
    items: list[MaterialComparisonItem] = []
    for material in catalogue.items:
        rows = (
            await context.session.execute(
                select(RegionalPriceRecord)
                .where(
                    RegionalPriceRecord.organization_id == context.organization_id,
                    RegionalPriceRecord.material_id == material.id,
                    RegionalPriceRecord.region.ilike(args.region),
                    RegionalPriceRecord.currency == args.currency,
                )
                .order_by(RegionalPriceRecord.observation_date.desc())
                .limit(5)
            )
        ).scalars().all()
        evidence = pricing.classify(rows[0], currency=args.currency) if rows else PriceEvidence(
            material_name=material.name,
            region=args.region,
            unit=material.unit,
            unit_price=None,
            currency=args.currency,
            freshness="UNAVAILABLE",
            note="No verified regional price record",
        )
        evidence.material_id = material.id
        evidence.material_name = material.name
        if evidence.freshness == "FRESH":
            for row in rows[1:]:
                candidate = pricing.classify(row, currency=args.currency)
                if candidate.freshness == "FRESH" and candidate.unit_price is not None:
                    if evidence.unit_price is None or float(candidate.unit_price) < float(evidence.unit_price):
                        evidence = candidate
                        evidence.material_id = material.id
                        evidence.material_name = material.name
        items.append(
            MaterialComparisonItem(
                material_id=material.id,
                name=material.name,
                category=material.category,
                unit=material.unit,
                evidence=evidence,
            )
        )
    return compare_materials_engine(
        items=items,
        region=args.region,
        currency=args.currency,
        quantity_value=args.quantity,
    ).model_dump(mode="json")


async def _handle_budget_scenarios(
    args: CalculateBudgetScenariosArgs, context: ToolContext
) -> dict[str, Any]:
    await _verify_project(context.session, organization_id=context.organization_id, project_id=args.project_id)
    price_map = await _prices(
        context.session,
        organization_id=context.organization_id,
        region=args.region,
        currency=args.currency,
    )
    boq = compute_boq(
        _spec(args), prices=price_map, currency=args.currency,
        region=args.region, project_id=args.project_id,
    )
    return compute_budget_scenarios(boq).model_dump(mode="json")


async def _handle_generate_quotation(args: GenerateQuotationArgs, context: ToolContext) -> dict[str, Any]:
    await _verify_project(context.session, organization_id=context.organization_id, project_id=args.project_id)
    price_map = await _prices(
        context.session,
        organization_id=context.organization_id,
        region=args.region,
        currency=args.currency,
    )
    boq = compute_boq(
        _spec(args), prices=price_map, currency=args.currency,
        region=args.region, project_id=args.project_id,
    )
    record = await CalculationPersistenceService(context.session).save_boq(
        organization_id=context.organization_id,
        user_id=context.user_id,
        project_id=args.project_id,
        boq=boq,
    )
    quotation = build_quotation(
        boq,
        region=args.region,
        project_id=args.project_id,
        valid_for_days=args.valid_for_days,
    )
    await AuditService(context.session).record(
        action="construction.quotation.generated",
        resource_type="boq_record",
        resource_id=record.id,
        organization_id=context.organization_id,
        actor_user_id=context.user_id,
        metadata={
            "quotation_id": quotation.quotation_id,
            "classification": quotation.classification.value,
            "engine_version": quotation.engine_version,
        },
    )
    return quotation.model_dump(mode="json")


TOOL_SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="get_project_details",
        purpose="Return project metadata and the latest versioned, user-confirmed project specifications.",
        input_schema=GetProjectDetailsArgs,
        handler=_handle_get_project_details,
        state_changing=False,
        required_permission=Permission.PROJECT_READ,
    ),
    ToolSpec(
        name="get_material_catalogue",
        purpose="Search the tenant material and product catalogue by category or name.",
        input_schema=GetMaterialCatalogueArgs,
        handler=_handle_get_material_catalogue,
        state_changing=False,
        required_permission=Permission.PROJECT_READ,
    ),
    ToolSpec(
        name="search_regional_prices",
        purpose="Look up verified regional price records with source, observation date, currency, confidence and freshness.",
        input_schema=SearchRegionalPricesArgs,
        handler=_handle_search_regional_prices,
        state_changing=False,
        required_permission=Permission.PROJECT_READ,
    ),
    ToolSpec(
        name="calculate_construction_quantities",
        purpose="Deterministically compute material quantity takeoffs from versioned Pakistani construction coefficients.",
        input_schema=CalculateConstructionQuantitiesArgs,
        handler=_handle_calculate_quantities,
        state_changing=False,
        required_permission=Permission.PROJECT_READ,
    ),
    ToolSpec(
        name="generate_boq",
        purpose="Deterministically compute and persist a Bill of Quantities using verified prices only; requires explicit user confirmation before saving.",
        input_schema=GenerateBOQArgs,
        handler=_handle_generate_boq,
        state_changing=True,
        required_permission=Permission.PROJECT_WRITE,
    ),
    ToolSpec(
        name="compare_materials",
        purpose="Compare catalogue materials using verified regional prices without fabricating missing prices.",
        input_schema=CompareMaterialsArgs,
        handler=_handle_compare_materials,
        state_changing=False,
        required_permission=Permission.PROJECT_READ,
    ),
    ToolSpec(
        name="calculate_budget_scenarios",
        purpose="Deterministically compute LOW/BASE/HIGH budget scenarios from the base BOQ.",
        input_schema=CalculateBudgetScenariosArgs,
        handler=_handle_budget_scenarios,
        state_changing=False,
        required_permission=Permission.PROJECT_READ,
    ),
    ToolSpec(
        name="generate_quotation",
        purpose="Deterministically produce and persist a classified quotation from the BOQ; requires explicit user confirmation.",
        input_schema=GenerateQuotationArgs,
        handler=_handle_generate_quotation,
        state_changing=True,
        required_permission=Permission.PROJECT_WRITE,
    ),
)


def build_tool_registry(confirmations: ConfirmationService | None = None) -> ToolRegistry:
    registry = ToolRegistry(confirmations)
    for spec in TOOL_SPECS:
        registry.register(spec)
    return registry
