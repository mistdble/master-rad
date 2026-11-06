"""Dump project public schema, restore to a new disposable database and compare every row."""
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from uuid import uuid4

from dotenv import dotenv_values,load_dotenv
import psycopg
from psycopg import sql
from sqlalchemy import inspect,text
from sqlalchemy.engine import make_url

from arm_api.settings import Settings
from arm_api.storage import make_engine
from scripts.local_postgres import ADMIN,ADMIN_ENV,APP_USER,BACKEND,BIN,DATABASE,LOCAL,PORT,validate_state


def fingerprint(url):
    engine=make_engine(url)
    try:
        with engine.connect() as connection:
            tables=inspect(connection).get_table_names(schema='public')
            result={}
            for name in sorted(tables):
                quoted=connection.dialect.identifier_preparer.quote(name)
                rows=[dict(row) for row in connection.execute(text('SELECT * FROM public.'+quoted)).mappings()]
                canonical=sorted(json.dumps(row,sort_keys=True,ensure_ascii=False,default=str) for row in rows)
                result[name]={'rows':len(rows),'sha256':sha256('\n'.join(canonical).encode()).hexdigest()}
            return result
    finally:
        engine.dispose()


def run(name,args,env):
    result=subprocess.run([str(BIN/(name+'.exe')),*args],env=env,capture_output=True,timeout=45,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if result.returncode:
        (LOCAL/'backup-restore-error.log').write_bytes(result.stderr)
        raise RuntimeError(f'{name} failed; database output intentionally omitted')


def main():
    validate_state()
    load_dotenv(BACKEND/'.env',override=True)
    url=make_url(Settings.from_env().database_url)
    if (url.host,url.port,url.database,url.username)!=('127.0.0.1',PORT,DATABASE,APP_USER):
        raise RuntimeError('Backup verification is restricted to the project instance')
    target='arm_restore_'+uuid4().hex
    if not re.fullmatch(r'arm_restore_[a-f0-9]{32}',target):
        raise RuntimeError('Invalid generated restore database name')
    folder=LOCAL/'backups'
    folder.mkdir(exist_ok=True)
    dump=folder/(datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'-'+uuid4().hex[:8]+'.dump')
    before=fingerprint(url)
    env={**os.environ,'PGPASSWORD':url.password or ''}
    common=['-h','127.0.0.1','-p',str(PORT),'-U',APP_USER,'--no-password']
    run('pg_dump',[*common,'--format=custom','--schema=public','--no-owner','--no-acl','-d',DATABASE,'-f',str(dump)],env)
    private=dotenv_values(ADMIN_ENV)
    created=False
    restored=None
    with psycopg.connect(host='127.0.0.1',port=PORT,user=ADMIN,password=private['ARM_LOCAL_PG_ADMIN_PASSWORD'],
                         dbname='postgres',autocommit=True,connect_timeout=5) as admin:
        try:
            admin.execute(sql.SQL('CREATE DATABASE {} OWNER {}').format(sql.Identifier(target),sql.Identifier(APP_USER)))
            created=True
            # Only this freshly created disposable database is cleaned, never the source.
            run('pg_restore',[*common,'--clean','--if-exists','--exit-on-error','--no-owner','--no-acl','-d',target,str(dump)],env)
            restored=fingerprint(url.set(database=target))
            assert before==restored,'Restored rows do not match source snapshot'
        finally:
            if created:
                admin.execute(sql.SQL('DROP DATABASE {}').format(sql.Identifier(target)))
    evidence={'date':'2026-11-06','dump_file':str(dump.relative_to(BACKEND)),
              'dump_sha256':sha256(dump.read_bytes()).hexdigest(),'dump_bytes':dump.stat().st_size,
              'restored_to_separate_database':True,'temporary_database_removed':True,
              'all_table_fingerprints_match':True,'tables':restored,'source_database_unchanged':before==fingerprint(url)}
    target_file=BACKEND.parents[2]/'reports/faza-3/backup-restore-verification.json'
    target_file.write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    print(f'Backup restored and verified: {len(restored)} tables, all row fingerprints match. Temporary database removed.')


if __name__=='__main__':
    main()
