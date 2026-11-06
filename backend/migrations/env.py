import os

from alembic import context
from arm_api.storage import make_engine, metadata


def run(connection):
    context.configure(connection=connection, target_metadata=metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


connection = context.config.attributes.get("connection")
if connection is not None:
    run(connection)
else:
    url = os.environ.get("ARM_DATABASE_URL")
    if not url:
        raise RuntimeError("Set ARM_DATABASE_URL; credentials are not stored in alembic.ini")
    engine = make_engine(url)
    try:
        with engine.begin() as connection:
            run(connection)
    finally:
        engine.dispose()
