"""Explicit schema migrations; startup never silently changes a database."""
from pathlib import Path
import os

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, text
from sqlalchemy.exc import SQLAlchemyError

from .storage import make_engine,metadata

HEAD_REVISION = "0004_commercial"


def migration_config(connection):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.attributes["connection"] = connection
    return config


def upgrade_database(url):
    engine = make_engine(url)
    try:
        with engine.begin() as connection:
            command.upgrade(migration_config(connection), "head")
    finally:
        engine.dispose()


def require_current_schema(engine):
    try:
        with engine.connect() as connection:
            tables = set(inspect(connection).get_table_names())
            if not (set(metadata.tables)|{'alembic_version'}).issubset(tables):
                raise RuntimeError("Database schema missing; run python -m arm_api.migrations first")
            revisions = connection.execute(text("SELECT version_num FROM alembic_version")).scalars().all()
            if revisions != [HEAD_REVISION]:
                raise RuntimeError("Database schema version mismatch; run migrations before starting")
    except SQLAlchemyError:
        raise RuntimeError("Database connection or schema check failed; connection details omitted") from None


if __name__ == "__main__":
    database_url = os.environ.get("ARM_DATABASE_URL")
    if not database_url:
        raise SystemExit("Set ARM_DATABASE_URL before running migrations")
    upgrade_database(database_url)
    print(f"Database schema is at {HEAD_REVISION}")
