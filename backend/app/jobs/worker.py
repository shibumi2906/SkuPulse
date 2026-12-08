import asyncio
import logging
import signal

from app.config import load_settings
from app.db import database
from app.domain.clock import SystemClock
from app.domain.jobs import HEARTBEAT_SECONDS
from app.integrations.dispatcher import Dispatcher
from app.intelligence.worker import IntelligenceWorker
from app.jobs.pipeline import execute_job
from app.jobs.queue import JobRejected, LeaseLost, claim, heartbeat, retry_or_fail, set_progress
from app.jobs.scheduler import SyncScheduler
from app.logging import configure_logging, log_event
from app.workspaces import WORKSPACE_ID

logger = logging.getLogger(__name__)


async def keep_lease(sessions, lease, technical, task):
    while True:
        await asyncio.sleep(HEARTBEAT_SECONDS)
        try:
            async with sessions.begin() as db:
                current = await heartbeat(db, lease, technical.now())
        except Exception as exc:
            log_event(
                logger, "heartbeat_failed", run_id=str(lease.run_id), error_type=type(exc).__name__
            )
            continue
        if not current:
            task.cancel()
            return


async def process_one(sessions, settings, technical, lease):
    async def progress(stage, percent):
        async with sessions.begin() as db:
            await set_progress(db, lease, technical.now(), stage, percent)

    async def run():
        async with asyncio.timeout(settings.job_timeout_seconds), sessions.begin() as db:
            await execute_job(db, lease, settings, technical, progress)

    task = asyncio.create_task(run())
    pulse = asyncio.create_task(keep_lease(sessions, lease, technical, task))
    log_event(logger, "job_started", run_id=str(lease.run_id), attempts=lease.attempts)
    try:
        await task
        log_event(logger, "job_completed", run_id=str(lease.run_id))
    except LeaseLost:
        log_event(logger, "job_lease_lost", run_id=str(lease.run_id))
    except asyncio.CancelledError:
        if asyncio.current_task().cancelling():
            raise
        log_event(logger, "job_lease_lost", run_id=str(lease.run_id))
    except Exception as exc:
        permanent = isinstance(exc, JobRejected)
        error = (
            exc.code
            if permanent
            else ("JOB_TIMEOUT" if isinstance(exc, TimeoutError) else "JOB_FAILED")
        )
        log_event(
            logger,
            "job_failed",
            run_id=str(lease.run_id),
            error=error,
            error_type=type(exc).__name__,
        )
        async with sessions.begin() as db:
            await retry_or_fail(db, lease, technical.now(), error, permanent=permanent)
    finally:
        pulse.cancel()
        await asyncio.gather(pulse, return_exceptions=True)


async def main():
    settings = load_settings()
    configure_logging(settings.log_level)
    engine, sessions = database(settings)
    stop = asyncio.Event()
    technical = SystemClock()
    scheduler = SyncScheduler(sessions, settings, technical, stop)

    def stop_worker(*_):
        stop.set()
        scheduler.wake.set()

    for signum in (signal.SIGINT, signal.SIGTERM):
        signal.signal(signum, stop_worker)
    scheduling = asyncio.create_task(scheduler.run())
    delivery = asyncio.create_task(
        Dispatcher(sessions, settings, WORKSPACE_ID, technical).run(stop)
    )
    intelligence = asyncio.create_task(
        IntelligenceWorker(sessions, settings, WORKSPACE_ID, clock=technical).run(stop)
    )
    log_event(logger, "worker_started")
    try:
        while not stop.is_set():
            try:
                async with sessions.begin() as db:
                    lease = await claim(db, settings, WORKSPACE_ID, technical.now())
                if lease is not None:
                    await process_one(sessions, settings, technical, lease)
                    continue
            except Exception as exc:
                log_event(logger, "worker_iteration_failed", error_type=type(exc).__name__)
            try:
                await asyncio.wait_for(stop.wait(), timeout=0.5)
            except TimeoutError:
                pass
    finally:
        stop_worker()
        await scheduling
        await delivery
        await intelligence
        await engine.dispose()
        log_event(logger, "worker_stopped")


if __name__ == "__main__":
    asyncio.run(main())
