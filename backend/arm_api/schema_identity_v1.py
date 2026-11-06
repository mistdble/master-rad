"""Frozen identity schema v1, shared with migration 0003. Keep immutable."""
import sqlalchemy as sa


def define_identity(metadata):
    sa.Table('arm_organizations', metadata,
        sa.Column('id',sa.String(100),primary_key=True), sa.Column('name',sa.String(200),nullable=False),
        sa.Column('active',sa.Boolean(),nullable=False), sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    sa.Table('arm_users',metadata,
        sa.Column('tenant_id',sa.String(100),sa.ForeignKey('arm_organizations.id'),primary_key=True),
        sa.Column('id',sa.String(100),primary_key=True), sa.Column('username',sa.String(100),nullable=False),
        sa.Column('password_hash',sa.Text()), sa.Column('role',sa.String(20),nullable=False),
        sa.Column('active',sa.Boolean(),nullable=False), sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),
        sa.UniqueConstraint('tenant_id','username',name='uq_arm_user_name'),
        sa.CheckConstraint("role IN ('admin','operator','viewer')",name='ck_arm_user_role'))
    for name in ('arm_api_keys','arm_sessions'):
        columns=[sa.Column('id',sa.String(36),primary_key=True),sa.Column('token_hash',sa.String(64),nullable=False,unique=True),
                 sa.Column('tenant_id',sa.String(100),nullable=False),sa.Column('user_id',sa.String(100),nullable=False),
                 sa.Column('active',sa.Boolean(),nullable=False),sa.Column('expires_at',sa.DateTime(timezone=True)),
                 sa.Column('created_at',sa.DateTime(timezone=True),nullable=False),
                 sa.ForeignKeyConstraint(['tenant_id','user_id'],['arm_users.tenant_id','arm_users.id'])]
        if name=='arm_api_keys':
            columns.append(sa.Column('label',sa.String(100),nullable=False))
        sa.Table(name,metadata,*columns)
    sa.Table('arm_security_events',metadata,
        sa.Column('id',sa.String(36),primary_key=True),sa.Column('tenant_id',sa.String(100),nullable=False,index=True),
        sa.Column('actor_id',sa.String(100),nullable=False),sa.Column('action',sa.String(50),nullable=False),
        sa.Column('subject_id',sa.String(100)),sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    sa.Table('arm_login_failures',metadata,
        sa.Column('id',sa.String(36),primary_key=True),sa.Column('login_key',sa.String(64),nullable=False),
        sa.Column('created_at',sa.DateTime(timezone=True),nullable=False))
    sa.Index('ix_arm_login_failures_window',metadata.tables['arm_login_failures'].c.login_key,
             metadata.tables['arm_login_failures'].c.created_at)
    return metadata
