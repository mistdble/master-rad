"""Explicit local import; generated login secrets never go to stdout."""
import argparse
import json
from pathlib import Path
import secrets

from dotenv import load_dotenv
from sqlalchemy import select
from arm_api.identity import bootstrap,event,passwords
from arm_api.migrations import require_current_schema
from arm_api.settings import Settings
from arm_api.storage import make_engine,users
from arm_api.profiles import ProfileUpdate,TEMPLATE,profile_for,update_profile
from reqproc.config import load_domain_config


def initialize(settings,target):
    engine=make_engine(settings.database_url)
    logins=[]
    try:
        require_current_schema(engine)
        with engine.begin() as connection:
            bootstrap(connection,settings.credentials)
            for principal in settings.credentials.values():
                row=connection.execute(select(users).where(users.c.tenant_id==principal.tenant_id,
                    users.c.id==principal.actor_id)).mappings().one()
                if row['password_hash'] or not row['active'] or row['role']!='admin':
                    continue
                password=secrets.token_urlsafe(24)
                connection.execute(users.update().where(users.c.tenant_id==principal.tenant_id,
                    users.c.id==principal.actor_id).values(password_hash=passwords.hash(password)))
                event(connection,principal.tenant_id,'bootstrap','initial_password',principal.actor_id)
                logins.append({'tenant_id':principal.tenant_id,'username':row['username'],'password':password})
        if logins:
            target.parent.mkdir(exist_ok=True)
            existing=json.loads(target.read_text(encoding='utf-8')) if target.exists() else []
            target.write_text(json.dumps(existing+logins,ensure_ascii=False,indent=2),encoding='utf-8')
        for principal in settings.credentials.values():
            with engine.connect() as connection:
                existing=profile_for(connection,principal.tenant_id)
            if existing is None:
                update_profile(engine,principal,ProfileUpdate(expected_version=0,
                    document=load_domain_config(TEMPLATE).model_dump(mode='json')))
    finally:
        engine.dispose()
    return len(logins)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--env-file',default='.env')
    args=parser.parse_args()
    load_dotenv(args.env_file,override=True)
    target=Path(__file__).resolve().parents[1]/'.local-postgres/admin-logins.json'
    count=initialize(Settings.from_env(),target)
    print(f'Identity bootstrap complete; {count} initial logins saved locally. Existing credentials were not reset.')


if __name__=='__main__':
    main()
