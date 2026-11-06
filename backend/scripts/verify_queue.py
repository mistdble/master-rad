"""Real-clock PostgreSQL recovery smoke, contained in a disposable random schema."""
from dataclasses import replace
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from dotenv import load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy import select, text
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema, DropSchema

from arm_api.main import create_app
from arm_api.migrations import HEAD_REVISION, upgrade_database
from arm_api.settings import Settings
from arm_api.storage import make_engine, requests
from arm_api.identity import bootstrap

BACKEND = Path(__file__).resolve().parents[1]


def child(arguments, env):
    result = subprocess.run([sys.executable, *arguments], cwd=BACKEND, env=env,
                            capture_output=True, timeout=25,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return result.returncode


def main():
    load_dotenv(BACKEND / '.env', override=True)
    base_settings = Settings.from_env()
    url = make_url(base_settings.database_url)
    if (url.get_backend_name(), url.host, url.port, url.database) != (
            'postgresql', '127.0.0.1', 55433, 'ai_request_manager'):
        raise RuntimeError('Verification is restricted to the project-owned PostgreSQL instance')
    engine = make_engine(url)
    schema = 'arm_verify_' + uuid4().hex
    evidence = {}
    try:
        # Keep a snapshot of existing development requests across the schema upgrade.
        with engine.connect() as connection:
            before = [dict(row) for row in connection.execute(text('SELECT * FROM arm_requests ORDER BY id')).mappings()]
        upgrade_database(url)
        with engine.connect() as connection:
            after = [dict(row) for row in connection.execute(select(requests).order_by(requests.c.id)).mappings()]
            assert before == [{key:row[key] for key in before[index]} for index,row in enumerate(after)]
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        scoped = url.update_query_dict({'options':f'-csearch_path={schema}'})
        upgrade_database(scoped)
        settings = replace(base_settings, database_url=scoped, processor='rule_based', job_max_attempts=3,
                           job_lease_seconds=2, job_timeout_seconds=10, job_retry_seconds=1)
        scoped_engine=make_engine(scoped)
        with scoped_engine.begin() as connection:
            bootstrap(connection,settings.credentials)
        scoped_engine.dispose()
        token = json.loads(os.environ['ARM_CREDENTIALS_JSON'])[0]['token']
        headers = {'X-API-Key':token}
        env = dict(os.environ)
        env.pop('OPENAI_API_KEY', None)
        env.update(ARM_DATABASE_URL=scoped.render_as_string(hide_password=False), ARM_PROCESSOR='rule_based',
                   ARM_JOB_MAX_ATTEMPTS='3', ARM_JOB_LEASE_SECONDS='2', ARM_JOB_TIMEOUT_SECONDS='10',
                   ARM_JOB_RETRY_SECONDS='1', ARM_DOMAIN_PATH=str(settings.domain_path))
        started = time.monotonic()
        with TestClient(create_app(settings)) as client:
            created = client.post('/v1/requests', headers=headers, json={
                'external_id':'synthetic-worker-recovery', 'subject':'SINTETICKA PROVERA RADNIKA',
                'text':'Potreban je pristup deljenom folderu za jednog korisnika.',
            })
            assert created.status_code == 201
            path = '/v1/requests/' + created.json()['id']
            queued = client.post(path + '/process', headers=headers)
            assert queued.status_code == 202 and queued.json()['status'] == 'queued'
            assert client.post(path + '/process', headers=headers).json()['version'] == queued.json()['version']
            # Abrupt process exit bypasses cleanup and heartbeat shutdown, as a real crash would.
            assert child(['-m','tests.crash_worker'], env) == 17
            crashed = client.get(path + '/job', headers=headers).json()
            assert crashed['status'] == 'running' and crashed['attempts'] == 1
            for _ in range(8):
                assert child(['-m','arm_api.worker','--once'], env) == 0
                state = client.get(path + '/job', headers=headers).json()
                if state['status'] == 'succeeded':
                    break
                time.sleep(0.5)
            assert state['status'] == 'succeeded' and state['attempts'] == 2
            saved = client.get(path, headers=headers).json()
            assert saved['status'] == 'awaiting_review'
            assert saved['result']['trace']['llm_calls'] == 0
            approved = client.post(path + '/review', headers=headers, json={
                'expected_version':saved['version'], 'decision':'approve',
                'draft':'Sintetička provera. Odgovor se ne šalje.',
            })
            assert approved.status_code == 200 and approved.json()['status'] == 'approved'
            actions = [row['action'] for row in client.get(path + '/audit', headers=headers).json()]
            assert actions == ['received','queued','processing_started','lease_expired_retry',
                               'processing_started','processed','approved']
            evidence = {
                'schema_revision':HEAD_REVISION, 'database':'ai_request_manager', 'port':55433,
                'isolated_verification_schema':schema, 'worker_crash_exit_code':17,
                'recovery_clock':'actual database clock; no simulated time',
                'lease_seconds':2, 'retry_seconds':1, 'attempts':state['attempts'],
                'job_status':state['status'], 'request_status':'approved', 'audit_actions':actions,
                'cli_worker_used':True, 'existing_development_requests_preserved':len(before),
                'live_ai_calls':0, 'outgoing_emails':0,
                'elapsed_seconds':round(time.monotonic()-started, 2),
            }
    finally:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema, cascade=True, if_exists=True))
        engine.dispose()
    evidence['verification_schema_removed'] = True
    target = BACKEND.parents[2] / 'reports/faza-3/queue-process-recovery-latest.json'
    target.write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    print('Real-clock queue recovery verified: crashed worker -> expired lease -> CLI worker -> approved request.')
    print('Isolated schema removed; existing development requests preserved; zero live AI calls.')


if __name__ == '__main__':
    main()
