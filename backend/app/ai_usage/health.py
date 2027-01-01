from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_usage.models import ProviderHealthEvent
from app.core.cache import KeyValueStore, decode_json
from app.core.config import Settings
from app.core.enums import ProviderType
from app.core.errors import ModelUnhealthyError
from app.core.logging import get_logger

logger = get_logger(__name__)

STATE_TTL_SECONDS = 86_400


class ProviderHealthMonitor:
    """Shared circuit breaker and health state for managed and BYOAI model calls."""

    def __init__(
        self,
        settings: Settings,
        store: KeyValueStore,
        session: AsyncSession | None = None,
    ) -> None:
        self._settings = settings
        self._store = store
        self._session = session

    def _key(self, model_id: str) -> str:
        return f"health:model:{model_id}"

    async def _load(self, model_id: str) -> dict[str, Any]:
        state = decode_json(await self._store.get(self._key(model_id)))
        if state is None:
            return {
                "circuit_state": "CLOSED",
                "consecutive_failures": 0,
                "last_failure_at": 0.0,
                "last_success_at": 0.0,
                "last_error_code": None,
                "probe_in_flight": False,
            }
        return state

    async def _save(self, model_id: str, state: dict[str, Any]) -> None:
        await self._store.set(self._key(model_id), json.dumps(state), STATE_TTL_SECONDS)

    async def _db_model(self, model_id: str):
        from app.ai_orchestrator.models import AIModel

        if self._session is None:
            return None
        return (
            await self._session.execute(select(AIModel).where(AIModel.model_id == model_id))
        ).scalars().first()

    async def _record_event(
        self,
        *,
        provider_type: ProviderType,
        model_id: str | None,
        previous_status: str,
        new_status: str,
        previous_circuit: str,
        new_circuit: str,
        error_code: str | None = None,
        reason: str | None = None,
    ) -> None:
        if self._session is None:
            return
        self._session.add(
            ProviderHealthEvent(
                provider_type=provider_type,
                model_id=model_id,
                previous_status=previous_status,
                new_status=new_status,
                previous_circuit_state=previous_circuit,
                new_circuit_state=new_circuit,
                error_code=error_code,
                reason=reason,
                occurred_at=datetime.now(timezone.utc),
            )
        )
        await self._session.flush()

    async def allow_request(self, model_id: str) -> bool:
        """Enforce circuit-breaker state before invoking a provider."""
        row = await self._db_model(model_id)
        if row is not None and (not row.is_enabled or row.health_status == "DISABLED"):
            raise ModelUnhealthyError(
                "Model is disabled by an administrator",
                model=model_id,
                details={"health_status": "DISABLED"},
            )
        state = await self._load(model_id)
        circuit = str(state["circuit_state"])
        if circuit == "CLOSED":
            return True
        if circuit == "OPEN":
            if time.time() - float(state.get("last_failure_at", 0)) >= self._settings.ai_health_cooldown_seconds:
                state["circuit_state"] = "HALF_OPEN"
                state["probe_in_flight"] = True
                await self._save(model_id, state)
                return True
            raise ModelUnhealthyError(
                "Model circuit is open after repeated failures; retry after cooldown",
                model=model_id,
                details={
                    "circuit_state": "OPEN",
                    "cooldown_seconds": self._settings.ai_health_cooldown_seconds,
                },
            )
        # HALF_OPEN: permit exactly one probe
        if state.get("probe_in_flight"):
            raise ModelUnhealthyError(
                "Model health probe already in flight",
                model=model_id,
                details={"circuit_state": "HALF_OPEN"},
            )
        state["probe_in_flight"] = True
        await self._save(model_id, state)
        return True

    async def record_success(self, *, model_id: str, provider_type: ProviderType) -> None:
        state = await self._load(model_id)
        previous = str(state["circuit_state"])
        row = await self._db_model(model_id)
        previous_status = row.health_status if row is not None else "HEALTHY"
        state.update({
            "circuit_state": "CLOSED",
            "consecutive_failures": 0,
            "last_success_at": time.time(),
            "last_error_code": None,
            "probe_in_flight": False,
        })
        await self._save(model_id, state)
        if row is not None and previous_status != "DISABLED":
            row.health_status = "HEALTHY"
            row.circuit_state = "CLOSED"
            row.consecutive_failures = 0
            row.last_checked_at = datetime.now(timezone.utc)
            row.last_error_code = None
            row.last_error_at = None
            await self._session.flush()
        if previous != "CLOSED" or previous_status != "HEALTHY":
            await self._record_event(
                provider_type=provider_type, model_id=model_id,
                previous_status=previous_status, new_status="HEALTHY",
                previous_circuit=previous, new_circuit="CLOSED",
                reason="Provider call succeeded",
            )

    async def record_failure(
        self, *, model_id: str, provider_type: ProviderType, error_code: str | None
    ) -> None:
        state = await self._load(model_id)
        previous = str(state["circuit_state"])
        failures = int(state.get("consecutive_failures", 0)) + 1
        now = time.time()
        state.update({
            "consecutive_failures": failures,
            "last_failure_at": now,
            "last_error_code": error_code,
            "probe_in_flight": False,
        })
        new_circuit = previous
        if previous == "HALF_OPEN" or failures >= self._settings.ai_health_failure_threshold:
            new_circuit = "OPEN"
        state["circuit_state"] = new_circuit
        await self._save(model_id, state)

        row = await self._db_model(model_id)
        previous_status = row.health_status if row is not None else "HEALTHY"
        new_status = "UNHEALTHY" if new_circuit == "OPEN" else "DEGRADED"
        if row is not None and previous_status != "DISABLED":
            row.health_status = new_status
            row.circuit_state = new_circuit
            row.consecutive_failures = failures
            row.last_checked_at = datetime.now(timezone.utc)
            row.last_error_code = error_code
            row.last_error_at = datetime.now(timezone.utc)
            await self._session.flush()
        if previous_status != new_status or previous != new_circuit:
            await self._record_event(
                provider_type=provider_type, model_id=model_id,
                previous_status=previous_status, new_status=new_status,
                previous_circuit=previous, new_circuit=new_circuit,
                error_code=error_code, reason="Consecutive provider failures",
            )

    async def manual_disable(
        self, *, model_id: str, provider_type: ProviderType, reason: str = "Disabled by admin"
    ) -> None:
        state = await self._load(model_id)
        previous = str(state["circuit_state"])
        state.update({"circuit_state": "OPEN", "probe_in_flight": False})
        await self._save(model_id, state)
        row = await self._db_model(model_id)
        previous_status = row.health_status if row is not None else "HEALTHY"
        if row is not None:
            row.health_status = "DISABLED"
            row.circuit_state = "OPEN"
            row.is_enabled = False
            row.last_checked_at = datetime.now(timezone.utc)
            await self._session.flush()
        await self._record_event(
            provider_type=provider_type, model_id=model_id,
            previous_status=previous_status, new_status="DISABLED",
            previous_circuit=previous, new_circuit="OPEN", reason=reason,
        )

    async def manual_enable(self, *, model_id: str, provider_type: ProviderType) -> None:
        state = await self._load(model_id)
        previous = str(state["circuit_state"])
        state.update({
            "circuit_state": "CLOSED", "consecutive_failures": 0,
            "last_error_code": None, "probe_in_flight": False,
        })
        await self._save(model_id, state)
        row = await self._db_model(model_id)
        previous_status = row.health_status if row is not None else "DISABLED"
        if row is not None:
            row.health_status = "HEALTHY"
            row.circuit_state = "CLOSED"
            row.consecutive_failures = 0
            row.is_enabled = True
            row.last_checked_at = datetime.now(timezone.utc)
            row.last_error_code = None
            row.last_error_at = None
            await self._session.flush()
        await self._record_event(
            provider_type=provider_type, model_id=model_id,
            previous_status=previous_status, new_status="HEALTHY",
            previous_circuit=previous, new_circuit="CLOSED",
            reason="Re-enabled by admin",
        )

    async def snapshot(self, model_id: str) -> dict[str, Any]:
        state = await self._load(model_id)
        row = await self._db_model(model_id)
        return {
            "model_id": model_id,
            "health_status": row.health_status if row is not None else (
                "UNHEALTHY" if state["circuit_state"] == "OPEN"
                else "DEGRADED" if int(state.get("consecutive_failures", 0)) > 0
                else "HEALTHY"
            ),
            "circuit_state": state["circuit_state"],
            "consecutive_failures": state["consecutive_failures"],
            "last_error_code": state.get("last_error_code"),
            "last_success_at": state.get("last_success_at") or None,
            "last_failure_at": state.get("last_failure_at") or None,
        }
