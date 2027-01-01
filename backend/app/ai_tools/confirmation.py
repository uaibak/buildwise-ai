from __future__ import annotations

import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

from app.core.cache import KeyValueStore, decode_json
from app.core.errors import ConfirmationRequiredError

_CONFIRMATION_TTL_SECONDS = 300


@dataclass(frozen=True)
class ConfirmationRequest:
    token: str
    tool_name: str
    organization_id: str
    user_id: str
    arguments_hash: str
    expires_at: float


class ConfirmationService:
    """Short-lived, HMAC-signed, single-use confirmation gate for state-changing AI tools.

    When a shared ``KeyValueStore`` (Redis) is supplied, pending confirmations survive
    restarts and are shared across API workers. Without one, an in-process store is used.
    """

    def __init__(
        self,
        ttl_seconds: int = _CONFIRMATION_TTL_SECONDS,
        *,
        secret: str = "",
        store: KeyValueStore | None = None,
    ) -> None:
        self._ttl = ttl_seconds
        self._secret = (secret or "buildwise-dev-confirmation-secret").encode("utf-8")
        self._store = store
        self._pending: dict[str, ConfirmationRequest] = {}

    @staticmethod
    def _hash_arguments(arguments: dict) -> str:
        serialized = json.dumps(arguments, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def _sign(self, token_id: str) -> str:
        return hmac.new(self._secret, token_id.encode("utf-8"), hashlib.sha256).hexdigest()[:32]

    def _make_token(self) -> tuple[str, str]:
        token_id = secrets.token_urlsafe(24)
        return token_id, f"{token_id}.{self._sign(token_id)}"

    def _valid_signature(self, token: str) -> bool:
        parts = token.rsplit(".", 1)
        if len(parts) != 2:
            return False
        token_id, signature = parts
        return hmac.compare_digest(signature, self._sign(token_id))

    def _key(self, token: str) -> str:
        return f"confirmation:{hashlib.sha256(token.encode('utf-8')).hexdigest()}"

    def _as_json(self, entry: ConfirmationRequest) -> str:
        return json.dumps({
            "token": entry.token,
            "tool_name": entry.tool_name,
            "organization_id": entry.organization_id,
            "user_id": entry.user_id,
            "arguments_hash": entry.arguments_hash,
            "expires_at": entry.expires_at,
        })

    @staticmethod
    def _from_json(raw: dict) -> ConfirmationRequest | None:
        try:
            return ConfirmationRequest(
                token=str(raw["token"]),
                tool_name=str(raw["tool_name"]),
                organization_id=str(raw["organization_id"]),
                user_id=str(raw["user_id"]),
                arguments_hash=str(raw["arguments_hash"]),
                expires_at=float(raw["expires_at"]),
            )
        except (KeyError, TypeError, ValueError):
            return None

    async def request(
        self,
        *,
        tool_name: str,
        organization_id: str,
        user_id: str,
        arguments: dict,
    ) -> ConfirmationRequest:
        token_id, token = self._make_token()
        entry = ConfirmationRequest(
            token=token,
            tool_name=tool_name,
            organization_id=organization_id,
            user_id=user_id,
            arguments_hash=self._hash_arguments(arguments),
            expires_at=time.time() + self._ttl,
        )
        if self._store is not None:
            await self._store.set(self._key(token), self._as_json(entry), self._ttl)
        else:
            self._pending[token] = entry
        return entry

    async def verify(
        self,
        *,
        token: str | None,
        tool_name: str,
        organization_id: str,
        user_id: str,
        arguments: dict,
    ) -> None:
        if not token or not self._valid_signature(token):
            raise ConfirmationRequiredError(
                "Explicit user confirmation is required before changing project data",
                details={"tool": tool_name},
            )
        if self._store is not None:
            raw = await self._store.get(self._key(token))
            entry = self._from_json(decode_json(raw)) if raw else None
        else:
            entry = self._pending.get(token)
        now = time.time()
        arguments_hash = self._hash_arguments(arguments)
        if (
            entry is None
            or entry.expires_at < now
            or entry.token != token
            or entry.tool_name != tool_name
            or entry.organization_id != organization_id
            or entry.user_id != user_id
            or entry.arguments_hash != arguments_hash
        ):
            raise ConfirmationRequiredError(
                "Explicit user confirmation is required before changing project data",
                details={"tool": tool_name},
            )
        if self._store is not None:
            consumed = await self._store.compare_and_pop(self._key(token), raw)
            if not consumed:
                raise ConfirmationRequiredError(
                    "Explicit user confirmation is required before changing project data",
                    details={"tool": tool_name},
                )
        else:
            self._pending.pop(token, None)
