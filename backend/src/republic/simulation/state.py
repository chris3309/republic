"""WorldState: the complete, serialisable state of one simulation.

A snapshot is `WorldState.model_dump_json()`; restoring is
`WorldState.model_validate_json(text)`.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, model_validator

from republic.agents.citizen import Citizen
from republic.agents.sex import sexes_for_old_save
from republic.agreements.models import AgreementsState
from republic.cognition.service import CognitionState
from republic.crime.models import CrimeState
from republic.economy.business import Business
from republic.economy.ledger import LedgerTotals, Transaction
from republic.events.models import Event
from republic.housing.models import HousingState
from republic.illness.models import IllnessStats
from republic.institutions.models import CivicStats, FoundingDrive, Institution
from republic.minds.state import MindsState
from republic.rumours.models import PlantedBelief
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
    # The business, or for "rent"/"sale" the house (location id), it is about.
    business_id: str
    kind: str  # "opening" | "price" | "wage" | "rent" | "sale" | "free"
    value: int
    posted_tick: int


class EventLogState(BaseModel):
    next_seq: int = 0
    digest: str = ""
    counts: dict[str, int] = {}
    recent: list[Event] = []


class Pregnancy(BaseModel):
    """An expected child of a woman and a man. She carries it: if she dies
    before it is due, it is never born."""

    id: str
    parent_ids: list[str]
    # None only in snapshots saved before citizens had a sex (see births.mother_of).
    mother_id: str | None = None
    home_id: str
    conceived_tick: int
    due_tick: int


class DemographyStats(BaseModel):
    births: int = 0
    births_by_sex: dict[str, int] = {}  # "female" | "male"; from when sex was recorded
    deaths_by_cause: dict[str, int] = {}
    partnerships_formed: int = 0
    partnerships_ended: int = 0
    pregnancies_lost: int = 0


class EnterpriseStats(BaseModel):
    founded: int = 0
    closed_by_reason: dict[str, int] = {}
    successions: int = 0
    arrears_written_off: int = 0


class GoalStats(BaseModel):
    """How many goals citizens have taken on, reached and given up, by kind."""

    adopted: dict[str, int] = {}
    achieved: dict[str, int] = {}
    abandoned: dict[str, int] = {}


class PlanStats(BaseModel):
    """Plans made (by approach), how they ended, and steps kept and missed."""

    made: dict[str, int] = {}
    ended: dict[str, int] = {}
    steps_done: int = 0
    steps_missed: int = 0


class AdviceStats(BaseModel):
    """Values that spread (agents/advice.py): running totals."""

    given: int = 0  # lines of advice
    taken: int = 0  # listeners who took one on from a conversation
    taught: int = 0  # insights children took on from a parent
    changed: int = 0  # times advice changed what someone thought (new, turned or no longer clear)


class ReflectionStats(BaseModel):
    """How often citizens thought things over, and what became of insights."""

    reflections: int = 0
    formed: int = 0
    changed: int = 0  # a clear insight that turned, or stopped being clear
    faded: int = 0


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
    housing: HousingState = Field(default_factory=HousingState)
    agreements: AgreementsState = Field(default_factory=AgreementsState)
    last_planning_day: int = -1
    enterprise: EnterpriseStats = Field(default_factory=EnterpriseStats)
    next_business_no: int = 0
    # Councils and other institutions founded by citizens (institutions/).
    institutions: list[Institution] = []
    drives: list[FoundingDrive] = []
    civic_stats: CivicStats = Field(default_factory=CivicStats)
    goal_stats: GoalStats = Field(default_factory=GoalStats)
    plan_stats: PlanStats = Field(default_factory=PlanStats)
    reflection_stats: ReflectionStats = Field(default_factory=ReflectionStats)
    advice_stats: AdviceStats = Field(default_factory=AdviceStats)
    minds: MindsState = Field(default_factory=MindsState)
    crime: CrimeState = Field(default_factory=CrimeState)
    illness: IllnessStats = Field(default_factory=IllnessStats)
    # Beliefs an experiment planted, and where they went. Empty in any other town.
    planted: list[PlantedBelief] = []

    @model_validator(mode="before")
    @classmethod
    def _sexes_of_old_saves(cls, data: Any) -> Any:
        """Give everyone in a town saved before citizens had a sex one, with
        couples in mind (a single citizen cannot know who their partner is)."""
        people = data.get("citizens") if isinstance(data, dict) else None
        if not people or not all(isinstance(c, dict) and c.get("sex") is None for c in people):
            return data
        couples = [(c["id"], c["partner_id"]) for c in people if c.get("partner_id")]
        parents = [p["parent_ids"] for p in data.get("pregnancies", [])]
        parents += [c.get("parent_ids", []) for c in people]
        couples += [(pair[0], pair[1]) for pair in parents if len(pair) == 2]
        sexes = sexes_for_old_save({c["id"]: c["first_name"] for c in people}, couples)
        return {**data, "citizens": [{**c, "sex": sexes[c["id"]]} for c in people]}
