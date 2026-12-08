from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field
from sqlalchemy import and_, select

from app.api.auth import CurrentSession, require_csrf
from app.api.catalog import AccountRef
from app.api.dependencies import Config, Db
from app.api.errors import ApiError, ErrorEnvelope
from app.api.intelligence import AnalysisView, analysis_view
from app.api.jira import JiraView, jira_view
from app.domain.clock import SystemClock
from app.domain.data import Page, PageLimit, PageOffset
from app.domain.incidents import (
    BusinessState,
    DeliveryState,
    IncidentAction,
    Severity,
    WorkflowState,
)
from app.domain.inventory import RuleType
from app.incidents.service import InvalidAction, apply_action, reconcile_charge
from app.models.catalog import ChannelAccount, Listing, Product
from app.models.foundation import Workspace
from app.models.incidents import Incident, IncidentEvent
from app.repositories.catalog import lock_workspace, paginate, scoped_account
from app.repositories.incidents import incident_priority
from app.workspaces import business_clock

router = APIRouter(tags=["Incidents"], responses={401: {"model": ErrorEnvelope}})
NOT_FOUND = {404: {"model": ErrorEnvelope}}


class IncidentSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    account: AccountRef
    listing_id: UUID | None
    sku: str | None
    rule_type: RuleType
    episode_no: int
    version: int
    business_state: BusinessState
    workflow_state: WorkflowState
    delivery_state: DeliveryState
    severity: Severity
    first_seen_at: datetime
    last_seen_at: datetime
    resolved_at: datetime | None
    suppress_until: datetime | None
    quality_warning: bool
    impact_kind: str | None
    impact_period: Literal["DAILY", "ONE_TIME", "NONE"]
    impact_amount: Decimal | None
    currency: str | None


class IncidentDetail(IncidentSummary):
    evidence: dict
    jira: JiraView | None = None
    ai: AnalysisView | None = None


class EventView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    type: str
    actor: str
    run_id: UUID | None
    occurred_at: datetime
    old_state: dict | None
    new_state: dict
    evidence: dict


class ActionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: IncidentAction
    expected_version: int = Field(ge=1, strict=True)
    reason: str | None = Field(default=None, max_length=1000)
    until: AwareDatetime | None = None
    evidence_reference: str | None = Field(
        default=None, max_length=120, pattern=r"^[A-Za-z0-9_.:-]+$"
    )


def incidents_query(workspace_id):
    return (
        select(Incident, ChannelAccount, Product.sku)
        .join(
            ChannelAccount,
            and_(
                ChannelAccount.workspace_id == workspace_id,
                ChannelAccount.id == Incident.account_id,
            ),
        )
        .outerjoin(
            Listing,
            and_(Listing.workspace_id == workspace_id, Listing.id == Incident.listing_id),
        )
        .outerjoin(
            Product,
            and_(Product.workspace_id == workspace_id, Product.id == Listing.product_id),
        )
        .where(Incident.workspace_id == workspace_id)
    )


def incident_view(values, view_type, **extra):
    row, account, sku = values
    extra["impact_period"] = (
        "ONE_TIME"
        if row.impact_kind in ("ACTUAL_CHARGE_VARIANCE", "CONFIRMED_CHARGE")
        else "DAILY"
        if row.impact_kind
        else "NONE"
    )
    fields = {
        name: getattr(row, name)
        for name in view_type.model_fields
        if name not in {"account", "sku", *extra}
    }
    return view_type(
        **fields,
        account=AccountRef(id=account.id, name=account.name, channel=account.channel),
        sku=sku,
        **extra,
    )


async def find_incident(db, workspace_id, incident_id):
    result = await db.execute(incidents_query(workspace_id).where(Incident.id == incident_id))
    values = result.one_or_none()
    if values is None:
        raise ApiError(404, "INCIDENT_NOT_FOUND", "The incident was not found.")
    return values


@router.get("/incidents", responses=NOT_FOUND)
async def incidents(
    db: Db,
    session: CurrentSession,
    business_state: BusinessState | None = None,
    workflow_state: WorkflowState | None = None,
    severity: Severity | None = None,
    rule_type: RuleType | None = None,
    account_id: UUID | None = None,
    limit: PageLimit = 50,
    offset: PageOffset = 0,
) -> Page[IncidentSummary]:
    scope = session.workspace_id
    if account_id is not None and await scoped_account(db, scope, account_id) is None:
        raise ApiError(404, "ACCOUNT_NOT_FOUND", "The account was not found.")
    query = incidents_query(scope)
    for column, value in (
        (Incident.business_state, business_state),
        (Incident.workflow_state, workflow_state),
        (Incident.severity, severity),
        (Incident.rule_type, rule_type),
        (Incident.account_id, account_id),
    ):
        if value is not None:
            query = query.where(column == value)
    base_currency = select(Workspace.base_currency).where(Workspace.id == scope).scalar_subquery()
    rows, total = await paginate(
        db,
        query,
        limit=limit,
        offset=offset,
        sort=(Incident.business_state, *incident_priority(scope, base_currency)),
    )
    return Page[IncidentSummary](
        items=[incident_view(row, IncidentSummary) for row in rows],
        limit=limit,
        offset=offset,
        total=total,
    )


@router.get("/incidents/{incident_id}", responses=NOT_FOUND)
async def incident(
    incident_id: UUID, db: Db, session: CurrentSession, settings: Config
) -> IncidentDetail:
    values = await find_incident(db, session.workspace_id, incident_id)
    row = values[0]
    return incident_view(
        values,
        IncidentDetail,
        jira=await jira_view(db, row, settings),
        ai=await analysis_view(db, row),
    )


@router.get("/incidents/{incident_id}/events", responses=NOT_FOUND)
async def incident_events(
    incident_id: UUID,
    db: Db,
    session: CurrentSession,
    limit: PageLimit = 50,
    offset: PageOffset = 0,
) -> Page[EventView]:
    scope = session.workspace_id
    await find_incident(db, scope, incident_id)
    query = select(IncidentEvent).where(
        IncidentEvent.workspace_id == scope, IncidentEvent.incident_id == incident_id
    )
    rows, total = await paginate(
        db,
        query,
        limit=limit,
        offset=offset,
        sort=(IncidentEvent.version.desc(), IncidentEvent.type, IncidentEvent.id),
    )
    return Page[EventView](
        items=[EventView.model_validate(row[0]) for row in rows],
        limit=limit,
        offset=offset,
        total=total,
    )


@router.post(
    "/incidents/{incident_id}/actions",
    dependencies=[Depends(require_csrf)],
    responses={**NOT_FOUND, 403: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def incident_action(
    incident_id: UUID, body: ActionInput, db: Db, session: CurrentSession, settings: Config
) -> IncidentDetail:
    scope = session.workspace_id
    workspace = await lock_workspace(db, scope)
    values = await find_incident(db, scope, incident_id)
    row = values[0]
    if body.expected_version != row.version:
        raise ApiError(409, "VERSION_CONFLICT", "The incident changed. Reload its current version.")
    try:
        now = business_clock(settings, workspace).now()
        if body.action == IncidentAction.RECONCILE:
            if body.until is not None:
                raise InvalidAction("A reconciliation cannot have an expiry.")
            await reconcile_charge(
                db, row, now, SystemClock().now(), body.reason, body.evidence_reference, uuid4()
            )
        else:
            if body.evidence_reference is not None:
                raise InvalidAction("An evidence reference applies to reconciliation.")
            apply_action(db, row, body.action, now, body.reason, body.until, uuid4())
    except InvalidAction as error:
        raise ApiError(422, "INVALID_INCIDENT_ACTION", str(error)) from None
    await db.commit()
    return incident_view(
        values,
        IncidentDetail,
        jira=await jira_view(db, row, settings),
        ai=await analysis_view(db, row),
    )
