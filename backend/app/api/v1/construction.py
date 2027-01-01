from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_tools.registry import ToolContext
from app.api.v1.dependencies import (
    AuthContext,
    get_container,
    get_session,
    require_permission,
)
from app.api.v1.envelope import success
from app.core.enums import Permission
from app.estimation.schemas import PriceRecordInput
from app.estimation.services import (
    CalculationPersistenceService,
    CatalogueService,
    RegionalPricingService,
    SpecificationService,
)

router = APIRouter(prefix="/construction", tags=["construction"])


class ConstructionToolInvoke(BaseModel):
    arguments: dict[str, Any] = Field(default_factory=dict)
    confirm: bool = False
    confirmation_id: str | None = None


@router.get("/tools")
async def list_tools(
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROJECT_READ))],
    request: Request,
    container=Depends(get_container),
):
    specs = container.tools._tools.values()
    return success(
        [
            {
                "name": spec.name,
                "purpose": spec.purpose,
                "state_changing": spec.state_changing,
                "required_permission": spec.required_permission.value,
                "input_schema": spec.input_schema.model_json_schema(),
            }
            for spec in specs
            if spec.required_permission in auth.permissions
        ],
        request,
    )


@router.post("/tools/{tool_name}")
async def invoke_tool(
    tool_name: str,
    payload: ConstructionToolInvoke,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROJECT_READ))],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    container=Depends(get_container),
):
    context = ToolContext(
        organization_id=auth.organization_id,
        user_id=auth.user_id,
        project_id=payload.arguments.get("project_id"),
        session=session,
        permissions=auth.permissions,
        confirm=payload.confirm,
        confirmation_token=payload.confirmation_id,
    )
    result = await container.tools.execute(tool_name, payload.arguments, context)
    return success(result, request)


@router.get("/catalogue")
async def get_catalogue(
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROJECT_READ))],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    category: str | None = None,
    name_query: str | None = None,
    limit: int = 100,
):
    result = await CatalogueService(session).search(
        organization_id=auth.organization_id,
        category=category,
        name_query=name_query,
        limit=limit,
    )
    return success(result.model_dump(mode="json"), request)


@router.get("/prices")
async def get_prices(
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROJECT_READ))],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
    region: str = "Lahore",
    currency: str = "PKR",
    category: str | None = None,
):
    result = await RegionalPricingService(session).search(
        organization_id=auth.organization_id,
        region=region,
        currency=currency,
        category=category,
    )
    return success(result.model_dump(mode="json"), request)


@router.post("/prices")
async def record_price(
    payload: PriceRecordInput,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROJECT_WRITE))],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    record = await RegionalPricingService(session).record_price(
        organization_id=auth.organization_id, payload=payload
    )
    return success(
        {
            "id": record.id,
            "material_id": record.material_id,
            "region": record.region,
            "unit": record.unit,
            "unit_price": str(record.unit_price),
            "currency": record.currency,
            "source": record.source,
            "observation_date": record.observation_date.isoformat(),
            "confidence_score": str(record.confidence_score),
        },
        request,
        status_code=201,
    )


@router.get("/projects/{project_id}/specifications")
async def get_specifications(
    project_id: str,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROJECT_READ))],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    result = await SpecificationService(session).get_details(
        organization_id=auth.organization_id, project_id=project_id
    )
    return success(result.model_dump(mode="json"), request)


@router.get("/projects/{project_id}/boqs")
async def list_boqs(
    project_id: str,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROJECT_READ))],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    records = await CalculationPersistenceService(session).list_boqs(
        organization_id=auth.organization_id, project_id=project_id
    )
    return success(
        [
            {
                "id": r.id,
                "version": r.version,
                "classification": r.classification.value,
                "currency": r.currency,
                "totals_json": r.totals_json,
                "calculation_engine_version": r.calculation_engine_version,
                "created_at": r.created_at.isoformat(),
            }
            for r in records
        ],
        request,
    )


@router.get("/projects/{project_id}/calculations")
async def list_calculations(
    project_id: str,
    auth: Annotated[AuthContext, Depends(require_permission(Permission.PROJECT_READ))],
    session: Annotated[AsyncSession, Depends(get_session)],
    request: Request,
):
    records = await CalculationPersistenceService(session).list_calculations(
        organization_id=auth.organization_id, project_id=project_id
    )
    return success(
        [
            {
                "id": r.id,
                "boq_id": r.boq_id,
                "calculation_type": r.calculation_type,
                "formula_version": r.formula_version,
                "classification": r.classification.value,
                "is_deterministic": r.is_deterministic,
                "outputs_json": r.outputs_json,
                "created_at": r.created_at.isoformat(),
            }
            for r in records
        ],
        request,
    )
