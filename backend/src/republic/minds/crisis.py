"""Model minds in a tight spot: hungry and broke, long out of work, or unpaid.

The moments are those of Tier 3 (cognition/triggers.py) and so are the options:
what the scores put on top. The scores' own pick stands in until the model
answers. An answer that comes later changes what they are doing if the same
option is still open to them.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import JsonValue

from republic.agents import experience
from republic.agents.actions import Scored
from republic.agents.citizen import Activity, Citizen
from republic.agents.observation import CitizenObservation
from republic.agents.observe_choices import decision_observation
from republic.agents.utility import choose, score_candidates
from republic.cognition.triggers import MAX_ALLOWED_ACTIONS, SITUATIONS, describe
from republic.minds.desk import Case, decide_now
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

Crisis = tuple[Citizen, str, CitizenObservation, list[Scored]]


def _key(option: Scored) -> str:
    return f"{option.kind.value}:{option.target or ''}"


def think_hard(sim: Simulation, crises: list[Crisis]) -> None:
    """Settle what each of these citizens does now."""
    cases = []
    for c, trigger, view, scored in crises:
        pick, _ = choose(view.personality, scored, sim.rng.decisions.random())
        offered: dict[str, JsonValue] = {}
        for option in [*scored[: MAX_ALLOWED_ACTIONS - 1], pick]:
            offered.setdefault(_key(option), describe(option, view))
        cases.append(Case(c, _key(pick), {"trigger": trigger, "offered": offered}))
    verdicts = decide_now(sim, "crisis", cases)
    for (c, trigger, view, scored), verdict in zip(crises, verdicts, strict=True):
        pick = next(o for o in scored if _key(o) == verdict.choice)
        if verdict.by in ("model", "cache"):
            sim.decide(c, view, scored, trigger, pick, verdict.why)
        else:
            sim.decide(c, view, scored, f"fallback:{trigger}", pick, by_rules=True)


def _ask(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    offered = data["offered"]
    if not isinstance(offered, dict):
        return None
    return Question(
        text="What do you do now?",
        options=[Option(key, str(text)) for key, text in offered.items()],
        considerations=[SITUATIONS[str(data["trigger"])]],
    )


def _change_course(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    """The answer came after they had started on something else."""
    if c.activity == Activity.SLEEPING or c.collapsed:
        return False
    view = decision_observation(sim, c)
    scored = score_candidates(view)
    pick = next((o for o in scored if _key(o) == verdict.choice), None)
    if pick is None:
        return False
    doing = c.intention
    same_place = doing is not None and doing.location_id == pick.location_id
    if doing is not None and same_place and doing.kind == pick.kind:
        return True  # they are at it already
    experience.look_back(sim, c)
    if not same_place:
        c.travel = None
    sim.decide(c, view, scored, str(data["trigger"]), pick, verdict.why)
    return True


register(DecisionKind("crisis", "In a tight spot", Priority.CRISIS, 3, 40, _ask, _change_course))
