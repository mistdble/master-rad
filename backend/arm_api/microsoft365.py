"""Read-only Graph intake with atomic message/queue/checkpoint commits. Never sends mail."""
from dataclasses import dataclass,field
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
import re
import time
from urllib.parse import quote,unquote,urlencode,urlsplit
from uuid import uuid4

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .job_queue import JobQueue,config_digest,write_audit
from .profiles import profile_for
from .settings import Principal
from .storage import mail_checkpoints,organizations,requests


class GraphError(Exception):
    def __init__(self,code,retry_after=30):
        self.code,self.retry_after=code,retry_after
        super().__init__(code)


@dataclass(frozen=True)
class GraphSettings:
    organization_id: str
    mailbox: str
    tenant_id: str
    client_id: str
    client_secret: str=field(default='',repr=False)
    lookback_hours: int=0
    auth_mode: str='application'

    @classmethod
    def from_env(cls):
        if os.environ.get('ARM_MS_AUTH_MODE','application')=='delegated':
            from .microsoft_login import read_account
            account=read_account()
            client_id=os.environ.get('ARM_MS_CLIENT_ID','')
            organization=os.environ.get('ARM_MS_ORGANIZATION_ID','')
            if (not re.fullmatch(r'[0-9a-fA-F-]{36}',client_id)
                    or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',organization)
                    or account.get('client_id')!=client_id):
                raise GraphError('invalid_microsoft_configuration')
            return cls(organization,account['home_account_id'],'consumers',client_id,auth_mode='delegated')
        if os.environ.get('ARM_MS_AUTH_MODE','application')!='application':
            raise GraphError('invalid_microsoft_auth_mode')
        names=('ARM_MS_ORGANIZATION_ID','ARM_MS_MAILBOX','ARM_MS_TENANT_ID','ARM_MS_CLIENT_ID','ARM_MS_CLIENT_SECRET')
        if any(not os.environ.get(name) for name in names):
            raise GraphError('microsoft_configuration_required')
        try:
            values=[os.environ[name] for name in names]
            if not all(re.fullmatch(r'[0-9a-fA-F-]{36}',value) for value in values[2:4]):
                raise ValueError
            lookback=int(os.environ.get('ARM_MS_LOOKBACK_HOURS','0'))
            if not 0<=lookback<=168 or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}',values[0]):
                raise ValueError
            if not 1<=len(values[1])<=320 or any(ch in values[1] for ch in '\r\n/\\'):
                raise ValueError
            return cls(*values,lookback_hours=lookback)
        except (TypeError,ValueError):
            raise GraphError('invalid_microsoft_configuration') from None


class ClientCredentialsToken:
    def __init__(self,settings,client):
        self.settings,self.client=settings,client
        self.token,self.expires=None,0

    def get(self):
        if self.token and time.monotonic()<self.expires:
            return self.token
        try:
            response=self.client.post(f'https://login.microsoftonline.com/{self.settings.tenant_id}/oauth2/v2.0/token',data={
                'client_id':self.settings.client_id,'client_secret':self.settings.client_secret,
                'scope':'https://graph.microsoft.com/.default','grant_type':'client_credentials'},follow_redirects=False)
            if response.status_code!=200 or len(response.content)>65536:
                raise GraphError('microsoft_authorization_required')
            data=response.json()
            token=data['access_token']
            expires=int(data['expires_in'])
            if not isinstance(token,str) or not 0<len(token)<16000 or expires<1:
                raise ValueError
            self.token,self.expires=token,time.monotonic()+max(0,expires-60)
            return token
        except (httpx.HTTPError,KeyError,ValueError,TypeError):
            raise GraphError('microsoft_authorization_failed') from None

    def invalidate(self):
        self.token,self.expires=None,0


class GraphClient:
    def __init__(self,settings,client=None,token_provider=None):
        self.settings=settings
        self.client=client or httpx.Client(timeout=20,follow_redirects=False)
        if token_provider:
            self.tokens=token_provider
        elif settings.auth_mode=='delegated':
            from .microsoft_login import DelegatedToken
            self.tokens=DelegatedToken(settings)
        else:
            self.tokens=ClientCredentialsToken(settings,self.client)
        root='/v1.0/me' if settings.auth_mode=='delegated' else '/v1.0/users/'+quote(settings.mailbox,safe='')
        self.root=root
        self.path=root+'/mailFolders/inbox/messages/delta'

    def close(self):
        self.client.close()

    def initial_url(self):
        since=(datetime.now(timezone.utc)-timedelta(hours=self.settings.lookback_hours)).isoformat()
        query={'$select':'id,internetMessageId,subject,from,body,receivedDateTime,hasAttachments,isDraft',
               '$top':'25','$filter':f'receivedDateTime ge {since}','changeType':'created'}
        return 'https://graph.microsoft.com'+self.path+'?'+urlencode(query)

    def validate_url(self,url):
        if not isinstance(url,str):
            raise GraphError('invalid_microsoft_cursor')
        try:
            parts=urlsplit(url)
            port=parts.port
        except ValueError:
            raise GraphError('invalid_microsoft_cursor') from None
        path=unquote(parts.path)
        root=unquote(self.root)
        tail=path[len(root):] if path[:len(root)].casefold()==root.casefold() else ''
        # Graph canonicalizes Inbox to an opaque folder ID and may use OData parentheses.
        # Keep the mailbox root fixed; never allow arbitrary Graph paths or traversal.
        collection=re.fullmatch(r"/mailfolders(?:/[A-Za-z0-9_+=-]+|\('[A-Za-z0-9_+=-]+'\))/messages/delta",tail,re.IGNORECASE)
        if (len(url)>16000 or parts.scheme!='https' or parts.hostname!='graph.microsoft.com'
                or port not in (None,443) or parts.username or parts.password or parts.fragment
                or collection is None):
            raise GraphError('invalid_microsoft_cursor')
        return url

    def page(self,cursor):
        self.validate_url(cursor)
        try:
            with self.client.stream('GET',cursor,headers={'Authorization':'Bearer '+self.tokens.get(),
                    'Prefer':'outlook.body-content-type="text", IdType="ImmutableId", odata.maxpagesize=25'},follow_redirects=False) as response:
                if response.status_code==401:
                    self.tokens.invalidate()
                    raise GraphError('microsoft_authorization_required')
                if response.status_code in (429,503):
                    raw=response.headers.get('Retry-After','30')
                    retry=min(300,max(1,int(raw))) if raw.isdigit() else 30
                    raise GraphError('microsoft_rate_limited',retry)
                if response.status_code==410:
                    raise GraphError('microsoft_cursor_expired_manual_reset_required')
                if response.status_code!=200:
                    raise GraphError('microsoft_read_failed')
                body=bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body)>5000000:
                        raise GraphError('microsoft_page_too_large')
            page=json.loads(body)
            values=page['value']
            cursor=page.get('@odata.nextLink') or page.get('@odata.deltaLink')
            if not isinstance(values,list) or len(values)>100 or not isinstance(cursor,str):
                raise ValueError
            self.validate_url(cursor)
            return values,cursor
        except (httpx.HTTPError,KeyError,ValueError,TypeError):
            raise GraphError('microsoft_invalid_response') from None


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts,self.hidden=[],0
    def handle_starttag(self,tag,attrs):
        if tag in ('script','style'):
            self.hidden+=1
        if tag in ('p','div','br'):
            self.parts.append('\n')
    def handle_endtag(self,tag):
        if tag in ('script','style') and self.hidden:
            self.hidden-=1
    def handle_data(self,data):
        if not self.hidden:
            self.parts.append(data)


def body_text(message):
    body=message.get('body') or {}
    text=body.get('content') or ''
    if not isinstance(text,str):
        raise GraphError('microsoft_invalid_message')
    if str(body.get('contentType','')).lower()=='html':
        parser=TextOnly()
        parser.feed(text)
        text=''.join(parser.parts)
    return text.strip()


class MailIntake:
    def __init__(self,engine,settings,graph):
        self.engine,self.settings,self.graph=engine,settings,graph
        self.queue=JobQueue(engine,settings,config_digest(settings.domain_path))

    def _organization(self,connection):
        tenant=self.graph.settings.organization_id
        active=connection.scalar(select(organizations.c.active).where(organizations.c.id==tenant))
        profile=profile_for(connection,tenant)
        if not active or not profile:
            raise GraphError('active_organization_and_configuration_required')
        return tenant,profile

    def poll_once(self):
        mailbox=self.graph.settings.mailbox.lower()
        with self.engine.begin() as connection:
            tenant,profile=self._organization(connection)
            insert=pg_insert if self.engine.dialect.name=='postgresql' else sqlite_insert
            connection.execute(insert(mail_checkpoints).values(tenant_id=tenant,mailbox=mailbox,
                cursor=self.graph.initial_url(),version=0,updated_at=datetime.now(timezone.utc))
                .on_conflict_do_nothing(index_elements=['tenant_id','mailbox']))
            previous=connection.execute(select(mail_checkpoints).where(mail_checkpoints.c.tenant_id==tenant,
                mail_checkpoints.c.mailbox==mailbox)).mappings().one()
        messages,cursor=self.graph.page(previous['cursor'])
        counts={'imported':0,'duplicate':0,'manual':0,'ignored':0}
        with self.engine.begin() as connection:
            tenant,profile=self._organization(connection)
            updated=connection.execute(mail_checkpoints.update().where(mail_checkpoints.c.tenant_id==tenant,
                mail_checkpoints.c.mailbox==mailbox,mail_checkpoints.c.version==previous['version'])
                .values(cursor=cursor,version=previous['version']+1,updated_at=datetime.now(timezone.utc)))
            if updated.rowcount!=1:
                raise GraphError('microsoft_checkpoint_changed')
            for message in messages:
                if not isinstance(message,dict):
                    raise GraphError('microsoft_invalid_message')
                if message.get('@removed') or message.get('isDraft'):
                    counts['ignored']+=1
                    continue
                remote_id=message.get('id')
                if not isinstance(remote_id,str) or not 1<=len(remote_id)<=2048:
                    raise GraphError('microsoft_invalid_message')
                external='ms365:'+sha256((mailbox+'\n'+remote_id).encode()).hexdigest()
                exists=connection.execute(select(requests.c.id).where(requests.c.tenant_id==tenant,requests.c.external_id==external)).first()
                if exists:
                    counts['duplicate']+=1
                    continue
                subject=message.get('subject') or ''
                if not isinstance(subject,str):
                    raise GraphError('microsoft_invalid_message')
                text=body_text(message)
                from_data=message.get('from') or {}
                address_data=from_data.get('emailAddress') if isinstance(from_data,dict) else None
                sender=address_data.get('address') if isinstance(address_data,dict) else None
                error=None
                if not text:
                    error='empty_message'
                if len(subject)>300 or len(subject)+1+len(text)>profile['snapshot']['document']['max_input_chars']:
                    error='input_too_long'
                if not isinstance(sender,str) or len(sender)>320 or any(ch in sender for ch in '\r\n'):
                    sender=None
                    error=error or 'sender_missing'
                timestamp=datetime.now(timezone.utc)
                if error:
                    subject='Poruka za ručni pregled'
                    text='Poruka zahteva ručni pregled originala u Outlook sandučetu.'
                metadata={'mailbox':mailbox,'message_id':remote_id,'sender':sender,
                          'has_attachments':bool(message.get('hasAttachments')),'intake_error':error}
                row=dict(id=str(uuid4()),tenant_id=tenant,external_id=external,subject=subject,text=text,
                    payload_hash=sha256((subject+'\n'+text).encode()).hexdigest(),source='microsoft365',source_metadata=metadata,
                    status='failed' if error else 'received',version=1,created_at=timestamp.isoformat(),updated_at=timestamp.isoformat())
                connection.execute(requests.insert().values(**row))
                write_audit(connection,row,'microsoft365','mail_manual_review' if error else 'mail_received',timestamp)
                if error:
                    counts['manual']+=1
                else:
                    self.queue.enqueue(connection,row,Principal(tenant,'microsoft365','operator'))
                    counts['imported']+=1
        return counts
