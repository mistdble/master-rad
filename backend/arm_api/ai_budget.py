"""Reserve before a model call; reservations are never refunded after uncertain calls."""
from datetime import datetime,timezone
import json
import math
from uuid import uuid4

from sqlalchemy import func,select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .job_queue import utc
from .profiles import profile_for
from .storage import ai_calls,ai_days,jobs,organizations

RESERVATION_MICRO_USD=20000
MAX_INPUT_BYTES=60000
MAX_OUTPUT_TOKENS=1200
SUPPORTED_MODELS={'gpt-5-mini','gpt-5-mini-2025-08-07'}


class BudgetExceeded(Exception):
    pass


class LeaseLost(Exception):
    pass


class ModelInputLimit(Exception):
    pass


class BudgetedProvider:
    def __init__(self,provider,engine,claim):
        self.delegate,self.engine,self.claim=provider,engine,claim
        self.name,self.model=provider.name,provider.model
        self.operation='processing'

    def reserve(self,operation):
        tenant=self.claim.job['tenant_id']
        with self.engine.begin() as connection:
            timestamp=utc(connection.scalar(select(func.current_timestamp())))
            lease=connection.execute(select(jobs.c.id).where(jobs.c.id==self.claim.job['id'],
                jobs.c.lease_token==self.claim.job['lease_token'],jobs.c.status=='running',
                jobs.c.lease_until>timestamp,jobs.c.deadline_at>timestamp)).first()
            if lease is None:
                raise LeaseLost()
            active=connection.scalar(select(organizations.c.active).where(organizations.c.id==tenant))
            if not active:
                raise BudgetExceeded()
            profile=profile_for(connection,tenant)
            limits=profile['snapshot'] if profile else {'daily_call_limit':50,'daily_budget_micro_usd':1000000}
            day=timestamp.date().isoformat()
            insert=pg_insert if self.engine.dialect.name=='postgresql' else sqlite_insert
            connection.execute(insert(ai_days).values(tenant_id=tenant,day=day,reserved_calls=0,reserved_micro_usd=0)
                .on_conflict_do_nothing(index_elements=['tenant_id','day']))
            updated=connection.execute(ai_days.update().where(ai_days.c.tenant_id==tenant,ai_days.c.day==day,
                ai_days.c.reserved_calls<limits['daily_call_limit'],
                ai_days.c.reserved_micro_usd+RESERVATION_MICRO_USD<=limits['daily_budget_micro_usd'])
                .values(reserved_calls=ai_days.c.reserved_calls+1,
                        reserved_micro_usd=ai_days.c.reserved_micro_usd+RESERVATION_MICRO_USD))
            if updated.rowcount!=1:
                raise BudgetExceeded()
            call_id=str(uuid4())
            connection.execute(ai_calls.insert().values(id=call_id,tenant_id=tenant,job_id=self.claim.job['id'],
                model=self.model,operation=operation,reserved_micro_usd=RESERVATION_MICRO_USD,created_at=timestamp))
            return call_id

    def complete(self,method,kwargs):
        schema=kwargs.get('schema')
        payload={'instructions':kwargs['instructions'],'user':kwargs['user'],
                 'schema':schema.model_json_schema() if schema else {}}
        if len(json.dumps(payload,ensure_ascii=False).encode())>MAX_INPUT_BYTES:
            raise ModelInputLimit()
        call_id=self.reserve('draft' if self.operation=='draft' else method)
        response=getattr(self.delegate,method)(**kwargs)
        cached=min(response.tokens_in,response.tokens_cached)
        estimated=None
        if self.model in SUPPORTED_MODELS:
            estimated=math.ceil((response.tokens_in-cached)*0.25+cached*0.025+response.tokens_out*2)
        with self.engine.begin() as connection:
            connection.execute(ai_calls.update().where(ai_calls.c.id==call_id).values(tokens_in=response.tokens_in,
                tokens_out=response.tokens_out,tokens_cached=cached,estimated_micro_usd=estimated,succeeded=response.ok))
        return response

    def complete_structured(self,**kwargs):
        return self.complete('complete_structured',kwargs)

    def complete_text(self,**kwargs):
        return self.complete('complete_text',kwargs)


def bounded_openai_provider():
    from reqproc.llm.openai_provider import OpenAIProvider
    class BoundedOpenAIProvider(OpenAIProvider):
        def _argumenti(self,instructions,user,cache_key):
            args=super()._argumenti(instructions,user,cache_key)
            args.update(store=False,max_output_tokens=MAX_OUTPUT_TOKENS)
            return args
    provider=BoundedOpenAIProvider(timeout_s=30,max_retries=0,reasoning_effort='minimal')
    if provider.model not in SUPPORTED_MODELS:
        raise ValueError('Model requires reviewed pricing and output limits before use')
    return provider
