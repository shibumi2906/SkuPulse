import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Protocol
from uuid import UUID

import pycountry
from pydantic import BaseModel, BeforeValidator, Field

from app.domain.clock import utc
from app.domain.data import (
    SCHEMA_VERSION,
    ConnectorCapabilities,
    Dataset,
    DatasetCoverage,
    FeeType,
    FetchRequest,
    ShipmentStatus,
)


def currency_code(value: str) -> str:
    if (
        not isinstance(value, str)
        or not re.fullmatch(r"[A-Z]{3}", value)
        or pycountry.currencies.get(alpha_3=value) is None
    ):
        raise ValueError("Use an uppercase ISO 4217 currency code.")
    return value


def parse_date(value) -> date:
    if type(value) is date:
        return value
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Use a date in YYYY-MM-DD format.")
    return date.fromisoformat(value)


def parse_timestamp(value) -> datetime:
    if isinstance(value, datetime):
        return utc(value)
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]{1,6})?)?"
        r"(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    ):
        raise ValueError("Use an ISO timestamp with a UTC offset.")
    return utc(datetime.fromisoformat(value))


def parse_bool(value) -> bool:
    if isinstance(value, bool):
        return value
    if value in ("true", "false"):
        return value == "true"
    raise ValueError("Use true or false.")


def parse_int(value) -> int:
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,10}", value):
        return int(value)
    raise ValueError("Use a non-negative integer.")


def parse_decimal(value) -> Decimal:
    if isinstance(value, Decimal) and value.is_finite():
        return value
    if isinstance(value, str) and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", value):
        return Decimal(value)
    raise ValueError("Use a finite decimal with a decimal point.")


def clean_text(value):
    if not isinstance(value, str) or not value.strip() or any(ord(letter) < 32 for letter in value):
        raise ValueError("Use non-empty text without control characters.")
    return value.strip()


Code = Annotated[str, BeforeValidator(clean_text), Field(max_length=120)]
Title = Annotated[str, BeforeValidator(clean_text), Field(max_length=240)]
Warehouse = Annotated[str, BeforeValidator(clean_text), Field(max_length=48)]
Currency = Annotated[str, BeforeValidator(currency_code)]
Date = Annotated[date, BeforeValidator(parse_date)]
Timestamp = Annotated[datetime, BeforeValidator(parse_timestamp)]
Boolean = Annotated[bool, BeforeValidator(parse_bool)]
Quantity = Annotated[int, BeforeValidator(parse_int), Field(ge=0, le=2147483647)]
PositiveQuantity = Annotated[Quantity, Field(gt=0)]
Money = Annotated[Decimal, BeforeValidator(parse_decimal), Field(max_digits=20, decimal_places=6)]
Price = Annotated[Money, Field(ge=0)]
Rate = Annotated[
    Decimal, BeforeValidator(parse_decimal), Field(gt=0, max_digits=20, decimal_places=10)
]


class ProductRow(BaseModel):
    sku: Code
    title: Title
    category: Code | None = None
    priority: Boolean
    active: Boolean


class ListingKey(BaseModel):
    external_listing_id: Code
    warehouse_code: Warehouse


class ListingRow(ListingKey):
    sku: Code
    lead_time_days: PositiveQuantity
    safety_buffer_days: Quantity
    target_cover_days: PositiveQuantity
    min_order_qty: PositiveQuantity
    pack_size: PositiveQuantity
    map_price: Price | None = None
    map_currency: Currency | None = None


class InventoryRow(ListingKey):
    observed_at: Timestamp
    available_qty: Quantity
    reserved_qty: Quantity | None = None
    inbound_qty_reported: Quantity | None = None
    own_price: Price | None = None
    currency: Currency
    has_buy_box: Boolean | None = None
    comparable_offer_price: Price | None = None


class DailyMetricRow(ListingKey):
    business_date: Date
    currency: Currency
    units_sold: Quantity
    orders: Quantity
    gross_revenue_ex_tax: Money
    discounts_ex_tax: Money
    refunds_ex_tax: Money
    cogs_net: Money | None = None
    marketplace_fees: Money | None = None
    fulfillment_cost: Money | None = None
    ad_spend: Money | None = None
    ad_revenue: Money | None = None
    returns_count: Quantity | None = None
    sessions: Quantity | None = None
    clicks: Quantity | None = None
    data_final: Boolean
    in_stock: Boolean | None = None


class InboundRow(ListingKey):
    external_shipment_id: Code
    expected_date: Date | None
    remaining_qty: Quantity
    status: ShipmentStatus
    supplier_name: Code | None = None


class FeeRow(ListingKey):
    external_event_id: Code
    business_date: Date
    order_ref: Annotated[Code, Field(pattern=r"^[A-Za-z0-9_.:-]+$")] | None = None
    type: FeeType
    actual_amount: Money
    expected_amount: Money | None = None
    currency: Currency
    reason_code: Code | None = None


class FXRow(BaseModel):
    rate_date: Date
    from_currency: Currency
    to_currency: Currency
    rate: Rate
    source: Code


ROWS = {
    Dataset.PRODUCTS: ProductRow,
    Dataset.LISTINGS: ListingRow,
    Dataset.INVENTORY: InventoryRow,
    Dataset.DAILY_METRICS: DailyMetricRow,
    Dataset.INBOUND: InboundRow,
    Dataset.FEES: FeeRow,
    Dataset.FX: FXRow,
}

NATURAL_KEYS = {
    Dataset.PRODUCTS: ("sku",),
    Dataset.LISTINGS: ("external_listing_id", "warehouse_code"),
    Dataset.INVENTORY: ("external_listing_id", "warehouse_code", "observed_at"),
    Dataset.DAILY_METRICS: ("external_listing_id", "warehouse_code", "business_date"),
    Dataset.INBOUND: ("external_listing_id", "warehouse_code", "external_shipment_id"),
    Dataset.FEES: ("external_listing_id", "warehouse_code", "external_event_id"),
    Dataset.FX: ("rate_date", "from_currency", "to_currency"),
}

BATCH_FIELDS = {
    Dataset.PRODUCTS: "products",
    Dataset.LISTINGS: "listings",
    Dataset.INVENTORY: "snapshots",
    Dataset.DAILY_METRICS: "metrics",
    Dataset.INBOUND: "shipments",
    Dataset.FEES: "fee_events",
    Dataset.FX: "fx_rates",
}


class NormalizedBatch(BaseModel):
    schema_version: str = SCHEMA_VERSION
    account_id: UUID
    fetched_at: Timestamp
    coverage: dict[Dataset, DatasetCoverage]
    products: list[ProductRow] = Field(default_factory=list)
    listings: list[ListingRow] = Field(default_factory=list)
    snapshots: list[InventoryRow] = Field(default_factory=list)
    metrics: list[DailyMetricRow] = Field(default_factory=list)
    shipments: list[InboundRow] = Field(default_factory=list)
    fee_events: list[FeeRow] = Field(default_factory=list)
    fx_rates: list[FXRow] = Field(default_factory=list)
    next_cursor: str | None = None


class BaseChannelConnector(Protocol):
    def capabilities(self) -> ConnectorCapabilities: ...

    async def fetch(self, request: FetchRequest) -> NormalizedBatch: ...
