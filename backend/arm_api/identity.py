"""Database-backed identity; opaque session/key secrets are stored only as hashes."""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
import secrets
from uuid import uuid4

from pwdlib import PasswordHash
from sqlalchemy import and_,func,or_,select

from .settings import Principal
from .storage import api_keys,login_failures,organizations,security_events,sessions,users

passwords=PasswordHash.recommended()
dummy_hash=passwords.hash(secrets.token_urlsafe(32))


def now():
    return datetime.now(timezone.utc)


def digest(secret):
    return sha256(secret.encode()).hexdigest()


class AuthError(Exception):
    def __init__(self,status,message):
        self.status,self.message=status,message


def event(connection,tenant,actor,action,subject=None):
    connection.execute(security_events.insert().values(id=str(uuid4()),tenant_id=tenant,
        actor_id=actor,action=action,subject_id=subject,created_at=now()))


def bootstrap(connection,credentials):
    """Explicit one-time import, never a live authentication fallback or reactivation."""
    for token_hash,principal in credentials.items():
        if connection.execute(select(organizations.c.id).where(organizations.c.id==principal.tenant_id)).first() is None:
            connection.execute(organizations.insert().values(id=principal.tenant_id,name=principal.tenant_id,active=True,created_at=now()))
        if connection.execute(select(users.c.id).where(users.c.tenant_id==principal.tenant_id,users.c.id==principal.actor_id)).first() is None:
            connection.execute(users.insert().values(tenant_id=principal.tenant_id,id=principal.actor_id,
                username=principal.actor_id.lower(),role='admin',active=True,created_at=now()))
            event(connection,principal.tenant_id,'bootstrap','bootstrap_admin',principal.actor_id)
        if connection.execute(select(api_keys.c.id).where(api_keys.c.token_hash==token_hash)).first() is None:
            connection.execute(api_keys.insert().values(id=str(uuid4()),token_hash=token_hash,
                tenant_id=principal.tenant_id,user_id=principal.actor_id,active=True,label='local-bootstrap',created_at=now()))


class Identity:
    def __init__(self,engine):
        self.engine=engine

    def authenticate(self,secret,kind='key'):
        if not secret or len(secret)>256:
            raise AuthError(401,'Valid credentials required')
        table=api_keys if kind=='key' else sessions
        with self.engine.connect() as connection:
            row=connection.execute(select(users.c.tenant_id,users.c.id,users.c.role).select_from(
                table.join(users,and_(table.c.tenant_id==users.c.tenant_id,table.c.user_id==users.c.id))
                .join(organizations,organizations.c.id==users.c.tenant_id)).where(
                table.c.token_hash==digest(secret),table.c.active.is_(True),users.c.active.is_(True),
                organizations.c.active.is_(True),or_(table.c.expires_at.is_(None),table.c.expires_at>now()),
            )).mappings().first()
        if row is None:
            raise AuthError(401,'Valid credentials required')
        return Principal(row['tenant_id'],row['id'],row['role'])

    def login(self,tenant,username,password,peer):
        login_key=digest(f'{tenant}\n{username}\n{peer}')
        outcome=None
        with self.engine.begin() as connection:
            failures=connection.scalar(select(func.count()).select_from(login_failures).where(
                login_failures.c.login_key==login_key,login_failures.c.created_at>now()-timedelta(minutes=15)))
            if failures>=5:
                raise AuthError(429,'Too many failed logins; retry later')
            row=connection.execute(select(users).join(organizations,users.c.tenant_id==organizations.c.id).where(
                users.c.tenant_id==tenant,users.c.username==username,organizations.c.active.is_(True),
            )).mappings().first()
            try:
                valid=passwords.verify(password,row['password_hash'] if row and row['password_hash'] else dummy_hash)
            except Exception:
                valid=False
            if not row or not valid or not row['active'] or not row['password_hash']:
                connection.execute(login_failures.insert().values(id=str(uuid4()),login_key=login_key,created_at=now()))
                event(connection,tenant,'anonymous','login_failed')
            else:
                token=secrets.token_urlsafe(40)
                expires=now()+timedelta(hours=8)
                connection.execute(sessions.insert().values(id=str(uuid4()),token_hash=digest(token),
                    tenant_id=tenant,user_id=row['id'],active=True,expires_at=expires,created_at=now()))
                event(connection,tenant,row['id'],'login')
                outcome={'access_token':token,'token_type':'bearer','expires_at':expires}
        if outcome is None:
            raise AuthError(401,'Invalid credentials')
        return outcome

    def create_user(self,actor,username,password,role):
        user_id=str(uuid4())
        hashed=passwords.hash(password)
        with self.engine.begin() as connection:
            if connection.execute(select(users.c.id).where(users.c.tenant_id==actor.tenant_id,users.c.username==username)).first():
                raise AuthError(409,'Username already exists')
            connection.execute(users.insert().values(tenant_id=actor.tenant_id,id=user_id,username=username,
                password_hash=hashed,role=role,active=True,created_at=now()))
            event(connection,actor.tenant_id,actor.actor_id,'user_created',user_id)
        return {'id':user_id,'username':username,'role':role,'active':True}

    def update_user(self,actor,user_id,role,active):
        with self.engine.begin() as connection:
            # Serialize changes to administrators within a firm.
            statement=select(organizations).where(organizations.c.id==actor.tenant_id)
            if self.engine.dialect.name=='postgresql':
                statement=statement.with_for_update()
            else:
                connection.execute(organizations.update().where(organizations.c.id==actor.tenant_id).values(active=organizations.c.active))
            connection.execute(statement).one()
            row=connection.execute(select(users).where(users.c.tenant_id==actor.tenant_id,users.c.id==user_id)).mappings().first()
            if row is None:
                raise AuthError(404,'User not found')
            next_role=role if role is not None else row['role']
            next_active=active if active is not None else row['active']
            if row['role']=='admin' and row['active'] and (next_role!='admin' or not next_active):
                admins=connection.scalar(select(func.count()).select_from(users).where(
                    users.c.tenant_id==actor.tenant_id,users.c.active.is_(True),users.c.role=='admin'))
                if admins<=1:
                    raise AuthError(409,'The last active administrator cannot be disabled or demoted')
            connection.execute(users.update().where(users.c.tenant_id==actor.tenant_id,users.c.id==user_id).values(
                role=next_role,active=next_active))
            if not next_active:
                for table in (api_keys,sessions):
                    connection.execute(table.update().where(table.c.tenant_id==actor.tenant_id,table.c.user_id==user_id).values(active=False))
            event(connection,actor.tenant_id,actor.actor_id,'user_updated',user_id)
            return {'id':user_id,'username':row['username'],'role':next_role,'active':next_active}

    def issue_key(self,actor,label):
        token=secrets.token_urlsafe(40)
        key_id=str(uuid4())
        with self.engine.begin() as connection:
            connection.execute(api_keys.insert().values(id=key_id,token_hash=digest(token),tenant_id=actor.tenant_id,
                user_id=actor.actor_id,active=True,label=label,created_at=now()))
            event(connection,actor.tenant_id,actor.actor_id,'key_created',key_id)
        return {'id':key_id,'token':token,'label':label}
