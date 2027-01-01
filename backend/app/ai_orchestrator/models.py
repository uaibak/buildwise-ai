from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, JSON, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import (
    AIMode,
    ConnectionStatus,
    ModelCapability,
    PreferenceScope,
    ProviderType,
    RequestStatus,
    TaskType,
)
from app.db.base import Base, TenantMixin, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class AIPreference(Base, UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin):
    __tablename__ = "ai_preferences"
    __table_args__ = (
        UniqueConstraint("scope", "organization_id", "user_id", "project_id",
                         name="uq_ai_preference_scope"),
    )

    scope: Mapped[PreferenceScope] = mapped_column(str_enum(PreferenceScope), nullable=False)
    user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True
    )
    mode: Mapped[AIMode] = mapped_column(str_enum(AIMode), nullable=False)
    provider_connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("ai_provider_connections.id", ondelete="SET NULL"), nullable=True
    )
    model_id: Mapped[str | None] = mapped_column(
        ForeignKey("ai_models.id", ondelete="SET NULL"), nullable=True
    )
    third_party_disclosure_ack: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    require_mode_switch_confirmation: Mapped[bool] = mapped_column(
        Boolean, default=True, nullable=False
    )
    updated_by: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)


class AIProviderConnection(Base, UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin):
    __tablename__ = "ai_provider_connections"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    provider_type: Mapped[ProviderType] = mapped_column(str_enum(ProviderType), nullable=False)
    display_name: Mapped[str] = mapped_column(String(150), nullable=False)
    endpoint_url: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    is_custom_endpoint: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    masked_credential_hint: Mapped[str] = mapped_column(String(32), nullable=False)
    encrypted_secret: Mapped[str] = mapped_column(Text, nullable=False)
    encryption_key_id: Mapped[str] = mapped_column(String(120), nullable=False)
    secret_ref: Mapped[str] = mapped_column(String(36), nullable=False, unique=True)
    status: Mapped[ConnectionStatus] = mapped_column(
        str_enum(ConnectionStatus), default=ConnectionStatus.UNTESTED, nullable=False
    )
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    is_managed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class AIModel(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "ai_models"

    provider_type: Mapped[ProviderType] = mapped_column(str_enum(ProviderType), nullable=False)
    model_id: Mapped[str] = mapped_column(String(200), unique=True, index=True, nullable=False)
    display_name: Mapped[str] = mapped_column(String(200), nullable=False)
    max_context_tokens: Mapped[int] = mapped_column(default=8192, nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_managed_available: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    input_cost_per_1m_usd: Mapped[float] = mapped_column(default=0.0, nullable=False)
    output_cost_per_1m_usd: Mapped[float] = mapped_column(default=0.0, nullable=False)
    health_status: Mapped[str] = mapped_column(String(32), default="HEALTHY", nullable=False)
    circuit_state: Mapped[str] = mapped_column(String(16), default="CLOSED", nullable=False)
    consecutive_failures: Mapped[int] = mapped_column(default=0, nullable=False)
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error_code: Mapped[str | None] = mapped_column(String(60), nullable=True)
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ModelCapability(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "model_capability_registry"
    __table_args__ = (
        UniqueConstraint("model_id", "capability", name="uq_model_capability"),
    )

    model_id: Mapped[str] = mapped_column(
        ForeignKey("ai_models.id", ondelete="CASCADE"), index=True, nullable=False
    )
    capability: Mapped[ModelCapability] = mapped_column(str_enum(ModelCapability), nullable=False)
    supported: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)


class PromptTemplate(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "prompt_templates"
    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_prompt_template_version"),
    )

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    version: Mapped[int] = mapped_column(nullable=False)
    task_type: Mapped[TaskType] = mapped_column(str_enum(TaskType), nullable=False)
    system_template: Mapped[str] = mapped_column(Text, nullable=False)
    user_template: Mapped[str] = mapped_column(Text, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class AIConversation(Base, UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin):
    __tablename__ = "ai_conversations"

    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    project_id: Mapped[str | None] = mapped_column(
        ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True
    )
    mode: Mapped[AIMode] = mapped_column(str_enum(AIMode), nullable=False)
    provider_connection_id: Mapped[str | None] = mapped_column(
        ForeignKey("ai_provider_connections.id", ondelete="SET NULL"), nullable=True
    )
    model_id: Mapped[str | None] = mapped_column(
        ForeignKey("ai_models.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(250), default="New conversation", nullable=False)


class AIMessage(Base, UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin):
    __tablename__ = "ai_messages"

    conversation_id: Mapped[str] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    request_id: Mapped[str | None] = mapped_column(
        ForeignKey("ai_request_records.id", ondelete="SET NULL"), nullable=True
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    tool_calls_json: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON, nullable=True)
    third_party_disclosed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)


class AIRequestRecord(Base, UUIDPrimaryKeyMixin, TimestampMixin, TenantMixin):
    __tablename__ = "ai_request_records"

    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True, nullable=False)
    project_id: Mapped[str | None] = mapped_column(ForeignKey("projects.id"), nullable=True)
    conversation_id: Mapped[str | None] = mapped_column(
        ForeignKey("ai_conversations.id", ondelete="SET NULL"), nullable=True, index=True
    )
    mode: Mapped[AIMode] = mapped_column(str_enum(AIMode), nullable=False)
    provider_type: Mapped[ProviderType] = mapped_column(str_enum(ProviderType), nullable=False)
    model_id: Mapped[str | None] = mapped_column(String(200), nullable=True)
    task_type: Mapped[TaskType] = mapped_column(str_enum(TaskType), nullable=False)
    status: Mapped[RequestStatus] = mapped_column(str_enum(RequestStatus), nullable=False)
    latency_ms: Mapped[int] = mapped_column(default=0, nullable=False)
    prompt_version: Mapped[str | None] = mapped_column(String(80), nullable=True)
    trace_id: Mapped[str] = mapped_column(String(64), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    third_party_disclosed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    normalized_error_json: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
