from __future__ import annotations

from typing import Any

from app.core.enums import ErrorCode, RecoveryAction
from app.core.logging import redact_object


class AppError(Exception):
    """Base error with a stable code, HTTP status and safe recovery guidance."""

    code: ErrorCode = ErrorCode.VALIDATION_ERROR
    status_code: int = 400
    recovery_action: RecoveryAction = RecoveryAction.NONE

    def __init__(
        self,
        message: str,
        *,
        code: ErrorCode | None = None,
        status_code: int | None = None,
        recovery_action: RecoveryAction | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code
        if recovery_action is not None:
            self.recovery_action = recovery_action
        self.details = redact_object(details) if details else {}

    def public_dict(self) -> dict[str, Any]:
        return {
            "code": self.code.value,
            "message": self.message,
            "recovery_action": self.recovery_action.value,
            "details": self.details,
        }


class AuthenticationError(AppError):
    code = ErrorCode.AUTHENTICATION_FAILED
    status_code = 401
    recovery_action = RecoveryAction.NONE


class AuthorizationError(AppError):
    code = ErrorCode.AUTHORIZATION_DENIED
    status_code = 403
    recovery_action = RecoveryAction.NONE


class TenantAccessError(AppError):
    code = ErrorCode.TENANT_ACCESS_DENIED
    status_code = 403
    recovery_action = RecoveryAction.NONE


class NotFoundError(AppError):
    code = ErrorCode.NOT_FOUND
    status_code = 404


class ConflictError(AppError):
    code = ErrorCode.CONFLICT
    status_code = 409


class ValidationAppError(AppError):
    code = ErrorCode.VALIDATION_ERROR
    status_code = 422


class CredentialError(AppError):
    code = ErrorCode.INVALID_CREDENTIALS
    status_code = 401
    recovery_action = RecoveryAction.CHECK_CREDENTIALS


class ModeSwitchConsentError(AppError):
    code = ErrorCode.MODE_SWITCH_CONSENT_REQUIRED
    status_code = 409
    recovery_action = RecoveryAction.CONFIRM_CHANGE


class ModePolicyDeniedError(AppError):
    code = ErrorCode.MODE_POLICY_DENIED
    status_code = 403
    recovery_action = RecoveryAction.SELECT_DIFFERENT_MODE


class ManagedQuotaExhaustedError(AppError):
    code = ErrorCode.MANAGED_QUOTA_EXHAUSTED
    status_code = 402
    recovery_action = RecoveryAction.REVIEW_QUOTA


class SSRFBlockedError(AppError):
    code = ErrorCode.SSRF_BLOCKED
    status_code = 422
    recovery_action = RecoveryAction.NONE


class ConfirmationRequiredError(AppError):
    code = ErrorCode.CONFIRMATION_REQUIRED
    status_code = 409
    recovery_action = RecoveryAction.CONFIRM_CHANGE


class ToolNotAllowedError(AppError):
    code = ErrorCode.TOOL_NOT_ALLOWED
    status_code = 403


class RateLimitExceededError(AppError):
    code = ErrorCode.RATE_LIMIT_EXCEEDED
    status_code = 429
    recovery_action = RecoveryAction.RETRY_LATER


class ProviderError(AppError):
    status_code = 502
    recovery_action = RecoveryAction.RETRY_LATER

    def __init__(
        self,
        message: str,
        *,
        provider: str | None = None,
        model: str | None = None,
        upstream_status: int | None = None,
        **kwargs: Any,
    ) -> None:
        details = dict(kwargs.pop("details", None) or {})
        if provider:
            details["provider"] = provider
        if model:
            details["model"] = model
        if upstream_status is not None:
            details["upstream_status"] = upstream_status
        super().__init__(message, details=details, **kwargs)


class ProviderAuthError(ProviderError):
    code = ErrorCode.INVALID_CREDENTIALS
    status_code = 401
    recovery_action = RecoveryAction.CHECK_CREDENTIALS


class ProviderExpiredError(ProviderError):
    code = ErrorCode.CREDENTIAL_EXPIRED
    status_code = 401
    recovery_action = RecoveryAction.ROTATE_KEY


class ProviderRateLimitError(ProviderError):
    code = ErrorCode.PROVIDER_RATE_LIMITED
    status_code = 429
    recovery_action = RecoveryAction.RETRY_LATER


class ProviderTimeoutError(ProviderError):
    code = ErrorCode.PROVIDER_TIMEOUT
    status_code = 504
    recovery_action = RecoveryAction.RETRY_LATER


class ProviderUnavailableError(ProviderError):
    code = ErrorCode.PROVIDER_UNAVAILABLE
    status_code = 502
    recovery_action = RecoveryAction.RETRY_LATER


class ProviderResponseError(ProviderError):
    code = ErrorCode.PROVIDER_RESPONSE_INVALID
    status_code = 502
    recovery_action = RecoveryAction.CONTACT_SUPPORT


class UnsupportedCapabilityError(ProviderError):
    code = ErrorCode.UNSUPPORTED_CAPABILITY
    status_code = 422
    recovery_action = RecoveryAction.CHOOSE_SUPPORTED_MODEL


class ModelUnhealthyError(ProviderError):
    code = ErrorCode.MODEL_UNHEALTHY
    status_code = 503
    recovery_action = RecoveryAction.CHOOSE_SUPPORTED_MODEL
