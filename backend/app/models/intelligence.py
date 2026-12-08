from datetime import date, datetime
from uuid import UUID

from sqlalchemy import CheckConstraint, DateTime, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.catalog import ScopedRow, scoped_fk
from app.models.foundation import Base


class AiDigest(ScopedRow, Base):
    __tablename__ = "ai_digests"
    __table_args__ = (
        scoped_fk("run_id", "sync_runs"),
        UniqueConstraint("run_id"),
        CheckConstraint("provider_calls >= 0"),
        Index("ix_ai_digests_workspace_created", "workspace_id", "created_at"),
    )

    run_id: Mapped[UUID]
    business_date: Mapped[date]
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    provider: Mapped[str] = mapped_column(String(16))
    output: Mapped[dict] = mapped_column(JSONB)
    quality: Mapped[dict] = mapped_column(JSONB)
    provider_calls: Mapped[int]
    call_budget: Mapped[int]


class AiAnalysis(ScopedRow, Base):
    __tablename__ = "ai_analyses"
    __table_args__ = (
        scoped_fk("incident_id", "incidents"),
        scoped_fk("run_id", "sync_runs"),
        UniqueConstraint("incident_id", "evidence_hash", "prompt_version"),
        CheckConstraint("status IN ('PENDING', 'READY', 'FALLBACK', 'FAILED')"),
        CheckConstraint("attempts BETWEEN 0 AND 2"),
        Index("ix_ai_analyses_queue", "workspace_id", "status", "created_at"),
    )

    incident_id: Mapped[UUID]
    run_id: Mapped[UUID]
    evidence_hash: Mapped[str] = mapped_column(String(64))
    prompt_version: Mapped[str] = mapped_column(String(32))
    requested_provider: Mapped[str] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(16))
    model: Mapped[str | None] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(String(16))
    evidence: Mapped[dict] = mapped_column(JSONB)
    output: Mapped[dict | None] = mapped_column(JSONB)
    attempts: Mapped[int]
    lease_token: Mapped[UUID | None]
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error: Mapped[str | None] = mapped_column(String(64))
