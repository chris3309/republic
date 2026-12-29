"""mind decisions: who settled a decision, why, when it was asked and how long it took

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-29 22:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0003'
down_revision: str | None = '0002'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Batch mode rebuilds the table on SQLite, which cannot alter every column.
    with op.batch_alter_table('cognition_records') as table:
        table.add_column(sa.Column('decided_by', sa.String(length=16), nullable=True))
        table.add_column(sa.Column('reason', sa.String(length=24), nullable=True))
        table.add_column(sa.Column('asked_tick', sa.Integer(), nullable=True))
        table.add_column(
            sa.Column('latency_ms', sa.Integer(), nullable=False, server_default='0')
        )


def downgrade() -> None:
    with op.batch_alter_table('cognition_records') as table:
        table.drop_column('latency_ms')
        table.drop_column('asked_tick')
        table.drop_column('reason')
        table.drop_column('decided_by')
