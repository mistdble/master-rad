from datetime import datetime,timedelta,timezone
from typing import Annotated
from fastapi import Depends
from fastapi.responses import JSONResponse
from sqlalchemy import func,select
from sqlalchemy.exc import SQLAlchemyError

from reqproc.config import load_domain_config
from .identity import AuthError
from .profiles import ProfileUpdate,TEMPLATE,profile_for,update_profile
from .settings import Principal
from .storage import ai_calls,ai_days,jobs,requests,workers


def install_profile_routes(app,engine,authenticate,administrator,settings):
    Actor=Annotated[Principal,Depends(authenticate)]
    Admin=Annotated[Principal,Depends(administrator)]

    @app.get('/v1/configuration/template')
    def template(actor: Actor):
        return load_domain_config(TEMPLATE).model_dump(mode='json')

    @app.get('/v1/configuration')
    def configuration(actor: Actor):
        with engine.connect() as connection:
            profile=profile_for(connection,actor.tenant_id)
            return profile if profile else {'version':0,'snapshot':None}

    @app.put('/v1/configuration')
    def configure(payload: ProfileUpdate,actor: Admin):
        if payload.draft_mode=='ai' and settings.processor!='openai':
            raise AuthError(409,'AI mode must be explicitly enabled on the server')
        return update_profile(engine,actor,payload)

    @app.get('/v1/usage')
    def usage(actor: Admin):
        today=datetime.now(timezone.utc).date().isoformat()
        with engine.connect() as connection:
            day=connection.execute(select(ai_days).where(ai_days.c.tenant_id==actor.tenant_id,ai_days.c.day==today)).mappings().first()
            records=connection.execute(select(func.coalesce(func.sum(ai_calls.c.tokens_in),0).label('tokens_in'),
                func.coalesce(func.sum(ai_calls.c.tokens_out),0).label('tokens_out'),
                func.coalesce(func.sum(ai_calls.c.estimated_micro_usd),0).label('estimated_micro_usd'))
                .where(ai_calls.c.tenant_id==actor.tenant_id,
                       ai_calls.c.created_at>=datetime.now(timezone.utc).replace(hour=0,minute=0,second=0,microsecond=0))).mappings().one()
            return {'day':today,'reserved_calls':day['reserved_calls'] if day else 0,
                    'reserved_micro_usd':day['reserved_micro_usd'] if day else 0,**dict(records)}

    @app.get('/v1/metrics')
    def metrics(actor: Admin):
        with engine.connect() as connection:
            request_counts=dict(connection.execute(select(requests.c.status,func.count()).where(requests.c.tenant_id==actor.tenant_id)
                .group_by(requests.c.status)).all())
            job_counts=dict(connection.execute(select(jobs.c.status,func.count()).where(jobs.c.tenant_id==actor.tenant_id)
                .group_by(jobs.c.status)).all())
            return {'requests':request_counts,'jobs':job_counts}

    @app.get('/ready')
    def ready():
        try:
            with engine.connect() as connection:
                active=connection.scalar(select(func.count()).select_from(workers).where(
                    workers.c.status.in_(['idle','busy']),workers.c.last_seen>datetime.now(timezone.utc)-timedelta(seconds=90)))
            return JSONResponse(status_code=200 if active else 503,
                                content={'database':'ok','worker':'recent_heartbeat' if active else 'unavailable'})
        except SQLAlchemyError:
            return JSONResponse(status_code=503,content={'database':'unavailable','worker':'unknown'})
