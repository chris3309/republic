"""Model minds on where to live, and landlords on tenants who do not pay."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.housing import market, rent
from republic.housing.registry import residents
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)
from republic.minds.words import Words, bond, considerations, count, listed, stakes

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

MOST_PLACES = 5

MOVE: Words = {
    "homeless": ("You have nowhere to live and sleep rough.", ""),
    "independence": ("You still live with your parents.", ""),
    "former_partner": ("You share your home with someone you separated from.", ""),
    "crowding": ("Your home is crowded.", ""),
    "rent_burden": ("The rent takes a large part of what you earn.", ""),
    "arrears": ("You are behind with the rent.", ""),
    "own_a_home": ("You could afford a home of your own.", ""),
    "settled": ("", "You are used to where you live."),
    "money_need": ("", "Money is tight."),
}


def _place(sim: Simulation, c: Citizen, option: str) -> str:
    kind, _, house_id = option.partition(":")
    name = sim.locations[house_id].name
    if kind == "claim":
        return f"move into {name}, which stands empty and belongs to nobody"
    belief = c.beliefs.get(f"{'rent' if kind == 'rent' else 'sale'}:{house_id}")
    price = belief.value if belief is not None else "?"
    if kind == "rent":
        return f"rent {name} for {price} credits a day"
    return f"buy {name} for {price} credits"


def _ask_home(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    plan = c.housing_plan
    if plan is None or not plan.options:
        return None  # they know of nowhere to go
    ranked = sorted(plan.options, key=lambda o: (-plan.options[o], o))[:MOST_PLACES]
    places = [Option(o, _place(sim, c, o)) for o in ranked]
    return Question(
        text="Do you move house today, and where to?",
        options=[Option(market.STAY, "stay where you are"), *places],
        topic="; ".join(p.text for p in places),  # another price is another question
        considerations=considerations(plan.move_factors, MOVE),
    )


def _decide_home(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    return market.made_up_mind(sim, c, verdict.choice, verdict.by)


register(DecisionKind("home", "Moving house", Priority.LIFE, 1, 20, _ask_home, _decide_home))


# -- evictions -------------------------------------------------------------------


def _ask_evict(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    house = str(data["house"])
    if not rent.may_evict(sim, c, house):
        return None
    lease = sim.properties[house].lease
    assert lease is not None
    tenants = rent.tenants(sim, house)
    kids = len(residents(sim, house)) - len(tenants)
    names = listed([t.name for t in tenants])
    return Question(
        text=f"Do you put {names} out of {sim.locations[house].name}?",
        options=[
            Option("evict", "evict them today; what they owe is written off"),
            Option("wait", "let them stay and hope they pay"),
        ],
        facts=[f"They owe you {count(lease.arrears, 'credit')}."],
        considerations=[
            f"Your tenants have not paid the full rent {count(lease.missed_payments, 'time')} "
            "in a row.",
            f"What they owe you is worth {stakes(sim, c, lease.arrears)}.",
            *(["They have children living with them."] if kids > 0 else []),
            *(bond(sim, c, t.id) for t in tenants[:2]),
        ],
    )


def _decide_evict(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    house = str(data["house"])
    if not rent.may_evict(sim, c, house):
        return False
    if verdict.choice == "evict":
        rent.evict(sim, sim.properties[house])
    return True


register(DecisionKind("evict", "Evicting tenants", Priority.LIFE, 2, 10, _ask_evict, _decide_evict))
