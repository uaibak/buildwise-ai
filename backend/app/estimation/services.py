from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Mapping

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.catalogue.models import MaterialBrand, MaterialCatalogueItem, RegionalPriceRecord
from app.core.enums import EstimateClassification
from app.core.errors import TenantAccessError, ValidationAppError
from app.estimation.config import (
    ENGINE_VERSION,
    FORMULA_VERSION,
    MAX_PRICE_AGE_DAYS,
    MIN_PRICE_CONFIDENCE,
)
from app.estimation.models import BOQRecord, CalculationRecord
from app.estimation.schemas import (
    BOQResult,
    CatalogueResult,
    MaterialCatalogueItemPublic,
    PriceEvidence,
    PriceRecordInput,
    ProjectDetailsResult,
    RegionalPriceResult,
)
from app.estimation.units import money_str
from app.projects.models import Project, ProjectSpecification


class SpecificationService:
    """Tenant-scoped project specification management with versioning."""

    def __init__(self, session: AsyncSession, audit: Any | None = None) -> None:
        self._session = session
        self._audit = audit

    async def _project(self, *, organization_id: str, project_id: str) -> Project:
        project = await self._session.get(Project, project_id)
        if project is None or project.organization_id != organization_id:
            raise TenantAccessError("Project does not belong to this organization")
        return project

    async def get_details(self, *, organization_id: str, project_id: str) -> ProjectDetailsResult:
        project = await self._project(organization_id=organization_id, project_id=project_id)
        rows = (
            await self._session.execute(
                select(ProjectSpecification)
                .where(
                    ProjectSpecification.organization_id == organization_id,
                    ProjectSpecification.project_id == project_id,
                )
                .order_by(ProjectSpecification.version.asc())
            )
        ).scalars().all()
        specs: dict[str, Any] = {}
        version = 0
        confirmed = True
        for row in rows:
            specs[row.key] = row.value_json
            version = max(version, row.version)
            confirmed = confirmed and row.confirmed_by_user
        return ProjectDetailsResult(
            project_id=project.id,
            name=project.name,
            region=project.region,
            city=None,
            country_code=project.country_code,
            currency=project.currency,
            specifications=specs,
            specification_version=version,
            confirmed_by_user=confirmed if specs else False,
        )

    async def set_specification(
        self,
        *,
        organization_id: str,
        project_id: str,
        user_id: str,
        key: str,
        value: Any,
        unit: str | None = None,
        confirmed_by_user: bool = False,
    ) -> ProjectDetailsResult:
        await self._project(organization_id=organization_id, project_id=project_id)
        if not key or len(key) > 100:
            raise ValidationAppError("Invalid specification key")
        existing = (
            await self._session.execute(
                select(ProjectSpecification).where(
                    ProjectSpecification.organization_id == organization_id,
                    ProjectSpecification.project_id == project_id,
                    ProjectSpecification.key == key,
                )
            )
        ).scalars().first()
        if existing is None:
            row = ProjectSpecification(
                organization_id=organization_id,
                project_id=project_id,
                key=key,
                value_json=value if isinstance(value, dict) else {"value": value},
                unit=unit,
                version=1,
                source="user",
                confirmed_by_user=confirmed_by_user,
            )
            self._session.add(row)
        else:
            existing.value_json = value if isinstance(value, dict) else {"value": value}
            existing.unit = unit
            existing.version += 1
            existing.confirmed_by_user = confirmed_by_user
        await self._session.flush()
        if self._audit is not None:
            await self._audit.record(
                action="construction.specification.updated",
                resource_type="project_specification",
                resource_id=project_id,
                organization_id=organization_id,
                actor_user_id=user_id,
                metadata={"key": key, "confirmed_by_user": confirmed_by_user},
            )
        return await self.get_details(organization_id=organization_id, project_id=project_id)


class CatalogueService:
    """Tenant-scoped material and brand catalogue access."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search(
        self,
        *,
        organization_id: str,
        category: str | None = None,
        name_query: str | None = None,
        limit: int = 100,
    ) -> CatalogueResult:
        stmt = (
            select(MaterialCatalogueItem, MaterialBrand.name)
            .outerjoin(MaterialBrand, MaterialCatalogueItem.brand_id == MaterialBrand.id)
            .where(
                MaterialCatalogueItem.organization_id == organization_id,
                MaterialCatalogueItem.is_active.is_(True),
            )
        )
        if category:
            stmt = stmt.where(MaterialCatalogueItem.category == category.lower())
        if name_query:
            stmt = stmt.where(MaterialCatalogueItem.name.ilike(f"%{name_query}%"))
        rows = (await self._session.execute(stmt.limit(min(max(limit, 1), 200)))).all()
        items = [
            MaterialCatalogueItemPublic(
                id=item.id,
                name=item.name,
                category=item.category,
                unit=item.unit,
                brand_name=brand_name,
                specification_json=item.specification_json or {},
            )
            for item, brand_name in rows
        ]
        return CatalogueResult(items=items, count=len(items))

    async def get_item(self, *, organization_id: str, material_id: str) -> MaterialCatalogueItem:
        item = await self._session.get(MaterialCatalogueItem, material_id)
        if item is None or item.organization_id != organization_id:
            raise TenantAccessError("Material does not belong to this organization")
        return item


class RegionalPricingService:
    """Verified regional price lookup with explicit staleness/confidence classification.

    Never fabricates, interpolates, or substitutes market prices.
    """

    def __init__(
        self,
        session: AsyncSession,
        *,
        max_age_days: int = MAX_PRICE_AGE_DAYS,
        min_confidence: Decimal = MIN_PRICE_CONFIDENCE,
        today: date | None = None,
    ) -> None:
        self._session = session
        self._max_age_days = max_age_days
        self._min_confidence = min_confidence
        self._today = today or date.today()

    def classify(self, record: RegionalPriceRecord, *, currency: str) -> PriceEvidence:
        age_days = (self._today - record.observation_date).days
        confidence = Decimal(record.confidence_score)
        if record.currency != currency:
            freshness = "UNAVAILABLE"
            note = "Price currency does not match project currency"
        elif record.is_stale or confidence < self._min_confidence or age_days > self._max_age_days or age_days < 0:
            freshness = "STALE"
            note = "Price is stale, low-confidence, or outside the freshness window"
        else:
            freshness = "FRESH"
            note = record.notes
        return PriceEvidence(
            material_id=record.material_id,
            material_name="",
            region=record.region,
            unit=record.unit,
            unit_price=money_str(Decimal(record.unit_price)),
            currency=record.currency,
            source=record.source,
            observation_date=record.observation_date,
            confidence_score=f"{confidence:.4f}",
            freshness=freshness,
            note=note,
        )

    async def search(
        self,
        *,
        organization_id: str,
        region: str,
        currency: str,
        category: str | None = None,
    ) -> RegionalPriceResult:
        stmt = (
            select(RegionalPriceRecord, MaterialCatalogueItem)
            .join(MaterialCatalogueItem, RegionalPriceRecord.material_id == MaterialCatalogueItem.id)
            .where(
                RegionalPriceRecord.organization_id == organization_id,
                RegionalPriceRecord.region.ilike(region),
                RegionalPriceRecord.currency == currency,
                MaterialCatalogueItem.is_active.is_(True),
            )
        )
        if category:
            stmt = stmt.where(MaterialCatalogueItem.category == category.lower())
        rows = (await self._session.execute(stmt.order_by(RegionalPriceRecord.observation_date.desc()))).all()
        prices: list[PriceEvidence] = []
        for record, material in rows:
            evidence = self.classify(record, currency=currency)
            evidence.material_name = material.name
            prices.append(evidence)
        available_names = {p.material_name for p in prices if p.freshness == "FRESH"}
        all_names = {material.name for _, material in rows}
        return RegionalPriceResult(
            region=region,
            currency=currency,
            prices=prices,
            unavailable=sorted(all_names - available_names),
        )

    async def evidence_map(
        self,
        *,
        organization_id: str,
        material_keys: Mapping[str, str],
        region: str,
        currency: str,
    ) -> dict[str, PriceEvidence]:
        """Return one evidence entry per canonical material key.

        Only FRESH records with matching currency and expected unit are eligible for
        authoritative calculations. When absent, returns STALE or UNAVAILABLE evidence.
        """
        categories = set(material_keys.values())
        records = (
            await self._session.execute(
                select(RegionalPriceRecord, MaterialCatalogueItem)
                .join(MaterialCatalogueItem, RegionalPriceRecord.material_id == MaterialCatalogueItem.id)
                .where(
                    RegionalPriceRecord.organization_id == organization_id,
                    RegionalPriceRecord.region.ilike(region),
                    RegionalPriceRecord.currency == currency,
                    MaterialCatalogueItem.category.in_(categories),
                    MaterialCatalogueItem.is_active.is_(True),
                )
                .order_by(
                    RegionalPriceRecord.observation_date.desc(),
                    RegionalPriceRecord.confidence_score.desc(),
                )
            )
        ).all()
        by_key: dict[str, PriceEvidence] = {}
        for key, category in material_keys.items():
            candidates = [
                (record, material)
                for record, material in records
                if material.category == category
            ]
            if not candidates:
                by_key[key] = PriceEvidence(
                    material_name=category,
                    region=region,
                    unit="",
                    unit_price=None,
                    currency=currency,
                    freshness="UNAVAILABLE",
                    note=f"No verified {category} price record for {region}",
                )
                continue
            selected = None
            for record, material in candidates:
                evidence = self.classify(record, currency=currency)
                evidence.material_name = material.name
                if evidence.freshness == "FRESH":
                    selected = evidence
                    break
                if selected is None:
                    selected = evidence
            assert selected is not None
            by_key[key] = selected
        return by_key

    async def record_price(
        self, *, organization_id: str, payload: PriceRecordInput
    ) -> RegionalPriceRecord:
        material = await CatalogueService(self._session).get_item(
            organization_id=organization_id, material_id=payload.material_id
        )
        if payload.observation_date > self._today:
            raise ValidationAppError("Observation date cannot be in the future")
        price = Decimal(payload.unit_price)
        if not price.is_finite() or price <= 0:
            raise ValidationAppError("Unit price must be greater than zero")
        if payload.unit.strip().lower() != material.unit.strip().lower():
            raise ValidationAppError("Price unit must match the catalogue item unit")
        record = RegionalPriceRecord(
            organization_id=organization_id,
            material_id=material.id,
            region=payload.region,
            unit=material.unit,
            unit_price=price,
            currency=payload.currency,
            source=payload.source,
            observation_date=payload.observation_date,
            confidence_score=Decimal(str(payload.confidence_score)),
            is_stale=False,
            notes=payload.notes,
        )
        self._session.add(record)
        await self._session.flush()
        return record


class CalculationPersistenceService:
    """Persist deterministic calculation outputs as immutable, tenant-scoped records."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def save_boq(
        self,
        *,
        organization_id: str,
        user_id: str,
        project_id: str | None,
        boq: BOQResult,
        classification: EstimateClassification = EstimateClassification.PRELIMINARY,
    ) -> BOQRecord:
        if project_id is not None:
            project = await self._session.get(Project, project_id)
            if project is None or project.organization_id != organization_id:
                raise TenantAccessError("Project does not belong to this organization")
        version = 1
        if project_id is not None:
            existing = (
                await self._session.execute(
                    select(BOQRecord).where(
                        BOQRecord.organization_id == organization_id,
                        BOQRecord.project_id == project_id,
                    )
                )
            ).scalars().all()
            version = max((row.version for row in existing), default=0) + 1
        record = BOQRecord(
            organization_id=organization_id,
            project_id=project_id,
            version=version,
            classification=classification,
            currency=boq.totals.currency,
            items_json=[line.model_dump(mode="json") for line in boq.lines],
            totals_json=boq.totals.model_dump(mode="json"),
            calculation_engine_version=ENGINE_VERSION,
            created_by=user_id,
        )
        self._session.add(record)
        await self._session.flush()
        calc = CalculationRecord(
            organization_id=organization_id,
            project_id=project_id,
            boq_id=record.id,
            calculation_type="boq_generation",
            formula_version=FORMULA_VERSION,
            inputs_json={"engine_version": ENGINE_VERSION, "classification": classification.value},
            outputs_json=boq.totals.model_dump(mode="json"),
            classification=classification,
            is_deterministic=True,
            created_by=user_id,
        )
        self._session.add(calc)
        await self._session.flush()
        return record

    async def list_boqs(self, *, organization_id: str, project_id: str | None = None) -> list[BOQRecord]:
        stmt = select(BOQRecord).where(BOQRecord.organization_id == organization_id)
        if project_id:
            stmt = stmt.where(BOQRecord.project_id == project_id)
        return list((await self._session.execute(stmt.order_by(BOQRecord.created_at.desc()))).scalars().all())

    async def list_calculations(self, *, organization_id: str, project_id: str | None = None) -> list[CalculationRecord]:
        stmt = select(CalculationRecord).where(CalculationRecord.organization_id == organization_id)
        if project_id:
            stmt = stmt.where(CalculationRecord.project_id == project_id)
        return list((await self._session.execute(stmt.order_by(CalculationRecord.created_at.desc()))).scalars().all())
