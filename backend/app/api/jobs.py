from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.api.auth import CurrentSession, require_csrf
from app.api.dependencies import Config, Db
from app.api.errors import ApiError, ErrorEnvelope
from app.domain.clock import SystemClock
from app.domain.jobs import JobKind, JobStatus, Scenario
from app.jobs.queue import QueueConflict, enqueue
from app.models.catalog import ChannelAccount
from app.models.inventory import Job, SyncRun

router = APIRouter(tags=["Sync and simulation"], responses={401: {"model": ErrorEnvelope}})
WRITE_ERRORS = {status: {"model": ErrorEnvelope} for status in (403, 404, 409)}
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=128)]


class JobAccepted(BaseModel):
    job_id: UUID


class JobView(BaseModel):
    status: JobStatus
    stage: str
    progress: int
    error: str | None
    run_id: UUID | None
    as_queued_at: datetime
    jira_pending: int = 0
    ai_pending: int = 0


class SyncInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_ids: list[UUID] = Field(default_factory=list)


class TriggerInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: str = Field(examples=["FLASH_SALE", "RESTOCK", "AD_BURN", "FEE_AND_OFFER"])


class ResetInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirm: Literal[True]


async def submit(db, workspace_id, kind, key, payload):
    if key.startswith("system:") or not key.strip():
        raise ApiError(
            422, "INVALID_IDEMPOTENCY_KEY", "Use a non-empty request key without a reserved prefix."
        )
    try:
        job = await enqueue(db, workspace_id, kind, key, payload, SystemClock().now())
    except QueueConflict as exc:
        raise ApiError(409, exc.code, str(exc)) from None
    await db.commit()
    return JobAccepted(job_id=job.id)


@router.post(
    "/sync/run", status_code=202, dependencies=[Depends(require_csrf)], responses=WRITE_ERRORS
)
async def run_sync(
    db: Db,
    session: CurrentSession,
    key: IdempotencyKey,
    body: SyncInput | None = None,
) -> JobAccepted:
    requested = set(body.account_ids) if body else set()
    if requested:
        enabled = set(
            await db.scalars(
                select(ChannelAccount.id).where(
                    ChannelAccount.workspace_id == session.workspace_id,
                    ChannelAccount.id.in_(requested),
                    ChannelAccount.enabled.is_(True),
                )
            )
        )
        if enabled != requested:
            raise ApiError(
                404, "ACCOUNT_NOT_FOUND", "A selected account is unavailable in this workspace."
            )
    payload = {"account_ids": sorted(map(str, requested))} if requested else {}
    return await submit(db, session.workspace_id, JobKind.SYNC, key, payload)


def require_demo(settings):
    if settings.app_mode != "demo":
        raise ApiError(403, "SIMULATOR_FORBIDDEN", "Simulation is available in demo mode.")


@router.post(
    "/simulator/trigger",
    status_code=202,
    dependencies=[Depends(require_csrf)],
    responses=WRITE_ERRORS,
)
async def trigger(
    body: TriggerInput,
    db: Db,
    session: CurrentSession,
    settings: Config,
    key: IdempotencyKey,
) -> JobAccepted:
    require_demo(settings)
    if body.scenario not in (
        Scenario.FLASH_SALE,
        Scenario.RESTOCK,
        Scenario.AD_BURN,
        Scenario.FEE_AND_OFFER,
    ):
        raise ApiError(
            422, "NOT_AVAILABLE_IN_RELEASE", "This simulation scenario is not available."
        )
    return await submit(
        db, session.workspace_id, JobKind.SIMULATOR, key, {"scenario": body.scenario}
    )


@router.post(
    "/simulator/reset",
    status_code=202,
    dependencies=[Depends(require_csrf)],
    responses=WRITE_ERRORS,
)
async def reset(
    body: ResetInput,
    db: Db,
    session: CurrentSession,
    settings: Config,
    key: IdempotencyKey,
) -> JobAccepted:
    require_demo(settings)
    return await submit(
        db, session.workspace_id, JobKind.SIMULATOR, key, {"scenario": Scenario.RESET.value}
    )


@router.get("/jobs/{job_id}", responses={404: {"model": ErrorEnvelope}})
async def job_status(job_id: UUID, db: Db, session: CurrentSession) -> JobView:
    values = (
        await db.execute(
            select(Job, SyncRun.source_summary)
            .outerjoin(
                SyncRun, (SyncRun.id == Job.run_id) & (SyncRun.workspace_id == Job.workspace_id)
            )
            .where(Job.workspace_id == session.workspace_id, Job.id == job_id)
        )
    ).one_or_none()
    if values is None:
        raise ApiError(404, "JOB_NOT_FOUND", "The workspace job was not found.")
    job, summary = values
    return JobView(
        status=job.status,
        stage=job.stage,
        progress=job.progress,
        error=job.error,
        run_id=job.run_id,
        as_queued_at=job.created_at,
        jira_pending=(summary or {}).get("jira_pending", 0),
        ai_pending=(summary or {}).get("ai_pending", 0),
    )
