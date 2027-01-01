"""The citizen: identity, personality, needs, economy, cognition, social state."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

# Python note: "import X as X" marks Sex as re-exported from this module.
from republic.agents.sex import Sex as Sex
from republic.agents.sex import sex_for_old_save
from republic.housing.models import HousingPlan
from republic.illness.models import Illness
from republic.institutions.models import CivicView
from republic.memory.models import Belief, Memory
from republic.minds.models import DecidedBy, Mind
from republic.world.grid import Tile

Unit = float  # values on 0..1


class Personality(BaseModel):
    # Big Five.
    openness: Unit
    conscientiousness: Unit
    extraversion: Unit
    agreeableness: Unit
    neuroticism: Unit
    # Additional behavioural attributes.
    ambition: Unit
    risk_tolerance: Unit
    honesty: Unit
    empathy: Unit
    patience: Unit
    greed: Unit
    curiosity: Unit
    loyalty: Unit
    aggressiveness: Unit
    status_desire: Unit


class Needs(BaseModel):
    """0..100. Hunger and social: higher is worse. Others: higher is better."""

    hunger: float = 20.0
    energy: float = 85.0
    social: float = 25.0
    health: float = 100.0
    purpose: float = 60.0


class Emotion(BaseModel):
    valence: float = 0.0  # -1 (miserable) .. 1 (content)
    arousal: float = 0.3  # 0 (calm) .. 1 (agitated)


class Appearance(BaseModel):
    skin: str
    hair: str
    shirt: str
    pants: str


class LifeStage(StrEnum):
    """Stage of life, derived from age (see DemographicsConfig)."""

    INFANT = "infant"
    CHILD = "child"
    ADOLESCENT = "adolescent"
    ADULT = "adult"


class Activity(StrEnum):
    IDLE = "idle"
    TRAVELING = "traveling"
    SLEEPING = "sleeping"
    RESTING = "resting"
    EATING = "eating"
    WORKING = "working"
    SHOPPING = "shopping"
    TALKING = "talking"
    FORAGING = "foraging"
    SEEKING_WORK = "seeking_work"
    READING_BOARD = "reading_board"
    ATTENDING_MEETING = "attending_meeting"
    DEAD = "dead"


class IntentionKind(StrEnum):
    SLEEP = "sleep"
    REST = "rest"
    EAT = "eat"
    BUY_FOOD = "buy_food"
    WORK = "work"
    SEEK_JOB = "seek_job"
    READ_BOARD = "read_board"
    SOCIALIZE = "socialize"
    VISIT = "visit"  # go talk to a specific known citizen
    FORAGE = "forage"
    QUIT_JOB = "quit_job"
    WANDER = "wander"
    APPOINTMENT = "appointment"  # go where a promise or deal is to be kept
    FOUND_BUSINESS = "found_business"  # go to a site and set up a business
    STEAL = "steal"  # take food or money that is not theirs (crime/)
    PATROL = "patrol"  # a town guard on their round
    # Civic life (institutions/civics.py).
    FOUND_INSTITUTION = "found_institution"
    JOIN_INSTITUTION = "join_institution"
    ATTEND_MEETING = "attend_meeting"


class IntentionSource(StrEnum):
    ROUTINE = "routine"  # Tier 1
    UTILITY = "utility"  # Tier 2
    COGNITION = "cognition"  # Tier 3


class Intention(BaseModel):
    """What a citizen is currently trying to do, held across ticks."""

    kind: IntentionKind
    location_id: str | None = None
    target_citizen_id: str | None = None
    business_id: str | None = None
    quantity: int = 0
    # The agreement term this intention serves (APPOINTMENT only).
    term_id: str | None = None
    # A council or founding drive; for FOUND_INSTITUTION, the kind to found.
    institution_id: str | None = None
    resource: str | None = None  # STEAL only: food or money
    source: IntentionSource
    started_tick: int
    expires_tick: int


class TravelState(BaseModel):
    destination_id: str
    path: list[Tile]
    carry: int = 0


# What it takes, in this citizen's own eyes, to call someone a friend.
FRIEND_FAMILIARITY = 0.25
FRIEND_AFFINITY = 0.35


class Relationship(BaseModel):
    """How *this* citizen sees another. Relationships are directional."""

    target_id: str
    familiarity: float = 0.0  # 0..1: how well they know them
    affinity: float = 0.0  # -1..1: dislike .. like
    trust: float = 0.5  # 0..1
    is_family: bool = False
    # Partnership: a mutual, recorded bond between two adults (both sides set).
    is_partner: bool = False
    # 0..1: romantic attachment this citizen feels. Grows only between adults.
    attachment: float = 0.0
    # Promises the other made to this citizen and kept or broke (agreements/).
    promises_kept: int = 0
    promises_broken: int = 0
    # They were partners once and separated (not set when a partner dies).
    former_partner: bool = False
    interactions: int = 0
    last_interaction_tick: int | None = None

    @property
    def label(self) -> str:
        if self.is_partner:
            return "partner"
        if self.is_family:
            return "family"
        if self.familiarity >= FRIEND_FAMILIARITY and self.affinity >= FRIEND_AFFINITY:
            return "friend"
        if self.familiarity >= 0.15 and self.affinity <= -0.25:
            return "rival"
        if self.familiarity > 0.0:
            return "acquaintance"
        return "stranger"


class GoalKind(StrEnum):
    # Short-term: a gap in daily life to close.
    FIND_WORK = "find_work"
    SECURE_FOOD = "secure_food"
    MAKE_FRIENDS = "make_friends"
    # Long-term: something to work towards for days or weeks.
    BUILD_SAVINGS = "build_savings"
    OWN_HOME = "own_home"
    START_BUSINESS = "start_business"


class GoalStatus(StrEnum):
    ACTIVE = "active"
    ACHIEVED = "achieved"
    ABANDONED = "abandoned"


class Approach(StrEnum):
    """A way to go about a goal (see agents/planning.py)."""

    WORK_SHIFTS = "work_shifts"
    ASK_FOR_WORK = "ask_for_work"
    WATCH_BOARD = "watch_board"
    ASK_AROUND = "ask_around"
    LOOK_FOR_HOUSE = "look_for_house"
    STOCK_UP = "stock_up"
    FORAGE = "forage"
    # Which place suits them is something people learn by trying.
    MEET_IN_PARK = "meet_in_park"
    MEET_AT_SQUARE = "meet_at_square"


class StepStatus(StrEnum):
    PLANNED = "planned"
    DONE = "done"
    MISSED = "missed"
    DROPPED = "dropped"  # no longer possible, or no longer fits the day


class PlanStep(BaseModel):
    """One thing to do, in a stretch of one particular day."""

    kind: IntentionKind
    what: str
    from_tick: int
    to_tick: int
    target: str | None = None  # the business or place, if it matters which
    status: StepStatus = StepStatus.PLANNED
    moved: bool = False  # put off once already


class Plan(BaseModel):
    """How a citizen means to get closer to a goal over the coming days
    (see agents/plans.py)."""

    approach: Approach
    description: str
    made_tick: int
    until_tick: int
    start_progress: float
    steps: list[PlanStep]
    # When they expect to have the money they need, if they can tell.
    expected_tick: int | None = None
    factors: dict[str, float] = {}  # why this approach
    decided_by: DecidedBy = "rules"


class PlanOutcome(StrEnum):
    WORKED = "worked"
    NO_HEADWAY = "no_headway"
    NOT_FOLLOWED = "not_followed"
    OVERTAKEN = "overtaken"  # circumstances changed before anything came of it


class TriedPlan(BaseModel):
    """What became of an earlier plan for the same goal."""

    approach: Approach
    description: str
    made_tick: int
    ended_tick: int
    outcome: PlanOutcome
    steps_done: int
    steps_missed: int


class Goal(BaseModel):
    """Something a citizen has set out to do, kept until it is reached or
    given up (see agents/goals.py). Measures come from what they know."""

    kind: GoalKind
    description: str
    horizon: str  # "short" or "long"
    adopted_tick: int
    # 0..1: how much it still matters to them. Grows with headway, fades without.
    commitment: float = Field(ge=0.0, le=1.0)
    # The measure when adopted, the value that counts as done, and the latest one.
    start: float
    target: float
    current: float
    progress: float = Field(default=0.0, ge=0.0, le=1.0)
    best_progress: float = 0.0  # the furthest they had got at a morning review
    factors: dict[str, float] = {}  # why they took it on
    decided_by: DecidedBy = "rules"
    status: GoalStatus = GoalStatus.ACTIVE
    resolved_tick: int | None = None
    # Planning ahead: the plan being followed, and earlier ones (oldest first).
    plan: Plan | None = None
    tried: list[TriedPlan] = []
    next_planning_tick: int = 0  # not thinking about how to go about it until then


class Attempt(BaseModel):
    """Something they set out to do whose result is not certain, and what has
    come of it so far (see agents/experience.py)."""

    kind: IntentionKind
    about: str | None  # the business, place or person it depends on, if any
    started_tick: int
    tries: int = 0  # how often they got to do it
    worked: int = 0  # how often something came of it
    gained: float = 0.0  # what it brought: portions gathered, or how pleasant the talk was


class Experience(BaseModel):
    """How something turned out, on their mind until they reflect on it."""

    topic: str  # an IntentionKind, or "goal"
    about: str | None
    tick: int
    # -1 (a waste of time) .. 1 (as good as it gets); 0 is what anyone would expect.
    outcome: float = Field(ge=-1.0, le=1.0)
    text: str


class Insight(BaseModel):
    """What experience taught them about one thing, or about all things of a
    kind (see agents/reflection.py)."""

    topic: str
    about: str | None
    general: bool = False
    text: str  # in their own words
    # A model mind put it like this itself (untrusted); otherwise the engine did.
    own_words: bool = False
    value: float = Field(ge=-1.0, le=1.0)  # how well it tends to go
    evidence: float = Field(gt=0.0)  # how much it rests on; fades with time
    times: int  # experiences behind it so far
    formed_tick: int
    revised_tick: int
    because: list[str] = []  # the latest of those experiences, oldest first
    # Of `evidence`, how much rests on what others told them (agents/advice.py)
    # rather than on what happened to them. Never more than `evidence`.
    heard: float = Field(default=0.0, ge=0.0)
    # Who told them, with the tick they last did: a dict keeps insertion order,
    # so the first key is the earliest of those still remembered.
    advisers: dict[str, int] = {}
    # Everyone whose word is part of `heard`, at first or second hand: those who
    # told them, those who told those, and so on. In the order they came in.
    sources: list[str] = []
    # 0 when it rests on any experience of their own; otherwise how many
    # people it passed through to reach them (1: told by someone who lived it).
    hops: int = Field(default=0, ge=0)


class Reflection(BaseModel):
    """One time they thought things over."""

    tick: int
    considered: int  # experiences they went over
    conclusions: list[str] = []  # what they had not thought before
    decided_by: DecidedBy = "rules"


class CandidateScore(BaseModel):
    kind: IntentionKind
    target: str | None
    utility: float
    probability: float
    factors: dict[str, float]


class DecisionRecord(BaseModel):
    tick: int
    tier: int
    trigger: str
    chosen: IntentionKind
    target: str | None
    candidates: list[CandidateScore] = []
    top_factors: list[tuple[str, float]] = []
    rationale: str | None = None  # Tier 3 only; untrusted text


class FamilyPlan(BaseModel):
    """A partnered adult's latest decision about having a child (daily)."""

    day: int
    wants_child: bool
    probability: float
    factors: dict[str, float] = {}
    decided_by: DecidedBy = "rules"


class VenturePlan(BaseModel):
    """A citizen's decision, made today, to found a business at a site."""

    day: int
    business_kind: str  # "grocery" | "farm" | "workshop"
    site_id: str


class VentureDecision(BaseModel):
    """An adult's latest daily decision about founding a business."""

    day: int
    wants_venture: bool
    probability: float
    business_kind: str
    site_id: str
    funds_needed: int
    factors: dict[str, float] = {}
    decided_by: DecidedBy = "rules"


class MindDecision(BaseModel):
    """A question put to a citizen's model mind and how it was settled
    (minds/desk.py). Citizens who think by the rules have none."""

    tick: int  # when it was settled
    asked_tick: int
    kind: str
    question: str
    choice: str  # the options taken, in the engine's words
    decided_by: DecidedBy
    reason: str | None = None  # why the rules stood in for the model
    why: str = ""  # the model's own sentence; untrusted text
    latency_ms: int = 0


class DayItem(BaseModel):
    """One thing to do today, and around when."""

    kind: IntentionKind
    target: str | None  # the business, person or place, if it matters which
    what: str
    from_tick: int
    to_tick: int
    done: bool = False


class DayPlan(BaseModel):
    """What a model mind means to do today (minds/morning.py)."""

    day: int
    made_tick: int
    items: list[DayItem]
    why: str = ""  # untrusted text


class ActionRecord(BaseModel):
    tick: int
    action: str
    outcome: str
    detail: str | None = None


class Citizen(BaseModel):
    # Identity.
    id: str
    first_name: str
    last_name: str
    age: int
    sex: Sex
    biography: str
    home_id: str
    family_ids: list[str] = []
    appearance: Appearance

    # Life course and family (see demographics/).
    birth_tick: int | None = None  # negative for citizens born before the run
    life_stage: LifeStage = LifeStage.ADULT
    generation: int = 0
    arrived_tick: int | None = None  # came from elsewhere during the run (newcomers.py)
    parent_ids: list[str] = []
    children_ids: list[str] = []
    partner_id: str | None = None
    partnered_tick: int | None = None
    family_plan: FamilyPlan | None = None
    housing_plan: HousingPlan | None = None
    # Latest daily view on having a council (adults; see institutions/civics.py).
    civic: CivicView | None = None

    personality: Personality
    needs: Needs = Field(default_factory=Needs)
    emotion: Emotion = Field(default_factory=Emotion)

    # Economic state.
    balance: int = 0
    inventory: dict[str, int] = {}
    employer_id: str | None = None
    skills: dict[str, float] = {}
    income_today: int = 0
    income_yesterday: int = 0
    spent_today: int = 0
    days_employed: int = 0
    days_unemployed: int = 0
    # Enterprise (see economy/enterprise.py).
    venture: VenturePlan | None = None
    venture_decision: VentureDecision | None = None
    ventures_founded: int = 0
    ventures_failed: int = 0

    # Physical state.
    position: Tile
    location_id: str | None = None
    activity: Activity = Activity.IDLE
    illness: Illness | None = None  # what they have right now (illness/)
    immune_until: int | None = None  # the tick; set when they get over an illness
    intention: Intention | None = None
    travel: TravelState | None = None

    # Cognitive state.
    goals: list[Goal] = []  # being pursued, oldest first
    past_goals: list[Goal] = []  # reached or given up, oldest first
    # What earlier plans taught them, by "goal:approach": -1 (never works) .. 1.
    lessons: dict[str, float] = {}
    # Reflection (see agents/reflection.py): what they are in the middle of
    # trying, what is on their mind, and what they concluded, by "topic:about".
    attempt: Attempt | None = None
    experiences: list[Experience] = []
    insights: dict[str, Insight] = {}
    reflections: list[Reflection] = []  # latest last
    beliefs: dict[str, Belief] = {}
    memories: list[Memory] = []
    recent_decisions: list[DecisionRecord] = []
    action_history: list[ActionRecord] = []

    # Who decides for them (minds/). The seed is where every question put to
    # their model mind gets its own seed from; 0 until they have such a mind.
    mind: Mind = "rules"
    mind_seed: int = 0
    mind_log: list[MindDecision] = []  # latest last
    mind_calls_today: dict[str, int] = {}  # by kind of decision
    mind_asked: dict[str, int] = {}  # the tick each kind was last asked
    day_plan: DayPlan | None = None
    model_calls: int = 0  # answers, lines and crises put to a model, all their life
    model_fallbacks: int = 0  # times the rules had to stand in

    # Social state.
    relationships: dict[str, Relationship] = {}
    promises_kept: int = 0  # over their whole life, as are the ones below
    promises_broken: int = 0
    thefts: int = 0  # committed, whoever knows of them
    times_robbed: int = 0
    fines_paid: int = 0  # credits, for thefts they were held to have committed
    # Credits the council paid them less what it took from them since the
    # morning (food aid counted at its price); turned into an experience at
    # 06:00 when advice is on (agents/advice.py).
    council_dealings: float = 0.0
    convictions: int = 0  # thefts they were held to have committed, rightly or not
    # When the thefts were committed that they were found guilty of. Whether old
    # ones count towards the death penalty is up to the council (crime/lawbook.py).
    convicted_of_ticks: list[int] = []
    jail_terms: int = 0
    reputation: float = 0.0  # mean affinity others hold towards them (computed)
    trustworthiness: float = 0.0  # mean trust others hold in them (computed daily)

    # Bookkeeping.
    alive: bool = True
    died_tick: int | None = None
    worked_this_shift: bool = False
    missed_shifts: int = 0
    unpaid_wage_ticks: int = 0
    last_meal_tick: int | None = None
    last_conversation_tick: int | None = None
    starving_reported: bool = False
    cognition_calls_today: int = 0
    next_memory_id: int = 0
    forage_progress: float = 0.0
    last_board_tick: int | None = None  # when they last read the notice board
    talked_tick: int = -1
    # Which language the citizen speaks (Tower of Babel experiment). Everyone
    # starts with language 0; only an experiment's intervention splits them.
    # Citizens with different languages cannot hold a conversation.
    language: int = 0
    last_trigger_day: dict[str, int] = {}
    collapsed: bool = False

    @model_validator(mode="before")
    @classmethod
    def _sex_of_old_saves(cls, data: Any) -> Any:
        # Python note: a "before" validator sees the raw dict, so a snapshot
        # saved before citizens had a sex can be given one while it loads.
        if isinstance(data, dict) and data.get("sex") is None and "first_name" in data:
            return {**data, "sex": sex_for_old_save(data["first_name"], str(data.get("id", "")))}
        return data

    @field_validator("goals", mode="before")
    @classmethod
    def _drop_daily_labels(cls, value: object) -> object:
        # Older snapshots hold labels rebuilt every morning (with a "priority"),
        # which nobody had set out to do. Real goals form at the next dawn.
        if isinstance(value, list):
            return [g for g in value if not (isinstance(g, dict) and "priority" in g)]
        return value

    @property
    def name(self) -> str:
        return f"{self.first_name} {self.last_name}"

    @property
    def is_female(self) -> bool:
        return self.sex is Sex.FEMALE

    @property
    def is_adult(self) -> bool:
        return self.life_stage == LifeStage.ADULT

    @property
    def food(self) -> int:
        return self.inventory.get("food", 0)

    def relationship(self, other_id: str) -> Relationship:
        rel = self.relationships.get(other_id)
        if rel is None:
            rel = Relationship(target_id=other_id)
            self.relationships[other_id] = rel
        return rel
