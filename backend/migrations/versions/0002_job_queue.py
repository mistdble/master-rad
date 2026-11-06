"""Durable processing queue, leases and bounded retries."""
from datetime import datetime, timezone
from uuid import uuid4

from alembic import op
import sqlalchemy as sa

revision = "0002_job_queue"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "arm_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("arm_requests.id"), nullable=False, unique=True),
        sa.Column("tenant_id", sa.String(100), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("generation", sa.Integer(), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lease_token", sa.String(36)),
        sa.Column("lease_owner", sa.String(100)),
        sa.Column("lease_until", sa.DateTime(timezone=True)),
        sa.Column("deadline_at", sa.DateTime(timezone=True)),
        sa.Column("request_version", sa.Integer()),
        sa.Column("last_error_code", sa.String(50)),
        sa.Column("processor_mode", sa.String(30), nullable=False),
        sa.Column("config_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("attempts >= 0 AND attempts <= max_attempts", name="ck_arm_job_attempts"),
        sa.CheckConstraint("max_attempts >= 1 AND generation >= 1", name="ck_arm_job_limits"),
        sa.CheckConstraint("status IN ('queued','running','retry_wait','succeeded','dead')", name="ck_arm_job_status"),
    )
    op.create_index("ix_arm_jobs_ready", "arm_jobs", ["status", "available_at"])
    op.create_index("ix_arm_jobs_lease", "arm_jobs", ["status", "lease_until"])
    # The old synchronous processor had no lease. Preserve these requests for manual retry.
    connection = op.get_bind()
    request_table = sa.table("arm_requests", sa.column("id"), sa.column("tenant_id"),
                            sa.column("status"), sa.column("version"), sa.column("updated_at"))
    audit_table = sa.table("arm_audit", *[sa.column(name) for name in (
        "id", "request_id", "tenant_id", "actor_id", "action", "request_version", "created_at")])
    for row in connection.execute(sa.select(request_table).where(request_table.c.status == "processing")).mappings().all():
        timestamp = datetime.now(timezone.utc).isoformat()
        connection.execute(request_table.update().where(request_table.c.id == row["id"]).values(
            status="failed", version=row["version"] + 1, updated_at=timestamp))
        connection.execute(audit_table.insert().values(
            id=str(uuid4()), request_id=row["id"], tenant_id=row["tenant_id"], actor_id="migration",
            action="legacy_processing_recovered", request_version=row["version"] + 1, created_at=timestamp))


def downgrade():
    connection = op.get_bind()
    active = connection.execute(sa.text(
        "SELECT count(*) FROM arm_jobs WHERE status IN ('queued','running','retry_wait')"
    )).scalar_one()
    if active:
        raise RuntimeError("Cannot downgrade while processing jobs are active")
    op.drop_index("ix_arm_jobs_lease", table_name="arm_jobs")
    op.drop_index("ix_arm_jobs_ready", table_name="arm_jobs")
    op.drop_table("arm_jobs")
