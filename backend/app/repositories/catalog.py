from uuid import UUID, uuid5

from sqlalchemy import and_, func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.catalog import ChannelAccount, DataImport, Listing, Product
from app.models.foundation import Workspace


def record_id(workspace_id: UUID, entity: str, *key: object) -> UUID:
    import json

    return uuid5(workspace_id, json.dumps([entity, *key], default=str, ensure_ascii=False))


async def scoped_account(
    db: AsyncSession,
    workspace_id: UUID,
    account_id: UUID,
) -> ChannelAccount | None:
    return await db.scalar(
        select(ChannelAccount).where(
            ChannelAccount.workspace_id == workspace_id,
            ChannelAccount.id == account_id,
        )
    )


async def lock_workspace(db: AsyncSession, workspace_id: UUID) -> Workspace:
    return (
        await db.scalars(select(Workspace).where(Workspace.id == workspace_id).with_for_update())
    ).one()


async def upsert(db, model, rows, keys, *, keep_existing=False):
    for start in range(0, len(rows), 500):
        subset = rows[start : start + 500]
        statement = insert(model).values(subset)
        if keep_existing:
            statement = statement.on_conflict_do_nothing(index_elements=keys)
        else:
            changes = {
                name: statement.excluded[name]
                for name in subset[0]
                if name not in {*keys, "id", "workspace_id"}
            }
            changes["updated_at"] = func.now()
            statement = statement.on_conflict_do_update(index_elements=keys, set_=changes)
        await db.execute(statement)


async def paginate(db, query, *, limit, offset, sort):
    count = select(func.count()).select_from(query.order_by(None).subquery())
    total = await db.scalar(count)
    result = await db.execute(query.order_by(*sort).offset(offset).limit(limit))
    return result, total


async def catalog_page(db, workspace_id, account_id, q, limit, offset):
    query = (
        select(Listing, Product, ChannelAccount)
        .join(
            Product,
            and_(Product.workspace_id == Listing.workspace_id, Product.id == Listing.product_id),
        )
        .join(
            ChannelAccount,
            and_(
                ChannelAccount.workspace_id == Listing.workspace_id,
                ChannelAccount.id == Listing.account_id,
            ),
        )
        .where(Listing.workspace_id == workspace_id)
    )
    if account_id is not None:
        query = query.where(Listing.account_id == account_id)
    if q:
        query = query.where(
            or_(
                Product.sku.icontains(q, autoescape=True),
                Product.title.icontains(q, autoescape=True),
            )
        )
    return await paginate(db, query, limit=limit, offset=offset, sort=(Product.sku, Listing.id))


async def account_coverage(db, workspace_id, ids):
    if not ids:
        return {}
    # Latest successful delivered coverage per account, in one scoped query.
    from app.domain.data import ImportStatus

    latest = (
        select(DataImport.account_id, DataImport.coverage)
        .where(
            DataImport.workspace_id == workspace_id,
            DataImport.account_id.in_(ids),
            DataImport.status == ImportStatus.SUCCEEDED,
        )
        .distinct(DataImport.account_id)
        .order_by(
            DataImport.account_id,
            DataImport.completed_at.desc(),
            DataImport.id.desc(),
        )
    )
    return dict((await db.execute(latest)).all())
