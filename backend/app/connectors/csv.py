import csv
import io
import stat
import zipfile
import zlib
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import PurePosixPath
from uuid import UUID
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ValidationError

from app.connectors.contracts import BATCH_FIELDS, NATURAL_KEYS, ROWS, NormalizedBatch
from app.domain.data import (
    ConnectorCapabilities,
    ConnectorError,
    CoverageState,
    Dataset,
    DatasetCoverage,
    FetchRequest,
)

MAX_EXPANDED_BYTES = 20 * 1024 * 1024
MAX_BATCH_ROWS = 100_000
ERROR_LIMIT = 100
FILENAMES = {f"{dataset.value}.csv": dataset for dataset in Dataset}
CSV_CAPABILITIES = ConnectorCapabilities(
    INVENTORY=True,
    SALES=True,
    ADS=True,
    PRICING=True,
    FEATURED_OFFER=True,
    FEES=True,
    PENALTIES=True,
    INBOUND=True,
)


class RowError(BaseModel):
    file: str
    row: int
    column: str
    code: str
    message: str


@dataclass
class ParsedUpload:
    content_sha256: str
    files: set[Dataset] = field(default_factory=set)
    rows: dict[Dataset, list[tuple[int, BaseModel]]] = field(
        default_factory=lambda: defaultdict(list)
    )
    counts: dict[Dataset, int] = field(default_factory=dict)
    errors: list[RowError] = field(default_factory=list)
    error_count: int = 0

    def issue(self, file: str, row: int, column: str, code: str, message: str) -> None:
        self.error_count += 1
        if len(self.errors) < ERROR_LIMIT:
            self.errors.append(
                RowError(file=file, row=row, column=column, code=code, message=message)
            )


class InvalidArchive(ValueError):
    pass


def archive_files(payload: bytes) -> dict[Dataset, bytes]:
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = archive.infolist()
            if not entries:
                raise InvalidArchive("The ZIP archive is empty.")
            expanded = 0
            files = {}
            for entry in entries:
                name = entry.filename
                if (
                    name not in FILENAMES
                    or entry.orig_filename != name
                    or PurePosixPath(name).name != name
                    or entry.is_dir()
                    or stat.S_ISLNK(entry.external_attr >> 16)
                    or entry.flag_bits & 1
                    or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                ):
                    raise InvalidArchive("Use only allowed CSV files at the archive root.")
                dataset = FILENAMES[name]
                if dataset in files:
                    raise InvalidArchive("The ZIP archive contains a duplicate dataset.")
                expanded += entry.file_size
                if expanded > MAX_EXPANDED_BYTES:
                    raise InvalidArchive("Expanded ZIP data exceeds 20 MiB.")
                with archive.open(entry) as source:
                    content = source.read(entry.file_size + 1)
                if len(content) != entry.file_size or zipfile.is_zipfile(io.BytesIO(content)):
                    raise InvalidArchive("The ZIP archive contains an invalid or nested file.")
                files[dataset] = content
            return files
    except (
        zipfile.BadZipFile,
        NotImplementedError,
        RuntimeError,
        EOFError,
        OSError,
        zlib.error,
    ) as exc:
        raise InvalidArchive("The ZIP archive is invalid or uses unsupported compression.") from exc


def parse_file(parsed: ParsedUpload, dataset: Dataset, payload: bytes, max_rows: int) -> bool:
    filename = f"{dataset.value}.csv"
    model = ROWS[dataset]
    count = sum(parsed.counts.values())
    row = 1
    parsed.counts[dataset] = 0
    try:
        source = io.StringIO(payload.decode("utf-8-sig"), newline="")
        reader = csv.reader(source, strict=True)
        header = next(reader, [])
        if len(header) != len(model.model_fields) or set(header) != set(model.model_fields):
            parsed.issue(filename, 1, "", "INVALID_HEADER", "Use the exact canonical column names.")
            return True

        seen: set[tuple] = set()
        while True:
            row = reader.line_num + 1
            values = next(reader, None)
            if values is None:
                break
            if count >= max_rows:
                parsed.issue(filename, row, "", "ROW_LIMIT", "The combined row limit was exceeded.")
                return False
            count += 1
            parsed.counts[dataset] += 1
            if len(values) != len(header):
                parsed.issue(
                    filename, row, "", "INVALID_COLUMNS", "The row has the wrong column count."
                )
                continue
            raw = dict(zip(header, values, strict=True))
            try:
                normalized = model.model_validate(
                    {column: value if value != "" else None for column, value in raw.items()}
                )
            except ValidationError as exc:
                for error in exc.errors(
                    include_input=False, include_context=False, include_url=False
                ):
                    parsed.issue(filename, row, str(error["loc"][0]), "INVALID_VALUE", error["msg"])
                continue
            if dataset == Dataset.INBOUND and normalized.expected_date is None:
                parsed.issue(
                    filename,
                    row,
                    "expected_date",
                    "INVALID_VALUE",
                    "Use a date in YYYY-MM-DD format.",
                )
                continue
            key = tuple(getattr(normalized, column) for column in NATURAL_KEYS[dataset])
            if key in seen:
                parsed.issue(
                    filename,
                    row,
                    NATURAL_KEYS[dataset][0],
                    "DUPLICATE_KEY",
                    "The natural key already occurs in this upload.",
                )
                continue
            seen.add(key)
            parsed.rows[dataset].append((row, normalized))
    except (UnicodeDecodeError, csv.Error):
        parsed.issue(filename, row, "", "INVALID_CSV", "Use well-formed UTF-8 CSV.")
    return True


def parse_upload(
    payload: bytes,
    dataset: Dataset | None,
    filename: str,
    max_rows: int,
) -> ParsedUpload:
    parsed = ParsedUpload(sha256(payload).hexdigest())
    is_zip = (
        filename.lower().endswith(".zip")
        or payload.startswith(b"PK\x03\x04")
        or zipfile.is_zipfile(io.BytesIO(payload))
    )
    if is_zip and dataset is not None:
        parsed.issue(
            "upload.zip", 0, "dataset", "UNEXPECTED_DATASET", "Select ZIP bundle for an archive."
        )
        return parsed
    if not is_zip and dataset is None:
        parsed.issue(
            "upload", 0, "dataset", "DATASET_REQUIRED", "Select a dataset for a single CSV."
        )
        return parsed
    try:
        files = archive_files(payload) if is_zip else {dataset: payload}
    except InvalidArchive as exc:
        parsed.issue("upload.zip", 0, "", "INVALID_ARCHIVE", str(exc))
        return parsed
    parsed.files = set(files)
    for name, content in files.items():
        if not parse_file(parsed, name, content, min(max_rows, MAX_BATCH_ROWS)):
            break
    return parsed


def batch_coverage(
    rows: dict[Dataset, list[BaseModel]],
    timezone: str,
    *,
    invalid: bool = False,
    unsupported: frozenset[Dataset] = frozenset(),
) -> dict[Dataset, DatasetCoverage]:
    zone = ZoneInfo(timezone)
    result = {}
    for dataset in Dataset:
        items = rows.get(dataset, [])
        dates: list[date] = []
        watermark = None
        state = CoverageState.COMPLETE if items else CoverageState.PARTIAL
        if dataset == Dataset.INVENTORY and items:
            snapshots = [item.observed_at for item in items]
            watermark = max(snapshots)
            dates = [snapshot.astimezone(zone).date() for snapshot in snapshots]
        elif dataset == Dataset.DAILY_METRICS:
            dates = [item.business_date for item in items]
            by_listing = defaultdict(list)
            for item in items:
                by_listing[(item.external_listing_id, item.warehouse_code)].append(
                    item.business_date
                )
            if any(not item.data_final for item in items) or any(
                (max(window) - min(window)).days + 1 != len(set(window))
                for window in by_listing.values()
            ):
                state = CoverageState.PARTIAL
        elif dataset in (Dataset.FX, Dataset.FEES, Dataset.INBOUND):
            date_field = {
                Dataset.FX: "rate_date",
                Dataset.FEES: "business_date",
                Dataset.INBOUND: "expected_date",
            }[dataset]
            dates = [value for item in items if (value := getattr(item, date_field)) is not None]
        if not watermark and dates:
            watermark = datetime.combine(max(dates), datetime.min.time(), tzinfo=zone).astimezone(
                UTC
            )
        if invalid:
            state = CoverageState.FAILED
        elif dataset in unsupported:
            state = CoverageState.UNSUPPORTED
        result[dataset] = DatasetCoverage(
            status=state,
            rows=len(items),
            date_from=min(dates, default=None),
            date_to=max(dates, default=None),
            watermark=watermark,
        )
    return result


class CSVConnector:
    def __init__(self, account_id: UUID, timezone: str, upload: ParsedUpload):
        self.account_id = account_id
        self.timezone = timezone
        self.upload = upload

    def capabilities(self) -> ConnectorCapabilities:
        return CSV_CAPABILITIES

    async def fetch(self, request: FetchRequest) -> NormalizedBatch:
        if request.account_id != self.account_id:
            raise ConnectorError("unauthorized", "The CSV source belongs to another account.")
        if self.upload.error_count or request.cursor is not None:
            raise ConnectorError(
                "permanent", "The CSV source is invalid or the cursor is unsupported."
            )
        zone = ZoneInfo(self.timezone)
        result = {}
        for dataset, found in self.upload.rows.items():
            items = [record for _, record in found]
            if dataset == Dataset.INVENTORY:
                items = [
                    record
                    for record in items
                    if record.observed_at <= request.as_of
                    and request.date_from
                    <= record.observed_at.astimezone(zone).date()
                    <= request.date_to
                ]
            if dataset in (Dataset.DAILY_METRICS, Dataset.FEES, Dataset.FX):
                key = "rate_date" if dataset == Dataset.FX else "business_date"
                items = [
                    record
                    for record in items
                    if request.date_from <= getattr(record, key) <= request.date_to
                ]
            result[dataset] = items
        return NormalizedBatch(
            account_id=self.account_id,
            fetched_at=request.as_of,
            coverage=batch_coverage(result, self.timezone),
            **{BATCH_FIELDS[dataset]: records for dataset, records in result.items()},
        )
