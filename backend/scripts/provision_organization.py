"""Privileged local onboarding; HTTP tenant admins cannot create other firms."""
import argparse
import json
from pathlib import Path
import re
import secrets
from uuid import uuid4
from dotenv import load_dotenv
from sqlalchemy import select
from reqproc.config import load_domain_config
from arm_api.identity import digest,event,now,passwords
from arm_api.migrations import require_current_schema
from arm_api.profiles import ProfileUpdate,TEMPLATE,update_profile
from arm_api.settings import Principal,Settings
from arm_api.storage import api_keys,make_engine,organizations,users


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tenant',required=True)
    parser.add_argument('--name',required=True)
    parser.add_argument('--username',required=True)
    parser.add_argument('--env-file',default='.env')
    args=parser.parse_args()
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',args.tenant) or not re.fullmatch(r'[a-z0-9][a-z0-9_.@+-]{2,99}',args.username):
        parser.error('Invalid organization identifier or username')
    if not 1<=len(args.name.strip())<=200:
        parser.error('Organization name must contain 1-200 characters')
    load_dotenv(args.env_file,override=True)
    engine=make_engine(Settings.from_env().database_url)
    target=Path(__file__).resolve().parents[1]/'.local-postgres'/('onboarding-'+args.tenant+'.json')
    password,token=secrets.token_urlsafe(24),secrets.token_urlsafe(40)
    user_id=str(uuid4())
    try:
        require_current_schema(engine)
        with engine.begin() as connection:
            if connection.execute(select(organizations.c.id).where(organizations.c.id==args.tenant)).first():
                raise SystemExit('Organization already exists; no credentials were changed')
            connection.execute(organizations.insert().values(id=args.tenant,name=args.name.strip(),active=True,created_at=now()))
            connection.execute(users.insert().values(tenant_id=args.tenant,id=user_id,username=args.username,
                password_hash=passwords.hash(password),role='admin',active=True,created_at=now()))
            connection.execute(api_keys.insert().values(id=str(uuid4()),token_hash=digest(token),tenant_id=args.tenant,
                user_id=user_id,active=True,label='initial-onboarding',created_at=now()))
            event(connection,args.tenant,'local-operator','organization_created',user_id)
            target.parent.mkdir(exist_ok=True)
            target.write_text(json.dumps({'tenant_id':args.tenant,'username':args.username,'password':password,'api_key':token},indent=2),encoding='utf-8')
        update_profile(engine,Principal(args.tenant,user_id,'admin'),ProfileUpdate(expected_version=0,
            document=load_domain_config(TEMPLATE).model_dump(mode='json')))
    finally:
        engine.dispose()
    print('Organization created; initial credentials saved to ignored local onboarding file. No credentials printed.')


if __name__=='__main__':
    main()
