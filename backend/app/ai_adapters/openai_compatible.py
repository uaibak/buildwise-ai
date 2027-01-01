from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from app.ai_adapters.base import BaseProviderAdapter, error_from_normalized
from app.ai_adapters.models import (
    ConnectionConfig,
    ConnectionValidation,
    ModelCapabilitiesInfo,
    NormalizedProviderError,
    ProviderRequest,
    ProviderResponse,
    ProviderToolCall,
    ProviderUsage,
    StreamEvent,
    StreamEventType,
)
from app.core.enums import ConnectionStatus, ErrorCode, ModelCapability, ProviderType, RecoveryAction
from app.core.errors import ProviderResponseError

OFFICIAL_OPENAI_BASE_URL = "https://api.openai.com/v1"
DEFAULT_OLLAMA_BASE_URL = "http://localhost:11434/v1"
DEFAULT_LM_STUDIO_BASE_URL = "http://localhost:1234/v1"


class OpenAICompatibleAdapter(BaseProviderAdapter):
    """Adapter for OpenAI, Ollama, LM Studio and custom OpenAI-compatible APIs."""

    def __init__(
        self,
        settings: Any,
        *,
        provider_type: ProviderType = ProviderType.OPENAI,
        http_client: Any = None,
        validator: Any = None,
    ) -> None:
        super().__init__(settings, http_client=http_client, validator=validator)
        self.provider_type = provider_type

    def _base_url(self, config: ConnectionConfig) -> str:
        if config.endpoint_url:
            return self._validator.validate(config.endpoint_url).url.rstrip("/")
        defaults = {
            ProviderType.OPENAI: OFFICIAL_OPENAI_BASE_URL,
            ProviderType.OLLAMA: DEFAULT_OLLAMA_BASE_URL,
            ProviderType.LM_STUDIO: DEFAULT_LM_STUDIO_BASE_URL,
        }
        url = defaults.get(config.provider_type)
        if not url:
            raise error_from_normalized(
                NormalizedProviderError(
                    code=ErrorCode.SSRF_BLOCKED,
                    message="A validated custom endpoint URL is required",
                    provider=self.provider_type,
                    status_code=422,
                    recovery_action=RecoveryAction.NONE,
                )
            )
        return self._validator.validate(url).url.rstrip("/")

    def _headers(self, config: ConnectionConfig) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        key = config.api_key.get_secret_value()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        return headers

    async def validate_connection(self, config: ConnectionConfig) -> ConnectionValidation:
        try:
            await self._validate_credentials_required(config)
            data = await self._get_json(
                f"{self._base_url(config)}/models", headers=self._headers(config)
            )
            models = [
                str(item.get("id"))
                for item in data.get("data", [])
                if isinstance(item, dict) and item.get("id")
            ]
            return ConnectionValidation(status=ConnectionStatus.ACTIVE, discovered_models=models)
        except Exception as exc:  # noqa: BLE001
            err = self.normalize_error(exc)
            return ConnectionValidation(
                status=ConnectionStatus.INVALID,
                error_code=err.code,
                message=err.message,
            )

    async def discover_capabilities(self, model_id: str) -> ModelCapabilitiesInfo:
        low = model_id.lower()
        caps = {
            ModelCapability.TEXT_GENERATION: True,
            ModelCapability.STRUCTURED_JSON: True,
            ModelCapability.STREAMING: True,
            ModelCapability.TOOL_CALLING: not any(
                tag in low for tag in ("ollama", "lm-studio", "tiny", "instruct")
            ),
            ModelCapability.VISION: "vision" in low or "gpt-4o" in low or "gpt-4.1" in low,
            ModelCapability.DOCUMENT_PROCESSING: False,
        }
        return ModelCapabilitiesInfo(model_id=model_id, capabilities=caps)

    def _build_payload(self, request: ProviderRequest) -> dict[str, Any]:
        messages = [
            {"role": m.role, "content": m.content}
            for m in request.messages
            if m.role != "tool"
        ]
        payload: dict[str, Any] = {
            "model": request.model_id,
            "messages": messages,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        if request.response_format == "json":
            payload["response_format"] = {"type": "json_object"}
        if request.tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.input_schema,
                    },
                }
                for t in request.tools
            ]
        return payload

    def extract_usage(self, response: Any) -> ProviderUsage:
        usage = response.get("usage") if isinstance(response, dict) else None
        if not isinstance(usage, dict):
            return ProviderUsage()
        prompt = int(usage.get("prompt_tokens") or 0)
        completion = int(usage.get("completion_tokens") or 0)
        return ProviderUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=int(usage.get("total_tokens") or (prompt + completion)),
        )

    def normalize_error(self, exception: Exception) -> NormalizedProviderError:
        if isinstance(exception, Exception) and hasattr(exception, "code") and isinstance(
            getattr(exception, "code"), ErrorCode
        ):
            err = exception
            return NormalizedProviderError(
                code=err.code,
                message=self._safe_message(err.message),
                provider=self.provider_type,
                status_code=getattr(err, "status_code", 502),
                recovery_action=getattr(err, "recovery_action", RecoveryAction.RETRY_LATER),
                retryable=getattr(err, "status_code", 502) >= 500,
            )
        normalized = self._normalize_transport_error(exception)
        return normalized.model_copy(update={"provider": self.provider_type})

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        config = request.connection
        try:
            await self._validate_credentials_required(config)
            url = f"{self._base_url(config)}/chat/completions"
            data = await self._post_json(
                url, headers=self._headers(config), payload=self._build_payload(request)
            )
            choices = data.get("choices") or []
            if not choices:
                raise ProviderResponseError("Provider returned no choices")
            message = choices[0].get("message") or {}
            tool_calls = [
                ProviderToolCall(
                    id=str(tc.get("id") or ""),
                    name=str((tc.get("function") or {}).get("name") or ""),
                    arguments_json=str((tc.get("function") or {}).get("arguments") or "{}"),
                )
                for tc in (message.get("tool_calls") or [])
                if isinstance(tc, dict)
            ]
            return ProviderResponse(
                text=str(message.get("content") or ""),
                usage=self.extract_usage(data),
                model_id=str(data.get("model") or request.model_id),
                finish_reason=choices[0].get("finish_reason"),
                tool_calls=tool_calls,
            )
        except Exception as exc:
            raise error_from_normalized(self.normalize_error(exc)) from exc

    async def stream(self, request: ProviderRequest) -> AsyncIterator[StreamEvent]:
        config = request.connection
        try:
            await self._validate_credentials_required(config)
            payload = self._build_payload(request)
            payload["stream"] = True
            payload["stream_options"] = {"include_usage": True}
            url = f"{self._base_url(config)}/chat/completions"
            response = await self._request(
                "POST", url, headers=self._headers(config), json_body=payload, stream=True
            )
            try:
                async for chunk in self._iter_sse(response):
                    if chunk == "[DONE]":
                        break
                    usage = self.extract_usage(chunk)
                    if usage.total_tokens:
                        yield StreamEvent(type=StreamEventType.USAGE, usage=usage)
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    if delta.get("content"):
                        yield StreamEvent(
                            type=StreamEventType.TEXT_DELTA, text_delta=str(delta["content"])
                        )
                    for tc in delta.get("tool_calls") or []:
                        fn = tc.get("function") or {}
                        if fn.get("name") or fn.get("arguments"):
                            yield StreamEvent(
                                type=StreamEventType.TOOL_CALL,
                                tool_call=ProviderToolCall(
                                    id=str(tc.get("id") or ""),
                                    name=str(fn.get("name") or ""),
                                    arguments_json=str(fn.get("arguments") or ""),
                                ),
                            )
                yield StreamEvent(type=StreamEventType.DONE)
            finally:
                await response.aclose()
        except Exception as exc:
            yield StreamEvent(type=StreamEventType.ERROR, error=self.normalize_error(exc))
