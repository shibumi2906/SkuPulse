from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.connectors.csv import CSVConnector, parse_upload
from app.connectors.synthetic import SyntheticConnector
from app.domain.data import ConnectorError, Dataset, FetchRequest
from app.models.catalog import ChannelAccount

ANCHOR = datetime(2026, 12, 6, 7, 59, tzinfo=UTC)


def fetch_request(account, start=date(2026, 10, 1), end=date(2026, 12, 5)):
    return FetchRequest(account_id=account, as_of=ANCHOR, date_from=start, date_to=end)


async def test_synthetic_connector_replays_stable_closed_dates_and_target_inputs():
    account = ChannelAccount(
        id=uuid4(),
        timezone="America/Los_Angeles",
        currency="USD",
        marketplace_code="US",
        capabilities={
            "INVENTORY": True,
            "SALES": True,
            "ADS": True,
            "PRICING": True,
            "FEATURED_OFFER": True,
            "FEES": True,
            "INBOUND": True,
        },
    )
    connector = SyntheticConnector(account, 0, 13, 42, ANCHOR)
    batch = await connector.fetch(fetch_request(account.id))
    assert batch.model_dump() == (await connector.fetch(fetch_request(account.id))).model_dump()
    flash = [row for row in batch.metrics if row.external_listing_id == "FLASH-001"]
    assert len(flash) == 60
    assert max(row.business_date for row in flash) == date(2026, 12, 4)
    assert {row.units_sold for row in flash} == {10}
    assert batch.snapshots[0].available_qty == 240
    ads = [row for row in batch.metrics if row.external_listing_id == "ADS-001"]
    assert {(row.ad_spend, row.ad_revenue) for row in ads} == {(Decimal(180), Decimal(1000))}
    assert batch.fee_events[0].expected_amount == batch.fee_events[0].actual_amount == 1000
    assert len(batch.fx_rates) == 60 * 5 * 5


async def test_csv_connector_filters_pages_and_preserves_account_scope():
    payload = (
        b"external_listing_id,warehouse_code,observed_at,available_qty,reserved_qty,"
        b"inbound_qty_reported,own_price,currency,has_buy_box,comparable_offer_price\n"
        b"L,W,2026-12-05T15:00:00Z,10,,,10,USD,,\n"
        b"L,W,2026-12-06T09:00:00Z,20,,,10,USD,,\n"
    )
    owner = uuid4()
    connector = CSVConnector(
        owner, "UTC", parse_upload(payload, Dataset.INVENTORY, "input.csv", 100)
    )
    result = await connector.fetch(fetch_request(owner, date(2026, 12, 5)))
    assert result.account_id == owner
    assert [row.available_qty for row in result.snapshots] == [10]
    assert result.coverage[Dataset.PRODUCTS].status == "PARTIAL"
    assert connector.capabilities().INVENTORY
    with pytest.raises(ConnectorError) as failure:
        await connector.fetch(fetch_request(uuid4()))
    assert failure.value.kind == "unauthorized"
