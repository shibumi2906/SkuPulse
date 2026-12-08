import hashlib
import hmac
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import case, func, select, update
from sqlalchemy.dialects.postgresql import insert

from app.api.auth import CurrentSession, require_csrf
from app.api.dependencies import Config, Db
from app.api.errors import ApiError, ErrorEnvelope
from app.domain.clock import SystemClock
from app.domain.incidents import DeliveryState, canonical_hash
from app.integrations.dispatcher import correlation, event_query, issue_status, links_query
from app.integrations.jira_cloud import ISSUE_KEY
from app.integrations.tickets import done_status, jira_mode, writes_enabled
from app.models.foundation import Workspace
from app.models.incidents import Incident, OutboxEvent
from app.models.jira import JiraLink, WebhookReceipt
from app.repositories.catalog import lock_workspace
from app.workspaces import WORKSPACE_ID

router = APIRouter(tags=["Jira"])
errors = {code: {"model": ErrorEnvelope} for code in (401, 403, 404, 409)}


class JiraHealth(BaseModel):
    mode: Literal["disabled", "dry_run", "live"]
    writes_enabled: bool
    auto_close: bool
    pending: int
    errors: int
    unknown_remote: int
    last_error: str | None


class JiraView(BaseModel):
    mode: Literal["disabled", "dry_run", "live"]
    state: DeliveryState
    issue_key: str | None
    issue_url: str | None
    status: str | None
    last_error: str | None
    mismatch: bool
    can_retry: bool
    can_link: bool
    correlation_label: str | None = None


class RetryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1, strict=True)


class LinkInput(RetryInput):
    issue_key: str = Field(pattern=ISSUE_KEY.pattern, max_length=64)


class DeliveryAccepted(BaseModel):
    status: Literal["QUEUED", "DUPLICATE"] = "QUEUED"


class WebhookProject(BaseModel):
    key: str = Field(max_length=30)


class WebhookFields(BaseModel):
    project: WebhookProject


class WebhookIssue(BaseModel):
    key: str = Field(max_length=64, pattern=ISSUE_KEY.pattern)
    fields: WebhookFields


class JiraWebhook(BaseModel):
    issue: WebhookIssue


def auto_close(settings, workspace):
    return jira_mode(settings) != "disabled" and (
        settings.app_mode == "demo"
        or settings.jira_auto_close
        and workspace.jira_auto_close is not False
    )


async def jira_view(db, incident, settings):
    mode = jira_mode(settings)
    link = await db.scalar(
        links_query(incident.workspace_id).where(JiraLink.incident_id == incident.id)
    )
    outbox = await db.scalar(
        event_query(incident.workspace_id, incident.id)
        .where(OutboxEvent.status.in_(("ERROR", "UNKNOWN_REMOTE", "PENDING", "RUNNING")))
        .order_by(
            case(
                (OutboxEvent.status == "UNKNOWN_REMOTE", 0),
                (OutboxEvent.status == "ERROR", 1),
                else_=2,
            ),
            OutboxEvent.created_at,
            OutboxEvent.id,
        )
        .limit(1)
    )
    if link and link.mode != mode:
        return JiraView(
            mode=mode,
            state=DeliveryState.ERROR,
            issue_key=None,
            issue_url=None,
            status=None,
            last_error="JIRA_MODE_CHANGED",
            mismatch=False,
            can_retry=False,
            can_link=False,
        )
    delivery = incident.delivery_state
    if outbox and outbox.status == "UNKNOWN_REMOTE":
        delivery = DeliveryState.UNKNOWN_REMOTE
    if mode != "disabled" and delivery == DeliveryState.NOT_CONFIGURED and outbox:
        if writes_enabled(settings) or outbox.action == "LINK":
            delivery = DeliveryState.PENDING
    mapped = issue_status(settings, link)
    return JiraView(
        mode=mode,
        state=delivery,
        issue_key=link.issue_key if link else None,
        issue_url=link.issue_url if link else None,
        status=link.external_status_name if link else None,
        last_error=(outbox.last_error if outbox and outbox.status != "RUNNING" else None)
        or (link.last_error if link else None),
        mismatch=bool(
            link
            and (
                (link.external_status_id == done_status(settings))
                != (incident.business_state == "RESOLVED")
                or mapped is not None
                and mapped != incident.workflow_state
                and mapped == "DONE"
            )
        ),
        can_retry=mode != "disabled"
        and bool(
            outbox
            and outbox.status in ("ERROR", "UNKNOWN_REMOTE")
            or link
            and link.last_error
            and link.last_error.startswith("JIRA_POLL_")
        ),
        can_link=mode != "disabled" and link is None,
        correlation_label=correlation(incident.workspace_id, incident.id)
        if link is None and mode != "disabled"
        else None,
    )


@router.get("/integrations/jira", responses={401: {"model": ErrorEnvelope}})
async def jira_health(db: Db, session: CurrentSession, settings: Config) -> JiraHealth:
    scope = session.workspace_id
    workspace = await db.get(Workspace, scope)
    count_rows = await db.execute(
        select(OutboxEvent.status, func.count())
        .where(OutboxEvent.workspace_id == scope)
        .group_by(OutboxEvent.status)
    )
    counts = dict(count_rows.all())
    link_errors = await db.scalar(
        select(func.count())
        .select_from(JiraLink)
        .where(JiraLink.workspace_id == scope, JiraLink.last_error.startswith("JIRA_POLL_"))
    )
    error = await db.scalar(
        select(OutboxEvent.last_error)
        .where(
            OutboxEvent.workspace_id == scope,
            OutboxEvent.status.in_(("ERROR", "UNKNOWN_REMOTE")),
            OutboxEvent.last_error.is_not(None),
        )
        .order_by(OutboxEvent.updated_at.desc())
        .limit(1)
    )
    if not error and link_errors:
        error = await db.scalar(
            select(JiraLink.last_error)
            .where(JiraLink.workspace_id == scope, JiraLink.last_error.startswith("JIRA_POLL_"))
            .order_by(JiraLink.last_synced_at.desc())
            .limit(1)
        )
    return JiraHealth(
        mode=jira_mode(settings),
        writes_enabled=writes_enabled(settings),
        auto_close=auto_close(settings, workspace),
        pending=counts.get("PENDING", 0) + counts.get("RUNNING", 0),
        errors=counts.get("ERROR", 0) + link_errors,
        unknown_remote=counts.get("UNKNOWN_REMOTE", 0),
        last_error=error,
    )


async def versioned_incident(db, scope, incident_id, expected, settings):
    if jira_mode(settings) == "disabled":
        raise ApiError(422, "JIRA_DISABLED", "Jira integration is disabled.")
    await lock_workspace(db, scope)
    incident = await db.scalar(
        select(Incident).where(Incident.workspace_id == scope, Incident.id == incident_id)
    )
    if incident is None:
        raise ApiError(404, "INCIDENT_NOT_FOUND", "The incident was not found.")
    if incident.version != expected:
        raise ApiError(409, "VERSION_CONFLICT", "The incident changed. Reload its current version.")
    return incident


@router.post(
    "/incidents/{incident_id}/jira/retry",
    status_code=202,
    responses=errors,
    dependencies=[Depends(require_csrf)],
)
async def retry_jira(
    incident_id: UUID, body: RetryInput, db: Db, session: CurrentSession, settings: Config
) -> DeliveryAccepted:
    scope = session.workspace_id
    incident = await versioned_incident(db, scope, incident_id, body.expected_version, settings)
    event = await db.scalar(
        event_query(scope, incident.id)
        .where(OutboxEvent.status.in_(("UNKNOWN_REMOTE", "ERROR")))
        .order_by(
            (OutboxEvent.status == "UNKNOWN_REMOTE").desc(), OutboxEvent.created_at, OutboxEvent.id
        )
        .limit(1)
        .with_for_update()
    )
    now = SystemClock().now()
    if event is not None:
        event.available_at = now
        if event.status == "UNKNOWN_REMOTE":
            event.reconcile_attempts = 0
        else:
            event.attempts = 0
            event.status, event.last_error = "PENDING", None
            incident.delivery_state = DeliveryState.PENDING
    else:
        link = await db.scalar(links_query(scope).where(JiraLink.incident_id == incident.id))
        if link is None or not (link.last_error or "").startswith("JIRA_POLL_"):
            raise ApiError(
                409, "JIRA_RETRY_UNAVAILABLE", "There is no failed Jira operation to retry."
            )
        link.next_poll_at = now
    incident.version += 1
    await db.commit()
    return DeliveryAccepted()


@router.post(
    "/incidents/{incident_id}/jira/link",
    status_code=202,
    responses=errors,
    dependencies=[Depends(require_csrf)],
)
async def link_jira(
    incident_id: UUID, body: LinkInput, db: Db, session: CurrentSession, settings: Config
) -> DeliveryAccepted:
    scope = session.workspace_id
    incident = await versioned_incident(db, scope, incident_id, body.expected_version, settings)
    project = "DEMO" if jira_mode(settings) == "dry_run" else settings.jira_project_key
    if body.issue_key.rsplit("-", 1)[0] != project:
        raise ApiError(
            422, "JIRA_PROJECT_MISMATCH", "Enter an issue key from the configured Jira project."
        )
    link = await db.scalar(links_query(scope).where(JiraLink.incident_id == incident.id))
    queued = await db.scalar(
        event_query(scope, incident.id)
        .where(OutboxEvent.action == "LINK", OutboxEvent.status.in_(("PENDING", "RUNNING")))
        .limit(1)
    )
    if link is not None or queued:
        raise ApiError(409, "JIRA_ALREADY_LINKED", "A Jira link or link request already exists.")
    db.add(
        OutboxEvent(
            id=uuid4(),
            workspace_id=scope,
            incident_id=incident.id,
            event_key=canonical_hash([incident.id, "LINK", body.issue_key, incident.version]),
            action="LINK",
            payload={"issue_key": body.issue_key},
            status="PENDING",
            attempts=0,
            available_at=SystemClock().now(),
        )
    )
    incident.delivery_state = DeliveryState.PENDING
    incident.version += 1
    await db.commit()
    return DeliveryAccepted()


@router.post(
    "/webhooks/jira", status_code=202, responses={200: {"model": DeliveryAccepted}, **errors}
)
async def webhook(request: Request, db: Db, settings: Config) -> DeliveryAccepted:
    if jira_mode(settings) != "live" or not settings.jira_webhook_secret:
        raise ApiError(401, "JIRA_WEBHOOK_DISABLED", "Jira webhook delivery is unavailable.")
    signature = request.headers.get("x-hub-signature", "")
    if not signature.startswith("sha256=") or len(signature) != 71 or not signature.isascii():
        raise ApiError(401, "JIRA_SIGNATURE_INVALID", "Jira webhook signature is invalid.")
    body = bytearray()
    async for piece in request.stream():
        if len(body) + len(piece) > 262144:
            raise ApiError(413, "PAYLOAD_TOO_LARGE", "Jira webhook payload is too large.")
        body.extend(piece)
    expected = hmac.new(
        settings.jira_webhook_secret.get_secret_value().encode(), body, hashlib.sha256
    )
    if not hmac.compare_digest(signature, "sha256=" + expected.hexdigest()):
        raise ApiError(401, "JIRA_SIGNATURE_INVALID", "Jira webhook signature is invalid.")
    try:
        event = JiraWebhook.model_validate_json(body)
    except ValidationError:
        raise ApiError(422, "JIRA_EVENT_INVALID", "Jira webhook payload is invalid.") from None
    if (
        event.issue.fields.project.key != settings.jira_project_key
        or event.issue.key.rsplit("-", 1)[0] != settings.jira_project_key
    ):
        raise ApiError(404, "JIRA_LINK_NOT_FOUND", "The Jira issue is not linked.")
    link = await db.scalar(
        links_query(WORKSPACE_ID).where(
            JiraLink.issue_key == event.issue.key, JiraLink.mode == "live"
        )
    )
    if link is None:
        raise ApiError(404, "JIRA_LINK_NOT_FOUND", "The Jira issue is not linked.")
    digest = hashlib.sha256(body).hexdigest()
    identifier = request.headers.get("x-atlassian-webhook-identifier")
    now = SystemClock().now()
    statement = (
        insert(WebhookReceipt)
        .values(
            id=uuid4(),
            workspace_id=WORKSPACE_ID,
            incident_id=link.incident_id,
            provider="jira",
            delivery_id=hashlib.sha256(identifier.encode()).hexdigest() if identifier else digest,
            payload_hash=digest,
            received_at=now,
        )
        .on_conflict_do_nothing(index_elements=["workspace_id", "provider", "delivery_id"])
    )
    created = await db.scalar(statement.returning(WebhookReceipt.id))
    if not created:
        return JSONResponse({"status": "DUPLICATE"}, status_code=200)
    await db.execute(
        update(JiraLink)
        .where(JiraLink.workspace_id == WORKSPACE_ID, JiraLink.id == link.id)
        .values(next_poll_at=func.least(JiraLink.next_poll_at, now))
    )
    await db.commit()
    return DeliveryAccepted()
