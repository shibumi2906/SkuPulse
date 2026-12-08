import asyncio
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import func, select
from test_intelligence_stage import drain
from test_inventory_stage import PREFIX, run_worker, submit
from test_inventory_stage import browser_api as browser_api
from test_inventory_stage import demo as demo

from app.db import database
from app.domain.clock import FrozenClock, SystemClock
from app.integrations.dispatcher import Dispatcher
from app.models.jira import DryRunIssue
from app.workspaces import WORKSPACE_ID


def test_combined_scenario_replay_and_reconcile(demo, browser_api):
    client, headers = browser_api
    scenario = {"scenario": "FEE_AND_OFFER"}
    path = "/simulator/trigger"
    result = submit(client, headers, path, key="combined", body=scenario)
    assert result.status_code == 202
    run_worker(demo)
    assert submit(client, headers, path, key="combined", body=scenario).json() == result.json()

    def active():
        return {
            row["rule_type"]: row
            for row in client.get(
                f"{PREFIX}/incidents", params={"business_state": "ACTIVE"}
            ).json()["items"]
        }

    rows = active()
    assert set(rows) == {"FEE_VARIANCE", "OFFER_LOST"}
    fee, offer = rows["FEE_VARIANCE"], rows["OFFER_LOST"]
    assert fee["severity"] == offer["severity"] == "CRITICAL"
    assert Decimal(fee["impact_amount"]) == 120 and fee["impact_kind"] == "ACTUAL_CHARGE_VARIANCE"
    assert Decimal(offer["impact_amount"]) == 1000 and offer["impact_kind"] == "REVENUE_AT_RISK"
    assert submit(client, headers).status_code == 202
    run_worker(demo)

    async def deliver():
        engine, sessions = database(demo)
        try:
            clock = FrozenClock(SystemClock().now() + timedelta(minutes=5))
            worker = Dispatcher(sessions, demo, WORKSPACE_ID, clock)
            while await worker.deliver_one():
                pass
            async with sessions() as db:
                assert await db.scalar(select(func.count()).select_from(DryRunIssue)) == 2
        finally:
            await engine.dispose()

    asyncio.run(deliver())
    asyncio.run(drain(demo))
    fee_url = f"{PREFIX}/incidents/{fee['id']}"
    detail = client.get(fee_url).json()
    assert detail["ai"]["output"]["draft"]["kind"] == "FEE_DISPUTE"
    action = {"action": "RECONCILE", "expected_version": detail["version"]}
    assert client.post(f"{fee_url}/actions", headers=headers, json=action).status_code == 422
    action = {
        **action,
        "reason": "Verified correction against the statement.",
        "evidence_reference": "STATEMENT-42",
    }
    reconciled = client.post(f"{fee_url}/actions", headers=headers, json=action)
    assert reconciled.status_code == 200 and reconciled.json()["business_state"] == "RESOLVED"
    assert reconciled.json()["evidence"]["evidence_reference"] == "STATEMENT-42"
    assert submit(client, headers).status_code == 202
    run_worker(demo)
    assert set(active()) == {"OFFER_LOST"}
    assert submit(client, headers, "/simulator/reset", body={"confirm": True}).status_code == 202
    run_worker(demo)
    assert not active()
    asyncio.run(deliver())
    assert client.get(f"{PREFIX}/incidents/{offer['id']}").json()["jira"]["status"] == "Done"
