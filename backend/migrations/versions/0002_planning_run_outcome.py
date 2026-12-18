"""planning run outcome columns

Revision ID: 0002
Revises: 0001
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('planning_runs', sa.Column('plan', postgresql.JSONB(astext_type=sa.Text()), nullable=True))
    op.add_column('planning_runs', sa.Column('plan_status', sa.String(length=16), nullable=True))
    op.add_column('planning_runs', sa.Column('questions', postgresql.JSONB(astext_type=sa.Text()),
                                             server_default='[]', nullable=False))
    op.add_column('planning_runs', sa.Column('warnings', postgresql.JSONB(astext_type=sa.Text()),
                                             server_default='[]', nullable=False))
    op.add_column('planning_runs', sa.Column('reason', sa.String(length=300), nullable=True))


def downgrade() -> None:
    for name in ('reason', 'warnings', 'questions', 'plan_status', 'plan'):
        op.drop_column('planning_runs', name)
