import os
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from arm_api.storage import make_engine


def main():
    engine=make_engine(os.environ['ARM_DATABASE_URL'])
    try:
        with engine.connect() as connection:
            role=connection.execute(text('SELECT rolname,rolsuper,rolcreatedb,rolcreaterole FROM pg_roles WHERE rolname=current_user')).one()
            assert role.rolname=='arm_runtime' and not any((role.rolsuper,role.rolcreatedb,role.rolcreaterole))
        blocked=False
        try:
            with engine.begin() as connection:
                connection.execute(text('CREATE TABLE public.arm_forbidden_ddl_probe (id integer)'))
        except DBAPIError as error:
            blocked=getattr(error.orig,'sqlstate',None)=='42501'
        assert blocked,'Runtime schema creation was not denied'
    finally:
        engine.dispose()
    print('Runtime permission probe passed: no superuser/role creation/database creation/schema DDL.')


if __name__=='__main__':
    main()
