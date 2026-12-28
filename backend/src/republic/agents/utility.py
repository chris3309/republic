"""Tier 2: utility-based decisions.

`score_candidates` lists the intentions available to a citizen *right now*
(feasible given their beliefs, employment, inventory, the time and the map)
and scores each as a weighted sum of named factors. `choose` samples one with
a softmax whose temperature reflects personality (bounded rationality), and
records the decision with its factors for inspection.

Citizens reason from beliefs, not from the true world: a citizen who believes
the grocery has food and costs 55 credits will plan with that even if it is
no longer true.

Formulas are documented in docs/DECISION_ENGINE.md; keep the two in sync.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from pydantic import BaseModel

from republic.agents.citizen import (
    CandidateScore,
    Citizen,
    DecisionRecord,
    Intention,
    IntentionKind,
    IntentionSource,
    LifeStage,
)
from republic.agreements.keeping import (
    appointments,
    can_hand_over,
    is_immune,
    owed,
)
from republic.agreements.models import CREDITS, TermKind
from republic.demographics.care import dependants
from republic.economy.business import Business, BusinessKind
from republic.economy.ledger import FOOD
from republic.memory.store import belief_int
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

NIGHT_START = 22 * 60
NIGHT_END = 6 * 60
TRAVEL_COST_PER_TICK = 0.05


class Scored(BaseModel):
    kind: IntentionKind
    location_id: str | None = None
    target_citizen_id: str | None = None
    business_id: str | None = None
    quantity: int = 0
    term_id: str | None = None  # APPOINTMENT: the agreement term it serves
    institution_id: str | None = None
    utility: float = 0.0
    factors: dict[str, float] = {}
    duration_ticks: int = 4

    @property
    def target(self) -> str | None:
        return self.target_citizen_id or self.business_id or self.institution_id or self.location_id


def _sum(factors: dict[str, float]) -> float:
    return sum(factors.values())


def is_night(minute: int) -> bool:
    return minute >= NIGHT_START or minute < NIGHT_END


MEALS_PER_DAY = 3
MEALS_PER_DEPENDANT = 2  # children eat less than adults


def town_grocery(sim: Simulation) -> Business:
    """The town's founding grocery, open or not."""
    return next(b for b in sim.state.businesses if b.business_kind == BusinessKind.GROCERY)


def known_groceries(sim: Simulation, c: Citizen) -> list[Business]:
    """Shops the citizen knows of and does not believe have closed down.

    Everyone knows the town's founding grocery; others are learned from the
    notice board, conversation or walking in.
    """
    first = town_grocery(sim)
    out: list[Business] = []
    for b in sim.state.businesses:
        if b.business_kind != BusinessKind.GROCERY:
            continue
        if b is not first and f"price:food:{b.id}" not in c.beliefs:
            continue
        closed = c.beliefs.get(f"closed:{b.id}")
        if closed is not None and closed.value is True:
            continue
        out.append(b)
    return out


def believed_food_price(sim: Simulation, c: Citizen) -> int:
    """The cheapest food price the citizen believes they can get."""
    prices = [belief_int(c, f"price:food:{b.id}", b.price) for b in known_groceries(sim, c)]
    if not prices:
        first = town_grocery(sim)
        return belief_int(c, f"price:food:{first.id}", first.price)
    return min(prices)


def expected_daily_food_cost(sim: Simulation, c: Citizen) -> int:
    """What the citizen expects to spend on food per day, for their dependants too."""
    price = believed_food_price(sim, c)
    meals = MEALS_PER_DAY + MEALS_PER_DEPENDANT * len(dependants(sim, c))
    return max(1, price * meals)


def money_need(sim: Simulation, c: Citizen) -> float:
    """0 when the citizen has a week of food money, 1 when broke."""
    weekly = expected_daily_food_cost(sim, c) * 7
    return max(0.0, min(1.0, 1.0 - c.balance / weekly))


def score_candidates(sim: Simulation, c: Citizen) -> list[Scored]:
    p = c.personality
    n = c.needs
    minute = sim.clock.minute_of_day
    night = is_night(minute)
    evening = 1.0 if 19 * 60 <= minute < NIGHT_START else 0.0
    h = n.hunger / 100
    e = n.energy / 100
    s = n.social / 100
    pur = n.purpose / 100
    mneed = money_need(sim, c)
    patience_mult = 1.2 - 0.4 * p.patience
    out: list[Scored] = []
    # Minors do not work, shop or look for jobs; children stay out of the woods.
    adult = c.is_adult
    may_forage = c.life_stage in (LifeStage.ADULT, LifeStage.ADOLESCENT)
    kids = len(dependants(sim, c)) if adult else 0
    # Food and money this citizen has promised and means to hand over.
    food_short = max(0, owed(sim, c, FOOD) - c.food)
    money_short = max(0, owed(sim, c, CREDITS) - c.balance)

    def travel(loc_id: str) -> float | None:
        if c.location_id == loc_id:
            return 0.0
        return sim.travel_ticks(c, loc_id)

    def add(sc: Scored) -> None:
        if sc.location_id is not None:
            t = travel(sc.location_id)
            if t is None:
                return
            if t > 0:
                sc.factors["travel"] = -TRAVEL_COST_PER_TICK * t * patience_mult
        cur = c.intention
        if cur is not None and cur.kind == sc.kind and cur.location_id == sc.location_id:
            sc.factors["momentum"] = 0.15
        sc.utility = _sum(sc.factors)
        out.append(sc)

    # Sleep at home.
    if night or e < 0.45:
        add(
            Scored(
                kind=IntentionKind.SLEEP,
                location_id=c.home_id,
                factors={
                    "fatigue": 1.7 * (1 - e) ** 1.5,
                    "night": (0.9 if night else 0.0) + 0.35 * evening,
                    "routine": 0.3 * p.conscientiousness * (1.0 if night else 0.0),
                    "awake_bias": -0.35 if not night else 0.0,
                },
                duration_ticks=sim.clock.ticks_for_minutes(10 * 60),
            )
        )

    # Eat from own inventory (no travel).
    if c.food > 0 and h > 0.25:
        add(
            Scored(
                kind=IntentionKind.EAT,
                factors={
                    "hunger": 2.1 * h**1.3,
                    "restraint": -0.25 * p.conscientiousness,
                    # Parents low on food keep it for their children.
                    "children_first": (
                        -0.35 * (0.5 + p.empathy) if kids > 0 and c.food <= kids else 0.0
                    ),
                },
                duration_ticks=1,
            )
        )

    # Buy food at a grocery the citizen knows of.
    shops = known_groceries(sim, c) if not night and adult else []
    believed = {g.id: belief_int(c, f"price:food:{g.id}", g.price) for g in shops}
    cheapest_price = min(believed.values()) if believed else 0
    for grocery in shops:
        price = believed[grocery.id]
        stock_belief = c.beliefs.get(f"stock:food:{grocery.id}")
        open_now = grocery.shift_start_minute <= minute < grocery.shift_end_minute
        closed_belief = c.beliefs.get(f"open:{grocery.id}")
        found_closed = (
            closed_belief is not None
            and closed_belief.value is False
            and sim.clock.tick - closed_belief.learned_tick < sim.clock.ticks_for_minutes(120)
        )
        target = 6 + 3 * kids  # a household with children keeps a bigger larder
        shortage = 1 - min(c.food, target) / target
        afford = c.balance >= price
        qty = max(1, round(2 + 4 * p.conscientiousness)) + 2 * kids
        factors = {
            "shortage": 0.9 * shortage,
            "hunger": 0.8 * h * shortage + (2.2 * h**2 if c.food == 0 else 0.0),
            "planning": 0.15 * p.conscientiousness * shortage,
            "affordability": 0.1 if afford else -2.0,
            "believed_stock": (
                -0.7 * stock_belief.confidence
                if stock_belief is not None and stock_belief.value in (0, False)
                else 0.0
            ),
            "hours": 0.0 if open_now else -0.6,
            "found_closed": -1.0 if found_closed else 0.0,
            "closing": -1.2
            if minute + (travel(grocery.location_id) or 0) * sim.clock.tick_minutes
            >= grocery.shift_end_minute
            else 0.0,
        }
        if len(shops) > 1:
            # Comparing shops: dearer than the cheapest one they know of.
            factors["price"] = -1.2 * (price / max(1, cheapest_price) - 1.0)
        if food_short:
            factors["promised_food"] = 0.4 * (0.5 + p.honesty)
        add(
            Scored(
                kind=IntentionKind.BUY_FOOD,
                location_id=grocery.location_id,
                business_id=grocery.id,
                quantity=qty,
                factors=factors,
                duration_ticks=sim.clock.ticks_for_minutes(150),
            )
        )

    # Work a shift.
    employer = sim.businesses.get(c.employer_id) if c.employer_id else None
    if employer is not None and adult:
        start, end = employer.shift_start_minute, employer.shift_end_minute
        if start - 60 <= minute < end - 15:
            in_shift = start <= minute
            add(
                Scored(
                    kind=IntentionKind.WORK,
                    location_id=employer.location_id,
                    business_id=employer.id,
                    factors={
                        "duty": 0.5 + 1.1 * p.conscientiousness,
                        "loyalty": 0.3 * p.loyalty,
                        "money_need": 0.6 * mneed,
                        "purpose": 0.4 * (1 - pur),
                        "fatigue": -0.9 * (1 - e) ** 2,
                        "hunger": -0.9 * h**2,
                        "on_time": 0.2 if in_shift else 0.1,
                        "unpaid": -0.05 * min(c.unpaid_wage_ticks, 24),
                        **({"debt": 0.3 * (0.5 + p.honesty)} if money_short else {}),
                    },
                    duration_ticks=max(1, (end - minute) // sim.clock.tick_minutes),
                )
            )
        if c.unpaid_wage_ticks >= 8 and employer.owner_id != c.id:
            add(
                Scored(
                    kind=IntentionKind.QUIT_JOB,
                    business_id=employer.id,
                    factors={
                        "grievance": 1.3 * min(1.0, c.unpaid_wage_ticks / 24),
                        "loyalty": -0.7 * p.loyalty,
                        "risk": -0.3 * (1 - p.risk_tolerance),
                    },
                    duration_ticks=1,
                )
            )

    # Look for work.
    if employer is None and not night and adult:
        for biz in sim.state.businesses:
            openings = belief_int(c, f"opening:{biz.id}", 0)
            if openings <= 0:
                continue
            gone = c.beliefs.get(f"closed:{biz.id}")
            if gone is not None and gone.value is True:
                continue
            belief = c.beliefs[f"opening:{biz.id}"]
            wage = belief_int(c, f"wage:{biz.id}", biz.wage_per_tick)
            reservation = 1 + round(6 * p.greed * (1 - mneed))
            if wage < reservation:
                continue
            add(
                Scored(
                    kind=IntentionKind.SEEK_JOB,
                    location_id=biz.location_id,
                    business_id=biz.id,
                    factors={
                        "ambition": 0.5 * p.ambition,
                        "money_need": 1.0 * mneed,
                        "purpose": 0.6 * (1 - pur),
                        "confidence": 0.3 * belief.confidence - 0.15,
                        "wage": 0.03 * wage,
                    },
                    duration_ticks=sim.clock.ticks_for_minutes(180),
                )
            )

    square = sim.first_location(LocationKind.SQUARE)
    park = sim.first_location(LocationKind.PARK)
    wilds = sim.first_location(LocationKind.WILDS)

    # Read the notice board.
    if not night:
        stale = all(
            (b := c.beliefs.get(f"opening:{biz.id}")) is None
            or sim.clock.tick - b.learned_tick > sim.clock.ticks_per_day
            for biz in sim.open_businesses
        )
        board_factors = {
            "job_search": (0.55 if stale else 0.15) if employer is None and adult else 0.0,
            "curiosity": 0.2 * p.curiosity,
            "baseline": -0.1,
        }
        plan = c.housing_plan
        if adult and plan is not None and plan.wants_move and plan.day == sim.clock.day:
            # Looking for a place and knowing of nothing they could take today.
            board_factors["house_hunting"] = 0.25 if plan.options else 0.6
        add(
            Scored(
                kind=IntentionKind.READ_BOARD,
                location_id=square.id,
                factors=board_factors,
                duration_ticks=sim.clock.ticks_for_minutes(120),
            )
        )

    # Socialise in a public place.
    if not night:
        for loc in (park, square):
            crowd = len(sim.occupants.get(loc.id, []))
            add(
                Scored(
                    kind=IntentionKind.SOCIALIZE,
                    location_id=loc.id,
                    factors={
                        "loneliness": 1.4 * s**1.2 * (0.5 + p.extraversion),
                        "evening": 0.2 * evening,
                        "crowd": 0.04 * min(crowd, 6),
                        "place": 0.05 if loc.kind == LocationKind.PARK else 0.0,
                    },
                    duration_ticks=sim.clock.ticks_for_minutes(90),
                )
            )

    # Visit a friend whose whereabouts the citizen believes they know.
    if not night and s > 0.3:
        friends = sorted(
            (r for r in c.relationships.values() if r.affinity > 0.2 and r.familiarity > 0.1),
            key=lambda r: (-r.affinity, r.target_id),
        )[:3]
        for rel in friends:
            where = c.beliefs.get(f"whereabouts:{rel.target_id}")
            if where is None or not isinstance(where.value, str):
                continue
            if sim.clock.tick - where.learned_tick > 8:
                continue
            add(
                Scored(
                    kind=IntentionKind.VISIT,
                    location_id=where.value,
                    target_citizen_id=rel.target_id,
                    factors={
                        "loneliness": 1.1 * s,
                        "affinity": 0.5 * rel.affinity,
                        "family": 0.2 if rel.is_family else 0.0,
                    },
                    duration_ticks=sim.clock.ticks_for_minutes(90),
                )
            )

    # Forage in the wilds (at night only when desperate).
    if may_forage and (not night or (h > 0.7 and c.food == 0)):
        wild_belief = belief_int(c, f"wild_food:{wilds.id}", 5)
        add(
            Scored(
                kind=IntentionKind.FORAGE,
                location_id=wilds.id,
                factors={
                    "hunger": 0.9 * h + (1.6 * h**2 if c.food == 0 else 0.0),
                    "money_need": 0.8 * mneed,
                    "darkness": -0.4 if night else 0.0,
                    "no_food": 0.4 if c.food == 0 else 0.0,
                    "temperament": 0.25 * p.risk_tolerance + 0.2 * p.patience,
                    "effort": -0.75,
                    "stocked": -0.12 * min(c.food, 6),
                    "believed_scarcity": -0.4 if wild_belief <= 1 else 0.0,
                    **({"promised_food": 0.5 * (0.5 + p.honesty)} if food_short else {}),
                },
                duration_ticks=sim.clock.ticks_for_minutes(120),
            )
        )

    # Carry out today's plan to found a business (economy/enterprise.py).
    if c.venture is not None and adult and not night:
        site = sim.locations.get(c.venture.site_id)
        in_shift = employer is not None and (
            employer.shift_start_minute - 60 <= minute < employer.shift_end_minute
        )
        if site is not None and site.business_id is None:
            add(
                Scored(
                    kind=IntentionKind.FOUND_BUSINESS,
                    location_id=site.id,
                    factors={
                        "plan": 1.3,
                        "ambition": 0.3 * p.ambition,
                        "hunger": -0.9 * h**2,
                        "fatigue": -0.6 * (1 - e) ** 2,
                        "shift": -1.0 if in_shift else 0.0,
                    },
                    duration_ticks=sim.clock.ticks_for_minutes(120),
                )
            )

    # Rest at home, or wander in the park.
    add(
        Scored(
            kind=IntentionKind.REST,
            location_id=c.home_id,
            factors={
                "tiredness": 0.7 * (1 - e),
                "baseline": 0.12,
                "introversion": 0.12 * (1 - p.extraversion),
                "children": (
                    0.12 * min(kids, 3) * (0.5 + p.empathy) if kids and not night else 0.0
                ),
            },
            duration_ticks=sim.clock.ticks_for_minutes(60),
        )
    )
    if not night:
        add(
            Scored(
                kind=IntentionKind.WANDER,
                location_id=park.id,
                factors={"curiosity": 0.3 * p.curiosity, "openness": 0.2 * p.openness},
                duration_ticks=sim.clock.ticks_for_minutes(60),
            )
        )

    # Go where a promise, deal or meeting is to be kept (agreements/).
    lead = sim.clock.ticks_for_minutes(90)
    now = sim.clock.tick
    for _ag, term, role in appointments(sim, c):
        if term.location_id is None or not (term.window_start - lead <= now < term.window_end):
            continue
        other_id = term.to_id if role == "owe" else term.from_id
        other_rel = c.relationships.get(other_id)
        window_open = 0.3 if now >= term.window_start else 0.0
        if role == "owe":
            if not term.sincere:
                continue  # they never meant it
            factors = {
                "promise": 0.7 + 0.8 * p.honesty + 0.2 * p.loyalty,
                "reputation": 0.0 if is_immune(sim, c.id) else 0.25 * p.status_desire,
                "window_open": window_open,
            }
            if term.kind == TermKind.DELIVER and not can_hand_over(c, term):
                factors["missing_goods"] = -0.9
            if term.kind == TermKind.ATTEND and other_rel is not None:
                factors["company"] = 0.3 * other_rel.affinity
        else:
            trust = other_rel.trust if other_rel is not None else 0.5
            food_price = believed_food_price(sim, c)
            worth = term.quantity if term.resource == CREDITS else term.quantity * food_price
            factors = {
                "expected": 0.3 + 0.6 * trust,
                "value": 0.4 * min(1.0, worth / (2 * food_price)),
                "window_open": window_open,
            }
        add(
            Scored(
                kind=IntentionKind.APPOINTMENT,
                location_id=term.location_id,
                target_citizen_id=other_id,
                term_id=term.id,
                factors=factors,
                duration_ticks=max(1, term.window_end - now),
            )
        )

    # Civic life: found or join a council, attend its meetings.
    if adult and sim.cfg.institutions.enabled:
        # Local import: civics uses this module's helpers.
        from republic.institutions.civics import civic_candidates

        for sc in civic_candidates(sim, c, night):
            add(sc)

    out.sort(key=lambda sc: (-sc.utility, sc.kind.value, sc.target or ""))
    return out


def temperature(c: Citizen) -> float:
    p = c.personality
    return 0.10 + 0.22 * (1 - p.conscientiousness) + 0.08 * p.neuroticism


def choose(
    sim: Simulation,
    c: Citizen,
    scored: list[Scored],
    trigger: str = "replan",
) -> Scored | None:
    if not scored:
        return None
    tau = temperature(c)
    best = scored[0].utility
    weights = [math.exp((sc.utility - best) / tau) for sc in scored]
    total = sum(weights)
    probs = [w / total for w in weights]
    r = sim.rng.decisions.random()
    acc = 0.0
    chosen = scored[-1]
    for sc, pr in zip(scored, probs, strict=True):
        acc += pr
        if r < acc:
            chosen = sc
            break
    record_decision(sim, c, chosen, scored, probs, tier=2, trigger=trigger)
    return chosen


def record_decision(
    sim: Simulation,
    c: Citizen,
    chosen: Scored,
    scored: list[Scored],
    probs: list[float],
    tier: int,
    trigger: str,
    rationale: str | None = None,
) -> None:
    candidates = [
        CandidateScore(
            kind=sc.kind,
            target=sc.target,
            utility=round(sc.utility, 4),
            probability=round(pr, 4),
            factors={k: round(v, 4) for k, v in sc.factors.items()},
        )
        for sc, pr in list(zip(scored, probs, strict=True))[:6]
    ]
    top = sorted(chosen.factors.items(), key=lambda kv: (-abs(kv[1]), kv[0]))[:3]
    c.recent_decisions.append(
        DecisionRecord(
            tick=sim.clock.tick,
            tier=tier,
            trigger=trigger,
            chosen=chosen.kind,
            target=chosen.target,
            candidates=candidates,
            top_factors=[(k, round(v, 4)) for k, v in top],
            rationale=rationale,
        )
    )
    keep = sim.cfg.memory.decisions_kept
    if len(c.recent_decisions) > keep:
        del c.recent_decisions[: len(c.recent_decisions) - keep]


def to_intention(sim: Simulation, sc: Scored, source: IntentionSource) -> Intention:
    return Intention(
        kind=sc.kind,
        location_id=sc.location_id,
        target_citizen_id=sc.target_citizen_id,
        business_id=sc.business_id,
        quantity=sc.quantity,
        term_id=sc.term_id,
        institution_id=sc.institution_id,
        source=source,
        started_tick=sim.clock.tick,
        expires_tick=sim.clock.tick + max(1, sc.duration_ticks) + _travel_allowance(sim),
    )


def _travel_allowance(sim: Simulation) -> int:
    return sim.clock.ticks_for_minutes(90)
