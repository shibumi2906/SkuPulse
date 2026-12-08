import asyncio
import logging
from datetime import UTC, datetime

from apscheduler.events import EVENT_JOB_SUBMITTED
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from app.domain.jobs import JobKind
from app.jobs.queue import QueueConflict, enqueue
from app.logging import log_event
from app.models.foundation import Workspace
from app.workspaces import WORKSPACE_ID

log = logging.getLogger(__name__)


def latest_due(trigger: CronTrigger, start: datetime, now: datetime) -> datetime | None:
    # Find the latest point whose next fire is at or before now in logarithmic time.
    low, high = int(start.timestamp()), int(now.timestamp())
    chosen = None
    while low <= high:
        point = (low + high) // 2
        next_fire = trigger.get_next_fire_time(None, datetime.fromtimestamp(point, UTC))
        if next_fire is not None and start <= next_fire <= now:
            chosen = next_fire.astimezone(UTC)
            low = int(chosen.timestamp()) + 1
        elif next_fire is not None and next_fire < start:
            low = point + 1
        else:
            high = point - 1
    return chosen


class SyncScheduler:
    def __init__(self, sessions, settings, technical, stop):
        self.sessions = sessions
        self.settings = settings
        self.technical = technical
        self.stop = stop
        self.wake = asyncio.Event()
        self.queued: datetime | None = None
        self.zone: str | None = None
        self.scheduler = AsyncIOScheduler(timezone=UTC)
        self.scheduler.add_listener(self.on_scheduled, EVENT_JOB_SUBMITTED)

    async def dispatched(self):
        # The listener supplies the actual CronTrigger instant, including a coalesced fire.
        return None

    def on_scheduled(self, event):
        if event.scheduled_run_times:
            self.queued = max(event.scheduled_run_times).astimezone(UTC)
            self.wake.set()

    async def refresh_schedule(self):
        async with self.sessions() as db:
            workspace = await db.get(Workspace, WORKSPACE_ID)
        if self.zone != workspace.timezone:
            self.zone = workspace.timezone
            trigger = CronTrigger.from_crontab(self.settings.sync_cron, timezone=self.zone)
            now = self.technical.now()
            self.queued = latest_due(trigger, workspace.created_at, now)
            self.scheduler.add_job(
                self.dispatched,
                trigger,
                id="workspace-sync",
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                misfire_grace_time=None,
            )

    async def enqueue_due(self, key: str):
        try:
            async with self.sessions.begin() as db:
                await enqueue(db, WORKSPACE_ID, JobKind.SYNC, key, {}, self.technical.now())
        except QueueConflict:
            return False
        return True

    async def run(self):
        self.scheduler.start()
        initial_demo = self.settings.app_mode == "demo"
        try:
            while not self.stop.is_set():
                self.wake.clear()
                try:
                    await self.refresh_schedule()
                    if self.queued is not None:
                        due = self.queued
                        sent = await self.enqueue_due(f"system:scheduled:{due.isoformat()}")
                        if sent and self.queued == due:
                            self.queued = None
                            initial_demo = False
                    if initial_demo:
                        if await self.enqueue_due("system:initial-demo"):
                            initial_demo = False
                except Exception as exc:
                    log_event(log, "schedule_check_failed", error_type=type(exc).__name__)
                try:
                    await asyncio.wait_for(self.wake.wait(), timeout=2)
                except TimeoutError:
                    pass
        finally:
            self.scheduler.shutdown(wait=False)
