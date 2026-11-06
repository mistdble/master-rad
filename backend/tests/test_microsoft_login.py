from dataclasses import replace
import os
import pytest

from arm_api.microsoft365 import GraphClient,GraphError,GraphSettings
from arm_api.microsoft_login import DelegatedToken,SCOPES


class Application:
    def __init__(self):
        self.request=None
    def get_accounts(self):
        return [{'home_account_id':'bound-test-account'},{'home_account_id':'other-test-account'}]
    def acquire_token_silent(self,scopes,account,force_refresh=False):
        self.request=(scopes,account,force_refresh)
        return {'access_token':'synthetic-access'}


def test_delegated_login_binds_one_account_and_refreshes_after_401():
    settings=GraphSettings('demo','bound-test-account','consumers','11111111-1111-1111-1111-111111111111',auth_mode='delegated')
    application=Application()
    token=DelegatedToken(settings,application=application,account={'home_account_id':'bound-test-account'})
    assert token.get()=='synthetic-access'
    assert application.request[0]==SCOPES
    assert application.request[1]['home_account_id']=='bound-test-account'
    assert application.request[2] is False
    token.invalidate()
    assert token.get()=='synthetic-access'
    assert application.request[2] is True
    client=GraphClient(settings,token_provider=token)
    try:
        assert client.path=='/v1.0/me/mailFolders/inbox/messages/delta'
    finally:
        client.close()


def test_missing_bound_account_never_falls_back_to_another_account():
    settings=GraphSettings('demo','unknown','consumers','11111111-1111-1111-1111-111111111111',auth_mode='delegated')
    token=DelegatedToken(settings,application=Application(),account={'home_account_id':'unknown'})
    with pytest.raises(GraphError,match='microsoft_sign_in_required'):
        token.get()


@pytest.mark.skipif(os.name!='nt',reason='Windows DPAPI key store')
def test_windows_token_persistence_is_encrypted_and_roundtrips(tmp_path):
    from msal_extensions import FilePersistenceWithDataProtection
    path=tmp_path/'synthetic-cache.bin'
    persistence=FilePersistenceWithDataProtection(str(path))
    persistence.save('synthetic-token-do-not-store-in-clear')
    assert persistence.load()=='synthetic-token-do-not-store-in-clear'
    assert b'synthetic-token-do-not-store-in-clear' not in path.read_bytes()
