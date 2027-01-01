from __future__ import annotations

from sqlalchemy import Boolean, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.core.enums import Permission, Role
from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, str_enum


class Organization(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "organizations"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(100), unique=True, index=True, nullable=False)
    country_code: Mapped[str] = mapped_column(String(2), default="PK", nullable=False)
    default_currency: Mapped[str] = mapped_column(String(3), default="PKR", nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    ai_allowed_modes_json: Mapped[str] = mapped_column(
        String(200), default='["BYOAI", "MANAGED"]', nullable=False
    )
    ai_allowed_providers_json: Mapped[str] = mapped_column(
        String(1000), default="[]", nullable=False
    )


class OrganizationMember(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "organization_members"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_org_member"),
    )

    organization_id: Mapped[str] = mapped_column(
        ForeignKey("organizations.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[str] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    role: Mapped[Role] = mapped_column(str_enum(Role), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)


class RolePermission(Base, UUIDPrimaryKeyMixin, TimestampMixin):
    __tablename__ = "role_permissions"
    __table_args__ = (
        UniqueConstraint("role", "permission", name="uq_role_permission"),
    )

    role: Mapped[Role] = mapped_column(str_enum(Role), nullable=False)
    permission: Mapped[Permission] = mapped_column(str_enum(Permission), nullable=False)
    description: Mapped[str | None] = mapped_column(String(300), nullable=True)
