from __future__ import annotations

import json

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai_orchestrator.schemas import AIPreferencesRead, AIPreferencesUpdate
from app.core.enums import AIMode, PreferenceScope, ProviderType
from app.core.errors import ConflictError, ModeSwitchConsentError, ValidationAppError
from app.organizations.models import Organization


def parse_org_policies(org: Organization) -> tuple[list[AIMode], list[ProviderType]]:
    try:
        modes = [AIMode(m) for m in json.loads(org.ai_allowed_modes_json)]
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValidationAppError("Invalid organization AI mode policy") from exc
    try:
        providers = [ProviderType(p) for p in json.loads(org.ai_allowed_providers_json)]
    except (ValueError, json.JSONDecodeError) as exc:
        raise ValidationAppError("Invalid organization AI provider policy") from exc
    return modes, providers


class PreferenceService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_effective(
        self,
        *,
        organization_id: str,
        user_id: str,
        project_id: str | None = None,
    ) -> AIPreferencesRead:
        from app.ai_orchestrator.models import AIPreference

        org = await self._session.get(Organization, organization_id)
        if org is None:
            raise ValidationAppError("Organization not found")
        allowed_modes, allowed_providers = parse_org_policies(org)

        stmt = select(AIPreference).where(AIPreference.organization_id == organization_id)
        rows = (await self._session.execute(stmt)).scalars().all()
        by_scope: dict[PreferenceScope, AIPreference] = {r.scope: r for r in rows}
        chosen: AIPreference | None = None
        if project_id and PreferenceScope.PROJECT in by_scope:
            proj_pref = by_scope[PreferenceScope.PROJECT]
            if proj_pref.project_id == project_id:
                chosen = proj_pref
        if chosen is None:
            user_pref = by_scope.get(PreferenceScope.USER)
            if user_pref and user_pref.user_id == user_id:
                chosen = user_pref
        if chosen is None:
            chosen = by_scope.get(PreferenceScope.ORGANIZATION)

        if chosen is None:
            return AIPreferencesRead(
                scope=PreferenceScope.ORGANIZATION,
                mode=allowed_modes[0] if allowed_modes else AIMode.MANAGED,
                third_party_disclosure_ack=False,
                require_mode_switch_confirmation=True,
                allowed_modes=allowed_modes,
                allowed_providers=allowed_providers,
            )
        return AIPreferencesRead.model_validate({
            **{c.name: getattr(chosen, c.name) for c in AIPreference.__table__.columns},
            "allowed_modes": allowed_modes,
            "allowed_providers": allowed_providers,
        })

    async def update(
        self,
        *,
        organization_id: str,
        user_id: str,
        payload: AIPreferencesUpdate,
    ) -> AIPreferencesRead:
        from app.ai_orchestrator.models import AIPreference

        current = await self.get_effective(
            organization_id=organization_id, user_id=user_id, project_id=payload.project_id
        )
        if payload.mode is not None and payload.mode != current.mode:
            if current.require_mode_switch_confirmation and not payload.explicit_mode_switch_consent:
                raise ModeSwitchConsentError(
                    "Explicit confirmation is required to switch between BYOAI and Managed AI",
                    details={"current_mode": current.mode.value, "requested_mode": payload.mode.value},
                )
            if payload.mode not in current.allowed_modes:
                raise ConflictError("Requested AI mode is not permitted by organization policy")

        stmt = select(AIPreference).where(
            AIPreference.organization_id == organization_id,
            AIPreference.scope == payload.scope,
            AIPreference.user_id == (user_id if payload.scope == PreferenceScope.USER else None),
            AIPreference.project_id == (payload.project_id if payload.scope == PreferenceScope.PROJECT else None),
        )
        row = (await self._session.execute(stmt)).scalars().first()
        if row is None:
            row = AIPreference(
                organization_id=organization_id,
                scope=payload.scope,
                user_id=user_id if payload.scope == PreferenceScope.USER else None,
                project_id=payload.project_id if payload.scope == PreferenceScope.PROJECT else None,
                mode=payload.mode or current.mode,
                provider_connection_id=payload.provider_connection_id,
                model_id=payload.model_id,
                third_party_disclosure_ack=bool(payload.third_party_disclosure_ack),
                require_mode_switch_confirmation=(
                    payload.require_mode_switch_confirmation
                    if payload.require_mode_switch_confirmation is not None
                    else current.require_mode_switch_confirmation
                ),
                updated_by=user_id,
            )
            self._session.add(row)
        else:
            if payload.mode is not None:
                row.mode = payload.mode
            if payload.provider_connection_id is not None:
                row.provider_connection_id = payload.provider_connection_id
            if payload.model_id is not None:
                row.model_id = payload.model_id
            if payload.third_party_disclosure_ack is not None:
                row.third_party_disclosure_ack = payload.third_party_disclosure_ack
            if payload.require_mode_switch_confirmation is not None:
                row.require_mode_switch_confirmation = payload.require_mode_switch_confirmation
            row.updated_by = user_id
        await self._session.flush()
        return await self.get_effective(
            organization_id=organization_id, user_id=user_id, project_id=payload.project_id
        )
