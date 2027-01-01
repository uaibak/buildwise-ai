from __future__ import annotations

import json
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

ANTHROPIC_BASE_URL = "https://api.anthropic.com/v1"
ANTHROPIC_VERSION = "2023-06-01"


class AnthropicAdapter(BaseProviderAdapter):
    provider_type = ProviderType.ANTHROPIC

    def _headers(self, config: ConnectionConfig) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-api-key": config.api_key.get_secret_value(),
            "anthropic-version": ANTHROPIC_VERSION,
        }

    async def validate_connection(self, config: ConnectionConfig) -> ConnectionValidation:
        try:
            await self._validate_credentials_required(config)
            data = await self._get_json(
                f"{ANTHROPIC_BASE_URL}/models", headers=self._headers(config)
            )
            models = [
                str(m.get("id"))
                for m in data.get("data", [])
                if isinstance(m, dict) and m.get("id")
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
                ModelCapability.VISION: "sonnet" in low or "opus" in low or "haiku" in low,
                ModelCapability.DOCUMENT_PROCESSING: "sonnet" in low or "opus" in low,
            },
        )

    def extract_usage(self, response: Any) -> ProviderUsage:
        usage = response.get("usage") if isinstance(response, dict) else None
        if not isinstance(usage, dict):
            return ProviderUsage()
        prompt = int(usage.get("input_tokens") or 0)
        completion = int(usage.get("output_tokens") or 0)
        return ProviderUsage(
            prompt_tokens=prompt,
            completion_tokens=completion,
            total_tokens=int(usage.get("total_tokens") or (prompt + completion)),
        )

    def normalize_error(self, exception: Exception) -> NormalizedProviderError:
        normalized = self._normalize_transport_error(exception)
        return normalized.model_copy(update={"provider": self.provider_type})

    @staticmethod
    def _build_messages(messages: list[ProviderMessage]) -> tuple[str, list[dict[str, Any]]]:
        system_parts: list[str] = []
        converted: list[dict[str, Any]] = []
        for msg in messages:
            if msg.role == "system":
                system_parts.append(msg.content)
            elif msg.role == "tool":
                converted.append({
                    "role": "user",
                    "content": [{
                        "type": "tool_result",
                        "tool_use_id": msg.tool_call_id or "",
                        "content": msg.content,
                    }],
                })
            else:
                role = "assistant" if msg.role == "assistant" else "user"
                if converted and converted[-1]["role"] == role and isinstance(
                    converted[-1]["content"], str
                ):
                    converted[-1]["content"] += "\n" + msg.content
                else:
                    converted.append({"role": role, "content": msg.content})
        return "\n".join(system_parts), converted

    def _build_payload(self, request: ProviderRequest) -> dict[str, Any]:
        system, messages = self._build_messages(request.messages)
        payload: dict[str, Any] = {
            "model": request.model_id,
            "messages": messages,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
        }
        if system:
            payload["system"] = system
        if request.tools:
            payload["tools"] = [
                {
                    "name": t.name,
                    "description": t.description,
                    "input_schema": t.input_schema,
                }
                for t in request.tools
            ]
        return payload

    async def generate(self, request: ProviderRequest) -> ProviderResponse:
        config = request.connection
        try:
            await self._validate_credentials_required(config)
            data = await self._post_json(
                f"{ANTHROPIC_BASE_URL}/messages",
                headers=self._headers(config),
                payload=self._build_payload(request),
            )
            blocks = data.get("content") or []
            text = "\n".join(
                str(b.get("text") or "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"
            )
            tool_calls = [
                ProviderToolCall(
                    id=str(b.get("id") or ""),
                    name=str(b.get("name") or ""),
                    arguments_json=json.dumps(b.get("input") or {}),
                )
                for b in blocks
                if isinstance(b, dict) and b.get("type") == "tool_use"
            ]
            return ProviderResponse(
                text=text,
                usage=self.extract_usage(data),
                model_id=str(data.get("model") or request.model_id),
                finish_reason=data.get("stop_reason"),
                tool_calls=tool_calls,
            )
        except Exception as exc:
            raise error_from_normalized(self.normalize_error(exc)) from exc

    async def stream(self, request: ProviderRequest) -> AsyncIterator[StreamEvent]:
        config = request.connection
        try:
            await self._validate_credentials_required(config)
            response = await self._request(
                "POST",
                f"{ANTHROPIC_BASE_URL}/messages",
                headers=self._headers(config),
                json_body={**self._build_payload(request), "stream": True},
                stream=True,
            )
            usage = ProviderUsage()
            pending_tools: dict[int, dict[str, str]] = {}
            try:
                async for chunk in self._iter_sse(response):
                    if not isinstance(chunk, dict):
                        continue
                    event_type = str(chunk.get("type") or "")
                    if event_type == "message_start":
                        usage = self.extract_usage(chunk.get("message") or {})
                    elif event_type == "content_block_start":
                        block = chunk.get("content_block") or {}
                        if block.get("type") == "tool_use":
                            pending_tools[int(chunk.get("index") or 0)] = {
                                "id": str(block.get("id") or ""),
                                "name": str(block.get("name") or ""),
                                "arguments": "",
                            }
                    elif event_type == "content_block_delta":
                        delta = chunk.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield StreamEvent(
                                type=StreamEventType.TEXT_DELTA, text_delta=str(delta["text"])
                            )
                        elif delta.get("type") == "input_json_delta":
                            idx = int(chunk.get("index") or 0)
                            if idx in pending_tools:
                                pending_tools[idx]["arguments"] += str(
                                    delta.get("partial_json") or ""
                                )
                    elif event_type == "message_delta":
                        msg_usage = chunk.get("usage") or {}
                        usage = usage.model_copy(update={
                            "output_tokens": int(msg_usage.get("output_tokens") or usage.output_tokens),
                            "total_tokens": usage.prompt_tokens
                            + int(msg_usage.get("output_tokens") or usage.output_tokens),
                        })
                        yield StreamEvent(type=StreamEventType.USAGE, usage=usage)
                    elif event_type == "message_stop":
                        break
                for idx in sorted(pending_tools):
                    tool = pending_tools[idx]
                    yield StreamEvent(
                        type=StreamEventType.TOOL_CALL,
                        tool_call=ProviderToolCall(
                            id=tool["id"],
                            name=tool["name"],
                            arguments_json=tool["arguments"] or "{}",
                        ),
                    )
                yield StreamEvent(type=StreamEventType.DONE, usage=usage)
            finally:
                await response.aclose()
        except Exception as exc:
            yield StreamEvent(type=StreamEventType.ERROR, error=self.normalize_error(exc))
