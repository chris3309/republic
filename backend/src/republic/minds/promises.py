"""Model minds on their word: whether they mean a promise, and whether they keep it.

Both are needed at once, so the rules' choice stands in until the model
answers. An answer that comes later still counts where it can: they can come
to mean a promise (or stop meaning it) as long as it is open, and hand over
what they owe if the two are still together.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.agreements import keeping
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)
from republic.minds.words import bond

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def _standing(sim: Simulation, c: Citizen) -> list[str]:
    if keeping.is_immune(sim, c.id):
        return ["Nobody ever holds a broken promise against you."]
    return ["People hear about it when someone breaks their word."]


def _ask_mean(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    return Question(
        text="Do you mean this promise?",
        options=[
            Option(keeping.MEANT, "yes, you intend to keep it"),
            Option(keeping.PRETENDED, "no, you only say it"),
        ],
        facts=[f"You are agreeing to this: {data['what']}."],
        considerations=[bond(sim, c, str(data["to"])), *_standing(sim, c)],
    )


def _meant(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    found = keeping.open_term(sim, c, str(data["term"]))
    if found is None:
        return False
    found[1].sincere = verdict.choice == keeping.MEANT
    return True


register(DecisionKind("mean_promise", "Meaning a promise", Priority.LIFE, 3, 30, _ask_mean, _meant))


def _ask_keep(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    found = keeping.open_term(sim, c, str(data["term"]))
    if found is None:
        return None
    term = found[1]
    other = sim.citizens[term.to_id]
    meant = "You meant it" if term.sincere else "You never really meant it"
    return Question(
        text=f"{other.first_name} is here. Do you hand over what you promised?",
        options=[
            Option(keeping.KEEP, "yes, keep your word now"),
            Option(keeping.HOLD_BACK, "no, not now"),
        ],
        facts=[f"The promise: {keeping.describe_term(sim, term)}."],
        considerations=[f"{meant} when you promised.", bond(sim, c, other.id), *_standing(sim, c)],
    )


def _keep(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    term_id = str(data["term"])
    if verdict.choice == keeping.KEEP:
        return keeping.hand_over_after_all(sim, c, term_id)
    return keeping.open_term(sim, c, term_id) is not None


register(DecisionKind("keep_promise", "Keeping a promise", Priority.LIFE, 4, 40, _ask_keep, _keep))
