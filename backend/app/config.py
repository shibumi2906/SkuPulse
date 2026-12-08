import re
from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from apscheduler.triggers.cron import CronTrigger
from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.domain.clock import utc

PositiveInt = Annotated[int, Field(gt=0)]
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    app_mode: Literal["demo", "local"] = "demo"
    database_url: SecretStr
    app_base_url: str = "http://localhost:8080"
    app_timezone: str = "UTC"
    base_currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")
    demo_seed: int = 42
    demo_as_of: datetime = datetime.fromisoformat("2026-12-06T08:00:00+00:00")
    session_secret: SecretStr | None = None
    admin_password: SecretStr | None = None
    state_dir: Path = Path(".sku-state")
    jira_mode: Literal["disabled", "dry_run", "live"] = "dry_run"
    jira_base_url: str | None = None
    jira_email: str | None = None
    jira_api_token: SecretStr | None = None
    jira_project_key: str | None = None
    jira_issue_type: str = "Task"
    jira_webhook_secret: SecretStr | None = None
    jira_sync_interval_seconds: PositiveInt = 300
    jira_auto_close: bool = False
    jira_live_writes: bool = False
    jira_done_status_id: str | None = None
    jira_done_transition_id: str | None = None
    jira_open_status_id: str | None = None
    jira_progress_status_id: str | None = None
    jira_warning_priority_id: str | None = None
    jira_critical_priority_id: str | None = None
    llm_provider: Literal["mock", "openai", "gemini"] = "mock"
    llm_model: str | None = None
    openai_api_key: SecretStr | None = None
    gemini_api_key: SecretStr | None = None
    llm_timeout_seconds: PositiveInt = 20
    llm_max_calls_per_run: PositiveInt = 20
    llm_max_output_tokens: PositiveInt = 1500
    sync_cron: str = "0 8 * * *"
    data_stale_hours: PositiveInt = 36
    job_timeout_seconds: PositiveInt = 300
    max_import_bytes: PositiveInt = 10485760
    max_import_rows: PositiveInt = 100000
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    @field_validator("database_url")
    @classmethod
    def postgres_url(cls, value: SecretStr) -> SecretStr:
        try:
            url = make_url(value.get_secret_value())
            if url.drivername == "postgresql+asyncpg" and url.database:
                return value
        except (ArgumentError, ValueError):
            pass
        raise ValueError("DATABASE_URL must be a postgresql+asyncpg connection URL")

    @field_validator("demo_as_of")
    @classmethod
    def aware_timestamp(cls, value: datetime) -> datetime:
        return utc(value)

    @field_validator("app_timezone")
    @classmethod
    def iana_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("APP_TIMEZONE must be an IANA timezone") from exc
        return value

    @model_validator(mode="after")
    def validate_runtime(self) -> "Settings":
        url = urlsplit(self.app_base_url)
        if (
            url.scheme not in {"http", "https"}
            or not url.hostname
            or url.username is not None
            or url.path not in {"", "/"}
            or url.query
            or url.fragment
        ):
            raise ValueError("APP_BASE_URL must be an HTTP(S) origin")
        if self.app_mode == "demo" and url.hostname not in LOCAL_HOSTS:
            raise ValueError("Demo mode requires a loopback origin")
        if url.hostname not in LOCAL_HOSTS and url.scheme != "https":
            raise ValueError("External access requires an HTTPS origin")
        if self.app_mode == "local" and (
            not self.session_secret
            or len(self.session_secret.get_secret_value()) < 32
            or not self.admin_password
            or not self.admin_password.get_secret_value().strip()
            or len(self.admin_password.get_secret_value()) > 1024
        ):
            raise ValueError(
                "Local mode requires SESSION_SECRET (32+ characters) and ADMIN_PASSWORD"
            )
        if self.jira_mode == "live" and (
            not self.jira_base_url
            or urlsplit(self.jira_base_url).scheme != "https"
            or not self.jira_email
            or not self.jira_api_token
            or not self.jira_project_key
        ):
            raise ValueError("Live Jira requires an HTTPS URL, credentials and a project key")
        if self.jira_mode == "live":
            jira = urlsplit(self.jira_base_url)
            if (
                not jira.hostname
                or not jira.hostname.endswith(".atlassian.net")
                or jira.username is not None
                or jira.port not in {None, 443}
                or jira.path not in {"", "/"}
                or jira.query
                or jira.fragment
                or not re.fullmatch(r"[A-Z][A-Z0-9]{1,29}", self.jira_project_key)
            ):
                raise ValueError("Use a Jira Cloud HTTPS origin and an uppercase project key")
            if self.jira_live_writes and not all(
                (
                    self.jira_warning_priority_id,
                    self.jira_critical_priority_id,
                    self.jira_done_status_id,
                )
            ):
                raise ValueError("Live Jira writes require priority and Done status IDs")
            if self.jira_auto_close and not self.jira_done_transition_id:
                raise ValueError("Live Jira auto-close requires a Done transition ID")
        keys = {"openai": self.openai_api_key, "gemini": self.gemini_api_key}
        if self.llm_provider != "mock" and (not self.llm_model or not keys[self.llm_provider]):
            raise ValueError("The selected LLM provider requires a model and API key")
        CronTrigger.from_crontab(self.sync_cron, timezone=self.app_timezone)
        _ = url.port
        return self

    @property
    def secure_cookie(self) -> bool:
        return urlsplit(self.app_base_url).scheme == "https"

    @property
    def allowed_origins(self) -> set[str]:
        url = urlsplit(self.app_base_url)
        port = url.port
        suffix = f":{port}" if port and port != (443 if self.secure_cookie else 80) else ""
        hosts = LOCAL_HOSTS if self.app_mode == "demo" else {url.hostname}
        return {f"{url.scheme}://{f'[{host}]' if ':' in host else host}{suffix}" for host in hosts}


def load_settings() -> Settings:
    try:
        return Settings()
    except ValidationError as exc:
        errors = exc.errors(include_input=False, include_context=False)
        jira_message = next(
            (
                error["msg"].removeprefix("Value error, ")
                for error in errors
                if error["msg"].startswith(
                    ("Value error, Live Jira", "Value error, Use a Jira Cloud")
                )
            ),
            None,
        )
        if jira_message:
            raise SystemExit(f"{jira_message}. Check the Jira settings in .env.example.") from None
        fields = sorted(
            {str(error["loc"][0]).upper() if error["loc"] else "CONFIGURATION" for error in errors}
        )
        raise SystemExit(
            f"Invalid settings ({', '.join(fields)}). Check .env.example and README.md."
        ) from None
