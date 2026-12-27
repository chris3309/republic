"""WorldState: the complete, serialisable state of one simulation.

A snapshot is `WorldState.model_dump_json()`; restoring is
`WorldState.model_validate_json(text)`.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from republic.agents.citizen import Citizen
from republic.cognition.service import CognitionState
from republic.economy.business import Business
from republic.economy.ledger import LedgerTotals, Transaction
from republic.events.models import Event
from republic.simulation.clock import SimClock
from republic.simulation.config import SimulationConfig
from republic.simulation.rng import RngState
from republic.world.town import Town

SNAPSHOT_VERSION = 1


class Deposit(BaseModel):
    """A natural resource stock that regrows daily (wild food, timber)."""

    resource: str
    location_id: str
    amount: float
    capacity: float
    regrowth_per_day: float


class Notice(BaseModel):
    business_id: str
    kind: str  # "opening" | "price" | "wage"
    value: int
    posted_tick: int


class EventLogState(BaseModel):
    next_seq: int = 0
    digest: str = ""
    counts: dict[str, int] = {}
    recent: list[Event] = []


class WorldState(BaseModel):
    version: int = SNAPSHOT_VERSION
    simulation_id: str
    config: SimulationConfig
    clock: SimClock
    town: Town
    citizens: list[Citizen]
    businesses: list[Business]
    deposits: list[Deposit]
    notices: list[Notice] = []
    ledger: LedgerTotals
    recent_transactions: list[Transaction] = []
    events: EventLogState = Field(default_factory=EventLogState)
    cognition: CognitionState = Field(default_factory=CognitionState)
    rng: RngState
    metrics_history: list[dict[str, float]] = []
    last_planning_day: int = -1
