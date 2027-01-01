from __future__ import annotations

import math
from decimal import Decimal

from app.core.config import Settings
from app.core.errors import ManagedQuotaExhaustedError

# Fallback USD per 1M tokens (input, output) for known model families.
# Used only when a model row has no configured cost fields.
FALLBACK_PRICING_USD_PER_1M: dict[str, tuple[Decimal, Decimal]] = {
    "gpt-4o-mini": (Decimal("0.15"), Decimal("0.60")),
    "gpt-4o": (Decimal("2.50"), Decimal("10.00")),
    "claude-3-5-sonnet": (Decimal("3.00"), Decimal("15.00")),
    "claude-3-5-haiku": (Decimal("0.80"), Decimal("4.00")),
    "gemini-2.0-flash": (Decimal("0.10"), Decimal("0.40")),
    "gemini-1.5-pro": (Decimal("1.25"), Decimal("5.00")),
}
DEFAULT_FALLBACK_PRICING = (Decimal("3.00"), Decimal("15.00"))
MAX_PROJECTED_OUTPUT_TOKENS = 1024


def model_pricing_usd_per_1m(model) -> tuple[Decimal, Decimal]:
    input_rate = Decimal(str(model.input_cost_per_1m_usd))
    output_rate = Decimal(str(model.output_cost_per_1m_usd))
    if input_rate > 0 or output_rate > 0:
        return input_rate, output_rate
    model_id = str(model.model_id)
    for prefix, rates in FALLBACK_PRICING_USD_PER_1M.items():
        if model_id.startswith(prefix):
            return rates
    return DEFAULT_FALLBACK_PRICING


def estimate_usage_cost_usd(model, *, prompt_tokens: int, completion_tokens: int) -> Decimal:
    input_rate, output_rate = model_pricing_usd_per_1m(model)
    return (
        input_rate * Decimal(max(0, prompt_tokens)) / Decimal(1_000_000)
        + output_rate * Decimal(max(0, completion_tokens)) / Decimal(1_000_000)
    )


def project_call_cost_usd(model, *, prompt_chars: int, settings: Settings) -> tuple[Decimal, int]:
    """Conservative pre-call cost/token projection for Managed AI quota reservation."""
    input_tokens = max(1, math.ceil(max(0, prompt_chars) / 4))
    output_tokens = min(MAX_PROJECTED_OUTPUT_TOKENS, max(256, int(model.max_context_tokens) // 8))
    projected_tokens = input_tokens + output_tokens
    return estimate_usage_cost_usd(
        model, prompt_tokens=input_tokens, completion_tokens=output_tokens
    ), projected_tokens


def require_affordable_projection(
    model, *, prompt_chars: int, settings: Settings, quota: dict
) -> None:
    if not settings.ai_quota_reservation_enabled:
        return
    projected_cost, projected_tokens = project_call_cost_usd(
        model, prompt_chars=prompt_chars, settings=settings
    )
    if projected_cost > Decimal(str(quota["credits_remaining_usd"])):
        raise ManagedQuotaExhaustedError(
            "Insufficient BuildWise-Managed AI credits for this request; no BYOAI fallback will be used",
            details={"projected_cost_usd": f"{projected_cost:.6f}"},
        )
    if projected_tokens > int(quota["tokens_remaining"]):
        raise ManagedQuotaExhaustedError(
            "Insufficient BuildWise-Managed AI token quota for this request; no BYOAI fallback will be used",
            details={"projected_tokens": projected_tokens},
        )
