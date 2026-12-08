import asyncio
from collections import defaultdict
from datetime import timedelta
from uuid import UUID, uuid4

from sqlalchemy import select

from app.analytics.anomalies import evaluate_anomaly, watermark
from app.analytics.compliance import (
    FEE_CAPABILITIES,
    PRICE_CAPABILITIES,
    compliance_sources,
    evaluate_fees,
    evaluate_price,
)
from app.analytics.finance import snapshot_day
from app.analytics.inventory import (
    ForecastInput,
    ListingPolicy,
    Receipt,
    SaleDay,
    StockSnapshot,
    evaluate_inventory,
    freshness,
)
from app.analytics.rules import FINANCIAL_RULES, data_stale_rules, effective, stockout_rule
from app.domain.clock import last_closed_date
from app.domain.inventory import RuleType
from app.domain.jobs import JobKind, JobStatus, Scenario
from app.incidents.service import evaluate_incidents
from app.integrations.tickets import writes_enabled
from app.intelligence.providers import effective_provider
from app.intelligence.queue import queue_intelligence
from app.jobs.queue import JobRejected, Lease, finish, scenario_for_job
from app.models.catalog import (
    ChannelAccount,
    DailyMetric,
    ExchangeRate,
    InboundShipment,
    InventorySnapshot,
    Listing,
    Product,
)
from app.models.inventory import AnalyticsResult, Job, RuleConfig, SyncRun
from app.repositories.catalog import lock_workspace, upsert
from app.simulator.scenarios import apply_scenario, finish_scenario


async def load_sources(db, workspace_id, account_ids, as_of):
    account_query = (
        select(ChannelAccount)
        .where(
            ChannelAccount.workspace_id == workspace_id,
            ChannelAccount.enabled.is_(True),
        )
        .order_by(ChannelAccount.id)
    )
    if account_ids:
        account_query = account_query.where(ChannelAccount.id.in_(account_ids))
    accounts = {account.id: account for account in await db.scalars(account_query)}
    listings = (
        list(
            await db.scalars(
                select(Listing)
                .join(Product, Product.id == Listing.product_id)
                .where(
                    Listing.workspace_id == workspace_id,
                    Listing.account_id.in_(accounts),
                    Product.workspace_id == workspace_id,
                    Product.active.is_(True),
                )
                .order_by(Listing.id)
            )
        )
        if accounts
        else []
    )
    keys = [listing.id for listing in listings]
    snapshots, rows, receipts = {}, defaultdict(list), defaultdict(list)
    snapshot_ids, sales_ids, daily_rows = {}, defaultdict(list), defaultdict(list)
    if not keys:
        return accounts, listings, snapshots, rows, receipts, snapshot_ids, sales_ids, daily_rows
    observations = await db.scalars(
        select(InventorySnapshot)
        .where(
            InventorySnapshot.workspace_id == workspace_id,
            InventorySnapshot.listing_id.in_(keys),
            InventorySnapshot.observed_at <= as_of,
        )
        .distinct(InventorySnapshot.listing_id)
        .order_by(
            InventorySnapshot.listing_id,
            InventorySnapshot.observed_at.desc(),
        )
    )
    for snapshot in observations:
        snapshots[snapshot.listing_id] = StockSnapshot(snapshot.observed_at, snapshot.available_qty)
        snapshot_ids[snapshot.listing_id] = str(snapshot.id)
    closing_dates = [last_closed_date(as_of, account.timezone) for account in accounts.values()]
    daily = await db.scalars(
        select(DailyMetric)
        .where(
            DailyMetric.workspace_id == workspace_id,
            DailyMetric.listing_id.in_(keys),
            DailyMetric.business_date >= min(closing_dates) - timedelta(days=29),
            DailyMetric.business_date <= max(closing_dates),
        )
        .order_by(DailyMetric.listing_id, DailyMetric.business_date)
    )
    for row in daily:
        daily_rows[row.listing_id].append(row)
        sales_ids[row.listing_id].append((row.business_date, str(row.id)))
        rows[row.listing_id].append(
            SaleDay(
                row.business_date,
                row.units_sold,
                row.data_final,
                row.in_stock,
                row.gross_revenue_ex_tax,
                row.discounts_ex_tax,
                row.refunds_ex_tax,
                row.cogs_net,
                row.marketplace_fees,
                row.fulfillment_cost,
                row.ad_spend,
            )
        )
    # Retain the last finalized pre-window observation as the freshness watermark if necessary.
    prior = await db.scalars(
        select(DailyMetric)
        .where(
            DailyMetric.workspace_id == workspace_id,
            DailyMetric.listing_id.in_(keys),
            DailyMetric.business_date < min(closing_dates) - timedelta(days=29),
            DailyMetric.data_final.is_(True),
        )
        .distinct(DailyMetric.listing_id)
        .order_by(DailyMetric.listing_id, DailyMetric.business_date.desc())
    )
    for row in prior:
        sales_ids[row.listing_id].append((row.business_date, str(row.id)))
        rows[row.listing_id].append(
            SaleDay(
                row.business_date,
                row.units_sold,
                row.data_final,
                row.in_stock,
                row.gross_revenue_ex_tax,
                row.discounts_ex_tax,
                row.refunds_ex_tax,
            )
        )
    shipments = await db.scalars(
        select(InboundShipment).where(
            InboundShipment.workspace_id == workspace_id,
            InboundShipment.listing_id.in_(keys),
        )
    )
    for row in shipments:
        receipts[row.listing_id].append(
            Receipt(row.id, row.expected_date, row.remaining_qty, row.status)
        )
    return accounts, listings, snapshots, rows, receipts, snapshot_ids, sales_ids, daily_rows


async def inventory_pipeline(db, workspace_id, run, accounts_only, stale_hours):
    (
        accounts,
        listings,
        snapshots,
        sales,
        receipts,
        snapshot_ids,
        sales_ids,
        daily_rows,
    ) = await load_sources(
        db,
        workspace_id,
        accounts_only,
        run.as_of,
    )
    configs = {
        (row.listing_id, row.rule_type): row
        for row in await db.scalars(
            select(RuleConfig).where(
                RuleConfig.workspace_id == workspace_id,
            )
        )
    }
    stale = effective(RuleType.DATA_STALE, configs, stale_hours)
    prices, fees, active_offers = await compliance_sources(
        db,
        workspace_id,
        [item.id for item in listings],
        run.as_of,
        max(
            (
                last_closed_date(run.as_of, account.timezone) + timedelta(days=1)
                for account in accounts.values()
            ),
            default=run.as_of.date(),
        ),
    )
    grouped = defaultdict(list)
    ads = {}
    records = []
    evaluations = []
    version = stale.version
    unknown = risks = 0
    for index, listing in enumerate(listings):
        account = accounts[listing.account_id]
        rule = effective(RuleType.INV_STOCKOUT, configs, stale_hours, listing.id)
        version = max(version, rule.version)
        record = evaluate_inventory(
            ForecastInput(
                account.timezone,
                account.currency,
                sales[listing.id],
                snapshots.get(listing.id),
                receipts[listing.id],
                ListingPolicy(
                    listing.lead_time_days,
                    listing.safety_buffer_days,
                    listing.target_cover_days,
                    listing.min_order_qty,
                    listing.pack_size,
                ),
                inventory_supported=account.capabilities.get("INVENTORY", False),
                sales_supported=account.capabilities.get("SALES", False),
            ),
            run.as_of,
            rule.params,
            stale.params,
            inventory_enabled=rule.enabled,
            rule_version=rule.version,
            stale_rule_version=stale.version,
        )
        evaluation = stockout_rule(account.id, listing.id, record, rule)
        if evaluation is not None:
            through = record.forecast.evidence.closed_through
            evaluation.evidence.update(
                snapshot_id=snapshot_ids.get(listing.id),
                sales_observation_ids=[key for day, key in sales_ids[listing.id] if day <= through],
            )
            evaluations.append(evaluation)
        metrics = record.model_dump(mode="json", exclude={"forecast", "quality"})
        closed = last_closed_date(run.as_of, account.timezone)
        finalized = [
            row for row in daily_rows[listing.id] if row.data_final and row.business_date <= closed
        ]
        ad_day = next(
            (
                row.business_date
                for row in reversed(finalized)
                if row.ad_spend is not None and row.ad_revenue is not None
            ),
            None,
        )
        ad_watermark = watermark(ad_day, account.timezone)
        ads[listing.id] = (
            freshness(
                account.capabilities.get("ADS", False),
                ad_watermark,
                run.as_of,
                stale.params.stale_hours,
            ),
            ad_watermark,
        )
        financial_rules = []
        for kind in FINANCIAL_RULES:
            config = effective(kind, configs, stale_hours, listing.id)
            version = max(version, config.version)
            if config.enabled:
                financial_rules.append(
                    evaluate_anomaly(
                        kind,
                        config,
                        account,
                        listing.id,
                        finalized,
                        run.as_of,
                        stale.params.stale_hours,
                    )
                )
        for kind in (*PRICE_CAPABILITIES, *FEE_CAPABILITIES):
            config = effective(kind, configs, stale_hours, listing.id)
            version = max(version, config.version)
            if not config.enabled:
                continue
            if kind in PRICE_CAPABILITIES:
                financial_rules.append(
                    evaluate_price(
                        kind,
                        config,
                        listing,
                        account,
                        prices[listing.id],
                        listing.id in active_offers,
                        record,
                        sales[listing.id],
                        run.as_of,
                        stale.params.stale_hours,
                    )
                )
            else:
                financial_rules.extend(
                    evaluate_fees(
                        kind,
                        config,
                        listing,
                        account,
                        fees[listing.id],
                        run.as_of,
                        closed + timedelta(days=1),
                    )
                )
        evaluations.extend(financial_rules)
        metrics["rules"] = [
            item.model_dump(mode="json")
            for item in [evaluation, *financial_rules]
            if item is not None
        ]
        metrics["finance"] = {
            "closed_through": closed.isoformat(),
            "rows": [snapshot_day(row, account.capabilities) for row in finalized],
        }
        unknown += record.risk.value == "UNKNOWN"
        risks += record.risk.value in ("CRITICAL", "WARNING")
        records.append(
            {
                "id": uuid4(),
                "workspace_id": workspace_id,
                "run_id": run.id,
                "listing_id": listing.id,
                "metrics": metrics,
                "quality": record.quality.model_dump(mode="json"),
                "forecast": record.forecast.model_dump(mode="json"),
            }
        )
        grouped[listing.account_id].append((listing.id, record))
        if index % 50 == 0:
            await asyncio.sleep(0)

    stale_outcomes = [
        evaluation
        for account in accounts.values()
        for evaluation in data_stale_rules(account, grouped[account.id], ads, run.as_of, stale)
    ]
    data_stale_count = sum(outcome.condition == "TRUE" for outcome in stale_outcomes)
    await upsert(db, AnalyticsResult, records, ("run_id", "listing_id"))
    fx = []
    if accounts:
        dates = [last_closed_date(run.as_of, account.timezone) for account in accounts.values()]
        first_day = min(
            [*dates, *(fee.business_date for entries in fees.values() for fee in entries)]
        )
        rates = await db.scalars(
            select(ExchangeRate)
            .where(
                ExchangeRate.workspace_id == workspace_id,
                ExchangeRate.rate_date.between(
                    min(min(dates) - timedelta(days=36), first_day - timedelta(days=7)),
                    max(dates) + timedelta(days=1),
                ),
            )
            .order_by(ExchangeRate.rate_date, ExchangeRate.from_currency, ExchangeRate.to_currency)
        )
        fx = [
            [rate.rate_date.isoformat(), rate.from_currency, rate.to_currency, str(rate.rate)]
            for rate in rates
        ]
    summary = {
        "fx": fx,
        "account_ids": [str(key) for key in accounts],
        "listings": len(records),
        "at_risk": risks,
        "unknown": unknown,
        "data_stale": data_stale_count,
        "rules": [outcome.model_dump(mode="json") for outcome in stale_outcomes],
    }
    status = JobStatus.PARTIAL if unknown or data_stale_count else JobStatus.SUCCEEDED
    return status, summary, version, [*evaluations, *stale_outcomes]


async def execute_job(db, lease: Lease, settings, technical, progress):
    workspace = await lock_workspace(db, lease.workspace_id)
    run = await db.scalar(
        select(SyncRun).where(
            SyncRun.id == lease.run_id,
            SyncRun.workspace_id == lease.workspace_id,
        )
    )
    scenario, mutation = None, None
    if lease.kind == JobKind.SIMULATOR:
        if settings.app_mode != "demo":
            raise JobRejected("SIMULATOR_FORBIDDEN")
        key = await db.scalar(
            select(Job.idempotency_key).where(
                Job.workspace_id == lease.workspace_id,
                Job.id == lease.job_id,
            )
        )
        scenario = await scenario_for_job(db, lease.workspace_id, key)
        mutation = await apply_scenario(db, workspace, scenario, run)
    await progress("FORECASTING", 40)
    accounts = [UUID(value) for value in lease.payload.get("account_ids", [])]
    status, summary, version, evaluations = await inventory_pipeline(
        db, workspace.id, run, accounts, settings.data_stale_hours
    )
    await progress("PERSISTING", 85)
    restored_ads = (
        mutation.get("restored_ads", ())
        if scenario is not None and scenario.scenario == Scenario.RESET
        else ()
    )
    queued, changed = await evaluate_incidents(
        db,
        workspace.id,
        run,
        evaluations,
        technical.now(),
        restored_ads=restored_ads,
    )
    ai_queued = await queue_intelligence(db, workspace, run, summary, changed, settings)
    if ai_queued and effective_provider(settings) != "mock":
        summary["ai_pending"] = ai_queued
        status = JobStatus.PARTIAL
    if queued and writes_enabled(settings):
        summary["jira_pending"] = queued
        status = JobStatus.PARTIAL
    await finish(db, lease, technical.now(), status, summary, version)
    if scenario is not None:
        finish_scenario(db, workspace, scenario, run, mutation)
