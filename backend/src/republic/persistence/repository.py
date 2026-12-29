"""Database access: engine setup and a small repository API.

The engine (simulation) never imports this module. The API layer buffers
events, transactions and metrics from a running simulation and flushes them
here in batches.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager

from sqlalchemy import Engine, create_engine, delete, func, insert, select
from sqlalchemy.orm import Session, sessionmaker

from republic.cognition.service import CognitionRecord
from republic.economy.ledger import Transaction
from republic.events.models import Event
from republic.persistence.models import (
    Base,
    CognitionRow,
    EventActorRow,
    EventRow,
    MetricRow,
    SimulationRow,
    SnapshotRow,
    TransactionRow,
)
from republic.simulation.config import SimulationConfig


def make_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        return create_engine(url, connect_args={"check_same_thread": False})
    return create_engine(url, pool_pre_ping=True)


def create_schema(engine: Engine) -> None:
    """Create tables directly (tests, SQLite). Production uses Alembic."""
    Base.metadata.create_all(engine)


class Repository:
    def __init__(self, engine: Engine) -> None:
        self.engine = engine
        self._sessions = sessionmaker(engine, expire_on_commit=False)

    @contextmanager
    def session(self) -> Iterator[Session]:
        with self._sessions() as s, s.begin():
            yield s

    # -- simulations -------------------------------------------------------------
    def create_simulation(
        self,
        sim_id: str,
        config: SimulationConfig,
        parent_id: str | None = None,
        parent_tick: int | None = None,
    ) -> None:
        with self.session() as s:
            s.add(
                SimulationRow(
                    id=sim_id,
                    name=config.name,
                    seed=config.seed,
                    config=config.model_dump(mode="json"),
                    parent_id=parent_id,
                    parent_tick=parent_tick,
                )
            )

    def list_simulations(self) -> list[SimulationRow]:
        with self.session() as s:
            return list(s.scalars(select(SimulationRow).order_by(SimulationRow.created_at)))

    def get_simulation(self, sim_id: str) -> SimulationRow | None:
        with self.session() as s:
            return s.get(SimulationRow, sim_id)

    def update_simulation(self, sim_id: str, *, status: str, speed: float, tick: int) -> None:
        with self.session() as s:
            row = s.get(SimulationRow, sim_id)
            if row is not None:
                row.status = status
                row.speed = speed
                row.current_tick = tick

    def delete_simulation(self, sim_id: str) -> None:
        with self.session() as s:
            for model in (
                EventActorRow,
                EventRow,
                TransactionRow,
                MetricRow,
                CognitionRow,
                SnapshotRow,
            ):
                s.execute(delete(model).where(model.simulation_id == sim_id))
            s.execute(delete(SimulationRow).where(SimulationRow.id == sim_id))

    # -- snapshots -----------------------------------------------------------------
    def save_snapshot(self, sim_id: str, tick: int, state_json: str, label: str = "auto") -> int:
        with self.session() as s:
            row = SnapshotRow(simulation_id=sim_id, tick=tick, label=label, state=state_json)
            s.add(row)
            s.flush()
            return row.id

    def latest_snapshot(self, sim_id: str) -> SnapshotRow | None:
        with self.session() as s:
            stmt = (
                select(SnapshotRow)
                .where(SnapshotRow.simulation_id == sim_id)
                .order_by(SnapshotRow.tick.desc(), SnapshotRow.id.desc())
                .limit(1)
            )
            return s.scalars(stmt).first()

    def get_snapshot(self, snapshot_id: int) -> SnapshotRow | None:
        with self.session() as s:
            return s.get(SnapshotRow, snapshot_id)

    def list_snapshots(self, sim_id: str) -> list[tuple[int, int, str]]:
        with self.session() as s:
            stmt = (
                select(SnapshotRow.id, SnapshotRow.tick, SnapshotRow.label)
                .where(SnapshotRow.simulation_id == sim_id)
                .order_by(SnapshotRow.tick)
            )
            return [(r[0], r[1], r[2]) for r in s.execute(stmt)]

    def rewind(
        self, sim_id: str, tick: int, *, next_event: int, next_tx: int, status: str, speed: float
    ) -> None:
        """Restore the cursor and trim history together, keeping pre-step genesis at tick 0."""
        with self.session() as s:
            row = s.get(SimulationRow, sim_id)
            if row is None:
                raise KeyError(sim_id)
            row.status, row.current_tick, row.speed = status, tick, speed
            for stream in (EventActorRow, EventRow):
                s.execute(
                    delete(stream).where(stream.simulation_id == sim_id, stream.seq >= next_event)
                )
            s.execute(
                delete(TransactionRow).where(
                    TransactionRow.simulation_id == sim_id, TransactionRow.seq >= next_tx
                )
            )
            for model in (MetricRow, CognitionRow):
                s.execute(delete(model).where(model.simulation_id == sim_id, model.tick >= tick))
            s.execute(
                delete(SnapshotRow).where(
                    SnapshotRow.simulation_id == sim_id, SnapshotRow.tick > tick
                )
            )

    # -- streams -------------------------------------------------------------------
    def write_batch(
        self,
        sim_id: str,
        events: Sequence[Event],
        transactions: Sequence[Transaction],
        metrics: Sequence[dict[str, float]],
        cognition: Sequence[CognitionRecord],
    ) -> None:
        if not (events or transactions or metrics or cognition):
            return
        with self.session() as s:
            s.add_all(
                EventRow(
                    simulation_id=sim_id,
                    seq=e.seq,
                    tick=e.tick,
                    type=e.type.value,
                    category=e.category.value,
                    importance=e.importance,
                    message=e.message,
                    actor_ids=e.actor_ids,
                    location_id=e.location_id,
                    data=e.data,
                )
                for e in events
            )
            # dict.fromkeys keeps each id once, in order (a set would not keep the order).
            actors = [
                {"simulation_id": sim_id, "actor_id": actor, "seq": e.seq}
                for e in events
                for actor in dict.fromkeys(e.actor_ids)
            ]
            if actors:
                s.flush()  # the events first: these rows refer to them
                s.execute(insert(EventActorRow), actors)
            s.add_all(
                TransactionRow(
                    simulation_id=sim_id,
                    seq=t.seq,
                    tick=t.tick,
                    resource=t.resource,
                    amount=t.amount,
                    from_id=t.from_id,
                    to_id=t.to_id,
                    reason=t.reason,
                )
                for t in transactions
            )
            for m in metrics:
                s.merge(MetricRow(simulation_id=sim_id, tick=int(m["tick"]), data=m))
            s.add_all(
                CognitionRow(
                    simulation_id=sim_id,
                    **r.model_dump(exclude={"citizen_id"}),
                    citizen_id=r.citizen_id,
                )
                for r in cognition
            )

    def query_events(
        self,
        sim_id: str,
        *,
        citizen_id: str | None = None,
        types: list[str] | None = None,
        since_tick: int | None = None,
        until_tick: int | None = None,
        min_importance: float = 0.0,
        limit: int = 200,
    ) -> list[EventRow]:
        """The latest events that match, newest first."""
        with self.session() as s:
            if citizen_id is None:
                stmt = select(EventRow).where(EventRow.simulation_id == sim_id)
                latest_first = EventRow.seq.desc()
            else:
                stmt = (
                    select(EventRow)
                    .join(
                        EventActorRow,
                        (EventActorRow.simulation_id == EventRow.simulation_id)
                        & (EventActorRow.seq == EventRow.seq),
                    )
                    .where(
                        EventActorRow.simulation_id == sim_id, EventActorRow.actor_id == citizen_id
                    )
                )
                # Order by the actor's rows: their index is already in this order.
                latest_first = EventActorRow.seq.desc()
            if types:
                stmt = stmt.where(EventRow.type.in_(types))
            if since_tick is not None:
                stmt = stmt.where(EventRow.tick >= since_tick)
            if until_tick is not None:
                stmt = stmt.where(EventRow.tick <= until_tick)
            if min_importance > 0:
                stmt = stmt.where(EventRow.importance >= min_importance)
            return list(s.scalars(stmt.order_by(latest_first).limit(limit)))

    def metrics_history(self, sim_id: str, limit: int = 2000) -> list[dict[str, float]]:
        with self.session() as s:
            stmt = (
                select(MetricRow.data)
                .where(MetricRow.simulation_id == sim_id)
                .order_by(MetricRow.tick.desc())
                .limit(limit)
            )
            rows = [dict(r) for r in s.scalars(stmt)]
        rows.reverse()
        return rows

    def count_events(self, sim_id: str) -> int:
        with self.session() as s:
            stmt = (
                select(func.count()).select_from(EventRow).where(EventRow.simulation_id == sim_id)
            )
            return int(s.scalar(stmt) or 0)
