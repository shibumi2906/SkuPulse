import asyncio
import os
from uuid import uuid4

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.config import Settings
from app.db import database, migration_config
from app.workspaces import seed_workspace


@pytest.fixture
def test_url(monkeypatch):
    source = make_url(os.environ["TEST_DATABASE_URL"])
    if not source.database or not source.database.endswith("_test"):
        pytest.fail("TEST_DATABASE_URL must designate a separate database ending in _test")
    name = "stage1_" + uuid4().hex
    admin = Settings(
        _env_file=None, app_mode="demo", database_url=source.render_as_string(hide_password=False)
    )

    async def ddl(statement):
        engine, _ = database(admin)
        try:
            async with engine.connect() as connection:
                connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
                version = await connection.scalar(text("SHOW server_version_num"))
                assert int(version) // 10000 == 16
                await connection.execute(text(statement))
        finally:
            await engine.dispose()

    asyncio.run(ddl(f"CREATE DATABASE {name}"))
    url = source.set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    try:
        yield url
    finally:
        asyncio.run(ddl(f"DROP DATABASE {name}"))


@pytest.fixture
def demo_settings(test_url, tmp_path):
    settings = Settings(
        _env_file=None,
        database_url=test_url,
        app_mode="demo",
        app_base_url="http://localhost:8080",
        state_dir=tmp_path,
    )
    return settings


@pytest.fixture
def migrated(demo_settings):
    command.upgrade(migration_config(), "head")
    asyncio.run(seed_workspace(demo_settings))
    return demo_settings
