"""traveller experiences

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'travel_experiences',
        sa.Column('id', sa.Uuid(), nullable=False),
        sa.Column('user_id', sa.Uuid(), nullable=False),
        sa.Column('destination', sa.String(length=120), nullable=False),
        sa.Column('destination_key', sa.String(length=120), nullable=False),
        sa.Column('title', sa.String(length=120), nullable=False),
        sa.Column('body', sa.Text(), nullable=False),
        sa.Column('rating', sa.Integer(), nullable=False),
        sa.Column('visited_on', sa.String(length=7), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint('rating BETWEEN 1 AND 5', name=op.f('ck_travel_experiences_rating')),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], name=op.f('fk_travel_experiences_user_id_users'),
                                ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id', name=op.f('pk_travel_experiences')),
    )
    op.create_index(op.f('ix_travel_experiences_user_id'), 'travel_experiences', ['user_id'])
    op.create_index('ix_travel_experiences_destination_key_created_at', 'travel_experiences',
                    ['destination_key', 'created_at'])


def downgrade() -> None:
    op.drop_index('ix_travel_experiences_destination_key_created_at', table_name='travel_experiences')
    op.drop_index(op.f('ix_travel_experiences_user_id'), table_name='travel_experiences')
    op.drop_table('travel_experiences')
