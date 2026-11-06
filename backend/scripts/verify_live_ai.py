"""Two synthetic email cases through API -> queue -> budgeted real model -> draft -> approval."""
from dataclasses import replace
from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
import time
from uuid import uuid4

from dotenv import dotenv_values,load_dotenv
from fastapi.testclient import TestClient
from sqlalchemy.engine import make_url
from sqlalchemy.schema import CreateSchema,DropSchema

from arm_api.identity import bootstrap
from arm_api.main import create_app
from arm_api.migrations import HEAD_REVISION,upgrade_database
from arm_api.settings import Principal,Settings
from arm_api.storage import make_engine
from arm_api.worker import Worker

BACKEND=Path(__file__).resolve().parents[1]


def main():
    load_dotenv(BACKEND/'.env',override=True)
    private=dotenv_values(BACKEND.parent/'.env')
    key=os.environ.get('OPENAI_API_KEY') or private.get('OPENAI_API_KEY')
    if not key:
        raise SystemExit('Live test not executed: OpenAI key is not configured')
    os.environ['OPENAI_API_KEY']=key
    os.environ.setdefault('REQPROC_MODEL',private.get('REQPROC_MODEL') or 'gpt-5-mini')
    settings=Settings.from_env()
    url=make_url(settings.database_url)
    if (url.host,url.port,url.database)!=('127.0.0.1',55433,'ai_request_manager'):
        raise RuntimeError('Live verification is restricted to the project instance')
    engine=make_engine(url)
    schema='arm_live_'+uuid4().hex
    evidence={'date':'2026-11-06','schema_revision':HEAD_REVISION,'requested_model':os.environ['REQPROC_MODEL'],
              'data':'synthetic only','outgoing_emails':0,'cases':[]}
    try:
        with engine.begin() as connection:
            connection.execute(CreateSchema(schema))
        scoped=url.update_query_dict({'options':f'-csearch_path={schema}'})
        upgrade_database(scoped)
        token=secrets.token_urlsafe(40)
        settings=replace(settings,database_url=scoped,processor='openai',job_max_attempts=1,
            credentials={sha256(token.encode()).hexdigest():Principal('live-smoke','live-admin','admin')})
        scoped_engine=make_engine(scoped)
        with scoped_engine.begin() as connection:
            bootstrap(connection,settings.credentials)
        scoped_engine.dispose()
        headers={'X-API-Key':token}
        with TestClient(create_app(settings)) as client:
            document=client.get('/v1/configuration/template',headers=headers).json()
            for version,(language,text,expected) in enumerate([
                ('en','Please grant access to the shared support folder for one user.','access_request'),
                ('sr','Potrebna nam je ponuda za održavanje računara za 5 zaposlenih.','sales_inquiry'),
            ]):
                configured=client.put('/v1/configuration',headers=headers,json={
                    'expected_version':version,'document':document,'draft_mode':'ai','reply_language':language,
                    'reply_signature':'Synthetic test support team','daily_call_limit':6,'daily_budget_micro_usd':200000})
                assert configured.status_code==200
                created=client.post('/v1/requests',headers=headers,json={'external_id':'synthetic-'+language,'text':text})
                assert created.status_code==201
                path='/v1/requests/'+created.json()['id']
                assert client.post(path+'/process',headers=headers).status_code==202
                worker=Worker(settings)
                started=time.monotonic()
                try:
                    assert worker.run_once()
                finally:
                    worker.close()
                row=client.get(path,headers=headers).json()
                job=client.get(path+'/job',headers=headers).json()
                record={'language':language,'status':row['status'],'job_status':job['status'],
                        'error_code':job['last_error_code'],'elapsed_seconds':round(time.monotonic()-started,2)}
                if row['status']=='awaiting_review':
                    result=row['result']
                    record.update(category=result['classification']['category'],priority=result['priority']['value'],
                        route=result['routing']['value'],draft_kind=row['draft_kind'],draft=row['draft'],
                        llm_calls=result['trace']['llm_calls'],tokens_in=result['trace']['tokens_in'],
                        tokens_out=result['trace']['tokens_out'],semantic_expectation_met=result['classification']['category']==expected)
                    approved=client.post(path+'/review',headers=headers,json={'expected_version':row['version'],
                        'decision':'approve','draft':row['draft']})
                    record['approval_endpoint_verified']=approved.status_code==200 and approved.json()['status']=='approved'
                evidence['cases'].append(record)
                if row['status']!='awaiting_review':
                    break
            evidence['usage']=client.get('/v1/usage',headers=headers).json()
    finally:
        with engine.begin() as connection:
            connection.execute(DropSchema(schema,cascade=True,if_exists=True))
        engine.dispose()
    evidence['verification_schema_removed']=True
    evidence['all_cases_completed']=len(evidence['cases'])==2 and all(
        case['status']=='awaiting_review' and case.get('approval_endpoint_verified') for case in evidence['cases'])
    target=BACKEND.parents[2]/'reports/faza-3/live-commercial-ai.json'
    target.write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'all_cases_completed':evidence['all_cases_completed'],'case_count':len(evidence['cases']),
                      'reserved_calls':evidence['usage']['reserved_calls'],'outgoing_emails':0}))


if __name__=='__main__':
    main()
