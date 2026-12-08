import asyncio
import io
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.bootstrap import initialize
from app.db import database, migration_config
from app.main import create_app
from app.models.catalog import (
    ChannelAccount,
    DailyMetric,
    DataImport,
    InventorySnapshot,
    Listing,
    Product,
)
from app.models.foundation import Workspace
from app.workspaces import WORKSPACE_ID, seed_workspace

PREFIX = "/api/v1"
ORIGIN = "http://localhost:8080"
PRODUCTS = b"sku,title,category,priority,active\nDEMO-CSV-1,Sample Item,,true,true\n"
LISTINGS = (
    b"sku,external_listing_id,warehouse_code,lead_time_days,safety_buffer_days,target_cover_days,"
    b"min_order_qty,pack_size,map_price,map_currency\nDEMO-CSV-1,CSV-1,WH-1,10,2,14,1,1,,\n"
)
INVENTORY = (
    b"external_listing_id,warehouse_code,observed_at,available_qty,reserved_qty,inbound_qty_reported,"
    b"own_price,currency,has_buy_box,comparable_offer_price\nCSV-1,WH-1,2026-12-06T07:55:00Z,0,,0,,USD,,\n"
)


def archive(files):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as zipped:
        for name, data in files.items():
            zipped.writestr(name, data)
    return output.getvalue()


def request_import(client, headers, path, account_id, data, *, dataset=None, hash_value=None):
    values = {"account_id": str(account_id)}
    if dataset:
        values["dataset"] = dataset
    if path == "commit":
        values["expected_hash"] = hash_value or sha256(data).hexdigest()
    return client.post(
        f"{PREFIX}/imports/{path}",
        headers=headers,
        data=values,
        files={"file": ("canonical.csv" if dataset else "canonical.zip", data)},
    )


@pytest.fixture
def csv_client(migrated):
    with TestClient(create_app(migrated), base_url=ORIGIN) as client:
        login = client.post(f"{PREFIX}/auth/login", json={}, headers={"Origin": ORIGIN})
        assert login.status_code == 200
        headers = {"Origin": ORIGIN, "X-CSRF-Token": login.json()["csrf_token"]}
        account = client.post(
            f"{PREFIX}/accounts",
            headers=headers,
            json={
                "name": "CSV Test",
                "external_account_id": "test-fixtures",
                "marketplace_code": "US",
                "timezone": "America/Los_Angeles",
                "currency": "USD",
            },
        )
        assert account.status_code == 201, account.text
        yield client, headers, account.json()["id"]


def test_preview_commit_correction_and_duplicate(migrated, csv_client):
    client, headers, account = csv_client
    payload = archive(
        {"products.csv": PRODUCTS, "listings.csv": LISTINGS, "inventory.csv": INVENTORY}
    )
    report = request_import(client, headers, "preview", account, payload).json()
    assert report["row_count"] == 3
    assert report["error_count"] == 0
    assert report["coverage"]["fees"]["status"] == "PARTIAL"
    assert client.get(f"{PREFIX}/imports").json()["total"] == 0
    assert client.get(f"{PREFIX}/catalog/listings").json()["total"] == 0
    assert (
        request_import(client, headers, "commit", account, payload, hash_value="0" * 64).status_code
        == 409
    )
    response = request_import(
        client, headers, "commit", account, payload, hash_value=report["content_sha256"]
    )
    assert response.status_code == 201, response.text
    receipt = response.json()["import_id"]
    replay = request_import(client, headers, "commit", account, payload)
    assert replay.status_code == 200 and replay.json()["duplicate"]
    assert replay.json()["import_id"] == receipt
    listing = client.get(
        f"{PREFIX}/catalog/listings", params={"q": "DEMO-CSV", "account_id": account}
    )
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["warehouse"] == "WH-1"
    assert client.get(f"{PREFIX}/catalog/listings", params={"q": "%"}).json()["total"] == 0
    corrected = request_import(
        client,
        headers,
        "commit",
        account,
        PRODUCTS.replace(b"Sample Item", b"Updated Item"),
        dataset="products",
    )
    assert corrected.status_code == 201
    current = client.get(f"{PREFIX}/catalog/listings").json()
    assert current["total"] == 1 and current["items"][0]["title"] == "Updated Item"
    assert current["items"][0]["listing_id"] == listing.json()["items"][0]["listing_id"]

    async def inspect():
        engine, sessions = database(migrated)
        try:
            async with sessions() as db:
                snapshot = (await db.scalars(select(InventorySnapshot))).one()
                assert snapshot.own_price is snapshot.reserved_qty is None
                assert snapshot.available_qty == snapshot.inbound_qty_reported == 0
                assert str(snapshot.source_import_id) == receipt
        finally:
            await engine.dispose()

    asyncio.run(inspect())


def test_invalid_data_creates_only_rejection_history(csv_client):
    client, headers, account = csv_client
    bad_payloads = [
        archive({"products.csv": PRODUCTS, "listings.csv": LISTINGS.replace(b",14,", b",xx,")}),
        archive(
            {"products.csv": PRODUCTS, "listings.csv": LISTINGS.replace(b"DEMO-CSV-1", b"MISSING")}
        ),
        archive({"products.csv": PRODUCTS, "inventory.csv": INVENTORY}),
        archive({"products.csv": PRODUCTS, "../listings.csv": LISTINGS}),
        archive(
            {
                "products.csv": PRODUCTS,
                "listings.csv": LISTINGS,
                "inventory.csv": INVENTORY.replace(b"07:55", b"09:00"),
            }
        ),
        archive(
            {
                "products.csv": PRODUCTS,
                "listings.csv": LISTINGS,
                "inventory.csv": INVENTORY.replace(b"USD", b"EUR"),
            }
        ),
    ]
    codes = {
        "INVALID_VALUE",
        "UNKNOWN_PRODUCT",
        "UNKNOWN_LISTING",
        "INVALID_ARCHIVE",
        "FUTURE_SNAPSHOT",
        "CURRENCY_MISMATCH",
    }
    for payload in bad_payloads:
        report = request_import(client, headers, "preview", account, payload).json()
        assert report["errors"][0]["code"] in codes
        response = request_import(client, headers, "commit", account, payload)
        assert response.status_code == 422
        assert response.json()["error"]["details"][0] == report["errors"][0]
    assert client.get(f"{PREFIX}/catalog/listings").json()["total"] == 0
    assert (
        request_import(client, headers, "preview", account, LISTINGS, dataset="listings").json()[
            "errors"
        ][0]["code"]
        == "UNKNOWN_PRODUCT"
    )
    history = client.get(f"{PREFIX}/imports").json()
    assert len(history["items"]) == len(bad_payloads)
    assert all(row["status"] == "REJECTED" for row in history["items"])


def test_concurrent_commits_and_csrf(csv_client):
    client, headers, account = csv_client
    no_csrf = request_import(
        client, {"Origin": ORIGIN}, "preview", account, PRODUCTS, dataset="products"
    )
    assert no_csrf.status_code == 403
    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [
            executor.submit(
                request_import, client, headers, "commit", account, PRODUCTS, dataset="products"
            )
            for _ in range(2)
        ]
        responses = [task.result() for task in requests]
    assert sorted(response.status_code for response in responses) == [200, 201]
    assert len({response.json()["import_id"] for response in responses}) == 1


def test_payload_limits(migrated):
    settings = migrated.model_copy(update={"max_import_bytes": 64})
    with TestClient(create_app(settings), base_url=ORIGIN) as client:
        login = client.post(f"{PREFIX}/auth/login", json={}, headers={"Origin": ORIGIN})
        headers = {"Origin": ORIGIN, "X-CSRF-Token": login.json()["csrf_token"]}
        for size in (100, 40_000):
            response = request_import(
                client, headers, "preview", uuid4(), b"x" * size, dataset="products"
            )
            assert response.status_code == 413, response.text


def test_fresh_and_upgrade_preserve_workspace_and_seed(test_url, demo_settings):
    command.upgrade(migration_config(), "0001_foundation")
    asyncio.run(seed_workspace(demo_settings))
    advanced = demo_settings.demo_as_of + timedelta(hours=1)

    async def inspect(change=False):
        engine, sessions = database(demo_settings)
        try:
            async with sessions.begin() as db:
                if change:
                    await db.execute(
                        update(Workspace)
                        .where(Workspace.id == WORKSPACE_ID)
                        .values(demo_as_of=advanced)
                    )
                    return
                workspace = await db.get(Workspace, WORKSPACE_ID)
                assert workspace.demo_as_of == advanced
                tables = [ChannelAccount, Product, Listing, DailyMetric]
                counts = [
                    await db.scalar(select(func.count()).select_from(table)) for table in tables
                ]
                assert counts == [2, 25, 25, 1500]
                for account in await db.scalars(select(ChannelAccount)):
                    assert (
                        await db.scalar(
                            select(func.count(func.distinct(DailyMetric.business_date)))
                            .select_from(DailyMetric)
                            .join(Listing, Listing.id == DailyMetric.listing_id)
                            .where(Listing.account_id == account.id)
                        )
                        == 60
                    )
                assert await db.scalar(select(func.count()).select_from(DataImport)) == 2
                return list(
                    (
                        await db.execute(
                            select(DailyMetric.id, DailyMetric.units_sold).order_by(DailyMetric.id)
                        )
                    ).all()
                )
        finally:
            await engine.dispose()

    asyncio.run(inspect(change=True))
    command.upgrade(migration_config(), "head")
    asyncio.run(initialize(demo_settings))
    original = asyncio.run(inspect())
    command.upgrade(migration_config(), "head")
    asyncio.run(initialize(demo_settings.model_copy(update={"demo_seed": 987})))
    assert asyncio.run(inspect()) == original
    command.check(migration_config())


def test_scope_and_composite_fks(migrated, csv_client):
    client, headers, own_account = csv_client
    other_scope, other_account, other_product = uuid4(), uuid4(), uuid4()

    async def setup():
        engine, sessions = database(migrated)
        try:
            async with sessions.begin() as db:
                db.add(Workspace(id=other_scope, name="Other", base_currency="USD", timezone="UTC"))
                await db.flush()
                db.add(
                    ChannelAccount(
                        id=other_account,
                        workspace_id=other_scope,
                        name="Other account",
                        channel="CSV",
                        external_account_id="other",
                        timezone="UTC",
                        marketplace_code="US",
                        currency="USD",
                        capabilities={},
                        enabled=True,
                    )
                )
                db.add(
                    Product(
                        id=other_product,
                        workspace_id=other_scope,
                        sku="DEMO-CSV-1",
                        title="Private",
                        priority=True,
                        active=True,
                    )
                )
            with pytest.raises(IntegrityError):
                async with sessions.begin() as db:
                    db.add(
                        Listing(
                            id=uuid4(),
                            workspace_id=WORKSPACE_ID,
                            account_id=UUID(own_account),
                            product_id=other_product,
                            external_listing_id="OUTSIDE",
                            warehouse_code="WH",
                            lead_time_days=1,
                            safety_buffer_days=1,
                            target_cover_days=1,
                            min_order_qty=1,
                            pack_size=1,
                        )
                    )
        finally:
            await engine.dispose()

    asyncio.run(setup())
    assert client.get(f"{PREFIX}/accounts").json()["total"] == 1
    assert (
        client.get(
            f"{PREFIX}/catalog/listings", params={"account_id": str(other_account)}
        ).status_code
        == 404
    )
    assert (
        request_import(
            client, headers, "preview", other_account, PRODUCTS, dataset="products"
        ).status_code
        == 404
    )
    assert (
        request_import(
            client, headers, "preview", own_account, LISTINGS, dataset="listings"
        ).json()["errors"][0]["code"]
        == "UNKNOWN_PRODUCT"
    )


def test_canonical_samples_are_valid(csv_client):
    client, headers, account = csv_client
    root = Path(__file__).resolve().parents[3] / "samples" / "canonical"
    # Compose mounts the canonical examples read-only.
    if not root.is_dir():
        root = Path("/samples/canonical")
    payload = archive({path.name: path.read_bytes() for path in root.glob("*.csv")})
    response = request_import(client, headers, "commit", account, payload)
    assert response.status_code == 201, response.text
