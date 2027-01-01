from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, JSON, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import EstimateClassification
from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class BOQRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin):
    __tablename__ = "boq_records"

    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    version: Mapped[int] = mapped_column(default=1, nullable=False)
    classification: Mapped[EstimateClassification] = mapped_column(
        str_enum(EstimateClassification), nullable=False
    )
    currency: Mapped[str] = mapped_column(String(3), default="PKR", nullable=False)
    items_json: Mapped[list] = mapped_column(JSON, nullable=False)
    totals_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    calculation_engine_version: Mapped[str] = mapped_column(String(40), nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)


class CalculationRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin):
    __tablename__ = "calculation_records"

    project_id: Mapped[str] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True, nullable=False
    )
    boq_id: Mapped[str | None] = mapped_column(
        ForeignKey("boq_records.id", ondelete="SET NULL"), nullable=True
    )
    calculation_type: Mapped[str] = mapped_column(String(80), nullable=False)
    formula_version: Mapped[str] = mapped_column(String(40), nullable=False)
    inputs_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    outputs_json: Mapped[dict] = mapped_column(JSON, nullable=False)
    classification: Mapped[EstimateClassification] = mapped_column(
        str_enum(EstimateClassification), nullable=False
    )
    is_deterministic: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_by: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
