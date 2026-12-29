"""Working out how to reach a goal over the coming days.

A citizen compares the approaches open to them (work every shift, ask for work,
watch the notice board, stock up, forage...). Each has a promise, which is how
far they believe it would get them in the days they plan ahead, and a cost in
effort. Temperament and what they learned from earlier plans count too. "No
plan, take it as it comes" is always an option. The approach they settle on
becomes steps on particular days, fitted around their shifts, their promises
and the steps of their other goals.

This module only sees detached values: a `CitizenObservation` and a few
estimates the citizen can make (`Prospects`). Keeping plans, following them up
and learning from them is in agents/plans.py. Numbers are documented in
docs/SIMULATION_RULES.md §14; keep the two in sync.
"""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from republic.agents.citizen import Approach, GoalKind, IntentionKind, PlanStep
from republic.agents.insight_choices import WEIGHT, leaning
from republic.agents.observation import CitizenObservation, ClockView, Shop, Traits, Vacancy
from republic.agents.utility import acceptable_wage, shopping_quantity

Window = tuple[int, int]  # from, to: minutes of a day, or ticks

MORNING: Window = (8 * 60, 12 * 60)
AFTERNOON: Window = (12 * 60, 17 * 60)
EVENING: Window = (17 * 60, 21 * 60)
SHORTEST_STEP = 60  # minutes: a gap shorter than this is no use
FORAGE_TRIP = 2  # portions a trip to the wilds usually brings

SAVING_UP = (GoalKind.BUILD_SAVINGS, GoalKind.OWN_HOME, GoalKind.START_BUSINESS)
MEETING = (Approach.MEET_IN_PARK, Approach.MEET_AT_SQUARE)
JOB_HUNTING = (Approach.ASK_FOR_WORK, Approach.WATCH_BOARD, Approach.ASK_AROUND)


@dataclass(frozen=True, slots=True)
class Method:
    """What following an approach comes down to."""

    kind: IntentionKind
    parts: tuple[Window, ...]  # when in the day, best first
    every: int  # days from one step to the next
    effort: float
    what: str  # one step
    description: str  # the whole approach


METHODS: dict[Approach, Method] = {
    Approach.WORK_SHIFTS: Method(
        IntentionKind.WORK, (), 1, 0.0, "work at {place}", "work every shift"
    ),
    Approach.ASK_FOR_WORK: Method(
        IntentionKind.SEEK_JOB,
        (MORNING, AFTERNOON),
        1,
        0.15,
        "ask for work at {place}",
        "ask for work where there are openings",
    ),
    Approach.WATCH_BOARD: Method(
        IntentionKind.READ_BOARD,
        (MORNING, AFTERNOON, EVENING),
        1,
        0.1,
        "read the notice board",
        "keep an eye on the notice board",
    ),
    Approach.ASK_AROUND: Method(
        IntentionKind.SOCIALIZE,
        (AFTERNOON, EVENING),
        2,
        0.1,
        "ask around in town",
        "ask around for news of work",
    ),
    Approach.LOOK_FOR_HOUSE: Method(
        IntentionKind.READ_BOARD,
        (MORNING, AFTERNOON, EVENING),
        1,
        0.1,
        "look for houses on the notice board",
        "watch the board for a house for sale",
    ),
    Approach.STOCK_UP: Method(
        IntentionKind.BUY_FOOD,
        (MORNING, AFTERNOON),
        1,
        0.1,
        "buy food at {place}",
        "stock up at the shop",
    ),
    Approach.FORAGE: Method(
        IntentionKind.FORAGE,
        (MORNING, AFTERNOON, EVENING),
        2,
        0.35,
        "gather food in the wilds",
        "gather food in the wilds",
    ),
    Approach.MEET_IN_PARK: Method(
        IntentionKind.SOCIALIZE,
        (EVENING, AFTERNOON),
        2,
        0.1,
        "look for company in the park",
        "look for company in the park",
    ),
    Approach.MEET_AT_SQUARE: Method(
        IntentionKind.SOCIALIZE,
        (EVENING, AFTERNOON),
        2,
        0.1,
        "look for company at the square",
        "look for company at the square",
    ),
}


@dataclass(frozen=True, slots=True)
class Prospects:
    """What a goal still takes and what each day brings, as the citizen sees it."""

    missing: float  # portions of food, or credits, still to go
    daily_pay: int  # for a full shift in their job; 0 without one
    daily_costs: int  # food for the household
    acquaintances: int
    knows_house: bool  # has heard of a house for sale
    seeks_work: bool  # finding a job is a goal of its own for them
    lessons: Mapping[Approach, float]  # -1..1, from earlier plans for this goal


@dataclass(frozen=True, slots=True)
class Option:
    approach: Approach
    factors: dict[str, float]

    @property
    def utility(self) -> float:
        return sum(self.factors.values())


def days_ahead(p: Traits, shortest: int, longest: int) -> int:
    """Patient, conscientious people plan further ahead."""
    return shortest + round((longest - shortest) * (p.patience + p.conscientiousness) / 2)


# -- which approach ------------------------------------------------------------


def job_openings(c: CitizenObservation) -> list[Vacancy]:
    """Places believed to be hiring at a wage they would take, surest and
    nearest first."""
    lowest = acceptable_wage(c)
    jobs = [v for v in c.vacancies if v.wage >= lowest and v.location_id in c.travel]
    return sorted(jobs, key=lambda v: (-v.confidence, c.travel[v.location_id], v.id))


def promise(
    c: CitizenObservation, goal: GoalKind, approach: Approach, outlook: Prospects, days: int
) -> float | None:
    """0..1: how far they believe an approach would get them in that many days,
    or None if it is not open to them or would not help."""
    missing = max(1.0, outlook.missing)
    if goal == GoalKind.MAKE_FRIENDS:
        return 0.4 if approach in MEETING else None
    if goal == GoalKind.SECURE_FOOD:
        if approach == Approach.STOCK_UP and c.shops:
            shop = _best_shop(c)
            affordable = c.balance // max(1, shop.price)
            return min(1.0, affordable / missing) * (1 - 0.6 * shop.empty_confidence)
        if approach == Approach.FORAGE:
            trips = math.ceil(days / METHODS[approach].every)
            return min(1.0, trips * FORAGE_TRIP / missing) * _wild_chance(c)
        return None
    if goal in SAVING_UP:
        if outlook.missing <= 0:  # the money is there: what is left is to find and decide
            looking = goal == GoalKind.OWN_HOME and not outlook.knows_house
            return 0.7 if looking and approach == Approach.LOOK_FOR_HOUSE else None
        if approach == Approach.WORK_SHIFTS and c.employer is not None:
            left_over = outlook.daily_pay - outlook.daily_costs
            if left_over <= 0:
                return 0.15
            return 0.3 + 0.7 * min(1.0, left_over * days / missing)
        if approach == Approach.FORAGE:
            trips = math.ceil(days / METHODS[approach].every)
            return min(1.0, trips * FORAGE_TRIP * c.food_price / missing) * _wild_chance(c)
        if outlook.seeks_work:
            return None  # the job hunt is planned for the goal of finding work
    # Finding a job, as a goal or as the first step towards having money.
    if c.employer is not None or approach not in JOB_HUNTING:
        return None
    openings = job_openings(c)
    if approach == Approach.ASK_FOR_WORK:
        return min(1.0, 0.6 * sum(v.confidence for v in openings)) if openings else None
    if openings:
        return None  # they know where to ask
    if approach == Approach.WATCH_BOARD:
        return 0.4 if c.stale_openings else 0.25
    return 0.1 + 0.04 * min(6, outlook.acquaintances)


def _wild_chance(c: CitizenObservation) -> float:
    return 0.3 if c.wild_food <= 1 else 1.0


def _temperament(p: Traits, approach: Approach) -> float:
    if approach in (Approach.WORK_SHIFTS, Approach.ASK_FOR_WORK):
        return 0.2 * p.ambition
    if approach == Approach.ASK_AROUND or approach in MEETING:
        return 0.4 * (p.extraversion - 0.5)
    if approach == Approach.FORAGE:
        return 0.3 * (p.risk_tolerance - 0.5)
    return 0.15 * p.conscientiousness


def _depends_on(c: CitizenObservation, approach: Approach) -> str | None:
    """The shop, employer or place this approach would take them to first."""
    if approach == Approach.STOCK_UP:
        return _best_shop(c).id
    if approach == Approach.ASK_FOR_WORK:
        return job_openings(c)[0].id
    if approach in MEETING:
        return c.park_id if approach == Approach.MEET_IN_PARK else c.square_id
    return None


def _best_shop(c: CitizenObservation) -> Shop:
    return min(c.shops, key=lambda s: (s.price, c.travel.get(s.location_id, 0.0), s.id))


def options(c: CitizenObservation, goal: GoalKind, outlook: Prospects, days: int) -> list[Option]:
    """The approaches open to them, with the named factors for each."""
    out = []
    for approach in Approach:  # an Enum iterates in the order its members are written
        hope = promise(c, goal, approach, outlook, days)
        if hope is None:
            continue
        factors = {
            "baseline": -0.3,
            "promise": 0.8 * hope,
            "effort": -METHODS[approach].effort,
            "planning": 0.3 * c.personality.conscientiousness,
            "temperament": _temperament(c.personality, approach),
            "experience": 0.4 * outlook.lessons.get(approach, 0.0),
        }
        learned = WEIGHT * leaning(
            c.leanings, METHODS[approach].kind.value, _depends_on(c, approach)
        )
        if learned:
            factors["insight"] = learned
        out.append(Option(approach, factors))
    return out


def choose_approach(open_to_them: list[Option], temperature: float, roll: float) -> Option | None:
    """Softmax over the options and "no plan" (utility 0), which gives None."""
    utilities = [0.0, *(o.utility for o in open_to_them)]
    best = max(utilities)
    weights = [math.exp((u - best) / temperature) for u in utilities]
    left = roll * sum(weights)
    for option, weight in zip([None, *open_to_them], weights, strict=True):
        left -= weight
        if left < 0:
            return option
    return None


# -- which days ----------------------------------------------------------------


def tick_at(clock: ClockView, days: int, minute: int) -> int:
    """The first tick at or after this time of day, so many days from today."""
    ahead = -(-(minute - clock.minute_of_day) // clock.tick_minutes)  # rounds up
    return clock.tick + ahead + days * clock.ticks_per_day


def longest_gap(window: Window, busy: Sequence[Window]) -> Window:
    """The longest stretch of the window that nothing else takes up."""
    start, end = window
    best = (start, start)
    for taken_from, taken_to in sorted(busy):
        if taken_to <= start or taken_from >= end:
            continue
        if taken_from - start > best[1] - best[0]:
            best = (start, taken_from)
        start = max(start, taken_to)
    if end - start > best[1] - best[0]:
        best = (start, end)
    return best


def shift_window(c: CitizenObservation, day: int) -> Window | None:
    """Their shift on that day, with an hour to get there."""
    if c.employer is None:
        return None
    return (
        tick_at(c.clock, day, c.employer.start - 60),
        tick_at(c.clock, day, c.employer.end),
    )


def find_slot(
    c: CitizenObservation, method: Method, day: int, busy: Sequence[Window], opening: Window | None
) -> Window | None:
    """A free stretch for one step on that day, or None."""
    shift = shift_window(c, day)
    if method.kind == IntentionKind.WORK:
        windows, taken = [shift] if shift else [], []
    else:
        windows = [
            (tick_at(c.clock, day, start), tick_at(c.clock, day, end))
            for start, end in (_within(part, opening) for part in method.parts)
        ]
        taken = [*busy, *([shift] if shift else [])]
    for start, end in windows:
        gap = longest_gap((max(start, c.clock.tick), end), taken)
        if gap[1] - gap[0] >= c.clock.ticks_for_minutes(SHORTEST_STEP):
            return gap
    return None


def _within(part: Window, opening: Window | None) -> Window:
    if opening is None:
        return part
    return max(part[0], opening[0]), min(part[1], opening[1])


def steps(
    c: CitizenObservation,
    goal: GoalKind,
    approach: Approach,
    outlook: Prospects,
    days: int,
    busy: Sequence[Window],
) -> list[PlanStep]:
    """Spread an approach over the days ahead. May come out empty if every day
    is taken up already."""
    method = METHODS[approach]
    places: list[tuple[str | None, str]] = [(None, "")]
    wanted = days
    opening: Window | None = None
    if approach == Approach.WORK_SHIFTS:
        assert c.employer is not None
        places = [(c.employer.id, c.place_names[c.employer.location_id])]
    elif approach == Approach.ASK_FOR_WORK:
        places = [(v.id, v.name) for v in job_openings(c)]
        wanted = len(places)  # each place once
    elif approach in MEETING:
        places = [(_depends_on(c, approach), "")]
    elif approach == Approach.STOCK_UP:
        shop = _best_shop(c)
        places = [(shop.id, shop.name)]
        opening = (shop.opens, shop.closes)
        wanted = math.ceil(outlook.missing / shopping_quantity(c))
    elif approach == Approach.FORAGE and goal == GoalKind.SECURE_FOOD:
        wanted = math.ceil(outlook.missing / FORAGE_TRIP)
    out: list[PlanStep] = []
    day = 0
    while day < days and len(out) < wanted:
        slot = find_slot(c, method, day, busy, opening)
        if slot is None:
            day += 1
            continue
        target, place = places[len(out) % len(places)]
        out.append(
            PlanStep(
                kind=method.kind,
                what=method.what.format(place=place),
                from_tick=slot[0],
                to_tick=slot[1],
                target=target,
            )
        )
        day += method.every
    return out


def expected_arrival(
    c: CitizenObservation, goal: GoalKind, approach: Approach, outlook: Prospects
) -> int | None:
    """When their pay will have covered what is missing, at this rate."""
    left_over = outlook.daily_pay - outlook.daily_costs
    if goal not in SAVING_UP or approach != Approach.WORK_SHIFTS or left_over <= 0:
        return None
    return c.clock.tick + math.ceil(outlook.missing / left_over) * c.clock.ticks_per_day


# -- does it still make sense --------------------------------------------------


def served_its_purpose(c: CitizenObservation, approach: Approach, outlook: Prospects) -> bool:
    """A plan to find work, or to find something out, is over once they have."""
    if approach == Approach.LOOK_FOR_HOUSE:
        return outlook.knows_house
    if approach not in JOB_HUNTING:
        return False
    if approach != Approach.ASK_FOR_WORK and job_openings(c):
        return True  # now they know where to ask
    return c.employer is not None


def still_possible(c: CitizenObservation, step: PlanStep) -> bool:
    """Whether a step can still be done, as far as they know."""
    if step.kind == IntentionKind.WORK:
        return c.employer is not None and c.employer.id == step.target
    if step.kind == IntentionKind.SEEK_JOB:
        return any(v.id == step.target for v in job_openings(c))
    if step.kind == IntentionKind.BUY_FOOD:
        return any(shop.id == step.target for shop in c.shops)
    return True
