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


class Pregnancy(BaseModel):
    """An expected child of a partnership. Modelled at the couple level: the
    simulation records which two citizens are the parents, not who carries."""

    id: str
    parent_ids: list[str]
    home_id: str
    conceived_tick: int
    due_tick: int


class DemographyStats(BaseModel):
    births: int = 0
    deaths_by_cause: dict[str, int] = {}
    partnerships_formed: int = 0
    partnerships_ended: int = 0
    pregnancies_lost: int = 0


class MarketRules(BaseModel):
    """Rules on trade that can change during a run.

    Nothing sets these yet except config, tests or a future institution (a
    town council passing a price cap or minimum wage). The engine applies each
    in one place: `market.clamp_price` and `market.wage_floor`.
    """

    # Maximum unit price by business kind ("grocery" = retail food,
    # "farm" = wholesale food, "workshop" = raw materials).
    price_caps: dict[str, int] = {}
    min_wage_per_tick: int | None = None


class EnterpriseStats(BaseModel):
    founded: int = 0
    closed_by_reason: dict[str, int] = {}
    successions: int = 0
    arrears_written_off: int = 0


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
    pregnancies: list[Pregnancy] = []
    demography: DemographyStats = Field(default_factory=DemographyStats)
    last_planning_day: int = -1
    market_rules: MarketRules = Field(default_factory=MarketRules)
    enterprise: EnterpriseStats = Field(default_factory=EnterpriseStats)
    next_business_no: int = 0
