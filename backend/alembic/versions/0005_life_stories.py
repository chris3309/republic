"""life stories: indexes to find one person's money, and written biographies

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-29 12:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0005'
down_revision: str | None = '0004'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index('ix_tx_sim_from', 'transactions', ['simulation_id', 'from_id', 'seq'])
    op.create_index('ix_tx_sim_to', 'transactions', ['simulation_id', 'to_id', 'seq'])
    op.create_table(
        'biographies',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('simulation_id', sa.String(length=36), nullable=False),
        sa.Column('citizen_id', sa.String(length=36), nullable=False),
        sa.Column('tick', sa.Integer(), nullable=False),
        sa.Column('day', sa.Integer(), nullable=False),
        sa.Column('provider', sa.String(length=80), nullable=False),
        sa.Column('timeline_hash', sa.String(length=40), nullable=False),
        sa.Column('text', sa.Text(), nullable=True),
        sa.Column('error', sa.Text(), nullable=True),
        sa.Column('called', sa.Boolean(), nullable=False),
        sa.Column('tokens_in', sa.Integer(), nullable=False),
        sa.Column('tokens_out', sa.Integer(), nullable=False),
        sa.Column('cost_micro_usd', sa.BigInteger(), nullable=False),
        sa.Column('latency_ms', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['simulation_id'], ['simulations.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_biographies_sim_citizen', 'biographies', ['simulation_id', 'citizen_id']
    )


def downgrade() -> None:
    op.drop_index('ix_biographies_sim_citizen', table_name='biographies')
    op.drop_table('biographies')
    op.drop_index('ix_tx_sim_to', table_name='transactions')
    op.drop_index('ix_tx_sim_from', table_name='transactions')
