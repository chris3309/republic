"""API payloads. Mirrored by frontend/src/lib/types.ts; change both together."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

from republic.agents.citizen import (
    ActionRecord,
    Appearance,
    DayPlan,
    DecisionRecord,
    Emotion,
    Experience,
    FamilyPlan,
    Goal,
    Insight,
    MindDecision,
    Needs,
    Personality,
    Reflection,
    Sex,
    VentureDecision,
    VenturePlan,
)
from republic.agents.founders import OLDEST, YOUNGEST, ChosenFounder, check_founders
from republic.analytics.minds import MindOverview
from republic.api.timings import EndpointTimings, TickTimings
from republic.cognition.performance import ModelPerformance
from republic.crime.models import CrimeStats
from republic.economy.business import PricingChoice
from republic.events.models import Event
from republic.experiments.job import FinishedRun
from republic.experiments.report import Summary as Comparison
from republic.housing.models import HousingPlan
from republic.institutions.models import CivicStats, CivicView, Law
from republic.memory.models import Belief, Memory
from republic.minds.models import Mind
from republic.story.models import (
    ImportantPerson,
    Lesson,
    MoneyTrail,
    StoryGoal,
    StoryPersonRef,
    Summary,
    Timeline,
)
from republic.world.grid import Location, Tile


class FinishedTickView(BaseModel):
    """A view of the town between two ticks. While a slow tick runs it shows the
    town as it was before that tick (see api/finished_views.py)."""

    as_of_tick: int  # ticks finished when it was taken, like SimulationSummary.tick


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
    # Slower than `speed` at the moment, for the model to keep up with its questions.
    held_back: bool = False
    # The error that stopped the town for good. It can go on from a snapshot.
    failure: str | None = None


# How many founders a new town may have.
MIN_POPULATION = 2
MAX_POPULATION = 500


class CreateSimulation(BaseModel):
    name: str = "Republic"
    seed: int = 42
    population: int = Field(default=20, ge=MIN_POPULATION, le=MAX_POPULATION)
    start: bool = True
    speed: float = Field(default=2.0, gt=0, le=64)
    # Starting conditions for government (see simulation/config.py, government_preset).
    government: Literal["free", "forbidden", "off", "philosopher_king", "ruler"] = "free"
    # Share of the founders whose decisions a model makes (DECISION_ENGINE.md §7).
    model_share: float = Field(default=0.0, ge=0.0, le=1.0)
    # Whether ticks wait for the model's answers.
    minds_wait: bool = False
    # Whether people can steal (docs/SIMULATION_RULES.md §18).
    theft: bool = False
    # Whether two people of the same sex can become partners (docs/SIMULATION_RULES.md §8).
    same_sex_partners: bool = False
    # Whether people pass on what they learned (docs/SIMULATION_RULES.md §22).
    advice: bool = False
    # Whether a council may pass laws that send thieves to jail, or to their death.
    jail: bool = False
    executions: bool = False
    # Names and ages for the first founding citizens, in order. Optional, as is
    # each part of one.
    founders: list[ChosenFounder] = Field(default=[], max_length=MAX_POPULATION)

    @model_validator(mode="after")
    def _founders_fit(self) -> CreateSimulation:
        check_founders(self.founders, self.population)
        return self


class DrawnFounder(BaseModel):
    """Someone a seed would put into a new town, before anything is picked for them."""

    first_name: str
    last_name: str
    age: int
    sex: Sex
    # About what they would be called if the other sex were picked for them.
    other_first_name: str
    home: str


class NewTownDefaults(BaseModel):
    """What the start page suggests for a new town (server settings), and its limits."""

    population: int
    min_population: int = MIN_POPULATION
    max_population: int = MAX_POPULATION
    min_founder_age: int = YOUNGEST
    max_founder_age: int = OLDEST
    speed: float
    # Simulated minutes in one tick.
    tick_minutes: int
    model_share: float
    minds_wait: bool
    theft: bool
    same_sex_partners: bool = False
    advice: bool
    jail: bool
    executions: bool
    # The Tier 3 provider and model a new town would use, e.g. "mock" or
    # "ollama:llama3.2:3b", and why it could not be set up, if it can't.
    cognition_provider: str
    cognition_problem: str | None = None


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
    sex: Sex
    life_stage: str
    home_id: str
    appearance: Appearance
    mind: Mind = "rules"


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
    # Ownership (citizen-founded businesses; the town's founding ones have none).
    status: str = "open"
    owner_id: str | None = None
    owner_name: str | None = None
    founder_name: str | None = None
    founded_day: int | None = None
    closed_day: int | None = None
    closure_reason: str | None = None
    capital_invested: int = 0
    owner_drawn: int = 0
    arrears: int = 0
    insolvent_days: int = 0
    profit_yesterday: int = 0
    pricing: PricingChoice | None = None


class PropertyView(BaseModel):
    """One house on the housing market (empty when the market is off)."""

    house_id: str
    name: str
    owner_id: str
    owner_name: str
    owner_alive: bool
    owner_lives_here: bool
    residents: int
    adults: int
    capacity: int
    vacant: bool
    rented: bool
    # The agreed rent of the current lease, or the asking rent when not let.
    rent_per_day: int
    asking_rent_per_day: int
    arrears: int
    missed_payments: int
    for_sale: bool
    asking_price: int
    value: int
    sales: int


class WorldView(BaseModel):
    simulation: SimulationSummary
    width: int
    height: int
    rows: list[str]
    locations: list[Location]
    identities: list[CitizenIdentity]
    citizens: list[CitizenView]
    businesses: list[BusinessView]
    properties: list[PropertyView] = []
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
    carrying: bool = False  # she is the one expecting it
    family_plan: FamilyPlan | None


class FamilyTie(BaseModel):
    """How one person feels about another, and how much the other likes them."""

    person_id: str
    label: str  # "partner" | "former partner" | "family" | "friend" | "rival"
    affinity: float
    trust: float
    attachment: float  # romantic; 0 outside couples
    their_affinity: float | None  # None when the other is dead


class FamilyMember(BaseModel):
    id: str
    name: str
    age: int
    sex: Sex
    alive: bool
    life_stage: str
    occupation: str
    home_name: str
    homeless: bool  # sleeping rough at `home_name`
    died_day: int | None
    partner_id: str | None
    former_partner_ids: list[str]
    parent_ids: list[str]
    children_ids: list[str]
    relative_ids: list[str]  # founders recorded as family, exact relation unknown
    ties: list[FamilyTie]


class CoupleView(BaseModel):
    partner_ids: list[str]  # always two
    status: Literal["together", "widowed", "apart"]
    since_day: int | None  # simulated day (0-based); only while together
    same_home: bool
    children_ids: list[str]  # children they had with each other
    expecting_due_day: int | None


class ClosePair(BaseModel):
    """Two single adults growing attached to each other."""

    person_ids: list[str]  # always two
    attachments: list[float]  # the first's to the second, then the reverse


class FamilyOverview(FinishedTickView):
    """Everyone's family links and feelings (GET .../families)."""

    people: list[FamilyMember]
    couples: list[CoupleView]
    growing_close: list[ClosePair]  # most mutual first
    # Both must reach the first to become partners; either below the second
    # ends it (DemographicsConfig).
    partnership_attachment: float
    separation_attachment: float
    relatives: list[list[str]]  # groups of founders recorded as family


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


class AgreementList(FinishedTickView):
    agreements: list[AgreementView]


class PromiseRecord(BaseModel):
    """How this citizen's promises have gone, as the people owed them saw it."""

    kept: int
    broken: int
    trustworthiness: float  # mean trust others hold in them
    reputation_immune: bool  # the Ring of Gyges experiment


class BusinessRef(BaseModel):
    id: str
    name: str
    open: bool
    owner: bool  # False: founded it, but it passed to someone else or closed


class VentureView(BaseModel):
    """The citizen's latest daily decision about starting a business."""

    decision: VentureDecision | None
    plan: VenturePlan | None
    ventures_failed: int


class HousingView(BaseModel):
    # owner | tenant | household | homeless, or None when the market is off.
    tenure: str | None
    home_name: str
    landlord: PersonRef | None
    house_rent_per_day: int
    rent_share_per_day: int
    arrears: int
    missed_payments: int
    next_rent_day: int | None
    owned: list[PropertyView]
    plan: HousingPlan | None


class InsightView(Insight):
    confidence: float  # 0..1: how sure they are of it
    # Names of the people who told them (agents/advice.py), latest last.
    told_by: list[str] = []


class LifeStory(FinishedTickView):
    """One citizen's life, from the record of the run (story/)."""

    as_of_time: str  # the simulated moment of `as_of_tick`
    id: str
    first_name: str
    last_name: str
    age: int
    sex: Sex
    life_stage: str
    appearance: Appearance
    mind: Mind
    character: str  # one line about what they are like, from when they were created
    occupation: str
    home_name: str
    alive: bool
    died_day: int | None
    parents: list[StoryPersonRef]
    children: list[StoryPersonRef]
    timeline: Timeline
    people: list[ImportantPerson]  # who mattered most, first
    money: MoneyTrail
    lessons: list[Lesson]
    goals: list[StoryGoal]
    # Set if what happened before that day is not on record any more.
    record_from_day: int | None
    summary: Summary | None  # a written biography, if someone asked for one


class SuspectView(BaseModel):
    """Someone people firmly believe did it."""

    person: PersonRef
    believers: int  # adults, not counting the accused and the thief
    guilty: bool  # what the engine knows and the believers may not


TheftOutcome = Literal[
    "unpunished",
    "no_law",
    "forgiven",
    "warned",
    "fined",
    "jailed",
    "condemned",  # sentenced to death, and still waiting
    "reprieved",  # sentenced to death, but it was never carried out
    "executed",
]


class TheftView(BaseModel):
    """A theft as the engine recorded it, and what became of it."""

    id: str
    tick: int
    day: int  # 0 is the first day
    way: str  # "shop" | "home" | "person"
    goods: str  # "3 portions of food"
    worth: int
    thief: PersonRef | None  # None: it is only a rumour, there was no theft
    victim_id: str
    victim_name: str
    victim_is_citizen: bool  # else a shop
    seen_by: list[PersonRef]
    guard: PersonRef | None  # who saw it on duty
    noticed: bool  # whether the victim knows
    suspects: list[SuspectView]  # most believed first
    # "no_law": there was no law against theft when it happened. For someone
    # who was both fined and jailed (or worse), the harshest counts.
    outcome: TheftOutcome
    punished: PersonRef | None  # not always the thief
    believers_then: int  # when it was settled
    fine: int
    fine_paid: int
    jail_days: int


class GuardView(BaseModel):
    person: PersonRef
    since_tick: int
    paid: int


class PrisonerView(BaseModel):
    person: PersonRef
    since: str  # simulated times
    until: str  # when they are let go, or executed
    to_die: bool
    guilty: bool | None  # of what they were last sentenced for; None: long ago


class CrimeRecord(BaseModel):
    """One citizen and theft: what they did, what was done to them, and what
    others think of them."""

    thefts: int
    times_robbed: int
    fines_paid: int
    thought_a_thief_by: int  # people who believe they stole something lately
    never_named: bool  # wears the Ring of Gyges
    convictions: int  # thefts they were found guilty of, rightly or not
    jail_terms: int
    guard: GuardView | None
    prisoner: PrisonerView | None
    recent: list[TheftView]  # as thief, victim or accused, latest first


class CrimeOverview(BaseModel):
    """Theft and justice in the whole town."""

    stats: CrimeStats
    # The punishments that are law, as people put it: "thieves are fined 200 credits".
    punishments: list[str]
    believers_needed: int  # how many must name the same person for a punishment
    guards: list[GuardView]
    prisoners: list[PrisonerView]
    recent: list[TheftView]  # latest first


class CitizenDetail(FinishedTickView):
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
    past_goals: list[Goal] = []  # reached or given up, latest first
    insights: list[InsightView] = []  # what weighs most on their choices first
    reflections: list[Reflection] = []  # latest first
    experiences: list[Experience] = []  # not thought over yet, latest first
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
    owns: list[BusinessRef] = []  # businesses this citizen owns or founded
    venture: VentureView | None = None
    housing: HousingView
    civic: CivicView | None = None
    crime: CrimeRecord | None = None  # None where nobody steals
    # e.g. "Leader of the Town Council", "Member of the Town Council".
    roles: list[str] = []
    # Model minds only: what they mean to do today, and what the model decided.
    day_plan: DayPlan | None = None
    mind_log: list[MindDecision] = []  # latest first
    minds_waiting: list[str] = []  # questions still with the model


class MindsView(FinishedTickView, MindOverview):
    """Model minds next to rule-based ones, and the queue of questions."""


class TickMessage(BaseModel):
    type: Literal["tick"] = "tick"
    simulation: SimulationSummary
    citizens: list[CitizenView]
    businesses: list[BusinessView]
    properties: list[PropertyView] = []
    events: list[Event]
    metrics: dict[str, float]
    # Identities of citizens born this tick or whose age, stage or home changed.
    identities: list[CitizenIdentity] = []
    # Sent when the map changed (a business was built or closed).
    rows: list[str] | None = None
    locations: list[Location] | None = None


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


class RelationshipGraph(FinishedTickView):
    nodes: list[GraphNode]
    edges: list[GraphEdge]


class TallyEntry(BaseModel):
    person: PersonRef
    votes: int


class VoteView(BaseModel):
    tick: int
    day: int
    kind: str  # "law" | "repeal" | "election" | "decree"
    title: str
    proposer: PersonRef | None
    rule_type: str | None
    yes: list[PersonRef]
    no: list[PersonRef]
    abstained: int
    attendance: int
    members: int
    passed: bool
    tally: list[TallyEntry]
    winner: PersonRef | None
    factors: dict[str, float]


class InstitutionView(BaseModel):
    id: str
    name: str
    kind: str
    procedure: str
    location_id: str
    location_name: str
    founded_tick: int
    founded_day: int
    founders: list[PersonRef]
    members: list[PersonRef]
    leader: PersonRef | None
    leader_since_tick: int | None
    next_election_day: int
    quorum: int
    treasury: int
    treasury_food: int
    laws: list[Law]
    repealed: list[Law]
    votes: list[VoteView]
    meetings_held: int
    meetings_failed: int
    records: list[str]


class DriveView(BaseModel):
    id: str
    kind: str
    organizer: PersonRef
    signers: list[PersonRef]
    needed: int
    started_tick: int
    expires_tick: int


class CivicOverview(FinishedTickView):
    """Councils, founding drives and law enforcement totals (GET .../civics)."""

    enabled: bool
    founding_allowed: bool
    ruler_mode: str
    meeting_minute: int
    needed_signatures: int
    institutions: list[InstitutionView]
    drives: list[DriveView]
    stats: CivicStats
    rule_types: dict[str, str]  # law type -> label
    crime: CrimeOverview | None = None  # None where nobody steals


class PerformanceReport(ModelPerformance):
    """Model requests, tick lengths and how long the API takes to answer
    (GET .../performance)."""

    tick: int  # ticks finished
    ticks: TickTimings
    endpoints: list[EndpointTimings]


# -- experiments (api/experiments.py) --------------------------------------------


class ExperimentArm(BaseModel):
    """One version of the town in a preset. The first is the baseline."""

    name: str
    description: str
    min_days: int  # shorter than this, its last change would never happen


class ExperimentPreset(BaseModel):
    name: str
    title: str
    question: str
    description: str
    population: int
    days: int
    seeds: list[int]
    arms: list[ExperimentArm]


Seed = Annotated[int, Field(ge=0, le=2**53)]  # as far as JavaScript counts exactly


class StartExperiment(BaseModel):
    """A preset, and what to change about it (None: as the preset has it)."""

    preset: str
    arms: list[str] | None = None  # the baseline always runs
    seeds: list[Seed] = Field(min_length=1, max_length=20)
    days: int | None = Field(default=None, ge=1, le=365)
    population: int | None = Field(default=None, ge=MIN_POPULATION, le=MAX_POPULATION)

    @model_validator(mode="after")
    def _distinct(self) -> StartExperiment:
        if len(set(self.seeds)) != len(self.seeds):
            raise ValueError("the same seed is given twice")
        return self


ExperimentState = Literal["running", "finished", "stopped", "failed"]


class ExperimentSummary(BaseModel):
    id: str
    title: str
    question: str
    state: ExperimentState
    population: int
    days: int
    seeds: list[int]
    arms: list[str]
    runs_done: int
    runs_total: int
    elapsed_seconds: float | None = None  # None once finished
    finished_at: datetime | None = None
    error: str | None = None


class ExperimentView(BaseModel):
    experiment: ExperimentSummary
    # While it runs: the runs that are done, in the order they finished.
    runs: list[FinishedRun] = []
    # Once finished: the comparison, names for its metrics, and the whole report
    # as Markdown.
    comparison: Comparison | None = None
    labels: dict[str, str] = {}
    report: str | None = None
