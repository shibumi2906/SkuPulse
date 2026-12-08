from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import select

from app.api.auth import CurrentSession, require_csrf
from app.api.dependencies import Db
from app.api.errors import ApiError, ErrorEnvelope
from app.connectors.contracts import Code, Currency
from app.connectors.csv import CSV_CAPABILITIES
from app.domain.data import (
    Channel,
    ConnectorCapabilities,
    Dataset,
    DatasetCoverage,
    Page,
    PageLimit,
    PageOffset,
)
from app.models.catalog import ChannelAccount
from app.repositories.catalog import (
    account_coverage,
    catalog_page,
    lock_workspace,
    paginate,
    record_id,
    scoped_account,
    upsert,
)

router = APIRouter(tags=["Catalog"], responses={401: {"model": ErrorEnvelope}})


class AccountInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Code
    channel: Literal["CSV"] = "CSV"
    external_account_id: Code
    marketplace_code: Annotated[Code, Field(max_length=24)]
    timezone: Annotated[str, Field(max_length=64)]
    currency: Currency

    @field_validator("timezone")
    @classmethod
    def iana_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("Use an IANA timezone.") from exc
        return value


class AccountRef(BaseModel):
    id: UUID
    name: str
    channel: Channel


class AccountView(AccountRef):
    model_config = ConfigDict(from_attributes=True)
    external_account_id: str
    marketplace_code: str
    timezone: str
    currency: str
    enabled: bool
    capabilities: ConnectorCapabilities
    coverage: dict[Dataset, DatasetCoverage]


class ListingView(BaseModel):
    listing_id: UUID
    sku: str
    title: str
    account: AccountRef
    warehouse: str
    priority: bool
    active: bool


def account_view(account, coverage):
    return AccountView(
        id=account.id,
        name=account.name,
        channel=account.channel,
        timezone=account.timezone,
        external_account_id=account.external_account_id,
        marketplace_code=account.marketplace_code,
        currency=account.currency,
        enabled=account.enabled,
        capabilities=account.capabilities,
        coverage=coverage,
    )


@router.get("/accounts")
async def accounts(
    db: Db,
    session: CurrentSession,
    limit: PageLimit = 50,
    offset: PageOffset = 0,
) -> Page[AccountView]:
    query = select(ChannelAccount).where(ChannelAccount.workspace_id == session.workspace_id)
    result, total = await paginate(
        db, query, limit=limit, offset=offset, sort=(ChannelAccount.name, ChannelAccount.id)
    )
    found = list(result.scalars())
    coverage = await account_coverage(db, session.workspace_id, [item.id for item in found])
    return Page[AccountView](
        items=[account_view(row, coverage.get(row.id, {})) for row in found],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.post(
    "/accounts",
    status_code=201,
    dependencies=[Depends(require_csrf)],
    responses={403: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def create_account(body: AccountInput, db: Db, session: CurrentSession) -> AccountView:
    workspace = session.workspace_id
    await lock_workspace(db, workspace)
    existing = await db.scalar(
        select(ChannelAccount.id).where(
            ChannelAccount.workspace_id == workspace,
            ChannelAccount.channel == Channel.CSV,
            ChannelAccount.external_account_id == body.external_account_id,
            ChannelAccount.marketplace_code == body.marketplace_code,
        )
    )
    if existing is not None:
        raise ApiError(
            409, "ACCOUNT_EXISTS", "An account already uses this external ID and marketplace."
        )
    account_id = record_id(
        workspace, "channel_accounts", Channel.CSV, body.external_account_id, body.marketplace_code
    )
    await upsert(
        db,
        ChannelAccount,
        [
            {
                "id": account_id,
                "workspace_id": workspace,
                "enabled": True,
                "capabilities": CSV_CAPABILITIES.model_dump(),
                **body.model_dump(),
            }
        ],
        ("workspace_id", "channel", "external_account_id", "marketplace_code"),
        keep_existing=True,
    )
    account = await scoped_account(db, workspace, account_id)
    response = account_view(account, {})
    await db.commit()
    return response


@router.get("/catalog/listings", responses={404: {"model": ErrorEnvelope}})
async def listings(
    db: Db,
    session: CurrentSession,
    account_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
    limit: PageLimit = 50,
    offset: PageOffset = 0,
) -> Page[ListingView]:
    if (
        account_id is not None
        and await scoped_account(db, session.workspace_id, account_id) is None
    ):
        raise ApiError(404, "ACCOUNT_NOT_FOUND", "The account was not found.")
    result, total = await catalog_page(db, session.workspace_id, account_id, q, limit, offset)
    return Page[ListingView](
        items=[
            ListingView(
                listing_id=listing.id,
                sku=product.sku,
                title=product.title,
                account=AccountRef(id=account.id, name=account.name, channel=account.channel),
                warehouse=listing.warehouse_code,
                priority=product.priority,
                active=product.active,
            )
            for listing, product, account in result.all()
        ],
        total=total,
        limit=limit,
        offset=offset,
    )
