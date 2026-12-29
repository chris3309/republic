"""How the goals a citizen holds weigh on their choices.

Goals never add or remove an option. They add one named factor to the options
that serve them, next to needs, personality and beliefs, so a decision's record
shows when a goal tipped it. This module only sees detached values; the
goals themselves are kept by agents/goals.py.

With a plan (agents/plans.py), the step that is due now gets a second named
factor, and the goal pulls less towards anything else: it has its time.

Weights are documented in docs/DECISION_ENGINE.md; keep the two in sync.
"""

from __future__ import annotations

from collections.abc import Iterable

from republic.agents.actions import Scored
from republic.agents.citizen import Goal, GoalKind, IntentionKind, StepStatus
from republic.agents.observation import CitizenObservation, HeldGoal, PersonalNeeds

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


PLAN_PULL = 0.8  # of a step that is due, at full commitment and average discipline


def factor_name(kind: GoalKind) -> str:
    return f"goal_{kind.value}"


def plan_factor_name(kind: GoalKind) -> str:
    return f"plan_{kind.value}"


def focus(needs: PersonalNeeds, kind: GoalKind) -> float:
    """0..1: how much attention is left for a goal. Hunger above 50 and energy
    below 40 crowd goals out, except that hunger never distracts from food."""
    return _attention(needs, for_food=kind == GoalKind.SECURE_FOOD)


def _attention(needs: PersonalNeeds, for_food: bool) -> float:
    rested = min(1.0, needs.energy / 40)
    return rested if for_food else min(rested, (100 - needs.hunger) / 50)


def _is_due(goal: HeldGoal, option: Scored) -> bool:
    return (
        goal.due is not None
        and goal.due.kind == option.kind
        and goal.due.target in (None, option.business_id, option.location_id)
    )


def day_plan_factor(c: CitizenObservation, option: Scored) -> dict[str, float]:
    """What a model mind's plan for the day adds to an option whose hour has
    come: as much as a step of a plan for a goal, crowded out the same way."""
    names = (None, option.target, option.location_id, option.term_id)
    due = next((d for d in c.mind_plan if d.kind == option.kind and d.target in names), None)
    if due is None:
        return {}
    for_food = option.kind in (IntentionKind.BUY_FOOD, IntentionKind.FORAGE)
    pull = PLAN_PULL * due.strength * _attention(c.needs, for_food)
    return {"mind_plan": pull} if pull > 0 else {}


def goal_factors(c: CitizenObservation, option: Scored) -> dict[str, float]:
    """The factors a citizen's goals and plans add to an option."""
    if option.kind == IntentionKind.READ_BOARD and c.read_board_today:
        return {}  # notices go up once a day: reading them again gets nobody further
    out: dict[str, float] = {}
    for goal in c.goals:
        attention = focus(c.needs, goal.kind)
        weight = PULL[goal.kind].get(option.kind, 0.0) * goal.strength * attention
        if goal.due is not None and _is_due(goal, option):
            planned = PLAN_PULL * goal.due.strength * attention
            if planned > 0:
                out[plan_factor_name(goal.kind)] = planned
        else:
            weight *= goal.off_plan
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


def in_a_sentence(description: str) -> str:
    return description[0].lower() + description[1:]


def summary(goal: Goal, tick: int, ticks_per_day: int) -> str:
    """A goal as the citizen would put it to themselves (Tier 3 context)."""
    days = (tick - goal.adopted_tick) // ticks_per_day
    held = "since today" if days == 0 else f"for {days} day{'s' if days != 1 else ''}"
    text = f"{goal.description} ({round(goal.progress * 100)}% there, held {held})"
    if goal.plan is None:
        return text
    text += f"; plan: {goal.plan.description}"
    ahead = [s for s in goal.plan.steps if s.status == StepStatus.PLANNED and s.to_tick > tick]
    if ahead:
        text += f"; next step: {ahead[0].what} {_when(ahead[0].from_tick, tick, ticks_per_day)}"
    return text


def _when(from_tick: int, tick: int, ticks_per_day: int) -> str:
    if from_tick <= tick:
        return "now"
    # Counted in days from now, which is close enough for a reminder.
    days = round((from_tick - tick) / ticks_per_day)
    return "later today" if days == 0 else "tomorrow" if days == 1 else f"in {days} days"
