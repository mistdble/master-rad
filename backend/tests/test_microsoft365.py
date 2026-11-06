from copy import deepcopy
from datetime import datetime,timezone
import json

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import select

from arm_api.main import create_app
from arm_api.microsoft365 import ClientCredentialsToken,GraphClient,GraphError,GraphSettings,MailIntake
from arm_api.storage import jobs,mail_checkpoints,make_engine,requests

ADMIN={'X-API-Key':'a'*40}
OTHER={'X-API-Key':'b'*40}
GRAPH=GraphSettings('firm-a','ai-test@example.test','11111111-1111-1111-1111-111111111111',
                    '22222222-2222-2222-2222-222222222222','unit-test-secret')


class Token:
    def get(self):
        return 'mock-token'
    def invalidate(self):
        pass


def message(remote_id='immutable-id',**changes):
    return {'id':remote_id,'subject':'Pristup folderu','body':{'contentType':'text','content':'Potreban pristup za jednog korisnika.'},
            'from':{'emailAddress':{'address':'sender@example.test'}},**changes}


@pytest.fixture
def setup(settings):
    engine=make_engine(settings.database_url)
    with TestClient(create_app(settings)) as client:
        document=client.get('/v1/configuration/template',headers=ADMIN).json()
        assert client.put('/v1/configuration',headers=ADMIN,json={'expected_version':0,'document':document}).status_code==200
        yield engine,client
    engine.dispose()


def graph_for(handler):
    client=httpx.Client(transport=httpx.MockTransport(handler))
    return GraphClient(GRAPH,client=client,token_provider=Token())


def page_url(graph,token='next'):
    return 'https://graph.microsoft.com'+graph.path+'?$deltatoken='+token


def test_mail_read_persist_queue_and_duplicate_are_atomic(setup,settings):
    engine,client=setup
    calls=[]
    def handler(request):
        calls.append(request)
        assert request.method=='GET'
        assert 'ImmutableId' in request.headers['Prefer']
        return httpx.Response(200,json={'value':[message()],'@odata.deltaLink':page_url(graph)})
    graph=graph_for(handler)
    try:
        intake=MailIntake(engine,settings,graph)
        assert intake.poll_once()['imported']==1
        assert intake.poll_once()['duplicate']==1
        rows=client.get('/v1/requests',headers=ADMIN).json()
        assert len(rows)==1 and rows[0]['status']=='queued' and rows[0]['source']=='microsoft365'
        assert rows[0]['source_metadata']['sender']=='sender@example.test'
        assert client.get('/v1/requests',headers=OTHER).json()==[]
        with engine.connect() as connection:
            assert len(connection.execute(select(jobs)).all())==1
            assert connection.scalar(select(mail_checkpoints.c.version))==2
        assert len(calls)==2
    finally:
        graph.close()


def test_failed_page_does_not_advance_cursor_or_partially_import(setup,settings):
    engine,client=setup
    items=[message(),{'subject':'invalid missing id'}]
    def handler(request):
        return httpx.Response(200,json={'value':items,'@odata.deltaLink':page_url(graph)})
    graph=graph_for(handler)
    try:
        intake=MailIntake(engine,settings,graph)
        with pytest.raises(GraphError):
            intake.poll_once()
        assert client.get('/v1/requests',headers=ADMIN).json()==[]
        with engine.connect() as connection:
            assert connection.scalar(select(mail_checkpoints.c.version))==0
            assert connection.execute(select(jobs)).first() is None
    finally:
        graph.close()


def test_html_is_text_and_oversize_requires_manual_intake(setup,settings):
    engine,client=setup
    items=[message('html',body={'contentType':'html','content':'<p>Hello request</p><script>evil()</script>'}),
           message('long',body={'contentType':'text','content':'x'*5000}),
           {'id':'deleted','@removed':{'reason':'deleted'}},message('draft',isDraft=True)]
    graph=graph_for(lambda request:httpx.Response(200,json={'value':items,'@odata.deltaLink':page_url(graph)}))
    try:
        counts=MailIntake(engine,settings,graph).poll_once()
        assert counts=={'imported':1,'duplicate':0,'manual':1,'ignored':2}
        rows=client.get('/v1/requests',headers=ADMIN).json()
        valid=next(row for row in rows if row['status']=='queued')
        manual=next(row for row in rows if row['status']=='failed')
        assert valid['text']=='Hello request'
        assert 'evil' not in valid['text']
        assert manual['source_metadata']['intake_error']=='input_too_long'
        assert client.post('/v1/requests/'+manual['id']+'/process',headers=ADMIN).status_code==409
    finally:
        graph.close()


@pytest.mark.parametrize('url',[
    'http://graph.microsoft.com/v1.0/users/test','https://evil.test/steal',
    'https://graph.microsoft.com@evil.test/steal','https://graph.microsoft.com:444/steal',
    'https://graph.microsoft.com/v1.0/users/other@mail.test/mailFolders/inbox/messages/delta',
])
def test_cursor_cannot_send_bearer_to_other_host_or_mailbox(url):
    calls=[]
    graph=graph_for(lambda request:calls.append(request))
    try:
        with pytest.raises(GraphError):
            graph.page(url)
        assert calls==[]
    finally:
        graph.close()


@pytest.mark.parametrize('status,code',[(401,'microsoft_authorization_required'),(429,'microsoft_rate_limited'),
                                      (410,'microsoft_cursor_expired_manual_reset_required')])
def test_microsoft_errors_are_safe_and_preserve_checkpoint(setup,settings,status,code):
    engine,client=setup
    graph=graph_for(lambda request:httpx.Response(status,headers={'Retry-After':'45'},text='secret-service-error'))
    try:
        with pytest.raises(GraphError) as error:
            MailIntake(engine,settings,graph).poll_once()
        assert error.value.code==code and 'secret-service-error' not in str(error.value)
        with engine.connect() as connection:
            assert connection.scalar(select(mail_checkpoints.c.version))==0
    finally:
        graph.close()


def test_client_credentials_request_is_scoped_and_cached():
    calls=[]
    def handler(request):
        calls.append(request)
        assert request.url.host=='login.microsoftonline.com'
        assert b'grant_type=client_credentials' in request.content
        assert b'graph.microsoft.com%2F.default' in request.content
        return httpx.Response(200,json={'access_token':'mock-access','expires_in':3600})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        tokens=ClientCredentialsToken(GRAPH,client)
        assert tokens.get()==tokens.get()=='mock-access'
        assert len(calls)==1
        assert 'unit-test-secret' not in repr(GRAPH)


@pytest.mark.parametrize('folder_path',["/mailfolders('AQMkADNkNAAAgEMAAAA')/messages/delta",
                                       '/mailFolders/AQMkADNkNAAAgEMAAAA=/messages/delta'])
def test_graph_canonical_folder_urls_from_official_examples_are_accepted(folder_path):
    graph=graph_for(lambda request:httpx.Response(200,json={'value':[],
        '@odata.deltaLink':'https://graph.microsoft.com'+graph.root+folder_path+'?$deltatoken=synthetic'}))
    try:
        rows,cursor=graph.page(graph.initial_url())
        assert rows==[]
        assert folder_path in cursor
    finally:
        graph.close()
