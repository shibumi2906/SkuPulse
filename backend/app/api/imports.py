from collections.abc import Awaitable, Callable
from datetime import datetime
from secrets import compare_digest
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.exceptions import HTTPException
from starlette.formparsers import MultiPartException
from starlette.types import Message

from app.api.auth import CurrentSession, require_csrf
from app.api.dependencies import Config, Db
from app.api.errors import ApiError, ErrorEnvelope
from app.connectors.csv import ParsedUpload, RowError, parse_upload
from app.connectors.imports import CommitResult, ImportReport, commit_upload, preview_upload
from app.domain.data import Dataset, DatasetCoverage, ImportStatus, Page, PageLimit, PageOffset
from app.models.catalog import DataImport
from app.models.foundation import Workspace
from app.repositories.catalog import lock_workspace, paginate, scoped_account
from app.workspaces import business_clock

router = APIRouter(prefix="/imports", tags=["Imports"], responses={401: {"model": ErrorEnvelope}})
BODY_LIMIT_ERROR = "The upload exceeds the configured size limit."
UPLOAD_ERRORS = {status: {"model": ErrorEnvelope} for status in (400, 403, 404, 409, 413)}


class UploadInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    account_id: UUID
    dataset: Dataset | None = None
    expected_hash: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None


class ImportView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    account_id: UUID
    source: str
    status: ImportStatus
    content_sha256: str
    schema_version: str
    row_count: int
    error_count: int
    coverage: dict[Dataset, DatasetCoverage]
    errors: list[RowError]
    completed_at: datetime


def upload_schema(*, commit: bool):
    properties = {
        "account_id": {"type": "string", "format": "uuid"},
        "dataset": {"type": "string", "enum": [name.value for name in Dataset]},
        "file": {"type": "string", "format": "binary"},
    }
    required = ["account_id", "file"]
    if commit:
        properties["expected_hash"] = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
        required.append("expected_hash")
    return {
        "requestBody": {
            "required": True,
            "content": {
                "multipart/form-data": {
                    "schema": {"type": "object", "properties": properties, "required": required}
                },
            },
        }
    }


def limited_receive(
    receive: Callable[[], Awaitable[Message]],
    maximum: int,
) -> Callable[[], Awaitable[Message]]:
    received = 0

    async def capped() -> Message:
        nonlocal received
        message = await receive()
        received += len(message.get("body", b""))
        if received > maximum:
            raise MultiPartException(BODY_LIMIT_ERROR)
        return message

    return capped


async def read_upload(
    request: Request,
    settings: Config,
    query_dataset: Dataset | None,
    *,
    commit: bool,
) -> tuple[UploadInput, ParsedUpload]:
    if (
        request.headers.get("content-type", "").partition(";")[0].strip().lower()
        != "multipart/form-data"
    ):
        raise ApiError(422, "UPLOAD_REQUIRED", "Send the upload as multipart/form-data.")
    maximum = settings.max_import_bytes
    bounded = Request(request.scope, receive=limited_receive(request.receive, maximum + 32768))
    try:
        async with bounded.form(max_files=1, max_fields=3, max_part_size=4096) as form:
            upload = form.get("file")
            if not isinstance(upload, UploadFile) or len(form.multi_items()) != len(form):
                raise ApiError(422, "INVALID_UPLOAD", "Provide exactly one file and unique fields.")
            values = {key: value for key, value in form.items() if key != "file"}
            if any(not isinstance(value, str) for value in values.values()):
                raise ApiError(422, "INVALID_UPLOAD", "Provide upload options as text.")
            if query_dataset is not None:
                if "dataset" in values and values["dataset"] != query_dataset.value:
                    raise ApiError(422, "DATASET_CONFLICT", "The dataset parameters must match.")
                values["dataset"] = query_dataset.value
            try:
                options = UploadInput.model_validate(values)
            except ValidationError:
                raise ApiError(
                    422, "INVALID_UPLOAD", "Check the account, dataset and hash fields."
                ) from None
            if commit and not options.expected_hash:
                raise ApiError(422, "HASH_REQUIRED", "Preview the selected file to obtain a hash.")
            content = await upload.read(maximum + 1)
            if len(content) > maximum:
                raise ApiError(413, "UPLOAD_TOO_LARGE", BODY_LIMIT_ERROR)
            filename = upload.filename or ""
    except HTTPException as exc:
        if exc.detail == BODY_LIMIT_ERROR:
            raise ApiError(413, "UPLOAD_TOO_LARGE", BODY_LIMIT_ERROR) from None
        raise ApiError(
            400, "INVALID_MULTIPART", "The multipart upload could not be read."
        ) from None
    parsed = await run_in_threadpool(
        parse_upload,
        content,
        options.dataset,
        filename,
        settings.max_import_rows,
    )
    return options, parsed


async def get_import_account(db, workspace_id, account_id):
    account = await scoped_account(db, workspace_id, account_id)
    if account is None:
        raise ApiError(404, "ACCOUNT_NOT_FOUND", "The account was not found.")
    if not account.enabled:
        raise ApiError(409, "ACCOUNT_DISABLED", "Enable the account before importing data.")
    return account


@router.post(
    "/preview",
    dependencies=[Depends(require_csrf)],
    responses=UPLOAD_ERRORS,
    openapi_extra=upload_schema(commit=False),
)
async def preview(
    request: Request,
    settings: Config,
    db: Db,
    session: CurrentSession,
    dataset: Dataset | None = None,
) -> ImportReport:
    options, parsed = await read_upload(request, settings, dataset, commit=False)
    account = await get_import_account(db, session.workspace_id, options.account_id)
    workspace = await db.get(Workspace, session.workspace_id)
    as_of = business_clock(settings, workspace).now()
    return await preview_upload(db, account, parsed, as_of, settings.app_mode == "demo")


@router.post(
    "/commit",
    status_code=201,
    dependencies=[Depends(require_csrf)],
    responses={**UPLOAD_ERRORS, 200: {"model": CommitResult}},
    openapi_extra=upload_schema(commit=True),
)
async def commit(
    request: Request,
    response: Response,
    settings: Config,
    db: Db,
    session: CurrentSession,
    dataset: Dataset | None = None,
) -> CommitResult:
    options, parsed = await read_upload(request, settings, dataset, commit=True)
    if not compare_digest(parsed.content_sha256, options.expected_hash):
        raise ApiError(
            409, "HASH_MISMATCH", "The file changed. Preview it again before committing."
        )
    workspace = await lock_workspace(db, session.workspace_id)
    account = await get_import_account(db, session.workspace_id, options.account_id)
    result = await commit_upload(
        db,
        account,
        parsed,
        options.dataset,
        business_clock(settings, workspace).now(),
        settings.app_mode == "demo",
    )
    await db.commit()
    if result.status == ImportStatus.REJECTED:
        raise ApiError(
            422,
            "IMPORT_REJECTED",
            f"Import rejected with {result.report.error_count} validation errors.",
            details=[error.model_dump() for error in result.report.errors],
        )
    if result.duplicate:
        response.status_code = 200
    return result


@router.get("")
async def history(
    db: Db,
    session: CurrentSession,
    limit: PageLimit = 50,
    offset: PageOffset = 0,
) -> Page[ImportView]:
    query = select(DataImport).where(DataImport.workspace_id == session.workspace_id)
    result, total = await paginate(
        db,
        query,
        limit=limit,
        offset=offset,
        sort=(DataImport.completed_at.desc(), DataImport.id.desc()),
    )
    return Page[ImportView](
        items=[ImportView.model_validate(row) for row in result.scalars()],
        total=total,
        limit=limit,
        offset=offset,
    )
