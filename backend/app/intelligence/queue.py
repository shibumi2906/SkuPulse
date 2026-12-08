from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select
from sqlalchemy.dialects.postgresql import insert

from app.domain.incidents import BusinessState
from app.intelligence.contracts import PROMPT_VERSION, DigestEntry, incident_evidence
from app.intelligence.grounding import mock_suggestion, render
from app.intelligence.providers import effective_provider
from app.models.catalog import ChannelAccount
from app.models.incidents import Incident
from app.models.intelligence import AiAnalysis, AiDigest
from app.repositories.incidents import incident_priority


def digest_entry(incident):
    evidence = incident_evidence(incident)
    output = render(evidence, mock_suggestion(evidence))
    action = output.recommended_actions[0]
    headline = {
        "INV_STOCKOUT": "Inventory shortage risk",
        "DATA_STALE": "Required data is stale",
        "ADS_ACOS": "Advertising cost ratio spike",
        "SALES_CONVERSION": "Sales conversion drop",
        "SALES_RETURNS": "Returns rate spike",
        "PRICE_MAP": "Observed price policy deviation",
        "OFFER_LOST": "Featured offer lost",
        "FEE_VARIANCE": "Marketplace fee variance",
        "SLA_PENALTY": "Confirmed SLA charge",
    }[incident.rule_type]
    key = next(
        key
        for key in ("shortage", "freshness", "current_rate", "charge", "scope")
        if key in evidence["values"]
    )
    fact = next(item for item in output.facts if item.evidence_id == key)
    return DigestEntry(
        incident_id=incident.id,
        evidence_ids=list(dict.fromkeys([fact.evidence_id, *action.evidence_ids])),
        headline=headline,
        explanation=fact.explanation,
        recommended_action=action.explanation,
    ).model_dump(mode="json")


async def queue_intelligence(db, workspace, run, summary, changed, settings):
    incidents = list(
        await db.scalars(
            select(Incident)
            .join(
                ChannelAccount,
                and_(
                    ChannelAccount.workspace_id == workspace.id,
                    ChannelAccount.id == Incident.account_id,
                ),
            )
            .where(
                Incident.workspace_id == workspace.id,
                Incident.business_state == BusinessState.ACTIVE,
            )
            .order_by(*incident_priority(workspace.id, workspace.base_currency))
        )
    )
    usable = [row for row in incidents if not row.quality_warning]
    entries = [digest_entry(row) for row in usable[:5]]
    total, unknown = summary["listings"], summary["unknown"]
    quality = {
        "listings": total,
        "unknown": unknown,
        "coverage_percent": round(100 * (total - unknown) / total) if total else None,
    }
    db.add(
        AiDigest(
            id=uuid4(),
            workspace_id=workspace.id,
            run_id=run.id,
            business_date=run.as_of.astimezone(ZoneInfo(workspace.timezone)).date(),
            as_of=run.as_of,
            provider="mock",
            output={
                "entries": entries,
                "message": None
                if entries
                else (
                    "Active incidents need fresher evidence."
                    if incidents
                    else "No active incidents."
                ),
            },
            quality=quality,
            provider_calls=0,
            call_budget=settings.llm_max_calls_per_run,
        )
    )
    candidates = [
        row for row in incidents if row.last_evaluated_run_id == run.id and not row.quality_warning
    ]
    if not candidates:
        return 0
    known = set(
        await db.scalars(
            select(AiAnalysis.incident_id)
            .where(
                AiAnalysis.workspace_id == workspace.id,
                AiAnalysis.prompt_version == PROMPT_VERSION,
                AiAnalysis.incident_id.in_([row.id for row in candidates]),
            )
            .distinct()
        )
    )
    provider = effective_provider(settings)
    rows = [
        {
            "id": uuid4(),
            "workspace_id": workspace.id,
            "incident_id": row.id,
            "run_id": run.id,
            "evidence_hash": row.evidence_hash,
            "prompt_version": PROMPT_VERSION,
            "requested_provider": provider,
            "provider": provider,
            "model": "deterministic-v1" if provider == "mock" else settings.llm_model,
            "status": "PENDING",
            "evidence": incident_evidence(row),
            "attempts": 0,
        }
        for row in candidates
        if row.id in changed or row.id not in known
    ]
    if not rows:
        return 0
    ids = await db.scalars(
        insert(AiAnalysis)
        .on_conflict_do_nothing(index_elements=["incident_id", "evidence_hash", "prompt_version"])
        .returning(AiAnalysis.id),
        rows,
    )
    return len(ids.all())
