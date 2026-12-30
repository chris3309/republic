"""Looking things up in the record of thefts, and what a citizen knows of them.

Nothing here changes the world, and it imports none of the other crime modules,
so laws and views can use it as well.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.crime.models import Guard, Theft
from republic.economy.ledger import FOOD
from republic.memory.models import Belief
from republic.memory.store import belief_int

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

THEFT_KEY = "theft:"  # + the theft's id; the value is who they think did it
FINED_KEY = "fined:"  # + the theft's id; the value is the fine in credits


def theft_by_id(sim: Simulation, theft_id: str) -> Theft | None:
    return next((t for t in talked_about(sim) if t.id == theft_id), None)


def talked_about(sim: Simulation) -> list[Theft]:
    """Every theft on record, and those somebody made up."""
    crime = sim.state.crime
    return [*crime.thefts, *crime.invented]


def accusations(c: Citizen) -> dict[str, Belief]:
    """What this citizen believes about who stole, by theft."""
    return {
        key.removeprefix(THEFT_KEY): b for key, b in c.beliefs.items() if key.startswith(THEFT_KEY)
    }


def fines_heard_of(c: Citizen) -> int:
    """Thefts they heard someone was fined for."""
    return sum(key.startswith(FINED_KEY) for key in c.beliefs)


def believed_law(c: Citizen, rule_type: str) -> int:
    """What they believe such a law says (0: they know of none in force)."""
    return max(
        (
            belief_int(c, key)
            for key in c.beliefs
            if key.startswith("law:") and key.endswith(f":{rule_type}")
        ),
        default=0,
    )


def recent_losses(sim: Simulation, c: Citizen) -> int:
    """Thefts they know they were the victim of. An owner feels for their shop."""
    return sum(
        t.noticed_tick is not None and (t.victim_id == c.id or owner_of(sim, t.victim_id) == c.id)
        for t in sim.state.crime.thefts
    )


def recent_thefts(sim: Simulation, c: Citizen) -> int:
    """What they have on their own conscience."""
    return sum(t.thief_id == c.id for t in sim.state.crime.thefts)


def owner_of(sim: Simulation, holder_id: str) -> str | None:
    biz = sim.businesses.get(holder_id)
    return biz.owner_id if biz is not None else None


def goods(theft: Theft) -> str:
    """What was taken: "3 portions of food", "120 credits"."""
    if theft.resource == FOOD:
        return f"{theft.amount} portion{'' if theft.amount == 1 else 's'} of food"
    return f"{theft.amount} credit{'' if theft.amount == 1 else 's'}"


def guard_post(sim: Simulation, c: Citizen) -> Guard | None:
    """Their post as a town guard. A job elsewhere takes its place."""
    if c.employer_id is not None:
        return None
    return next((g for g in sim.state.crime.guards if g.citizen_id == c.id), None)


def on_duty(sim: Simulation, c: Citizen) -> bool:
    cfg = sim.cfg.crime
    hours = cfg.guard_start_minute <= sim.clock.minute_of_day < cfg.guard_end_minute
    return hours and guard_post(sim, c) is not None


def describe_belief(sim: Simulation, key: str, value: object) -> str | None:
    if key.startswith(FINED_KEY):
        theft = theft_by_id(sim, key.removeprefix(FINED_KEY))
        who = sim.name_of(theft.punished_id) if theft and theft.punished_id else "someone"
        return f"that {who} was fined {value} credits for theft"
    if not key.startswith(THEFT_KEY):
        return None
    theft = theft_by_id(sim, key.removeprefix(THEFT_KEY))
    if theft is None:
        return f"that {sim.name_of(str(value))} is a thief"
    return (
        f"that {sim.name_of(str(value))} stole {goods(theft)} from {sim.name_of(theft.victim_id)}"
    )
