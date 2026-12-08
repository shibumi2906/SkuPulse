import asyncio
import os
from math import ceil
from time import perf_counter

import pytest
from sqlalchemy import text
from test_inventory_stage import PREFIX, run_worker, submit
from test_inventory_stage import browser_api as browser_api
from test_inventory_stage import demo as demo

from app.db import database

pytestmark = pytest.mark.skipif(
    os.environ.get("SKU_RUN_BENCHMARK") != "1", reason="Run with make benchmark."
)

CLONE = [
    """CREATE TEMP TABLE copies ON COMMIT DROP AS
       SELECT l.id AS original, l.product_id AS original_product, i,
              gen_random_uuid() AS product_id, gen_random_uuid() AS listing_id
       FROM listings l CROSS JOIN generate_series(1, 39) AS i""",
    """INSERT INTO products (id, workspace_id, sku, title, category, priority, active)
       SELECT c.product_id, p.workspace_id, p.sku || '-' || c.i, p.title, p.category,
              p.priority, p.active
       FROM copies c JOIN products p ON p.id = c.original_product""",
    """INSERT INTO listings (id, workspace_id, account_id, product_id, external_listing_id,
             warehouse_code, lead_time_days, safety_buffer_days, target_cover_days,
             min_order_qty, pack_size, map_price, map_currency)
       SELECT c.listing_id, l.workspace_id, l.account_id, c.product_id,
              l.external_listing_id || '-' || c.i, l.warehouse_code, l.lead_time_days,
              l.safety_buffer_days, l.target_cover_days, l.min_order_qty, l.pack_size,
              l.map_price, l.map_currency
       FROM copies c JOIN listings l ON l.id = c.original""",
    """INSERT INTO inventory_snapshots (id, workspace_id, listing_id, observed_at, available_qty,
             reserved_qty, inbound_qty_reported, own_price, currency, has_buy_box,
             comparable_offer_price, source_import_id)
       SELECT gen_random_uuid(), s.workspace_id, c.listing_id, s.observed_at, s.available_qty,
              s.reserved_qty, s.inbound_qty_reported, s.own_price, s.currency, s.has_buy_box,
              s.comparable_offer_price, s.source_import_id
       FROM copies c JOIN inventory_snapshots s ON s.listing_id = c.original""",
    """INSERT INTO daily_metrics (id, workspace_id, listing_id, business_date, currency, units_sold,
             orders, gross_revenue_ex_tax, discounts_ex_tax, refunds_ex_tax, cogs_net,
             marketplace_fees, fulfillment_cost, ad_spend, ad_revenue, returns_count, sessions,
             clicks, data_final, in_stock, source_import_id)
       SELECT gen_random_uuid(), d.workspace_id, c.listing_id, d.business_date, d.currency,
              d.units_sold, d.orders, d.gross_revenue_ex_tax, d.discounts_ex_tax, d.refunds_ex_tax,
              d.cogs_net, d.marketplace_fees, d.fulfillment_cost, d.ad_spend, d.ad_revenue,
              d.returns_count, d.sessions, d.clicks, d.data_final, d.in_stock, d.source_import_id
       FROM copies c JOIN daily_metrics d ON d.listing_id = c.original""",
]


def test_r1_benchmark(demo, browser_api):
    client, headers = browser_api

    async def populate():
        engine, sessions = database(demo)
        try:
            async with sessions.begin() as db:
                for statement in CLONE:
                    await db.execute(text(statement))
                assert await db.scalar(text("SELECT count(*) FROM listings")) == 1000
                assert await db.scalar(text("SELECT count(*) FROM daily_metrics")) == 60_000
        finally:
            await engine.dispose()

    asyncio.run(populate())
    submitted = submit(client, headers)
    assert submitted.status_code == 202
    start = perf_counter()
    run_worker(demo, expected_id=submitted.json()["job_id"])
    elapsed = perf_counter() - start
    job = client.get(f"{PREFIX}/jobs/{submitted.json()['job_id']}").json()
    assert job["status"] in ("SUCCEEDED", "PARTIAL"), job
    assert client.get(f"{PREFIX}/dashboard/overview").json()["listings"] == 1000
    print(f"Benchmark sync, 1000 listings x 60 observations: {elapsed:.3f} seconds")
    assert elapsed <= 60

    for endpoint in ("/dashboard/overview", "/incidents", "/inventory/runway"):
        for _ in range(5):
            assert client.get(PREFIX + endpoint).status_code == 200
        timings = []
        for _ in range(100):
            start = perf_counter()
            response = client.get(PREFIX + endpoint)
            timings.append((perf_counter() - start) * 1000)
            assert response.status_code == 200
        p95 = sorted(timings)[ceil(0.95 * len(timings)) - 1]
        print(f"Benchmark P95 {endpoint}: {p95:.2f} ms")
        assert p95 <= 500
