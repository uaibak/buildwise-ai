from __future__ import annotations


from app.ai_adapters.anthropic import AnthropicAdapter
from app.ai_adapters.base import BaseProviderAdapter
from app.ai_adapters.gemini import GeminiAdapter
from app.ai_adapters.openai_compatible import OpenAICompatibleAdapter
from app.core.config import Settings
from app.core.enums import ProviderType
from app.core.errors import ValidationAppError

OPENAI_COMPATIBLE_TYPES = frozenset({
    ProviderType.OPENAI,
    ProviderType.OLLAMA,
    ProviderType.LM_STUDIO,
    ProviderType.CUSTOM_OPENAI,
})


class ProviderRegistry:
    """Registers adapter classes without coupling construction logic to provider APIs."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._adapters: dict[ProviderType, type[BaseProviderAdapter]] = {
            ProviderType.OPENAI: OpenAICompatibleAdapter,
            ProviderType.OLLAMA: OpenAICompatibleAdapter,
            ProviderType.LM_STUDIO: OpenAICompatibleAdapter,
            ProviderType.CUSTOM_OPENAI: OpenAICompatibleAdapter,
            ProviderType.ANTHROPIC: AnthropicAdapter,
            ProviderType.GEMINI: GeminiAdapter,
        }
        self._instances: dict[ProviderType, BaseProviderAdapter] = {}

    def register(self, provider_type: ProviderType, adapter_cls: type[BaseProviderAdapter]) -> None:
        self._adapters[provider_type] = adapter_cls
        self._instances.pop(provider_type, None)

    def supported_types(self) -> list[ProviderType]:
        return sorted(self._adapters, key=lambda p: p.value)

    def get_adapter(self, provider_type: ProviderType) -> BaseProviderAdapter:
        if provider_type not in self._adapters:
            raise ValidationAppError(f"Unsupported AI provider: {provider_type.value}")
        if provider_type not in self._instances:
            adapter_cls = self._adapters[provider_type]
            instance = adapter_cls(self._settings)
            if provider_type in OPENAI_COMPATIBLE_TYPES:
                instance.provider_type = provider_type
            self._instances[provider_type] = instance
        return self._instances[provider_type]

    async def aclose(self) -> None:
        for adapter in self._instances.values():
            await adapter.aclose()
        self._instances.clear()
