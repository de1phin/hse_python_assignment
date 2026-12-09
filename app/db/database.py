from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import event
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def migrate(path: Path) -> None:
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    config.attributes["database_path"] = path
    command.upgrade(config, "head")


def connect(path: Path) -> AsyncEngine:
    engine = create_async_engine(
        URL.create("sqlite+aiosqlite", database=str(path)),
        connect_args={"timeout": 5},
        hide_parameters=True,
    )

    @event.listens_for(engine.sync_engine, "connect")
    def enable_constraints(connection, _record):
        # Встроенный lower() в SQLite не меняет регистр кириллицы.
        connection.create_function("casefold", 1, str.casefold, deterministic=True)
        cursor = connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    return engine
