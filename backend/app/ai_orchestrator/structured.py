from __future__ import annotations

import json
from typing import Any, TypeVar

from pydantic import BaseModel, ValidationError

from app.ai_adapters.base import BaseProviderAdapter
from app.ai_adapters.models import ProviderMessage, ProviderRequest, ProviderResponse
from app.core.errors import ProviderResponseError

T = TypeVar("T", bound=BaseModel)

REPAIR_INSTRUCTION = (
    "Your previous response was not valid JSON matching the required schema. "
    "Return ONLY a JSON object conforming to the schema, with no markdown or commentary. "
    "Do not calculate or invent authoritative financial figures."
)


def parse_structured(text: str, schema: type[T]) -> T:
    """Validate a provider's structured response against a Pydantic schema."""
    try:
        cleaned = text.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            cleaned = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
        payload: Any = json.loads(cleaned)
        return schema.model_validate(payload)
    except (json.JSONDecodeError, ValidationError) as exc:
        raise ProviderResponseError("Provider output did not match the required structured schema") from exc


async def generate_structured_with_one_repair(
    adapter: BaseProviderAdapter,
    request: ProviderRequest,
    schema: type[T],
) -> tuple[T, ProviderResponse, int]:
    """Invoke a provider and allow at most one controlled repair attempt.

    Repairs always use the same adapter, provider and AI mode — never a fallback mode.
    Returns (validated_model, final_response, repair_attempts).
    """
    response = await adapter.generate(request)
    try:
        return parse_structured(response.text, schema), response, 0
    except ProviderResponseError:
        repair_request = request.model_copy(
            update={
                "messages": [
                    *request.messages,
                    # assistant output is untrusted; pass as user data for repair
                    ProviderMessage(
                        role="user",
                        content=f"{REPAIR_INSTRUCTION}\n\nPrevious output:\n{response.text[:4000]}",
                    ),
                ],
                "response_format": "json",
            }
        )
        repaired = await adapter.generate(repair_request)
        parsed = parse_structured(repaired.text, schema)
        combined_usage = response.usage.model_copy(update={
            "prompt_tokens": response.usage.prompt_tokens + repaired.usage.prompt_tokens,
            "completion_tokens": response.usage.completion_tokens + repaired.usage.completion_tokens,
            "total_tokens": response.usage.total_tokens + repaired.usage.total_tokens,
        })
        final = repaired.model_copy(update={"usage": combined_usage})
        return parsed, final, 1
