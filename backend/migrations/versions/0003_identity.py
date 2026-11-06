"""Organizations, users, revocable credentials and login sessions."""
from datetime import datetime,timezone
from alembic import op
import sqlalchemy as sa
from arm_api.schema_identity_v1 import define_identity

revision='0003_identity'
down_revision='0002_job_queue'
branch_labels=None
depends_on=None


def upgrade():
    connection=op.get_bind()
    frozen=define_identity(sa.MetaData())
    frozen.create_all(connection,checkfirst=False)
    for tenant in connection.execute(sa.text('SELECT DISTINCT tenant_id FROM arm_requests')).scalars():
        connection.execute(frozen.tables['arm_organizations'].insert().values(
            id=tenant,name=tenant,active=True,created_at=datetime.now(timezone.utc)))


def downgrade():
    define_identity(sa.MetaData()).drop_all(op.get_bind(),checkfirst=False)
