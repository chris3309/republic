"""The daily housing rules, run at 06:00 after the economy and demographics."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.housing.market import daily_housing_decisions, landlord_rules, post_listings
from republic.housing.registry import housing_on
from republic.housing.rent import collect_rent

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def daily_housing(sim: Simulation) -> None:
    """In order: rent that is due (and evictions), landlords' rules (asking
    rents, prices, sales), each household's decision to look for a place and
    the moves that follow, then the day's listings on the notice board."""
    if not housing_on(sim):
        return
    sim.state.housing.stats.rent_paid_today = 0
    collect_rent(sim)
    landlord_rules(sim)
    daily_housing_decisions(sim)
    post_listings(sim)
