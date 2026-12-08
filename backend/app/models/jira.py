from datetime import datetime
from uuid import UUID

from sqlalchemy import DateTime, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.catalog import ScopedRow, scoped_fk
from app.models.foundation import Base


class JiraLink(ScopedRow, Base):
    __tablename__ = "jira_links"
    __table_args__ = (
        scoped_fk("incident_id", "incidents"),
        UniqueConstraint("incident_id"),
        UniqueConstraint("workspace_id", "mode", "issue_key"),
        UniqueConstraint("correlation_id"),
        Index("ix_jira_links_poll", "workspace_id", "next_poll_at"),
    )

    incident_id: Mapped[UUID]
    mode: Mapped[str] = mapped_column(String(16))
    correlation_id: Mapped[str] = mapped_column(String(64))
    issue_key: Mapped[str] = mapped_column(String(64))
    issue_url: Mapped[str | None] = mapped_column(String(512))
    external_status_id: Mapped[str] = mapped_column(String(64))
    external_status_name: Mapped[str] = mapped_column(String(120))
    external_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_synced_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_poll_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sync_state: Mapped[str] = mapped_column(String(24))
    last_error: Mapped[str | None] = mapped_column(String(64))


class WebhookReceipt(ScopedRow, Base):
    __tablename__ = "webhook_receipts"
    __table_args__ = (
        UniqueConstraint("workspace_id", "provider", "delivery_id"),
        scoped_fk("incident_id", "incidents"),
        Index("ix_webhook_receipts_pending", "workspace_id", "processed_at"),
    )

    provider: Mapped[str] = mapped_column(String(16))
    delivery_id: Mapped[str] = mapped_column(String(64))
    payload_hash: Mapped[str] = mapped_column(String(64))
    incident_id: Mapped[UUID]
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DryRunIssue(ScopedRow, Base):
    __tablename__ = "jira_dry_run_issues"
    __table_args__ = (
        UniqueConstraint("workspace_id", "number"),
        UniqueConstraint("workspace_id", "correlation_id"),
    )

    number: Mapped[int]
    correlation_id: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16))
    summary: Mapped[str] = mapped_column(String(255))
    description: Mapped[dict] = mapped_column(JSONB)
    comments: Mapped[dict] = mapped_column(JSONB)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
