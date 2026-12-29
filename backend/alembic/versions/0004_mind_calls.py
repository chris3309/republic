"""whether a model worked on a question that was given up

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-30 09:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0004'
down_revision: str | None = '0003'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table('cognition_records') as table:
        table.add_column(sa.Column('called', sa.Boolean(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('cognition_records') as table:
        table.drop_column('called')
