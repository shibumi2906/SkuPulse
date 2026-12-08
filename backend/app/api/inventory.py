from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import and_, case, func, or_, select

from app.analytics.compliance import ComplianceParams, FeeVarianceParams
from app.analytics.finance import CURRENCIES, Exposure, FinanceReport, FxBook, finance_report
from app.analytics.rules import default_params, effective
from app.api.auth import CurrentSession, require_csrf
from app.api.catalog import AccountRef
from app.api.dependencies import Config, Db
from app.api.errors import ApiError, ErrorEnvelope
from app.domain.clock import last_closed_date
from app.domain.data import Page, PageLimit, PageOffset
from app.domain.finance import AcosParams, ConversionParams, ReturnsParams
from app.domain.incidents import BusinessState, Severity
from app.domain.inventory import (
    Forecast,
    InventoryParams,
    Quality,
    Risk,
    RuleResult,
    RuleType,
    StaleParams,
)
from app.domain.jobs import ACTIVE, COMPLETED
from app.models.catalog import ChannelAccount, Listing, Product
from app.models.foundation import Workspace
from app.models.incidents import Incident
from app.models.inventory import AnalyticsResult, Job, RuleConfig, SyncRun
from app.models.jira import JiraLink
from app.repositories.catalog import lock_workspace, paginate, scoped_account

router = APIRouter(tags=["Inventory"], responses={401: {"model": ErrorEnvelope}})


class RunwayIncident(BaseModel):
    id: UUID
    severity: Severity
    jira_key: str | None = None
    jira_status: str | None = None
    jira_delivery: str | None = None


class RunwayItem(BaseModel):
    listing_id: UUID
    sku: str
    title: str
    account: AccountRef
    warehouse: str
    priority: bool
    stock: int | None
    velocity: Decimal | None
    dos: Decimal | None
    shortage: int | None
    lead: int
    reorder: int | None
    expedite: bool | None
    risk: Risk
    quality: Quality
    as_of: datetime
    incident: RunwayIncident | None = None


class ForecastView(Forecast):
    listing: RunwayItem
    rules: list[RuleResult]
    run_id: UUID


class Overview(BaseModel):
    at_risk_skus: int
    active_incidents: int
    quality: Quality
    as_of: datetime | None
    critical: int
    warning: int
    unknown: int
    listings: int
    data_stale: int
    active_job_id: UUID | None
    finance: FinanceReport
    exposure: list[Exposure]


class RulesView(BaseModel):
    rule_type: RuleType
    listing_id: UUID | None = None
    enabled: bool
    params: (
        InventoryParams
        | StaleParams
        | AcosParams
        | ConversionParams
        | ReturnsParams
        | FeeVarianceParams
        | ComplianceParams
    )
    version: int


class RuleUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    listing_id: UUID | None = None
    enabled: bool
    params: dict
    expected_version: int = Field(ge=0, strict=True)


def latest_results(workspace_id):
    latest = select(
        AnalyticsResult.id.label("result_id"),
        AnalyticsResult.listing_id,
        SyncRun.as_of,
        SyncRun.finished_at,
        SyncRun.id.label("run_id"),
    ).join(
        SyncRun, and_(SyncRun.id == AnalyticsResult.run_id, SyncRun.workspace_id == workspace_id)
    )
    return (
        latest.where(
            AnalyticsResult.workspace_id == workspace_id,
            SyncRun.status.in_(COMPLETED),
        )
        .distinct(AnalyticsResult.listing_id)
        .order_by(
            AnalyticsResult.listing_id,
            SyncRun.finished_at.desc(),
            SyncRun.id.desc(),
        )
        .subquery()
    )


def runway_query(workspace_id):
    latest = latest_results(workspace_id)
    return (
        select(
            AnalyticsResult, Listing, Product, ChannelAccount, latest.c.as_of, Incident, JiraLink
        )
        .select_from(latest)
        .join(
            AnalyticsResult,
            AnalyticsResult.id == latest.c.result_id,
        )
        .join(
            Listing, and_(Listing.id == latest.c.listing_id, Listing.workspace_id == workspace_id)
        )
        .join(
            Product,
            and_(Product.id == Listing.product_id, Product.workspace_id == workspace_id),
        )
        .join(
            ChannelAccount,
            and_(
                ChannelAccount.id == Listing.account_id, ChannelAccount.workspace_id == workspace_id
            ),
        )
        .outerjoin(
            Incident,
            and_(
                Incident.workspace_id == workspace_id,
                Incident.listing_id == Listing.id,
                Incident.rule_type == RuleType.INV_STOCKOUT,
                Incident.business_state == BusinessState.ACTIVE,
            ),
        )
        .outerjoin(
            JiraLink,
            and_(JiraLink.workspace_id == workspace_id, JiraLink.incident_id == Incident.id),
        )
        .where(
            ChannelAccount.enabled.is_(True),
            Product.active.is_(True),
        )
    )


def listing_view(result, listing, product, account, as_of, incident, jira):
    fields = {
        name: result.metrics[name]
        for name in (
            "stock",
            "velocity",
            "dos",
            "shortage",
            "lead",
            "reorder",
            "expedite",
            "risk",
        )
    }
    return RunwayItem(
        listing_id=listing.id,
        sku=product.sku,
        title=product.title,
        account=AccountRef(id=account.id, name=account.name, channel=account.channel),
        warehouse=listing.warehouse_code,
        priority=product.priority,
        quality=result.quality,
        as_of=as_of,
        incident=RunwayIncident(
            id=incident.id,
            severity=incident.severity,
            jira_key=jira.issue_key if jira else None,
            jira_status=jira.external_status_name if jira else None,
            jira_delivery=incident.delivery_state,
        )
        if incident
        else None,
        **fields,
    )


async def check_account(db, workspace_id, account_id):
    if account_id is not None and await scoped_account(db, workspace_id, account_id) is None:
        raise ApiError(404, "ACCOUNT_NOT_FOUND", "The account was not found.")


@router.get("/inventory/runway", responses={404: {"model": ErrorEnvelope}})
async def runway(
    db: Db,
    session: CurrentSession,
    account_id: UUID | None = None,
    risk: Risk | None = None,
    priority: bool | None = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
    limit: PageLimit = 50,
    offset: PageOffset = 0,
) -> Page[RunwayItem]:
    await check_account(db, session.workspace_id, account_id)
    query = runway_query(session.workspace_id)
    risk_value = AnalyticsResult.metrics["risk"].as_string()
    if account_id is not None:
        query = query.where(Listing.account_id == account_id)
    if risk is not None:
        query = query.where(risk_value == risk.value)
    if priority is not None:
        query = query.where(Product.priority.is_(priority))
    if q:
        query = query.where(
            or_(
                Product.sku.icontains(q, autoescape=True),
                Product.title.icontains(q, autoescape=True),
            )
        )
    rank = case(
        {Risk.CRITICAL.value: 0, Risk.WARNING.value: 1, Risk.HEALTHY.value: 2},
        value=risk_value,
        else_=3,
    )
    ordered, total = await paginate(
        db,
        query,
        limit=limit,
        offset=offset,
        sort=(
            rank,
            AnalyticsResult.metrics["shortage"].as_integer().asc().nulls_last(),
            Listing.id,
        ),
    )
    return Page[RunwayItem](
        items=[listing_view(*row) for row in ordered], total=total, limit=limit, offset=offset
    )


@router.get("/inventory/{listing_id}/forecast", responses={404: {"model": ErrorEnvelope}})
async def forecast(listing_id: UUID, db: Db, session: CurrentSession) -> ForecastView:
    values = (
        await db.execute(runway_query(session.workspace_id).where(Listing.id == listing_id))
    ).one_or_none()
    if values is None:
        raise ApiError(404, "FORECAST_NOT_FOUND", "The listing has no available forecast.")
    result = values[0]
    return ForecastView(
        **result.forecast,
        listing=listing_view(*values),
        rules=result.metrics.get("rules", []),
        run_id=result.run_id,
    )


@router.get("/dashboard/overview", responses={404: {"model": ErrorEnvelope}})
async def overview(
    db: Db,
    session: CurrentSession,
    account_id: UUID | None = None,
    currency: Literal["USD", "EUR", "ILS", "CAD", "GBP"] | None = None,
    days: Literal["7", "30"] = "7",
) -> Overview:
    scope = session.workspace_id
    await check_account(db, scope, account_id)
    latest = latest_results(scope)
    query = (
        select(
            Product.sku,
            AnalyticsResult.metrics["risk"].as_string().label("risk"),
            AnalyticsResult.quality["status"].as_string().label("quality"),
        )
        .select_from(latest)
        .join(AnalyticsResult, AnalyticsResult.id == latest.c.result_id)
        .join(Listing, and_(Listing.id == latest.c.listing_id, Listing.workspace_id == scope))
        .join(Product, and_(Product.id == Listing.product_id, Product.workspace_id == scope))
        .join(
            ChannelAccount,
            and_(ChannelAccount.id == Listing.account_id, ChannelAccount.workspace_id == scope),
        )
        .where(Product.active.is_(True), ChannelAccount.enabled.is_(True))
    )
    run_query = select(SyncRun).where(SyncRun.workspace_id == scope, SyncRun.status.in_(COMPLETED))
    if account_id is not None:
        query = query.where(Listing.account_id == account_id)
        run_query = run_query.where(
            SyncRun.source_summary["account_ids"].contains([str(account_id)])
        )
    positions = query.cte("overview_positions").prefix_with("MATERIALIZED", dialect="postgresql")
    totals = (
        await db.execute(
            select(
                *(
                    func.count().filter(positions.c.risk == state.value).label(state.value.lower())
                    for state in Risk
                ),
                func.count(func.distinct(positions.c.sku))
                .filter(positions.c.risk.in_((Risk.CRITICAL.value, Risk.WARNING.value)))
                .label("at_risk"),
                func.bool_or(positions.c.quality == "STALE").label("stale"),
                func.bool_or(positions.c.quality == "PARTIAL").label("partial"),
            )
        )
    ).one()
    run = await db.scalar(
        run_query.order_by(SyncRun.finished_at.desc(), SyncRun.id.desc()).limit(1)
    )
    states = {state: getattr(totals, state.value.lower()) for state in Risk}
    total = sum(states.values())
    as_of = run.as_of if run is not None else None
    account_runs = (
        select(ChannelAccount.id, SyncRun.source_summary)
        .join(
            SyncRun,
            and_(
                SyncRun.workspace_id == scope,
                SyncRun.status.in_(COMPLETED),
                SyncRun.source_summary["account_ids"].contains(
                    func.jsonb_build_array(ChannelAccount.id)
                ),
            ),
        )
        .where(ChannelAccount.workspace_id == scope, ChannelAccount.enabled.is_(True))
        .distinct(ChannelAccount.id)
        .order_by(ChannelAccount.id, SyncRun.finished_at.desc(), SyncRun.id.desc())
    )
    if account_id is not None:
        account_runs = account_runs.where(ChannelAccount.id == account_id)
    account_history = (await db.execute(account_runs)).all()
    stale_count = sum(
        record["condition"] == "TRUE" and record["account_id"] == str(owner)
        for owner, summary in account_history
        for record in summary.get("rules", [])
    )
    reasons = []
    if not total:
        reasons.append("NO_FORECASTS")
    if states[Risk.UNKNOWN]:
        reasons.append("LISTINGS_WITH_UNKNOWN_RISK")
    if stale_count or totals.stale:
        quality = "STALE"
        reasons.append("DATA_STALE")
    elif total == 0 or states[Risk.UNKNOWN] == total:
        quality = "UNKNOWN"
    elif states[Risk.UNKNOWN] or totals.partial:
        quality = "PARTIAL"
    else:
        quality = "COMPLETE"
    active_incidents = (
        select(func.count())
        .select_from(Incident)
        .where(Incident.workspace_id == scope, Incident.business_state == BusinessState.ACTIVE)
    )
    if account_id is not None:
        active_incidents = active_incidents.where(Incident.account_id == account_id)
    if currency is None:
        preferred = await db.scalar(select(Workspace.base_currency).where(Workspace.id == scope))
        currency = preferred if preferred in CURRENCIES else "USD"
    finance, exposure = await overview_finance(
        db, scope, account_id, latest, account_history, active_incidents, currency, int(days), as_of
    )
    return Overview(
        finance=finance,
        exposure=exposure,
        at_risk_skus=totals.at_risk,
        active_incidents=await db.scalar(active_incidents),
        critical=states[Risk.CRITICAL],
        warning=states[Risk.WARNING],
        unknown=states[Risk.UNKNOWN],
        listings=total,
        data_stale=stale_count,
        active_job_id=await db.scalar(
            select(Job.id).where(
                Job.workspace_id == scope,
                Job.status.in_(ACTIVE),
            )
        ),
        as_of=as_of,
        quality=Quality(
            status=quality,
            reasons=reasons,
            as_of=as_of,
            coverage_percent=round((total - states[Risk.UNKNOWN]) / total * 100) if total else None,
        ),
    )


async def overview_finance(
    db, scope, account_id, latest, history, active_incidents, currency, days, as_of
):
    query = (
        select(
            AnalyticsResult.metrics["finance"],
            latest.c.run_id,
            latest.c.as_of,
            ChannelAccount.timezone,
        )
        .select_from(Listing)
        .join(Product, and_(Product.id == Listing.product_id, Product.workspace_id == scope))
        .join(
            ChannelAccount,
            and_(ChannelAccount.id == Listing.account_id, ChannelAccount.workspace_id == scope),
        )
        .outerjoin(latest, latest.c.listing_id == Listing.id)
        .outerjoin(AnalyticsResult, AnalyticsResult.id == latest.c.result_id)
        .where(
            Listing.workspace_id == scope,
            Product.active.is_(True),
            ChannelAccount.enabled.is_(True),
        )
    )
    if account_id is not None:
        query = query.where(Listing.account_id == account_id)
    rows = (await db.execute(query)).all()
    run_ids = {run_id for _, run_id, _, _ in rows if run_id is not None}
    fx = {}
    if run_ids:
        fx = {
            key: FxBook(rates or [])
            for key, rates in await db.execute(
                select(SyncRun.id, SyncRun.source_summary["fx"]).where(
                    SyncRun.workspace_id == scope, SyncRun.id.in_(run_ids)
                )
            )
        }
    empty = FxBook([])
    snapshots = []
    for snapshot, run_id, listing_as_of, timezone in rows:
        anchor = listing_as_of or as_of
        if snapshot is None and anchor is not None:
            snapshot = {
                "closed_through": last_closed_date(anchor, timezone).isoformat(),
                "rows": [],
            }
        snapshots.append((snapshot, fx.get(run_id, empty)))
    report = finance_report(snapshots, currency, days)

    books = {owner: FxBook(summary.get("fx", [])) for owner, summary in history}
    impacts = defaultdict(list)
    incident_query = (
        active_incidents.with_only_columns(Incident, ChannelAccount.timezone)
        .join(
            ChannelAccount,
            and_(ChannelAccount.id == Incident.account_id, ChannelAccount.workspace_id == scope),
        )
        .where(Incident.impact_kind.is_not(None))
    )
    for row, timezone in await db.execute(incident_query):
        rate = None
        if row.impact_amount is not None and row.currency is not None:
            day = row.last_seen_at.astimezone(ZoneInfo(timezone)).date().isoformat()
            if row.impact_kind in ("ACTUAL_CHARGE_VARIANCE", "CONFIRMED_CHARGE"):
                day = row.evidence.get("business_date", day)
            rate = books.get(row.account_id, empty).rate(day, row.currency, currency)
        impacts[row.impact_kind].append((row, rate))
    exposure = []
    for kind, items in sorted(impacts.items()):
        converted = [row.impact_amount * rate for row, rate in items if rate is not None]
        missing = defaultdict(int)
        for row, rate in items:
            if rate is None and row.impact_amount is not None and row.currency is not None:
                missing[row.currency] += 1
        exposure.append(
            Exposure(
                kind=kind,
                currency=currency,
                amount=sum(converted) if converted else None,
                incidents=len(items),
                unavailable=len(items) - len(converted),
                excluded_fx=dict(missing),
            )
        )
    return report, exposure


async def check_listing(db, workspace_id, listing_id):
    if (
        listing_id is not None
        and await db.scalar(
            select(Listing.id).where(
                Listing.workspace_id == workspace_id,
                Listing.id == listing_id,
            )
        )
        is None
    ):
        raise ApiError(404, "LISTING_NOT_FOUND", "The listing was not found.")


@router.get("/rules", responses={404: {"model": ErrorEnvelope}})
async def rules(
    db: Db, session: CurrentSession, settings: Config, listing_id: UUID | None = None
) -> list[RulesView]:
    scope = session.workspace_id
    await check_listing(db, scope, listing_id)
    where = RuleConfig.listing_id.is_(None)
    if listing_id is not None:
        where = or_(where, RuleConfig.listing_id == listing_id)
    configs = {
        (entry.listing_id, entry.rule_type): entry
        for entry in await db.scalars(
            select(RuleConfig).where(RuleConfig.workspace_id == scope, where),
        )
    }
    return [
        RulesView(
            rule_type=kind,
            listing_id=rule.listing_id,
            enabled=rule.enabled,
            params=rule.params,
            version=rule.version,
        )
        for kind in RuleType
        if (rule := effective(kind, configs, settings.data_stale_hours, listing_id))
    ]


@router.put(
    "/rules/{rule_type}",
    dependencies=[Depends(require_csrf)],
    responses={
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
    },
)
async def update_rule(
    rule_type: RuleType,
    body: RuleUpdate,
    db: Db,
    session: CurrentSession,
    settings: Config,
) -> RulesView:
    scope = session.workspace_id
    if rule_type == RuleType.DATA_STALE and body.listing_id is not None:
        raise ApiError(
            422, "INVALID_RULE_SCOPE", "Data freshness is configured at workspace level."
        )
    try:
        defaults = default_params(rule_type, settings.data_stale_hours)
        params = type(defaults).model_validate({**defaults.model_dump(), **body.params})
    except ValidationError:
        raise ApiError(
            422, "INVALID_RULE_PARAMS", "Check thresholds for the selected rule."
        ) from None
    await lock_workspace(db, scope)
    await check_listing(db, scope, body.listing_id)
    row = await db.scalar(
        select(RuleConfig).where(
            RuleConfig.workspace_id == scope,
            RuleConfig.rule_type == rule_type,
            RuleConfig.listing_id == body.listing_id,
        )
    )
    version = row.version if row is not None else 0
    if body.expected_version != version:
        raise ApiError(409, "VERSION_CONFLICT", "The rule changed. Reload its current version.")
    if row is None:
        row = RuleConfig(
            id=uuid4(), workspace_id=scope, rule_type=rule_type, listing_id=body.listing_id
        )
        db.add(row)
    row.enabled, row.params, row.version = body.enabled, params.model_dump(mode="json"), version + 1
    await db.commit()
    return RulesView(
        rule_type=rule_type,
        listing_id=row.listing_id,
        enabled=row.enabled,
        params=params,
        version=row.version,
    )
