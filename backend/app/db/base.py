from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.core.security import new_id


class Base(DeclarativeBase):
    pass


def str_enum(enum_cls: type[Enum]) -> Any:
    return SAEnum(enum_cls, native_enum=False, length=40, validate_strings=True)


class UUIDPrimaryKeyMixin:
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id, index=True)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class TenantMixin:
    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False, index=True
    )


def import_all_models() -> None:
    """Import every domain module so Base.metadata contains all tables."""
    import app.ai_orchestrator.models  # noqa: F401
    import app.ai_usage.models  # noqa: F401
    import app.catalogue.models  # noqa: F401
    import app.db.audit  # noqa: F401
    import app.estimation.models  # noqa: F401
    import app.organizations.models  # noqa: F401
    import app.projects.models  # noqa: F401
    import app.users.models  # noqa: F401
