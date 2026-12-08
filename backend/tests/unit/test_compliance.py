from datetime import UTC, date, datetime
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from app.analytics.compliance import evaluate_fees, evaluate_price
from app.analytics.rules import effective
from app.domain.inventory import RuleType
from app.intelligence.contracts import incident_evidence
from app.intelligence.grounding import mock_suggestion, render

NOW = datetime(2026, 12, 6, 8, tzinfo=UTC)
DAY = date(2026, 12, 6)


def account(**capabilities):
    return SimpleNamespace(id=uuid4(), currency="USD", capabilities=capabilities)


def test_map_and_offer_comparability():
    listing = SimpleNamespace(id=uuid4(), map_currency="USD", map_price=Decimal(100))
    owner = account(PRICING=True, FEATURED_OFFER=True)
    current = SimpleNamespace(
        id=uuid4(),
        observed_at=NOW,
        currency="USD",
        comparable_offer_price=Decimal(99),
        has_buy_box=False,
    )
    previous = SimpleNamespace(id=uuid4(), has_buy_box=True)
    forecast = SimpleNamespace(velocity=None)

    def evaluate(kind, snapshots, active=False):
        return evaluate_price(
            kind, effective(kind, {}, 36), listing, owner, snapshots, active, forecast, [], NOW, 36
        )

    assert evaluate(RuleType.PRICE_MAP, [current]).condition == "TRUE"
    current.currency = "EUR"
    assert evaluate(RuleType.PRICE_MAP, [current]).condition == "UNKNOWN"
    assert evaluate(RuleType.OFFER_LOST, [current]).condition == "UNKNOWN"
    assert evaluate(RuleType.OFFER_LOST, [current, previous]).severity == "CRITICAL"
    previous.has_buy_box = False
    assert evaluate(RuleType.OFFER_LOST, [current, previous], active=True).condition == "TRUE"
    current.has_buy_box = True
    assert evaluate(RuleType.OFFER_LOST, [current], active=True).condition == "FALSE"


def test_fee_event_threshold_penalty_and_grounding():
    listing = SimpleNamespace(id=uuid4())
    owner = account(FEES=True)
    fee = SimpleNamespace(
        id=uuid4(),
        business_date=DAY,
        type="FEE",
        external_event_id="F-1",
        expected_amount=Decimal(1000),
        actual_amount=Decimal(1050),
        currency="USD",
        order_ref="ORDER-1",
    )

    def evaluate(kind):
        return evaluate_fees(kind, effective(kind, {}, 36), listing, owner, [fee], NOW, DAY)[0]

    assert evaluate(RuleType.FEE_VARIANCE).condition == "FALSE"
    fee.actual_amount = Decimal(1120)
    result = evaluate(RuleType.FEE_VARIANCE)
    assert result.event_key == "F-1" and result.impact_amount == 120
    assert result.impact_kind == "ACTUAL_CHARGE_VARIANCE" and result.severity == "CRITICAL"
    item = SimpleNamespace(
        rule_type=result.rule_type,
        evidence=result.evidence,
        workspace_id=uuid4(),
        listing_id=listing.id,
    )
    evidence = incident_evidence(item)
    draft = render(evidence, mock_suggestion(evidence)).draft
    assert draft.kind == "FEE_DISPUTE" and "1120 USD" in draft.body and "ORDER-1" in draft.body
    item.evidence["order_ref"] = None
    unverified = incident_evidence(item)
    assert render(unverified, mock_suggestion(unverified)).draft is None
    fee.type = "PENALTY"
    assert evaluate(RuleType.SLA_PENALTY).condition == "UNKNOWN"
    owner.capabilities["PENALTIES"] = True
    assert evaluate(RuleType.SLA_PENALTY).impact_kind == "CONFIRMED_CHARGE"
    fee.actual_amount = Decimal(0)
    assert evaluate(RuleType.SLA_PENALTY).condition == "FALSE"
