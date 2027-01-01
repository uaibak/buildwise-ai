from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from app.ai_adapters.base import BaseProviderAdapter, error_from_normalized
from app.ai_adapters.models import (
    ConnectionConfig,
    ConnectionValidation,
    ModelCapabilitiesInfo,
    NormalizedProviderError,
    ProviderMessage,
    ProviderRequest,
    ProviderResponse,
    ProviderToolCall,
    ProviderUsage,
    StreamEvent,
    StreamEventType,
)
from app.core.enums import ConnectionStatus, ModelCapability, ProviderType

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"


class GeminiAdapter(BaseProviderAdapter):
    provider_type = ProviderType.GEMINI

    def _headers(self, config: ConnectionConfig) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": config.api_key.get_secret_value(),
        }

    async def validate_connection(self, config: ConnectionConfig) -> ConnectionValidation:
        try:
            await self._validate_credentials_required(config)
            data = await self._get_json(
                f"{GEMINI_BASE_URL}/models", headers=self._headers(config)
            )
            models = [
                str(m["name"]).removeprefix("models/")
                for m in data.get("models", [])
                if isinstance(m, dict) and m.get("name")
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
        return ModelCapabilitiesInfo(
            model_id=model_id,
            capabilities={
                ModelCapability.TEXT_GENERATION: True,
                ModelCapability.STRUCTURED_JSON: True,
                ModelCapability.STREAMING: True,
                ModelCapability.TOOL_CALLING: True,
                ModelCapability.VISION: "flash" in low or "pro" in low,
                ModelCapability.DOCUMENT_PROCESSING: "flash" in low or "pro" in low,
            },
        )

    def extract_usage(self, response: Any) -> ProviderUsage:
        meta = response.get("usageMetadata") if isinstance(response, dict) else None
        if not isinstance(meta, dict):
            return ProviderUsage()
        prompt = int(meta.get("promptTokenCount") or 0)
        completion = int(meta.get("candidatesTokenCount") or 0)
        return ProviderUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=int(meta.get("totalTokenCount") or (prompt + completion)),
        )

    def normalize_error(self, exception: Exception) -> NormalizedProviderError:
        normalized = self._normalize_transport_error(exception)
        return normalized.model_copy(update={"provider": self.provider_type})

    @staticmethod
    def _build_contents(messages: list[ProviderMessage]) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        contents: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role == "system":
                system_parts.append(msg.content)
            elif msg.role == "tool":
                contents.append({
                    "role": "user",
                    "parts": [{
                        "functionResponse": {
                            "name": msg.tool_call_id or "",
                            "response": {"result": msg.content},
                        }
                    }],
                })
            else:
                role = "model" if msg.role == "assistant" else "user"
                if contents and contents[-1]["role"] == role:
                    contents[-1]["parts"].append({"text": msg.content})
                else:
                    contents.append({"role": role, "parts": [{"text": msg.content}]})
        return "\n".join(system_parts), contents

    def _build_payload(self, request: ProviderRequest) -> dict[str, Any]:
        system, contents = self._build_contents(request.messages)
        config: dict[str, Any] = {
            "maxOutputTokens": request.max_tokens,
            "temperature": request.temperature,
        }
        if request.response_format == "json":
            config["responseMimeType"] = "application/json"
            if request.json_schema:
                config["responseSchema"] = request.json_schema
        payload: dict[str, Any] = {"contents": contents, "generationConfig": config}
        if system:
            payload["systemInstruction"] = {"parts": [{"text": system}]}
        if request.tools:
            payload["tools"] = [{
                "functionDeclarations": [
                    {
                        "name": t.name,
                        "description": t.description,
                        "parameters": t.input_schema,
                    }
                    for t in request.tools
                ]
            }]
        return payload

    @staticmethod
    def _extract_parts(data: dict[str, Any]) -> tuple[str, list[ProviderToolCall], str | None]:
        candidates = data.get("candidates") or []
        if not candidates:
            return "", [], None
        candidate = candidates[0]
        parts = (candidate.get("content") or {}).get("parts") or []
        text = "\n".join(str(p.get("text") or "") for p in parts if isinstance(p, dict) and p.get("text"))
        tool_calls = [
            ProviderToolCall(
                id=str(fn.get("name") or ""),
                name=str(fn.get("name") or ""),
                arguments_json=str(fn.get("args") or "{}"),
            )
            for p in parts
            if isinstance(p, dict) and isinstance(p.get("functionCall"), dict)
            for fn in [p["functionCall"]]
        ]
        return text, tool_calls, candidate.get("finishReason")

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        config = request.connection
        try:
            await self._validate_credentials_required(config)
            url = f"{GEMINI_BASE_URL}/models/{request.model_id}:generateContent"
            data = await self._post_json(
                url, headers=self._headers(config), payload=self._build_payload(request)
            )
            text, tool_calls, finish_reason = self._extract_parts(data)
            return ProviderResponse(
                text=text,
                usage=self.extract_usage(data),
                model_id=request.model_id,
                finish_reason=finish_reason,
                tool_calls=tool_calls,
            )
        except Exception as exc:
            raise error_from_normalized(self.normalize_error(exc)) from exc

    async def stream(self, request: ProviderRequest) -> AsyncIterator[StreamEvent]:
        config = request.connection
        try:
            await self._validate_credentials_required(config)
            url = f"{GEMINI_BASE_URL}/models/{request.model_id}:streamGenerateContent?alt=sse"
            response = await self._request(
                "POST", url, headers=self._headers(config),
                json_body=self._build_payload(request), stream=True,
            )
            try:
                async for chunk in self._iter_sse(response):
                    if chunk == "[DONE]":
                        break
                    if not isinstance(chunk, dict):
                        continue
                    text, tool_calls, _ = self._extract_parts(chunk)
                    if text:
                        yield StreamEvent(type=StreamEventType.TEXT_DELTA, text_delta=text)
                    for call in tool_calls:
                        yield StreamEvent(type=StreamEventType.TOOL_CALL, tool_call=call)
                    usage = self.extract_usage(chunk)
                    if usage.total_tokens:
                        yield StreamEvent(type=StreamEventType.USAGE, usage=usage)
                yield StreamEvent(type=StreamEventType.DONE)
            finally:
                await response.aclose()
        except Exception as exc:
            yield StreamEvent(type=StreamEventType.ERROR, error=self.normalize_error(exc))
