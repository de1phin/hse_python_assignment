from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from app.config import Settings
from app.db.models import Base

path = (
    context.config.attributes.get("database_path") or Settings.from_env().database_path
)
path.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(URL.create("sqlite", database=str(path)))
with engine.connect() as connection:
    connection.exec_driver_sql("PRAGMA journal_mode=WAL")
    connection.commit()
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
