from contextlib import asynccontextmanager
from datetime import datetime, timezone
from hashlib import sha256
import json
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, HTTPException, Query, Security
from fastapi.security import APIKeyHeader,HTTPAuthorizationCredentials,HTTPBearer
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import insert, select, update
from sqlalchemy.exc import IntegrityError

from reqproc.config import load_domain_config
from .job_queue import JobQueue, QueueConflict, config_digest, utc
from .settings import Principal, Settings
from .storage import audit, jobs, make_engine, requests
from .migrations import require_current_schema
from .identity import AuthError,Identity
from .identity_routes import install_identity_routes
from .profile_routes import install_profile_routes
from .profiles import profile_for


def now():
    return datetime.now(timezone.utc).isoformat()


class Intake(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: str = Field(min_length=1, max_length=200)
    subject: str = Field(default="", max_length=300)
    text: str = Field(min_length=1, max_length=20_000)

    @field_validator("external_id", "text")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Value must contain text")
        return value


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    decision: Literal["revise", "approve"]
    draft: str = Field(min_length=1, max_length=10_000)

    @field_validator("draft")
    @classmethod
    def nonblank(cls, value):
        if not value.strip():
            raise ValueError("Draft must contain text")
        return value


class RequestView(BaseModel):
    id: str
    external_id: str
    subject: str
    text: str
    source: str
    source_metadata: dict|None
    status: str
    version: int
    result: dict | None
    draft: str | None
    draft_kind: str | None
    created_at: str
    updated_at: str


class AuditView(BaseModel):
    id: str
    action: str
    actor_id: str
    request_version: int
    created_at: str


class JobView(BaseModel):
    status: str
    generation: int
    attempts: int
    max_attempts: int
    available_at: datetime
    lease_until: datetime | None
    deadline_at: datetime | None
    last_error_code: str | None

    @field_validator("available_at", "lease_until", "deadline_at")
    @classmethod
    def normalize_utc(cls, value):
        return utc(value) if value is not None else None


def create_app(settings: Settings | None = None):
    settings = settings or Settings.from_env()
    config = load_domain_config(settings.domain_path)
    engine = make_engine(settings.database_url)
    queue = JobQueue(engine, settings, config_digest(settings.domain_path))
    identity=Identity(engine)

    @asynccontextmanager
    async def lifespan(app):
        try:
            require_current_schema(engine)
            yield
        finally:
            engine.dispose()

    app = FastAPI(title="AI Request Manager — development API", version="0.4.0", lifespan=lifespan)
    key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
    bearer_header=HTTPBearer(auto_error=False)

    @app.exception_handler(AuthError)
    async def auth_error(request,error):
        return JSONResponse(status_code=error.status,content={'detail':error.message},
                            headers={'WWW-Authenticate':'Bearer'} if error.status==401 else None)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request,error):
        # Never echo password/token or mailbox contents from invalid payloads.
        return JSONResponse(status_code=422,content={'detail':[
            {'loc':list(item['loc']),'type':item['type'],'msg':'Invalid request value'} for item in error.errors()]})

    def authenticate(key: Annotated[str | None, Security(key_header)] = None,
                     bearer: Annotated[HTTPAuthorizationCredentials|None,Security(bearer_header)]=None):
        if bool(key)==bool(bearer):
            raise AuthError(401,'Supply one valid API key or bearer session')
        return identity.authenticate(key if key else bearer.credentials,'key' if key else 'session')

    Actor = Annotated[Principal, Depends(authenticate)]
    def write_access(actor: Actor):
        if actor.role not in {'operator','admin'}:
            raise AuthError(403,'Operator permission required')
        return actor
    Writer=Annotated[Principal,Depends(write_access)]
    admin_access=install_identity_routes(app,identity,authenticate)
    install_profile_routes(app,engine,authenticate,admin_access,settings)

    def find(connection, request_id, actor):
        row = connection.execute(select(requests).where(
            requests.c.id == str(request_id), requests.c.tenant_id == actor.tenant_id,
        )).mappings().first()
        if row is None:
            raise HTTPException(404, "Request not found")
        return dict(row)

    def log(connection, row, actor, action):
        connection.execute(insert(audit).values(
            id=str(uuid4()), request_id=row["id"], tenant_id=actor.tenant_id,
            actor_id=actor.actor_id, action=action, request_version=row["version"], created_at=now(),
        ))

    @app.get("/health")
    def health():
        with engine.connect() as connection:
            connection.execute(select(1))
        return {"status": "ok", "processor": settings.processor, "domain": config.domain}

    @app.post("/v1/requests", response_model=RequestView, status_code=201)
    def receive(payload: Intake, actor: Writer):
        combined = f"{payload.subject}\n{payload.text}" if payload.subject else payload.text
        with engine.connect() as connection:
            profile=profile_for(connection,actor.tenant_id)
        max_chars=profile['snapshot']['document']['max_input_chars'] if profile else config.max_input_chars
        # Reject before storing or constructing an LLM provider.
        if len(combined) > max_chars:
            raise HTTPException(413, f"Input exceeds domain limit ({max_chars} characters)")
        digest = sha256(json.dumps(payload.model_dump(), ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        row = dict(
            id=str(uuid4()), tenant_id=actor.tenant_id, external_id=payload.external_id,
            payload_hash=digest, subject=payload.subject, text=payload.text,
            status="received", version=1, result=None, draft=None, draft_kind=None,
            source='manual',source_metadata=None,
            created_at=now(), updated_at=now(),
        )
        try:
            with engine.begin() as connection:
                connection.execute(insert(requests).values(**row))
                log(connection, row, actor, "received")
        except IntegrityError:
            with engine.connect() as connection:
                existing = connection.execute(select(requests).where(
                    requests.c.tenant_id == actor.tenant_id,
                    requests.c.external_id == payload.external_id,
                )).mappings().first()
                if existing is None or existing["payload_hash"] != digest:
                    raise HTTPException(409, "External ID already exists with different content") from None
                row = dict(existing)
        return row

    @app.get("/v1/requests", response_model=list[RequestView])
    def list_requests(actor: Actor, limit: Annotated[int, Query(ge=1, le=100)] = 25,
                      offset: Annotated[int, Query(ge=0)] = 0):
        with engine.connect() as connection:
            return connection.execute(select(requests).where(
                requests.c.tenant_id == actor.tenant_id,
            ).order_by(requests.c.created_at, requests.c.id).limit(limit).offset(offset)).mappings().all()

    @app.get("/v1/requests/{request_id}", response_model=RequestView)
    def detail(request_id: UUID, actor: Actor):
        with engine.connect() as connection:
            return find(connection, request_id, actor)

    @app.get("/v1/requests/{request_id}/audit", response_model=list[AuditView])
    def history(request_id: UUID, actor: Actor):
        with engine.connect() as connection:
            find(connection, request_id, actor)
            return connection.execute(select(audit).where(
                audit.c.request_id == str(request_id), audit.c.tenant_id == actor.tenant_id,
            ).order_by(audit.c.request_version, audit.c.created_at)).mappings().all()

    @app.get("/v1/requests/{request_id}/job", response_model=JobView)
    def job_detail(request_id: UUID, actor: Actor):
        with engine.connect() as connection:
            find(connection, request_id, actor)
            row = connection.execute(select(jobs).where(
                jobs.c.request_id == str(request_id), jobs.c.tenant_id == actor.tenant_id,
            )).mappings().first()
            if row is None:
                raise HTTPException(404, "Job not queued")
            return row

    @app.post("/v1/requests/{request_id}/process", response_model=RequestView, status_code=202)
    def process(request_id: UUID, actor: Writer):
        with engine.begin() as connection:
            row = find(connection, request_id, actor)
            try:
                return queue.enqueue(connection, row, actor)
            except QueueConflict as error:
                raise HTTPException(409, str(error)) from None

    @app.post("/v1/requests/{request_id}/review", response_model=RequestView)
    def review(request_id: UUID, payload: Review, actor: Writer):
        with engine.begin() as connection:
            row = find(connection, request_id, actor)
            if row["status"] != "awaiting_review" or row["version"] != payload.expected_version:
                raise HTTPException(409, "Review requires the current awaiting-review version")
            changed = connection.execute(update(requests).where(
                requests.c.id == row["id"], requests.c.tenant_id == actor.tenant_id,
                requests.c.version == payload.expected_version, requests.c.status == "awaiting_review",
            ).values(
                draft=payload.draft, draft_kind="operator_reviewed",
                status="approved" if payload.decision == "approve" else "awaiting_review",
                version=row["version"] + 1, updated_at=now(),
            ))
            if changed.rowcount != 1:
                raise HTTPException(409, "Request changed; reload before review")
            row = find(connection, request_id, actor)
            log(connection, row, actor, "approved" if payload.decision == "approve" else "draft_revised")
            return row

    return app
