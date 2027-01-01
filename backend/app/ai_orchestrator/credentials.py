from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_adapters.models import ConnectionConfig
from app.core.config import Settings
from app.core.encryption import EncryptionService
from app.core.enums import ConnectionStatus, ProviderType
from app.core.errors import CredentialError, ManagedQuotaExhaustedError
from app.core.logging import redact_object

_MANAGED_KEY_BY_PROVIDER = {
    ProviderType.OPENAI: "managed_openai_api_key",
    ProviderType.ANTHROPIC: "managed_anthropic_api_key",
    ProviderType.GEMINI: "managed_gemini_api_key",
}


class CredentialResolver:
    """Resolves provider credentials strictly within the selected AI mode.

    BYOAI never reads managed keys; Managed AI never reads a user's saved BYOAI key.
    """

    def __init__(self, settings: Settings, encryption: EncryptionService) -> None:
        self._settings = settings
        self._encryption = encryption

    async def resolve_byoai(
        self,
        session: AsyncSession,
        *,
        organization_id: str,
        user_id: str,
        provider_type: ProviderType,
        connection_id: str | None = None,
    ) -> ConnectionConfig:
        from app.ai_orchestrator.models import AIProviderConnection

        stmt = select(AIProviderConnection).where(
            AIProviderConnection.organization_id == organization_id,
            AIProviderConnection.user_id == user_id,
            AIProviderConnection.is_managed.is_(False),
            AIProviderConnection.is_revoked.is_(False),
            AIProviderConnection.provider_type == provider_type,
        )
        if connection_id:
            stmt = stmt.where(AIProviderConnection.id == connection_id)
        connection = (await session.execute(stmt)).scalars().first()
        if connection is None:
            raise CredentialError(
                "No active BYOAI connection found for the selected provider",
                details={"provider": provider_type.value},
            )
        if connection.status in (ConnectionStatus.INVALID, ConnectionStatus.EXPIRED,
                                 ConnectionStatus.REVOKED):
            raise CredentialError(
                "BYOAI connection is invalid, expired or revoked; update your API key",
                details={"provider": provider_type.value, "status": connection.status.value},
            )
        try:
            plaintext = self._encryption.decrypt_secret(
                connection.encrypted_secret,
                organization_id=organization_id,
                connection_id=connection.id,
            )
        except CredentialError as exc:
            raise CredentialError(
                "Stored BYOAI credential could not be decrypted; rotate your API key"
            ) from exc
        return ConnectionConfig(
            provider_type=provider_type,
            api_key=SecretStr(plaintext),
            endpoint_url=connection.endpoint_url if connection.is_custom_endpoint else None,
            organization_id=organization_id,
            connection_id=connection.id,
        )

    async def resolve_managed(self, *, provider_type: ProviderType) -> ConnectionConfig:
        attr = _MANAGED_KEY_BY_PROVIDER.get(provider_type)
        if attr is None:
            raise CredentialError(
                "Managed AI is not available for this provider",
                details={"provider": provider_type.value},
            )
        api_key = getattr(self._settings, attr, "")
        if not api_key:
            raise ManagedQuotaExhaustedError(
                "BuildWise-Managed AI is not configured for this provider; no BYOAI fallback will be used",
                details={"provider": provider_type.value},
            )
        return ConnectionConfig(
            provider_type=provider_type,
            api_key=SecretStr(api_key),
            endpoint_url=None,
            organization_id="",
            connection_id="",
        )


async def validate_managed_entitlement(
    session: AsyncSession,
    *,
    organization_id: str,
    estimated_cost_usd: Decimal = Decimal("0"),
    estimated_tokens: int = 0,
) -> dict:
    """Check BuildWise-managed quota; raises ManagedQuotaExhaustedError when exhausted.

    Never consults or falls back to a user's BYOAI credential.
    """
    from app.ai_usage.models import ManagedAIQuota
    from app.organizations.models import Organization

    org = await session.get(Organization, organization_id)
    if org is None or not org.is_active:
        raise ManagedQuotaExhaustedError("Organization is not eligible for Managed AI")
    today = date.today()
    quotas = (
        await session.execute(
            select(ManagedAIQuota).where(
                ManagedAIQuota.organization_id == organization_id,
                ManagedAIQuota.is_active.is_(True),
                ManagedAIQuota.period_start <= today,
                ManagedAIQuota.period_end >= today,
            )
        )
    ).scalars().all()
    if not quotas:
        raise ManagedQuotaExhaustedError(
            "No active BuildWise-Managed AI quota for this billing period; no BYOAI fallback will be used"
        )
    quota = quotas[0]
    projected_cost = quota.credits_used_usd + estimated_cost_usd
    projected_tokens = quota.tokens_used + estimated_tokens
    if projected_cost >= quota.credit_limit_usd or projected_tokens >= quota.token_limit:
        raise ManagedQuotaExhaustedError(
            "BuildWise-Managed AI credits or token quota exhausted; no BYOAI fallback will be used",
            details=redact_object({"quota_id": quota.id, "period_end": quota.period_end.isoformat()}),
        )
    return {
        "quota_id": quota.id,
        "credits_remaining_usd": quota.credit_limit_usd - quota.credits_used_usd,
        "tokens_remaining": quota.token_limit - quota.tokens_used,
    }
