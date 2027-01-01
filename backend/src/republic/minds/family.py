"""Model minds on having a child and on finding a partner."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.demographics import births, partnership
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)
from republic.minds.words import Words, bond, considerations

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

CHILD: Words = {
    "nurture": ("You like looking after others.", ""),
    "money_need": ("", "Money is tight."),
    "food_stock": ("There is enough food in the house.", "There is hardly any food in the house."),
    "health": ("", "Your health is poor."),
    "children": ("", "You already have children to raise."),
    "crowding": ("", "Your home is crowded."),
    "planning": ("", "You have no job at the moment."),
    "time_left": ("You will soon be too old to have children.", ""),
}


def _attached(c: Citizen, other_id: str) -> str:
    attachment = c.relationship(other_id).attachment
    if attachment >= 0.6:
        return "You are deeply in love with them."
    if attachment >= 0.3:
        return "You have grown fond of them."
    return "You do not feel much for them."


def _ask_child(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    if c.partner_id is None or c.family_plan is None:
        return None
    name = sim.name_of(c.partner_id)
    return Question(
        text=f"Do you want to have a child with {name} now?",
        options=[Option("yes", "yes, try for a child"), Option("no", "no, not now")],
        considerations=[
            bond(sim, c, c.partner_id),
            _attached(c, c.partner_id),
            *considerations(c.family_plan.factors, CHILD),
        ],
    )


def _decide_child(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    return births.made_up_mind(sim, c, verdict.choice == "yes", verdict.by)


register(DecisionKind("child", "Having a child", Priority.LIFE, 1, 20, _ask_child, _decide_child))


# -- partners ------------------------------------------------------------------


def _other(sim: Simulation, c: Citizen, data: Data) -> Citizen | None:
    """The person it is about, if the two could still become partners."""
    other = sim.citizens.get(str(data["other"]))
    if other is None or c.partner_id is not None or other.partner_id is not None:
        return None
    return other if partnership.may_partner(sim, c, other) else None


def _how_they_match(sim: Simulation, c: Citizen, other: Citizen) -> list[str]:
    fit = partnership.compatibility(sim, c, other)
    match = "a lot" if fit >= 0.5 else "a little" if fit >= 0.2 else "hardly anything"
    return [
        bond(sim, c, other.id),
        _attached(c, other.id),
        f"The two of you have {match} in common.",
    ]


def _ask_propose(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    other = _other(sim, c, data)
    if other is None:
        return None
    return Question(
        text=f"Do you ask {other.name} to be your partner?",
        options=[Option("ask", f"ask {other.first_name} now"), Option("wait", "wait, or leave it")],
        considerations=_how_they_match(sim, c, other),
    )


def _propose(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    other = _other(sim, c, data)
    if other is None:
        return False
    if verdict.choice == "ask":
        partnership.propose(sim, c, other)
    return True


def _ask_accept(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    other = _other(sim, c, data)
    if other is None:
        return None
    return Question(
        text=f"{other.name} asks you to be their partner. What do you say?",
        options=[Option("yes", "yes"), Option("no", "no")],
        considerations=_how_they_match(sim, c, other),
    )


def _accept(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    other = _other(sim, c, data)
    if other is None:
        return False
    if verdict.choice == "yes":
        partnership.form_partnership(sim, other, c)
    else:
        partnership.decline(sim, other, c)
    return True


register(
    DecisionKind(
        "propose",
        "Asking someone to be their partner",
        Priority.LIFE,
        1,
        10,
        _ask_propose,
        _propose,
    )
)
register(DecisionKind("accept", "Answering a proposal", Priority.LIFE, 2, 10, _ask_accept, _accept))
