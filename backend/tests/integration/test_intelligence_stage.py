import asyncio
from uuid import UUID

from sqlalchemy import func, select
from test_inventory_stage import PREFIX, run_worker, submit
from test_inventory_stage import browser_api as browser_api
from test_inventory_stage import demo as demo

from app.db import database
from app.intelligence.contracts import Suggestion
from app.intelligence.grounding import mock_suggestion
from app.intelligence.worker import IntelligenceWorker
from app.models.intelligence import AiAnalysis, AiDigest
from app.workspaces import WORKSPACE_ID


def flash(client, headers, demo):
    assert (
        submit(client, headers, "/simulator/trigger", body={"scenario": "FLASH_SALE"}).status_code
        == 202
    )
    run_worker(demo)
    return client.get(f"{PREFIX}/incidents", params={"rule_type": "INV_STOCKOUT"}).json()["items"][
        0
    ]


async def drain(settings, provider=None):
    engine, sessions = database(settings)
    try:
        worker = IntelligenceWorker(sessions, settings, WORKSPACE_ID, provider=provider)
        while await worker.process_one():
            pass
    finally:
        await engine.dispose()


def test_workflow_snapshot_cache_and_digest(demo, browser_api):
    client, headers = browser_api
    digest_url = f"{PREFIX}/dashboard/digest/latest"
    assert client.get(digest_url).json() is None
    assert submit(client, headers).status_code == 202
    run_worker(demo)
    assert client.get(digest_url).json()["message"] == "No active incidents."
    incident = flash(client, headers, demo)
    path = f"{PREFIX}/incidents/{incident['id']}"
    assert client.get(path).json()["ai"]["status"] == "PENDING"
    asyncio.run(drain(demo))
    loaded = client.get(path).json()
    assert loaded["ai"]["status"] == "READY"
    assert loaded["ai"]["output"]["draft"]["kind"] == "PO_REQUEST"
    assert loaded["severity"] == incident["severity"]
    assert loaded["version"] == incident["version"]
    digest = client.get(digest_url).json()
    assert digest["quality"]["coverage_percent"] == 100
    assert [entry["incident_id"] for entry in digest["entries"]] == [incident["id"]]
    assert submit(client, headers).status_code == 202
    run_worker(demo)
    asyncio.run(drain(demo))
    assert client.get(path).json()["ai"] == loaded["ai"]
    timeline = client.get(f"{path}/events").json()["items"]
    assert [item["type"] for item in timeline].count("AI_GENERATED") == 1
    assert (
        submit(client, headers, "/simulator/trigger", body={"scenario": "RESTOCK"}).status_code
        == 202
    )
    run_worker(demo)
    assert client.get(path).json()["business_state"] == "RESOLVED"
    assert client.get(digest_url).json()["entries"] == []


def test_invalid_provider_output_uses_budgeted_fallback(demo, browser_api):
    client, headers = browser_api
    incident = flash(client, headers, demo)

    class InvalidProvider:
        name = "openai"
        model = "test-model"
        calls = 0

        async def generate(self, task, evidence, schema, request_id):
            self.calls += 1
            value = mock_suggestion(evidence).model_dump()
            return Suggestion.model_validate({**value, "facts": ["freshness"]})

    async def exercise():
        engine, sessions = database(demo)
        try:
            async with sessions.begin() as db:
                row = await db.scalar(select(AiAnalysis))
                row.requested_provider = row.provider = "openai"
                row.model = "test-model"
                digest = await db.scalar(select(AiDigest).where(AiDigest.run_id == row.run_id))
                digest.call_budget = 1
            provider = InvalidProvider()
            await drain(demo, provider)
            assert provider.calls == 1
            async with sessions() as db:
                row = await db.scalar(
                    select(AiAnalysis).where(AiAnalysis.incident_id == UUID(incident["id"]))
                )
                assert row.attempts == 1 and row.error == "AI_INVALID_REFERENCE"
                assert await db.scalar(select(func.sum(AiDigest.provider_calls))) == 1
        finally:
            await engine.dispose()

    asyncio.run(exercise())
    state = client.get(f"{PREFIX}/incidents/{incident['id']}").json()
    assert state["ai"]["status"] == "FALLBACK" and state["ai"]["provider"] == "mock"
    assert state["ai"]["output"]["draft"] and state["business_state"] == "ACTIVE"
    assert client.get(f"{PREFIX}/integrations/ai").json()["fallbacks"] == 1
