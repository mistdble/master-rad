from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from datetime import datetime, timezone
from uuid import uuid4
import pytest
from sqlalchemy import inspect, select, text

from arm_api.migrations import HEAD_REVISION, migration_config, require_current_schema, upgrade_database
from arm_api.settings import Settings
from arm_api.storage import audit, jobs, make_engine, metadata, requests


def test_empty_database_requires_explicit_migration(backend_database_url):
    engine = make_engine(backend_database_url)
    try:
        with pytest.raises(RuntimeError, match="schema missing"):
            require_current_schema(engine)
        with engine.connect() as connection:
            assert "arm_requests" not in inspect(connection).get_table_names()
    finally:
        engine.dispose()


def test_migration_upgrade_repeat_and_downgrade(backend_database_url):
    upgrade_database(backend_database_url)
    upgrade_database(backend_database_url)
    engine = make_engine(backend_database_url)
    try:
        require_current_schema(engine)
        with engine.begin() as connection:
            assert compare_metadata(MigrationContext.configure(connection), metadata) == []
            command.downgrade(migration_config(connection), "base")
        with engine.connect() as connection:
            assert "arm_requests" not in inspect(connection).get_table_names()
            assert "arm_audit" not in inspect(connection).get_table_names()
        upgrade_database(backend_database_url)
        require_current_schema(engine)
        with engine.begin() as connection:
            connection.execute(text("UPDATE alembic_version SET version_num='unknown_revision'"))
        with pytest.raises(RuntimeError, match="version mismatch"):
            require_current_schema(engine)
    finally:
        engine.dispose()


def test_settings_repr_omits_database_password():
    settings = Settings(database_url="postgresql+psycopg://user:secret-no-output@localhost/db")
    assert "secret-no-output" not in repr(settings)


def test_upgrade_preserves_approved_request_and_recovers_legacy_processing(backend_database_url):
    engine = make_engine(backend_database_url)
    try:
        ids = {}
        with engine.begin() as connection:
            command.upgrade(migration_config(connection), '0001_initial')
            timestamp = datetime.now(timezone.utc).isoformat()
            for status in ('approved', 'processing'):
                request_id = str(uuid4())
                ids[status] = request_id
                connection.execute(requests.insert().values(
                    id=request_id, tenant_id='migration-test', external_id=status, payload_hash='a'*64,
                    subject='', text='Synthetic migration check', status=status, version=3,
                    created_at=timestamp, updated_at=timestamp, draft='Existing draft',
                ))
        upgrade_database(backend_database_url)
        with engine.connect() as connection:
            approved = connection.execute(select(requests).where(requests.c.id == ids['approved'])).mappings().one()
            recovered = connection.execute(select(requests).where(requests.c.id == ids['processing'])).mappings().one()
            assert approved['status'] == 'approved' and approved['version'] == 3
            assert approved['draft'] == 'Existing draft'
            assert recovered['status'] == 'failed' and recovered['version'] == 4
            actions = connection.execute(select(audit).where(audit.c.request_id == ids['processing'])).mappings().all()
            assert [row['action'] for row in actions] == ['legacy_processing_recovered']
            assert connection.execute(select(jobs)).first() is None
    finally:
        engine.dispose()
