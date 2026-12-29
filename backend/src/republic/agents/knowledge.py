"""Belief-based estimates shared by personal, household and civic decisions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.demographics.care import dependants
from republic.economy.business import Business, BusinessKind
from republic.memory.store import belief_int, belief_value

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def food_price_at(sim: Simulation, c: Citizen, business_id: str) -> int:
    return max(
        1, belief_int(c, f"price:food:{business_id}", sim.cfg.economy.initial_retail_food_price)
    )


def expected_wage(sim: Simulation, c: Citizen, business_id: str) -> int:
    return belief_int(c, f"wage:{business_id}", sim.cfg.economy.initial_wage_per_tick)


def believes_hiring(c: Citizen) -> bool:
    """Whether they know of an opening at a business they think still trades."""
    return any(
        key.startswith("opening:")
        and belief_int(c, key) > 0
        and belief_value(c, f"closed:{key.removeprefix('opening:')}") is not True
        for key in c.beliefs
    )


MEALS_PER_DAY = 3
MEALS_PER_DEPENDANT = 2  # children eat less than adults


def town_grocery(sim: Simulation) -> Business:
    """The town's founding grocery, open or not."""
    return next(b for b in sim.state.businesses if b.business_kind == BusinessKind.GROCERY)


def known_groceries(sim: Simulation, c: Citizen) -> list[Business]:
    """Shops the citizen knows of and does not believe have closed down.

    Everyone knows the town's founding grocery; others are learned from the
    notice board, conversation or walking in.
    """
    first = town_grocery(sim)
    out: list[Business] = []
    for b in sim.state.businesses:
        if b.business_kind != BusinessKind.GROCERY:
            continue
        if b is not first and f"price:food:{b.id}" not in c.beliefs:
            continue
        closed = c.beliefs.get(f"closed:{b.id}")
        if closed is not None and closed.value is True:
            continue
        out.append(b)
    return out


def believed_food_price(sim: Simulation, c: Citizen) -> int:
    """The cheapest food price the citizen believes they can get."""
    prices = [food_price_at(sim, c, b.id) for b in known_groceries(sim, c)]
    if not prices:
        first = town_grocery(sim)
        return food_price_at(sim, c, first.id)
    return min(prices)


def expected_daily_food_cost(sim: Simulation, c: Citizen) -> int:
    """What the citizen expects to spend on food per day, for their dependants too."""
    price = believed_food_price(sim, c)
    meals = MEALS_PER_DAY + MEALS_PER_DEPENDANT * len(dependants(sim, c))
    return max(1, price * meals)


def money_need(sim: Simulation, c: Citizen) -> float:
    """0 when the citizen has a week of food money, 1 when broke."""
    weekly = expected_daily_food_cost(sim, c) * 7
    return max(0.0, min(1.0, 1.0 - c.balance / weekly))
