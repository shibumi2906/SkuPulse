from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal, Protocol
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.domain.incidents import canonical_hash

PROMPT_VERSION = "operations-v3"
ProviderName = Literal["mock", "openai", "gemini"]
AnalysisStatus = Literal["PENDING", "READY", "FALLBACK", "FAILED"]
ActionType = Literal[
    "REVIEW", "EXPEDITE", "REORDER", "CHECK_ADS", "CHECK_FEES", "CHECK_OFFER", "REQUEST_DATA"
]
EvidenceRef = Literal[
    "stock",
    "velocity",
    "shortage",
    "lead",
    "reorder",
    "arrival",
    "freshness",
    "scope",
    "charge",
    "expected_charge",
    "order_ref",
    "current_rate",
    "baseline_rate",
]
Refs = Annotated[list[EvidenceRef], Field(min_length=1, max_length=8)]
HypothesisCode = Literal["RESTOCK_TIMING", "MISSING_OBSERVATIONS", "ADS_MIX"]
LimitationCode = Literal["FORECAST_ESTIMATE", "VERIFY_AVAILABILITY", "CHECK_FEED", "OBSERVATIONAL"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class SuggestedAction(StrictModel):
    action_type: ActionType
    evidence_ids: Refs


class SuggestedHypothesis(StrictModel):
    code: HypothesisCode
    evidence_ids: Refs


class Suggestion(StrictModel):
    facts: list[EvidenceRef] = Field(min_length=1, max_length=10)
    hypotheses: list[SuggestedHypothesis] = Field(max_length=5)
    recommended_actions: list[SuggestedAction] = Field(min_length=1, max_length=5)
    draft: Literal["PO_REQUEST", "FEE_DISPUTE"] | None
    limitations: list[LimitationCode] = Field(max_length=5)


class Fact(StrictModel):
    evidence_id: EvidenceRef
    explanation: str = Field(max_length=300)


class Hypothesis(StrictModel):
    description: str = Field(max_length=300)
    evidence_ids: Refs
    confidence: Literal["LOW", "MEDIUM", "HIGH"]
    missing_data: list[str] = Field(max_length=5)


class Recommendation(SuggestedAction):
    explanation: str = Field(max_length=300)


class Draft(StrictModel):
    kind: Literal["PO_REQUEST", "FEE_DISPUTE"]
    subject: str = Field(max_length=150)
    body: str = Field(max_length=2000)
    evidence_ids: Refs


class AnalysisOutput(StrictModel):
    facts: list[Fact] = Field(min_length=1, max_length=10)
    hypotheses: list[Hypothesis] = Field(max_length=5)
    recommended_actions: list[Recommendation] = Field(min_length=1, max_length=5)
    draft: Draft | None
    limitations: list[Annotated[str, Field(max_length=200)]] = Field(max_length=5)


class DigestEntry(StrictModel):
    incident_id: Annotated[UUID, Field(strict=False)]
    evidence_ids: Refs
    headline: str
    explanation: str
    recommended_action: str


class Provider(Protocol):
    name: ProviderName
    model: str

    async def generate(
        self, task: str, evidence: dict, schema: dict, request_id: str
    ) -> Suggestion: ...


def incident_evidence(incident) -> dict:
    source = incident.evidence
    values: dict = {"scope": incident.rule_type.value}
    for key, field in {
        "stock": "available_qty",
        "shortage": "first_shortage_day",
        "lead": "lead_time_days",
        "reorder": "reorder_qty",
    }.items():
        value = source.get(field)
        if type(value) is int and 0 <= value <= 2_147_483_647:
            values[key] = value
    try:
        velocity = Decimal(str(source.get("velocity"))[:80])
        if velocity.is_finite() and 0 <= velocity <= 2_147_483_647:
            values["velocity"] = f"{velocity:.1f}"
    except InvalidOperation:
        pass
    if incident.rule_type == "DATA_STALE":
        values["freshness"] = (
            source.get("dataset")
            if source.get("dataset") in ("inventory", "daily_metrics", "ads")
            else "required data"
        )
    if incident.rule_type in ("ADS_ACOS", "SALES_CONVERSION", "SALES_RETURNS"):
        for key, field in (("current_rate", "current_pct"), ("baseline_rate", "baseline_pct")):
            try:
                rate = Decimal(str(source.get(field))[:80])
                if rate.is_finite() and 0 <= rate <= 2_147_483_647:
                    values[key] = f"{rate:.2f}"
            except InvalidOperation:
                pass
    if incident.rule_type in ("FEE_VARIANCE", "SLA_PENALTY"):
        currency = source.get("original_currency")
        for key, field in (("charge", "actual_amount"), ("expected_charge", "expected_amount")):
            if (
                not isinstance(currency, str)
                or len(currency) != 3
                or not currency.isascii()
                or not currency.isalpha()
            ):
                break
            try:
                amount = Decimal(str(source.get(field))[:80])
                if amount.is_finite() and abs(amount) < 10**15:
                    values[key] = f"{amount:f} {currency}"
            except InvalidOperation:
                pass
        ref = source.get("order_ref")
        if (
            isinstance(ref, str)
            and 0 < len(ref) <= 120
            and ref.isascii()
            and all(char.isalnum() or char in "_.:-" for char in ref)
        ):
            values["order_ref"] = ref
    closed = source.get("closed_through")
    if type(closed) is str and len(closed) == 10 and 0 < values.get("lead", 0) <= 90:
        try:
            values["arrival"] = (
                date.fromisoformat(closed) + timedelta(days=1 + values["lead"])
            ).isoformat()
        except (ValueError, OverflowError):
            pass
    return {
        "listing_ref": canonical_hash([incident.workspace_id, incident.listing_id])[:10]
        if incident.listing_id
        else None,
        "values": values,
    }
