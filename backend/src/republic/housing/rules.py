"""Runtime housing rules that institutions may change (see HousingRules).

The rules live in the world state, so they are saved in snapshots and a
council (or an experiment's intervention) can change them mid-run.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.housing.registry import capped

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def set_rent_cap(sim: Simulation, cap_per_day: int | None) -> None:
    """Cap rents (None removes the cap). Asking rents fall to the cap now;
    agreed rents fall to it on their next rent day."""
    if cap_per_day is not None and cap_per_day < 0:
        raise ValueError("a rent cap cannot be negative")
    sim.state.housing.rules.rent_cap_per_day = cap_per_day
    for prop in sim.state.housing.properties:
        prop.rent_per_day = capped(sim, prop.rent_per_day)


def set_evictions(sim: Simulation, allowed: bool) -> None:
    """Allow or forbid evictions for unpaid rent (arrears still build up)."""
    sim.state.housing.rules.evictions = allowed
