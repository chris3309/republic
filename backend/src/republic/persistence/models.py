"""Database tables (SQLAlchemy 2.0 typed ORM).

Python notes: `Mapped[int]` annotations declare columns, much like TypeORM
entity fields. `JSON().with_variant(JSONB, "postgresql")` stores JSON as JSONB
on PostgreSQL and as text on SQLite.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JsonType = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class SimulationRow(Base):
    __tablename__ = "simulations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    seed: Mapped[int] = mapped_column(BigInteger)
    config: Mapped[dict[str, Any]] = mapped_column(JsonType)
    status: Mapped[str] = mapped_column(String(20), default="paused")
    speed: Mapped[float] = mapped_column(Float, default=1.0)
    current_tick: Mapped[int] = mapped_column(Integer, default=0)
    parent_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    parent_tick: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class SnapshotRow(Base):
    __tablename__ = "snapshots"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulations.id", ondelete="CASCADE"))
    tick: Mapped[int] = mapped_column(Integer)
    label: Mapped[str] = mapped_column(String(100), default="auto")
    state: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (Index("ix_snapshots_sim_tick", "simulation_id", "tick"),)


class EventRow(Base):
    __tablename__ = "events"

    # The primary key is also the index on (simulation_id, seq) that "latest
    # events first" reads.
    simulation_id: Mapped[str] = mapped_column(
        ForeignKey("simulations.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    tick: Mapped[int] = mapped_column(Integer)
    type: Mapped[str] = mapped_column(String(40))
    category: Mapped[str] = mapped_column(String(20))
    importance: Mapped[float] = mapped_column(Float)
    message: Mapped[str] = mapped_column(Text)
    actor_ids: Mapped[list[str]] = mapped_column(JsonType)
    location_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    data: Mapped[dict[str, Any]] = mapped_column(JsonType)

    __table_args__ = (
        Index("ix_events_sim_tick", "simulation_id", "tick"),
        Index("ix_events_sim_type", "simulation_id", "type"),
    )


class EventActorRow(Base):
    """One row per event and person (or business) in it, so that one citizen's
    events are an index lookup. The same ids as `EventRow.actor_ids`."""

    __tablename__ = "event_actors"

    simulation_id: Mapped[str] = mapped_column(String(36), primary_key=True)
    actor_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)

    __table_args__ = (
        ForeignKeyConstraint(
            ["simulation_id", "seq"],
            ["events.simulation_id", "events.seq"],
            ondelete="CASCADE",
        ),
        # The primary key serves "this actor's latest events". This one finds an
        # event's rows when the event is deleted.
        Index("ix_event_actors_event", "simulation_id", "seq"),
    )


class TransactionRow(Base):
    __tablename__ = "transactions"

    simulation_id: Mapped[str] = mapped_column(
        ForeignKey("simulations.id", ondelete="CASCADE"), primary_key=True
    )
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    tick: Mapped[int] = mapped_column(Integer)
    resource: Mapped[str] = mapped_column(String(30))
    amount: Mapped[int] = mapped_column(BigInteger)
    from_id: Mapped[str] = mapped_column(String(64))
    to_id: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(String(40))

    __table_args__ = (
        Index("ix_tx_sim_tick", "simulation_id", "tick"),
        # One person's money: what they paid, and what they were paid. With `seq`,
        # because SQLite would otherwise rather use the primary key for `seq < n`.
        Index("ix_tx_sim_from", "simulation_id", "from_id", "seq"),
        Index("ix_tx_sim_to", "simulation_id", "to_id", "seq"),
    )


class MetricRow(Base):
    __tablename__ = "metrics"

    simulation_id: Mapped[str] = mapped_column(
        ForeignKey("simulations.id", ondelete="CASCADE"), primary_key=True
    )
    tick: Mapped[int] = mapped_column(Integer, primary_key=True)
    data: Mapped[dict[str, Any]] = mapped_column(JsonType)


class CognitionRow(Base):
    __tablename__ = "cognition_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulations.id", ondelete="CASCADE"))
    tick: Mapped[int] = mapped_column(Integer)
    citizen_id: Mapped[str] = mapped_column(String(36))
    trigger: Mapped[str] = mapped_column(String(40))
    request_hash: Mapped[str] = mapped_column(String(40))
    provider: Mapped[str] = mapped_column(String(40))
    raw_text: Mapped[str] = mapped_column(Text)
    tokens_in: Mapped[int] = mapped_column(Integer)
    tokens_out: Mapped[int] = mapped_column(Integer)
    cost_micro_usd: Mapped[int] = mapped_column(BigInteger)
    valid: Mapped[bool]
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Who settled it ("model", "cache" or "fallback") and why the rules did.
    decided_by: Mapped[str | None] = mapped_column(String(16), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(24), nullable=True)
    asked_tick: Mapped[int | None] = mapped_column(Integer, nullable=True)
    called: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    latency_ms: Mapped[int] = mapped_column(Integer, server_default="0")


class BiographyRow(Base):
    """One attempt to have a life story summed up (story/summary.py).

    Kept apart from the simulation: the town never reads it, and what it cost is
    counted here and not in the run's own budget.
    """

    __tablename__ = "biographies"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    simulation_id: Mapped[str] = mapped_column(ForeignKey("simulations.id", ondelete="CASCADE"))
    citizen_id: Mapped[str] = mapped_column(String(36))
    tick: Mapped[int] = mapped_column(Integer)  # ticks finished when it was written
    day: Mapped[int] = mapped_column(Integer)  # 0 is the first, for the limit per day
    provider: Mapped[str] = mapped_column(String(80))
    timeline_hash: Mapped[str] = mapped_column(String(40))
    # None if it failed, or if the town has gone back to before it was written.
    text: Mapped[str | None] = mapped_column(Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    called: Mapped[bool] = mapped_column(Boolean)  # False for the mock's template
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_micro_usd: Mapped[int] = mapped_column(BigInteger, default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    __table_args__ = (Index("ix_biographies_sim_citizen", "simulation_id", "citizen_id"),)
