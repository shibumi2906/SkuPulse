from datetime import timedelta
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import delete, select

from app.domain.clock import last_closed_date
from app.domain.data import Channel
from app.domain.jobs import JobStatus, Scenario
from app.jobs.queue import JobRejected, applied_scenario
from app.models.catalog import (
    ChannelAccount,
    DailyMetric,
    DataImport,
    FeeEvent,
    InventorySnapshot,
    Listing,
    Product,
)
from app.models.inventory import AuditEvent, SimulatorRun


async def target_listing(db, workspace_id, sku):
    return (
        await db.execute(
            select(Listing, ChannelAccount)
            .join(Product, Product.id == Listing.product_id)
            .join(ChannelAccount, ChannelAccount.id == Listing.account_id)
            .where(
                Listing.workspace_id == workspace_id,
                Product.workspace_id == workspace_id,
                ChannelAccount.workspace_id == workspace_id,
                Product.sku == sku,
                ChannelAccount.channel == Channel.SYNTHETIC,
                ChannelAccount.external_account_id == "market-us",
            )
        )
    ).one_or_none()


async def restore_baseline(db, scenario):
    original = list(
        await db.scalars(
            select(SimulatorRun).where(
                SimulatorRun.workspace_id == scenario.workspace_id,
                SimulatorRun.baseline_id == scenario.baseline_id,
                SimulatorRun.scenario.in_(
                    (
                        Scenario.FLASH_SALE,
                        Scenario.RESTOCK,
                        Scenario.AD_BURN,
                        Scenario.FEE_AND_OFFER,
                    )
                ),
                SimulatorRun.status == JobStatus.SUCCEEDED,
            )
        )
    )
    restored = []
    removed = []
    restored_fees = []
    restored_ads = []
    for previously in original:
        source = UUID(previously.mutation["source_import_id"])
        for changed in previously.mutation.get("daily_metrics", []):
            row = await db.scalar(
                select(DailyMetric).where(
                    DailyMetric.id == UUID(changed["id"]),
                    DailyMetric.workspace_id == scenario.workspace_id,
                    DailyMetric.source_import_id == source,
                )
            )
            if row is None:
                continue
            if "units_sold" in changed and row.units_sold == 40:
                row.units_sold = changed["units_sold"]
                restored.append(changed["id"])
            if "ad_spend" in changed and (row.ad_spend, row.ad_revenue) == (470, 1000):
                row.ad_spend = Decimal(changed["ad_spend"])
                row.ad_revenue = Decimal(changed["ad_revenue"])
                restored.append(changed["id"])
                restored_ads.append(changed["id"])
        before = previously.mutation.get("fee")
        if before:
            fee = await db.scalar(
                select(FeeEvent).where(
                    FeeEvent.workspace_id == scenario.workspace_id,
                    FeeEvent.source_import_id == source,
                    FeeEvent.id == UUID(before["id"]),
                )
            )
            if fee is not None and fee.actual_amount == 1120 and fee.order_ref == "DEMO-ORDER-001":
                fee.actual_amount, fee.order_ref = (
                    Decimal(before["actual_amount"]),
                    before["order_ref"],
                )
                restored_fees.append(before["id"])
        snapshot = previously.mutation.get("snapshot_id")
        if snapshot:
            marker = await db.scalar(
                delete(InventorySnapshot)
                .where(
                    InventorySnapshot.id == UUID(snapshot),
                    InventorySnapshot.workspace_id == scenario.workspace_id,
                    InventorySnapshot.source_import_id == source,
                )
                .returning(InventorySnapshot.id)
            )
            if marker is not None:
                removed.append(snapshot)
    return {
        "restored_metrics": restored,
        "removed_snapshots": removed,
        "restored_fees": restored_fees,
        "restored_ads": restored_ads,
    }


async def update_fixture(db, scenario, as_of):
    sku = {
        Scenario.AD_BURN: "ADS-001",
        Scenario.FEE_AND_OFFER: "FEE-001",
    }.get(scenario.scenario, "FLASH-001")
    target = await target_listing(db, scenario.workspace_id, sku)
    if target is None:
        raise JobRejected("DEMO_FIXTURE_MISSING")
    listing, account = target
    source = await db.scalar(
        select(DataImport.id).where(
            DataImport.workspace_id == scenario.workspace_id,
            DataImport.account_id == account.id,
            DataImport.source == f"SYNTHETIC:{account.id}",
        )
    )
    if source is None:
        raise JobRejected("DEMO_FIXTURE_MISSING")
    if scenario.scenario == Scenario.AD_BURN:
        day = await db.scalar(
            select(DailyMetric).where(
                DailyMetric.workspace_id == scenario.workspace_id,
                DailyMetric.listing_id == listing.id,
                DailyMetric.source_import_id == source,
                DailyMetric.business_date == last_closed_date(as_of, account.timezone),
                DailyMetric.data_final.is_(True),
                DailyMetric.ad_spend.is_not(None),
                DailyMetric.ad_revenue.is_not(None),
            )
        )
        if day is None:
            raise JobRejected("DEMO_FIXTURE_MISSING")
        before = {
            "id": str(day.id),
            "ad_spend": str(day.ad_spend),
            "ad_revenue": str(day.ad_revenue),
        }
        day.ad_spend, day.ad_revenue = Decimal(470), Decimal(1000)
        return {
            "source_import_id": str(source),
            "daily_metrics": [before],
            "listing_id": str(listing.id),
            "business_date": day.business_date.isoformat(),
            "ad_spend": str(day.ad_spend),
            "ad_revenue": str(day.ad_revenue),
        }
    base = select(InventorySnapshot).where(
        InventorySnapshot.workspace_id == scenario.workspace_id,
        InventorySnapshot.listing_id == listing.id,
        InventorySnapshot.source_import_id == source,
        InventorySnapshot.observed_at < as_of,
    )
    changed = []
    before_fee = None
    if scenario.scenario == Scenario.FEE_AND_OFFER:
        snapshot = await db.scalar(base.order_by(InventorySnapshot.observed_at.desc()).limit(1))
        fee = await db.scalar(
            select(FeeEvent).where(
                FeeEvent.workspace_id == scenario.workspace_id,
                FeeEvent.listing_id == listing.id,
                FeeEvent.source_import_id == source,
                FeeEvent.external_event_id == "FEE-BASELINE",
                FeeEvent.expected_amount == 1000,
                FeeEvent.currency == account.currency,
            )
        )
        if snapshot is None or snapshot.has_buy_box is not True or fee is None:
            raise JobRejected("DEMO_FIXTURE_MISSING")
        before_fee = {
            "id": str(fee.id),
            "actual_amount": str(fee.actual_amount),
            "order_ref": fee.order_ref,
        }
        fee.actual_amount, fee.order_ref = Decimal(1120), "DEMO-ORDER-001"
        available = snapshot.available_qty
    elif scenario.scenario == Scenario.FLASH_SALE:
        snapshot = await db.scalar(base.order_by(InventorySnapshot.observed_at.desc()).limit(1))
        through = last_closed_date(as_of, account.timezone)
        days = list(
            await db.scalars(
                select(DailyMetric)
                .where(
                    DailyMetric.workspace_id == scenario.workspace_id,
                    DailyMetric.listing_id == listing.id,
                    DailyMetric.source_import_id == source,
                    DailyMetric.business_date.in_((through, through - timedelta(days=1))),
                    DailyMetric.data_final.is_(True),
                    DailyMetric.in_stock.is_(True),
                )
                .order_by(DailyMetric.business_date)
            )
        )
        if len(days) != 2:
            raise JobRejected("DEMO_FIXTURE_MISSING")
        for day in days:
            changed.append({"id": str(day.id), "units_sold": day.units_sold})
            day.units_sold = 40
        available = 130
    else:
        flash = await applied_scenario(
            db, scenario.workspace_id, scenario.baseline_id, Scenario.FLASH_SALE
        )
        if flash is None:
            raise JobRejected("FLASH_SALE_REQUIRED")
        snapshot = await db.scalar(
            base.where(InventorySnapshot.id == UUID(flash.mutation["snapshot_id"]))
        )
        available = snapshot.available_qty + 900 if snapshot is not None else 0
    if snapshot is None:
        raise JobRejected("DEMO_FIXTURE_MISSING")
    inserted = InventorySnapshot(
        id=uuid4(),
        workspace_id=scenario.workspace_id,
        listing_id=listing.id,
        observed_at=as_of,
        available_qty=available,
        reserved_qty=snapshot.reserved_qty,
        inbound_qty_reported=snapshot.inbound_qty_reported,
        own_price=snapshot.own_price,
        currency=snapshot.currency,
        has_buy_box=False if before_fee else snapshot.has_buy_box,
        comparable_offer_price=snapshot.comparable_offer_price,
        source_import_id=source,
    )
    db.add(inserted)
    return {
        "snapshot_id": str(inserted.id),
        "source_import_id": str(source),
        "daily_metrics": changed,
        "available_qty": available,
        **(
            {"fee": before_fee, "actual_amount": "1120", "has_buy_box": False} if before_fee else {}
        ),
        "listing_id": str(listing.id),
    }


async def apply_scenario(db, workspace, scenario, run):
    if run.mode != "demo":
        raise JobRejected("SIMULATOR_FORBIDDEN")
    details = (
        await restore_baseline(db, scenario)
        if scenario.scenario == Scenario.RESET
        else await update_fixture(db, scenario, run.as_of)
    )
    workspace.demo_as_of = run.as_of
    await db.flush()
    return details


def finish_scenario(db, workspace, scenario, run, details):
    scenario.mutation = details
    scenario.status = JobStatus.SUCCEEDED
    db.add(
        AuditEvent(
            id=uuid4(),
            workspace_id=workspace.id,
            actor="operator",
            event_type=f"SIMULATOR_{scenario.scenario.value}",
            correlation_id=run.id,
            resource_id=scenario.id,
            event_metadata=details,
        )
    )
