from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, String
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from app.core.logging import get_logger, redact_object
from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

logger = get_logger(__name__)


class AuditLog(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "audit_logs"

    organization_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    actor_user_id: Mapped[str | None] = mapped_column(String(36), index=True, nullable=True)
    action: Mapped[str] = mapped_column(String(120), index=True, nullable=False)
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(64), default="", nullable=False)
    ip_address: Mapped[str | None] = mapped_column(String(64), nullable=True)


class AuditService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def record(
        self,
        *,
        action: str,
        resource_type: str,
        organization_id: str | None = None,
        actor_user_id: str | None = None,
        resource_id: str | None = None,
        metadata: dict[str, Any] | None = None,
        correlation_id: str = "",
        ip_address: str | None = None,
    ) -> AuditLog:
        safe_metadata = redact_object(metadata or {})
        entry = AuditLog(
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            metadata_json=safe_metadata,  # type: ignore[arg-type]
            correlation_id=correlation_id,
            ip_address=ip_address,
        )
        self._session.add(entry)
        logger.info(
            "audit",
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            organization_id=organization_id,
            actor_user_id=actor_user_id,
            metadata=safe_metadata,
        )
        return entry
