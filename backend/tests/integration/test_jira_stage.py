import asyncio
import hashlib
import hmac
import json
from dataclasses import replace
from datetime import timedelta
from uuid import UUID

from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import func, select, update
from test_inventory_stage import PREFIX, run_worker, submit
from test_inventory_stage import browser_api as browser_api
from test_inventory_stage import demo as demo

from app.db import database
from app.domain.clock import FrozenClock, SystemClock
from app.integrations.dispatcher import Dispatcher, correlation
from app.integrations.dry_run import DryRunTicketProvider
from app.integrations.tickets import TicketError, adf
from app.main import create_app
from app.models.catalog import Listing
from app.models.incidents import Incident, OutboxEvent
from app.models.jira import DryRunIssue, JiraLink, WebhookReceipt
from app.workspaces import WORKSPACE_ID


def scenario(client, headers, settings, name):
    result = submit(client, headers, "/simulator/trigger", body={"scenario": name})
    assert result.status_code == 202, result.text
    run_worker(settings)


def get_incident(client):
    return client.get(f"{PREFIX}/incidents", params={"rule_type": "INV_STOCKOUT"}).json()["items"][
        0
    ]


class LostResult(DryRunTicketProvider):
    creates = 0
    comments = 0
    visible = False

    async def find_by_correlation(self, label):
        return await super().find_by_correlation(label) if self.visible else None

    async def create_ticket(self, *args):
        self.creates += 1
        await super().create_ticket(*args)
        raise TicketError("JIRA_TRANSPORT", ambiguous=True)

    async def find_comment(self, key, marker):
        return self.visible and await super().find_comment(key, marker)

    async def add_comment(self, *args):
        self.comments += 1
        await super().add_comment(*args)
        raise TicketError("JIRA_TRANSPORT", ambiguous=True)


def test_create_and_comment_ambiguity_recovers_without_second_post(demo, browser_api):
    client, headers = browser_api
    scenario(client, headers, demo, "FLASH_SALE")
    item = get_incident(client)
    incident_id, listing_id = UUID(item["id"]), UUID(item["listing_id"])
    start = SystemClock().now()

    async def perform(action, *, visible, seconds):
        engine, sessions = database(demo)
        clock = FrozenClock(start + timedelta(seconds=seconds))
        provider = LostResult(sessions, WORKSPACE_ID, clock)
        provider.visible = visible
        try:
            dispatcher = Dispatcher(sessions, demo, WORKSPACE_ID, clock, provider)
            assert await dispatcher.deliver_one()
            async with sessions() as db:
                event = await db.scalar(
                    select(OutboxEvent).where(
                        OutboxEvent.incident_id == incident_id, OutboxEvent.action == action
                    )
                )
                return event.status, provider.creates, provider.comments
        finally:
            await engine.dispose()

    assert asyncio.run(perform("CREATE", visible=False, seconds=1)) == ("UNKNOWN_REMOTE", 1, 0)
    assert asyncio.run(perform("CREATE", visible=False, seconds=20)) == ("UNKNOWN_REMOTE", 0, 0)
    assert asyncio.run(perform("CREATE", visible=True, seconds=90)) == ("DONE", 0, 0)
    idea = client.get(f"{PREFIX}/incidents/{incident_id}").json()
    assert idea["jira"]["issue_key"] == "DEMO-1"

    async def lower_severity():
        engine, sessions = database(demo)
        try:
            async with sessions.begin() as db:
                listing = await db.get(Listing, listing_id)
                listing.lead_time_days = 7
                listing.safety_buffer_days = 5
        finally:
            await engine.dispose()

    asyncio.run(lower_severity())
    assert submit(client, headers).status_code == 202
    run_worker(demo)
    assert asyncio.run(perform("UPDATE", visible=False, seconds=100)) == ("UNKNOWN_REMOTE", 0, 1)
    assert asyncio.run(perform("UPDATE", visible=True, seconds=120)) == ("DONE", 0, 0)

    async def stored():
        engine, sessions = database(demo)
        try:
            async with sessions() as db:
                dry_issue = await db.scalar(select(DryRunIssue))
                assert len(dry_issue.comments) == 1
                assert await db.scalar(select(func.count()).select_from(DryRunIssue)) == 1
        finally:
            await engine.dispose()

    asyncio.run(stored())


def test_legacy_resolved_events_skip_and_invalid_transition_dead_letters(demo, browser_api):
    client, headers = browser_api
    scenario(client, headers, demo, "FLASH_SALE")
    scenario(client, headers, demo, "RESTOCK")

    class InvalidTransition(DryRunTicketProvider):
        async def get_transitions(self, key):
            return {}

    async def drain(*, bad_transition=False):
        engine, sessions = database(demo)
        try:
            # The test host clock can move backward between sync and outbox dispatch.
            clock = FrozenClock(SystemClock().now() + timedelta(minutes=5))
            provider = InvalidTransition(sessions, WORKSPACE_ID, clock) if bad_transition else None
            worker = Dispatcher(sessions, demo, WORKSPACE_ID, clock, provider=provider)
            while await worker.deliver_one():
                pass
            async with sessions() as db:
                return (
                    await db.scalar(select(func.count()).select_from(DryRunIssue)),
                    list(await db.scalars(select(OutboxEvent).order_by(OutboxEvent.created_at))),
                )
        finally:
            await engine.dispose()

    count, events = asyncio.run(drain())
    assert count == 0 and [event.status for event in events] == ["SKIPPED", "SKIPPED"]
    assert submit(client, headers, "/simulator/reset", body={"confirm": True}).status_code == 202
    run_worker(demo)
    scenario(client, headers, demo, "FLASH_SALE")
    count, _ = asyncio.run(drain())
    assert count == 1
    scenario(client, headers, demo, "RESTOCK")
    count, events = asyncio.run(drain(bad_transition=True))
    assert count == 1 and events[-1].status == "ERROR"
    assert events[-1].last_error == "JIRA_INVALID_TRANSITION"


def test_signed_webhook_is_deduplicated_and_poll_ignores_older_updates(demo, browser_api):
    client, headers = browser_api
    scenario(client, headers, demo, "FLASH_SALE")
    incident_id = UUID(get_incident(client)["id"])
    secret = "a-long-test-only-webhook-secret"
    live = demo.model_copy(
        update={
            "app_mode": "local",
            "jira_mode": "live",
            "jira_project_key": "OPS",
            "jira_done_status_id": "done",
            "jira_webhook_secret": SecretStr(secret),
            "session_secret": SecretStr("s" * 40),
            "admin_password": SecretStr("local-test-password"),
        }
    )

    async def make_link():
        engine, sessions = database(demo)
        try:
            assert await Dispatcher(sessions, demo, WORKSPACE_ID).deliver_one()
            async with sessions.begin() as db:
                link = await db.scalar(select(JiraLink))
                link.mode, link.issue_key = "live", "OPS-1"
                return link.external_updated_at
        finally:
            await engine.dispose()

    old = asyncio.run(make_link())
    content = json.dumps(
        {"issue": {"key": "OPS-1", "fields": {"project": {"key": "OPS"}, "status": {"id": "done"}}}}
    ).encode()
    signature = "sha256=" + hmac.new(secret.encode(), content, hashlib.sha256).hexdigest()
    path = f"{PREFIX}/webhooks/jira"
    with TestClient(create_app(live), base_url=live.app_base_url) as receiver:
        assert receiver.post(path, content=content).status_code == 401
        assert (
            receiver.post(
                path, content=content + b" ", headers={"X-Hub-Signature": signature}
            ).status_code
            == 401
        )
        signed = {"X-Hub-Signature": signature, "X-Atlassian-Webhook-Identifier": "delivery-1"}
        assert receiver.post(path, content=content, headers=signed).status_code == 202
        assert receiver.post(path, content=content, headers=signed).status_code == 200

    async def poll(updated_at):
        engine, sessions = database(demo)
        try:

            class Poll(DryRunTicketProvider):
                async def get_ticket(self, key):
                    source = await super().get_ticket("DEMO-1")
                    return replace(
                        source, key=key, status_id="done", status_name="Done", updated_at=updated_at
                    )

            clock = FrozenClock(SystemClock().now() + timedelta(seconds=10))
            async with sessions.begin() as db:
                await db.execute(update(JiraLink).values(next_poll_at=clock.now()))
            dispatcher = Dispatcher(
                sessions, live, WORKSPACE_ID, clock, Poll(sessions, WORKSPACE_ID, clock)
            )
            assert await dispatcher.poll_one()
            async with sessions() as db:
                assert await db.scalar(select(func.count()).select_from(WebhookReceipt)) == 1
                receipt = await db.scalar(select(WebhookReceipt))
                assert receipt.processed_at
                incident = await db.get(Incident, incident_id)
                return incident.business_state, incident.workflow_state
        finally:
            await engine.dispose()

    assert asyncio.run(poll(old - timedelta(seconds=1))) == ("ACTIVE", "OPEN")
    assert asyncio.run(poll(old + timedelta(seconds=1))) == ("ACTIVE", "DONE")


def test_rate_limit_dead_letter_and_operator_link(demo, browser_api):
    client, headers = browser_api
    scenario(client, headers, demo, "FLASH_SALE")
    incident_id = UUID(get_incident(client)["id"])
    origin = SystemClock().now()

    class RateLimited(DryRunTicketProvider):
        async def create_ticket(self, *args):
            raise TicketError("JIRA_RATE_LIMITED", retryable=True, delay=45)

    async def send():
        engine, sessions = database(demo)
        try:
            for elapsed in (1, 30, 46, 91):
                clock = FrozenClock(origin + timedelta(seconds=elapsed))
                provider = RateLimited(sessions, WORKSPACE_ID, clock)
                dispatcher = Dispatcher(sessions, demo, WORKSPACE_ID, clock, provider)
                assert await dispatcher.deliver_one() is (elapsed != 30)
            async with sessions() as db:
                event = await db.scalar(select(OutboxEvent))
                assert (event.status, event.attempts, event.last_error) == (
                    "ERROR",
                    3,
                    "JIRA_RATE_LIMITED",
                )
            provider = DryRunTicketProvider(sessions, WORKSPACE_ID)
            return await provider.create_ticket(
                correlation(WORKSPACE_ID, incident_id),
                "Existing issue",
                adf("Evidence"),
                "CRITICAL",
            )
        finally:
            await engine.dispose()

    remote = asyncio.run(send())
    detail = f"{PREFIX}/incidents/{incident_id}"
    view = client.get(detail).json()
    assert view["jira"]["can_retry"] and view["jira"]["last_error"] == "JIRA_RATE_LIMITED"
    assert (
        client.post(
            f"{detail}/jira/retry", headers=headers, json={"expected_version": view["version"] - 1}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{detail}/jira/retry", headers=headers, json={"expected_version": view["version"]}
        ).status_code
        == 202
    )
    current = client.get(detail).json()
    assert (
        client.post(
            f"{detail}/jira/link",
            headers=headers,
            json={"expected_version": current["version"], "issue_key": remote.key},
        ).status_code
        == 202
    )

    async def link():
        engine, sessions = database(demo)
        try:
            dispatcher = Dispatcher(sessions, demo, WORKSPACE_ID)
            assert await dispatcher.deliver_one()
            assert not await dispatcher.deliver_one()
            async with sessions() as db:
                assert await db.scalar(select(func.count()).select_from(DryRunIssue)) == 1
        finally:
            await engine.dispose()

    asyncio.run(link())
    assert client.get(detail).json()["jira"]["issue_key"] == remote.key
