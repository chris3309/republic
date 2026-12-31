"""What the notice board says about thieves: who was fined, jailed or executed
over the last days."""

from __future__ import annotations

from collections.abc import Iterator
from typing import TYPE_CHECKING

from republic.crime.models import Theft
from republic.crime.record import talked_about
from republic.simulation.state import Notice

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

# Kinds of notice. Reading one becomes a belief (agents/perception.py).
FINE, JAIL, EXECUTION = "fine", "jail", "execution"
KINDS = (FINE, JAIL, EXECUTION)
NOTICE_DAYS = 3


def post_notices(sim: Simulation) -> None:
    since = sim.clock.tick - NOTICE_DAYS * sim.clock.ticks_per_day
    sim.state.notices = [n for n in sim.state.notices if n.kind not in KINDS] + [
        Notice(business_id=t.id, kind=kind, value=value, posted_tick=tick)
        for t in talked_about(sim)
        for kind, value, tick in _news(t)
        if tick >= since
    ]


def _news(theft: Theft) -> Iterator[tuple[str, int, int]]:
    """What there is to say about this theft: the kind of notice, its value and
    when it happened. (`yield` hands the caller one item at a time.)"""
    if theft.punished_tick is not None and theft.fine > 0:
        yield FINE, theft.fine, theft.punished_tick
    if theft.punished_tick is not None and theft.jail_days > 0:
        yield JAIL, theft.jail_days, theft.punished_tick
    if theft.executed_tick is not None:
        yield EXECUTION, 1, theft.executed_tick
