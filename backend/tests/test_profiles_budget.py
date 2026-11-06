from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import datetime,timedelta,timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from reqproc.llm.base import LLMResponse
from reqproc.llm.schema import build_extraction_model
from arm_api.ai_budget import BudgetExceeded,BudgetedProvider,LeaseLost,ModelInputLimit
from arm_api.drafts import ReplyDraft
from arm_api.job_queue import JobQueue,config_digest
from arm_api.main import create_app
from arm_api.profiles import runtime_config
from arm_api.storage import ai_calls,jobs,make_engine
from arm_api.worker import Worker

ADMIN={'X-API-Key':'a'*40}
OTHER={'X-API-Key':'b'*40}


def configure(client,**changes):
    template=client.get('/v1/configuration/template',headers=ADMIN).json()
    payload={'expected_version':0,'document':template,**changes}
    response=client.put('/v1/configuration',headers=ADMIN,json=payload)
    assert response.status_code==200,response.text
    return response.json()


def enqueue(client,external='profile-test',text='Potreban je pristup za jednog korisnika.'):
    response=client.post('/v1/requests',headers=ADMIN,json={'external_id':external,'text':text})
    assert response.status_code==201,response.text
    path='/v1/requests/'+response.json()['id']
    assert client.post(path+'/process',headers=ADMIN).status_code==202
    return path


class FakeProvider:
    name='fake'
    model='gpt-5-mini'
    def __init__(self):
        self.calls=[]
    def complete_structured(self,*,schema,**kwargs):
        self.calls.append(schema.__name__)
        if schema is ReplyDraft:
            data={'text':'Thank you for your request. The team will review the required access.','language':'en'}
        else:
            data={name:None for name in schema.model_fields}
            data.update(category='access_request',issue='pristup',affected_users=1,evidence=[])
        return LLMResponse(parsed=schema.model_validate(data),provider=self.name,model=self.model,tokens_in=100,tokens_out=20)
    def complete_text(self,**kwargs):
        self.calls.append('text')
        return LLMResponse(text='Please provide more details.',provider=self.name,model=self.model,tokens_in=20,tokens_out=10)


def test_profiles_are_tenant_scoped_validated_and_versioned(settings):
    with TestClient(create_app(settings)) as client:
        result=configure(client)
        assert result['version']==1
        assert client.get('/v1/configuration',headers=OTHER).json()['version']==0
        stale=client.put('/v1/configuration',headers=ADMIN,json={
            'expected_version':0,'document':result['snapshot']['document']})
        assert stale.status_code==409
        evil=deepcopy(result['snapshot']['document'])
        evil['tools']=[{'source':'../../.env'}]
        assert client.put('/v1/configuration',headers=ADMIN,json={'expected_version':1,'document':evil}).status_code==422
        evil=deepcopy(result['snapshot']['document'])
        evil['baseline']['entity_patterns']={'issue':'(a+)+$'}
        assert client.put('/v1/configuration',headers=ADMIN,json={'expected_version':1,'document':evil}).status_code==422


def test_queued_profile_snapshot_survives_later_rule_change(settings):
    with TestClient(create_app(settings)) as client:
        first=configure(client)
        path=enqueue(client,text='Potrebna nam je ponuda za uslugu.')
        next_document=deepcopy(first['snapshot']['document'])
        next_document['routing_rules']['rules'][1]['then']='finance'
        updated=client.put('/v1/configuration',headers=ADMIN,json={
            'expected_version':1,'document':next_document})
        assert updated.status_code==200
        worker=Worker(settings)
        try:
            assert worker.run_once()
            assert client.get(path,headers=ADMIN).json()['result']['routing']['value']=='sales'
            newer=enqueue(client,'after-update',text='Potrebna nam je ponuda za uslugu.')
            assert worker.run_once()
            assert client.get(newer,headers=ADMIN).json()['result']['routing']['value']=='finance'
        finally:
            worker.close()


def test_dynamic_schema_cache_is_separated_by_configuration_digest(settings):
    with TestClient(create_app(settings)) as client:
        profile=configure(client)['snapshot']
        changed=deepcopy(profile)
        changed['document']['fields'].append({'name':'custom_reference','type':'string','required':False})
        first=runtime_config(profile)
        second=runtime_config(changed)
        assert first.version!=second.version
        assert 'custom_reference' not in build_extraction_model(first).model_fields
        assert 'custom_reference' in build_extraction_model(second).model_fields


def test_ai_draft_requires_human_approval_and_records_usage(settings):
    settings=replace(settings,processor='openai')
    provider=FakeProvider()
    with TestClient(create_app(settings)) as client:
        configure(client,draft_mode='ai',reply_language='en',reply_signature='Example support team')
        path=enqueue(client)
        worker=Worker(settings,provider_factory=lambda:provider)
        try:
            assert worker.run_once()
        finally:
            worker.close()
        row=client.get(path,headers=ADMIN).json()
        assert row['status']=='awaiting_review' and row['draft_kind']=='ai'
        assert row['draft'].endswith('Example support team')
        assert len(provider.calls)==2
        assert row['result']['trace']['llm_calls']==2
        usage=client.get('/v1/usage',headers=ADMIN).json()
        assert usage['reserved_calls']==2 and usage['reserved_micro_usd']==40000
        assert usage['tokens_in']==200 and usage['tokens_out']==40
        assert client.get('/v1/usage',headers=OTHER).json()['reserved_calls']==0


def test_budget_blocks_second_ai_call_without_contacting_provider(settings):
    settings=replace(settings,processor='openai')
    provider=FakeProvider()
    with TestClient(create_app(settings)) as client:
        configure(client,draft_mode='ai',reply_language='en',daily_call_limit=1)
        path=enqueue(client)
        worker=Worker(settings,provider_factory=lambda:provider)
        try:
            assert worker.run_once()
        finally:
            worker.close()
        assert len(provider.calls)==1
        assert client.get(path,headers=ADMIN).json()['status']=='failed'
        assert client.get(path+'/job',headers=ADMIN).json()['last_error_code']=='budget_exhausted'
        assert client.get('/v1/usage',headers=ADMIN).json()['reserved_calls']==1


@pytest.mark.parametrize('limit', [{'daily_call_limit':2},{'daily_budget_micro_usd':40000}])
def test_concurrent_reservations_cannot_exceed_tenant_daily_limits(settings,limit):
    with TestClient(create_app(settings)) as client:
        configure(client,**limit)
        enqueue(client)
        engine=make_engine(settings.database_url)
        queue=JobQueue(engine,settings,config_digest(settings.domain_path))
        claim=queue.claim('quota-worker')
        provider=BudgetedProvider(FakeProvider(),engine,claim)
        def reserve(_):
            try:
                return provider.reserve('test')
            except BudgetExceeded:
                return None
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                reserved=list(pool.map(reserve,range(6)))
            assert sum(value is not None for value in reserved)==2
            assert client.get('/v1/usage',headers=ADMIN).json()['reserved_calls']==2
        finally:
            engine.dispose()


def test_stale_worker_cannot_reserve_model_calls(settings):
    with TestClient(create_app(settings)) as client:
        enqueue(client)
        engine=make_engine(settings.database_url)
        queue=JobQueue(engine,settings,config_digest(settings.domain_path))
        claim=queue.claim('stale-budget-worker')
        with engine.begin() as connection:
            connection.execute(jobs.update().values(lease_until=datetime.now(timezone.utc)-timedelta(seconds=5)))
        provider=BudgetedProvider(FakeProvider(),engine,claim)
        try:
            with pytest.raises(LeaseLost):
                provider.reserve('test')
            with engine.connect() as connection:
                assert connection.execute(select(ai_calls)).first() is None
        finally:
            engine.dispose()


def test_input_limit_checked_before_reserving_or_calling_model(settings):
    with TestClient(create_app(settings)) as client:
        enqueue(client)
        engine=make_engine(settings.database_url)
        queue=JobQueue(engine,settings,config_digest(settings.domain_path))
        claim=queue.claim('input-limit-worker')
        provider=BudgetedProvider(FakeProvider(),engine,claim)
        try:
            with pytest.raises(ModelInputLimit):
                provider.complete_text(instructions='x'*70000,user='Test')
            assert client.get('/v1/usage',headers=ADMIN).json()['reserved_calls']==0
        finally:
            engine.dispose()


def test_worker_readiness_tracks_lifecycle(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get('/ready').status_code==503
        worker=Worker(settings)
        try:
            assert client.get('/ready').status_code==200
        finally:
            worker.close()
        assert client.get('/ready').status_code==503
