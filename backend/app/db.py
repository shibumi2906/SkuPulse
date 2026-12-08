from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.config import Settings

BACKEND_DIR = Path(__file__).resolve().parents[1]


def migration_config() -> Config:
    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return config


def migration_heads() -> set[str]:
    return set(ScriptDirectory.from_config(migration_config()).get_heads())


def database(settings: Settings):
    engine = create_async_engine(
        settings.database_url.get_secret_value(),
        pool_pre_ping=True,
        connect_args={"server_settings": {"timezone": "UTC"}, "timeout": 5},
    )
    return engine, async_sessionmaker(engine, expire_on_commit=False)
