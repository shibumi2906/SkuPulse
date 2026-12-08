from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    Index,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.incidents import BusinessState, DeliveryState, Severity, WorkflowState
from app.domain.inventory import RuleType
from app.models.catalog import MONEY, ScopedRow, scoped_fk
from app.models.foundation import Base


def state_type(values, name):
    return Enum(values, name=name, native_enum=False, create_constraint=True)


class Incident(ScopedRow, Base):
    __tablename__ = "incidents"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "fingerprint", "episode_no"),
        scoped_fk("account_id", "channel_accounts"),
        scoped_fk("listing_id", "listings"),
        scoped_fk("last_evaluated_run_id", "sync_runs"),
        CheckConstraint("version >= 1 AND episode_no >= 1"),
        CheckConstraint("(business_state = 'RESOLVED') = (resolved_at IS NOT NULL)"),
        Index(
            "uq_incidents_active_fingerprint",
            "workspace_id",
            "fingerprint",
            unique=True,
            postgresql_where=text("business_state = 'ACTIVE'"),
        ),
        Index(
            "ix_incidents_workspace_state_severity", "workspace_id", "business_state", "severity"
        ),
        Index("ix_incidents_workspace_listing", "workspace_id", "listing_id"),
    )

    account_id: Mapped[UUID]
    listing_id: Mapped[UUID | None]
    rule_type: Mapped[RuleType] = mapped_column(state_type(RuleType, "incident_rule"))
    fingerprint: Mapped[str] = mapped_column(String(64))
    episode_no: Mapped[int]
    business_state: Mapped[BusinessState] = mapped_column(
        state_type(BusinessState, "incident_business")
    )
    workflow_state: Mapped[WorkflowState] = mapped_column(
        state_type(WorkflowState, "incident_workflow")
    )
    delivery_state: Mapped[DeliveryState] = mapped_column(
        state_type(DeliveryState, "incident_delivery")
    )
    severity: Mapped[Severity] = mapped_column(state_type(Severity, "incident_severity"))
    impact_kind: Mapped[str | None] = mapped_column(String(40))
    impact_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    currency: Mapped[str | None] = mapped_column(String(3))
    evidence: Mapped[dict] = mapped_column(JSONB)
    evidence_hash: Mapped[str] = mapped_column(String(64))
    healthy_observations: Mapped[list[str]] = mapped_column(JSONB)
    quality_warning: Mapped[bool]
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_evaluated_run_id: Mapped[UUID]
    suppress_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resume_workflow: Mapped[WorkflowState | None] = mapped_column(
        state_type(WorkflowState, "incident_resume_workflow")
    )
    version: Mapped[int]


class IncidentEvent(ScopedRow, Base):
    __tablename__ = "incident_events"
    __table_args__ = (
        scoped_fk("incident_id", "incidents"),
        scoped_fk("run_id", "sync_runs"),
        Index("ix_incident_events_incident_created", "incident_id", "created_at"),
    )

    incident_id: Mapped[UUID]
    run_id: Mapped[UUID | None]
    type: Mapped[str] = mapped_column(String(40))
    actor: Mapped[str] = mapped_column(String(64))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    version: Mapped[int]
    old_state: Mapped[dict | None] = mapped_column(JSONB)
    new_state: Mapped[dict] = mapped_column(JSONB)
    evidence: Mapped[dict] = mapped_column(JSONB)


class OutboxEvent(ScopedRow, Base):
    __tablename__ = "outbox_events"
    __table_args__ = (
        scoped_fk("incident_id", "incidents"),
        UniqueConstraint("workspace_id", "event_key"),
        CheckConstraint("attempts >= 0"),
        Index("ix_outbox_events_status_available", "status", "available_at"),
    )

    event_key: Mapped[str] = mapped_column(String(64))
    incident_id: Mapped[UUID]
    action: Mapped[str] = mapped_column(String(16))
    payload: Mapped[dict] = mapped_column(JSONB)
    status: Mapped[str] = mapped_column(String(24))
    attempts: Mapped[int]
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None]
    reconcile_attempts: Mapped[int] = mapped_column(server_default=text("0"))
    last_error: Mapped[str | None] = mapped_column(String(64))
