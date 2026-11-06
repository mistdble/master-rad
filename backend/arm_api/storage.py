from sqlalchemy import (
    CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, JSON, MetaData, String, Table, Text,
    UniqueConstraint, create_engine, event,
)
from sqlalchemy.engine import make_url
from .schema_identity_v1 import define_identity
from .schema_commercial_v1 import define_commercial

metadata = MetaData()
define_identity(metadata)
organizations = metadata.tables['arm_organizations']
users = metadata.tables['arm_users']
api_keys = metadata.tables['arm_api_keys']
sessions = metadata.tables['arm_sessions']
security_events = metadata.tables['arm_security_events']
login_failures = metadata.tables['arm_login_failures']
define_commercial(metadata)
tenant_profiles=metadata.tables['arm_tenant_profiles']
config_versions=metadata.tables['arm_config_versions']
ai_days=metadata.tables['arm_ai_days']
ai_calls=metadata.tables['arm_ai_calls']
workers=metadata.tables['arm_workers']
mail_checkpoints=metadata.tables['arm_mail_checkpoints']
requests = Table(
    "arm_requests", metadata,
    Column("id", String(36), primary_key=True),
    Column("tenant_id", String(100), nullable=False, index=True),
    Column("external_id", String(200), nullable=False),
    Column("payload_hash", String(64), nullable=False),
    Column("subject", String(300), nullable=False),
    Column("text", Text, nullable=False),
    Column('source',String(20),nullable=False,server_default='manual'),
    Column('source_metadata',JSON),
    Column("status", String(30), nullable=False),
    Column("version", Integer, nullable=False),
    Column("result", JSON),
    Column("draft", Text),
    Column("draft_kind", String(30)),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40), nullable=False),
    UniqueConstraint("tenant_id", "external_id", name="uq_arm_tenant_external"),
)
audit = Table(
    "arm_audit", metadata,
    Column("id", String(36), primary_key=True),
    Column("request_id", String(36), ForeignKey("arm_requests.id"), nullable=False, index=True),
    Column("tenant_id", String(100), nullable=False),
    Column("actor_id", String(100), nullable=False),
    Column("action", String(40), nullable=False),
    Column("request_version", Integer, nullable=False),
    Column("created_at", String(40), nullable=False),
)

jobs = Table(
    "arm_jobs", metadata,
    Column("id", String(36), primary_key=True),
    Column("request_id", String(36), ForeignKey("arm_requests.id"), nullable=False, unique=True),
    Column("tenant_id", String(100), nullable=False),
    Column("status", String(20), nullable=False),
    Column("generation", Integer, nullable=False),
    Column("attempts", Integer, nullable=False),
    Column("max_attempts", Integer, nullable=False),
    Column("available_at", DateTime(timezone=True), nullable=False),
    Column("lease_token", String(36)),
    Column("lease_owner", String(100)),
    Column("lease_until", DateTime(timezone=True)),
    Column("deadline_at", DateTime(timezone=True)),
    Column("request_version", Integer),
    Column("last_error_code", String(50)),
    Column("processor_mode", String(30), nullable=False),
    Column("config_hash", String(64), nullable=False),
    Column('profile_snapshot',JSON),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("attempts >= 0 AND attempts <= max_attempts", name="ck_arm_job_attempts"),
    CheckConstraint("max_attempts >= 1 AND generation >= 1", name="ck_arm_job_limits"),
    CheckConstraint("status IN ('queued','running','retry_wait','succeeded','dead')", name="ck_arm_job_status"),
)
Index("ix_arm_jobs_ready", jobs.c.status, jobs.c.available_at)
Index("ix_arm_jobs_lease", jobs.c.status, jobs.c.lease_until)


def make_engine(url):
    dialect = make_url(url).get_backend_name()
    kwargs = {"connect_args": {"check_same_thread": False}} if dialect == "sqlite" else {}
    if dialect == "postgresql":
        kwargs = {"connect_args": {"connect_timeout": 5}}
    engine = create_engine(url, pool_pre_ping=True, **kwargs)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def enable_foreign_keys(connection, _):
            connection.execute("PRAGMA foreign_keys=ON")
    return engine
