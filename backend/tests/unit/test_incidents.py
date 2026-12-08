from datetime import UTC, datetime
from uuid import uuid4

from app.domain.incidents import canonical_hash, fingerprint, healthy_observations
from app.domain.inventory import RuleResult, RuleType
from app.incidents.service import evidence_for


def test_two_distinct_healthy_observations():
    observations, resolved = healthy_observations([], "FALSE", "day-1", 2)
    assert observations == ["day-1"] and not resolved
    assert healthy_observations(observations, "FALSE", "day-1", 2) == (observations, False)
    assert healthy_observations(observations, "UNKNOWN", "day-2", 2) == (observations, False)
    assert healthy_observations(observations, "FALSE", "day-2", 2) == (["day-1", "day-2"], True)
    assert healthy_observations(observations, "TRUE", "day-2", 2) == ([], False)


def test_fingerprint_scopes_and_evidence_ignores_evaluation_time():
    workspace, account = uuid4(), uuid4()
    now = datetime(2026, 12, 6, tzinfo=UTC)
    observation = RuleResult(
        rule_type=RuleType.DATA_STALE,
        account_id=account,
        dataset="inventory",
        condition="TRUE",
        severity="WARNING",
        evaluated_at=now,
        evidence={"as_of": now.isoformat(), "supported": True},
        version=1,
    )
    later = observation.model_copy(
        update={
            "evaluated_at": now.replace(hour=1),
            "evidence": {"supported": True, "as_of": now.replace(hour=1).isoformat()},
        }
    )
    assert fingerprint(workspace, observation) == fingerprint(workspace, later)
    assert canonical_hash(evidence_for(observation)) == canonical_hash(evidence_for(later))
    assert fingerprint(workspace, observation) != fingerprint(uuid4(), observation)
    assert fingerprint(workspace, observation) != fingerprint(
        workspace, observation.model_copy(update={"dataset": "daily_metrics"})
    )
