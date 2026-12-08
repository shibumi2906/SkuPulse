from sqlalchemy import Date, case, cast, func, select

from app.models.catalog import ChannelAccount, ExchangeRate
from app.models.incidents import Incident


def incident_priority(workspace_id, base_currency):
    local_seen = cast(func.timezone(ChannelAccount.timezone, Incident.last_seen_at), Date)
    business_date = case(
        (
            Incident.impact_kind.in_(("ACTUAL_CHARGE_VARIANCE", "CONFIRMED_CHARGE")),
            func.coalesce(cast(Incident.evidence["business_date"].as_string(), Date), local_seen),
        ),
        else_=local_seen,
    )
    rate = (
        select(ExchangeRate.rate)
        .where(
            ExchangeRate.workspace_id == workspace_id,
            ExchangeRate.from_currency == Incident.currency,
            ExchangeRate.to_currency == base_currency,
            ExchangeRate.rate_date.between(business_date - 7, business_date),
        )
        .order_by(ExchangeRate.rate_date.desc())
        .limit(1)
        .correlate(Incident, ChannelAccount)
        .scalar_subquery()
    )
    comparable = case(
        (Incident.currency == base_currency, Incident.impact_amount),
        else_=Incident.impact_amount * rate,
    )
    return Incident.severity, comparable.desc().nulls_last(), Incident.first_seen_at, Incident.id
