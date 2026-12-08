"""Add AI analyses and daily digests.

Revision ID: 0006_intelligence
Revises: 0005_jira
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006_intelligence"
down_revision = "0005_jira"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_digests",
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("output", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("quality", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("provider_calls", sa.Integer(), nullable=False),
        sa.Column("call_budget", sa.Integer(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("provider_calls >= 0"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["sync_runs.workspace_id", "sync_runs.id"],
            name="fk_sync_runs_run_id_scope",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("run_id"),
    )
    op.create_index(
        "ix_ai_digests_workspace_created",
        "ai_digests",
        ["workspace_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_digests_workspace_id"), "ai_digests", ["workspace_id"], unique=False
    )
    op.create_table(
        "ai_analyses",
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=False),
        sa.Column("evidence_hash", sa.String(length=64), nullable=False),
        sa.Column("prompt_version", sa.String(length=32), nullable=False),
        sa.Column("requested_provider", sa.String(length=16), nullable=False),
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("model", sa.String(length=128), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("output", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("lease_token", sa.Uuid(), nullable=True),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("error", sa.String(length=64), nullable=True),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workspace_id", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("status IN ('PENDING', 'READY', 'FALLBACK', 'FAILED')"),
        sa.CheckConstraint("attempts BETWEEN 0 AND 2"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "incident_id"],
            ["incidents.workspace_id", "incidents.id"],
            name="fk_incidents_incident_id_scope",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "run_id"],
            ["sync_runs.workspace_id", "sync_runs.id"],
            name="fk_sync_runs_run_id_scope",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("incident_id", "evidence_hash", "prompt_version"),
    )
    op.create_index(
        "ix_ai_analyses_queue",
        "ai_analyses",
        ["workspace_id", "status", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_ai_analyses_workspace_id"), "ai_analyses", ["workspace_id"], unique=False
    )


def downgrade():
    op.drop_table("ai_analyses")
    op.drop_table("ai_digests")
