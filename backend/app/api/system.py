import asyncio
from datetime import datetime
from typing import Annotated, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text

from app.api.auth import CurrentSession, require_csrf
from app.api.dependencies import Config, Db
from app.api.errors import ApiError, ErrorEnvelope
from app.api.jira import auto_close
from app.connectors.contracts import Currency
from app.models.foundation import Workspace
from app.repositories.catalog import lock_workspace
from app.workspaces import WORKSPACE_ID, business_clock

router = APIRouter(tags=["System"])


class Health(BaseModel):
    status: Literal["ok"] = "ok"
    mode: Literal["demo", "local"]


class WorkspaceSettings(BaseModel):
    timezone: str
    base_currency: str
    as_of: datetime
    jira_auto_close: bool


class WorkspacePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    timezone: Annotated[str, Field(max_length=64)] | None = None
    base_currency: Currency | None = None
    jira_auto_close: bool | None = None

    @field_validator("timezone")
    @classmethod
    def iana_timezone(cls, value):
        if value is not None:
            try:
                ZoneInfo(value)
            except (ValueError, ZoneInfoNotFoundError) as exc:
                raise ValueError("Use an IANA timezone.") from exc
        return value


@router.get("/health/live")
async def live(settings: Config) -> Health:
    return Health(mode=settings.app_mode)


@router.get("/health/ready", responses={503: {"model": ErrorEnvelope}})
async def ready(request: Request, settings: Config, db: Db) -> Health:
    async with asyncio.timeout(5):
        revisions = set(await db.scalars(text("SELECT version_num FROM alembic_version")))
        workspace = await db.get(Workspace, WORKSPACE_ID)
    if revisions != request.app.state.migration_heads or workspace is None:
        raise ApiError(503, "NOT_READY", "The database is not ready.")
    if settings.app_mode == "demo" and workspace.demo_as_of is None:
        raise ApiError(503, "NOT_READY", "The demo workspace has no simulation time.")
    return Health(mode=settings.app_mode)


@router.get("/settings", responses={401: {"model": ErrorEnvelope}})
async def workspace_settings(
    settings: Config, db: Db, session: CurrentSession
) -> WorkspaceSettings:
    workspace = await db.get(Workspace, session.workspace_id)
    if workspace is None:
        raise ApiError(503, "NOT_READY", "The workspace is not ready.")
    return WorkspaceSettings(
        timezone=workspace.timezone,
        base_currency=workspace.base_currency,
        as_of=business_clock(settings, workspace).now(),
        jira_auto_close=auto_close(settings, workspace),
    )


@router.patch(
    "/settings",
    dependencies=[Depends(require_csrf)],
    responses={401: {"model": ErrorEnvelope}, 403: {"model": ErrorEnvelope}},
)
async def patch_settings(
    body: WorkspacePatch,
    settings: Config,
    db: Db,
    session: CurrentSession,
) -> WorkspaceSettings:
    workspace = await lock_workspace(db, session.workspace_id)
    if body.jira_auto_close and not (settings.app_mode == "demo" or settings.jira_auto_close):
        raise ApiError(
            422, "JIRA_AUTO_CLOSE_DISABLED", "Enable Jira auto-close in server settings first."
        )
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(workspace, key, value)
    value = WorkspaceSettings(
        timezone=workspace.timezone,
        base_currency=workspace.base_currency,
        as_of=business_clock(settings, workspace).now(),
        jira_auto_close=auto_close(settings, workspace),
    )
    await db.commit()
    return value
