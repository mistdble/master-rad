import os
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from arm_api.storage import make_engine


def main():
    if not os.environ.get('ARM_DATABASE_URL'):
        # docker compose exec does not inherit environment changes made by PID 1.
        from scripts.container_entrypoint import configure_environment
        configure_environment()
    engine=make_engine(os.environ['ARM_DATABASE_URL'])
    try:
        with engine.connect() as connection:
            role=connection.execute(text('SELECT rolname,rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user')).one()
            assert role.rolname=='arm_runtime' and not any((role.rolsuper,role.rolcreatedb,role.rolcreaterole))
        blocked=False
        with engine.connect() as connection:
            transaction=connection.begin()
            try:
                connection.execute(text('CREATE TABLE public.arm_forbidden_ddl_probe (id integer)'))
            except DBAPIError as error:
                blocked=getattr(error.orig,'sqlstate',None)=='42501'
            finally:
                transaction.rollback()
        assert blocked,'Runtime schema creation was not denied'
    finally:
        engine.dispose()
    print('Runtime permission probe passed: no superuser/role creation/database creation/schema DDL.')


if __name__=='__main__':
    main()
