from typing import Annotated,Literal
from uuid import UUID

from fastapi import Depends,Request
from pydantic import BaseModel,ConfigDict,Field,SecretStr
from sqlalchemy import select

from .identity import AuthError,digest,event,passwords
from .settings import Principal
from .storage import api_keys,security_events,sessions,users


class Strict(BaseModel):
    model_config=ConfigDict(extra='forbid')


class Login(Strict):
    tenant_id: str=Field(pattern=r'^[A-Za-z0-9_-]{1,100}$')
    username: str=Field(min_length=1,max_length=100)
    password: SecretStr=Field(min_length=1,max_length=1024)


class NewUser(Strict):
    username: str=Field(pattern=r'^[a-z0-9][a-z0-9_.@+-]{2,99}$')
    password: SecretStr=Field(min_length=12,max_length=1024)
    role: Literal['admin','operator','viewer']='operator'


class EditUser(Strict):
    role: Literal['admin','operator','viewer']|None=None
    active: bool|None=None


class NewPassword(Strict):
    password: SecretStr=Field(min_length=12,max_length=1024)


class KeyLabel(Strict):
    label: str=Field(min_length=1,max_length=100)


def install_identity_routes(app,identity,authenticate):
    Actor=Annotated[Principal,Depends(authenticate)]
    def administrator(actor: Actor):
        if actor.role!='admin':
            raise AuthError(403,'Administrator permission required')
        return actor
    Admin=Annotated[Principal,Depends(administrator)]

    @app.post('/v1/auth/login')
    def login(payload: Login,request: Request):
        return identity.login(payload.tenant_id,payload.username.lower(),payload.password.get_secret_value(),
                              request.client.host if request.client else 'unknown')

    @app.get('/v1/auth/me')
    def me(actor: Actor):
        return actor

    @app.post('/v1/auth/logout',status_code=204)
    def logout(request: Request,actor: Actor):
        authorization=request.headers.get('authorization','')
        if not authorization.lower().startswith('bearer '):
            raise AuthError(400,'Logout requires a bearer session')
        with identity.engine.begin() as connection:
            connection.execute(sessions.update().where(sessions.c.token_hash==digest(authorization[7:]),
                sessions.c.tenant_id==actor.tenant_id,sessions.c.user_id==actor.actor_id).values(active=False))
            event(connection,actor.tenant_id,actor.actor_id,'logout')

    @app.get('/v1/users')
    def list_users(actor: Admin):
        with identity.engine.connect() as connection:
            return connection.execute(select(users.c.id,users.c.username,users.c.role,users.c.active).where(
                users.c.tenant_id==actor.tenant_id).order_by(users.c.username)).mappings().all()

    @app.post('/v1/users',status_code=201)
    def create_user(payload: NewUser,actor: Admin):
        return identity.create_user(actor,payload.username,payload.password.get_secret_value(),payload.role)

    @app.patch('/v1/users/{user_id}')
    def edit_user(user_id: str,payload: EditUser,actor: Admin):
        if payload.role is None and payload.active is None:
            raise AuthError(422,'At least one change is required')
        return identity.update_user(actor,user_id,payload.role,payload.active)

    @app.post('/v1/users/{user_id}/password',status_code=204)
    def reset_password(user_id: str,payload: NewPassword,actor: Admin):
        hashed=passwords.hash(payload.password.get_secret_value())
        with identity.engine.begin() as connection:
            changed=connection.execute(users.update().where(users.c.tenant_id==actor.tenant_id,users.c.id==user_id)
                .values(password_hash=hashed))
            if changed.rowcount!=1:
                raise AuthError(404,'User not found')
            for table in (sessions,api_keys):
                connection.execute(table.update().where(table.c.tenant_id==actor.tenant_id,table.c.user_id==user_id).values(active=False))
            event(connection,actor.tenant_id,actor.actor_id,'password_reset',user_id)

    @app.post('/v1/api-keys',status_code=201)
    def issue_key(payload: KeyLabel,actor: Actor):
        return identity.issue_key(actor,payload.label)

    @app.get('/v1/api-keys')
    def list_keys(actor: Actor):
        statement=select(api_keys.c.id,api_keys.c.label,api_keys.c.active,api_keys.c.user_id).where(api_keys.c.tenant_id==actor.tenant_id)
        if actor.role!='admin':
            statement=statement.where(api_keys.c.user_id==actor.actor_id)
        with identity.engine.connect() as connection:
            return connection.execute(statement).mappings().all()

    @app.delete('/v1/api-keys/{key_id}',status_code=204)
    def revoke_key(key_id: UUID,actor: Actor):
        with identity.engine.begin() as connection:
            statement=api_keys.update().where(api_keys.c.id==str(key_id),api_keys.c.tenant_id==actor.tenant_id)
            if actor.role!='admin':
                statement=statement.where(api_keys.c.user_id==actor.actor_id)
            if connection.execute(statement.values(active=False)).rowcount!=1:
                raise AuthError(404,'Key not found')
            event(connection,actor.tenant_id,actor.actor_id,'key_revoked',str(key_id))

    @app.get('/v1/security-audit')
    def security_audit(actor: Admin):
        with identity.engine.connect() as connection:
            return connection.execute(select(security_events).where(security_events.c.tenant_id==actor.tenant_id)
                .order_by(security_events.c.created_at.desc()).limit(100)).mappings().all()

    return administrator
