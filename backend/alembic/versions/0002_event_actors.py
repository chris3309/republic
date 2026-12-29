"""event actors: who took part in each event, one row each

Fills the new table from the events already recorded. There is no new index on
events (simulation_id, seq): the table's primary key already is one.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-29 20:00:00.000000
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0002'
down_revision: str | None = '0001'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Each database has its own way to turn a JSON list into rows.
BACKFILL = {
    'postgresql': """
        INSERT INTO event_actors (simulation_id, actor_id, seq)
        SELECT DISTINCT e.simulation_id, a.id, e.seq
        FROM events e CROSS JOIN LATERAL jsonb_array_elements_text(e.actor_ids) AS a(id)
    """,
    'sqlite': """
        INSERT INTO event_actors (simulation_id, actor_id, seq)
        SELECT DISTINCT e.simulation_id, a.value, e.seq
        FROM events e, json_each(e.actor_ids) AS a
    """,
}


def upgrade() -> None:
    op.create_table(
        'event_actors',
        sa.Column('simulation_id', sa.String(length=36), nullable=False),
        sa.Column('actor_id', sa.String(length=64), nullable=False),
        sa.Column('seq', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(
            ['simulation_id', 'seq'], ['events.simulation_id', 'events.seq'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('simulation_id', 'actor_id', 'seq'),
    )
    op.execute(BACKFILL[op.get_bind().dialect.name])
    op.create_index('ix_event_actors_event', 'event_actors', ['simulation_id', 'seq'])


def downgrade() -> None:
    op.drop_index('ix_event_actors_event', table_name='event_actors')
    op.drop_table('event_actors')
