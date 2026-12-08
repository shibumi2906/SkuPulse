from datetime import datetime
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.inventory import RuleType
from app.domain.jobs import JobKind, JobStatus, Scenario
from app.models.catalog import ScopedRow, scoped_fk
from app.models.foundation import Base


def status_type(name: str):
    return Enum(JobStatus, name=name, native_enum=False, create_constraint=True)


class RuleConfig(ScopedRow, Base):
    __tablename__ = "rule_configs"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "listing_id", "rule_type", postgresql_nulls_not_distinct=True
        ),
        scoped_fk("listing_id", "listings"),
        CheckConstraint("version >= 1"),
    )
    listing_id: Mapped[UUID | None]
    rule_type: Mapped[RuleType] = mapped_column(
        Enum(RuleType, native_enum=False, create_constraint=True)
    )
    enabled: Mapped[bool]
    params: Mapped[dict] = mapped_column(JSONB)
    version: Mapped[int]


class SyncRun(ScopedRow, Base):
    __tablename__ = "sync_runs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        CheckConstraint("mode IN ('demo', 'local')"),
    )
    mode: Mapped[str] = mapped_column(String(5))
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    status: Mapped[JobStatus] = mapped_column(status_type("sync_run_status"))
    source_summary: Mapped[dict] = mapped_column(JSONB)
    rule_version: Mapped[int]
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))


class AnalyticsResult(ScopedRow, Base):
    __tablename__ = "analytics_results"
    __table_args__ = (
        UniqueConstraint("run_id", "listing_id"),
        scoped_fk("run_id", "sync_runs"),
        scoped_fk("listing_id", "listings"),
    )
    run_id: Mapped[UUID]
    listing_id: Mapped[UUID] = mapped_column(index=True)
    metrics: Mapped[dict] = mapped_column(JSONB)
    quality: Mapped[dict] = mapped_column(JSONB)
    forecast: Mapped[dict] = mapped_column(JSONB)


class Job(ScopedRow, Base):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key"),
        scoped_fk("run_id", "sync_runs"),
        CheckConstraint("attempts >= 0"),
        CheckConstraint("progress BETWEEN 0 AND 100"),
        Index("ix_jobs_status_available_at", "status", "available_at"),
        Index(
            "uq_jobs_active_workspace",
            "workspace_id",
            unique=True,
            postgresql_where=text("status IN ('PENDING', 'RUNNING')"),
        ),
    )
    kind: Mapped[JobKind] = mapped_column(Enum(JobKind, native_enum=False, create_constraint=True))
    payload: Mapped[dict] = mapped_column(JSONB)
    idempotency_key: Mapped[str] = mapped_column(String(200))
    status: Mapped[JobStatus] = mapped_column(status_type("job_status"))
    attempts: Mapped[int]
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_token: Mapped[UUID | None]
    run_id: Mapped[UUID | None] = mapped_column(index=True)
    stage: Mapped[str] = mapped_column(String(32))
    progress: Mapped[int]
    error: Mapped[str | None] = mapped_column(String(64))


class SimulatorRun(ScopedRow, Base):
    __tablename__ = "simulator_runs"
    __table_args__ = (
        UniqueConstraint("workspace_id", "idempotency_key"),
        scoped_fk("run_id", "sync_runs"),
        Index("ix_simulator_runs_workspace_baseline", "workspace_id", "baseline_id"),
    )
    scenario: Mapped[Scenario] = mapped_column(
        Enum(Scenario, native_enum=False, create_constraint=True)
    )
    baseline_id: Mapped[UUID]
    idempotency_key: Mapped[str] = mapped_column(String(200))
    status: Mapped[JobStatus] = mapped_column(status_type("simulator_status"))
    as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run_id: Mapped[UUID | None]
    mutation: Mapped[dict] = mapped_column(JSONB)


class AuditEvent(Base):
    __tablename__ = "audit_events"

    id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    actor: Mapped[str] = mapped_column(String(64))
    event_type: Mapped[str] = mapped_column(String(64))
    correlation_id: Mapped[UUID] = mapped_column(index=True)
    resource_id: Mapped[UUID]
    event_metadata: Mapped[dict] = mapped_column("metadata", JSONB)
