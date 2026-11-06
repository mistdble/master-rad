"""Frozen schema for configuration, usage and connector state (migration 0004)."""
import sqlalchemy as sa

TABLE_NAMES=('arm_tenant_profiles','arm_config_versions','arm_ai_days','arm_ai_calls','arm_workers','arm_mail_checkpoints')


def define_commercial(metadata):
    if 'arm_organizations' not in metadata.tables:
        sa.Table('arm_organizations',metadata,sa.Column('id',sa.String(100),primary_key=True))
    for name in ('arm_tenant_profiles','arm_config_versions'):
        columns=[sa.Column('tenant_id',sa.String(100),sa.ForeignKey('arm_organizations.id'),primary_key=True),
                 sa.Column('version',sa.Integer(),primary_key=name=='arm_config_versions',nullable=False),
                 sa.Column('snapshot',sa.JSON(),nullable=False),sa.Column('config_hash',sa.String(64),nullable=False),
                 sa.Column('created_by',sa.String(100),nullable=False),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False)]
        sa.Table(name,metadata,*columns)
    sa.Table('arm_ai_days',metadata,
        sa.Column('tenant_id',sa.String(100),sa.ForeignKey('arm_organizations.id'),primary_key=True),
        sa.Column('day',sa.String(10),primary_key=True),sa.Column('reserved_calls',sa.Integer(),nullable=False),
        sa.Column('reserved_micro_usd',sa.BigInteger(),nullable=False))
    sa.Table('arm_ai_calls',metadata,
        sa.Column('id',sa.String(36),primary_key=True),sa.Column('tenant_id',sa.String(100),nullable=False,index=True),
        sa.Column('job_id',sa.String(36),nullable=False),sa.Column('model',sa.String(100),nullable=False),
        sa.Column('operation',sa.String(30),nullable=False),sa.Column('reserved_micro_usd',sa.BigInteger(),nullable=False),
        sa.Column('tokens_in',sa.Integer()),sa.Column('tokens_out',sa.Integer()),sa.Column('tokens_cached',sa.Integer()),
        sa.Column('estimated_micro_usd',sa.BigInteger()),sa.Column('succeeded',sa.Boolean()),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    sa.Table('arm_workers',metadata,
        sa.Column('id',sa.String(100),primary_key=True),sa.Column('status',sa.String(20),nullable=False),
        sa.Column('last_seen',sa.DateTime(timezone=True),nullable=False))
    sa.Table('arm_mail_checkpoints',metadata,
        sa.Column('tenant_id',sa.String(100),sa.ForeignKey('arm_organizations.id'),primary_key=True),
        sa.Column('mailbox',sa.String(320),primary_key=True),sa.Column('cursor',sa.Text()),
        sa.Column('version',sa.Integer(),nullable=False),sa.Column('updated_at',sa.DateTime(timezone=True),nullable=False))
    return [metadata.tables[name] for name in TABLE_NAMES]
