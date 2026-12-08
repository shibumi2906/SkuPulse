import hashlib
import json
from enum import StrEnum
from uuid import UUID

from app.domain.inventory import RuleResult


class BusinessState(StrEnum):
    ACTIVE = "ACTIVE"
    RESOLVED = "RESOLVED"


class WorkflowState(StrEnum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    IN_PROGRESS = "IN_PROGRESS"
    SNOOZED = "SNOOZED"
    DISMISSED = "DISMISSED"
    DONE = "DONE"


class DeliveryState(StrEnum):
    NOT_CONFIGURED = "NOT_CONFIGURED"
    PENDING = "PENDING"
    SYNCED = "SYNCED"
    ERROR = "ERROR"
    UNKNOWN_REMOTE = "UNKNOWN_REMOTE"


class Severity(StrEnum):
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class IncidentAction(StrEnum):
    ACK = "ACK"
    START = "START"
    SNOOZE = "SNOOZE"
    DISMISS = "DISMISS"
    UNSNOOZE = "UNSNOOZE"
    CLOSE_WORKFLOW = "CLOSE_WORKFLOW"
    RECONCILE = "RECONCILE"


def canonical_hash(value) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def fingerprint(workspace_id: UUID, result: RuleResult) -> str:
    scope = [workspace_id, result.account_id, result.listing_id, result.rule_type, result.dataset]
    if result.event_key is not None:
        scope.append(result.event_key)
    return canonical_hash(scope)


def healthy_observations(
    previous: list[str], condition: str, observation: str, required: int
) -> tuple[list[str], bool]:
    if condition == "TRUE":
        return [], False
    if condition == "UNKNOWN":
        return previous, False
    observations = previous if observation in previous else [*previous, observation]
    return observations, len(observations) >= required
