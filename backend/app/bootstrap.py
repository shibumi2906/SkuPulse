import asyncio
import os

from alembic import command

from app.config import load_settings
from app.data_cli import seed
from app.database_privileges import migration_settings, provision_runtime
from app.db import migration_config
from app.workspaces import seed_workspace


async def initialize(settings):
    await seed_workspace(settings)
    if settings.app_mode == "demo":
        await seed(settings)


def main():
    settings = load_settings()
    command.upgrade(migration_config(), "head")
    if os.environ.get("PROVISION_DB_RUNTIME") == "true":
        asyncio.run(provision_runtime(migration_settings(settings), settings))
    asyncio.run(initialize(settings))


if __name__ == "__main__":
    main()
