"""Tier 2: what being ill does to the pull of each option."""

from __future__ import annotations

from republic.agents.actions import Scored
from republic.agents.citizen import IntentionKind
from republic.agents.observation import CitizenObservation

STAY_IN = (IntentionKind.SLEEP, IntentionKind.REST)
# Food is what gets them through it, so it keeps its pull.
UNCHANGED = (IntentionKind.EAT, IntentionKind.BUY_FOOD)


def illness_factor(c: CitizenObservation, sc: Scored) -> dict[str, float]:
    """The worse someone feels, the more they stay in."""
    if c.illness == 0.0 or sc.kind in UNCHANGED:
        return {}
    if sc.kind in STAY_IN:
        return {"ill": 0.5 * c.illness}
    if sc.kind == IntentionKind.WORK:
        return {"ill": -0.6 * c.illness}
    return {"ill": -0.4 * c.illness}
