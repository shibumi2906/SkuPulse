import os

from sqlalchemy import text
from sqlalchemy.engine import make_url

from app.db import database

RUNTIME_ROLE = "skupulse_runtime"


async def provision_runtime(owner, runtime):
    owner_url = make_url(owner.database_url.get_secret_value())
    runtime_url = make_url(runtime.database_url.get_secret_value())
    if (
        runtime_url.username != RUNTIME_ROLE
        or not runtime_url.password
        or owner_url.username == RUNTIME_ROLE
        or (owner_url.host, owner_url.port, owner_url.database)
        != (runtime_url.host, runtime_url.port, runtime_url.database)
    ):
        raise RuntimeError("Runtime provisioning requires separate roles on the same database.")
    engine, _ = database(owner)
    try:
        async with engine.begin() as connection:
            exists = await connection.scalar(
                text("SELECT 1 FROM pg_catalog.pg_roles WHERE rolname = 'skupulse_runtime'")
            )
            verb = "ALTER" if exists else "CREATE"
            statement = await connection.scalar(
                text(
                    f"SELECT format('{verb} ROLE skupulse_runtime LOGIN NOSUPERUSER "
                    "NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L', "
                    "CAST(:secret AS text))"
                ),
                {"secret": runtime_url.password},
            )
            await connection.execute(text(statement))
            await connection.execute(text("GRANT USAGE ON SCHEMA public TO skupulse_runtime"))
            await connection.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public "
                    "TO skupulse_runtime"
                )
            )
            await connection.execute(
                text("REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM skupulse_runtime")
            )
    except Exception:
        raise RuntimeError("Could not provision the restricted PostgreSQL runtime role.") from None
    finally:
        await engine.dispose()


def migration_settings(settings):
    url = os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        return settings
    return settings.model_copy(update={"database_url": type(settings.database_url)(url)})
