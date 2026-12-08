import hmac
from collections import deque
from datetime import timedelta
from os import name as platform_name
from pathlib import Path
from secrets import token_urlsafe
from tempfile import NamedTemporaryFile
from time import monotonic
from typing import Annotated, Literal

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select, update
from starlette.concurrency import run_in_threadpool

from app.api.dependencies import Config, Db
from app.api.errors import ApiError, ErrorEnvelope
from app.config import Settings
from app.domain.clock import SystemClock
from app.models.foundation import Session
from app.workspaces import WORKSPACE_ID

COOKIE = "skupulse_session"
SESSION_TTL = timedelta(hours=8)
TECHNICAL_CLOCK = SystemClock()
router = APIRouter(prefix="/auth", tags=["Authentication"])


def demo_secret(directory: Path) -> str:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = directory / "session.key"
    if not target.exists():
        with NamedTemporaryFile(dir=directory, delete=False) as temporary:
            temporary.write(token_urlsafe(48).encode())
            path = Path(temporary.name)
        try:
            # Windows rename is exclusive, while POSIX rename can replace the target.
            if platform_name == "nt":
                path.rename(target)
            else:
                target.hardlink_to(path)
        except FileExistsError:
            pass
        finally:
            path.unlink(missing_ok=True)
    secret = target.read_text(encoding="ascii")
    if len(secret) < 32:
        raise RuntimeError("Invalid saved demo session secret")
    return secret


class AuthService:
    def __init__(self, settings: Settings) -> None:
        self.secret = (
            demo_secret(settings.state_dir)
            if settings.app_mode == "demo"
            else settings.session_secret.get_secret_value()
        ).encode()
        self.mode = settings.app_mode
        self.hasher = PasswordHasher()
        self.password_hash = (
            self.hasher.hash(settings.admin_password.get_secret_value())
            if self.mode == "local"
            else None
        )
        self.attempts: dict[str, deque[float]] = {}
        self.last_prune = monotonic()

    def check_rate(self, ip: str) -> None:
        now = monotonic()
        cutoff = now - 60
        if now - self.last_prune >= 60:
            self.attempts = {
                key: times for key, times in self.attempts.items() if times[-1] > cutoff
            }
            self.last_prune = now
        times = self.attempts.setdefault(ip, deque())
        while times and times[0] <= cutoff:
            times.popleft()
        if len(times) >= 5:
            raise ApiError(429, "LOGIN_THROTTLED", "Try again later.", {"Retry-After": "60"})
        times.append(now)

    async def verify_password(self, password: SecretStr | None) -> None:
        if self.password_hash is None:
            return
        try:
            if password and await run_in_threadpool(
                self.hasher.verify, self.password_hash, password.get_secret_value()
            ):
                return
        except VerifyMismatchError:
            pass
        raise ApiError(401, "INVALID_PASSWORD", "Incorrect password.")

    def digest(self, purpose: str, token: str) -> str:
        return hmac.digest(self.secret, f"{self.mode}:{purpose}:{token}".encode(), "sha256").hex()


class LoginInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: Annotated[SecretStr, Field(max_length=1024)] | None = None


class SessionInfo(BaseModel):
    mode: Literal["demo", "local"]
    csrf_token: str


def require_origin(request: Request, settings: Config) -> None:
    if request.headers.get("origin") not in settings.allowed_origins:
        raise ApiError(403, "INVALID_ORIGIN", "The request origin is not allowed.")


async def current_session(request: Request, db: Db) -> Session:
    token = request.cookies.get(COOKIE)
    auth: AuthService = request.app.state.auth
    if token and token.isascii() and len(token) == 43:
        current = await db.scalar(
            select(Session).where(
                Session.workspace_id == WORKSPACE_ID,
                Session.token_hash == auth.digest("session", token),
                Session.expires_at > TECHNICAL_CLOCK.now(),
                Session.revoked_at.is_(None),
            )
        )
        if current is not None:
            return current
    raise ApiError(401, "AUTH_REQUIRED", "Sign in to continue.")


CurrentSession = Annotated[Session, Depends(current_session)]


def session_info(request: Request, settings: Settings) -> SessionInfo:
    auth: AuthService = request.app.state.auth
    return SessionInfo(
        mode=settings.app_mode, csrf_token=auth.digest("csrf", request.cookies[COOKIE])
    )


async def require_csrf(
    request: Request,
    settings: Config,
    _: CurrentSession,
) -> None:
    require_origin(request, settings)
    value = request.headers.get("x-csrf-token", "")
    if not value.isascii() or not hmac.compare_digest(
        value, session_info(request, settings).csrf_token
    ):
        raise ApiError(403, "INVALID_CSRF", "The CSRF token is missing or invalid.")


@router.post(
    "/login",
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        429: {"model": ErrorEnvelope},
    },
    dependencies=[Depends(require_origin)],
)
async def login(
    body: LoginInput,
    request: Request,
    response: Response,
    settings: Config,
    db: Db,
) -> SessionInfo:
    auth: AuthService = request.app.state.auth
    if settings.app_mode == "local":
        auth.check_rate(request.client.host if request.client else "unknown")
        await auth.verify_password(body.password)
    token = token_urlsafe(32)
    now = TECHNICAL_CLOCK.now()
    previous = request.cookies.get(COOKIE)
    if previous and previous.isascii() and len(previous) == 43:
        await db.execute(
            update(Session)
            .where(
                Session.workspace_id == WORKSPACE_ID,
                Session.token_hash == auth.digest("session", previous),
                Session.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
    db.add(
        Session(
            workspace_id=WORKSPACE_ID,
            token_hash=auth.digest("session", token),
            expires_at=now + SESSION_TTL,
        )
    )
    await db.commit()
    response.set_cookie(
        COOKIE,
        token,
        max_age=int(SESSION_TTL.total_seconds()),
        httponly=True,
        samesite="strict",
        secure=settings.secure_cookie,
    )
    return SessionInfo(mode=settings.app_mode, csrf_token=auth.digest("csrf", token))


@router.get("/session", responses={401: {"model": ErrorEnvelope}})
async def session(request: Request, settings: Config, _: CurrentSession) -> SessionInfo:
    return session_info(request, settings)


@router.post(
    "/logout",
    status_code=204,
    responses={401: {"model": ErrorEnvelope}, 403: {"model": ErrorEnvelope}},
    dependencies=[Depends(require_csrf)],
)
async def logout(settings: Config, db: Db, current: CurrentSession) -> Response:
    current.revoked_at = TECHNICAL_CLOCK.now()
    await db.commit()
    response = Response(status_code=204)
    response.delete_cookie(COOKIE, httponly=True, samesite="strict", secure=settings.secure_cookie)
    return response
