"""API payloads. Mirrored by frontend/src/lib/types.ts; change both together."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from republic.agents.citizen import (
    ActionRecord,
    Appearance,
    DecisionRecord,
    Emotion,
    FamilyPlan,
    Goal,
    Needs,
    Personality,
)
from republic.events.models import Event
from republic.memory.models import Belief, Memory
from republic.world.grid import Location, Tile


class SimulationSummary(BaseModel):
    id: str
    name: str
    seed: int
    population: int
    tick: int
    time: str
    day: int
    running: bool
    speed: float
    tick_minutes: int
    parent_id: str | None = None
    # Tier 3 provider and model in use, e.g. "mock" or "ollama:llama3.2:3b".
    cognition_provider: str = "mock"


class CreateSimulation(BaseModel):
    name: str = "Republic"
    seed: int = 42
    population: int = Field(default=20, ge=2, le=500)
    start: bool = True
    speed: float = 2.0


class ControlRequest(BaseModel):
    action: Literal["pause", "resume", "step", "speed"]
    speed: float | None = None
    steps: int = Field(default=1, ge=1, le=96)


class SnapshotRequest(BaseModel):
    label: str = Field(default="manual", max_length=100)


class RestoreRequest(BaseModel):
    snapshot_id: int


class SnapshotInfo(BaseModel):
    id: int
    tick: int
    label: str


class CitizenView(BaseModel):
    """Compact per-citizen state, sent on every tick."""

    id: str
    x: int
    y: int
    activity: str
    location_id: str | None
    path: list[Tile]
    hunger: float
    energy: float
    social: float
    health: float
    balance: int
    food: int
    employer_id: str | None
    alive: bool
    intention: str | None


class CitizenIdentity(BaseModel):
    id: str
    first_name: str
    last_name: str
    age: int
    life_stage: str
    home_id: str
    appearance: Appearance


class BusinessView(BaseModel):
    id: str
    name: str
    kind: str
    location_id: str
    balance: int
    price: int
    product: str
    wage_per_tick: int
    employees: int
    max_employees: int
    open_positions: int
    stock: dict[str, int]
    shift_start_minute: int
    shift_end_minute: int
    staffed: bool


class WorldView(BaseModel):
    simulation: SimulationSummary
    width: int
    height: int
    rows: list[str]
    locations: list[Location]
    identities: list[CitizenIdentity]
    citizens: list[CitizenView]
    businesses: list[BusinessView]
    metrics: dict[str, float]


class RelationshipView(BaseModel):
    target_id: str
    name: str
    label: str
    familiarity: float
    affinity: float
    trust: float
    their_affinity: float | None
    interactions: int


class PersonRef(BaseModel):
    id: str
    name: str
    age: int
    alive: bool


class FamilyView(BaseModel):
    life_stage: str
    generation: int
    home_name: str
    partner: PersonRef | None
    parents: list[PersonRef]
    children: list[PersonRef]
    # Simulated day (0-based) the expected child is due, if the citizen is expecting.
    expecting_due_day: int | None
    family_plan: FamilyPlan | None


class TermView(BaseModel):
    description: str  # written by the engine
    kind: str
    status: str
    owed_by_citizen: bool  # True when the citizen in view owes it
    # Whether the debtor meant it (only shown for the citizen's own terms).
    sincere: bool | None
    due: str | None  # simulated time of the deadline, for deferred terms
    place: str | None


class AgreementView(BaseModel):
    id: str
    kind: str
    description: str
    outcome: str  # open, kept, broken, lapsed, void
    made_tick: int
    proposer: PersonRef
    parties: list[PersonRef]
    terms: list[TermView]


class PromiseRecord(BaseModel):
    """How this citizen's promises have gone, as the people owed them saw it."""

    kept: int
    broken: int
    trustworthiness: float  # mean trust others hold in them
    reputation_immune: bool  # the Ring of Gyges experiment


class CitizenDetail(BaseModel):
    identity: CitizenIdentity
    biography: str
    occupation: str
    view: CitizenView
    location_name: str | None
    personality: Personality
    needs: Needs
    emotion: Emotion
    balance: int
    inventory: dict[str, int]
    income_today: int
    income_yesterday: int
    spent_today: int
    skills: dict[str, float]
    days_employed: int
    days_unemployed: int
    goals: list[Goal]
    intention: str | None
    relationships: list[RelationshipView]
    memories: list[Memory]
    beliefs: list[Belief]
    decisions: list[DecisionRecord]
    actions: list[ActionRecord]
    reputation: float
    died_tick: int | None
    family: FamilyView
    agreements: list[AgreementView]
    promises: PromiseRecord


class TickMessage(BaseModel):
    type: Literal["tick"] = "tick"
    simulation: SimulationSummary
    citizens: list[CitizenView]
    businesses: list[BusinessView]
    events: list[Event]
    metrics: dict[str, float]
    # Identities of citizens born this tick or whose age, stage or home changed.
    identities: list[CitizenIdentity] = []


class StatusMessage(BaseModel):
    type: Literal["status"] = "status"
    simulation: SimulationSummary


class GraphNode(BaseModel):
    id: str
    name: str
    alive: bool


class GraphEdge(BaseModel):
    source: str
    target: str
    affinity: float
    familiarity: float
    label: str


class RelationshipGraph(BaseModel):
    nodes: list[GraphNode]
    edges: list[GraphEdge]
