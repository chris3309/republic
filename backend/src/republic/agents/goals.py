"""Goals citizens keep for days or weeks: taking them on, tracking headway,
reaching them and giving them up.

- Each morning a citizen reviews the goals they hold. Headway since the best
  morning so far strengthens commitment; a day without it wears commitment
  down, faster for impatient and careless people. Below a threshold the goal
  is given up, and that kind of goal is left alone for a few days.
- Then they may take on new ones: each kind open to them has an appeal (a sum
  of named factors) and a chance of being chosen that day.
- Reaching a goal is noticed the next time they decide what to do.

How goals weigh on choices is in agents/goal_choices.py. Everything measured
here is something the citizen knows: their own money, food, job and home, how
they feel about others, and what they believe about openings and prices.
Rules and numbers: docs/SIMULATION_RULES.md §13. Draws use the `goals` stream.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from republic.agents.citizen import (
    FRIEND_AFFINITY,
    FRIEND_FAMILIARITY,
    Citizen,
    Goal,
    GoalKind,
    GoalStatus,
    LifeStage,
)
from republic.agents.knowledge import believes_hiring, expected_daily_food_cost, money_need
from republic.agents.utility import larder_target
from republic.demographics.care import dependants
from republic.economy import founding
from republic.events.models import EventType
from republic.housing.models import Tenure
from republic.housing.registry import housing_on, tenure
from republic.housing.registry import owned_by as houses_owned_by
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

LONG_TERM = (GoalKind.BUILD_SAVINGS, GoalKind.OWN_HOME, GoalKind.START_BUSINESS)
HEADWAY = 0.005  # smaller gains in progress do not count as getting anywhere
IN_REACH = 0.1  # nobody sets out for a home or business with less than this share of its cost
NEARLY = 0.95  # having the money for a home or a business is not yet having one


# -- the engine's entry points -------------------------------------------------


def daily(sim: Simulation) -> None:
    """Morning: review the goals held, then maybe take on new ones."""
    if not sim.cfg.goals.enabled:
        return
    for c in sim.alive:
        if c.life_stage == LifeStage.INFANT:
            continue
        _review(sim, c)
        _take_on_new(sim, c)


def take_stock(sim: Simulation, c: Citizen) -> None:
    """Before a decision: update progress and notice goals that are reached."""
    if not sim.cfg.goals.enabled:
        return
    for goal in list(c.goals):
        goal.current = measure(sim, c, goal.kind)
        span = goal.target - goal.start
        goal.progress = round(max(0.0, min(1.0, (goal.current - goal.start) / span)), 4)
        if goal.current >= goal.target:
            _finish(sim, c, goal, GoalStatus.ACHIEVED)


# -- measuring -----------------------------------------------------------------


def _friends(sim: Simulation, c: Citizen) -> float:
    """Friends they have, plus how close the nearest other person is to
    becoming one (below 1)."""
    friends = 0
    closest = 0.0
    for rel in c.relationships.values():
        if not sim.citizens[rel.target_id].alive:
            continue
        if rel.label == "friend":
            friends += 1
        elif rel.label in ("acquaintance", "rival"):
            known = min(1.0, rel.familiarity / FRIEND_FAMILIARITY)
            liked = max(0.0, min(1.0, rel.affinity / FRIEND_AFFINITY))
            closest = max(closest, 0.9 * known * liked)
    return friends + closest


def _has_home(sim: Simulation, c: Citizen) -> bool:
    """They own a house, or live in one their partner owns."""
    if houses_owned_by(sim, c.id):
        return True
    partner = sim.citizens.get(c.partner_id) if c.partner_id else None
    return (
        partner is not None
        and partner.home_id == c.home_id
        and tenure(sim, partner) == Tenure.OWNER
    )


def _home_cost(sim: Simulation, c: Citizen) -> float:
    """What they think a house takes: the cheapest one they know is for sale
    (or the usual price), and the reserve a buyer keeps."""
    asked = [
        int(b.value)
        for key, b in c.beliefs.items()
        if key.startswith("sale:") and not isinstance(b.value, str) and b.value > 0
    ]
    hc = sim.cfg.housing
    price = min(asked, default=hc.initial_house_price)
    return price + hc.purchase_reserve_days * expected_daily_food_cost(sim, c)


def _business_cost(sim: Simulation, c: Citizen) -> float:
    """Start-up capital for the cheapest kind of business and a founder's reserve."""
    capital = min(founding.capital_for(sim, kind) for kind in founding.KINDS)
    reserve = sim.cfg.businesses.founder_reserve_days * expected_daily_food_cost(sim, c)
    return max(1.0, capital + reserve)


def measure(sim: Simulation, c: Citizen, kind: GoalKind) -> float:
    """Where the citizen stands on a goal of this kind, as far as they know."""
    if kind == GoalKind.FIND_WORK:
        if c.employer_id is not None:
            return 1.0
        return 0.4 if believes_hiring(c) else 0.0
    if kind == GoalKind.SECURE_FOOD:
        return float(c.food)
    if kind == GoalKind.MAKE_FRIENDS:
        return round(_friends(sim, c), 4)
    if kind == GoalKind.BUILD_SAVINGS:
        return float(c.balance)
    if kind == GoalKind.OWN_HOME:
        if _has_home(sim, c):
            return 1.0
        return round(min(NEARLY, c.balance / _home_cost(sim, c)), 4)
    if founding.owned_by(sim, c):
        return 1.0
    return round(min(NEARLY, c.balance / _business_cost(sim, c)), 4)


# -- taking goals on -----------------------------------------------------------


def appeal(sim: Simulation, c: Citizen, kind: GoalKind) -> dict[str, float] | None:
    """Named factors for taking this goal on today, or None when the question
    does not arise (it is met already, or not open to them)."""
    p = c.personality
    n = c.needs
    if kind == GoalKind.MAKE_FRIENDS:
        return {
            "baseline": -0.5,
            "loneliness": 0.7 * n.social / 100,
            "extraversion": 0.4 * p.extraversion,
            "has_friends": -0.12 * min(5, int(_friends(sim, c))),
        }
    if not c.is_adult:
        return None
    if kind == GoalKind.FIND_WORK:
        if c.employer_id is not None:
            return None
        return {
            "baseline": -0.1,
            "money_need": 0.5 * money_need(sim, c),
            "ambition": 0.3 * p.ambition,
            "purpose": 0.3 * (1 - n.purpose / 100),
        }
    kids = len(dependants(sim, c))
    if kind == GoalKind.SECURE_FOOD:
        larder = larder_target(kids)
        if c.food * 2 >= larder:
            return None
        return {
            "baseline": -0.2,
            "shortage": 0.6 * (1 - c.food / larder),
            "hunger": 0.3 * n.hunger / 100,
            "planning": 0.3 * p.conscientiousness,
            "children": 0.1 * min(kids, 3),
        }
    # Long-term goals: people who are going hungry do not plan far ahead.
    hungry = -1.0 * max(0.0, n.hunger / 100 - 0.5)
    if kind == GoalKind.BUILD_SAVINGS:
        return {
            "baseline": -0.95,
            "greed": 0.4 * p.greed,
            "ambition": 0.25 * p.ambition,
            "planning": 0.25 * p.conscientiousness,
            "insecurity": 0.2 * money_need(sim, c),
            "hunger": hungry,
        }
    if kind == GoalKind.OWN_HOME:
        if not housing_on(sim) or _has_home(sim, c):
            return None
        if measure(sim, c, kind) < IN_REACH:
            return None
        return {
            "baseline": -0.75,
            "ambition": 0.25 * p.ambition,
            "status": 0.3 * p.status_desire,
            "planning": 0.2 * p.conscientiousness,
            "children": 0.1 * min(kids, 3),
            "homeless": 0.4 if tenure(sim, c) == Tenure.HOMELESS else 0.0,
            "money_need": -0.3 * money_need(sim, c),
            "hunger": hungry,
        }
    if not sim.cfg.businesses.enabled or founding.owned_by(sim, c):
        return None
    if measure(sim, c, kind) < IN_REACH:
        return None
    return {
        "baseline": -0.8,
        "ambition": 0.5 * p.ambition,
        "risk": 0.3 * (p.risk_tolerance - 0.5),
        "status": 0.2 * p.status_desire,
        "unemployed": 0.1 if c.employer_id is None else 0.0,
        "past_failures": -0.3 * c.ventures_failed,
        "money_need": -0.3 * money_need(sim, c),
        "hunger": hungry,
    }


def _aim(sim: Simulation, c: Citizen, kind: GoalKind, now: float) -> tuple[str, float, float]:
    """Description, starting measure and target of a new goal."""
    if kind == GoalKind.FIND_WORK:
        return "Find a job", 0.0, 1.0
    if kind == GoalKind.SECURE_FOOD:
        larder = larder_target(len(dependants(sim, c)))
        return f"Stock up to {larder} portions of food", now, float(larder)
    if kind == GoalKind.MAKE_FRIENDS:
        more = 2 if c.personality.extraversion > 0.6 else 1
        what = "Make two new friends" if more == 2 else "Make a new friend"
        return what, now, float(int(now) + more)
    if kind == GoalKind.BUILD_SAVINGS:
        # Half as much again, or at least a week of food money, in round hundreds.
        extra = max(c.balance // 2, 7 * expected_daily_food_cost(sim, c))
        target = math.ceil((c.balance + extra) / 100) * 100
        return f"Save up {target:,} credits", now, float(target)
    if kind == GoalKind.OWN_HOME:
        return "Own a home", 0.0, 1.0
    return "Start a business", 0.0, 1.0


def _recently_given_up(sim: Simulation, c: Citizen, kind: GoalKind) -> bool:
    wait = sim.cfg.goals.cooldown_days * sim.clock.ticks_per_day
    return any(
        g.kind == kind
        and g.status == GoalStatus.ABANDONED
        and g.resolved_tick is not None
        and sim.clock.tick - g.resolved_tick < wait
        for g in c.past_goals
    )


def _take_on_new(sim: Simulation, c: Citizen) -> None:
    cfg = sim.cfg.goals
    held = [g.kind for g in c.goals]
    wanted: list[tuple[float, GoalKind, dict[str, float]]] = []
    for kind in GoalKind:  # an Enum iterates in the order its members are written
        if kind in held or _recently_given_up(sim, c, kind):
            continue
        factors = appeal(sim, c, kind)
        if factors is None:
            continue
        total = sum(factors.values())
        chance = 1.0 / (1.0 + math.exp(-total / cfg.adoption_temperature))
        if sim.rng.goals.random() < chance:
            wanted.append((total, kind, factors))
    wanted.sort(key=lambda w: -w[0])  # most appealing first; ties keep their order
    for _, kind, factors in wanted:
        if len(c.goals) >= cfg.max_active:
            return
        long_term = sum(1 for g in c.goals if g.kind in LONG_TERM)
        if kind in LONG_TERM and long_term >= cfg.max_long_term:
            continue
        _set_goal(sim, c, kind, factors)


def _set_goal(sim: Simulation, c: Citizen, kind: GoalKind, factors: dict[str, float]) -> Goal:
    now = measure(sim, c, kind)
    description, start, target = _aim(sim, c, kind, now)
    progress = round(max(0.0, min(1.0, (now - start) / (target - start))), 4)
    goal = Goal(
        kind=kind,
        description=description,
        horizon="long" if kind in LONG_TERM else "short",
        adopted_tick=sim.clock.tick,
        commitment=sim.cfg.goals.initial_commitment,
        start=start,
        target=target,
        current=now,
        progress=progress,
        best_progress=progress,
        factors={k: round(v, 4) for k, v in factors.items()},
    )
    c.goals.append(goal)
    _count(sim.state.goal_stats.adopted, kind)
    sim.emit(
        EventType.GOAL_SET,
        f"{c.name} set a goal: {_in_a_sentence(goal)}.",
        [c.id],
        c.location_id,
        data={"goal": kind.value, "target": target},
        importance=0.15,
    )
    return goal


# -- reviewing and finishing ---------------------------------------------------


def _review(sim: Simulation, c: Citizen) -> None:
    """A morning's look at each goal: closer than ever before, or stuck?"""
    cfg = sim.cfg.goals
    take_stock(sim, c)
    persistence = (c.personality.patience + c.personality.conscientiousness) / 2
    for goal in list(c.goals):
        if goal.progress > goal.best_progress + HEADWAY:
            goal.best_progress = goal.progress
            goal.commitment = round(min(1.0, goal.commitment + cfg.commitment_gain), 4)
            continue
        loss = cfg.commitment_loss * (1.5 - persistence)
        goal.commitment = round(max(0.0, goal.commitment - loss), 4)
        if goal.commitment < cfg.abandon_below:
            _finish(sim, c, goal, GoalStatus.ABANDONED)


def _finish(sim: Simulation, c: Citizen, goal: Goal, status: GoalStatus) -> None:
    cfg = sim.cfg.goals
    tick = sim.clock.tick
    achieved = status == GoalStatus.ACHIEVED
    long_term = goal.kind in LONG_TERM
    goal.status = status
    goal.resolved_tick = tick
    c.goals = [g for g in c.goals if g is not goal]
    c.past_goals = [*c.past_goals, goal][-cfg.history_kept :]
    change = cfg.purpose_change if achieved else -cfg.purpose_change
    c.needs.purpose = max(0.0, min(100.0, c.needs.purpose + change))
    stats = sim.state.goal_stats
    _count(stats.achieved if achieved else stats.abandoned, goal.kind)
    what = _in_a_sentence(goal)
    ev = sim.emit(
        EventType.GOAL_ACHIEVED if achieved else EventType.GOAL_ABANDONED,
        f"{c.name} reached a goal: {what}." if achieved else f"{c.name} gave up on a goal: {what}.",
        [c.id],
        c.location_id,
        data={
            "goal": goal.kind.value,
            "days_held": (tick - goal.adopted_tick) // sim.clock.ticks_per_day,
            "progress": goal.progress,
        },
        importance=0.45 if long_term else 0.2,
    )
    remember(
        c,
        tick,
        MemoryKind.ACHIEVEMENT if achieved else MemoryKind.EPISODIC,
        f"I did what I set out to do: {what}." if achieved else f"I gave up trying to {what}.",
        0.7 if long_term else 0.35,
        0.5 if achieved else -0.35,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["goal", goal.kind.value],
        capacity=sim.cfg.memory.capacity,
    )


def _in_a_sentence(goal: Goal) -> str:
    return goal.description[0].lower() + goal.description[1:]


def _count(counter: dict[str, int], kind: GoalKind) -> None:
    counter[kind.value] = counter.get(kind.value, 0) + 1
