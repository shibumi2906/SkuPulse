from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from app.analytics.inventory import freshness
from app.domain.inventory import RuleResult, RuleType

INPUTS = {
    RuleType.ADS_ACOS: ("ad_spend", "ad_revenue", "ADS"),
    RuleType.SALES_CONVERSION: ("orders", "sessions", "SALES"),
    RuleType.SALES_RETURNS: ("returns_count", "units_sold", "SALES"),
}


def watermark(day, timezone):
    return (
        datetime.combine(day + timedelta(days=1), time.min, tzinfo=ZoneInfo(timezone)).astimezone(
            UTC
        )
        if day is not None
        else None
    )


def ratio(row, numerator, denominator):
    top, bottom = getattr(row, numerator), getattr(row, denominator)
    if top is None or bottom is None or bottom <= 0:
        return None
    return Decimal(top) * 100 / Decimal(bottom)


def detect(kind, params, row, value, mean, z, baseline_rows):
    if kind == RuleType.SALES_CONVERSION:
        return (
            value * 100 <= mean * params.max_baseline_pct
            and mean - value >= params.points
            and row.sessions >= params.min_sessions
            and (z is None or z <= -params.z_score)
        )
    minimum_met = (
        row.units_sold >= params.min_units
        if kind == RuleType.SALES_RETURNS
        else (
            row.ad_spend >= params.min_spend
            and row.ad_revenue * 100
            <= sum(item.ad_revenue for item in baseline_rows)
            / len(baseline_rows)
            * params.max_revenue_pct
        )
    )
    return (
        (value - mean) * 100 >= mean * params.relative_pct
        and value - mean >= params.points
        and value > mean
        and minimum_met
        and (z is None or z >= params.z_score)
    )


def evaluate_anomaly(kind, rule, account, listing_id, rows, as_of, stale_hours):
    numerator, denominator, capability = INPUTS[kind]
    result = RuleResult(
        rule_type=kind,
        account_id=account.id,
        listing_id=listing_id,
        condition="UNKNOWN",
        evaluated_at=as_of,
        version=rule.version,
        evidence={"thresholds": rule.params.model_dump(mode="json")},
    )
    if not account.capabilities.get(capability, False):
        result.evidence["quality_reasons"] = ["UNSUPPORTED"]
        return result
    if not rows:
        result.evidence["quality_reasons"] = ["MISSING_FINALIZED_OBSERVATION"]
        return result

    current = rows[-1]
    day = current.business_date
    result.evidence.update(
        business_date=day.isoformat(),
        observation_key=day.isoformat(),
        observation_id=str(current.id),
        current_numerator=str(getattr(current, numerator))
        if getattr(current, numerator) is not None
        else None,
        current_denominator=str(getattr(current, denominator))
        if getattr(current, denominator) is not None
        else None,
        original_currency=current.currency,
    )
    if freshness(True, watermark(day, account.timezone), as_of, stale_hours) != "FRESH":
        result.evidence["quality_reasons"] = ["STALE"]
        return result
    value = ratio(current, numerator, denominator)
    if value is None:
        bottom = getattr(current, denominator)
        result.evidence["quality_reasons"] = [
            "ZERO_DENOMINATOR" if bottom is not None and bottom <= 0 else "MISSING_INPUT"
        ]
        return result

    observations = [
        (row, ratio(row, numerator, denominator))
        for row in rows[:-1]
        if row.business_date >= day - timedelta(days=14)
        and (kind != RuleType.ADS_ACOS or row.currency == current.currency)
    ]
    complete = [(row, metric) for row, metric in observations if metric is not None]
    count = len(complete)
    result.evidence.update(
        current_pct=str(value),
        baseline_count=count,
        baseline_observation_ids=[str(row.id) for row, _ in complete],
    )
    if count < rule.params.min_baseline_days:
        result.evidence["quality_reasons"] = ["INSUFFICIENT_BASELINE"]
        return result
    origin = complete[0][1]
    deviations = [metric - origin for _, metric in complete]
    average_deviation = sum(deviations) / count
    mean = origin + average_deviation
    sigma = (sum((delta - average_deviation) ** 2 for delta in deviations) / count).sqrt()
    z = ((value - origin) - average_deviation) / sigma if sigma else None
    relative = 100 * (value - mean) / mean if mean else None
    result.evidence.update(
        baseline_pct=str(mean),
        delta_points=str(value - mean),
        relative_pct=str(relative) if relative is not None else None,
        population_sigma=str(sigma),
        z_score=str(z) if z is not None else None,
        quality_reasons=[],
    )
    baseline_rows = [row for row, _ in complete]
    if kind == RuleType.ADS_ACOS:
        result.evidence["baseline_ad_revenue"] = str(
            sum(row.ad_revenue for row in baseline_rows) / count
        )
    flagged = detect(kind, rule.params, current, value, mean, z, baseline_rows)
    result.condition = "TRUE" if flagged else "FALSE"
    if flagged:
        result.severity = "WARNING"
        if kind == RuleType.ADS_ACOS:
            excess = max(Decimal(0), current.ad_spend - mean / 100 * current.ad_revenue)
            result.impact_kind = "EXCESS_AD_SPEND"
            result.impact_amount = excess
            result.currency = current.currency
            if excess >= rule.params.critical_excess:
                result.severity = "CRITICAL"
    return result
