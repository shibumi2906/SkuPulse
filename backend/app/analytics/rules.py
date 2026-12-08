from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from app.analytics.compliance import ComplianceParams, FeeVarianceParams
from app.domain.finance import AcosParams, ConversionParams, ReturnsParams
from app.domain.inventory import (
    InventoryParams,
    InventoryResult,
    Risk,
    RuleResult,
    RuleType,
    StaleParams,
)


@dataclass(frozen=True)
class EffectiveRule:
    enabled: bool
    params: (
        InventoryParams
        | StaleParams
        | AcosParams
        | ConversionParams
        | ReturnsParams
        | ComplianceParams
    )
    version: int
    listing_id: UUID | None = None


FINANCIAL_RULES = {
    RuleType.ADS_ACOS: AcosParams,
    RuleType.SALES_CONVERSION: ConversionParams,
    RuleType.SALES_RETURNS: ReturnsParams,
}


def default_params(rule_type: RuleType, stale_hours: int):
    if rule_type == RuleType.DATA_STALE:
        return StaleParams(stale_hours=stale_hours)
    if rule_type == RuleType.INV_STOCKOUT:
        return InventoryParams()
    if rule_type == RuleType.FEE_VARIANCE:
        return FeeVarianceParams()
    return FINANCIAL_RULES.get(rule_type, ComplianceParams)()


def effective(rule_type: RuleType, configs, stale_hours: int, listing_id: UUID | None = None):
    row = configs.get((listing_id, rule_type)) or configs.get((None, rule_type))
    default = default_params(rule_type, stale_hours)
    if row is None:
        return EffectiveRule(enabled=True, params=default, version=0)
    return EffectiveRule(
        row.enabled, type(default).model_validate(row.params), row.version, row.listing_id
    )


def stockout_rule(
    account_id: UUID,
    listing_id: UUID,
    result: InventoryResult,
    rule: EffectiveRule,
) -> RuleResult | None:
    if not rule.enabled:
        return None
    flagged = result.risk in (Risk.CRITICAL, Risk.WARNING)
    condition = "UNKNOWN" if result.risk == Risk.UNKNOWN else ("TRUE" if flagged else "FALSE")
    return RuleResult(
        rule_type=RuleType.INV_STOCKOUT,
        account_id=account_id,
        listing_id=listing_id,
        condition=condition,
        severity=result.risk.value if flagged else None,
        evidence={
            **result.forecast.evidence.model_dump(mode="json"),
            "days_of_supply": str(result.dos) if result.dos is not None else None,
            "first_shortage_day": result.shortage,
            "quality_reasons": result.quality.reasons,
            "receipts": [
                receipt.model_dump(mode="json")
                for receipt in sorted(result.forecast.receipts, key=lambda item: item.shipment_id)
            ],
        },
        impact_kind="REVENUE_AT_RISK" if flagged else None,
        impact_amount=result.forecast.revenue_at_risk if flagged else None,
        currency=result.forecast.currency if flagged else None,
        evaluated_at=result.forecast.evidence.as_of,
        version=rule.version,
    )


def data_stale_rules(
    account, results, ads, as_of: datetime, rule: EffectiveRule
) -> list[RuleResult]:
    if not rule.enabled:
        return []
    evaluations = []
    for capability, dataset, freshness_key, watermark_key in (
        ("INVENTORY", "inventory", "inventory_freshness", "snapshot_at"),
        ("SALES", "daily_metrics", "sales_freshness", "sales_watermark"),
        ("ADS", "ads", None, None),
    ):
        groups = defaultdict(list)
        watermarks = []
        for listing_id, result in results:
            if dataset == "ads":
                age, watermark = ads[listing_id]
            else:
                age = getattr(result, freshness_key)
                watermark = getattr(result.forecast.evidence, watermark_key)
            groups[age].append(str(listing_id))
            if watermark is not None:
                watermarks.append(watermark)
        supported = account.capabilities.get(capability, False)
        flagged = supported and (not results or bool(groups["MISSING"] or groups["STALE"]))
        evaluations.append(
            RuleResult(
                rule_type=RuleType.DATA_STALE,
                account_id=account.id,
                dataset=dataset,
                condition=("TRUE" if flagged else "FALSE") if supported else "UNKNOWN",
                severity="WARNING" if flagged else None,
                evaluated_at=as_of,
                version=rule.version,
                evidence={
                    "dataset": dataset,
                    "supported": supported,
                    "stale_hours": rule.params.stale_hours,
                    "missing_listing_ids": sorted(groups["MISSING"]),
                    "stale_listing_ids": sorted(groups["STALE"]),
                    "last_complete_at": max(watermarks).isoformat()
                    if supported and watermarks
                    else None,
                },
            )
        )
    return evaluations
