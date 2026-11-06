"""Initial request and audit schema. Snapshot is independent of future model edits."""
from alembic import op
import sqlalchemy as sa

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "arm_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(100), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("subject", sa.String(300), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("result", sa.JSON()),
        sa.Column("draft", sa.Text()),
        sa.Column("draft_kind", sa.String(30)),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("updated_at", sa.String(40), nullable=False),
        sa.UniqueConstraint("tenant_id", "external_id", name="uq_arm_tenant_external"),
    )
    op.create_index("ix_arm_requests_tenant_id", "arm_requests", ["tenant_id"])
    op.create_table(
        "arm_audit",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("request_id", sa.String(36), sa.ForeignKey("arm_requests.id"), nullable=False),
        sa.Column("tenant_id", sa.String(100), nullable=False),
        sa.Column("actor_id", sa.String(100), nullable=False),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("request_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
    )
    op.create_index("ix_arm_audit_request_id", "arm_audit", ["request_id"])


def downgrade():
    op.drop_index("ix_arm_audit_request_id", table_name="arm_audit")
    op.drop_table("arm_audit")
    op.drop_index("ix_arm_requests_tenant_id", table_name="arm_requests")
    op.drop_table("arm_requests")
