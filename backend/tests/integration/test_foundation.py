import asyncio
from datetime import timedelta
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.api.auth import COOKIE, TECHNICAL_CLOCK
from app.config import Settings
from app.db import database, migration_config
from app.main import create_app
from app.models.foundation import Session, Workspace
from app.workspaces import WORKSPACE_ID, seed_workspace

PREFIX = "/api/v1"
ORIGIN = "http://localhost:8080"


def test_fresh_upgrade_repeat_and_persistent_demo_clock(demo_settings):
    with TestClient(create_app(demo_settings), base_url=ORIGIN) as client:
        assert client.get(f"{PREFIX}/health/live").status_code == 200
        assert client.get(f"{PREFIX}/health/ready").status_code == 503

    command.upgrade(migration_config(), "head")
    asyncio.run(seed_workspace(demo_settings))
    command.check(migration_config())
    updated_as_of = demo_settings.demo_as_of + timedelta(hours=37)

    async def advance():
        engine, sessions = database(demo_settings)
        try:
            async with sessions.begin() as db:
                workspace = await db.get(Workspace, WORKSPACE_ID)
                workspace.demo_as_of = updated_as_of
        finally:
            await engine.dispose()

    with TestClient(create_app(demo_settings), base_url=ORIGIN) as client:
        assert client.get(f"{PREFIX}/health/ready").status_code == 200
        assert client.post(f"{PREFIX}/auth/login", json={}, headers={"Origin": ORIGIN}).is_success
        saved_cookie = client.cookies.get(COOKIE)

    asyncio.run(advance())
    command.upgrade(migration_config(), "head")
    asyncio.run(seed_workspace(demo_settings))
    with TestClient(create_app(demo_settings), base_url=ORIGIN) as client:
        client.cookies.set(COOKIE, saved_cookie)
        response = client.get(f"{PREFIX}/settings")
        assert response.is_success
        assert response.json()["as_of"] == updated_as_of.isoformat().replace("+00:00", "Z")

    async def count():
        engine, sessions = database(demo_settings)
        try:
            async with sessions() as db:
                return await db.scalar(select(func.count()).select_from(Workspace))
        finally:
            await engine.dispose()

    assert asyncio.run(count()) == 1


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_local_cookie_auth_csrf_scope_and_revocation(migrated, scheme):
    base_url = f"{scheme}://localhost:8080"
    origin = {"Origin": base_url}
    password = token_urlsafe()
    settings = Settings(
        _env_file=None,
        database_url=migrated.database_url,
        app_mode="local",
        app_base_url=base_url,
        admin_password=password,
        session_secret=token_urlsafe(48),
    )
    with TestClient(create_app(settings), base_url=base_url) as client:
        response = client.get(f"{PREFIX}/settings", headers={"X-Request-ID": "test-request"})
        assert response.status_code == 401
        assert response.json()["request_id"] == response.headers["X-Request-ID"] == "test-request"
        assert client.post(f"{PREFIX}/auth/login", json={"password": password}).status_code == 403
        invalid = client.post(f"{PREFIX}/auth/login", json={"password": "wrong"}, headers=origin)
        assert invalid.status_code == 401
        bad_body = client.post(
            f"{PREFIX}/auth/login",
            json={"password": [password]},
            headers=origin,
        )
        assert bad_body.status_code == 422
        assert password not in bad_body.text
        login = client.post(
            f"{PREFIX}/auth/login",
            json={"password": password},
            headers={**origin, "X-Forwarded-Proto": "http" if scheme == "https" else "https"},
        )
        assert login.status_code == 200
        cookie_header = login.headers["set-cookie"].lower()
        assert all(
            part in cookie_header for part in ("httponly", "samesite=strict", "max-age=28800")
        )
        assert ("; secure" in cookie_header) == (scheme == "https")
        assert client.get(f"{PREFIX}/auth/session").json() == login.json()
        response = client.get(f"{PREFIX}/settings", headers={"X-Workspace-ID": str(uuid4())})
        assert set(response.json()) == {"as_of", "timezone", "base_currency", "jira_auto_close"}
        assert response.json()["jira_auto_close"] is False
        assert client.post(f"{PREFIX}/auth/logout", headers=origin).status_code == 403
        csrf = {"X-CSRF-Token": login.json()["csrf_token"]}
        assert client.post(f"{PREFIX}/auth/logout", headers=csrf).status_code == 403
        assert client.post(f"{PREFIX}/auth/logout", headers={**origin, **csrf}).status_code == 204
        client.cookies.set(COOKIE, login.cookies[COOKIE])
        assert client.get(f"{PREFIX}/auth/session").status_code == 401


def test_session_workspace_scope_and_technical_expiry(migrated):
    app = create_app(migrated)
    headers = {"Origin": ORIGIN}
    with TestClient(app, base_url=ORIGIN) as client:
        assert client.post(f"{PREFIX}/auth/login", json={}, headers=headers).status_code == 200
        original = client.cookies.get(COOKIE)
        second_id = uuid4()
        other_token = token_urlsafe(32)

        async def add_other_workspace_and_expire_original():
            engine, sessions = database(migrated)
            try:
                async with sessions.begin() as db:
                    db.add(
                        Workspace(id=second_id, name="Other", base_currency="EUR", timezone="UTC")
                    )
                    await db.flush()
                    now = TECHNICAL_CLOCK.now()
                    db.add(
                        Session(
                            workspace_id=second_id,
                            token_hash=app.state.auth.digest("session", other_token),
                            expires_at=now + timedelta(hours=8),
                        )
                    )
                    await db.execute(
                        update(Session)
                        .where(
                            Session.workspace_id == WORKSPACE_ID,
                            Session.token_hash == app.state.auth.digest("session", original),
                        )
                        .values(expires_at=now - timedelta(seconds=1))
                    )
            finally:
                await engine.dispose()

        asyncio.run(add_other_workspace_and_expire_original())
        assert client.get(f"{PREFIX}/auth/session").status_code == 401
        client.cookies.clear()
        client.cookies.set(COOKIE, other_token)
        response = client.get(
            f"{PREFIX}/settings?workspace_id={second_id}",
            headers={"X-Workspace-ID": str(second_id)},
        )
        assert response.status_code == 401
