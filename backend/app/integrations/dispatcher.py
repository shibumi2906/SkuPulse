import asyncio
import json
import logging
import random
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import and_, exists, or_, select, update
from sqlalchemy.orm import aliased

from app.domain.clock import SystemClock
from app.domain.incidents import BusinessState, DeliveryState, WorkflowState, canonical_hash
from app.incidents.service import append_event, state
from app.integrations.dry_run import DryRunTicketProvider
from app.integrations.jira_cloud import JiraCloud
from app.integrations.tickets import (
    DisabledTicketProvider,
    TicketError,
    adf,
    done_status,
    jira_mode,
    writes_enabled,
)
from app.logging import log_event
from app.models.foundation import Workspace
from app.models.incidents import Incident, OutboxEvent
from app.models.jira import JiraLink, WebhookReceipt
from app.repositories.catalog import lock_workspace
from app.workspaces import business_clock

RECONCILE_DELAYS = (15, 60, 300)
RETRY_DELAYS = (2, 10)
INCOMPLETE = ("PENDING", "RUNNING", "UNKNOWN_REMOTE", "ERROR")
LOGGER = logging.getLogger(__name__)


class DeliveryLeaseLost(Exception):
    pass


def correlation(workspace_id, incident_id):
    return "ska-" + canonical_hash([workspace_id, incident_id])[:60]


def links_query(workspace_id):
    return select(JiraLink).where(JiraLink.workspace_id == workspace_id)


def event_query(workspace_id, incident_id):
    return select(OutboxEvent).where(
        OutboxEvent.workspace_id == workspace_id, OutboxEvent.incident_id == incident_id
    )


def issue_status(settings, link):
    if link is None:
        return None
    if link.external_status_id == done_status(settings):
        return WorkflowState.DONE
    if link.external_status_id == (
        "open" if jira_mode(settings) == "dry_run" else settings.jira_open_status_id
    ):
        return WorkflowState.OPEN
    if link.external_status_id == (
        "in_progress" if jira_mode(settings) == "dry_run" else settings.jira_progress_status_id
    ):
        return WorkflowState.IN_PROGRESS
    return None


def sync_delivery(db, incident, link, value, now, *, error=None):
    if link is not None:
        link.sync_state, link.last_error = value, error
    if incident.delivery_state != value:
        before = state(incident)
        incident.delivery_state = value
        incident.version += 1
        if value in (DeliveryState.ERROR, DeliveryState.UNKNOWN_REMOTE):
            append_event(
                db,
                incident,
                "JIRA_SYNC_FAILED",
                before,
                now,
                evidence={"code": error},
                actor="jira",
            )


def record_ticket(db, incident, link, ticket, settings, technical_now, business_now, *, poll=False):
    if link is not None and ticket.updated_at < link.external_updated_at:
        return link
    previous_status = link.external_status_id if link else None
    if link is None:
        link = JiraLink(
            id=uuid4(),
            workspace_id=incident.workspace_id,
            incident_id=incident.id,
            mode=jira_mode(settings),
            correlation_id=correlation(incident.workspace_id, incident.id),
        )
        db.add(link)
    link.issue_key, link.issue_url = ticket.key, ticket.url
    link.external_status_id, link.external_status_name = ticket.status_id, ticket.status_name
    link.external_updated_at, link.last_synced_at = ticket.updated_at, technical_now
    link.next_poll_at = technical_now + timedelta(seconds=settings.jira_sync_interval_seconds)
    link.sync_state, link.last_error = DeliveryState.SYNCED, None
    if previous_status != ticket.status_id or incident.delivery_state != DeliveryState.SYNCED:
        before = state(incident)
        incident.delivery_state = DeliveryState.SYNCED
        mapped = issue_status(settings, link)
        if (
            poll
            and previous_status != ticket.status_id
            and incident.business_state == BusinessState.ACTIVE
            and incident.workflow_state not in (WorkflowState.SNOOZED, WorkflowState.DISMISSED)
            and (
                mapped == WorkflowState.DONE
                or mapped == WorkflowState.IN_PROGRESS
                or (
                    mapped == WorkflowState.OPEN
                    and previous_status is not None
                    and incident.workflow_state in (WorkflowState.DONE, WorkflowState.IN_PROGRESS)
                )
            )
        ):
            incident.workflow_state = mapped
        incident.version += 1
        if previous_status != ticket.status_id:
            append_event(
                db,
                incident,
                "JIRA_LINKED" if previous_status is None else "JIRA_STATUS_CHANGED",
                before,
                business_now,
                evidence={"issue_key": ticket.key, "status": ticket.status_name},
                actor="jira",
            )
    return link


class Dispatcher:
    def __init__(self, sessions, settings, workspace_id, clock=None, provider=None):
        self.sessions = sessions
        self.settings = settings
        self.workspace_id = workspace_id
        self.clock = clock or SystemClock()
        self.mode = jira_mode(settings)
        self.provider = (
            provider
            if provider is not None
            else {
                "dry_run": lambda: DryRunTicketProvider(sessions, workspace_id, self.clock),
                "live": lambda: JiraCloud(settings),
                "disabled": DisabledTicketProvider,
            }[self.mode]()
        )

    async def claim(self):
        now = self.clock.now()
        older = aliased(OutboxEvent)
        earlier = exists(
            select(older.id).where(
                older.workspace_id == self.workspace_id,
                older.incident_id == OutboxEvent.incident_id,
                older.action != "LINK",
                older.status.in_(INCOMPLETE),
                or_(
                    and_(older.action == "CREATE", OutboxEvent.action != "CREATE"),
                    and_(
                        older.created_at <= OutboxEvent.created_at,
                        (older.created_at < OutboxEvent.created_at) | (older.id < OutboxEvent.id),
                    ),
                ),
            )
        )
        sibling_delivery = exists(
            select(older.id).where(
                older.workspace_id == self.workspace_id,
                older.incident_id == OutboxEvent.incident_id,
                older.id != OutboxEvent.id,
                older.status == "RUNNING",
                older.lease_until > now,
            )
        )
        runnable = or_(
            and_(OutboxEvent.status == "PENDING", OutboxEvent.available_at <= now),
            and_(OutboxEvent.status == "RUNNING", OutboxEvent.lease_until <= now),
            and_(
                OutboxEvent.status == "UNKNOWN_REMOTE",
                OutboxEvent.available_at <= now,
                OutboxEvent.reconcile_attempts < len(RECONCILE_DELAYS),
            ),
        )
        async with self.sessions.begin() as db:
            query = (
                select(OutboxEvent)
                .where(
                    OutboxEvent.workspace_id == self.workspace_id,
                    runnable,
                    ~sibling_delivery,
                    (OutboxEvent.action == "LINK") | ~earlier,
                )
                .order_by(
                    (OutboxEvent.action == "LINK").desc(), OutboxEvent.created_at, OutboxEvent.id
                )
                .limit(1)
                .with_for_update(skip_locked=True)
            )
            if not writes_enabled(self.settings):
                query = query.where(
                    or_(
                        OutboxEvent.action == "LINK",
                        OutboxEvent.status == "UNKNOWN_REMOTE",
                        and_(
                            OutboxEvent.status == "RUNNING",
                            OutboxEvent.last_error.in_(("JIRA_WRITE_PENDING", "JIRA_RECONCILING")),
                        ),
                    )
                )
            row = await db.scalar(query)
            if row is None:
                return None
            prior_status = row.status
            reconciling = prior_status == "UNKNOWN_REMOTE"
            crashed_during_send = (
                prior_status == "RUNNING" and row.last_error == "JIRA_WRITE_PENDING"
            )
            if crashed_during_send:
                row.status = "UNKNOWN_REMOTE"
                row.last_error = "JIRA_WRITE_UNVERIFIED"
                row.lease_token = row.lease_until = None
                row.available_at = now + timedelta(seconds=RECONCILE_DELAYS[0])
                return None
            # Preserve the ambiguity through a crash during a read-only reconciliation.
            reconciling = reconciling or (
                prior_status == "RUNNING" and row.last_error == "JIRA_RECONCILING"
            )
            if not reconciling:
                row.attempts += 1
            row.last_error = "JIRA_RECONCILING" if reconciling else None
            row.status = "RUNNING"
            row.lease_token = uuid4()
            row.lease_until = now + timedelta(minutes=5)
            return row, reconciling

    async def current(self, db, event):
        row = await db.scalar(
            event_query(self.workspace_id, event.incident_id)
            .where(OutboxEvent.id == event.id, OutboxEvent.lease_token == event.lease_token)
            .with_for_update()
        )
        if row is None or row.lease_until <= self.clock.now():
            raise DeliveryLeaseLost()
        return row

    async def arm(self, event):
        async with self.sessions.begin() as db:
            row = await self.current(db, event)
            row.last_error = "JIRA_WRITE_PENDING"

    async def dispatch(self, event, reconciling):
        async with self.sessions() as db:
            incident = await db.get(Incident, event.incident_id)
            workspace = await db.get(Workspace, self.workspace_id)
            link = await db.scalar(
                links_query(self.workspace_id).where(JiraLink.incident_id == event.incident_id)
            )
        if link and link.mode != self.mode:
            raise TicketError("JIRA_MODE_CHANGED")
        label = correlation(self.workspace_id, event.incident_id)
        provider = self.provider
        if event.action == "LINK":
            ticket = await provider.get_ticket(event.payload["issue_key"])
            if label not in ticket.labels or (link and link.issue_key != ticket.key):
                raise TicketError("JIRA_CORRELATION_MISMATCH")
            return "DONE", ticket
        if event.action == "CREATE":
            if link:
                return "DONE", None
            if incident.business_state == BusinessState.RESOLVED and not reconciling:
                return "SKIPPED", None
            ticket = await provider.find_by_correlation(label)
            if ticket:
                return "DONE", ticket
            if reconciling:
                raise TicketError("JIRA_CREATE_UNVERIFIED", ambiguous=True)
            await self.arm(event)
            evidence = event.payload["evidence"]
            facts = {
                name: evidence[name]
                for name in (
                    "available_qty",
                    "velocity",
                    "first_shortage_day",
                    "quality_reasons",
                    "dataset",
                    "last_complete_at",
                    "business_date",
                    "current_pct",
                    "baseline_pct",
                    "baseline_count",
                    "actual_amount",
                    "expected_amount",
                    "snapshot_id",
                    "comparable_offer_price",
                    "map_price",
                    "has_buy_box",
                    "impact_amount",
                    "currency",
                )
                if evidence.get(name) is not None
            }
            summary = f"SkuPulse · {incident.rule_type.value.replace('_', ' ').title()}"
            description = adf(
                f"{summary} · {event.payload['severity'].title()}",
                json.dumps(facts, ensure_ascii=False),
                f"{self.settings.app_base_url.rstrip('/')}/incidents/{incident.id}",
            )
            ticket = await provider.create_ticket(
                label, summary, description, event.payload["severity"]
            )
            return "DONE", ticket
        if not link:
            return "SKIPPED", None
        if event.action == "UPDATE":
            marker = f"sku-event-{event.event_key}"
            if await provider.find_comment(link.issue_key, marker):
                return "DONE", None
            if reconciling:
                raise TicketError("JIRA_COMMENT_UNVERIFIED", ambiguous=True)
            await self.arm(event)
            evidence = event.payload["evidence"]
            await provider.add_comment(
                link.issue_key,
                marker,
                adf(
                    f"SkuPulse updated evidence. Severity: {event.payload['severity'].title()}.",
                    f"Days of supply: {evidence.get('days_of_supply') or 'Unknown'}.",
                ),
            )
            return "DONE", None
        if event.action != "RESOLVE":
            raise TicketError("JIRA_OUTBOX_ACTION_INVALID")
        if not (
            self.settings.app_mode == "demo"
            or self.settings.jira_auto_close
            and workspace.jira_auto_close is not False
        ):
            return "SKIPPED", None
        ticket = await provider.get_ticket(link.issue_key)
        if ticket.status_id == done_status(self.settings):
            return "DONE", ticket
        if reconciling:
            raise TicketError("JIRA_TRANSITION_UNVERIFIED", ambiguous=True)
        transition = "done" if self.mode == "dry_run" else self.settings.jira_done_transition_id
        if (await provider.get_transitions(link.issue_key)).get(transition) != done_status(
            self.settings
        ):
            raise TicketError("JIRA_INVALID_TRANSITION")
        await self.arm(event)
        await provider.transition(link.issue_key, transition)
        try:
            ticket = await provider.get_ticket(link.issue_key)
        except TicketError:
            raise TicketError("JIRA_TRANSITION_UNVERIFIED", ambiguous=True) from None
        if ticket.status_id != done_status(self.settings):
            raise TicketError("JIRA_TRANSITION_UNVERIFIED", ambiguous=True)
        return "DONE", ticket

    async def settle(self, event, status, ticket=None, error=None, reconciling=False):
        now = self.clock.now()
        async with self.sessions.begin() as db:
            workspace = await lock_workspace(db, self.workspace_id)
            row = await self.current(db, event)
            incident = await db.get(Incident, event.incident_id)
            link = await db.scalar(
                links_query(self.workspace_id).where(JiraLink.incident_id == incident.id)
            )
            business_now = business_clock(self.settings, workspace).now()
            if ticket is not None:
                other_link = await db.scalar(
                    links_query(self.workspace_id).where(
                        JiraLink.mode == self.mode,
                        JiraLink.issue_key == ticket.key,
                        JiraLink.incident_id != incident.id,
                    )
                )
                if other_link:
                    error = TicketError("JIRA_ISSUE_ALREADY_LINKED")
            if error:
                row.last_error = error.code
                if error.ambiguous or reconciling:
                    row.status = "UNKNOWN_REMOTE"
                    index = row.reconcile_attempts
                    if reconciling:
                        row.reconcile_attempts += 1
                        index += 1
                    delay = RECONCILE_DELAYS[min(index, len(RECONCILE_DELAYS) - 1)]
                    row.available_at = now + timedelta(seconds=max(delay, error.delay))
                    delivery = DeliveryState.UNKNOWN_REMOTE
                elif error.retryable and row.attempts <= len(RETRY_DELAYS):
                    row.status = "PENDING"
                    delay = RETRY_DELAYS[row.attempts - 1] * random.uniform(0.8, 1.2)
                    row.available_at = now + timedelta(seconds=max(delay, error.delay))
                    delivery = DeliveryState.PENDING
                else:
                    row.status = "ERROR"
                    delivery = DeliveryState.ERROR
                sync_delivery(db, incident, link, delivery, business_now, error=error.code)
            else:
                row.status, row.last_error = status, None
                if ticket is not None:
                    link = record_ticket(
                        db,
                        incident,
                        link,
                        ticket,
                        self.settings,
                        now,
                        business_now,
                        poll=event.action in ("CREATE", "LINK"),
                    )
                if event.action == "LINK":
                    await db.execute(
                        update(OutboxEvent)
                        .where(
                            OutboxEvent.workspace_id == self.workspace_id,
                            OutboxEvent.incident_id == incident.id,
                            OutboxEvent.action == "CREATE",
                            OutboxEvent.status.in_(("PENDING", "ERROR", "UNKNOWN_REMOTE")),
                        )
                        .values(status="DONE", last_error=None)
                    )
                    await db.execute(
                        update(OutboxEvent)
                        .where(
                            OutboxEvent.workspace_id == self.workspace_id,
                            OutboxEvent.incident_id == incident.id,
                            OutboxEvent.action == "LINK",
                            OutboxEvent.status == "ERROR",
                        )
                        .values(status="SKIPPED", last_error=None)
                    )
                if link:
                    sync_delivery(db, incident, link, DeliveryState.SYNCED, business_now)
                elif status == "SKIPPED":
                    sync_delivery(db, incident, None, DeliveryState.NOT_CONFIGURED, business_now)
            row.lease_token = row.lease_until = None

    async def deliver_one(self):
        claimed = await self.claim()
        if claimed is None:
            return False
        event, reconciling = claimed
        try:
            try:
                if not reconciling and event.attempts > len(RETRY_DELAYS) + 1:
                    raise TicketError("JIRA_ATTEMPTS_EXHAUSTED")
                async with asyncio.timeout(120):
                    status, ticket = await self.dispatch(event, reconciling)
            except TicketError as error:
                await self.settle(event, "ERROR", error=error, reconciling=reconciling)
            except TimeoutError:
                async with self.sessions() as db:
                    pending = (await self.current(db, event)).last_error == "JIRA_WRITE_PENDING"
                error = TicketError("JIRA_TIMEOUT", retryable=not pending, ambiguous=pending)
                await self.settle(event, "ERROR", error=error, reconciling=reconciling)
            else:
                await self.settle(event, status, ticket=ticket)
        except DeliveryLeaseLost:
            return False
        return True

    async def poll_one(self):
        now = self.clock.now()
        async with self.sessions() as db:
            link = await db.scalar(
                links_query(self.workspace_id)
                .where(JiraLink.mode == self.mode, JiraLink.next_poll_at <= now)
                .order_by(JiraLink.next_poll_at)
                .limit(1)
            )
        if link is None:
            return False
        ticket, error = None, None
        try:
            ticket = await self.provider.get_ticket(link.issue_key)
        except TicketError as exc:
            error = exc
        async with self.sessions.begin() as db:
            workspace = await lock_workspace(db, self.workspace_id)
            current = await db.get(JiraLink, link.id)
            incident = await db.get(Incident, link.incident_id)
            business_now = business_clock(self.settings, workspace).now()
            current.next_poll_at = now + timedelta(
                seconds=max(self.settings.jira_sync_interval_seconds, error.delay if error else 0)
            )
            blocked_delivery = (
                incident.delivery_state
                in (DeliveryState.ERROR, DeliveryState.UNKNOWN_REMOTE, DeliveryState.PENDING)
                and current.last_error
                and not current.last_error.startswith("JIRA_POLL_")
            )
            if ticket and not blocked_delivery:
                record_ticket(
                    db, incident, current, ticket, self.settings, now, business_now, poll=True
                )
            elif error and not blocked_delivery:
                sync_delivery(
                    db,
                    incident,
                    current,
                    DeliveryState.ERROR,
                    business_now,
                    error=f"JIRA_POLL_{error.code.removeprefix('JIRA_')}",
                )
            if ticket:
                await db.execute(
                    update(WebhookReceipt)
                    .where(
                        WebhookReceipt.workspace_id == self.workspace_id,
                        WebhookReceipt.incident_id == incident.id,
                        WebhookReceipt.received_at <= now,
                        WebhookReceipt.processed_at.is_(None),
                    )
                    .values(processed_at=now)
                )
                received_during_poll = await db.scalar(
                    select(WebhookReceipt.id)
                    .where(
                        WebhookReceipt.workspace_id == self.workspace_id,
                        WebhookReceipt.incident_id == incident.id,
                        WebhookReceipt.processed_at.is_(None),
                    )
                    .limit(1)
                )
                if received_during_poll is not None:
                    current.next_poll_at = self.clock.now()
        return True

    async def run(self, stop):
        try:
            if self.mode == "disabled":
                return
            while not stop.is_set():
                try:
                    delivered = await self.deliver_one()
                    polled = await self.poll_one()
                    if delivered or polled:
                        continue
                except Exception as exc:
                    log_event(LOGGER, "jira_dispatch_failed", error_type=type(exc).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=0.5)
                except TimeoutError:
                    pass
        finally:
            if isinstance(self.provider, JiraCloud):
                await self.provider.client.aclose()
