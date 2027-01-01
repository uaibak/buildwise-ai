from __future__ import annotations

from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, SecretStr

from app.core.enums import ConnectionStatus, ErrorCode, ModelCapability, ProviderType, RecoveryAction


class ConnectionConfig(BaseModel):
    provider_type: ProviderType
    api_key: SecretStr = Field(default=SecretStr(""))
    endpoint_url: str | None = None
    model_id: str | None = None
    organization_id: str = ""
    connection_id: str = ""
    allow_local_endpoint: bool = False


class ConnectionValidation(BaseModel):
    status: ConnectionStatus
    discovered_models: list[str] = Field(default_factory=list)
    error_code: ErrorCode | None = None
    message: str = ""


class ProviderMessage(BaseModel):
    role: str  # system | user | assistant | tool
    content: str
    tool_call_id: str | None = None


class ToolDefinition(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any]


class ProviderToolCall(BaseModel):
    id: str
    name: str
    arguments_json: str


class ProviderRequest(BaseModel):
    connection: ConnectionConfig
    model_id: str
    messages: list[ProviderMessage]
    max_tokens: int = Field(default=1024, gt=0, le=32000)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    required_capabilities: list[ModelCapability] = Field(default_factory=list)
    tools: list[ToolDefinition] = Field(default_factory=list)
    response_format: str = Field(default="text", pattern="^(text|json)$")
    json_schema: dict[str, Any] | None = None
    stream: bool = False
    correlation_id: str = ""


class ProviderUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    estimated_cost_usd: Decimal = Decimal("0")


class ProviderResponse(BaseModel):
    text: str
    usage: ProviderUsage = Field(default_factory=ProviderUsage)
    model_id: str
    finish_reason: str | None = None
    tool_calls: list[ProviderToolCall] = Field(default_factory=list)


class NormalizedProviderError(BaseModel):
    code: ErrorCode
    message: str
    provider: ProviderType
    status_code: int = 502
    recovery_action: RecoveryAction = RecoveryAction.RETRY_LATER
    upstream_status: int | None = None
    retryable: bool = False


class StreamEventType(StrEnum):
    TEXT_DELTA = "text_delta"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    CONFIRMATION = "confirmation"
    USAGE = "usage"
    DONE = "done"
    ERROR = "error"


class StreamEvent(BaseModel):
    type: StreamEventType
    text_delta: str = ""
    usage: ProviderUsage | None = None
    tool_call: ProviderToolCall | None = None
    error: NormalizedProviderError | None = None
    data: dict[str, Any] | None = None


class ModelCapabilitiesInfo(BaseModel):
    model_id: str
    capabilities: dict[ModelCapability, bool] = Field(default_factory=dict)
    max_context_tokens: int | None = None
