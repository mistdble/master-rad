import os
from sqlalchemy import text
from arm_api.migrations import upgrade_database
from arm_api.storage import make_engine


def main():
    url=os.environ['ARM_DATABASE_URL']
    upgrade_database(url)
    engine=make_engine(url)
    try:
        with engine.begin() as connection:
            for statement in (
                'GRANT USAGE ON SCHEMA public TO arm_runtime',
                'GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO arm_runtime',
                'GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO arm_runtime',
                'REVOKE INSERT, UPDATE, DELETE ON alembic_version FROM arm_runtime',
            ):
                connection.execute(text(statement))
    finally:
        engine.dispose()
    print('Migrations applied; runtime role has data access without schema ownership.')


if __name__=='__main__':
    main()
