from __future__ import annotations

from dataclasses import dataclass

from app.core.enums import AIMode
from app.core.errors import ModePolicyDeniedError, ModeSwitchConsentError


@dataclass(frozen=True)
class ResolvedMode:
    mode: AIMode
    changed: bool
    reason: str


def resolve_ai_mode(
    *,
    current_mode: AIMode,
    requested_mode: AIMode | None,
    allowed_modes: list[AIMode],
    explicit_mode_switch_consent: bool,
    require_switch_confirmation: bool = True,
) -> ResolvedMode:
    """Resolve AI mode with strict no-silent-switch semantics.

    Provider failures are never passed to this function as a trigger to switch modes;
    failures propagate as clear errors to the caller.
    """
    if not allowed_modes:
        raise ModePolicyDeniedError("No AI access modes are enabled for this organization")
    if requested_mode is None:
        if current_mode not in allowed_modes:
            raise ModePolicyDeniedError(
                "Current AI mode is not permitted by organization policy",
                details={"current_mode": current_mode.value},
            )
        return ResolvedMode(mode=current_mode, changed=False, reason="effective_preference")

    if requested_mode not in allowed_modes:
        raise ModePolicyDeniedError(
            "Requested AI mode is not permitted by organization policy",
            details={"requested_mode": requested_mode.value},
        )

    changed = requested_mode != current_mode
    if changed and require_switch_confirmation and not explicit_mode_switch_consent:
        raise ModeSwitchConsentError(
            "Switching between BYOAI and BuildWise-Managed AI requires explicit user confirmation",
            details={"current_mode": current_mode.value, "requested_mode": requested_mode.value},
        )
    return ResolvedMode(
        mode=requested_mode,
        changed=changed,
        reason="explicit_request" if changed else "effective_preference",
    )
