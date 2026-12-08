"""Add incident episodes, timeline, and outbox.

Revision ID: 0004_incidents
Revises: 0003_inventory
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_incidents"
down_revision = "0003_inventory"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "incidents",
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("listing_id", sa.Uuid(), nullable=True),
        sa.Column(
            "rule_type",
            sa.Enum(
                "INV_STOCKOUT",
                "DATA_STALE",
                name="incident_rule",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("fingerprint", sa.String(length=64), nullable=False),
        sa.Column("episode_no", sa.Integer(), nullable=False),
        sa.Column(
            "business_state",
            sa.Enum(
                "ACTIVE",
                "RESOLVED",
                name="incident_business",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "workflow_state",
            sa.Enum(
                "OPEN",
                "ACKNOWLEDGED",
                "IN_PROGRESS",
                "SNOOZED",
                "DISMISSED",
                "DONE",
                name="incident_workflow",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "delivery_state",
            sa.Enum(
                "NOT_CONFIGURED",
                "PENDING",
                "SYNCED",
                "ERROR",
                "UNKNOWN_REMOTE",
                name="incident_delivery",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column(
            "severity",
            sa.Enum(
                "WARNING",
                "CRITICAL",
                name="incident_severity",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=False,
        ),
        sa.Column("impact_kind", sa.String(length=40), nullable=True),
        sa.Column("impact_amount", sa.Numeric(precision=20, scale=6), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence_hash", sa.String(length=64), nullable=False),
        sa.Column("healthy_observations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("quality_warning", sa.Boolean(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_evaluated_run_id", sa.Uuid(), nullable=False),
        sa.Column("suppress_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "resume_workflow",
            sa.Enum(
                "OPEN",
                "ACKNOWLEDGED",
                "IN_PROGRESS",
                "SNOOZED",
                "DISMISSED",
                "DONE",
                name="incident_resume_workflow",
                native_enum=False,
                create_constraint=True,
            ),
            nullable=True,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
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
        sa.CheckConstraint("(business_state = 'RESOLVED') = (resolved_at IS NOT NULL)"),
        sa.CheckConstraint("version >= 1 AND episode_no >= 1"),
        sa.ForeignKeyConstraint(
            ["workspace_id", "account_id"],
            ["channel_accounts.workspace_id", "channel_accounts.id"],
            name="fk_channel_accounts_account_id_scope",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "last_evaluated_run_id"],
            ["sync_runs.workspace_id", "sync_runs.id"],
            name="fk_sync_runs_last_evaluated_run_id_scope",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "listing_id"],
            ["listings.workspace_id", "listings.id"],
            name="fk_listings_listing_id_scope",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("workspace_id", "fingerprint", "episode_no"),
        sa.UniqueConstraint("workspace_id", "id"),
    )
    op.create_index(op.f("ix_incidents_workspace_id"), "incidents", ["workspace_id"], unique=False)
    op.create_index(
        "ix_incidents_workspace_listing", "incidents", ["workspace_id", "listing_id"], unique=False
    )
    op.create_index(
        "ix_incidents_workspace_state_severity",
        "incidents",
        ["workspace_id", "business_state", "severity"],
        unique=False,
    )
    op.create_index(
        "uq_incidents_active_fingerprint",
        "incidents",
        ["workspace_id", "fingerprint"],
        unique=True,
        postgresql_where=sa.text("business_state = 'ACTIVE'"),
    )
    op.create_table(
        "incident_events",
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("type", sa.String(length=40), nullable=False),
        sa.Column("actor", sa.String(length=64), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("old_state", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("new_state", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("evidence", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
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
            ["workspace_id", "run_id"],
            ["sync_runs.workspace_id", "sync_runs.id"],
            name="fk_sync_runs_run_id_scope",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_incident_events_incident_created",
        "incident_events",
        ["incident_id", "created_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_incident_events_workspace_id"), "incident_events", ["workspace_id"], unique=False
    )
    op.create_table(
        "outbox_events",
        sa.Column("event_key", sa.String(length=64), nullable=False),
        sa.Column("incident_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=16), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_until", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("attempts >= 0"),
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
        sa.UniqueConstraint("workspace_id", "event_key"),
    )
    op.create_index(
        "ix_outbox_events_status_available",
        "outbox_events",
        ["status", "available_at"],
        unique=False,
    )
    op.create_index(
        op.f("ix_outbox_events_workspace_id"), "outbox_events", ["workspace_id"], unique=False
    )


def downgrade():
    op.drop_table("outbox_events")
    op.drop_table("incident_events")
    op.drop_table("incidents")
