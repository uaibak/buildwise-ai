from __future__ import annotations

from enum import StrEnum


class AIMode(StrEnum):
    BYOAI = "BYOAI"
    MANAGED = "MANAGED"


class ProviderType(StrEnum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"
    OLLAMA = "ollama"
    LM_STUDIO = "lm_studio"
    CUSTOM_OPENAI = "custom_openai"


class ConnectionStatus(StrEnum):
    UNTESTED = "UNTESTED"
    ACTIVE = "ACTIVE"
    INVALID = "INVALID"
    EXPIRED = "EXPIRED"
    REVOKED = "REVOKED"
    RATE_LIMITED = "RATE_LIMITED"
    ERROR = "ERROR"


class PreferenceScope(StrEnum):
    USER = "USER"
    ORGANIZATION = "ORGANIZATION"
    PROJECT = "PROJECT"


class ModelCapability(StrEnum):
    TEXT_GENERATION = "text_generation"
    VISION = "vision"
    DOCUMENT_PROCESSING = "document_processing"
    TOOL_CALLING = "tool_calling"
    STRUCTURED_JSON = "structured_json"
    STREAMING = "streaming"


class TaskType(StrEnum):
    GENERAL_ASSISTANT = "general_assistant"
    SPECIFICATION_EXTRACTION = "specification_extraction"
    MATERIAL_RECOMMENDATION = "material_recommendation"
    EXPLAIN_ESTIMATE = "explain_estimate"
    BOQ_DISCUSSION = "boq_discussion"


class EstimateClassification(StrEnum):
    PRELIMINARY = "PRELIMINARY"
    DETAILED = "DETAILED"
    PROFESSIONALLY_REVIEWED = "PROFESSIONALLY_REVIEWED"


class RequestStatus(StrEnum):
    PENDING = "PENDING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class Role(StrEnum):
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    MEMBER = "MEMBER"
    VIEWER = "VIEWER"


class Permission(StrEnum):
    AI_USE = "ai:use"
    AI_CONFIGURE_OWN = "ai:configure:own"
    AI_CONFIGURE_ORG = "ai:configure:org"
    AI_ADMIN = "ai:admin"
    PROJECT_READ = "project:read"
    PROJECT_WRITE = "project:write"


ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(Permission),
    Role.ADMIN: frozenset(
        {
            Permission.AI_USE,
            Permission.AI_CONFIGURE_OWN,
            Permission.AI_CONFIGURE_ORG,
            Permission.PROJECT_READ,
            Permission.PROJECT_WRITE,
        }
    ),
    Role.MEMBER: frozenset(
        {
            Permission.AI_USE,
            Permission.AI_CONFIGURE_OWN,
            Permission.PROJECT_READ,
            Permission.PROJECT_WRITE,
        }
    ),
    Role.VIEWER: frozenset({Permission.PROJECT_READ}),
}


class ErrorCode(StrEnum):
    AUTHENTICATION_FAILED = "AUTHENTICATION_FAILED"
    AUTHORIZATION_DENIED = "AUTHORIZATION_DENIED"
    TENANT_ACCESS_DENIED = "TENANT_ACCESS_DENIED"
    NOT_FOUND = "NOT_FOUND"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    CONFLICT = "CONFLICT"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    CREDENTIAL_EXPIRED = "CREDENTIAL_EXPIRED"
    MODE_SWITCH_CONSENT_REQUIRED = "MODE_SWITCH_CONSENT_REQUIRED"
    MODE_POLICY_DENIED = "MODE_POLICY_DENIED"
    MANAGED_QUOTA_EXHAUSTED = "MANAGED_QUOTA_EXHAUSTED"
    RATE_LIMIT_EXCEEDED = "RATE_LIMIT_EXCEEDED"
    MODEL_UNHEALTHY = "MODEL_UNHEALTHY"
    PROVIDER_RATE_LIMITED = "PROVIDER_RATE_LIMITED"
    PROVIDER_TIMEOUT = "PROVIDER_TIMEOUT"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    PROVIDER_RESPONSE_INVALID = "PROVIDER_RESPONSE_INVALID"
    UNSUPPORTED_CAPABILITY = "UNSUPPORTED_CAPABILITY"
    SSRF_BLOCKED = "SSRF_BLOCKED"
    CONFIRMATION_REQUIRED = "CONFIRMATION_REQUIRED"
    TOOL_NOT_ALLOWED = "TOOL_NOT_ALLOWED"


class RecoveryAction(StrEnum):
    CHECK_CREDENTIALS = "CHECK_CREDENTIALS"
    ROTATE_KEY = "ROTATE_KEY"
    RETRY_LATER = "RETRY_LATER"
    CHOOSE_SUPPORTED_MODEL = "CHOOSE_SUPPORTED_MODEL"
    SELECT_DIFFERENT_MODE = "SELECT_DIFFERENT_MODE"
    REVIEW_QUOTA = "REVIEW_QUOTA"
    CONFIRM_CHANGE = "CONFIRM_CHANGE"
    CONTACT_SUPPORT = "CONTACT_SUPPORT"
    NONE = "NONE"
