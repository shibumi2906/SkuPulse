from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Risk(StrEnum):
    CRITICAL = "CRITICAL"
    WARNING = "WARNING"
    HEALTHY = "HEALTHY"
    UNKNOWN = "UNKNOWN"


class RuleType(StrEnum):
    INV_STOCKOUT = "INV_STOCKOUT"
    DATA_STALE = "DATA_STALE"
    ADS_ACOS = "ADS_ACOS"
    SALES_CONVERSION = "SALES_CONVERSION"
    SALES_RETURNS = "SALES_RETURNS"
    PRICE_MAP = "PRICE_MAP"
    OFFER_LOST = "OFFER_LOST"
    FEE_VARIANCE = "FEE_VARIANCE"
    SLA_PENALTY = "SLA_PENALTY"


class Quality(BaseModel):
    status: Literal["COMPLETE", "PARTIAL", "STALE", "UNKNOWN"]
    reasons: list[str]
    coverage_percent: int | None = None
    as_of: datetime | None = None


class InventoryParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    min_days_7: int = Field(default=5, ge=1, le=7, strict=True)
    min_days_30: int = Field(default=20, ge=1, le=30, strict=True)


class StaleParams(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stale_hours: int = Field(default=36, ge=1, strict=True)


class ForecastPoint(BaseModel):
    day: int
    date: date
    opening_qty: Decimal
    receipts: int
    demand: Decimal
    closing_qty: Decimal
    unmet_qty: Decimal


class ReceiptEvidence(BaseModel):
    shipment_id: UUID
    date: date | None
    quantity: int
    status: str
    included: bool
    reason: str | None = None


class RuleResult(BaseModel):
    rule_type: RuleType
    account_id: UUID
    listing_id: UUID | None = None
    event_key: str | None = None
    dataset: Literal["inventory", "daily_metrics", "ads"] | None = None
    condition: Literal["TRUE", "FALSE", "UNKNOWN"]
    severity: Literal["CRITICAL", "WARNING"] | None = None
    evidence: dict = Field(default_factory=dict)
    impact_kind: (
        Literal["REVENUE_AT_RISK", "EXCESS_AD_SPEND", "ACTUAL_CHARGE_VARIANCE", "CONFIRMED_CHARGE"]
        | None
    ) = None
    impact_amount: Decimal | None = None
    currency: str | None = None
    evaluated_at: datetime
    version: int


class InventoryEvidence(BaseModel):
    as_of: datetime
    timezone: str
    closed_through: date
    eligible_days_7: int
    eligible_days_30: int
    avg_7: Decimal | None
    avg_30: Decimal | None
    confidence: Literal["STANDARD", "LOW_CONFIDENCE", "INSUFFICIENT_DATA"]
    velocity: Decimal | None
    available_qty: int | None
    snapshot_at: datetime | None
    sales_watermark: datetime | None
    lead_time_days: int
    safety_buffer_days: int
    target_cover_days: int
    min_order_qty: int
    pack_size: int
    min_days_7: int
    min_days_30: int
    stale_hours: int
    rule_version: int
    stale_rule_version: int
    reorder_qty: int | None
    expedite: bool | None
    signed_stock_at_lead: Decimal | None
    assumptions: list[str]


class Forecast(BaseModel):
    curve: list[ForecastPoint]
    receipts: list[ReceiptEvidence]
    evidence: InventoryEvidence
    revenue_at_risk: Decimal | None = None
    contribution_at_risk: Decimal | None = None
    currency: str


class InventoryResult(BaseModel):
    stock: int | None
    velocity: Decimal | None
    dos: Decimal | None
    shortage: int | None
    buffer_breach: int | None
    lead: int
    reorder: int | None
    expedite: bool | None
    risk: Risk
    quality: Quality
    forecast: Forecast
    inventory_freshness: Literal["FRESH", "STALE", "MISSING", "UNSUPPORTED"]
    sales_freshness: Literal["FRESH", "STALE", "MISSING", "UNSUPPORTED"]
