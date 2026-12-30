"""When someone is punished for a theft.

A theft is punished only while a law against theft is in force (and was when it
happened), and only when

- a guard on duty saw who did it: at once; or
- enough people believe the same person did it, checked every morning: at least
  `least_believers` adults, and at least `believers_share` of all other adults,
  each at least `sure_enough` of it.

The council cannot know who really did it, so it punishes whoever is named.
What the punishment is, is in crime/sentences.py.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from republic.agreements.keeping import is_immune
from republic.crime.guards import dismiss
from republic.crime.lawbook import GUARD_LAW, law_in_force, laws_against
from republic.crime.models import Theft
from republic.crime.notices import post_notices
from republic.crime.record import PUNISHED_KEYS, THEFT_KEY, accusations, talked_about
from republic.crime.sentences import pass_sentence

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def believers(sim: Simulation, theft: Theft) -> dict[str, int]:
    """How many adults firmly believe each person did it. The accused and the
    thief do not count: they have their own reasons."""
    key = THEFT_KEY + theft.id
    named: dict[str, int] = {}
    for c in sim.alive:
        b = c.beliefs.get(key)
        if b is None or not c.is_adult or c.id == theft.thief_id:
            continue
        if b.confidence >= sim.cfg.crime.sure_enough and b.value != c.id:
            named[str(b.value)] = named.get(str(b.value), 0) + 1
    return named


def enough(sim: Simulation) -> int:
    """How many believers it takes to hold someone to have done it."""
    cfg = sim.cfg.crime
    adults = sum(c.is_adult for c in sim.alive)
    return max(cfg.least_believers, math.ceil(cfg.believers_share * (adults - 1)))


def consider(sim: Simulation, theft: Theft) -> bool:
    """Punish someone for this theft if there is a law and enough to go on."""
    found = laws_against(sim, theft) if theft.punished_id is None else None
    if found is None:
        return False
    inst, laws = found
    if theft.guard_id is not None:
        accused, said_so = theft.thief_id, 1
    else:
        named = believers(sim, theft)
        if not named:
            return False
        accused = min(named, key=lambda cid: (-named[cid], cid))
        said_so = named[accused]
        if said_so < enough(sim):
            return False
    if is_immune(sim, accused) or not sim.citizens[accused].alive:
        return False
    pass_sentence(sim, inst, laws, theft, accused, said_so)
    return True


# -- every morning -----------------------------------------------------------------------


def daily(sim: Simulation) -> None:
    """After the council's own business: accusations and the record."""
    cfg = sim.cfg.crime
    state = sim.state.crime
    day = sim.clock.ticks_per_day
    for theft in talked_about(sim):
        if theft.punished_id is None and sim.clock.tick - theft.tick <= cfg.trial_days * day:
            consider(sim, theft)
    if law_in_force(sim, GUARD_LAW) is None:
        for guard in list(state.guards):
            dismiss(sim, sim.citizens[guard.citizen_id], "the council no longer pays for guards")
        for inst in sim.state.institutions:
            inst.set_aside = 0
    since = sim.clock.tick - cfg.history_days * day
    kept = [t for t in state.thefts if t.tick >= since]
    invented = [t for t in state.invented if t.tick >= since]
    if len(kept) < len(state.thefts) or len(invented) < len(state.invented):
        state.stats.archived += len(state.thefts) - len(kept)
        state.thefts, state.invented = kept, invented
        ids = {t.id for t in talked_about(sim)}  # only looked up in, never iterated
        for c in sim.alive:
            for theft_id in accusations(c):
                if theft_id not in ids:
                    del c.beliefs[THEFT_KEY + theft_id]
            for key in [k for k in c.beliefs if k.startswith(PUNISHED_KEYS)]:
                if key.partition(":")[2] not in ids:
                    del c.beliefs[key]
    post_notices(sim)
