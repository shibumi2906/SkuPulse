from collections import defaultdict
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.analytics.inventory import estimate_impact, freshness
from app.domain.incidents import BusinessState
from app.domain.inventory import RuleResult, RuleType
from app.models.catalog import FeeEvent, InventorySnapshot
from app.models.incidents import Incident

PRICE_CAPABILITIES = {
    RuleType.PRICE_MAP: "PRICING",
    RuleType.OFFER_LOST: "FEATURED_OFFER",
}
FEE_CAPABILITIES = {
    RuleType.FEE_VARIANCE: "FEES",
    RuleType.SLA_PENALTY: "PENALTIES",
}


class ComplianceParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FeeVarianceParams(ComplianceParams):
    variance_pct: Decimal = Field(default=Decimal(5), ge=0)
    critical_excess: Decimal = Field(default=Decimal(100), ge=0)


async def compliance_sources(db, workspace_id, ids, as_of, through):
    snapshots, fees = defaultdict(list), defaultdict(list)
    newest = (
        select(
            InventorySnapshot.id,
            func.row_number()
            .over(
                partition_by=InventorySnapshot.listing_id,
                order_by=InventorySnapshot.observed_at.desc(),
            )
            .label("rank"),
        )
        .where(
            InventorySnapshot.workspace_id == workspace_id,
            InventorySnapshot.listing_id.in_(ids),
            InventorySnapshot.observed_at <= as_of,
        )
        .subquery()
    )
    for row in await db.scalars(
        select(InventorySnapshot)
        .join(newest, newest.c.id == InventorySnapshot.id)
        .where(newest.c.rank <= 2)
        .order_by(newest.c.rank)
    ):
        snapshots[row.listing_id].append(row)
    for row in await db.scalars(
        select(FeeEvent)
        .where(
            FeeEvent.workspace_id == workspace_id,
            FeeEvent.listing_id.in_(ids),
            FeeEvent.business_date <= through,
        )
        .order_by(FeeEvent.id)
    ):
        fees[row.listing_id].append(row)
    active_offers = set(
        await db.scalars(
            select(Incident.listing_id).where(
                Incident.workspace_id == workspace_id,
                Incident.listing_id.in_(ids),
                Incident.rule_type == RuleType.OFFER_LOST,
                Incident.business_state == BusinessState.ACTIVE,
            )
        )
    )
    return snapshots, fees, active_offers


def result_for(kind, rule, listing, account, as_of):
    return RuleResult(
        rule_type=kind,
        account_id=account.id,
        listing_id=listing.id,
        condition="UNKNOWN",
        version=rule.version,
        evaluated_at=as_of,
    )


def evaluate_price(kind, rule, listing, account, snapshots, active, forecast, sales, as_of, hours):
    result = result_for(kind, rule, listing, account, as_of)
    current = snapshots[0] if snapshots else None
    age = freshness(
        account.capabilities.get(PRICE_CAPABILITIES[kind], False),
        current.observed_at if current else None,
        as_of,
        hours,
    )
    result.evidence["quality_reasons"] = [age] if age != "FRESH" else []
    if age != "FRESH":
        return result
    result.evidence.update(
        snapshot_id=str(current.id),
        observation_key=str(current.id),
        snapshot_at=current.observed_at.isoformat(),
        original_currency=current.currency,
    )
    if kind == RuleType.PRICE_MAP:
        price = current.comparable_offer_price
        result.evidence.update(
            comparable_offer_price=str(price) if price is not None else None,
            map_price=str(listing.map_price) if listing.map_price is not None else None,
            map_currency=listing.map_currency,
            observation="Observed advertised price policy deviation",
        )
        if price is None or listing.map_price is None or listing.map_currency != current.currency:
            result.evidence["quality_reasons"] = ["NO_COMPARABLE_MAP_PRICE"]
            return result
        result.condition = "TRUE" if price < listing.map_price else "FALSE"
        result.severity = "WARNING" if result.condition == "TRUE" else None
        return result

    previous = snapshots[1] if len(snapshots) > 1 else None
    result.evidence.update(
        has_buy_box=current.has_buy_box,
        previous_snapshot_id=str(previous.id) if previous else None,
        previous_has_buy_box=previous.has_buy_box if previous else None,
    )
    if current.has_buy_box is None:
        result.evidence["quality_reasons"] = ["MISSING_FEATURED_OFFER"]
    elif current.has_buy_box:
        result.condition = "FALSE"
    elif active or (previous is not None and previous.has_buy_box is True):
        result.condition, result.severity = "TRUE", "CRITICAL"
        result.impact_kind, result.currency = "REVENUE_AT_RISK", account.currency
        result.evidence["assumptions"] = ["All expected daily sales are exposed"]
        if forecast.velocity is not None and forecast.sales_freshness == "FRESH":
            result.impact_amount, _ = estimate_impact(
                sales, forecast.forecast.evidence.closed_through, forecast.velocity
            )
    else:
        result.evidence["quality_reasons"] = ["NO_CONFIRMED_OFFER_TRANSITION"]
    return result


def evaluate_fees(kind, rule, listing, account, fees, as_of, business_date):
    capability = FEE_CAPABILITIES[kind]
    if not account.capabilities.get(capability, False):
        result = result_for(kind, rule, listing, account, as_of)
        result.evidence["quality_reasons"] = ["UNSUPPORTED"]
        return [result]
    outcomes = []
    for fee in fees:
        if fee.business_date > business_date or (fee.type == "PENALTY") != (
            kind == RuleType.SLA_PENALTY
        ):
            continue
        result = result_for(kind, rule, listing, account, as_of)
        actual, expected = fee.actual_amount, fee.expected_amount
        result.event_key = fee.external_event_id
        result.evidence = {
            "fee_observation_id": str(fee.id),
            "external_event_id": fee.external_event_id,
            "observation_key": str(fee.id),
            "business_date": fee.business_date.isoformat(),
            "actual_amount": str(actual),
            "expected_amount": str(expected) if expected is not None else None,
            "original_currency": fee.currency,
            "order_ref": fee.order_ref,
            "quality_reasons": [],
        }
        if kind == RuleType.SLA_PENALTY:
            result.condition = "TRUE" if actual > 0 else "FALSE"
            if result.condition == "TRUE":
                result.impact_kind, result.impact_amount = "CONFIRMED_CHARGE", actual
                result.severity, result.currency = "CRITICAL", fee.currency
        elif expected is None or expected <= 0 or fee.currency != account.currency:
            result.evidence["quality_reasons"] = ["NO_COMPARABLE_EXPECTED_FEE"]
        else:
            excess = actual - expected
            result.evidence["variance_pct"] = str(excess * 100 / expected)
            result.condition = (
                "TRUE" if excess * 100 > expected * rule.params.variance_pct else "FALSE"
            )
            if result.condition == "TRUE":
                result.impact_kind, result.impact_amount = "ACTUAL_CHARGE_VARIANCE", excess
                result.severity = "CRITICAL" if excess >= rule.params.critical_excess else "WARNING"
                result.currency = fee.currency
        outcomes.append(result)
    return outcomes
