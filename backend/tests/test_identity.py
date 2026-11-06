from datetime import datetime,timedelta,timezone
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from arm_api.identity import bootstrap
from arm_api.main import create_app
from arm_api.storage import api_keys,login_failures,make_engine,organizations,sessions,users

ADMIN={'X-API-Key':'a'*40}
OTHER={'X-API-Key':'b'*40}
PASSWORD='Synthetic-password-012345!'


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as client:
        yield client


def create_user(client,role='operator'):
    response=client.post('/v1/users',headers=ADMIN,json={'username':'new-user','password':PASSWORD,'role':role})
    assert response.status_code==201,response.text
    return response.json()


def login(client,password=PASSWORD):
    return client.post('/v1/auth/login',json={'tenant_id':'firm-a','username':'new-user','password':password})


def session(client):
    response=login(client)
    assert response.status_code==200,response.text
    return {'Authorization':'Bearer '+response.json()['access_token']}


def test_password_hashed_session_revocable_and_no_secrets_in_listing(client,settings):
    user=create_user(client)
    token=session(client)
    assert client.get('/v1/auth/me',headers=token).json()['role']=='operator'
    listing=client.get('/v1/users',headers=ADMIN)
    assert PASSWORD not in listing.text and 'password_hash' not in listing.text
    engine=make_engine(settings.database_url)
    with engine.connect() as connection:
        hashed=connection.scalar(select(users.c.password_hash).where(users.c.id==user['id']))
        assert hashed.startswith('$argon2id$') and PASSWORD not in hashed
        assert token['Authorization'].removeprefix('Bearer ') not in str(connection.execute(select(sessions)).all())
    engine.dispose()
    assert client.post('/v1/auth/logout',headers=token).status_code==204
    assert client.get('/v1/auth/me',headers=token).status_code==401


@pytest.mark.parametrize('role,expected',[('viewer',403),('operator',201)])
def test_roles_enforced_for_requests_and_user_administration(client,role,expected):
    create_user(client,role)
    headers=session(client)
    assert client.get('/v1/requests',headers=headers).status_code==200
    assert client.post('/v1/requests',headers=headers,json={'external_id':'role-check','text':'Test'}).status_code==expected
    assert client.get('/v1/users',headers=headers).status_code==403
    assert client.post('/v1/users',headers=headers,json={'username':'privilege','password':PASSWORD,'role':'admin'}).status_code==403


def test_user_cannot_forge_tenant_or_edit_other_firm(client):
    forged=client.post('/v1/users',headers=ADMIN,json={
        'tenant_id':'firm-b','username':'forged','password':PASSWORD,'role':'admin'})
    assert forged.status_code==422 and PASSWORD not in forged.text
    assert client.patch('/v1/users/operator-b',headers=ADMIN,json={'active':False}).status_code==404
    assert [row['id'] for row in client.get('/v1/users',headers=OTHER).json()]==['operator-b']


def test_last_admin_cannot_be_disabled_or_demoted(client):
    for payload in ({'active':False},{'role':'viewer'}):
        assert client.patch('/v1/users/operator-a',headers=ADMIN,json=payload).status_code==409


def test_disabling_user_revokes_keys_and_sessions_even_after_reactivation(client):
    user=create_user(client)
    headers=session(client)
    key=client.post('/v1/api-keys',headers=headers,json={'label':'test'}).json()
    assert client.patch('/v1/users/'+user['id'],headers=ADMIN,json={'active':False}).status_code==200
    assert client.get('/v1/requests',headers=headers).status_code==401
    assert client.get('/v1/requests',headers={'X-API-Key':key['token']}).status_code==401
    assert client.patch('/v1/users/'+user['id'],headers=ADMIN,json={'active':True}).status_code==200
    assert client.get('/v1/requests',headers=headers).status_code==401
    assert client.get('/v1/requests',headers={'X-API-Key':key['token']}).status_code==401
    assert login(client).status_code==200


def test_role_change_is_immediate_for_existing_session(client):
    user=create_user(client)
    headers=session(client)
    assert client.patch('/v1/users/'+user['id'],headers=ADMIN,json={'role':'viewer'}).status_code==200
    assert client.post('/v1/requests',headers=headers,json={'external_id':'demoted','text':'Test'}).status_code==403


def test_revoked_bootstrap_key_cannot_return_from_env_or_restart(client,settings):
    own=client.get('/v1/api-keys',headers=ADMIN).json()[0]
    assert client.delete('/v1/api-keys/'+own['id'],headers=ADMIN).status_code==204
    assert client.get('/v1/requests',headers=ADMIN).status_code==401
    engine=make_engine(settings.database_url)
    with engine.begin() as connection:
        bootstrap(connection,settings.credentials)
    engine.dispose()
    with TestClient(create_app(settings)) as restarted:
        assert restarted.get('/v1/requests',headers=ADMIN).status_code==401


def test_login_throttling_and_expiry_window(client,settings):
    create_user(client)
    for _ in range(5):
        response=login(client,'wrong-password-secret')
        assert response.status_code==401 and 'wrong-password-secret' not in response.text
    assert login(client).status_code==429
    engine=make_engine(settings.database_url)
    with engine.begin() as connection:
        connection.execute(login_failures.update().values(created_at=datetime.now(timezone.utc)-timedelta(minutes=16)))
    engine.dispose()
    assert login(client).status_code==200


def test_expired_session_and_inactive_firm_rejected(client,settings):
    create_user(client)
    headers=session(client)
    engine=make_engine(settings.database_url)
    with engine.begin() as connection:
        connection.execute(sessions.update().values(expires_at=datetime.now(timezone.utc)-timedelta(seconds=1)))
    assert client.get('/v1/requests',headers=headers).status_code==401
    with engine.begin() as connection:
        connection.execute(organizations.update().where(organizations.c.id=='firm-a').values(active=False))
    engine.dispose()
    assert client.get('/v1/requests',headers=ADMIN).status_code==401
    assert login(client).status_code==401


def test_password_reset_revokes_existing_credentials(client):
    user=create_user(client)
    headers=session(client)
    key=client.post('/v1/api-keys',headers=headers,json={'label':'old-password-key'}).json()
    replacement='Replacement-synthetic-password-123!'
    assert client.post('/v1/users/'+user['id']+'/password',headers=ADMIN,json={'password':replacement}).status_code==204
    assert client.get('/v1/requests',headers=headers).status_code==401
    assert client.get('/v1/requests',headers={'X-API-Key':key['token']}).status_code==401
    assert login(client).status_code==401
    assert login(client,replacement).status_code==200


def test_invalid_secret_payload_is_not_echoed(client):
    response=client.post('/v1/auth/login',json={'tenant_id':'invalid tenant','username':'test','password':'do-not-echo'})
    assert response.status_code==422 and 'do-not-echo' not in response.text
