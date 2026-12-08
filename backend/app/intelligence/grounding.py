from app.intelligence.contracts import (
    AnalysisOutput,
    Draft,
    Fact,
    Hypothesis,
    Recommendation,
    Suggestion,
)

FACTS = {
    "scope": "Incident rule: {value}.",
    "charge": "Recorded charge: {value}.",
    "expected_charge": "Expected charge: {value}.",
    "order_ref": "Recorded order reference: {value}.",
    "current_rate": "Current finalized rate: {value}%.",
    "baseline_rate": "Mean baseline daily rate: {value}%.",
    "stock": "Available stock: {value} units.",
    "velocity": "Forecast demand: {value} units per day.",
    "shortage": "First forecast shortage: day {value}.",
    "lead": "Configured lead time: {value} days.",
    "reorder": "Calculated reorder: {value} units.",
    "arrival": "Estimated receipt at the configured lead time: {value}.",
    "freshness": "Freshness check flagged {value}.",
}
ACTIONS = {
    "REVIEW": "Verify available stock and confirmed receipts.",
    "EXPEDITE": "Check whether the next inbound receipt can arrive before the forecast shortage.",
    "REORDER": "Review the calculated reorder quantity with the purchasing team.",
    "REQUEST_DATA": "Refresh the flagged dataset and confirm coverage before acting.",
    "CHECK_OFFER": "Compare the latest advertised offer with the recorded listing evidence.",
    "CHECK_FEES": "Reconcile the recorded charge against the source statement.",
    "CHECK_ADS": "Review campaign-level spend and attributed revenue for the finalized date.",
}
HYPOTHESES = {
    "ADS_MIX": (
        "Campaign mix or attribution timing may have contributed to the change.",
        ["Campaign-level spend and attributed revenue", "Attribution window and reporting delays"],
    ),
    "RESTOCK_TIMING": (
        "The current replenishment timing may leave a supply gap.",
        ["Confirmed supplier timing"],
    ),
    "MISSING_OBSERVATIONS": (
        "The feed may have missing or delayed observations.",
        ["Current feed coverage"],
    ),
}
LIMITATIONS = {
    "OBSERVATIONAL": "Daily rates alone cannot establish the cause of the change.",
    "FORECAST_ESTIMATE": "Forecasts estimate demand using recent eligible observations.",
    "VERIFY_AVAILABILITY": "Confirm availability and delivery timing with the supplier.",
    "CHECK_FEED": "Current feed coverage needs verification.",
}


class InvalidSuggestion(ValueError):
    pass


def can_draft(evidence):
    values = evidence["values"]
    return (
        values.get("reorder", 0) > 0 and "arrival" in values and evidence["listing_ref"] is not None
    )


def can_dispute(evidence):
    values = evidence["values"]
    return values.get("scope") == "FEE_VARIANCE" and {
        "charge",
        "expected_charge",
        "order_ref",
    }.issubset(values)


def allowed_actions(values):
    if "freshness" in values:
        return {"REQUEST_DATA": {"freshness"}, "REVIEW": {"freshness"}}
    if values.get("scope") == "ADS_ACOS" and {"current_rate", "baseline_rate"}.issubset(values):
        return {"CHECK_ADS": {"current_rate", "baseline_rate"}}
    if values.get("scope") in ("PRICE_MAP", "OFFER_LOST"):
        return {"CHECK_OFFER": {"scope"}}
    if values.get("scope") in ("FEE_VARIANCE", "SLA_PENALTY"):
        return {"CHECK_FEES": {"charge"}} if "charge" in values else {"CHECK_FEES": {"scope"}}
    allowed = {"REVIEW": {"scope"}}
    if values.get("reorder", 0) > 0:
        allowed["REORDER"] = {"reorder"}
    if "shortage" in values and "lead" in values and values["shortage"] <= values["lead"]:
        allowed["EXPEDITE"] = {"shortage", "lead"}
    return allowed


def render(evidence, suggestion):
    values = evidence["values"]
    actions = allowed_actions(values)
    references = suggestion.facts + [
        key
        for item in [*suggestion.hypotheses, *suggestion.recommended_actions]
        for key in item.evidence_ids
    ]
    if any(key not in values for key in references):
        raise InvalidSuggestion("AI_INVALID_REFERENCE")
    hypothesis_refs = {
        "RESTOCK_TIMING": {"shortage", "lead"},
        "MISSING_OBSERVATIONS": {"freshness"},
        "ADS_MIX": {"current_rate", "baseline_rate"},
    }
    if any(
        not hypothesis_refs[item.code].issubset(item.evidence_ids)
        or (item.code == "ADS_MIX" and "CHECK_ADS" not in actions)
        for item in suggestion.hypotheses
    ):
        raise InvalidSuggestion("AI_INVALID_HYPOTHESIS")
    if any(
        item.action_type not in actions or not actions[item.action_type].issubset(item.evidence_ids)
        for item in suggestion.recommended_actions
    ):
        raise InvalidSuggestion("AI_INVALID_ACTION")
    draft = None
    if suggestion.draft == "FEE_DISPUTE" and can_dispute(evidence):
        draft = Draft(
            kind="FEE_DISPUTE",
            subject=f"Charge review for order {values['order_ref']}",
            body=(
                f"Please review the charge for order {values['order_ref']}.\n"
                f"The statement records {values['charge']}. Our expected charge is "
                f"{values['expected_charge']}. "
                "Please provide the calculation or confirm a correction."
            ),
            evidence_ids=["order_ref", "charge", "expected_charge"],
        )
    elif suggestion.draft is not None:
        if suggestion.draft != "PO_REQUEST" or not can_draft(evidence):
            raise InvalidSuggestion("AI_INVALID_DRAFT")
        reference = evidence["listing_ref"]
        draft = Draft(
            kind="PO_REQUEST",
            subject=f"Replenishment request for listing {reference}",
            body=(
                f"Please confirm availability for {values['reorder']} units "
                f"of listing {reference}.\n"
                f"Our estimated receipt date is {values['arrival']} "
                "based on the configured lead time. "
                "Please confirm your earliest delivery date and current terms."
            ),
            evidence_ids=["reorder", "arrival", "lead"],
        )
    return AnalysisOutput(
        facts=[
            Fact(evidence_id=key, explanation=FACTS[key].format(value=values[key]))
            for key in dict.fromkeys(suggestion.facts)
        ],
        hypotheses=[
            Hypothesis(
                description=HYPOTHESES[item.code][0],
                evidence_ids=item.evidence_ids,
                confidence="LOW",
                missing_data=HYPOTHESES[item.code][1],
            )
            for item in suggestion.hypotheses
        ],
        recommended_actions=[
            Recommendation(**item.model_dump(), explanation=ACTIONS[item.action_type])
            for item in suggestion.recommended_actions
        ],
        draft=draft,
        limitations=[LIMITATIONS[key] for key in suggestion.limitations],
    )


class MockProvider:
    name = "mock"
    model = "deterministic-v1"

    async def generate(self, task, evidence, schema, request_id):
        return mock_suggestion(evidence)


def mock_suggestion(evidence):
    values = evidence["values"]
    actions = allowed_actions(values)
    hypothesis = []
    if "freshness" in values:
        hypothesis.append({"code": "MISSING_OBSERVATIONS", "evidence_ids": ["freshness"]})
    elif "CHECK_ADS" in actions:
        hypothesis.append({"code": "ADS_MIX", "evidence_ids": sorted(actions["CHECK_ADS"])})
    elif {"shortage", "lead"}.issubset(values):
        hypothesis.append({"code": "RESTOCK_TIMING", "evidence_ids": ["shortage", "lead"]})
    return Suggestion.model_validate(
        {
            "facts": [key for key in FACTS if key in values],
            "hypotheses": hypothesis,
            "recommended_actions": [
                {"action_type": key, "evidence_ids": sorted(actions[key])}
                for key in (
                    "EXPEDITE",
                    "REORDER",
                    "REQUEST_DATA",
                    "CHECK_ADS",
                    "CHECK_OFFER",
                    "CHECK_FEES",
                    "REVIEW",
                )
                if key in actions
            ],
            "draft": "FEE_DISPUTE"
            if can_dispute(evidence)
            else "PO_REQUEST"
            if can_draft(evidence)
            else None,
            "limitations": ["CHECK_FEED"]
            if "freshness" in values
            else ["OBSERVATIONAL"]
            if "current_rate" in values
            else []
            if "CHECK_OFFER" in actions or "CHECK_FEES" in actions
            else ["FORECAST_ESTIMATE", "VERIFY_AVAILABILITY"],
        }
    )
