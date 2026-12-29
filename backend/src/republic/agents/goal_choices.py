"""How the goals a citizen holds weigh on their choices.

Goals never add or remove an option. They add one named factor to the options
that serve them, next to needs, personality and beliefs, so a decision's record
shows when a goal tipped it. This module only sees detached values; the
goals themselves are kept by agents/goals.py.

Weights are documented in docs/DECISION_ENGINE.md; keep the two in sync.
"""

from __future__ import annotations

from collections.abc import Iterable

from republic.agents.citizen import Goal, GoalKind, IntentionKind
from republic.agents.observation import CitizenObservation, PersonalNeeds

# Which intentions serve a goal, and how strongly (at full commitment).
PULL: dict[GoalKind, dict[IntentionKind, float]] = {
    GoalKind.FIND_WORK: {IntentionKind.SEEK_JOB: 0.4, IntentionKind.READ_BOARD: 0.25},
    GoalKind.SECURE_FOOD: {IntentionKind.BUY_FOOD: 0.3, IntentionKind.FORAGE: 0.3},
    GoalKind.MAKE_FRIENDS: {IntentionKind.SOCIALIZE: 0.3, IntentionKind.VISIT: 0.35},
    GoalKind.BUILD_SAVINGS: {IntentionKind.WORK: 0.3, IntentionKind.SEEK_JOB: 0.25},
    GoalKind.OWN_HOME: {
        IntentionKind.WORK: 0.2,
        IntentionKind.SEEK_JOB: 0.2,
        IntentionKind.READ_BOARD: 0.2,
    },
    GoalKind.START_BUSINESS: {
        IntentionKind.FOUND_BUSINESS: 0.4,
        IntentionKind.WORK: 0.2,
        IntentionKind.SEEK_JOB: 0.1,
    },
}


def factor_name(kind: GoalKind) -> str:
    return f"goal_{kind.value}"


def focus(needs: PersonalNeeds, kind: GoalKind) -> float:
    """0..1: how much attention is left for a goal. Hunger above 50 and energy
    below 40 crowd goals out, except that hunger never distracts from food."""
    rested = min(1.0, needs.energy / 40)
    if kind == GoalKind.SECURE_FOOD:
        return rested
    return min(rested, (100 - needs.hunger) / 50)


def goal_factors(c: CitizenObservation, intention: IntentionKind) -> dict[str, float]:
    """The factors a citizen's goals add to an option of this kind."""
    if intention == IntentionKind.READ_BOARD and c.read_board_today:
        return {}  # notices go up once a day: reading them again gets nobody further
    out: dict[str, float] = {}
    for goal in c.goals:
        weight = PULL[goal.kind].get(intention, 0.0) * goal.strength * focus(c.needs, goal.kind)
        if weight > 0:
            out[factor_name(goal.kind)] = weight
    return out


def daily_goal_factor(
    goals: Iterable[Goal], kind: GoalKind, weight: float, influence: float
) -> dict[str, float]:
    """The same for the once-a-day decisions (starting a business, moving house)."""
    for goal in goals:
        if goal.kind == kind and goal.commitment * influence > 0:
            return {factor_name(kind): weight * goal.commitment * influence}
    return {}


def summary(goal: Goal, tick: int, ticks_per_day: int) -> str:
    """A goal as the citizen would put it to themselves (Tier 3 context)."""
    days = (tick - goal.adopted_tick) // ticks_per_day
    held = "since today" if days == 0 else f"for {days} day{'s' if days != 1 else ''}"
    return f"{goal.description} ({round(goal.progress * 100)}% there, held {held})"
