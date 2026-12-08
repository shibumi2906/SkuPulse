from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.analytics.anomalies import evaluate_anomaly
from app.analytics.finance import FxBook, finance_report, snapshot_day
from app.analytics.rules import effective
from app.domain.inventory import RuleType

DAY = date(2026, 12, 5)
NOW = datetime(2026, 12, 6, 8, tzinfo=UTC)
CAPABILITIES = {"ADS": True, "SALES": True}


def row(day=DAY, **changes):
    return SimpleNamespace(
        **{
            "id": uuid4(),
            "business_date": day,
            "currency": "USD",
            "gross_revenue_ex_tax": Decimal(1000),
            "discounts_ex_tax": Decimal(50),
            "refunds_ex_tax": Decimal(100),
            "cogs_net": Decimal(300),
            "marketplace_fees": Decimal(100),
            "fulfillment_cost": Decimal(50),
            "ad_spend": Decimal(100),
            "ad_revenue": Decimal(400),
            "orders": 10,
            "sessions": 200,
            "returns_count": 2,
            "units_sold": 25,
            **changes,
        }
    )


def report(observation, rates=None, currency="USD", capabilities=CAPABILITIES):
    original = snapshot_day(observation, capabilities)
    return finance_report(
        [({"closed_through": DAY.isoformat(), "rows": [original]}, rates or FxBook([]))],
        currency,
        7,
    )


def test_daily_formulas_and_missing_values():
    point = report(row()).series[-1]
    assert point.net_revenue.value == 850
    assert point.contribution_profit.value == 300
    assert point.roas.value == 4 and point.acos_pct.value == 25
    assert point.tacos_pct.value == Decimal(10000) / 850
    assert point.contribution_margin_pct.value == Decimal(30000) / 850
    assert point.conversion.value == Decimal(".05")
    assert point.returns_rate.value == Decimal(".08")
    absent = report(row(cogs_net=None, ad_revenue=0, sessions=0)).series[-1]
    assert absent.contribution_profit.reason == "MISSING_INPUT"
    assert absent.acos_pct.reason == absent.conversion.reason == "ZERO_DENOMINATOR"
    assert report(row(), capabilities={"SALES": True}).series[-1].ad_spend.value is None
    assert report(row()).series[0].net_revenue.value is None


def test_ratio_of_sums_and_partial_fx():
    rates = FxBook(
        [
            ("2026-11-28", "EUR", "USD", "2"),
            ("2026-12-06", "EUR", "USD", "10"),
            ("2026-12-05", "GBP", "EUR", "3"),
            ("2026-12-05", "EUR", "CAD", "4"),
        ]
    )
    assert rates.rate("2026-12-05", "EUR", "USD") == 2
    assert rates.rate("2026-12-06", "EUR", "USD") == 10
    assert rates.rate("2026-11-27", "EUR", "USD") is None
    assert rates.rate("2026-12-14", "EUR", "USD") is None
    assert rates.rate("2026-12-05", "GBP", "USD") is None
    observations = [
        row(),
        row(currency="EUR", ad_spend=Decimal(40), ad_revenue=Decimal(100)),
        row(currency="GBP"),
    ]
    snapshots = [
        ({"closed_through": DAY.isoformat(), "rows": [snapshot_day(item, CAPABILITIES)]}, rates)
        for item in observations
    ]
    result = finance_report(snapshots, "USD", 7)
    current = result.series[-1]
    assert result.status == "PARTIAL" and result.excluded_fx == {"GBP": 1}
    assert current.net_revenue.value == 2550
    assert current.acos_pct.value == 30
    assert current.acos_pct.available == 2 and current.acos_pct.expected == 3
    assert current.conversion.available == 3


@pytest.mark.parametrize(
    ("kind", "previous", "changes", "severity"),
    [
        (
            RuleType.ADS_ACOS,
            {"ad_spend": Decimal(180), "ad_revenue": Decimal(1000)},
            {"ad_spend": Decimal(470)},
            "CRITICAL",
        ),
        (RuleType.SALES_CONVERSION, {"orders": 20}, {"orders": 12}, "WARNING"),
        (RuleType.SALES_RETURNS, {"returns_count": 0}, {"returns_count": 2}, "WARNING"),
    ],
)
def test_anomaly_changing_observations(kind, previous, changes, severity):
    listing_id = uuid4()
    account = SimpleNamespace(id=uuid4(), timezone="America/Los_Angeles", capabilities=CAPABILITIES)
    config = effective(kind, {}, 36)
    baseline = [row(DAY - timedelta(days=offset), **previous) for offset in range(14, 0, -1)]
    current = row(**{**previous, **changes})
    result = evaluate_anomaly(kind, config, account, listing_id, [*baseline, current], NOW, 36)
    assert result.condition == "TRUE" and result.severity == severity
    assert result.evidence["baseline_count"] == 14 and result.evidence["z_score"] is None
    if kind == RuleType.ADS_ACOS:
        assert Decimal(result.evidence["baseline_pct"]) == 18
        assert Decimal(result.evidence["current_pct"]) == 47
        assert result.impact_amount == 290
    else:
        assert result.impact_amount is None
    assert (
        evaluate_anomaly(
            kind, config, account, listing_id, [*baseline, row(**previous)], NOW, 36
        ).condition
        == "FALSE"
    )
    assert (
        evaluate_anomaly(
            kind, config, account, listing_id, [*baseline[:9], current], NOW, 36
        ).condition
        == "UNKNOWN"
    )
    assert (
        evaluate_anomaly(
            kind, config, account, listing_id, [*baseline, current], NOW + timedelta(hours=37), 36
        ).condition
        == "UNKNOWN"
    )
    account.capabilities = {}
    assert evaluate_anomaly(
        kind, config, account, listing_id, [*baseline, current], NOW, 36
    ).evidence["quality_reasons"] == ["UNSUPPORTED"]


def test_identical_repeating_ratios_have_zero_population_deviation():
    account = SimpleNamespace(id=uuid4(), timezone="America/Los_Angeles", capabilities=CAPABILITIES)
    kind = RuleType.SALES_CONVERSION
    baseline = [
        row(DAY - timedelta(days=offset), orders=100, sessions=300) for offset in range(14, 0, -1)
    ]
    result = evaluate_anomaly(
        kind,
        effective(kind, {}, 36),
        account,
        uuid4(),
        [*baseline, row(orders=40, sessions=300)],
        NOW,
        36,
    )
    assert result.condition == "TRUE" and result.evidence["z_score"] is None


def test_nonzero_deviation_and_revenue_guard():
    account = SimpleNamespace(id=uuid4(), timezone="America/Los_Angeles", capabilities=CAPABILITIES)
    kind = RuleType.ADS_ACOS
    config = effective(kind, {}, 36)
    baseline = [
        row(
            DAY - timedelta(days=offset),
            ad_spend=Decimal(50 if offset % 2 else 310),
            ad_revenue=Decimal(1000),
        )
        for offset in range(14, 0, -1)
    ]
    for spend, revenue, condition in [
        (280, 1000, "FALSE"),
        (470, 1200, "FALSE"),
        (470, 1000, "TRUE"),
        (470, 0, "UNKNOWN"),
    ]:
        current = row(ad_spend=Decimal(spend), ad_revenue=Decimal(revenue))
        result = evaluate_anomaly(kind, config, account, uuid4(), [*baseline, current], NOW, 36)
        assert result.condition == condition
