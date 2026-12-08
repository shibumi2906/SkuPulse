from datetime import datetime
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.analytics.rules import FINANCIAL_RULES
from app.domain.incidents import (
    BusinessState,
    DeliveryState,
    IncidentAction,
    Severity,
    WorkflowState,
    canonical_hash,
    fingerprint,
    healthy_observations,
)
from app.domain.inventory import RuleType
from app.models.incidents import Incident, IncidentEvent, OutboxEvent
from app.models.inventory import AuditEvent

SUPPRESSED = (WorkflowState.SNOOZED, WorkflowState.DISMISSED)
CHARGE_RULES = (RuleType.FEE_VARIANCE, RuleType.SLA_PENALTY)
CHARGE_FIELDS = ("actual_amount", "expected_amount", "original_currency", "order_ref")


class InvalidAction(ValueError):
    pass


def state(row):
    return {
        "business_state": row.business_state,
        "workflow_state": row.workflow_state,
        "delivery_state": row.delivery_state,
        "severity": row.severity,
        "quality_warning": row.quality_warning,
        "suppress_until": row.suppress_until.isoformat() if row.suppress_until else None,
    }


def append_event(db, row, kind, before, now, *, run_id=None, evidence=None, actor=None):
    event = IncidentEvent(
        id=uuid4(),
        workspace_id=row.workspace_id,
        incident_id=row.id,
        run_id=run_id,
        type=kind,
        actor=actor or ("worker" if run_id else "operator"),
        occurred_at=now,
        version=row.version,
        old_state=before,
        new_state=state(row),
        evidence=row.evidence if evidence is None else evidence,
    )
    db.add(event)
    return event


def enqueue(db, row, action, technical_now):
    key = canonical_hash([row.id, action, row.evidence_hash])
    # Conflict handling is deferred to the batched INSERT below.
    return {
        "id": uuid4(),
        "workspace_id": row.workspace_id,
        "incident_id": row.id,
        "event_key": key,
        "action": action,
        "payload": {
            "incident_id": str(row.id),
            "version": row.version,
            "evidence_hash": row.evidence_hash,
            "evidence": row.evidence,
            **state(row),
        },
        "status": "PENDING",
        "attempts": 0,
        "available_at": technical_now,
    }


def evidence_for(result):
    evidence = {key: value for key, value in result.evidence.items() if key != "as_of"}
    return {
        **evidence,
        "rule_version": result.version,
        "condition": result.condition,
        "severity": result.severity,
        "impact_kind": result.impact_kind,
        "impact_amount": str(result.impact_amount) if result.impact_amount is not None else None,
        "currency": result.currency,
    }


def meaningful_change(row, result, evidence):
    if row.severity != result.severity:
        return True
    old_dos, new_dos = row.evidence.get("days_of_supply"), evidence.get("days_of_supply")
    if old_dos is not None and new_dos is not None and Decimal(old_dos) - Decimal(new_dos) >= 2:
        return True
    if result.rule_type in CHARGE_RULES and any(
        row.evidence.get(field) != evidence.get(field) for field in CHARGE_FIELDS
    ):
        return True
    old, new = row.impact_amount, result.impact_amount
    return (
        old is not None
        and new is not None
        and row.currency == result.currency
        and row.impact_kind == result.impact_kind
        and abs(new - old) >= max(Decimal(10), abs(old) * Decimal("0.20"))
    )


def restore_workflow(row):
    row.workflow_state = row.resume_workflow or WorkflowState.OPEN
    row.suppress_until = None
    row.resume_workflow = None


def apply_observation(db, row, result, evidence, digest, run, required=1):
    before = state(row)
    row.last_evaluated_run_id = run.id
    row.quality_warning = result.condition == "UNKNOWN"
    kinds = []
    outbox_action = None
    analyze = False
    escalation = (
        result.condition == "TRUE"
        and row.severity == Severity.WARNING
        and result.severity == Severity.CRITICAL
    )
    if row.workflow_state in SUPPRESSED and (
        escalation or (row.suppress_until and row.suppress_until <= run.as_of)
    ):
        restore_workflow(row)
        kinds.append("SUPPRESSION_LIFTED" if escalation else "SUPPRESSION_EXPIRED")
    observation = result.evidence.get("observation_key", digest)
    row.healthy_observations, recovered = healthy_observations(
        row.healthy_observations, result.condition, observation, required
    )
    if result.condition == "TRUE":
        row.last_seen_at = run.as_of
        if digest != row.evidence_hash:
            analyze = meaningful_change(row, result, evidence)
            if analyze and row.workflow_state not in SUPPRESSED:
                outbox_action = "UPDATE"
            kinds.append(
                "SEVERITY_CHANGED" if row.severity != result.severity else "EVIDENCE_UPDATED"
            )
            row.evidence, row.evidence_hash = evidence, digest
            row.severity = Severity(result.severity)
            row.impact_kind, row.impact_amount, row.currency = (
                result.impact_kind,
                result.impact_amount,
                result.currency,
            )
    elif recovered:
        row.business_state = BusinessState.RESOLVED
        row.resolved_at = run.as_of
        if row.workflow_state != WorkflowState.DISMISSED:
            row.workflow_state = WorkflowState.DONE
        row.suppress_until, row.resume_workflow = None, None
        row.evidence, row.evidence_hash = evidence, digest
        kinds.append("RESOLVED")
        outbox_action = "RESOLVE"
    if before["quality_warning"] != row.quality_warning and not kinds:
        kinds.append("QUALITY_CHANGED")
    if kinds:
        row.version += 1
        for kind in kinds:
            append_event(db, row, kind, before, run.as_of, run_id=run.id, evidence=evidence)
    return outbox_action, analyze


async def evaluate_incidents(db, workspace_id, run, results, technical_now, *, restored_ads=()):
    # The sync transaction already holds the workspace lock. Operator actions take the same lock.
    evaluations = {fingerprint(workspace_id, result): result for result in results}
    if not evaluations:
        return 0, set()
    latest = {
        row.fingerprint: row
        for row in await db.scalars(
            select(Incident)
            .where(Incident.workspace_id == workspace_id, Incident.fingerprint.in_(evaluations))
            .distinct(Incident.fingerprint)
            .order_by(Incident.fingerprint, Incident.episode_no.desc())
        )
    }
    outbox = []
    created = []
    changed = set()
    for key, result in evaluations.items():
        row = latest.get(key)
        if row is not None and row.last_evaluated_run_id == run.id:
            continue
        evidence = evidence_for(result)
        digest = canonical_hash(evidence)
        if row is not None and row.business_state == BusinessState.ACTIVE:
            required = (
                2
                if result.rule_type in FINANCIAL_RULES or result.rule_type == RuleType.PRICE_MAP
                else 1
            )
            restored = (
                result.rule_type == RuleType.ADS_ACOS
                and result.condition == "FALSE"
                and result.evidence.get("observation_id") in restored_ads
                and row.evidence.get("observation_id") == result.evidence.get("observation_id")
            )
            if restored:
                evidence["resolution"] = "SIMULATOR_RESET"
                digest = canonical_hash(evidence)
            action, analyze = apply_observation(
                db, row, result, evidence, digest, run, 1 if restored else required
            )
            if analyze:
                changed.add(row.id)
        elif (
            row is not None
            and row.evidence.get("manual_reconciliation")
            and (
                result.condition != "TRUE"
                or all(row.evidence.get(field) == evidence.get(field) for field in CHARGE_FIELDS)
            )
        ):
            if result.condition == "FALSE":
                row.evidence = {**row.evidence, "manual_reconciliation": False}
            continue
        elif result.condition == "TRUE":
            row = Incident(
                id=uuid4(),
                workspace_id=workspace_id,
                account_id=result.account_id,
                listing_id=result.listing_id,
                rule_type=result.rule_type,
                fingerprint=key,
                episode_no=1 if row is None else row.episode_no + 1,
                business_state=BusinessState.ACTIVE,
                workflow_state=WorkflowState.OPEN,
                delivery_state=DeliveryState.NOT_CONFIGURED,
                severity=Severity(result.severity),
                impact_kind=result.impact_kind,
                impact_amount=result.impact_amount,
                currency=result.currency,
                evidence=evidence,
                evidence_hash=digest,
                healthy_observations=[],
                quality_warning=False,
                first_seen_at=run.as_of,
                last_seen_at=run.as_of,
                last_evaluated_run_id=run.id,
                version=1,
            )
            db.add(row)
            created.append(row)
            changed.add(row.id)
            action = "CREATE"
        else:
            continue
        if action:
            outbox.append(enqueue(db, row, action, technical_now))
    if created:
        await db.flush(created)
        for row in created:
            append_event(db, row, "DETECTED", None, run.as_of, run_id=run.id)
    if outbox:
        statement = insert(OutboxEvent)
        created = await db.scalars(
            statement.on_conflict_do_nothing(
                index_elements=["workspace_id", "event_key"]
            ).returning(OutboxEvent.id),
            outbox,
        )
        return len(created.all()), changed
    return 0, changed


async def reconcile_charge(db, row, now, technical_now, reason, reference, correlation_id):
    if row.business_state != BusinessState.ACTIVE or row.rule_type not in CHARGE_RULES:
        raise InvalidAction("Only an active charge incident can be reconciled.")
    if not reason or not reference:
        raise InvalidAction("Provide a reconciliation reason and an evidence reference.")
    before = state(row)
    details = {
        "reason": reason,
        "evidence_reference": reference,
        "resolution": "MANUAL_RECONCILIATION",
    }
    row.evidence = {**row.evidence, **details, "manual_reconciliation": True}
    row.evidence_hash = canonical_hash(row.evidence)
    row.business_state, row.resolved_at = BusinessState.RESOLVED, now
    if row.workflow_state != WorkflowState.DISMISSED:
        row.workflow_state = WorkflowState.DONE
    row.suppress_until = row.resume_workflow = None
    row.quality_warning = False
    row.version += 1
    append_event(db, row, "RESOLVED", before, now, evidence=details)
    db.add(
        AuditEvent(
            id=uuid4(),
            workspace_id=row.workspace_id,
            actor="operator",
            event_type="INCIDENT_RECONCILED",
            correlation_id=correlation_id,
            resource_id=row.id,
            event_metadata=details,
        )
    )
    statement = insert(OutboxEvent)
    await db.execute(
        statement.on_conflict_do_nothing(index_elements=["workspace_id", "event_key"]),
        [enqueue(db, row, "RESOLVE", technical_now)],
    )


def apply_action(db, row, action: IncidentAction, now: datetime, reason, until, correlation_id):
    if row.business_state != BusinessState.ACTIVE:
        raise InvalidAction("This incident has already resolved.")
    if action in (IncidentAction.DISMISS, IncidentAction.CLOSE_WORKFLOW) and not reason:
        raise InvalidAction("Provide a reason for this action.")
    if until is not None and (
        action not in (IncidentAction.SNOOZE, IncidentAction.DISMISS) or until <= now
    ):
        raise InvalidAction("Select a future time for snoozing or dismissal.")
    if action == IncidentAction.SNOOZE and until is None:
        raise InvalidAction("Select a future time for snoozing.")
    before = state(row)
    if action == IncidentAction.UNSNOOZE:
        if row.workflow_state != WorkflowState.SNOOZED:
            raise InvalidAction("Only snoozed incidents can be unsnoozed.")
        restore_workflow(row)
        kind = "UNSNOOZED"
    else:
        kind, target = {
            IncidentAction.ACK: ("ACKNOWLEDGED", WorkflowState.ACKNOWLEDGED),
            IncidentAction.START: ("STARTED", WorkflowState.IN_PROGRESS),
            IncidentAction.SNOOZE: ("SNOOZED", WorkflowState.SNOOZED),
            IncidentAction.DISMISS: ("DISMISSED", WorkflowState.DISMISSED),
            IncidentAction.CLOSE_WORKFLOW: ("WORKFLOW_CLOSED", WorkflowState.DONE),
        }[action]
        if row.workflow_state == target:
            raise InvalidAction("This workflow already has the requested state.")
        previous = row.resume_workflow if row.workflow_state in SUPPRESSED else row.workflow_state
        row.workflow_state = target
        row.suppress_until = until
        row.resume_workflow = previous if target in SUPPRESSED else None
    row.version += 1
    details = {"reason": reason} if reason else {}
    append_event(db, row, kind, before, now, evidence=details)
    db.add(
        AuditEvent(
            id=uuid4(),
            workspace_id=row.workspace_id,
            actor="operator",
            event_type=f"INCIDENT_{kind}",
            correlation_id=correlation_id,
            resource_id=row.id,
            event_metadata={"old_state": before, "new_state": state(row), **details},
        )
    )
