from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class AnomalyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_baseline_days: int = Field(default=10, ge=10, le=14, strict=True)
    z_score: Decimal = Field(default=Decimal("2"), ge=0)


class AcosParams(AnomalyParams):
    relative_pct: Decimal = Field(default=Decimal("30"), ge=0)
    points: Decimal = Field(default=Decimal("5"), ge=0)
    min_spend: Decimal = Field(default=Decimal("50"), ge=0)
    max_revenue_pct: Decimal = Field(default=Decimal("110"), ge=0)
    critical_excess: Decimal = Field(default=Decimal("250"), ge=0)


class ConversionParams(AnomalyParams):
    max_baseline_pct: Decimal = Field(default=Decimal("70"), ge=0, le=100)
    points: Decimal = Field(default=Decimal("2"), ge=0)
    min_sessions: int = Field(default=100, ge=1, strict=True)


class ReturnsParams(AnomalyParams):
    relative_pct: Decimal = Field(default=Decimal("50"), ge=0)
    points: Decimal = Field(default=Decimal("3"), ge=0)
    min_units: int = Field(default=20, ge=1, strict=True)
