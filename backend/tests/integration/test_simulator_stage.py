import asyncio
from datetime import timedelta

from test_inventory_stage import PREFIX, run_worker, submit
from test_inventory_stage import browser_api as browser_api
from test_inventory_stage import demo as demo

from app.config import Settings
from app.db import database
from app.domain.clock import FrozenClock, SystemClock
from app.integrations.dispatcher import Dispatcher
from app.intelligence.worker import IntelligenceWorker
from app.workspaces import WORKSPACE_ID


def test_demo_reset_uses_scoped_audit_and_isolates_configured_providers(
    demo, browser_api, monkeypatch
):
    client, headers = browser_api
    configured = Settings(
        **{
            **demo.model_dump(),
            "jira_mode": "live",
            "jira_base_url": "https://unused.atlassian.net",
            "jira_email": "fixture@example.invalid",
            "jira_api_token": "fixture-token",
            "jira_project_key": "TEST",
            "llm_provider": "openai",
            "llm_model": "fixture-model",
            "openai_api_key": "fixture-token",
        }
    )

    def reject_http(*args, **kwargs):
        raise AssertionError("Demo mode attempted an external HTTP client")

    monkeypatch.setattr("app.integrations.jira_cloud.httpx.AsyncClient", reject_http)
    queued = submit(client, headers, "/simulator/trigger", key="ads", body={"scenario": "AD_BURN"})
    assert queued.status_code == 202
    assert submit(client, headers, "/simulator/reset", body={"confirm": True}).status_code == 409
    run_worker(configured)
    assert (
        submit(
            client, headers, "/simulator/trigger", key="ads", body={"scenario": "AD_BURN"}
        ).json()
        == queued.json()
    )
    row = client.get(f"{PREFIX}/incidents", params={"business_state": "ACTIVE"}).json()["items"][0]

    async def drain():
        engine, sessions = database(configured)
        try:
            clock = FrozenClock(SystemClock().now() + timedelta(minutes=5))
            jira = Dispatcher(sessions, configured, WORKSPACE_ID, clock)
            ai = IntelligenceWorker(sessions, configured, WORKSPACE_ID, clock=clock)
            while await jira.deliver_one():
                pass
            while await ai.process_one():
                pass
        finally:
            await engine.dispose()

    asyncio.run(drain())
    detail_url = f"{PREFIX}/incidents/{row['id']}"
    detail = client.get(detail_url).json()
    assert detail["jira"]["mode"] == "dry_run" and detail["ai"]["provider"] == "mock"
    assert submit(client, headers, "/simulator/reset", body={"confirm": True}).status_code == 202
    run_worker(configured)
    recovered = client.get(detail_url).json()
    assert recovered["business_state"] == "RESOLVED"
    assert recovered["evidence"]["resolution"] == "SIMULATOR_RESET"
