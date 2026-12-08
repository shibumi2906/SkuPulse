from datetime import date, datetime

from fastapi import APIRouter
from pydantic import BaseModel
from sqlalchemy import func, select

from app.api.auth import CurrentSession
from app.api.dependencies import Config, Db
from app.api.errors import ErrorEnvelope
from app.intelligence.contracts import AnalysisOutput, AnalysisStatus, DigestEntry, ProviderName
from app.intelligence.providers import effective_provider
from app.models.intelligence import AiAnalysis, AiDigest

router = APIRouter(tags=["AI intelligence"], responses={401: {"model": ErrorEnvelope}})


class AnalysisView(BaseModel):
    status: AnalysisStatus
    provider: ProviderName
    requested_provider: ProviderName
    model: str | None
    prompt_version: str
    evidence_hash: str
    current_evidence: bool
    completed_at: datetime | None
    error: str | None
    output: AnalysisOutput | None


class DigestCoverage(BaseModel):
    listings: int
    unknown: int
    coverage_percent: int | None


class DigestView(BaseModel):
    business_date: date
    as_of: datetime
    provider: ProviderName
    quality: DigestCoverage
    entries: list[DigestEntry]
    message: str | None


class AiHealth(BaseModel):
    provider: ProviderName
    model: str | None
    pending: int
    fallbacks: int
    failed: int
    last_error: str | None


async def analysis_view(db, incident):
    row = await db.scalar(
        select(AiAnalysis)
        .where(
            AiAnalysis.workspace_id == incident.workspace_id,
            AiAnalysis.incident_id == incident.id,
        )
        .order_by(
            (AiAnalysis.evidence_hash == incident.evidence_hash).desc(),
            AiAnalysis.created_at.desc(),
            AiAnalysis.id.desc(),
        )
        .limit(1)
    )
    if row is None:
        return None
    return AnalysisView(
        status=row.status,
        provider=row.provider,
        requested_provider=row.requested_provider,
        model=row.model,
        prompt_version=row.prompt_version,
        evidence_hash=row.evidence_hash,
        current_evidence=row.evidence_hash == incident.evidence_hash,
        completed_at=row.completed_at,
        error=row.error,
        output=row.output,
    )


@router.get("/dashboard/digest/latest")
async def latest_digest(db: Db, session: CurrentSession) -> DigestView | None:
    row = await db.scalar(
        select(AiDigest)
        .where(AiDigest.workspace_id == session.workspace_id)
        .order_by(AiDigest.created_at.desc(), AiDigest.id.desc())
        .limit(1)
    )
    if row is None:
        return None
    return DigestView(
        business_date=row.business_date,
        as_of=row.as_of,
        provider=row.provider,
        quality=row.quality,
        **row.output,
    )


@router.get("/integrations/ai")
async def ai_health(db: Db, session: CurrentSession, settings: Config) -> AiHealth:
    provider = effective_provider(settings)
    scope = session.workspace_id
    counts = dict(
        (
            await db.execute(
                select(AiAnalysis.status, func.count())
                .where(AiAnalysis.workspace_id == scope)
                .group_by(AiAnalysis.status)
            )
        ).all()
    )
    error = await db.scalar(
        select(AiAnalysis.error)
        .where(
            AiAnalysis.workspace_id == scope,
            AiAnalysis.completed_at.is_not(None),
        )
        .order_by(AiAnalysis.completed_at.desc(), AiAnalysis.id.desc())
        .limit(1)
    )
    return AiHealth(
        provider=provider,
        model="deterministic-v1" if provider == "mock" else settings.llm_model,
        pending=counts.get("PENDING", 0),
        fallbacks=counts.get("FALLBACK", 0),
        failed=counts.get("FAILED", 0),
        last_error=error,
    )
