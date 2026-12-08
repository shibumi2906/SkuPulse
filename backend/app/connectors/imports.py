from datetime import datetime
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.csv import ParsedUpload, RowError, batch_coverage
from app.domain.clock import SystemClock
from app.domain.data import SCHEMA_VERSION, Dataset, DatasetCoverage, ImportStatus
from app.models.catalog import (
    ChannelAccount,
    DailyMetric,
    DataImport,
    ExchangeRate,
    FeeEvent,
    InboundShipment,
    InventorySnapshot,
    Listing,
    Product,
    Supplier,
)
from app.repositories.catalog import record_id, upsert

OBSERVATIONS = {
    Dataset.INVENTORY: (InventorySnapshot, "observed_at"),
    Dataset.DAILY_METRICS: (DailyMetric, "business_date"),
    Dataset.INBOUND: (InboundShipment, "external_shipment_id"),
    Dataset.FEES: (FeeEvent, "external_event_id"),
}


class ImportReport(BaseModel):
    content_sha256: str
    schema_version: str = SCHEMA_VERSION
    counts: dict[Dataset, int]
    row_count: int
    error_count: int
    errors: list[RowError]
    warnings: list[str]
    coverage: dict[Dataset, DatasetCoverage]


class CommitResult(BaseModel):
    import_id: UUID
    duplicate: bool
    status: ImportStatus
    report: ImportReport


def listing_key(record) -> tuple[str, str]:
    return record.external_listing_id, record.warehouse_code


async def references(db: AsyncSession, account: ChannelAccount):
    products = await db.execute(
        select(Product.sku, Product.id).where(
            Product.workspace_id == account.workspace_id,
        )
    )
    listings = await db.execute(
        select(Listing.external_listing_id, Listing.warehouse_code, Listing.id).where(
            Listing.workspace_id == account.workspace_id, Listing.account_id == account.id
        )
    )
    return dict(products.all()), {
        (external, warehouse): row_id for external, warehouse, row_id in listings.all()
    }


def validate_references(
    upload: ParsedUpload,
    account: ChannelAccount,
    as_of: datetime,
    simulation: bool,
    existing_products: dict,
    existing_listings: dict,
) -> None:
    products = set(existing_products) | {record.sku for _, record in upload.rows[Dataset.PRODUCTS]}
    listings = set(existing_listings) | {
        listing_key(record) for _, record in upload.rows[Dataset.LISTINGS]
    }
    for row, record in upload.rows[Dataset.LISTINGS]:
        if record.sku not in products:
            upload.issue(
                "listings.csv",
                row,
                "sku",
                "UNKNOWN_PRODUCT",
                "The product must exist in this workspace or in the upload.",
            )
        if record.lead_time_days + record.target_cover_days + record.safety_buffer_days > 90:
            upload.issue(
                "listings.csv",
                row,
                "target_cover_days",
                "INVALID_HORIZON",
                "Lead time, buffer and cover must fit within 90 days.",
            )
        if (record.map_price is None) != (record.map_currency is None):
            upload.issue(
                "listings.csv",
                row,
                "map_currency",
                "MAP_CURRENCY_REQUIRED",
                "Provide MAP price and currency together.",
            )
    for dataset in OBSERVATIONS:
        filename = f"{dataset.value}.csv"
        for row, record in upload.rows[dataset]:
            if listing_key(record) not in listings:
                upload.issue(
                    filename,
                    row,
                    "external_listing_id",
                    "UNKNOWN_LISTING",
                    "The listing and warehouse must exist in this account or in the upload.",
                )
            if dataset != Dataset.INBOUND and record.currency != account.currency:
                upload.issue(
                    filename,
                    row,
                    "currency",
                    "CURRENCY_MISMATCH",
                    "The observation currency must match the account currency.",
                )
            if dataset == Dataset.INVENTORY and simulation and record.observed_at > as_of:
                upload.issue(
                    filename,
                    row,
                    "observed_at",
                    "FUTURE_SNAPSHOT",
                    "Inventory cannot be observed after the simulation clock.",
                )


def report_for(upload: ParsedUpload, account: ChannelAccount) -> ImportReport:
    present = {dataset: [record for _, record in found] for dataset, found in upload.rows.items()}
    missing = [f"{dataset.value}.csv" for dataset in Dataset if dataset not in upload.files]
    warnings = []
    if missing:
        warnings.append(
            f"Missing datasets retain existing data. Missing files: {', '.join(missing)}."
        )
    return ImportReport(
        content_sha256=upload.content_sha256,
        counts=upload.counts,
        row_count=sum(upload.counts.values()),
        error_count=upload.error_count,
        errors=upload.errors,
        warnings=warnings,
        coverage=batch_coverage(present, account.timezone, invalid=bool(upload.error_count)),
    )


async def find_receipt(db, account, source, content_hash=None) -> DataImport | None:
    query = select(DataImport).where(
        DataImport.workspace_id == account.workspace_id,
        DataImport.account_id == account.id,
        DataImport.source == source,
    )
    if content_hash is not None:
        query = query.where(DataImport.content_sha256 == content_hash)
    return await db.scalar(query)


async def record_receipt(db, account, source, report):
    scope = account.workspace_id
    receipt_id = record_id(scope, "data_imports", source, report.content_sha256)
    status = ImportStatus.REJECTED if report.error_count else ImportStatus.SUCCEEDED
    await upsert(
        db,
        DataImport,
        [
            {
                "id": receipt_id,
                "workspace_id": scope,
                "account_id": account.id,
                "source": source,
                "content_sha256": report.content_sha256,
                "schema_version": SCHEMA_VERSION,
                "status": status,
                "row_count": report.row_count,
                "error_count": report.error_count,
                "coverage": {
                    dataset.value: item.model_dump(mode="json")
                    for dataset, item in report.coverage.items()
                },
                "errors": [error.model_dump(mode="json") for error in report.errors],
                "completed_at": SystemClock().now(),
            }
        ],
        ("workspace_id", "source", "content_sha256"),
    )
    return receipt_id


async def persist_batch(db, account, rows, receipt_id, existing_products, existing_listings):
    scope = account.workspace_id
    products = existing_products.copy()
    listings = existing_listings.copy()
    product_rows = []
    for record in rows.get(Dataset.PRODUCTS, ()):
        identifier = products.setdefault(record.sku, record_id(scope, "products", record.sku))
        product_rows.append({"id": identifier, "workspace_id": scope, **record.model_dump()})
    await upsert(db, Product, product_rows, ("workspace_id", "sku"))

    listing_rows = []
    for record in rows.get(Dataset.LISTINGS, ()):
        key = listing_key(record)
        identifier = listings.setdefault(key, record_id(scope, "listings", account.id, *key))
        listing_rows.append(
            {
                "id": identifier,
                "workspace_id": scope,
                "account_id": account.id,
                "product_id": products[record.sku],
                **record.model_dump(exclude={"sku"}),
            }
        )
    await upsert(db, Listing, listing_rows, ("account_id", "external_listing_id", "warehouse_code"))

    supplier_ids = {}
    names = sorted(
        {record.supplier_name for record in rows.get(Dataset.INBOUND, ()) if record.supplier_name}
    )
    if names:
        await upsert(
            db,
            Supplier,
            [
                {"id": record_id(scope, "suppliers", name), "workspace_id": scope, "name": name}
                for name in names
            ],
            ("workspace_id", "name"),
            keep_existing=True,
        )
        supplier_ids = dict(
            (
                await db.execute(
                    select(Supplier.name, Supplier.id).where(
                        Supplier.workspace_id == scope,
                        Supplier.name.in_(names),
                    )
                )
            ).all()
        )

    for dataset, (table, key_column) in OBSERVATIONS.items():
        observations = []
        for record in rows.get(dataset, ()):
            listing_id = listings[listing_key(record)]
            values = record.model_dump(
                exclude={"external_listing_id", "warehouse_code", "supplier_name"}
            )
            if dataset == Dataset.INBOUND:
                values["supplier_id"] = supplier_ids.get(record.supplier_name)
            else:
                values["source_import_id"] = receipt_id
            observations.append(
                {
                    "id": record_id(scope, table.__tablename__, listing_id, values[key_column]),
                    "workspace_id": scope,
                    "listing_id": listing_id,
                    **values,
                }
            )
        await upsert(db, table, observations, ("listing_id", key_column))

    fx_rows = [
        {
            "id": record_id(
                scope, "exchange_rates", record.rate_date, record.from_currency, record.to_currency
            ),
            "workspace_id": scope,
            **record.model_dump(),
        }
        for record in rows.get(Dataset.FX, ())
    ]
    await upsert(
        db, ExchangeRate, fx_rows, ("workspace_id", "rate_date", "from_currency", "to_currency")
    )


async def preview_upload(db, account, upload, as_of, simulation) -> ImportReport:
    products, listings = await references(db, account)
    validate_references(upload, account, as_of, simulation, products, listings)
    return report_for(upload, account)


async def commit_upload(db, account, upload, dataset, as_of, simulation) -> CommitResult:
    """The caller holds the workspace row lock and owns the transaction."""
    source = f"CSV:{account.id}:{dataset.value if dataset else 'bundle'}"
    existing = await find_receipt(db, account, source, upload.content_sha256)
    if existing is not None:
        saved_report = ImportReport(
            content_sha256=existing.content_sha256,
            schema_version=existing.schema_version,
            row_count=existing.row_count,
            error_count=0,
            errors=[],
            counts={
                name: coverage["rows"]
                for name, coverage in existing.coverage.items()
                if coverage["rows"] or Dataset(name) in upload.files
            },
            warnings=report_for(upload, account).warnings,
            coverage=existing.coverage,
        )
        return CommitResult(
            import_id=existing.id,
            duplicate=True,
            status=ImportStatus.SUCCEEDED,
            report=saved_report,
        )

    products, listings = await references(db, account)
    validate_references(upload, account, as_of, simulation, products, listings)
    report = report_for(upload, account)
    if report.error_count:
        receipt = await record_receipt(db, account, f"REJECTED:{source}", report)
        return CommitResult(
            import_id=receipt, duplicate=False, status=ImportStatus.REJECTED, report=report
        )

    receipt = await record_receipt(db, account, source, report)
    await persist_batch(
        db,
        account,
        {name: [record for _, record in batch] for name, batch in upload.rows.items()},
        receipt,
        products,
        listings,
    )
    return CommitResult(
        import_id=receipt, duplicate=False, status=ImportStatus.SUCCEEDED, report=report
    )
