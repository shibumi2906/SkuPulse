from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from math import ceil
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from app.domain.clock import last_closed_date, utc
from app.domain.inventory import (
    Forecast,
    ForecastPoint,
    InventoryEvidence,
    InventoryParams,
    InventoryResult,
    Quality,
    ReceiptEvidence,
    Risk,
    StaleParams,
)

ZERO = Decimal(0)
HORIZON = 90
type Freshness = Literal["FRESH", "STALE", "MISSING", "UNSUPPORTED"]


@dataclass(frozen=True)
class SaleDay:
    day: date
    units: int
    finalized: bool
    in_stock: bool | None
    gross: Decimal
    discounts: Decimal
    refunds: Decimal
    cogs: Decimal | None = None
    fees: Decimal | None = None
    fulfillment: Decimal | None = None
    ads: Decimal | None = None

    @property
    def realized_net(self):
        return self.gross - self.discounts - self.refunds


@dataclass(frozen=True)
class StockSnapshot:
    observed_at: datetime
    available: int


@dataclass(frozen=True)
class Receipt:
    shipment_id: UUID
    date: date | None
    quantity: int
    status: str


@dataclass(frozen=True)
class ListingPolicy:
    lead: int
    buffer: int
    cover: int
    moq: int
    pack: int


@dataclass(frozen=True)
class ForecastInput:
    timezone: str
    currency: str
    rows: Sequence[SaleDay]
    stock: StockSnapshot | None
    receipts: Sequence[Receipt]
    policy: ListingPolicy
    inventory_supported: bool = True
    sales_supported: bool = True


@dataclass(frozen=True)
class Demand:
    days_7: int
    days_30: int
    avg_7: Decimal | None
    avg_30: Decimal | None
    velocity: Decimal | None
    confidence: Literal["STANDARD", "LOW_CONFIDENCE", "INSUFFICIENT_DATA"]


def average(rows: list[SaleDay], minimum: int) -> Decimal | None:
    return Decimal(sum(row.units for row in rows)) / len(rows) if len(rows) >= minimum else None


def demand_windows(rows: Sequence[SaleDay], end: date, params: InventoryParams) -> Demand:
    long = [
        row
        for row in rows
        if end - timedelta(days=29) <= row.day <= end and row.finalized and row.in_stock is True
    ]
    short = [row for row in long if row.day >= end - timedelta(days=6)]
    avg_7 = average(short, params.min_days_7)
    avg_30 = average(long, params.min_days_30)
    if avg_30 is None:
        velocity, confidence = None, "INSUFFICIENT_DATA"
    elif avg_7 is None:
        velocity, confidence = avg_30, "LOW_CONFIDENCE"
    else:
        velocity = Decimal("0.6") * avg_7 + Decimal("0.4") * avg_30
        confidence = "STANDARD"
    return Demand(len(short), len(long), avg_7, avg_30, velocity, confidence)


def freshness(
    supported: bool, watermark: datetime | None, as_of: datetime, hours: int
) -> Freshness:
    if not supported:
        return "UNSUPPORTED"
    if watermark is None or watermark > as_of:
        return "MISSING"
    return "STALE" if as_of - watermark > timedelta(hours=hours) else "FRESH"


def prepare_receipts(receipts: Sequence[Receipt], today: date):
    scheduled: dict[int, int] = defaultdict(int)
    evidence = []
    for receipt in sorted(receipts, key=lambda item: (item.date or date.max, item.shipment_id)):
        if receipt.status in ("RECEIVED", "CANCELLED"):
            continue
        day = (receipt.date - today).days if receipt.date is not None else None
        if receipt.status != "CONFIRMED":
            reason = "UNCONFIRMED_INBOUND"
        elif day is None:
            reason = "UNKNOWN_ETA"
        elif day < 0:
            reason = "OVERDUE_ETA"
        elif day == 0:
            reason = "SAME_DAY_ETA_UNVERIFIED"
        elif day > HORIZON:
            reason = "ETA_AFTER_HORIZON"
        else:
            reason = None
            scheduled[day] += receipt.quantity
        evidence.append(
            ReceiptEvidence(
                shipment_id=receipt.shipment_id,
                date=receipt.date,
                quantity=receipt.quantity,
                status=receipt.status,
                included=reason is None,
                reason=reason,
            )
        )
    return scheduled, evidence


def project(today: date, available: int, velocity: Decimal, scheduled: dict[int, int]):
    stock = Decimal(available)
    curve = [
        ForecastPoint(
            day=0,
            date=today,
            opening_qty=stock,
            receipts=0,
            demand=ZERO,
            closing_qty=stock,
            unmet_qty=ZERO,
        )
    ]
    for day in range(1, HORIZON + 1):
        quantity = scheduled.get(day, 0)
        opening = stock + quantity
        stock = max(ZERO, opening - velocity)
        curve.append(
            ForecastPoint(
                day=day,
                date=today + timedelta(days=day),
                opening_qty=opening,
                receipts=quantity,
                demand=velocity,
                closing_qty=stock,
                unmet_qty=max(ZERO, velocity - opening),
            )
        )
    return curve


def reorder_quantity(curve: list[ForecastPoint], velocity: Decimal, policy: ListingPolicy) -> int:
    cumulative_receipts = 0
    projected_stock = curve[policy.lead].closing_qty
    gap = velocity * policy.buffer - projected_stock
    for point in curve[policy.lead + 1 : policy.lead + policy.cover + 1]:
        cumulative_receipts += point.receipts
        gap = max(
            gap,
            velocity * (point.day - policy.lead + policy.buffer)
            - projected_stock
            - cumulative_receipts,
        )
    if gap <= ZERO:
        return 0
    return ceil(max(gap, Decimal(policy.moq)) / policy.pack) * policy.pack


def estimate_impact(rows: Sequence[SaleDay], end: date, unmet: Decimal):
    valid = [
        row
        for row in rows
        if end - timedelta(days=29) <= row.day <= end and row.finalized and row.units > 0
    ]
    units = sum(row.units for row in valid)
    if not units:
        return None, None
    net = sum(row.realized_net for row in valid)
    revenue = unmet * net / units
    if any(None in (row.cogs, row.fees, row.fulfillment, row.ads) for row in valid):
        return revenue, None
    costs = sum(row.cogs + row.fees + row.fulfillment + row.ads for row in valid)
    return revenue, unmet * (net - costs) / units


def evaluate_inventory(
    item: ForecastInput,
    as_of: datetime,
    inventory: InventoryParams,
    stale: StaleParams,
    *,
    inventory_enabled: bool = True,
    rule_version: int = 0,
    stale_rule_version: int = 0,
) -> InventoryResult:
    as_of = utc(as_of)
    zone = ZoneInfo(item.timezone)
    end = last_closed_date(as_of, item.timezone)
    today = end + timedelta(days=1)
    stock = item.stock
    observed = stock.observed_at if stock is not None else None
    available = stock.available if stock is not None and observed <= as_of else None
    latest_sale = max(
        (row.day for row in item.rows if row.finalized and row.day <= end), default=None
    )
    watermark = (
        datetime.combine(latest_sale + timedelta(days=1), time.min, tzinfo=zone).astimezone(UTC)
        if latest_sale is not None
        else None
    )
    stock_age = freshness(item.inventory_supported, observed, as_of, stale.stale_hours)
    sales_age = freshness(item.sales_supported, watermark, as_of, stale.stale_hours)
    demand = demand_windows(item.rows, end, inventory)
    scheduled, receipts = prepare_receipts(item.receipts, today)

    reasons = [
        f"{prefix}_{age}"
        for prefix, age in (("INVENTORY", stock_age), ("SALES", sales_age))
        if age != "FRESH"
    ]
    if demand.confidence != "STANDARD":
        reasons.append(demand.confidence)
    reasons.extend(sorted({receipt.reason for receipt in receipts if receipt.reason is not None}))
    if not inventory_enabled:
        reasons.append("RULE_DISABLED")
    velocity = demand.velocity if item.sales_supported else None
    dos = Decimal(available) / velocity if available is not None and velocity else None

    curve = []
    shortage = breach = recommendation = expedite = signed_at_lead = revenue = contribution = None
    risk = Risk.UNKNOWN
    policy = item.policy
    if stock_age == sales_age == "FRESH" and velocity is not None:
        curve = project(today, available, velocity, scheduled)
        if velocity > ZERO:
            shortage = (
                0
                if available == 0
                else next(
                    (point.day for point in curve if point.unmet_qty > ZERO),
                    None,
                )
            )
            if shortage is None:
                reasons.append("HORIZON_LIMIT")
            breach = next(
                (point.day for point in curve if point.closing_qty <= velocity * policy.buffer),
                None,
            )
            expedite = shortage is not None and shortage <= policy.lead
            if expedite:
                risk = Risk.CRITICAL
            elif (shortage is not None and shortage <= policy.lead + policy.buffer) or (
                breach is not None and breach < policy.lead
            ):
                risk = Risk.WARNING
            else:
                risk = Risk.HEALTHY
            recommendation = reorder_quantity(curve, velocity, policy)
            signed_at_lead = (
                Decimal(available + sum(point.receipts for point in curve[: policy.lead + 1]))
                - velocity * policy.lead
            )
            if shortage:
                revenue, contribution = estimate_impact(item.rows, end, curve[shortage].unmet_qty)
        else:
            reasons.append("NO_DEMAND")
            risk, recommendation, expedite = Risk.HEALTHY, 0, False
    if not inventory_enabled:
        risk = Risk.UNKNOWN

    if "STALE" in (stock_age, sales_age):
        quality = "STALE"
    elif risk == Risk.UNKNOWN:
        quality = "UNKNOWN"
    elif demand.confidence == "LOW_CONFIDENCE" or any(not receipt.included for receipt in receipts):
        quality = "PARTIAL"
    else:
        quality = "COMPLETE"
    evidence = InventoryEvidence(
        as_of=as_of,
        timezone=item.timezone,
        closed_through=end,
        eligible_days_7=demand.days_7,
        eligible_days_30=demand.days_30,
        avg_7=demand.avg_7,
        avg_30=demand.avg_30,
        confidence=demand.confidence,
        velocity=velocity,
        available_qty=available,
        snapshot_at=observed,
        sales_watermark=watermark,
        lead_time_days=policy.lead,
        safety_buffer_days=policy.buffer,
        target_cover_days=policy.cover,
        min_order_qty=policy.moq,
        pack_size=policy.pack,
        min_days_7=inventory.min_days_7,
        min_days_30=inventory.min_days_30,
        stale_hours=stale.stale_hours,
        rule_version=rule_version,
        stale_rule_version=stale_rule_version,
        reorder_qty=recommendation,
        expedite=expedite,
        signed_stock_at_lead=signed_at_lead,
        assumptions=[
            "Day zero opening and closing quantities use the current snapshot.",
            "Future confirmed receipts arrive before demand. Lost demand does not carry forward.",
            "Revenue exposure estimates unmet units on the first full projected shortage day.",
        ],
    )
    return InventoryResult(
        stock=available,
        velocity=velocity,
        dos=dos,
        shortage=shortage,
        buffer_breach=breach,
        lead=policy.lead,
        reorder=recommendation,
        expedite=expedite,
        risk=risk,
        quality=Quality(
            status=quality,
            reasons=reasons,
            as_of=as_of,
            coverage_percent=round(demand.days_30 / 30 * 100) if item.sales_supported else None,
        ),
        forecast=Forecast(
            curve=curve,
            receipts=receipts,
            evidence=evidence,
            revenue_at_risk=revenue,
            contribution_at_risk=contribution,
            currency=item.currency,
        ),
        inventory_freshness=stock_age,
        sales_freshness=sales_age,
    )
