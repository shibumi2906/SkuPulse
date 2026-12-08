import asyncio
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import delete, func, select
from test_intelligence_stage import drain
from test_inventory_stage import PREFIX, run_worker, submit
from test_inventory_stage import browser_api as browser_api
from test_inventory_stage import demo as demo

from app.db import database
from app.domain.clock import last_closed_date
from app.integrations.dispatcher import Dispatcher
from app.models.catalog import ChannelAccount, DailyMetric, ExchangeRate
from app.models.foundation import Workspace
from app.models.jira import DryRunIssue
from app.workspaces import WORKSPACE_ID


def test_overview_persists_finance_and_exposes_partial_fx(demo, browser_api):
    client, headers = browser_api
    path = f"{PREFIX}/dashboard/overview"
    assert client.get(path).json()["finance"]["series"] == []
    assert client.get(path, params={"account_id": str(uuid4())}).status_code == 404
    assert client.get(path, params={"days": 8}).status_code == 422
    assert submit(client, headers).status_code == 202
    run_worker(demo)
    usd = client.get(path, params={"currency": "USD", "days": 30}).json()["finance"]
    eur = client.get(path, params={"currency": "EUR", "days": 30}).json()["finance"]
    assert len(usd["series"]) == len(eur["series"]) == 30
    assert usd["series"][-1]["net_revenue"]["value"] != eur["series"][-1]["net_revenue"]["value"]
    assert usd["excluded_fx"] == {}

    async def remove_rates():
        engine, sessions = database(demo)
        try:
            async with sessions.begin() as db:
                await db.execute(
                    delete(ExchangeRate).where(
                        ExchangeRate.workspace_id == WORKSPACE_ID,
                        ExchangeRate.from_currency == "EUR",
                        ExchangeRate.to_currency == "USD",
                    )
                )
        finally:
            await engine.dispose()

    asyncio.run(remove_rates())
    assert client.get(path, params={"currency": "USD", "days": 30}).json()["finance"] == usd
    assert submit(client, headers).status_code == 202
    run_worker(demo)
    partial = client.get(path, params={"currency": "USD", "days": 30}).json()["finance"]
    assert partial["status"] == "PARTIAL" and partial["excluded_fx"] == {"EUR": 360}
    assert Decimal(partial["totals"]["net_revenue"]["value"]) > 0


def test_ad_burn_has_single_jira_issue_and_requires_two_distinct_healthy_days(demo, browser_api):
    client, headers = browser_api
    path = "/simulator/trigger"
    scenario = {"scenario": "AD_BURN"}
    queued = submit(client, headers, path, key="stage7-ad-burn", body=scenario)
    assert queued.status_code == 202
    run_worker(demo)

    def ads():
        items = client.get(f"{PREFIX}/incidents", params={"rule_type": "ADS_ACOS"}).json()["items"]
        assert len(items) == 1
        return client.get(f"{PREFIX}/incidents/{items[0]['id']}").json()

    async def deliver():
        engine, sessions = database(demo)
        try:
            worker = Dispatcher(sessions, demo, WORKSPACE_ID)
            while await worker.deliver_one():
                pass
            async with sessions() as db:
                return await db.scalar(select(func.count()).select_from(DryRunIssue))
        finally:
            await engine.dispose()

    before = ads()
    assert before["severity"] == "CRITICAL" and before["impact_kind"] == "EXCESS_AD_SPEND"
    assert Decimal(before["impact_amount"]) == 290
    assert Decimal(before["evidence"]["baseline_pct"]) == 18
    assert Decimal(before["evidence"]["current_pct"]) == 47
    listing_id = UUID(before["listing_id"])
    assert (
        submit(client, headers, path, key="stage7-ad-burn", body=scenario).json() == queued.json()
    )
    assert submit(client, headers, path, body=scenario).status_code == 409
    assert submit(client, headers).status_code == 202
    run_worker(demo)
    assert asyncio.run(deliver()) == 1
    asyncio.run(drain(demo))
    linked = ads()
    assert linked["jira"]["issue_key"] == "DEMO-1"
    output = linked["ai"]["output"]
    assert output["hypotheses"][0]["confidence"] == "LOW"
    assert output["recommended_actions"][0]["action_type"] == "CHECK_ADS"
    assert output["draft"] is None
    listing_path = f"{PREFIX}/rules/ADS_ACOS"
    override = {
        "listing_id": str(listing_id),
        "enabled": True,
        "expected_version": 0,
        "params": {"min_spend": "40"},
    }
    assert (
        client.put(
            listing_path, headers=headers, json={**override, "params": {"bogus": 1}}
        ).status_code
        == 422
    )
    assert client.put(listing_path, headers=headers, json=override).json()["version"] == 1
    assert client.put(listing_path, headers=headers, json=override).status_code == 409

    async def append_day(offset, spend):
        engine, sessions = database(demo)
        try:
            async with sessions.begin() as db:
                source = await db.scalar(
                    select(DailyMetric).where(
                        DailyMetric.listing_id == listing_id,
                        DailyMetric.business_date == date(2026, 12, 5),
                    )
                )
                workspace = await db.get(Workspace, WORKSPACE_ID)
                workspace.demo_as_of = datetime.fromisoformat(
                    f"2026-12-{6 + offset:02}T08:02:00+00:00"
                )
                account = await db.get(ChannelAccount, UUID(before["account"]["id"]))
                day = last_closed_date(workspace.demo_as_of, account.timezone)
                values = {
                    column.key: getattr(source, column.key)
                    for column in DailyMetric.__table__.columns
                    if column.key not in ("id", "business_date", "ad_spend")
                }
                db.add(DailyMetric(**values, id=uuid4(), business_date=day, ad_spend=spend))
        finally:
            await engine.dispose()

    def refresh():
        assert submit(client, headers).status_code == 202
        run_worker(demo)
        return ads()

    asyncio.run(append_day(1, 180))
    assert refresh()["business_state"] == "ACTIVE"
    assert refresh()["business_state"] == "ACTIVE"
    asyncio.run(append_day(2, None))
    assert refresh()["quality_warning"]
    asyncio.run(append_day(3, 180))
    resolved = refresh()
    assert resolved["id"] == before["id"] and resolved["business_state"] == "RESOLVED"
    asyncio.run(deliver())
    assert ads()["jira"]["issue_key"] == linked["jira"]["issue_key"]

    reset = submit(client, headers, "/simulator/reset", body={"confirm": True})
    assert reset.status_code == 202
    run_worker(demo)

    async def restored():
        engine, sessions = database(demo)
        try:
            async with sessions() as db:
                return (
                    await db.execute(
                        select(
                            DailyMetric.ad_spend, DailyMetric.ad_revenue, DailyMetric.orders
                        ).where(
                            DailyMetric.listing_id == listing_id,
                            DailyMetric.business_date == date(2026, 12, 5),
                        )
                    )
                ).one()
        finally:
            await engine.dispose()

    assert asyncio.run(restored()) == (180, 1000, 10)
