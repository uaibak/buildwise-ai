from __future__ import annotations

import json

import httpx
import pytest
from pydantic import SecretStr

from app.ai_adapters.anthropic import AnthropicAdapter
from app.ai_adapters.base import BaseProviderAdapter
from app.ai_adapters.gemini import GeminiAdapter
from app.ai_adapters.models import (
    ConnectionConfig,
    ConnectionValidation,
    ModelCapabilitiesInfo,
    NormalizedProviderError,
    ProviderMessage,
    ProviderRequest,
    ProviderResponse,
    ProviderUsage,
    StreamEventType,
)
from app.ai_adapters.openai_compatible import OpenAICompatibleAdapter
from app.core.enums import ConnectionStatus, ErrorCode, ModelCapability, ProviderType
from app.core.errors import ProviderError
from app.core.ssrf import SSRFValidator

_PUBLIC_IP = "93.184.216.34"


def _fake_resolver(host: str) -> list[str]:
    return [_PUBLIC_IP]


def _openai_payload() -> dict:
    return {
        "id": "chatcmpl-1",
        "model": "gpt-4o-mini",
        "choices": [{"index": 0, "message": {"role": "assistant", "content": "Use approved materials."},
                     "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17},
    }


def _anthropic_payload() -> dict:
    return {
        "id": "msg_1", "model": "claude-3-5-sonnet",
        "content": [{"type": "text", "text": "Use approved materials."}],
        "stop_reason": "end_turn",
        "usage": {"input_tokens": 12, "output_tokens": 5},
    }


def _gemini_payload() -> dict:
    return {
        "candidates": [{"content": {"role": "model", "parts": [{"text": "Use approved materials."}]},
                        "finishReason": "STOP"}],
        "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 5, "totalTokenCount": 17},
    }


def _sse(lines: list[str]) -> str:
    return "".join(f"data: {line}\n\n" for line in lines) + "data: [DONE]\n\n"


def _make_handler(provider: ProviderType, *, status: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        if status != 200:
            return httpx.Response(status, json={"error": "upstream failure"}, request=request)
        try:
            body = json.loads(request.content or b"{}")
        except json.JSONDecodeError:
            body = {}
        is_stream = bool(body.get("stream"))
        path = request.url.path
        headers = {"content-type": "application/json"}
        if path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "model-a"}], "models": [{"name": "models/model-a"}]},
                                  request=request, headers=headers)
        if "streamGenerateContent" in path:
            body = _sse([json.dumps(_gemini_payload())])
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"}, request=request)
        if path.endswith(":generateContent"):
            return httpx.Response(200, json=_gemini_payload(), request=request, headers=headers)
        if provider == ProviderType.ANTHROPIC:
            if is_stream:
                events = [
                    {"type": "message_start", "message": {"usage": {"input_tokens": 12, "output_tokens": 0}}},
                    {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Use approved "}},
                    {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "materials."}},
                    {"type": "message_delta", "usage": {"output_tokens": 5}},
                    {"type": "message_stop"},
                ]
                body = "".join(f"event: {e['type']}\ndata: {json.dumps(e)}\n\n" for e in events)
                return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"}, request=request)
            return httpx.Response(200, json=_anthropic_payload(), request=request, headers=headers)
        # OpenAI-compatible
        if is_stream:
            chunks = [
                {"choices": [{"delta": {"content": "Use approved "}}]},
                {"choices": [{"delta": {"content": "materials."}}]},
                {"usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17}},
            ]
            return httpx.Response(200, content=_sse([json.dumps(c) for c in chunks]),
                                  headers={"content-type": "text/event-stream"}, request=request)
        return httpx.Response(200, json=_openai_payload(), request=request, headers=headers)

    return handler


def _adapter_for(provider: ProviderType, settings, *, status: int = 200) -> BaseProviderAdapter:
    client = httpx.AsyncClient(transport=httpx.MockTransport(_make_handler(provider, status=status)))
    validator = SSRFValidator(settings, resolver=_fake_resolver)
    if provider == ProviderType.ANTHROPIC:
        return AnthropicAdapter(settings, http_client=client, validator=validator)
    if provider == ProviderType.GEMINI:
        return GeminiAdapter(settings, http_client=client, validator=validator)
    return OpenAICompatibleAdapter(settings, provider_type=provider, http_client=client, validator=validator)


def _request(provider: ProviderType, *, stream: bool = False) -> ProviderRequest:
    model_id = {
        ProviderType.OPENAI: "gpt-4o-mini",
        ProviderType.ANTHROPIC: "claude-3-5-sonnet-latest",
        ProviderType.GEMINI: "gemini-2.0-flash",
    }[provider]
    return ProviderRequest(
        connection=ConnectionConfig(
            provider_type=provider, api_key=SecretStr("sk-test-key-12345678"), model_id=model_id
        ),
        model_id=model_id,
        messages=[ProviderMessage(role="user", content="Recommend cement for Lahore")],
        required_capabilities=[ModelCapability.TEXT_GENERATION],
        stream=stream,
    )


@pytest.mark.parametrize("provider", [ProviderType.OPENAI, ProviderType.ANTHROPIC, ProviderType.GEMINI])
@pytest.mark.asyncio
async def test_contract_generate(provider, test_settings):
    adapter = _adapter_for(provider, test_settings)
    response = await adapter.generate(_request(provider))
    assert isinstance(response, ProviderResponse)
    assert "Use approved materials." in response.text
    assert response.usage.prompt_tokens == 12
    assert response.usage.completion_tokens == 5
    assert response.usage.total_tokens == 17
    assert response.model_id
    assert isinstance(adapter.extract_usage({"unused": True}), ProviderUsage)


@pytest.mark.parametrize("provider", [ProviderType.OPENAI, ProviderType.ANTHROPIC, ProviderType.GEMINI])
@pytest.mark.asyncio
async def test_contract_stream(provider, test_settings):
    adapter = _adapter_for(provider, test_settings)
    events = [event async for event in adapter.stream(_request(provider, stream=True))]
    deltas = [e.text_delta for e in events if e.type == StreamEventType.TEXT_DELTA]
    assert "".join(deltas) == "Use approved materials."
    assert any(e.type == StreamEventType.DONE for e in events)


@pytest.mark.parametrize("provider", [ProviderType.OPENAI, ProviderType.ANTHROPIC, ProviderType.GEMINI])
@pytest.mark.asyncio
async def test_contract_validate_connection_and_capabilities(provider, test_settings):
    adapter = _adapter_for(provider, test_settings)
    result = await adapter.validate_connection(_request(provider).connection)
    assert isinstance(result, ConnectionValidation)
    assert result.status == ConnectionStatus.ACTIVE
    caps = await adapter.discover_capabilities(_request(provider).model_id)
    assert isinstance(caps, ModelCapabilitiesInfo)
    assert caps.capabilities[ModelCapability.TEXT_GENERATION] is True


@pytest.mark.parametrize("provider", [ProviderType.OPENAI, ProviderType.ANTHROPIC, ProviderType.GEMINI])
@pytest.mark.asyncio
async def test_contract_error_normalization(provider, test_settings):
    adapter = _adapter_for(provider, test_settings, status=401)
    with pytest.raises(ProviderError) as exc:
        await adapter.generate(_request(provider))
    assert exc.value.code == ErrorCode.INVALID_CREDENTIALS
    normalized = adapter.normalize_error(exc.value)
    assert isinstance(normalized, NormalizedProviderError)
    assert normalized.recovery_action.value


@pytest.mark.asyncio
async def test_custom_openai_compatible_endpoint(test_settings):
    adapter = _adapter_for(ProviderType.CUSTOM_OPENAI, test_settings)
    config = ConnectionConfig(
        provider_type=ProviderType.CUSTOM_OPENAI,
        api_key=SecretStr("sk-custom"),
        endpoint_url="https://gateway.example.com/v1",
    )
    req = ProviderRequest(
        connection=config, model_id="custom-model",
        messages=[ProviderMessage(role="user", content="Hello")],
    )
    # MockTransport intercepts requests; SSRFValidator validates against fake DNS.
    response = await adapter.generate(req)
    assert "Use approved materials." in response.text
