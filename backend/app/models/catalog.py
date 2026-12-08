from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Numeric,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.domain.data import Channel, FeeType, ImportStatus, ShipmentStatus
from app.models.foundation import Base

MONEY = Numeric(20, 6)
RATE = Numeric(20, 10)


def scoped_fk(column: str, target: str) -> ForeignKeyConstraint:
    return ForeignKeyConstraint(
        ["workspace_id", column],
        [f"{target}.workspace_id", f"{target}.id"],
        name=f"fk_{target}_{column}_scope",
    )


class ScopedRow:
    id: Mapped[UUID] = mapped_column(primary_key=True)
    workspace_id: Mapped[UUID] = mapped_column(ForeignKey("workspaces.id"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
    )


class ChannelAccount(ScopedRow, Base):
    __tablename__ = "channel_accounts"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "channel", "external_account_id", "marketplace_code"),
    )
    name: Mapped[str] = mapped_column(String(120))
    channel: Mapped[Channel] = mapped_column(
        Enum(Channel, native_enum=False, create_constraint=True)
    )
    external_account_id: Mapped[str] = mapped_column(String(120))
    marketplace_code: Mapped[str] = mapped_column(String(24))
    timezone: Mapped[str] = mapped_column(String(64))
    currency: Mapped[str] = mapped_column(String(3))
    capabilities: Mapped[dict] = mapped_column(JSONB)
    enabled: Mapped[bool]


class Product(ScopedRow, Base):
    __tablename__ = "products"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "sku"),
    )
    sku: Mapped[str] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(240))
    category: Mapped[str | None] = mapped_column(String(120))
    priority: Mapped[bool]
    active: Mapped[bool]


class Listing(ScopedRow, Base):
    __tablename__ = "listings"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("account_id", "external_listing_id", "warehouse_code"),
        scoped_fk("account_id", "channel_accounts"),
        scoped_fk("product_id", "products"),
        CheckConstraint(
            "lead_time_days >= 1 AND safety_buffer_days >= 0 AND target_cover_days >= 1"
        ),
        CheckConstraint("min_order_qty >= 1 AND pack_size >= 1"),
        CheckConstraint("lead_time_days + safety_buffer_days + target_cover_days <= 90"),
        CheckConstraint("(map_price IS NULL) = (map_currency IS NULL) AND map_price >= 0"),
    )
    product_id: Mapped[UUID] = mapped_column(index=True)
    account_id: Mapped[UUID]
    external_listing_id: Mapped[str] = mapped_column(String(120))
    warehouse_code: Mapped[str] = mapped_column(String(48))
    lead_time_days: Mapped[int]
    safety_buffer_days: Mapped[int]
    target_cover_days: Mapped[int]
    min_order_qty: Mapped[int]
    pack_size: Mapped[int]
    map_price: Mapped[Decimal | None] = mapped_column(MONEY)
    map_currency: Mapped[str | None] = mapped_column(String(3))


class Supplier(ScopedRow, Base):
    __tablename__ = "suppliers"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "name"),
    )
    name: Mapped[str] = mapped_column(String(120))
    contact_label: Mapped[str | None] = mapped_column(String(120))


class DataImport(ScopedRow, Base):
    __tablename__ = "data_imports"
    __table_args__ = (
        UniqueConstraint("workspace_id", "id"),
        UniqueConstraint("workspace_id", "source", "content_sha256"),
        scoped_fk("account_id", "channel_accounts"),
        CheckConstraint("row_count >= 0 AND error_count >= 0"),
    )
    account_id: Mapped[UUID] = mapped_column(index=True)
    source: Mapped[str] = mapped_column(String(100))
    content_sha256: Mapped[str] = mapped_column(String(64))
    schema_version: Mapped[str] = mapped_column(String(16))
    status: Mapped[ImportStatus] = mapped_column(
        Enum(ImportStatus, native_enum=False, create_constraint=True),
    )
    row_count: Mapped[int]
    error_count: Mapped[int]
    coverage: Mapped[dict] = mapped_column(JSONB)
    errors: Mapped[list] = mapped_column(JSONB)
    completed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class InboundShipment(ScopedRow, Base):
    __tablename__ = "inbound_shipments"
    __table_args__ = (
        UniqueConstraint("listing_id", "external_shipment_id"),
        scoped_fk("listing_id", "listings"),
        scoped_fk("supplier_id", "suppliers"),
        CheckConstraint("remaining_qty >= 0"),
    )
    listing_id: Mapped[UUID]
    external_shipment_id: Mapped[str] = mapped_column(String(120))
    supplier_id: Mapped[UUID | None] = mapped_column(index=True)
    expected_date: Mapped[date | None]
    remaining_qty: Mapped[int]
    status: Mapped[ShipmentStatus] = mapped_column(
        Enum(ShipmentStatus, native_enum=False, create_constraint=True),
    )


class InventorySnapshot(ScopedRow, Base):
    __tablename__ = "inventory_snapshots"
    __table_args__ = (
        UniqueConstraint("listing_id", "observed_at"),
        scoped_fk("listing_id", "listings"),
        scoped_fk("source_import_id", "data_imports"),
        CheckConstraint("available_qty >= 0 AND reserved_qty >= 0 AND inbound_qty_reported >= 0"),
        CheckConstraint("own_price >= 0 AND comparable_offer_price >= 0"),
    )
    listing_id: Mapped[UUID]
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    available_qty: Mapped[int]
    reserved_qty: Mapped[int | None]
    inbound_qty_reported: Mapped[int | None]
    own_price: Mapped[Decimal | None] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3))
    has_buy_box: Mapped[bool | None]
    comparable_offer_price: Mapped[Decimal | None] = mapped_column(MONEY)
    source_import_id: Mapped[UUID] = mapped_column(index=True)


class DailyMetric(ScopedRow, Base):
    __tablename__ = "daily_metrics"
    __table_args__ = (
        UniqueConstraint("listing_id", "business_date"),
        scoped_fk("listing_id", "listings"),
        scoped_fk("source_import_id", "data_imports"),
        CheckConstraint("units_sold >= 0 AND orders >= 0"),
        CheckConstraint("returns_count >= 0 AND sessions >= 0 AND clicks >= 0"),
    )
    listing_id: Mapped[UUID]
    business_date: Mapped[date]
    currency: Mapped[str] = mapped_column(String(3))
    units_sold: Mapped[int]
    orders: Mapped[int]
    gross_revenue_ex_tax: Mapped[Decimal] = mapped_column(MONEY)
    discounts_ex_tax: Mapped[Decimal] = mapped_column(MONEY)
    refunds_ex_tax: Mapped[Decimal] = mapped_column(MONEY)
    cogs_net: Mapped[Decimal | None] = mapped_column(MONEY)
    marketplace_fees: Mapped[Decimal | None] = mapped_column(MONEY)
    fulfillment_cost: Mapped[Decimal | None] = mapped_column(MONEY)
    ad_spend: Mapped[Decimal | None] = mapped_column(MONEY)
    ad_revenue: Mapped[Decimal | None] = mapped_column(MONEY)
    returns_count: Mapped[int | None]
    sessions: Mapped[int | None]
    clicks: Mapped[int | None]
    data_final: Mapped[bool]
    in_stock: Mapped[bool | None]
    source_import_id: Mapped[UUID] = mapped_column(index=True)


class FeeEvent(ScopedRow, Base):
    __tablename__ = "fee_events"
    __table_args__ = (
        UniqueConstraint("listing_id", "external_event_id"),
        scoped_fk("listing_id", "listings"),
        scoped_fk("source_import_id", "data_imports"),
    )
    listing_id: Mapped[UUID]
    external_event_id: Mapped[str] = mapped_column(String(120))
    business_date: Mapped[date]
    order_ref: Mapped[str | None] = mapped_column(String(120))
    type: Mapped[FeeType] = mapped_column(Enum(FeeType, native_enum=False, create_constraint=True))
    actual_amount: Mapped[Decimal] = mapped_column(MONEY)
    expected_amount: Mapped[Decimal | None] = mapped_column(MONEY)
    currency: Mapped[str] = mapped_column(String(3))
    reason_code: Mapped[str | None] = mapped_column(String(120))
    source_import_id: Mapped[UUID] = mapped_column(index=True)


class ExchangeRate(ScopedRow, Base):
    __tablename__ = "exchange_rates"
    __table_args__ = (
        UniqueConstraint("workspace_id", "rate_date", "from_currency", "to_currency"),
        CheckConstraint("rate > 0"),
    )
    rate_date: Mapped[date]
    from_currency: Mapped[str] = mapped_column(String(3))
    to_currency: Mapped[str] = mapped_column(String(3))
    rate: Mapped[Decimal] = mapped_column(RATE)
    source: Mapped[str] = mapped_column(String(120))


Index(
    "ix_daily_metrics_listing_business_date",
    DailyMetric.listing_id,
    DailyMetric.business_date.desc(),
)
Index(
    "ix_inventory_snapshots_listing_observed_at",
    InventorySnapshot.listing_id,
    InventorySnapshot.observed_at.desc(),
)
