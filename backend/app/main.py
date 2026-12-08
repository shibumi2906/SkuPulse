import logging
import re
from contextlib import asynccontextmanager
from time import monotonic
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException

from app.api import auth, catalog, imports, incidents, intelligence, inventory, jira, jobs, system
from app.api.errors import ApiError, ErrorEnvelope, ErrorInfo
from app.config import Settings, load_settings
from app.db import database, migration_heads
from app.logging import configure_logging, log_event

logger = logging.getLogger(__name__)
REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


def error_response(
    request: Request,
    status: int,
    code: str,
    message: str,
    *,
    details: list[dict[str, str | int]] | None = None,
    headers: dict[str, str] | None = None,
):
    request.state.error_code = code
    body = ErrorEnvelope(
        error=ErrorInfo(code=code, message=message, details=details or []),
        request_id=request.state.request_id,
    )
    return JSONResponse(body.model_dump(), status_code=status, headers=headers)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings if settings is not None else load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        configure_logging(settings.log_level)
        app.state.auth = auth.AuthService(settings)
        app.state.migration_heads = migration_heads()
        engine, app.state.sessions = database(settings)
        try:
            yield
        finally:
            await engine.dispose()

    app = FastAPI(
        title="SkuPulse API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",
        responses={
            422: {"model": ErrorEnvelope},
            500: {"model": ErrorEnvelope},
            503: {"model": ErrorEnvelope},
        },
    )
    app.state.settings = settings

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        incoming = request.headers.get("x-request-id", "")
        request.state.request_id = incoming if REQUEST_ID.fullmatch(incoming) else str(uuid4())
        start = monotonic()
        try:
            response = await call_next(request)
        except (SQLAlchemyError, OSError, TimeoutError) as exc:
            log_event(
                logger,
                "database_unavailable",
                level=logging.ERROR,
                request_id=request.state.request_id,
                error_type=type(exc).__name__,
            )
            response = error_response(request, 503, "UNAVAILABLE", "The service is unavailable.")
        except Exception as exc:
            log_event(
                logger,
                "request_failed",
                level=logging.ERROR,
                request_id=request.state.request_id,
                error_type=type(exc).__name__,
            )
            response = error_response(
                request, 500, "INTERNAL_ERROR", "An unexpected error occurred."
            )
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["Cache-Control"] = "no-store"
        log_event(
            logger,
            "http_request",
            request_id=request.state.request_id,
            method=request.method,
            status=response.status_code,
            elapsed_ms=round((monotonic() - start) * 1000, 2),
            error=getattr(request.state, "error_code", None),
        )
        return response

    @app.exception_handler(ApiError)
    async def handle_api_error(request: Request, exc: ApiError):
        return error_response(
            request,
            exc.status,
            exc.code,
            exc.message,
            headers=exc.headers,
            details=exc.details,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation(request: Request, exc: RequestValidationError):
        return error_response(
            request,
            422,
            "INVALID_INPUT",
            "Check the submitted input.",
            details=[{"code": error["type"]} for error in exc.errors()],
        )

    @app.exception_handler(HTTPException)
    async def handle_http_error(request: Request, exc: HTTPException):
        messages = {
            404: ("NOT_FOUND", "The requested resource was not found."),
            405: ("METHOD_NOT_ALLOWED", "This method is not allowed."),
        }
        code, message = messages.get(exc.status_code, ("HTTP_ERROR", "The request failed."))
        return error_response(request, exc.status_code, code, message, headers=exc.headers)

    app.include_router(system.router, prefix="/api/v1")
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(catalog.router, prefix="/api/v1")
    app.include_router(imports.router, prefix="/api/v1")
    app.include_router(inventory.router, prefix="/api/v1")
    app.include_router(incidents.router, prefix="/api/v1")
    app.include_router(jira.router, prefix="/api/v1")
    app.include_router(intelligence.router, prefix="/api/v1")
    app.include_router(jobs.router, prefix="/api/v1")
    return app
