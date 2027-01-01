"""Phase 3: model health/circuit columns and provider health events

Revision ID: e4f1a2b3c4d5
Revises: bdc7d0b4890a
Create Date: 2026-12-31
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e4f1a2b3c4d5"
down_revision = "bdc7d0b4890a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("ai_models") as batch:
        batch.add_column(sa.Column("circuit_state", sa.String(16), nullable=False, server_default="CLOSED"))
        batch.add_column(sa.Column("consecutive_failures", sa.Integer(), nullable=False, server_default="0"))
        batch.add_column(sa.Column("last_checked_at", sa.DateTime(timezone=True), nullable=True))
        batch.add_column(sa.Column("last_error_code", sa.String(60), nullable=True))
        batch.add_column(sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True))

    op.create_table(
        "ai_provider_health_events",
        sa.Column("id", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column(
            "provider_type",
            sa.Enum(
                "OPENAI", "ANTHROPIC", "GEMINI", "OLLAMA", "LM_STUDIO", "CUSTOM_OPENAI",
                name="providertype", native_enum=False, length=40,
            ),
            nullable=False,
        ),
        sa.Column("model_id", sa.String(200), nullable=True),
        sa.Column("previous_status", sa.String(32), nullable=False),
        sa.Column("new_status", sa.String(32), nullable=False),
        sa.Column("previous_circuit_state", sa.String(16), nullable=False),
        sa.Column("new_circuit_state", sa.String(16), nullable=False),
        sa.Column("error_code", sa.String(60), nullable=True),
        sa.Column("reason", sa.String(300), nullable=True),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_ai_provider_health_events_id", "ai_provider_health_events", ["id"])
    op.create_index("ix_ai_provider_health_events_model_id", "ai_provider_health_events", ["model_id"])


def downgrade() -> None:
    op.drop_index("ix_ai_provider_health_events_id", table_name="ai_provider_health_events", if_exists=True)
    op.drop_index("ix_ai_provider_health_events_model_id", table_name="ai_provider_health_events")
    op.drop_table("ai_provider_health_events")
    with op.batch_alter_table("ai_models") as batch:
        batch.drop_column("last_error_at")
        batch.drop_column("last_error_code")
        batch.drop_column("last_checked_at")
        batch.drop_column("consecutive_failures")
        batch.drop_column("circuit_state")
