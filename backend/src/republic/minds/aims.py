"""Model minds on their goals: which one to take on, and how to go about it."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents import goals, planning, plans
from republic.agents.citizen import Citizen, GoalKind
from republic.agents.goal_choices import in_a_sentence
from republic.agents.goal_measures import measure
from republic.agents.observe_choices import decision_observation
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)
from republic.minds.words import Words, considerations, listed

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

# Why a goal might appeal, or not (the factors in agents/goals.py).
WHY: Words = {
    "loneliness": ("you feel lonely", ""),
    "has_friends": ("", "you have friends already"),
    "money_need": ("money is tight", "money is too tight for it now"),
    "insecurity": ("money is tight", ""),
    "purpose": ("you have little to do", ""),
    "shortage": ("there is little food in the house", ""),
    "children": ("you have children to look after", ""),
    "homeless": ("you have nowhere to live", ""),
    "unemployed": ("you have no job", ""),
    "hunger": ("you are hungry", "you are too hungry to think far ahead"),
    "past_failures": ("", "a business of yours has failed before"),
    "experience": ("it has worked out for you before", "it has not worked out for you before"),
}
HOPE: Words = {
    "promise": ("it could get you there", ""),
    "effort": ("", "it takes some effort"),
    "experience": ("it has worked for you before", "it has not worked for you before"),
    "insight": ("you have had good experiences with it", "you have had bad experiences with it"),
}


def _because(factors: dict[str, float], words: Words) -> str:
    reasons = considerations(factors, words, most=2)
    return f" ({'; '.join(reasons)})" if reasons else ""


def _ask_goal(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    options = [
        Option(
            kind.value,
            in_a_sentence(goals.aim(sim, c, kind, measure(sim, c, kind))[0])
            + _because(factors, WHY),
        )
        for kind, factors in goals.open_goals(sim, c).items()
        if goals.has_room_for(sim, c, kind)
    ]
    if not options:
        return None
    held = listed([in_a_sentence(g.description) for g in c.goals])
    return Question(
        text="Do you set yourself a new goal for the coming days?",
        options=[Option(goals.NO_GOAL, "no new goal now"), *options],
        considerations=[f"You are already trying to {held}."] if held else [],
    )


def _decide_goal(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    if verdict.by in ("model", "cache"):
        if verdict.choice == goals.NO_GOAL:
            return True
        return goals.take_on(sim, c, GoalKind(verdict.choice), verdict.by)
    wanted = data["wanted"]  # the rules can take on more than one in a morning
    for kind in wanted if isinstance(wanted, list) else []:
        goals.take_on(sim, c, GoalKind(str(kind)), verdict.by)
    return True


register(DecisionKind("goal", "Setting a goal", Priority.LIFE, 1, 30, _ask_goal, _decide_goal))


def _ask_approach(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    goal = next((g for g in c.goals if g.kind == data["goal"]), None)
    if goal is None:
        return None
    view = decision_observation(sim, c)
    tried = [f"you tried to {t.description} before" for t in goal.tried[-1:]]
    return Question(
        text=f"You want to {in_a_sentence(goal.description)}. How do you go about it?",
        options=[
            Option(plans.NO_PLAN, "leave it for today"),
            *(
                Option(
                    way.approach.value,
                    planning.METHODS[way.approach].description + _because(way.factors, HOPE),
                )
                for way in plans.ways(sim, c, view, goal)
                if plans.days_for(sim, c, view, goal, way)
            ),
        ],
        topic=goal.kind.value,
        facts=[f"You are {round(goal.progress * 100)}% of the way there."],
        considerations=[s[0].upper() + s[1:] + "." for s in tried],
    )


def _decide_approach(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    return plans.made_up_mind(sim, c, str(data["goal"]), verdict.choice, verdict.by)


register(
    DecisionKind(
        "approach", "Planning ahead", Priority.LIFE, 3, 40, _ask_approach, _decide_approach
    )
)
