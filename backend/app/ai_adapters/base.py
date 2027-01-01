from __future__ import annotations

import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any
from urllib.parse import urljoin

import httpx

from app.ai_adapters.models import (
    ConnectionConfig,
    ConnectionValidation,
    ModelCapabilitiesInfo,
    NormalizedProviderError,
    ProviderRequest,
    ProviderResponse,
    ProviderUsage,
    StreamEvent,
)
from app.core.config import Settings
from app.core.enums import ErrorCode, ProviderType, RecoveryAction
from app.core.errors import (
    AppError,
    ProviderAuthError,
    ProviderError,
    ProviderExpiredError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ProviderUnavailableError,
    SSRFBlockedError,
)
from app.core.logging import redact_text
from app.core.ssrf import SSRFValidator, build_guarded_client


def error_from_normalized(err: NormalizedProviderError) -> ProviderError:
    mapping: dict[ErrorCode, type[ProviderError]] = {
        ErrorCode.INVALID_CREDENTIALS: ProviderAuthError,
        ErrorCode.CREDENTIAL_EXPIRED: ProviderExpiredError,
        ErrorCode.PROVIDER_RATE_LIMITED: ProviderRateLimitError,
        ErrorCode.PROVIDER_TIMEOUT: ProviderTimeoutError,
        ErrorCode.PROVIDER_RESPONSE_INVALID: ProviderResponseError,
    }
    cls = mapping.get(err.code, ProviderUnavailableError)
    return cls(
        err.message,
        provider=err.provider.value,
        status_code=err.status_code,
        recovery_action=err.recovery_action,
        details={"upstream_status": err.upstream_status},
    )


class BaseProviderAdapter(ABC):
    """Standardized interface implemented by every AI provider adapter."""

    provider_type: ProviderType

    def __init__(
        self,
        settings: Settings,
        *,
        http_client: httpx.AsyncClient | None = None,
        validator: SSRFValidator | None = None,
    ) -> None:
        self._settings = settings
        self._validator = validator or SSRFValidator(settings)
        self._external_client = http_client
        self._owned_client: httpx.AsyncClient | None = None

    @property
    def _client(self) -> httpx.AsyncClient:
        if self._external_client is not None:
            return self._external_client
        if self._owned_client is None:
            self._owned_client = build_guarded_client(self._settings, self._validator)
        return self._owned_client

    async def aclose(self) -> None:
        if self._owned_client is not None:
            await self._owned_client.aclose()
            self._owned_client = None

    @abstractmethod
    async def validate_connection(self, config: ConnectionConfig) -> ConnectionValidation: ...

    @abstractmethod
    async def discover_capabilities(self, model_id: str) -> ModelCapabilitiesInfo: ...

    @abstractmethod
    async def generate(self, request: ProviderRequest) -> ProviderResponse: ...

    @abstractmethod
    def stream(self, request: ProviderRequest) -> AsyncIterator[StreamEvent]: ...

    @abstractmethod
    def normalize_error(self, exception: Exception) -> NormalizedProviderError: ...

    @abstractmethod
    def extract_usage(self, response: Any) -> ProviderUsage: ...

    def _safe_message(self, value: Any, limit: int = 300) -> str:
        return redact_text(str(value))[:limit]

    def _normalize_http_error(
        self, status: int, body: str, *, retryable_429: bool = True
    ) -> NormalizedProviderError:
        detail = self._safe_message(body)
        if status in (401, 403):
            return NormalizedProviderError(
                code=ErrorCode.INVALID_CREDENTIALS,
                message="Provider rejected the credential",
                provider=self.provider_type,
                status_code=401,
                recovery_action=RecoveryAction.CHECK_CREDENTIALS,
                upstream_status=status,
            )
        if status == 429:
            return NormalizedProviderError(
                code=ErrorCode.PROVIDER_RATE_LIMITED,
                message="Provider rate limit reached",
                provider=self.provider_type,
                status_code=429,
                recovery_action=RecoveryAction.RETRY_LATER,
                upstream_status=status,
                retryable=retryable_429,
            )
        if status == 402:
            return NormalizedProviderError(
                code=ErrorCode.MANAGED_QUOTA_EXHAUSTED,
                message="Provider account quota exhausted",
                provider=self.provider_type,
                status_code=402,
                recovery_action=RecoveryAction.REVIEW_QUOTA,
                upstream_status=status,
            )
        if status in (408, 504):
            return NormalizedProviderError(
                code=ErrorCode.PROVIDER_TIMEOUT,
                message="Provider request timed out",
                provider=self.provider_type,
                status_code=504,
                recovery_action=RecoveryAction.RETRY_LATER,
                upstream_status=status,
                retryable=True,
            )
        if status >= 500:
            return NormalizedProviderError(
                code=ErrorCode.PROVIDER_UNAVAILABLE,
                message=f"Provider returned upstream error ({status})",
                provider=self.provider_type,
                status_code=502,
                recovery_action=RecoveryAction.RETRY_LATER,
                upstream_status=status,
                retryable=True,
                # detail intentionally omitted to avoid leaking provider internals
            )
        return NormalizedProviderError(
            code=ErrorCode.PROVIDER_RESPONSE_INVALID,
            message=f"Provider rejected the request (HTTP {status}): {detail}",
            provider=self.provider_type,
            status_code=502,
            recovery_action=RecoveryAction.CONTACT_SUPPORT,
            upstream_status=status,
        )

    def _normalize_transport_error(self, exception: Exception) -> NormalizedProviderError:
        if isinstance(exception, AppError):
            return NormalizedProviderError(
                code=exception.code,
                message=exception.message,
                provider=self.provider_type,
                status_code=exception.status_code,
                recovery_action=exception.recovery_action,
                upstream_status=exception.details.get("upstream_status"),
                retryable=exception.status_code >= 500,
            )
        if isinstance(exception, SSRFBlockedError):
            return NormalizedProviderError(
                code=ErrorCode.SSRF_BLOCKED,
                message=exception.message,
                provider=self.provider_type,
                status_code=422,
                recovery_action=RecoveryAction.NONE,
            )
        if isinstance(exception, httpx.TimeoutException):
            return NormalizedProviderError(
                code=ErrorCode.PROVIDER_TIMEOUT,
                message="Timed out waiting for provider",
                provider=self.provider_type,
                status_code=504,
                recovery_action=RecoveryAction.RETRY_LATER,
                retryable=True,
            )
        if isinstance(exception, httpx.HTTPStatusError):
            return self._normalize_http_error(
                exception.response.status_code, exception.response.text
            )
        if isinstance(exception, httpx.HTTPError):
            return NormalizedProviderError(
                code=ErrorCode.PROVIDER_UNAVAILABLE,
                message="Could not reach provider endpoint",
                provider=self.provider_type,
                status_code=502,
                recovery_action=RecoveryAction.RETRY_LATER,
                retryable=True,
            )
        return NormalizedProviderError(
            code=ErrorCode.PROVIDER_RESPONSE_INVALID,
            message=f"Unexpected provider response error: {self._safe_message(exception)}",
            provider=self.provider_type,
            status_code=502,
            recovery_action=RecoveryAction.CONTACT_SUPPORT,
        )

    async def _request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str],
        json_body: dict[str, Any] | None = None,
        stream: bool = False,
    ) -> httpx.Response:
        """Perform an SSRF-validated request without unchecked redirects."""
        validated = self._validator.validate(url)
        redirects = 0
        current_url = validated.url
        while True:
            try:
                if stream:
                    request = self._client.build_request(
                        method, current_url, headers=headers, json=json_body
                    )
                    response = await self._client.send(request, stream=True)
                else:
                    response = await self._client.request(
                        method, current_url, headers=headers, json=json_body
                    )
            except Exception as exc:
                raise error_from_normalized(self.normalize_error(exc)) from exc

            if 300 <= response.status_code < 400:
                location = response.headers.get("location")
                if not location or redirects >= self._settings.ai_max_redirects:
                    if stream:
                        await response.aclose()
                    raise error_from_normalized(
                        NormalizedProviderError(
                            code=ErrorCode.SSRF_BLOCKED,
                            message="Redirects from AI endpoints are not permitted",
                            provider=self.provider_type,
                            status_code=422,
                            recovery_action=RecoveryAction.NONE,
                        )
                    )
                target = self._validator.validate(urljoin(current_url, location)).url
                if stream:
                    await response.aclose()
                current_url = target
                redirects += 1
                continue

            if response.status_code >= 400:
                body = response.text if not stream else ""
                if stream:
                    await response.aclose()
                raise error_from_normalized(
                    self._normalize_http_error(response.status_code, body)
                )
            return response

    async def _get_json(self, url: str, *, headers: dict[str, str]) -> dict[str, Any]:
        response = await self._request("GET", url, headers=headers)
        try:
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            raise error_from_normalized(
                NormalizedProviderError(
                    code=ErrorCode.PROVIDER_RESPONSE_INVALID,
                    message="Provider returned invalid JSON",
                    provider=self.provider_type,
                    status_code=502,
                    recovery_action=RecoveryAction.CONTACT_SUPPORT,
                )
            ) from exc
        if not isinstance(data, dict):
            raise ProviderResponseError("Provider returned an unexpected JSON payload")
        return data

    async def _post_json(
        self, url: str, *, headers: dict[str, str], payload: dict[str, Any]
    ) -> dict[str, Any]:
        response = await self._request("POST", url, headers=headers, json_body=payload)
        try:
            data = response.json()
        except Exception as exc:  # noqa: BLE001
            raise error_from_normalized(
                NormalizedProviderError(
                    code=ErrorCode.PROVIDER_RESPONSE_INVALID,
                    message="Provider returned invalid JSON",
                    provider=self.provider_type,
                    status_code=502,
                    recovery_action=RecoveryAction.CONTACT_SUPPORT,
                )
            ) from exc
        if not isinstance(data, dict):
            raise ProviderResponseError("Provider returned an unexpected JSON payload")
        return data

    @staticmethod
    async def _iter_sse(response: httpx.Response) -> AsyncIterator[dict[str, Any] | str]:
        async for line in response.aiter_lines():
            line = line.strip()
            if not line or line.startswith(":"):
                continue
            if not line.startswith("data:"):
                continue
            data = line[len("data:"):].strip()
            if data == "[DONE]":
                yield "[DONE]"
                continue
            try:
                parsed = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                yield parsed

    async def _validate_credentials_required(self, config: ConnectionConfig) -> None:
        if config.api_key.get_secret_value():
            return
        if config.endpoint_url:
            validated = self._validator.validate(config.endpoint_url)
            if validated.is_approved_local:
                return
        raise error_from_normalized(
            NormalizedProviderError(
                code=ErrorCode.INVALID_CREDENTIALS,
                message="API key is required for this provider",
                provider=self.provider_type,
                status_code=401,
                recovery_action=RecoveryAction.CHECK_CREDENTIALS,
            )
        )
