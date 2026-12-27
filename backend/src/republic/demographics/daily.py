"""The daily demographic rules, run at 06:00 with the other daily rules."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.demographics.births import daily_births, daily_family_planning
from republic.demographics.lifecycle import daily_aging, old_age_deaths
from republic.demographics.partnership import daily_partnerships

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def daily_demographics(sim: Simulation) -> None:
    """In order: aging and life stages, old-age deaths, partnerships (fading
    attachment, separations, moving in), births that are due, then each
    couple's decision about having a child."""
    if not sim.cfg.demographics.enabled:
        return
    daily_aging(sim)
    old_age_deaths(sim)
    daily_partnerships(sim)
    daily_births(sim)
    daily_family_planning(sim)
