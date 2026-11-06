"""PostgreSQL tests only touch a random schema created by this fixture."""
import os
from hashlib import sha256
from uuid import uuid4

import pytest
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema
from arm_api.storage import make_engine
from arm_api.migrations import upgrade_database
from arm_api.settings import Principal, Settings
from arm_api.identity import bootstrap


def pytest_addoption(parser):
    parser.addoption("--database", choices=("sqlite", "postgres"), default="sqlite")


def pytest_configure(config):
    if config.getoption("--database") == "postgres":
        url = os.environ.get("ARM_TEST_DATABASE_URL")
        if not url or make_url(url).get_backend_name() != "postgresql":
            raise pytest.UsageError("PostgreSQL tests require an explicit ARM_TEST_DATABASE_URL")


@pytest.fixture
def backend_database_url(tmp_path, request):
    if request.config.getoption("--database") == "sqlite":
        yield f"sqlite:///{tmp_path / 'test.db'}"
        return
    base = make_url(os.environ["ARM_TEST_DATABASE_URL"])
    schema = "arm_test_" + uuid4().hex
    engine = make_engine(base)
    try:
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        # No public fallback: fixtures cannot migrate or write application tables in public.
        scoped = base.update_query_dict({"options": f"-csearch_path={schema}"})
        # URL.__repr__ masks passwords if pytest displays a fixture after a failure.
        yield scoped
    finally:
        # The name is generated above, never accepted from the environment or user input.
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()


@pytest.fixture
def settings(backend_database_url):
    upgrade_database(backend_database_url)
    settings=Settings(database_url=backend_database_url, job_max_attempts=1, credentials={
        sha256(('a' * 40).encode()).hexdigest(): Principal('firm-a', 'operator-a'),
        sha256(('b' * 40).encode()).hexdigest(): Principal('firm-b', 'operator-b'),
    })
    engine=make_engine(backend_database_url)
    with engine.begin() as connection:
        bootstrap(connection,settings.credentials)
    engine.dispose()
    return settings
