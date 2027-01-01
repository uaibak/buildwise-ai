from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.core.enums import (
    AIMode,
    ConnectionStatus,
    EstimateClassification,
    ModelCapability,
    PreferenceScope,
    ProviderType,
    RequestStatus,
    TaskType,
)


class AIPreferencesRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    scope: PreferenceScope
    mode: AIMode
    provider_connection_id: str | None = None
    model_id: str | None = None
    third_party_disclosure_ack: bool
    require_mode_switch_confirmation: bool
    allowed_modes: list[AIMode] = Field(default_factory=list)
    allowed_providers: list[ProviderType] = Field(default_factory=list)


class AIPreferencesUpdate(BaseModel):
    scope: PreferenceScope = PreferenceScope.USER
    project_id: str | None = None
    mode: AIMode | None = None
    provider_connection_id: str | None = None
    model_id: str | None = None
    third_party_disclosure_ack: bool | None = None
    require_mode_switch_confirmation: bool | None = None
    explicit_mode_switch_consent: bool = False


class AIProviderCreate(BaseModel):
    provider_type: ProviderType
    display_name: str = Field(min_length=1, max_length=150)
    api_key: SecretStr = Field(min_length=1)
    endpoint_url: str | None = None
    model_id: str | None = None


class AIProviderUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=150)
    endpoint_url: str | None = None
    model_id: str | None = None
    api_key: SecretStr | None = None


class AIProviderPublic(BaseModel):
    id: str
    provider_type: ProviderType
    display_name: str
    endpoint_url: str | None
    is_custom_endpoint: bool
    masked_credential_hint: str
    status: ConnectionStatus
    last_tested_at: datetime | None
    last_error_code: str | None
    is_managed: bool = False
    is_revoked: bool = False

    model_config = ConfigDict(from_attributes=True)


class AIProviderRotateKey(BaseModel):
    api_key: SecretStr = Field(min_length=1)


class AIModelPublic(BaseModel):
    id: str
    provider_type: ProviderType
    model_id: str
    display_name: str
    max_context_tokens: int
    is_enabled: bool
    is_managed_available: bool
    health_status: str

    model_config = ConfigDict(from_attributes=True)


class ModelCapabilityPublic(BaseModel):
    model_id: str
    capabilities: dict[ModelCapability, bool]
    max_context_tokens: int | None = None


class AIRequestCreate(BaseModel):
    message: str = Field(min_length=1, max_length=20_000)
    task_type: TaskType = TaskType.GENERAL_ASSISTANT
    mode: AIMode | None = None
    project_id: str | None = None
    conversation_id: str | None = None
    model_id: str | None = None
    explicit_mode_switch_consent: bool = False
    third_party_disclosure_ack: bool | None = None
    structured_schema_name: str | None = Field(default=None, pattern="^[a-zA-Z0-9_]+$")
    confirm_tools: bool = False
    confirmation_id: str | None = None


class AIRequestResponse(BaseModel):
    request_id: str
    conversation_id: str | None
    mode: AIMode
    provider_type: ProviderType
    model_id: str
    task_type: TaskType
    content: str
    status: RequestStatus
    classification: EstimateClassification = EstimateClassification.PRELIMINARY
    estimate_disclaimer: str = (
        "AI-generated estimates are preliminary and are not certified engineering assessments. "
        "All authoritative quantities and financial figures are produced by deterministic calculation services."
    )
    third_party_disclosed: bool
    usage: dict[str, Any] = Field(default_factory=dict)
    latency_ms: int
    requires_confirmation: bool = False
    pending_confirmation_id: str | None = None


class AIUsagePublic(BaseModel):
    id: str
    provider_type: ProviderType
    model_id: str
    ai_mode: AIMode
    task_type: TaskType
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    estimated_cost_usd: Decimal
    latency_ms: int
    status: RequestStatus
    recorded_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ManagedQuotaPublic(BaseModel):
    plan_name: str
    period_start: date
    period_end: date
    credit_limit_usd: Decimal
    credits_used_usd: Decimal
    credits_remaining_usd: Decimal
    token_limit: int
    tokens_used: int
    tokens_remaining: int


class EstimateClassificationNotice(BaseModel):
    classification: EstimateClassification
    notice: str
