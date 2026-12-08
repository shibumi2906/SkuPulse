from secrets import token_urlsafe

import pytest
from pydantic import ValidationError

from app.api import auth
from app.api.errors import ApiError
from app.config import Settings, load_settings

DATABASE_URL = "postgresql+asyncpg://localhost/skupulse_test"


@pytest.mark.parametrize("origin", ["http://example.com", "https://example.com", "ftp://localhost"])
def test_demo_requires_local_http_origin(origin):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, app_mode="demo", database_url=DATABASE_URL, app_base_url=origin)


def test_startup_reports_field_without_secret(monkeypatch):
    canary = token_urlsafe(24)
    monkeypatch.setenv("DATABASE_URL", canary)
    with pytest.raises(SystemExit, match="DATABASE_URL") as error:
        load_settings()
    assert canary not in str(error.value)


def test_local_requires_password_and_secret():
    with pytest.raises(ValidationError, match="Local mode requires"):
        Settings(
            _env_file=None,
            database_url=DATABASE_URL,
            app_mode="local",
            admin_password=None,
            session_secret=None,
        )


def test_demo_secret_persists_across_service_start(tmp_path):
    settings = Settings(
        _env_file=None, app_mode="demo", database_url=DATABASE_URL, state_dir=tmp_path
    )
    service = auth.AuthService(settings)
    assert service.secret == auth.AuthService(settings).secret
    assert service.digest("session", "same") != service.digest("csrf", "same")


def test_five_attempts_per_minute_per_ip(monkeypatch, tmp_path):
    now = 5
    monkeypatch.setattr(auth, "monotonic", lambda: now)
    settings = Settings(
        _env_file=None, app_mode="demo", database_url=DATABASE_URL, state_dir=tmp_path
    )
    service = auth.AuthService(settings)
    for _ in range(5):
        service.check_rate("127.0.0.1")
    with pytest.raises(ApiError) as error:
        service.check_rate("127.0.0.1")
    assert error.value.status == 429
    assert error.value.headers == {"Retry-After": "60"}
    service.check_rate("127.0.0.2")
    now += 61
    service.check_rate("127.0.0.1")
