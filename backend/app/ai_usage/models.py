from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, Date, DateTime, ForeignKey, JSON, Numeric, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import AIMode, ProviderType, RequestStatus, TaskType
from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class AIUsageRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin):
    __tablename__ = "ai_usage_records"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    request_id: Mapped[str] = mapped_column(
        ForeignKey("ai_request_records.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider_type: Mapped[ProviderType] = mapped_column(str_enum(ProviderType), nullable=False)
    model_id: Mapped[str] = mapped_column(String(200), nullable=False)
    ai_mode: Mapped[AIMode] = mapped_column(str_enum(AIMode), nullable=False)
    task_type: Mapped[TaskType] = mapped_column(str_enum(TaskType), nullable=False)
    prompt_tokens: Mapped[int] = mapped_column(default=0, nullable=False)
    completion_tokens: Mapped[int] = mapped_column(default=0, nullable=False)
    total_tokens: Mapped[int] = mapped_column(default=0, nullable=False)
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), default=Decimal("0"), nullable=False
    )
    latency_ms: Mapped[int] = mapped_column(default=0, nullable=False)
    status: Mapped[RequestStatus] = mapped_column(str_enum(RequestStatus), nullable=False)
    normalized_error_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ManagedAIPlan(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "managed_ai_plans"

    name: Mapped[str] = mapped_column(String(120), unique=True, nullable=False)
    monthly_credit_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    monthly_token_limit: Mapped[int] = mapped_column(nullable=False)
    allowed_models_json: Mapped[list] = mapped_column(JSON, default=list, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ManagedAIQuota(Base, UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin):
    __tablename__ = "managed_ai_quotas"

    plan_id: Mapped[str] = mapped_column(
        ForeignKey("managed_ai_plans.id", ondelete="RESTRICT"), nullable=False
    )
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    period_end: Mapped[date] = mapped_column(Date, nullable=False)
    credit_limit_usd: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    credits_used_usd: Mapped[Decimal] = mapped_column(
        Numeric(18, 6), default=Decimal("0"), nullable=False
    )
    token_limit: Mapped[int] = mapped_column(nullable=False)
    tokens_used: Mapped[int] = mapped_column(default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class ProviderHealthEvent(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    """Auditable provider/model health and circuit-breaker state transitions."""

    __tablename__ = "ai_provider_health_events"

    provider_type: Mapped[ProviderType] = mapped_column(str_enum(ProviderType), nullable=False)
    model_id: Mapped[str | None] = mapped_column(String(200), index=True, nullable=True)
    previous_status: Mapped[str] = mapped_column(String(32), nullable=False)
    new_status: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_circuit_state: Mapped[str] = mapped_column(String(16), nullable=False)
    new_circuit_state: Mapped[str] = mapped_column(String(16), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
