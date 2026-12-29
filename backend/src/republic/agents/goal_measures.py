"""Where a citizen stands on a goal, as far as they know.

Everything measured here is something the citizen knows: their own money, food,
job and home, how they feel about others, and what they believe about openings
and prices. Used to track goals (agents/goals.py) and to plan (agents/plans.py).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import FRIEND_AFFINITY, FRIEND_FAMILIARITY, Citizen, GoalKind
from republic.agents.knowledge import believes_hiring, expected_daily_food_cost
from republic.economy import founding
from republic.housing.models import Tenure
from republic.housing.registry import owned_by as houses_owned_by
from republic.housing.registry import tenure

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

NEARLY = 0.95  # having the money for a home or a business is not yet having one


def count_friends(sim: Simulation, c: Citizen) -> float:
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


def has_home(sim: Simulation, c: Citizen) -> bool:
    """They own a house, or live in one their partner owns."""
    if houses_owned_by(sim, c.id):
        return True
    partner = sim.citizens.get(c.partner_id) if c.partner_id else None
    return (
        partner is not None
        and partner.home_id == c.home_id
        and tenure(sim, partner) == Tenure.OWNER
    )


def home_cost(sim: Simulation, c: Citizen) -> float:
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


def business_cost(sim: Simulation, c: Citizen) -> float:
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
        return round(count_friends(sim, c), 4)
    if kind == GoalKind.BUILD_SAVINGS:
        return float(c.balance)
    if kind == GoalKind.OWN_HOME:
        if has_home(sim, c):
            return 1.0
        return round(min(NEARLY, c.balance / home_cost(sim, c)), 4)
    if founding.owned_by(sim, c):
        return 1.0
    return round(min(NEARLY, c.balance / business_cost(sim, c)), 4)
