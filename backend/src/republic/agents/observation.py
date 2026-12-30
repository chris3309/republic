"""Detached inputs for a single decision. These values never hold world objects.

The perception adapter builds them on demand. They are transient, so snapshots
store the underlying beliefs and intentions only.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from republic.agents.citizen import (
    Activity,
    GoalKind,
    IntentionKind,
    LifeStage,
    Needs,
    Personality,
)
from republic.simulation.clock import SimClock


# These models contain scalars only. Freeze separate copies, never the engine models.
class ClockView(SimClock, frozen=True):
    pass


class Traits(Personality, frozen=True):
    pass


class PersonalNeeds(Needs, frozen=True):
    pass


@dataclass(frozen=True, slots=True)
class Shift:
    id: str
    location_id: str
    start: int
    end: int
    owner: bool


@dataclass(frozen=True, slots=True)
class RoutineObservation:
    clock: ClockView
    activity: Activity
    stage: LifeStage
    home_id: str
    location_id: str | None
    energy: float
    hunger: float
    food: int
    exhausted_at: float
    employer: Shift | None
    intention: IntentionKind | None
    expires_tick: int
    work_target: str | None


@dataclass(frozen=True, slots=True)
class Shop:
    id: str
    name: str
    location_id: str
    price: int
    opens: int
    closes: int
    empty_confidence: float
    found_closed: bool


@dataclass(frozen=True, slots=True)
class Vacancy:
    id: str
    name: str
    location_id: str
    wage: int
    confidence: float


@dataclass(frozen=True, slots=True)
class Friend:
    id: str
    name: str
    affinity: float
    family: bool
    whereabouts: str


@dataclass(frozen=True, slots=True)
class Appointment:
    id: str
    location_id: str
    other_id: str
    window_start: int
    window_end: int
    owe: bool
    meeting: bool
    missing_goods: bool
    affinity: float
    trust: float
    worth: int


@dataclass(frozen=True, slots=True)
class DueStep:
    """What their plan has them doing around now."""

    kind: IntentionKind
    target: str | None  # the business or place, if it matters which
    strength: float


@dataclass(frozen=True, slots=True)
class HeldGoal:
    kind: GoalKind
    strength: float  # commitment, scaled by the run's goal influence
    # With a plan (agents/plans.py): the step due now, and what is left of the
    # goal's everyday pull on everything else.
    due: DueStep | None = None
    off_plan: float = 1.0


@dataclass(frozen=True, slots=True)
class CivicObservation:
    supports: bool
    probability: float
    may_start: bool
    drive_id: str | None
    organizer_affinity: float
    council_id: str | None
    member: bool
    leader: bool
    election_due: bool
    meeting_minute: int
    meeting_call_minutes: int
    can_attend: bool
    grievance: float
    stake: float
    friends_inside: float
    joins: bool | None = None  # settled by a model mind; None leaves it to the scores


@dataclass(frozen=True, slots=True)
class Mark:
    """Something they could steal, as far as they can tell."""

    location_id: str | None  # None: from someone right here, out in the open
    business_id: str | None  # a shop, or
    citizen_id: str | None  # a person: at hand, or whose home it is
    what: str  # "take food off the shelves of Corner Grocery"
    resource: str
    worth: float  # credits they expect it to be worth
    harm: float  # 0..1: how much it would hurt somebody
    affinity: float  # how they feel about whoever would lose it
    watched: float  # 0..1: how likely they think it is to be noticed
    guarded: bool = False  # a town guard is right here


@dataclass(frozen=True, slots=True)
class Beat:
    """Where a town guard should be right now."""

    location_id: str
    until_minutes: int


@dataclass(frozen=True, slots=True)
class CrimeObservation:
    marks: tuple[Mark, ...]
    fine: int  # what they believe thieves are fined (0: they know of no fine)
    caught: float  # 0..1: how likely they think thieves are to be punished
    spared_from_hunger: int | None  # they believe thieves this hungry are let off
    baseline: float
    beat: Beat | None = None  # only for guards on duty
    jail_days: int = 0  # what they believe thieves get (0: they know of no jail)
    # They believe that being caught this many more times would cost their life
    # (1: the next time; 0: they know of no death penalty).
    death_after: int = 0


@dataclass(frozen=True, slots=True)
class CitizenObservation:
    id: str
    clock: ClockView
    personality: Traits
    needs: PersonalNeeds
    life_stage: LifeStage
    home_id: str
    location_id: str | None
    balance: int
    food: int
    children: int
    employer: Shift | None
    days_unemployed: int
    unpaid_wage_ticks: int
    food_price: int
    money_need: float
    shops: tuple[Shop, ...]
    vacancies: tuple[Vacancy, ...]
    stale_openings: bool
    house_hunting: bool
    has_listings: bool
    venture_site: str | None
    friends: tuple[Friend, ...]
    crowd_here: int
    square_id: str
    park_id: str
    wilds_id: str
    wild_food: int
    travel: Mapping[str, float]
    place_names: Mapping[str, str]
    food_short: bool
    money_short: bool
    reputation_immune: bool
    appointments: tuple[Appointment, ...]
    goals: tuple[HeldGoal, ...]
    read_board_today: bool
    # What experience has them expect, -1..1, by "topic:about" (agents/insight_choices.py).
    leanings: Mapping[str, float]
    civic: CivicObservation | None
    may_escalate: bool
    last_trigger_day: Mapping[str, int]
    # What a model mind planned to do around now (minds/morning.py).
    mind_plan: tuple[DueStep, ...] = ()
    # What they could steal, and a guard's round (None in a town without theft).
    illness: float = 0.0  # how badly they feel (Illness.severity); 0 when not ill
    crime: CrimeObservation | None = None
