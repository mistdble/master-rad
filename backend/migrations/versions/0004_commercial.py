"""Immutable tenant configuration snapshots, usage reservations and mailbox state."""
from alembic import op
import sqlalchemy as sa
from arm_api.schema_commercial_v1 import define_commercial

revision='0004_commercial'
down_revision='0003_identity'
branch_labels=None
depends_on=None


def upgrade():
    connection=op.get_bind()
    for table in define_commercial(sa.MetaData()):
        table.create(connection,checkfirst=False)
    op.add_column('arm_requests',sa.Column('source',sa.String(20),nullable=False,server_default='manual'))
    op.add_column('arm_requests',sa.Column('source_metadata',sa.JSON()))
    op.add_column('arm_jobs',sa.Column('profile_snapshot',sa.JSON()))


def downgrade():
    op.drop_column('arm_jobs','profile_snapshot')
    op.drop_column('arm_requests','source_metadata')
    op.drop_column('arm_requests','source')
    for table in reversed(define_commercial(sa.MetaData())):
        table.drop(op.get_bind(),checkfirst=False)
