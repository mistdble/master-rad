from datetime import datetime,timezone
from hashlib import sha256
import json
from pathlib import Path

from pydantic import BaseModel,ConfigDict,Field
from typing import Literal
from sqlalchemy import select
from reqproc.config import DomainConfig,load_domain_config
from .identity import AuthError,event
from .storage import config_versions,organizations,tenant_profiles

ROOT=Path(__file__).resolve().parents[2]
TEMPLATE=ROOT/'config/domains/business_email.yaml'


class ProfileUpdate(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_version: int=Field(ge=0)
    document: dict
    reply_language: Literal['sr','en']='sr'
    reply_signature: str=Field(default='',max_length=200)
    draft_mode: Literal['template','ai']='template'
    daily_call_limit: int=Field(default=50,ge=0,le=10000)
    daily_budget_micro_usd: int=Field(default=1000000,ge=0,le=100000000)


def validate_document(document):
    if len(json.dumps(document,ensure_ascii=False))>32000:
        raise AuthError(422,'Configuration is too large')
    if document.get('tools') or document.get('classification_policy'):
        raise AuthError(422,'External reference tools are not accepted through tenant configuration')
    if not isinstance(document.get('baseline',{}),dict):
        raise AuthError(422,'Invalid baseline configuration')
    if document.get('baseline',{}).get('entity_patterns'):
        raise AuthError(422,'Custom regular expressions are not accepted')
    trusted=load_domain_config(TEMPLATE).prompts
    document={**document,'tools':[],'prompts':trusted}
    try:
        config=DomainConfig.model_validate(document)
    except Exception:
        raise AuthError(422,'Invalid domain configuration') from None
    if not 1<=config.max_input_chars<=4000 or len(config.fields)>20 or len(config.enums.categories)>15:
        raise AuthError(422,'Configuration limits exceeded')
    return config.model_dump(mode='json')


def profile_for(connection,tenant_id):
    row=connection.execute(select(tenant_profiles).where(tenant_profiles.c.tenant_id==tenant_id)).mappings().first()
    return dict(row) if row else None


def runtime_config(snapshot):
    document=snapshot['document']
    digest=sha256(json.dumps(document,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    config=DomainConfig.model_validate(document)
    # Dynamic schema cache in the thesis core is keyed by domain/version.
    config.version=f'{config.version}+{digest[:16]}'
    config.base_dir=ROOT
    return config


def update_profile(engine,actor,payload):
    document=validate_document(payload.document)
    snapshot={**payload.model_dump(exclude={'expected_version','document'}),'document':document}
    config_hash=sha256(json.dumps(snapshot,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    with engine.begin() as connection:
        statement=select(organizations).where(organizations.c.id==actor.tenant_id)
        if engine.dialect.name=='postgresql':
            statement=statement.with_for_update()
        else:
            connection.execute(organizations.update().where(organizations.c.id==actor.tenant_id).values(active=organizations.c.active))
        connection.execute(statement).one()
        previous=profile_for(connection,actor.tenant_id)
        version=previous['version'] if previous else 0
        if version!=payload.expected_version:
            raise AuthError(409,'Configuration changed; reload before updating')
        next_version=version+1
        values=dict(tenant_id=actor.tenant_id,version=next_version,snapshot=snapshot,config_hash=config_hash,
                    created_by=actor.actor_id,created_at=datetime.now(timezone.utc))
        connection.execute(config_versions.insert().values(**values))
        if previous:
            connection.execute(tenant_profiles.update().where(tenant_profiles.c.tenant_id==actor.tenant_id,
                tenant_profiles.c.version==version).values(**values))
        else:
            connection.execute(tenant_profiles.insert().values(**values))
        event(connection,actor.tenant_id,actor.actor_id,'configuration_updated',str(next_version))
    return {'version':next_version,'config_hash':config_hash,'snapshot':snapshot}
