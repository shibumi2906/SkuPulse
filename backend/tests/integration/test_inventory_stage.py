import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.api.auth import current_session
from app.bootstrap import initialize
from app.db import database, migration_config
from app.domain.clock import FrozenClock, SystemClock
from app.domain.inventory import RuleType
from app.domain.jobs import JobKind, JobStatus
from app.jobs.queue import LeaseLost, claim, enqueue, finish, heartbeat, retry_or_fail
from app.jobs.worker import process_one
from app.main import create_app
from app.models.catalog import DailyMetric, InventorySnapshot, Listing
from app.models.foundation import Workspace
from app.models.incidents import Incident, OutboxEvent
from app.models.inventory import AnalyticsResult, AuditEvent, Job, RuleConfig, SyncRun
from app.workspaces import WORKSPACE_ID, seed_workspace

PREFIX = "/api/v1"
ORIGIN = "http://localhost:8080"


@pytest.fixture
def demo(migrated):
    asyncio.run(initialize(migrated))
    return migrated


@pytest.fixture
def browser_api(demo):
    with TestClient(create_app(demo), base_url=ORIGIN) as client:
        login = client.post(f"{PREFIX}/auth/login", headers={"Origin": ORIGIN}, json={})
        headers = {"Origin": ORIGIN, "X-CSRF-Token": login.json()["csrf_token"]}
        yield client, headers


def submit(client, headers, path="/sync/run", key=None, body=None):
    return client.post(
        f"{PREFIX}{path}",
        headers={**headers, "Idempotency-Key": key or str(uuid4())},
        json=body or {},
    )


def run_worker(demo, technical_now=None, expected_id=None):
    async def run():
        engine, sessions = database(demo)
        try:
            technical = FrozenClock(technical_now or SystemClock().now())
            async with sessions.begin() as db:
                lease = await claim(db, demo, WORKSPACE_ID, technical.now())
            assert lease is not None
            if expected_id:
                assert str(lease.job_id) == expected_id
            await process_one(sessions, demo, technical, lease)
        finally:
            await engine.dispose()

    asyncio.run(run())


def forecast(client):
    response = client.get(f"{PREFIX}/inventory/runway", params={"q": "FLASH-001"})
    assert response.status_code == 200, response.text
    rows = response.json()["items"]
    assert len(rows) == 1
    response = client.get(f"{PREFIX}/inventory/{rows[0]['listing_id']}/forecast")
    assert response.status_code == 200, response.text
    return response.json()


def test_sync_persistence_and_scenarios(demo, browser_api):
    client, headers = browser_api
    assert client.get(f"{PREFIX}/dashboard/overview").json()["as_of"] is None
    assert (
        submit(client, headers, "/simulator/trigger", body={"scenario": "UNSUPPORTED"}).json()[
            "error"
        ]["code"]
        == "NOT_AVAILABLE_IN_RELEASE"
    )
    assert (
        submit(client, headers, "/simulator/trigger", body={"scenario": "RESTOCK"}).status_code
        == 409
    )

    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [executor.submit(submit, client, headers, key="first-sync") for _ in range(2)]
        results = [request.result() for request in requests]
    assert all(response.status_code == 202 for response in results)
    job = results[0].json()["job_id"]
    assert results[1].json()["job_id"] == job
    assert submit(client, headers, key="first-sync").json()["job_id"] == job
    assert submit(client, headers).status_code == 409
    assert submit(client, headers, "/simulator/reset", body={"confirm": True}).status_code == 409
    assert (
        submit(
            client, headers, "/simulator/reset", key="first-sync", body={"confirm": True}
        ).json()["error"]["code"]
        == "IDEMPOTENCY_CONFLICT"
    )
    assert client.get(f"{PREFIX}/jobs/{job}").json()["status"] == "PENDING"
    run_worker(demo, expected_id=job)
    assert client.get(f"{PREFIX}/jobs/{job}").json()["status"] == "SUCCEEDED"
    baseline = forecast(client)
    assert baseline["listing"]["risk"] == "HEALTHY" and float(baseline["listing"]["dos"]) == 24
    assert baseline["listing"]["shortage"] == 25
    account = baseline["listing"]["account"]["id"]
    scoped = client.get(f"{PREFIX}/dashboard/overview", params={"account_id": account})
    assert scoped.status_code == 200 and scoped.json()["listings"] == 13

    flash = submit(
        client, headers, "/simulator/trigger", key="flash", body={"scenario": "FLASH_SALE"}
    )
    assert flash.status_code == 202, flash.text
    run_worker(demo)
    flashed = forecast(client)
    assert flashed["listing"]["risk"] == "CRITICAL" and flashed["listing"]["shortage"] == 9
    assert flashed["listing"]["stock"] == 130
    assert flashed["listing"]["expedite"] is True
    assert flashed["rules"][0]["condition"] == "TRUE"
    assert client.get(f"{PREFIX}/dashboard/overview").json()["at_risk_skus"] == 1
    assert (
        submit(
            client, headers, "/simulator/trigger", key="flash", body={"scenario": "FLASH_SALE"}
        ).json()
        == flash.json()
    )
    assert (
        submit(client, headers, "/simulator/trigger", body={"scenario": "FLASH_SALE"}).status_code
        == 409
    )

    assert submit(client, headers).status_code == 202
    run_worker(demo)
    assert forecast(client)["listing"]["stock"] == 130
    restock = submit(client, headers, "/simulator/trigger", body={"scenario": "RESTOCK"})
    assert restock.status_code == 202, restock.text
    run_worker(demo)
    restored = forecast(client)
    assert restored["listing"]["stock"] == 1030 and restored["listing"]["risk"] == "HEALTHY"
    assert sum(point["receipts"] for point in restored["curve"]) == 0

    csv_account = client.post(
        f"{PREFIX}/accounts",
        headers=headers,
        json={
            "name": "Operator import",
            "external_account_id": "kept-source",
            "marketplace_code": "US",
            "timezone": "UTC",
            "currency": "USD",
        },
    )
    assert csv_account.status_code == 201
    product = b"sku,title,category,priority,active\nKEPT-001,Operator Product,,false,true\n"
    receipt = client.post(
        f"{PREFIX}/imports/commit",
        headers=headers,
        data={
            "account_id": csv_account.json()["id"],
            "dataset": "products",
            "expected_hash": sha256(product).hexdigest(),
        },
        files={"file": ("products.csv", product)},
    )
    assert receipt.status_code == 201
    assert submit(client, headers, "/simulator/reset", body={"confirm": True}).status_code == 202
    run_worker(demo)
    reset = forecast(client)
    assert (
        reset["listing"]["stock"] == 240
        and reset["listing"]["as_of"] == baseline["listing"]["as_of"]
    )
    assert reset["evidence"]["velocity"] == baseline["evidence"]["velocity"]
    history = client.get(f"{PREFIX}/imports").json()
    assert any(item["id"] == receipt.json()["import_id"] for item in history["items"])
    assert client.get(f"{PREFIX}/accounts").json()["total"] == 3
    assert client.get(f"{PREFIX}/jobs/{uuid4()}").status_code == 404

    async def audit():
        engine, sessions = database(demo)
        try:
            async with sessions() as db:
                assert (await db.scalar(select(func.count()).select_from(DailyMetric))) == 1500
                assert (await db.scalar(select(func.count()).select_from(InventorySnapshot))) == 25
                assert (await db.scalar(select(func.count()).select_from(AuditEvent))) == 3
                assert (await db.scalar(select(func.count()).select_from(AnalyticsResult))) == 125
        finally:
            await engine.dispose()

    asyncio.run(audit())


def test_technical_time_and_simulated_staleness(demo, browser_api):
    client, headers = browser_api
    technical = SystemClock().now() + timedelta(hours=72)
    assert submit(client, headers).status_code == 202
    run_worker(demo, technical)
    assert forecast(client)["listing"]["quality"]["status"] == "COMPLETE"
    assert client.get(f"{PREFIX}/dashboard/overview").json()["data_stale"] == 0

    async def advance():
        engine, sessions = database(demo)
        try:
            async with sessions.begin() as db:
                workspace = await db.get(Workspace, WORKSPACE_ID)
                workspace.demo_as_of += timedelta(hours=37)
        finally:
            await engine.dispose()

    asyncio.run(advance())
    assert submit(client, headers).status_code == 202
    run_worker(demo, technical + timedelta(seconds=5))
    info = forecast(client)
    assert info["listing"]["quality"]["status"] == "STALE"
    assert info["listing"]["risk"] == "UNKNOWN"
    assert info["rules"][0]["condition"] == "UNKNOWN"
    assert client.get(f"{PREFIX}/dashboard/overview").json()["data_stale"] == 5
    rule = client.put(
        f"{PREFIX}/rules/DATA_STALE",
        headers=headers,
        json={"enabled": True, "params": {"stale_hours": 100}, "expected_version": 0},
    )
    assert rule.status_code == 200
    account = info["listing"]["account"]["id"]
    assert submit(client, headers, body={"account_ids": [account]}).status_code == 202
    run_worker(demo, technical + timedelta(seconds=10))
    assert client.get(f"{PREFIX}/dashboard/overview").json()["data_stale"] == 2
    assert (
        client.get(f"{PREFIX}/dashboard/overview", params={"account_id": account}).json()[
            "data_stale"
        ]
        == 0
    )


def test_expired_lease_reclaims_and_fences_stale_worker(demo):
    async def exercise():
        engine, sessions = database(demo)
        now = SystemClock().now()
        try:
            async with sessions.begin() as db:
                job = await enqueue(db, WORKSPACE_ID, JobKind.SYNC, "lease", {}, now)
            async with sessions.begin() as db:
                first = await claim(db, demo, WORKSPACE_ID, now)
            async with sessions.begin() as db:
                assert await heartbeat(db, first, now + timedelta(seconds=15))
            async with sessions.begin() as db:
                assert await claim(db, demo, WORKSPACE_ID, now + timedelta(seconds=61)) is None
            recovered_time = now + timedelta(seconds=76)
            async with sessions.begin() as db:
                second = await claim(db, demo, WORKSPACE_ID, recovered_time)
            assert second.job_id == job.id and second.attempts == 2
            assert second.run_id == first.run_id and second.token != first.token
            with pytest.raises(LeaseLost):
                async with sessions.begin() as db:
                    await finish(db, first, recovered_time, JobStatus.SUCCEEDED, {}, 0)
            await process_one(sessions, demo, FrozenClock(recovered_time), second)
            async with sessions() as db:
                stored = await db.get(Job, job.id)
                run = await db.get(SyncRun, second.run_id)
                assert stored.status == JobStatus.SUCCEEDED and stored.attempts == 2
                assert run.as_of == demo.demo_as_of
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_retry_deadlines_and_maximum_attempts(demo):
    async def exercise():
        engine, sessions = database(demo)
        now = SystemClock().now()
        try:
            async with sessions.begin() as db:
                job = await enqueue(db, WORKSPACE_ID, JobKind.SYNC, "retry", {}, now)
            for number, delta in enumerate((0, 4, 18), start=1):
                instant = now + timedelta(seconds=delta)
                async with sessions.begin() as db:
                    lease = await claim(db, demo, WORKSPACE_ID, instant)
                assert lease.attempts == number
                async with sessions.begin() as db:
                    await retry_or_fail(db, lease, instant, "JOB_FAILED", permanent=False)
                async with sessions() as db:
                    saved = await db.get(Job, job.id)
                    assert saved.lease_token is None
                    if number < 3:
                        assert saved.status == JobStatus.PENDING and saved.available_at > instant
                    else:
                        assert saved.status == JobStatus.FAILED and saved.error == "JOB_FAILED"
        finally:
            await engine.dispose()

    asyncio.run(exercise())


def test_rule_version_and_null_default_uniqueness(demo, browser_api):
    client, headers = browser_api
    assert (
        client.patch(f"{PREFIX}/settings", json={"timezone": "Asia/Jerusalem"}).status_code == 403
    )
    settings = client.patch(
        f"{PREFIX}/settings",
        headers=headers,
        json={
            "timezone": "Asia/Jerusalem",
            "base_currency": "EUR",
        },
    )
    assert settings.status_code == 200 and settings.json()["base_currency"] == "EUR"
    rules = client.get(f"{PREFIX}/rules").json()
    assert len(rules) == 9 and all(row["version"] == 0 for row in rules)
    body = {"enabled": False, "params": {}, "expected_version": 0}
    update = client.put(f"{PREFIX}/rules/INV_STOCKOUT", headers=headers, json=body)
    assert update.status_code == 200 and update.json()["version"] == 1
    assert client.put(f"{PREFIX}/rules/INV_STOCKOUT", headers=headers, json=body).status_code == 409
    given = {"enabled": True, "params": {"min_days_7": 8}, "expected_version": 1}
    assert (
        client.put(f"{PREFIX}/rules/INV_STOCKOUT", headers=headers, json=given).status_code == 422
    )
    assert submit(client, headers).status_code == 202
    run_worker(demo)
    disabled = forecast(client)
    assert disabled["listing"]["risk"] == "UNKNOWN"
    assert all(row["rule_type"] != "INV_STOCKOUT" for row in disabled["rules"])

    async def duplicate():
        engine, sessions = database(demo)
        try:
            with pytest.raises(IntegrityError):
                async with sessions.begin() as db:
                    db.add(
                        RuleConfig(
                            id=uuid4(),
                            workspace_id=WORKSPACE_ID,
                            rule_type=RuleType.INV_STOCKOUT,
                            listing_id=None,
                            enabled=True,
                            params={},
                            version=1,
                        )
                    )
        finally:
            await engine.dispose()

    asyncio.run(duplicate())


def test_upgrade_from_stage_two_and_local_simulator_forbidden(demo_settings):
    command.upgrade(migration_config(), "0002_catalog")
    asyncio.run(seed_workspace(demo_settings))
    command.upgrade(migration_config(), "0003_inventory")
    command.upgrade(migration_config(), "head")
    command.check(migration_config())
    local = demo_settings.model_copy(update={"app_mode": "local"})
    from pydantic import SecretStr

    local = local.model_copy(
        update={
            "session_secret": SecretStr(uuid4().hex + uuid4().hex),
            "admin_password": SecretStr(uuid4().hex),
        }
    )
    with TestClient(create_app(local), base_url=ORIGIN) as client:
        login = client.post(
            f"{PREFIX}/auth/login",
            headers={"Origin": ORIGIN},
            json={"password": local.admin_password.get_secret_value()},
        )
        headers = {"Origin": ORIGIN, "X-CSRF-Token": login.json()["csrf_token"]}
        assert (
            submit(client, headers, "/simulator/reset", body={"confirm": True}).status_code == 403
        )
        assert client.get(f"{PREFIX}/inventory/{UUID(int=9)}/forecast").status_code == 404


def test_incident_episode_replay_and_manual_close(demo, browser_api):
    client, headers = browser_api
    flash_path = "/simulator/trigger"
    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [
            executor.submit(
                submit, client, headers, flash_path, "incident-flash", {"scenario": "FLASH_SALE"}
            )
            for _ in range(2)
        ]
        first, repeated = [request.result() for request in requests]
    assert first.status_code == repeated.status_code == 202
    assert first.json() == repeated.json()
    run_worker(demo, expected_id=first.json()["job_id"])

    incident_list = f"{PREFIX}/incidents"
    active = {"business_state": "ACTIVE"}
    entries = client.get(incident_list, params=active).json()
    assert entries["total"] == 1
    row = entries["items"][0]
    incident_id = row["id"]
    url = f"{incident_list}/{incident_id}"
    assert row["delivery_state"] == "NOT_CONFIGURED"
    assert row["severity"] == "CRITICAL"
    assert forecast(client)["listing"]["incident"]["id"] == incident_id
    overview = client.get(
        f"{PREFIX}/dashboard/overview", params={"account_id": row["account"]["id"]}
    )
    assert overview.json()["active_incidents"] == 1

    def event_types():
        return [event["type"] for event in client.get(f"{url}/events").json()["items"]]

    assert event_types() == ["DETECTED"]
    assert submit(client, headers).status_code == 202
    run_worker(demo)
    assert event_types() == ["DETECTED"]

    close = {"action": "CLOSE_WORKFLOW", "expected_version": row["version"]}
    assert client.post(f"{url}/actions", json=close).status_code == 403
    assert client.post(f"{url}/actions", headers=headers, json=close).status_code == 422
    close["reason"] = "Warehouse team owns the follow-up."
    response = client.post(f"{url}/actions", headers=headers, json=close)
    assert response.status_code == 200, response.text
    assert response.json()["business_state"] == "ACTIVE"
    assert response.json()["workflow_state"] == "DONE"
    assert response.json()["resolved_at"] is None
    assert client.post(f"{url}/actions", headers=headers, json=close).status_code == 409
    assert event_types() == ["WORKFLOW_CLOSED", "DETECTED"]

    assert submit(client, headers, flash_path, body={"scenario": "RESTOCK"}).status_code == 202
    run_worker(demo)
    resolved = client.get(url).json()
    assert resolved["business_state"] == "RESOLVED" and resolved["resolved_at"]
    assert event_types() == ["RESOLVED", "WORKFLOW_CLOSED", "DETECTED"]
    assert forecast(client)["listing"]["incident"] is None
    assert client.get(incident_list, params=active).json()["total"] == 0

    assert submit(client, headers, "/simulator/reset", body={"confirm": True}).status_code == 202
    run_worker(demo)
    assert submit(client, headers, flash_path, body={"scenario": "FLASH_SALE"}).status_code == 202
    run_worker(demo)
    recurrence = client.get(incident_list, params=active).json()["items"][0]
    assert recurrence["id"] != incident_id
    assert recurrence["episode_no"] == 2

    async def verify_outbox_and_audit():
        engine, sessions = database(demo)
        try:
            async with sessions() as db:
                rows = await db.scalars(
                    select(OutboxEvent).where(OutboxEvent.incident_id == UUID(incident_id))
                )
                assert sorted((item.action, item.status, item.attempts) for item in rows) == [
                    ("CREATE", "PENDING", 0),
                    ("RESOLVE", "PENDING", 0),
                ]
                audit = await db.scalar(
                    select(AuditEvent).where(
                        AuditEvent.event_type == "INCIDENT_WORKFLOW_CLOSED",
                        AuditEvent.resource_id == UUID(incident_id),
                    )
                )
                assert audit.event_metadata["reason"] == close["reason"]
                active_row = await db.get(Incident, UUID(recurrence["id"]))
                fields = {
                    column.key: getattr(active_row, column.key)
                    for column in Incident.__table__.columns
                    if column.key not in {"id", "created_at", "updated_at", "episode_no"}
                }
                db.add(Incident(id=uuid4(), episode_no=99, **fields))
                with pytest.raises(IntegrityError, match="uq_incidents_active_fingerprint"):
                    await db.flush()
        finally:
            await engine.dispose()

    asyncio.run(verify_outbox_and_audit())


def test_incident_escalation_suppression_unknown_and_dismissal(demo, browser_api):
    client, headers = browser_api
    assert (
        submit(client, headers, "/simulator/trigger", body={"scenario": "FLASH_SALE"}).status_code
        == 202
    )
    run_worker(demo)
    row = client.get(f"{PREFIX}/incidents", params={"rule_type": "INV_STOCKOUT"}).json()["items"][0]
    path = f"{PREFIX}/incidents/{row['id']}"

    async def edit_facts(*, stock=None, hours=0, lead=None):
        engine, sessions = database(demo)
        try:
            async with sessions.begin() as db:
                listing_id = UUID(row["listing_id"])
                if stock is not None:
                    observation = await db.scalar(
                        select(InventorySnapshot)
                        .where(
                            InventorySnapshot.listing_id == listing_id,
                            InventorySnapshot.workspace_id == WORKSPACE_ID,
                        )
                        .order_by(InventorySnapshot.observed_at.desc())
                        .limit(1)
                    )
                    observation.available_qty = stock
                if lead is not None:
                    listing = await db.get(Listing, listing_id)
                    listing.lead_time_days = lead
                    listing.safety_buffer_days = 5
                if hours:
                    workspace = await db.get(Workspace, WORKSPACE_ID)
                    workspace.demo_as_of += timedelta(hours=hours)
        finally:
            await engine.dispose()

    def sync():
        assert submit(client, headers).status_code == 202
        run_worker(demo)
        return client.get(path).json()

    def action(kind, current, **fields):
        response = client.post(
            f"{path}/actions",
            headers=headers,
            json={
                "action": kind,
                "expected_version": current["version"],
                **fields,
            },
        )
        assert response.status_code == 200, response.text
        return response.json()

    asyncio.run(edit_facts(lead=7))
    warning = sync()
    assert warning["severity"] == "WARNING"
    dismissed = action("DISMISS", warning, reason="Monitor the inbound delivery.")
    assert (dismissed["business_state"], dismissed["workflow_state"]) == ("ACTIVE", "DISMISSED")
    asyncio.run(edit_facts(lead=12))
    critical = sync()
    assert (critical["severity"], critical["workflow_state"]) == ("CRITICAL", "OPEN")

    future = datetime.fromisoformat(critical["last_seen_at"]) + timedelta(minutes=30)
    action("SNOOZE", critical, until=future.isoformat())
    asyncio.run(edit_facts(hours=1))
    assert sync()["workflow_state"] == "OPEN"
    timeline = {event["type"] for event in client.get(f"{path}/events").json()["items"]}
    assert {"SEVERITY_CHANGED", "SUPPRESSION_EXPIRED", "SUPPRESSION_LIFTED"} <= timeline

    asyncio.run(edit_facts(hours=37))
    unknown = sync()
    assert unknown["business_state"] == "ACTIVE" and unknown["quality_warning"]
    assert (
        client.get(f"{PREFIX}/incidents", params={"rule_type": "DATA_STALE"}).json()["total"] == 5
    )

    async def verify_updates():
        engine, sessions = database(demo)
        try:
            async with sessions() as db:
                events = list(
                    await db.scalars(
                        select(OutboxEvent).where(
                            OutboxEvent.incident_id == UUID(row["id"]),
                            OutboxEvent.action == "UPDATE",
                        )
                    )
                )
                assert {event.payload["severity"] for event in events} == {"WARNING", "CRITICAL"}
        finally:
            await engine.dispose()

    asyncio.run(verify_updates())


def test_incident_api_scope(demo, browser_api):
    client, headers = browser_api
    assert (
        submit(client, headers, "/simulator/trigger", body={"scenario": "FLASH_SALE"}).status_code
        == 202
    )
    run_worker(demo)
    api_path = f"{PREFIX}/incidents"
    row = client.get(api_path).json()["items"][0]
    other = uuid4()

    async def add_workspace():
        engine, sessions = database(demo)
        try:
            async with sessions.begin() as db:
                db.add(
                    Workspace(id=other, name="Other workspace", timezone="UTC", base_currency="USD")
                )
        finally:
            await engine.dispose()

    asyncio.run(add_workspace())
    client.app.dependency_overrides[current_session] = lambda: SimpleNamespace(workspace_id=other)
    try:
        path = f"{api_path}/{row['id']}"
        assert client.get(api_path).json()["total"] == 0
        assert client.get(path).status_code == 404
        assert client.get(f"{path}/events").status_code == 404
        response = client.post(
            f"{path}/actions",
            headers=headers,
            json={"action": "ACK", "expected_version": row["version"]},
        )
        assert response.status_code == 404
    finally:
        del client.app.dependency_overrides[current_session]
