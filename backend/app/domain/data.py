from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

from app.domain.clock import utc

SCHEMA_VERSION = "1"


class Channel(StrEnum):
    SYNTHETIC = "SYNTHETIC"
    CSV = "CSV"
    SHOPIFY = "SHOPIFY"
    AMAZON = "AMAZON"


class Capability(StrEnum):
    INVENTORY = "INVENTORY"
    SALES = "SALES"
    ADS = "ADS"
    PRICING = "PRICING"
    FEATURED_OFFER = "FEATURED_OFFER"
    FEES = "FEES"
    PENALTIES = "PENALTIES"
    INBOUND = "INBOUND"


class Dataset(StrEnum):
    PRODUCTS = "products"
    LISTINGS = "listings"
    INVENTORY = "inventory"
    DAILY_METRICS = "daily_metrics"
    INBOUND = "inbound"
    FEES = "fees"
    FX = "fx"


class CoverageState(StrEnum):
    COMPLETE = "COMPLETE"
    PARTIAL = "PARTIAL"
    UNSUPPORTED = "UNSUPPORTED"
    FAILED = "FAILED"


class ConnectorCapabilities(BaseModel):
    INVENTORY: bool = False
    SALES: bool = False
    ADS: bool = False
    PRICING: bool = False
    FEATURED_OFFER: bool = False
    FEES: bool = False
    PENALTIES: bool = False
    INBOUND: bool = False


class DatasetCoverage(BaseModel):
    status: CoverageState
    rows: int = 0
    date_from: date | None = None
    date_to: date | None = None
    watermark: datetime | None = None


class FetchRequest(BaseModel):
    account_id: UUID
    as_of: datetime
    date_from: date
    date_to: date
    cursor: str | None = None

    def model_post_init(self, _context):
        self.as_of = utc(self.as_of)
        if self.date_from > self.date_to:
            raise ValueError("The start date must precede or equal the end date.")


class ConnectorError(Exception):
    def __init__(
        self,
        kind: Literal["retryable", "permanent", "unauthorized", "rate_limited"],
        message: str,
    ):
        super().__init__(message)
        self.kind = kind


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class ImportStatus(StrEnum):
    SUCCEEDED = "SUCCEEDED"
    REJECTED = "REJECTED"


class ShipmentStatus(StrEnum):
    PLANNED = "PLANNED"
    CONFIRMED = "CONFIRMED"
    RECEIVED = "RECEIVED"
    CANCELLED = "CANCELLED"


class FeeType(StrEnum):
    FEE = "FEE"
    PENALTY = "PENALTY"


PageLimit = Annotated[int, Field(ge=1, le=200)]
PageOffset = Annotated[int, Field(ge=0)]
