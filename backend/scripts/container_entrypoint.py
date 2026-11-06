"""Translate mounted secrets into process settings; never print them."""
import os
from pathlib import Path
import sys
from sqlalchemy.engine import URL


def read_secret(name):
    path=os.environ.get(name)
    return Path(path).read_text(encoding='utf-8').strip() if path else ''


def configure_environment():
    password=read_secret('ARM_DB_PASSWORD_FILE')
    if not password:
        raise SystemExit('Database password secret is required')
    os.environ['ARM_DATABASE_URL']=URL.create('postgresql+psycopg',username=os.environ['ARM_DB_USER'],password=password,
        host=os.environ['ARM_DB_HOST'],port=int(os.environ.get('ARM_DB_PORT','5432')),
        database=os.environ['ARM_DB_NAME']).render_as_string(hide_password=False)
    bootstrap=read_secret('ARM_BOOTSTRAP_CREDENTIALS_FILE')
    if bootstrap:
        os.environ['ARM_CREDENTIALS_JSON']=bootstrap
    key=read_secret('OPENAI_API_KEY_FILE')
    if key:
        os.environ['OPENAI_API_KEY']=key
    if os.environ.get('ARM_PROCESSOR')=='openai' and not key:
        raise SystemExit('Explicit AI mode requires the OpenAI secret')


def main():
    configure_environment()
    if len(sys.argv)<2:
        raise SystemExit('Container command is required')
    os.execvp(sys.argv[1],sys.argv[1:])


if __name__=='__main__':
    main()
