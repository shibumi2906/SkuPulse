import random
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from app.connectors.contracts import (
    BATCH_FIELDS,
    DailyMetricRow,
    FeeRow,
    FXRow,
    InboundRow,
    InventoryRow,
    ListingRow,
    NormalizedBatch,
    ProductRow,
)
from app.connectors.csv import batch_coverage
from app.connectors.imports import (
    ImportReport,
    find_receipt,
    persist_batch,
    record_receipt,
    references,
)
from app.domain.clock import closed_date_window
from app.domain.data import Channel, ConnectorCapabilities, ConnectorError, Dataset, FetchRequest
from app.models.catalog import ChannelAccount
from app.repositories.catalog import record_id, scoped_account, upsert

CURRENCY_VALUES = {
    "USD": Decimal("1"),
    "EUR": Decimal("1.08"),
    "ILS": Decimal("0.28"),
    "CAD": Decimal("0.74"),
    "GBP": Decimal("1.26"),
}
MONEY_ZERO = Decimal(0)
TARGETS = ("FLASH-001", "ADS-001", "FEE-001")
SYNTHETIC_ACCOUNTS = (
    ("market-us", "Marketplace Demo", "US", "America/Los_Angeles", "USD", 0, 13),
    ("store-eu", "Storefront Demo", "EU", "Europe/Berlin", "EUR", 13, 25),
)


def dates_between(start: date, end: date):
    return (start + timedelta(days=offset) for offset in range((end - start).days + 1))


class SyntheticConnector:
    def __init__(self, account: ChannelAccount, start: int, end: int, seed: int, anchor: datetime):
        self.account = account
        self.start = start
        self.end = end
        self.seed = seed
        self.anchor = anchor

    def capabilities(self) -> ConnectorCapabilities:
        return ConnectorCapabilities.model_validate(self.account.capabilities)

    def metric(self, key: dict, index: int, day: date, capabilities: ConnectorCapabilities):
        rng = random.Random(f"{self.seed}:{index}:{day.isoformat()}")
        units = 10 if index < len(TARGETS) else 8
        return DailyMetricRow(
            **key,
            business_date=day,
            currency=self.account.currency,
            units_sold=units,
            orders=units,
            gross_revenue_ex_tax=Decimal(units * 100),
            discounts_ex_tax=MONEY_ZERO,
            refunds_ex_tax=MONEY_ZERO,
            cogs_net=Decimal(units * 30),
            marketplace_fees=Decimal(units * 10) if capabilities.FEES else None,
            fulfillment_cost=Decimal(units * 5),
            ad_spend=Decimal(units * 18) if capabilities.ADS else None,
            ad_revenue=Decimal(units * 100) if capabilities.ADS else None,
            returns_count=0,
            sessions=200,
            clicks=rng.randint(30, 40) if capabilities.ADS else None,
            data_final=True,
            in_stock=True,
        )

    async def fetch(self, request: FetchRequest) -> NormalizedBatch:
        if request.account_id != self.account.id:
            raise ConnectorError("unauthorized", "The requested account does not own this fixture.")
        if request.cursor is not None:
            raise ConnectorError("permanent", "The synthetic fixture is returned in one page.")
        start, end = closed_date_window(self.anchor, self.account.timezone, 60)
        days = list(dates_between(max(start, request.date_from), min(end, request.date_to)))
        capabilities = self.capabilities()
        rows = {dataset: [] for dataset in Dataset}
        for index in range(self.start, self.end):
            sku = TARGETS[index] if index < len(TARGETS) else f"SKU-{index + 1:03d}"
            key = {
                "external_listing_id": sku,
                "warehouse_code": f"{self.account.marketplace_code}-01",
            }
            rows[Dataset.PRODUCTS].append(
                ProductRow(
                    sku=sku,
                    title=f"{sku} Operations Kit",
                    category="Demo",
                    priority=index < 3,
                    active=True,
                )
            )
            rows[Dataset.LISTINGS].append(
                ListingRow(
                    **key,
                    sku=sku,
                    lead_time_days=12 if index == 0 else 10,
                    safety_buffer_days=3,
                    target_cover_days=14,
                    min_order_qty=12,
                    pack_size=6,
                    map_price=Decimal("90"),
                    map_currency=self.account.currency,
                )
            )
            if self.anchor <= request.as_of:
                rows[Dataset.INVENTORY].append(
                    InventoryRow(
                        **key,
                        observed_at=self.anchor - timedelta(minutes=10),
                        available_qty=240,
                        reserved_qty=0,
                        currency=self.account.currency,
                        own_price=Decimal("100"),
                        comparable_offer_price=Decimal("100"),
                        has_buy_box=True if capabilities.FEATURED_OFFER else None,
                    )
                )
            rows[Dataset.DAILY_METRICS].extend(
                self.metric(key, index, day, capabilities) for day in days
            )
            if index in (3, 13):
                rows[Dataset.INBOUND].append(
                    InboundRow(
                        **key,
                        external_shipment_id=f"IN-{sku}",
                        expected_date=end + timedelta(days=8),
                        remaining_qty=96,
                        status="CONFIRMED",
                        supplier_name="Demo Supply",
                    )
                )
            if index == 2 and days:
                rows[Dataset.FEES].append(
                    FeeRow(
                        **key,
                        external_event_id="FEE-BASELINE",
                        business_date=days[-1],
                        type="FEE",
                        actual_amount=Decimal("1000"),
                        expected_amount=Decimal("1000"),
                        currency=self.account.currency,
                        reason_code="FULFILLMENT",
                    )
                )
        for business_date in days:
            for from_currency, origin in CURRENCY_VALUES.items():
                for to_currency, destination in CURRENCY_VALUES.items():
                    rows[Dataset.FX].append(
                        FXRow(
                            rate_date=business_date,
                            from_currency=from_currency,
                            to_currency=to_currency,
                            rate=(origin / destination).quantize(Decimal("0.0000000001")),
                            source="SYNTHETIC",
                        )
                    )
        unsupported = frozenset({Dataset.FEES}) if not capabilities.FEES else frozenset()
        return NormalizedBatch(
            account_id=self.account.id,
            fetched_at=request.as_of,
            coverage=batch_coverage(rows, self.account.timezone, unsupported=unsupported),
            **{BATCH_FIELDS[name]: records for name, records in rows.items()},
        )


async def seed_demo_accounts(db, workspace_id: UUID, as_of: datetime, seed: int) -> None:
    for external, name, market, timezone, currency, start, end in SYNTHETIC_ACCOUNTS:
        account_id = record_id(
            workspace_id, "channel_accounts", Channel.SYNTHETIC, external, market
        )
        marketplace = start == 0
        capabilities = ConnectorCapabilities(
            INVENTORY=True,
            SALES=True,
            ADS=marketplace,
            PRICING=True,
            FEATURED_OFFER=marketplace,
            FEES=marketplace,
            INBOUND=True,
        )
        await upsert(
            db,
            ChannelAccount,
            [
                {
                    "id": account_id,
                    "workspace_id": workspace_id,
                    "name": name,
                    "channel": Channel.SYNTHETIC,
                    "external_account_id": external,
                    "marketplace_code": market,
                    "timezone": timezone,
                    "currency": currency,
                    "capabilities": capabilities.model_dump(),
                    "enabled": True,
                }
            ],
            ("workspace_id", "channel", "external_account_id", "marketplace_code"),
            keep_existing=True,
        )
        account = await scoped_account(db, workspace_id, account_id)
        source = f"SYNTHETIC:{account_id}"
        if await find_receipt(db, account, source) is not None:
            continue
        date_from, date_to = closed_date_window(as_of, timezone, 60)
        connector = SyntheticConnector(account, start, end, seed, as_of)
        batch = await connector.fetch(
            FetchRequest(
                account_id=account_id,
                as_of=as_of,
                date_from=date_from,
                date_to=date_to,
            )
        )
        digest = sha256(batch.model_dump_json().encode()).hexdigest()
        rows = {dataset: getattr(batch, field) for dataset, field in BATCH_FIELDS.items()}
        counts = {dataset: len(items) for dataset, items in rows.items()}
        report = ImportReport(
            content_sha256=digest,
            counts=counts,
            row_count=sum(counts.values()),
            error_count=0,
            errors=[],
            warnings=[],
            coverage=batch.coverage,
        )
        receipt_id = await record_receipt(db, account, source, report)
        products, listings = await references(db, account)
        await persist_batch(db, account, rows, receipt_id, products, listings)
