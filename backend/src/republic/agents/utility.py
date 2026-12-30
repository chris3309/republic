"""Tier 2: utility-based decisions.

`score_candidates` lists the intentions available to a citizen *right now*
(feasible given their beliefs, employment, inventory, the time and the map)
and scores each as a weighted sum of named factors. `choose` samples one with
a softmax whose temperature reflects personality (bounded rationality).
The engine records the decision with its factors for inspection.

Citizens reason from beliefs, not from the true world: a citizen who believes
the grocery has food and costs 55 credits will plan with that even if it is
no longer true.

Formulas are documented in docs/DECISION_ENGINE.md; keep the two in sync.
"""

from __future__ import annotations

import math

from republic.agents.actions import Scored
from republic.agents.citizen import (
    CandidateScore,
    DecisionRecord,
    Intention,
    IntentionKind,
    IntentionSource,
    LifeStage,
)
from republic.agents.civic_choices import civic_candidates
from republic.agents.crime_choices import crime_candidates
from republic.agents.goal_choices import day_plan_factor, goal_factors
from republic.agents.illness_choices import illness_factor
from republic.agents.insight_choices import experience_factor
from republic.agents.observation import CitizenObservation, Traits

NIGHT_START = 22 * 60
NIGHT_END = 6 * 60
TRAVEL_COST_PER_TICK = 0.05
OPTIONS_RECORDED = 6  # the best options kept in the record of a decision


def _sum(factors: dict[str, float]) -> float:
    return sum(factors.values())


def larder_target(children: int) -> int:
    """Portions a household likes to hold; more with children to feed."""
    return 6 + 3 * children


def shopping_quantity(c: CitizenObservation) -> int:
    """Portions they mean to buy in one trip."""
    children = c.children if c.life_stage == LifeStage.ADULT else 0
    return max(1, round(2 + 4 * c.personality.conscientiousness)) + 2 * children


def acceptable_wage(c: CitizenObservation) -> int:
    """The lowest wage they would work for; people in need settle for less."""
    return 1 + round(6 * c.personality.greed * (1 - c.money_need))


def is_night(minute: int) -> bool:
    return minute >= NIGHT_START or minute < NIGHT_END


def score_candidates(c: CitizenObservation) -> list[Scored]:
    p = c.personality
    n = c.needs
    minute = c.clock.minute_of_day
    night = is_night(minute)
    evening = 1.0 if 19 * 60 <= minute < NIGHT_START else 0.0
    h = n.hunger / 100
    e = n.energy / 100
    s = n.social / 100
    pur = n.purpose / 100
    mneed = c.money_need
    patience_mult = 1.2 - 0.4 * p.patience
    out: list[Scored] = []
    # Minors do not work, shop or look for jobs; children stay out of the woods.
    adult = c.life_stage == LifeStage.ADULT
    may_forage = c.life_stage in (LifeStage.ADULT, LifeStage.ADOLESCENT)
    kids = c.children if adult else 0
    # Food and money this citizen has promised and means to hand over.
    food_short = c.food_short
    money_short = c.money_short

    def add(sc: Scored) -> None:
        if sc.location_id is not None:
            t = c.travel.get(sc.location_id)
            if t is None:
                return
            if t > 0:
                sc.factors["travel"] = -TRAVEL_COST_PER_TICK * t * patience_mult
        sc.factors.update(goal_factors(c, sc))
        sc.factors.update(day_plan_factor(c, sc))
        sc.factors.update(experience_factor(c, sc))
        sc.factors.update(illness_factor(c, sc))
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
                duration_ticks=c.clock.ticks_for_minutes(10 * 60),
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
    shops = c.shops if not night and adult else ()
    cheapest_price = min((g.price for g in shops), default=0)
    for grocery in shops:
        price = grocery.price
        open_now = grocery.opens <= minute < grocery.closes
        target = larder_target(kids)
        shortage = 1 - min(c.food, target) / target
        afford = c.balance >= price
        qty = shopping_quantity(c)
        factors = {
            "shortage": 0.9 * shortage,
            "hunger": 0.8 * h * shortage + (2.2 * h**2 if c.food == 0 else 0.0),
            "planning": 0.15 * p.conscientiousness * shortage,
            "affordability": 0.1 if afford else -2.0,
            "believed_stock": -0.7 * grocery.empty_confidence,
            "hours": 0.0 if open_now else -0.6,
            "found_closed": -1.0 if grocery.found_closed else 0.0,
            "closing": -1.2
            if minute + c.travel.get(grocery.location_id, 0) * c.clock.tick_minutes
            >= grocery.closes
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
                duration_ticks=c.clock.ticks_for_minutes(150),
            )
        )

    # Work a shift.
    employer = c.employer
    if employer is not None and adult:
        start, end = employer.start, employer.end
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
                    duration_ticks=max(1, (end - minute) // c.clock.tick_minutes),
                )
            )
        if c.unpaid_wage_ticks >= 8 and not employer.owner:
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
        for biz in c.vacancies:
            wage = biz.wage
            if wage < acceptable_wage(c):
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
                        "confidence": 0.3 * biz.confidence - 0.15,
                        "wage": 0.03 * wage,
                    },
                    duration_ticks=c.clock.ticks_for_minutes(180),
                )
            )

    # Read the notice board.
    if not night:
        stale = c.stale_openings
        board_factors = {
            "job_search": (0.55 if stale else 0.15) if employer is None and adult else 0.0,
            "curiosity": 0.2 * p.curiosity,
            "baseline": -0.1,
        }
        if adult and c.house_hunting:
            # Looking for a place and knowing of nothing they could take today.
            board_factors["house_hunting"] = 0.25 if c.has_listings else 0.6
        add(
            Scored(
                kind=IntentionKind.READ_BOARD,
                location_id=c.square_id,
                factors=board_factors,
                duration_ticks=c.clock.ticks_for_minutes(120),
            )
        )

    # Socialise in a public place.
    if not night:
        for loc_id in (c.park_id, c.square_id):
            crowd = c.crowd_here if c.location_id == loc_id else 0
            add(
                Scored(
                    kind=IntentionKind.SOCIALIZE,
                    location_id=loc_id,
                    factors={
                        "loneliness": 1.4 * s**1.2 * (0.5 + p.extraversion),
                        "evening": 0.2 * evening,
                        "crowd": 0.04 * min(crowd, 6),
                        "place": 0.05 if loc_id == c.park_id else 0.0,
                    },
                    duration_ticks=c.clock.ticks_for_minutes(90),
                )
            )

    # Visit a friend whose whereabouts the citizen believes they know.
    if not night and s > 0.3:
        for rel in c.friends:
            add(
                Scored(
                    kind=IntentionKind.VISIT,
                    location_id=rel.whereabouts,
                    target_citizen_id=rel.id,
                    factors={
                        "loneliness": 1.1 * s,
                        "affinity": 0.5 * rel.affinity,
                        "family": 0.2 if rel.family else 0.0,
                    },
                    duration_ticks=c.clock.ticks_for_minutes(90),
                )
            )

    # Forage in the wilds (at night only when desperate).
    if may_forage and (not night or (h > 0.7 and c.food == 0)):
        wild_belief = c.wild_food
        add(
            Scored(
                kind=IntentionKind.FORAGE,
                location_id=c.wilds_id,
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
                duration_ticks=c.clock.ticks_for_minutes(120),
            )
        )

    # Carry out today's plan to found a business (economy/enterprise.py).
    if c.venture_site is not None and adult and not night:
        in_shift = employer is not None and (employer.start - 60 <= minute < employer.end)
        if c.venture_site in c.travel:
            add(
                Scored(
                    kind=IntentionKind.FOUND_BUSINESS,
                    location_id=c.venture_site,
                    factors={
                        "plan": 1.3,
                        "ambition": 0.3 * p.ambition,
                        "hunger": -0.9 * h**2,
                        "fatigue": -0.6 * (1 - e) ** 2,
                        "shift": -1.0 if in_shift else 0.0,
                    },
                    duration_ticks=c.clock.ticks_for_minutes(120),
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
            duration_ticks=c.clock.ticks_for_minutes(60),
        )
    )
    if not night:
        add(
            Scored(
                kind=IntentionKind.WANDER,
                location_id=c.park_id,
                factors={"curiosity": 0.3 * p.curiosity, "openness": 0.2 * p.openness},
                duration_ticks=c.clock.ticks_for_minutes(60),
            )
        )

    # Go where a promise, deal or meeting is to be kept (agreements/).
    lead = c.clock.ticks_for_minutes(90)
    now = c.clock.tick
    for term in c.appointments:
        if not (term.window_start - lead <= now < term.window_end):
            continue
        window_open = 0.3 if now >= term.window_start else 0.0
        if term.owe:
            factors = {
                "promise": 0.7 + 0.8 * p.honesty + 0.2 * p.loyalty,
                "reputation": 0.0 if c.reputation_immune else 0.25 * p.status_desire,
                "window_open": window_open,
            }
            if term.missing_goods:
                factors["missing_goods"] = -0.9
            if term.meeting:
                factors["company"] = 0.3 * term.affinity
        else:
            factors = {
                "expected": 0.3 + 0.6 * term.trust,
                "value": 0.4 * min(1.0, term.worth / (2 * c.food_price)),
                "window_open": window_open,
            }
        add(
            Scored(
                kind=IntentionKind.APPOINTMENT,
                location_id=term.location_id,
                target_citizen_id=term.other_id,
                term_id=term.id,
                factors=factors,
                duration_ticks=max(1, term.window_end - now),
            )
        )

    # Civic life: found or join a council, attend its meetings.
    if adult and not night:
        for sc in civic_candidates(c):
            add(sc)

    # Stealing, and a town guard's round (crime/).
    for sc in crime_candidates(c):
        add(sc)

    out.sort(key=lambda sc: (-sc.utility, sc.kind.value, sc.target or ""))
    return out


def temperature(p: Traits) -> float:
    return 0.10 + 0.22 * (1 - p.conscientiousness) + 0.08 * p.neuroticism


def choose(personality: Traits, scored: list[Scored], roll: float) -> tuple[Scored, list[float]]:
    """Sample in score order using a draw supplied by the engine."""
    tau = temperature(personality)
    best = scored[0].utility
    weights = [math.exp((sc.utility - best) / tau) for sc in scored]
    total = sum(weights)
    probs = [w / total for w in weights]
    acc = 0.0
    chosen = scored[-1]
    for sc, pr in zip(scored, probs, strict=True):
        acc += pr
        if roll < acc:
            chosen = sc
            break
    return chosen, probs


def decision_record(
    tick: int,
    chosen: Scored,
    scored: list[Scored],
    probs: list[float],
    tier: int,
    trigger: str,
    rationale: str | None = None,
) -> DecisionRecord:
    candidates = [
        CandidateScore(
            kind=sc.kind,
            target=sc.target,
            utility=round(sc.utility, 4),
            probability=round(pr, 4),
            factors={k: round(v, 4) for k, v in sc.factors.items()},
        )
        for sc, pr in list(zip(scored, probs, strict=True))[:OPTIONS_RECORDED]
    ]
    top = sorted(chosen.factors.items(), key=lambda kv: (-abs(kv[1]), kv[0]))[:3]
    return DecisionRecord(
        tick=tick,
        tier=tier,
        trigger=trigger,
        chosen=chosen.kind,
        target=chosen.target,
        candidates=candidates,
        top_factors=[(k, round(v, 4)) for k, v in top],
        rationale=rationale,
    )


def to_intention(
    tick: int, travel_allowance: int, sc: Scored, source: IntentionSource
) -> Intention:
    return Intention(
        kind=sc.kind,
        location_id=sc.location_id,
        target_citizen_id=sc.target_citizen_id,
        business_id=sc.business_id,
        quantity=sc.quantity,
        term_id=sc.term_id,
        institution_id=sc.institution_id,
        resource=sc.resource,
        source=source,
        started_tick=tick,
        expires_tick=tick + max(1, sc.duration_ticks) + travel_allowance,
    )
