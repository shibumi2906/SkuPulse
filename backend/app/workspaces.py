from uuid import UUID

from sqlalchemy.dialects.postgresql import insert

from app.config import Settings
from app.db import database
from app.domain.clock import Clock, SimulationClock, SystemClock
from app.models.foundation import Workspace

# Fixed installation scope. Client-provided workspace identifiers are never trusted.
WORKSPACE_ID = UUID("2a5ca498-514b-4674-a05b-1a11ab8a78f4")


async def seed_workspace(settings: Settings) -> None:
    engine, sessions = database(settings)
    try:
        async with sessions.begin() as db:
            await db.execute(
                insert(Workspace)
                .values(
                    id=WORKSPACE_ID,
                    name="SkuPulse",
                    base_currency=settings.base_currency,
                    timezone=settings.app_timezone,
                    demo_as_of=settings.demo_as_of if settings.app_mode == "demo" else None,
                )
                .on_conflict_do_nothing(index_elements=[Workspace.id])
            )
    finally:
        await engine.dispose()


def business_clock(settings: Settings, workspace: Workspace) -> Clock:
    if settings.app_mode == "local":
        return SystemClock()
    if workspace.demo_as_of is None:
        raise RuntimeError("The demo workspace has no simulation time")
    return SimulationClock(workspace.demo_as_of)
