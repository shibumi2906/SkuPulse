from dataclasses import dataclass
from datetime import datetime, timedelta
from random import uniform
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, select, update

from app.config import Settings
from app.domain.jobs import ACTIVE, LEASE_SECONDS, MAX_ATTEMPTS, JobKind, JobStatus, Scenario
from app.models.foundation import Workspace
from app.models.inventory import Job, SimulatorRun, SyncRun
from app.repositories.catalog import lock_workspace, record_id
from app.workspaces import business_clock


class QueueConflict(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class LeaseLost(Exception):
    pass


class JobRejected(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Lease:
    job_id: UUID
    workspace_id: UUID
    token: UUID
    run_id: UUID
    kind: JobKind
    payload: dict
    attempts: int


async def current_baseline(db, workspace_id: UUID) -> UUID:
    reset_id = await db.scalar(
        select(SimulatorRun.id)
        .where(
            SimulatorRun.workspace_id == workspace_id,
            SimulatorRun.scenario == Scenario.RESET,
            SimulatorRun.status == JobStatus.SUCCEEDED,
        )
        .order_by(SimulatorRun.created_at.desc(), SimulatorRun.id.desc())
        .limit(1)
    )
    return reset_id or record_id(workspace_id, "simulator_baseline", "initial")


async def applied_scenario(db, workspace_id, baseline_id, scenario):
    return await db.scalar(
        select(SimulatorRun).where(
            SimulatorRun.workspace_id == workspace_id,
            SimulatorRun.baseline_id == baseline_id,
            SimulatorRun.scenario == scenario,
            SimulatorRun.status == JobStatus.SUCCEEDED,
        )
    )


async def matching_job(db, workspace_id, kind, key, payload):
    same_key = Job.idempotency_key == key
    existing = await db.scalar(
        select(Job)
        .where(Job.workspace_id == workspace_id, or_(same_key, Job.status.in_(ACTIVE)))
        .order_by(same_key.desc())
        .limit(1)
    )
    if existing is None:
        return None
    if existing.idempotency_key != key:
        raise QueueConflict("SYNC_ACTIVE", "A workspace job is already running or queued.")
    if existing.kind != kind or existing.payload != payload:
        raise QueueConflict(
            "IDEMPOTENCY_CONFLICT", "The key was already used for a different request."
        )
    return existing


async def enqueue(db, workspace_id: UUID, kind: JobKind, key: str, payload: dict, now: datetime):
    existing = await matching_job(db, workspace_id, kind, key, payload)
    if existing is not None:
        return existing
    await lock_workspace(db, workspace_id)
    existing = await matching_job(db, workspace_id, kind, key, payload)
    if existing is not None:
        return existing
    if kind == JobKind.SIMULATOR:
        scenario = Scenario(payload["scenario"])
        baseline = await current_baseline(db, workspace_id)
        if scenario != Scenario.RESET and await applied_scenario(
            db, workspace_id, baseline, scenario
        ):
            raise QueueConflict(
                "SCENARIO_ALREADY_APPLIED", "Reset before applying this scenario again."
            )
        if scenario == Scenario.RESTOCK and not await applied_scenario(
            db,
            workspace_id,
            baseline,
            Scenario.FLASH_SALE,
        ):
            raise QueueConflict("FLASH_SALE_REQUIRED", "Apply FLASH_SALE before RESTOCK.")
        db.add(
            SimulatorRun(
                id=uuid4(),
                workspace_id=workspace_id,
                scenario=scenario,
                baseline_id=baseline,
                idempotency_key=key,
                status=JobStatus.PENDING,
                mutation={},
            )
        )
    job = Job(
        id=uuid4(),
        workspace_id=workspace_id,
        kind=kind,
        idempotency_key=key,
        payload=payload,
        status=JobStatus.PENDING,
        attempts=0,
        available_at=now,
        progress=0,
        stage="QUEUED",
    )
    db.add(job)
    await db.flush()
    return job


async def scenario_for_job(db, workspace_id, key):
    return await db.scalar(
        select(SimulatorRun).where(
            SimulatorRun.workspace_id == workspace_id,
            SimulatorRun.idempotency_key == key,
        )
    )


def run_instant(settings: Settings, workspace: Workspace, job: Job) -> datetime:
    current = business_clock(settings, workspace).now()
    if job.kind == JobKind.SYNC or settings.app_mode != "demo":
        return current
    if job.payload["scenario"] == Scenario.RESET:
        return settings.demo_as_of
    return current + timedelta(minutes=1)


async def claim(db, settings: Settings, workspace_id: UUID, now: datetime) -> Lease | None:
    ready = and_(Job.status == JobStatus.PENDING, Job.available_at <= now)
    expired = and_(Job.status == JobStatus.RUNNING, Job.lease_until <= now)
    job = await db.scalar(
        select(Job)
        .where(
            Job.workspace_id == workspace_id,
            or_(ready, expired),
        )
        .order_by(Job.available_at, Job.created_at, Job.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if job is None:
        return None
    scenario = (
        await scenario_for_job(db, workspace_id, job.idempotency_key)
        if job.kind == JobKind.SIMULATOR
        else None
    )
    if job.attempts >= MAX_ATTEMPTS:
        await mark_failed(db, job, scenario, now, "LEASE_EXHAUSTED")
        return None
    if job.run_id is None:
        workspace = await db.get(Workspace, workspace_id)
        run = SyncRun(
            id=uuid4(),
            workspace_id=workspace_id,
            mode=settings.app_mode,
            as_of=run_instant(settings, workspace, job),
            status=JobStatus.RUNNING,
            source_summary={},
            rule_version=0,
            started_at=now,
        )
        db.add(run)
        await db.flush()
        job.run_id = run.id
        if scenario is not None:
            scenario.run_id = run.id
            scenario.as_of = run.as_of
    job.attempts += 1
    job.status = JobStatus.RUNNING
    job.stage, job.progress = "LOADING", 10
    job.error = None
    job.lease_token = uuid4()
    job.lease_until = now + timedelta(seconds=LEASE_SECONDS)
    if scenario is not None:
        scenario.status = JobStatus.RUNNING
    return Lease(
        job.id, workspace_id, job.lease_token, job.run_id, job.kind, job.payload, job.attempts
    )


def owns(lease: Lease, now: datetime):
    return and_(
        Job.id == lease.job_id,
        Job.workspace_id == lease.workspace_id,
        Job.status == JobStatus.RUNNING,
        Job.lease_token == lease.token,
        Job.lease_until > now,
    )


async def heartbeat(db, lease: Lease, now: datetime) -> bool:
    statement = (
        update(Job)
        .where(owns(lease, now))
        .values(
            lease_until=now + timedelta(seconds=LEASE_SECONDS),
        )
        .returning(Job.id)
    )
    return await db.scalar(statement) is not None


async def set_progress(db, lease: Lease, now: datetime, stage: str, progress: int) -> None:
    changed = await db.scalar(
        update(Job)
        .where(owns(lease, now))
        .values(
            stage=stage,
            progress=progress,
        )
        .returning(Job.id)
    )
    if changed is None:
        raise LeaseLost


async def finish(db, lease: Lease, now: datetime, status: JobStatus, summary: dict, version: int):
    updated = await db.scalar(
        update(Job)
        .where(owns(lease, now))
        .values(
            status=status,
            stage="COMPLETE",
            progress=100,
            lease_until=None,
            lease_token=None,
        )
        .returning(Job.id)
    )
    if updated is None:
        raise LeaseLost
    await db.execute(
        update(SyncRun)
        .where(
            SyncRun.workspace_id == lease.workspace_id,
            SyncRun.id == lease.run_id,
        )
        .values(status=status, source_summary=summary, rule_version=version, finished_at=now)
    )


async def mark_failed(db, job, scenario, now, error):
    job.status = JobStatus.FAILED
    job.stage = "FAILED"
    job.error = error
    job.lease_until = job.lease_token = None
    if job.run_id is not None:
        await db.execute(
            update(SyncRun)
            .where(
                SyncRun.workspace_id == job.workspace_id,
                SyncRun.id == job.run_id,
            )
            .values(status=JobStatus.FAILED, error_code=error, finished_at=now)
        )
    if scenario is not None:
        scenario.status = JobStatus.FAILED


async def retry_or_fail(db, lease: Lease, now: datetime, error: str, *, permanent: bool):
    job = await db.scalar(select(Job).where(owns(lease, now)).with_for_update())
    if job is None:
        return
    scenario = (
        await scenario_for_job(db, job.workspace_id, job.idempotency_key)
        if job.kind == JobKind.SIMULATOR
        else None
    )
    if permanent or job.attempts >= MAX_ATTEMPTS:
        await mark_failed(db, job, scenario, now, error)
        return
    delay = (2, 10)[job.attempts - 1]
    job.status, job.stage = JobStatus.PENDING, "RETRY"
    job.available_at = now + timedelta(seconds=delay + uniform(0, delay / 4))
    job.lease_until = job.lease_token = None
    job.error = error
    if scenario is not None:
        scenario.status = JobStatus.PENDING
