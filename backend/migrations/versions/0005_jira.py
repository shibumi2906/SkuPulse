"""Add Jira links, webhook receipts, and delivery leases.

Revision ID: 0005_jira
Revises: 0004_incidents
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_jira"
down_revision = "0004_incidents"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("workspaces", sa.Column("jira_auto_close", sa.Boolean(), nullable=True))
    op.create_table(
        "jira_links",
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("mode", sa.String(length=16), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("issue_key", sa.String(length=64), nullable=False),
        sa.Column("issue_url", sa.String(length=512), nullable=True),
        sa.Column("external_status_id", sa.String(length=64), nullable=False),
        sa.Column("external_status_name", sa.String(length=120), nullable=False),
        sa.Column("external_updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_poll_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sync_state", sa.String(length=24), nullable=False),
        sa.Column("last_error", sa.String(length=64), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["workspace_id", "incident_id"],
            ["incidents.workspace_id", "incidents.id"],
            name="fk_incidents_incident_id_scope",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("correlation_id"),
        sa.UniqueConstraint("incident_id"),
        sa.UniqueConstraint("workspace_id", "mode", "issue_key"),
    )
    op.create_index(
        "ix_jira_links_poll", "jira_links", ["workspace_id", "next_poll_at"], unique=False
    )
    op.create_index(
        op.f("ix_jira_links_workspace_id"), "jira_links", ["workspace_id"], unique=False
    )
    op.create_table(
        "jira_dry_run_issues",
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("description", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("comments", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "correlation_id"),
        sa.UniqueConstraint("workspace_id", "number"),
    )
    op.create_index(
        op.f("ix_jira_dry_run_issues_workspace_id"),
        "jira_dry_run_issues",
        ["workspace_id"],
        unique=False,
    )
    op.create_table(
        "webhook_receipts",
        sa.Column("provider", sa.String(length=16), nullable=False),
        sa.Column("delivery_id", sa.String(length=64), nullable=False),
        sa.Column("payload_hash", sa.String(length=64), nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(
            ["workspace_id", "incident_id"],
            ["incidents.workspace_id", "incidents.id"],
            name="fk_incidents_incident_id_scope",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "provider", "delivery_id"),
    )
    op.create_index(
        "ix_webhook_receipts_pending",
        "webhook_receipts",
        ["workspace_id", "processed_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_webhook_receipts_workspace_id"), "webhook_receipts", ["workspace_id"], unique=False
    )
    op.add_column("outbox_events", sa.Column("lease_token", sa.Uuid(), nullable=True))
    op.add_column(
        "outbox_events",
        sa.Column("reconcile_attempts", sa.Integer(), server_default=sa.text("0"), nullable=False),
    )


def downgrade():
    op.drop_column("workspaces", "jira_auto_close")
    op.drop_column("outbox_events", "reconcile_attempts")
    op.drop_column("outbox_events", "lease_token")
    op.drop_table("webhook_receipts")
    op.drop_table("jira_dry_run_issues")
    op.drop_table("jira_links")
