"""Delegated personal Outlook login. Windows DPAPI protects persisted token/flow data."""
import json
import os
from pathlib import Path
import re

from .microsoft365 import GraphError

LOCAL=Path(__file__).resolve().parents[1]/'.local-postgres'
ACCOUNT=LOCAL/'microsoft-account.json'
SCOPES=['https://graph.microsoft.com/Mail.Read']


def read_account():
    try:
        value=json.loads(ACCOUNT.read_text(encoding='utf-8'))
        if not isinstance(value.get('home_account_id'),str) or not value['home_account_id']:
            raise ValueError
        return value
    except (OSError,ValueError,TypeError):
        raise GraphError('microsoft_sign_in_required') from None


def protected_file(name):
    if os.name!='nt':
        raise GraphError('delegated_login_requires_windows_key_store')
    from msal_extensions import FilePersistenceWithDataProtection
    LOCAL.mkdir(exist_ok=True)
    return FilePersistenceWithDataProtection(str(LOCAL/name))


def public_application(client_id):
    if not re.fullmatch(r'[0-9a-fA-F-]{36}',client_id):
        raise GraphError('microsoft_client_id_required')
    from msal import PublicClientApplication
    from msal_extensions import PersistedTokenCache
    cache=PersistedTokenCache(protected_file('microsoft-token-cache.bin'))
    try:
        return PublicClientApplication(client_id,authority='https://login.microsoftonline.com/consumers',
                                       token_cache=cache)
    except Exception:
        raise GraphError('microsoft_application_initialization_failed') from None


class DelegatedToken:
    def __init__(self,settings,application=None,account=None):
        self.settings=settings
        self.app=application or public_application(settings.client_id)
        self.account=account or read_account()
        self.force_refresh=False
    def get(self):
        try:
            accounts=[item for item in self.app.get_accounts() if item.get('home_account_id')==self.account['home_account_id']]
            if len(accounts)!=1:
                raise GraphError('microsoft_sign_in_required')
            result=self.app.acquire_token_silent(SCOPES,account=accounts[0],force_refresh=self.force_refresh)
            if not result or not isinstance(result.get('access_token'),str):
                raise GraphError('microsoft_sign_in_required')
            self.force_refresh=False
            return result['access_token']
        except GraphError:
            raise
        except Exception:
            raise GraphError('microsoft_sign_in_required') from None
    def invalidate(self):
        # Next get asks MSAL to refresh rather than keeping a separate access-token cache.
        self.force_refresh=True


def begin_login(client_id):
    app=public_application(client_id)
    flow=app.initiate_device_flow(scopes=SCOPES)
    if not flow.get('user_code') or flow.get('verification_uri') not in (
            'https://microsoft.com/devicelogin','https://www.microsoft.com/link'):
        raise GraphError('microsoft_device_login_unavailable')
    protected_file('microsoft-device-flow.bin').save(json.dumps(flow))
    # The private device_code stays encrypted; only the user-facing code is displayed.
    return {'verification_uri':flow['verification_uri'],'user_code':flow['user_code'],
            'expires_in':flow.get('expires_in')}


def finish_login(client_id):
    app=public_application(client_id)
    try:
        flow=json.loads(protected_file('microsoft-device-flow.bin').load())
        result=app.acquire_token_by_device_flow(flow)
        if not result.get('access_token'):
            raise GraphError('microsoft_sign_in_not_completed')
        claims=result.get('id_token_claims') or {}
        oid=claims.get('oid')
        accounts=app.get_accounts()
        if oid:
            accounts=[item for item in accounts if item.get('local_account_id')==oid]
        if len(accounts)!=1:
            raise GraphError('microsoft_account_selection_required')
        chosen=accounts[0]
        ACCOUNT.write_text(json.dumps({'home_account_id':chosen['home_account_id'],
            'username':chosen.get('username',''),'client_id':client_id},indent=2),encoding='utf-8')
        (LOCAL/'microsoft-device-flow.bin').unlink(missing_ok=True)
    except GraphError:
        raise
    except Exception:
        raise GraphError('microsoft_sign_in_not_completed') from None
