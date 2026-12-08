from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from apscheduler.triggers.cron import CronTrigger

from app.analytics.inventory import (
    ForecastInput,
    ListingPolicy,
    Receipt,
    SaleDay,
    StockSnapshot,
    evaluate_inventory,
)
from app.domain.inventory import InventoryParams, Risk, StaleParams
from app.jobs.scheduler import latest_due

AS_OF = datetime(2026, 12, 6, 8, tzinfo=UTC)
TODAY = date(2026, 12, 6)
D = Decimal


def inputs(available=240, sold=10, receipts=(), policy=None):
    return ForecastInput(
        "America/Los_Angeles",
        "USD",
        [
            SaleDay(
                TODAY - timedelta(days=day),
                sold,
                True,
                True,
                D(sold * 100),
                D(0),
                D(0),
                D(100),
                D(0),
                D(30),
                D(50),
            )
            for day in range(1, 31)
        ],
        StockSnapshot(AS_OF, available),
        receipts,
        policy or ListingPolicy(12, 3, 14, 12, 6),
    )


def result(item, as_of=AS_OF):
    return evaluate_inventory(item, as_of, InventoryParams(), StaleParams())


def test_baseline_and_flash_decimal_projection():
    original = inputs()
    baseline = result(original)
    assert baseline.dos == 24 and baseline.shortage == 25 and baseline.risk == Risk.HEALTHY
    assert len(baseline.forecast.curve) == 91
    assert baseline.forecast.curve[0].opening_qty == baseline.forecast.curve[0].closing_qty == 240
    rows = [replace(row, units=40) if i < 2 else row for i, row in enumerate(original.rows)]
    flash = result(replace(original, rows=rows, stock=StockSnapshot(AS_OF, 130)))
    assert flash.velocity == D(".6") * (D(130) / 7) + D(".4") * (D(360) / 30)
    assert flash.shortage == 9 and flash.expedite and flash.risk == Risk.CRITICAL


def test_confirmed_receipt_precedes_demand_and_lost_units_do_not_carry():
    normal = inputs(200, 20)
    baseline = result(normal)
    assert baseline.shortage == 11
    assert baseline.forecast.curve[12].closing_qty == 0
    assert baseline.forecast.curve[12].unmet_qty == 20
    assert baseline.forecast.revenue_at_risk == 2000
    assert baseline.forecast.contribution_at_risk == 1820
    arriving = Receipt(uuid4(), TODAY + timedelta(days=3), 500, "CONFIRMED")
    with_receipt = result(replace(normal, receipts=[arriving]))
    assert with_receipt.shortage == 36
    assert with_receipt.forecast.curve[3].opening_qty == 660
    assert with_receipt.forecast.curve[3].closing_qty == 640


def test_reorder_projection_rounds_pack_and_checks_receipt_order():
    policy = ListingPolicy(2, 1, 3, 12, 6)
    normal = inputs(20, 10, policy=policy)
    outcome = result(normal)
    assert outcome.reorder == 42 and outcome.shortage == 3 and not outcome.expedite
    late = Receipt(uuid4(), TODAY + timedelta(days=4), 100, "CONFIRMED")
    early = replace(late, date=TODAY + timedelta(days=3))
    assert result(replace(normal, receipts=[late])).reorder == 24
    assert result(replace(normal, receipts=[early])).reorder == 12
    assert result(inputs(1, 10, policy=policy)).expedite


def test_excluded_receipts_and_zero_stock_day_zero():
    receipts = [
        Receipt(uuid4(), date_, 500, status)
        for date_, status in (
            (TODAY, "CONFIRMED"),
            (TODAY - timedelta(days=1), "CONFIRMED"),
            (None, "CONFIRMED"),
            (TODAY + timedelta(days=2), "PLANNED"),
            (TODAY + timedelta(days=2), "CANCELLED"),
            (TODAY + timedelta(days=2), "RECEIVED"),
        )
    ]
    zero = result(inputs(0, receipts=receipts))
    assert zero.risk == Risk.CRITICAL and zero.dos == 0 and zero.shortage == 0
    assert zero.forecast.revenue_at_risk is None
    assert all(point.receipts == 0 for point in zero.forecast.curve)
    assert sorted(receipt.reason for receipt in zero.forecast.receipts) == [
        "OVERDUE_ETA",
        "SAME_DAY_ETA_UNVERIFIED",
        "UNCONFIRMED_INBOUND",
        "UNKNOWN_ETA",
    ]


def test_no_demand_unknown_and_low_confidence_are_distinct():
    assert result(inputs(0, 0)).dos is None
    assert result(inputs(0, 0)).risk == Risk.HEALTHY
    item = inputs()
    assert result(replace(item, stock=None)).risk == Risk.UNKNOWN
    assert result(replace(item, sales_supported=False)).sales_freshness == "UNSUPPORTED"
    noneligible = [replace(row, in_stock=False) for row in item.rows]
    assert result(replace(item, rows=noneligible)).risk == Risk.UNKNOWN
    assert result(replace(item, rows=noneligible)).sales_freshness == "FRESH"
    recent = [
        replace(row, in_stock=None) if index < 3 else row for index, row in enumerate(item.rows)
    ]
    low = result(replace(item, rows=recent))
    assert low.forecast.evidence.confidence == "LOW_CONFIDENCE"
    assert low.velocity == 10
    assert result(replace(item, rows=[])).sales_freshness == "MISSING"


def test_business_staleness_is_relative_to_the_run_clock():
    fresh = result(inputs())
    assert fresh.inventory_freshness == fresh.sales_freshness == "FRESH"
    stale = result(inputs(), AS_OF + timedelta(hours=37))
    assert stale.quality.status == "STALE" and stale.risk == Risk.UNKNOWN


def test_latest_cron_fire_coalesces_past_slots():
    trigger = CronTrigger.from_crontab("0 8 * * *", timezone="Asia/Jerusalem")
    start = datetime(2026, 12, 1, 7, tzinfo=UTC)
    assert latest_due(trigger, start, AS_OF) == AS_OF.replace(hour=6)
    assert latest_due(trigger, AS_OF.replace(hour=7), AS_OF) is None
