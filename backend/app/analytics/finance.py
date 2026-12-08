from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import date, timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel

CURRENCIES = ("USD", "EUR", "ILS", "CAD", "GBP")
MONEY_FIELDS = ("net_revenue", "contribution_profit", "ad_spend", "ad_revenue")
COUNT_FIELDS = ("orders", "sessions", "returns_count", "units_sold")
RATIOS = {
    "contribution_margin_pct": ("contribution_profit", "net_revenue", 100),
    "roas": ("ad_revenue", "ad_spend", 1),
    "acos_pct": ("ad_spend", "ad_revenue", 100),
    "tacos_pct": ("ad_spend", "net_revenue", 100),
    "conversion": ("orders", "sessions", 1),
    "returns_rate": ("returns_count", "units_sold", 1),
}


def snapshot_day(row, capabilities):
    sales = capabilities.get("SALES", False)
    ads = capabilities.get("ADS", False)
    revenue = (
        row.gross_revenue_ex_tax - row.discounts_ex_tax - row.refunds_ex_tax if sales else None
    )
    spend = row.ad_spend if ads else None
    costs = (row.cogs_net, row.marketplace_fees, row.fulfillment_cost, spend)
    profit = (
        revenue - sum(costs)
        if revenue is not None and all(cost is not None for cost in costs)
        else None
    )
    return {
        "date": row.business_date.isoformat(),
        "currency": row.currency,
        "net_revenue": str(revenue) if revenue is not None else None,
        "contribution_profit": str(profit) if profit is not None else None,
        "ad_spend": str(spend) if spend is not None else None,
        "ad_revenue": str(row.ad_revenue) if ads and row.ad_revenue is not None else None,
        **{field: getattr(row, field) if sales else None for field in COUNT_FIELDS},
    }


class FxBook:
    def __init__(self, entries):
        self.pairs = defaultdict(list)
        for day, origin, destination, rate in entries:
            self.pairs[origin, destination].append((day, Decimal(rate)))
        for points in self.pairs.values():
            points.sort()

    def rate(self, day, origin, destination):
        if origin == destination:
            return Decimal(1)
        points = self.pairs.get((origin, destination), [])
        index = bisect_right(points, (day, Decimal("Infinity"))) - 1
        if index >= 0:
            quoted, rate = points[index]
            if date.fromisoformat(day) - date.fromisoformat(quoted) <= timedelta(days=7):
                return rate
        return None


class Metric(BaseModel):
    value: Decimal | None
    reason: Literal["MISSING_INPUT", "MISSING_FX", "ZERO_DENOMINATOR"] | None = None
    available: int
    expected: int


class FinanceMetrics(BaseModel):
    net_revenue: Metric
    contribution_profit: Metric
    ad_spend: Metric
    ad_revenue: Metric
    contribution_margin_pct: Metric
    roas: Metric
    acos_pct: Metric
    tacos_pct: Metric
    conversion: Metric
    returns_rate: Metric


class FinancePoint(FinanceMetrics):
    business_date: date


class FinanceReport(BaseModel):
    currency: str
    days: Literal[7, 30]
    status: Literal["COMPLETE", "PARTIAL", "UNKNOWN"]
    excluded_fx: dict[str, int]
    totals: FinanceMetrics
    series: list[FinancePoint]


class Exposure(BaseModel):
    kind: str
    currency: str
    amount: Decimal | None
    incidents: int
    unavailable: int
    excluded_fx: dict[str, int]


def metric_values(rows):
    def metric(top, bottom=None, scale=1):
        money = top in MONEY_FIELDS
        eligible = [row for row, rate in rows if not money or rate is not None]
        pairs = [(row.get(top), row.get(bottom) if bottom else 1) for row in eligible]
        count = sum(a is not None and b is not None for a, b in pairs)
        value = None
        reason = "MISSING_INPUT"
        if rows and not eligible:
            reason = "MISSING_FX"
        elif eligible and count == len(eligible):
            if bottom is None:
                value, reason = sum(a for a, _ in pairs), None
            elif (denominator := sum(b for _, b in pairs)) > 0:
                value, reason = scale * Decimal(sum(a for a, _ in pairs)) / denominator, None
            else:
                reason = "ZERO_DENOMINATOR"
        return Metric(value=value, reason=reason, available=count, expected=len(rows))

    return {
        **{field: metric(field) for field in MONEY_FIELDS},
        **{name: metric(*parts) for name, parts in RATIOS.items()},
    }


def finance_report(snapshots, currency, days: Literal[7, 30]):
    by_day = defaultdict(list)
    excluded = Counter()
    for snapshot, rates in snapshots:
        if snapshot is None:
            continue
        end = date.fromisoformat(snapshot["closed_through"])
        rows = {row["date"]: row for row in snapshot["rows"]}
        for offset in range(days):
            day = (end - timedelta(days=offset)).isoformat()
            row = rows.get(day)
            if row is None:
                by_day[day].append(({}, Decimal(1)))
                continue
            rate = rates.rate(day, row["currency"], currency)
            if rate is None:
                excluded[row["currency"]] += 1
            converted = {
                **row,
                **{
                    field: Decimal(row[field]) * rate
                    if row[field] is not None and rate is not None
                    else None
                    for field in MONEY_FIELDS
                },
            }
            by_day[day].append((converted, rate))

    totals = metric_values([item for day in sorted(by_day) for item in by_day[day]])
    missing_snapshots = any(snapshot is None for snapshot, _ in snapshots)
    status = (
        "UNKNOWN"
        if not by_day
        else (
            "PARTIAL"
            if excluded
            or missing_snapshots
            or any(metric.available < metric.expected for metric in totals.values())
            else "COMPLETE"
        )
    )
    return FinanceReport(
        currency=currency,
        days=days,
        status=status,
        excluded_fx=dict(excluded),
        totals=FinanceMetrics(**totals),
        series=[
            FinancePoint(business_date=day, **metric_values(rows))
            for day, rows in sorted(by_day.items())
        ],
    )
