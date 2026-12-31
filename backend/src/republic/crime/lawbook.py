"""Which laws against theft are in force, and which were when a theft happened.

Only looked up here: what a council can pass is in crime/laws.py, and what is
done to people under those laws in crime/sentences.py and crime/justice.py.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.crime.models import Theft
from republic.institutions.models import Institution, Law

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

FINE_LAW = "theft_fine"
JAIL_LAW = "theft_jail"
DEATH_LAW = "theft_death"
GUARD_LAW = "guards"
MERCY_LAW = "leniency"
RECORD_LAW = "old_convictions"
PUNISHMENTS = (FINE_LAW, JAIL_LAW, DEATH_LAW)


def ordinal(n: int) -> str:
    return {1: "first", 2: "second", 3: "third"}.get(n, f"{n}th")


def law_in_force(sim: Simulation, rule_type: str) -> tuple[Institution, Law] | None:
    for inst in sim.state.institutions:
        law = inst.law_of(rule_type)
        if law is not None:
            return inst, law
    return None


def allowed(sim: Simulation, rule_type: str) -> bool:
    """Whether this kind of punishment exists in this town at all (config)."""
    cfg = sim.cfg.crime
    needs = {JAIL_LAW: cfg.jail, DEATH_LAW: cfg.executions, RECORD_LAW: cfg.executions}
    return cfg.enabled and needs.get(rule_type, True)


def was_illegal(inst: Institution, theft: Theft) -> bool:
    """Whether any law of the council punished theft when it happened."""
    return any(_covered(inst, theft, kind) for kind in PUNISHMENTS)


def _covered(inst: Institution, theft: Theft, rule_type: str) -> bool:
    """Whether a law of this kind was in force when it happened. A law that was
    only replaced by another one, with a different fine, counts as well."""
    return any(
        law.rule_type == rule_type
        and law.enacted_tick <= theft.tick
        and (law.repealed_tick is None or theft.tick < law.repealed_tick)
        for law in (*inst.laws, *inst.repealed)
    )


def laws_against(sim: Simulation, theft: Theft) -> tuple[Institution, dict[str, Law]] | None:
    """The punishments that apply to this theft, by kind: those in force now
    that already were when it happened. New laws do not reach back."""
    for inst in sim.state.institutions:
        found = {}
        for kind in PUNISHMENTS:
            law = inst.law_of(kind)
            if law is not None and allowed(sim, kind) and _covered(inst, theft, kind):
                found[kind] = law
        if found:
            return inst, found
    return None


def since(inst: Institution, rule_type: str) -> int | None:
    """Since when there has been a law of this kind without a break. Replacing
    one by another version of it is no break."""
    law = inst.law_of(rule_type)
    if law is None:
        return None
    start = law.enacted_tick
    for old in reversed(inst.repealed):
        if old.rule_type == rule_type and old.repealed_tick == start:
            start = old.enacted_tick
    return start


def convictions_that_count(sim: Simulation, c: Citizen, old_ones: bool) -> int:
    """How many of their convictions count towards the death penalty: all of
    them if `old_ones` do, otherwise those for thefts since it became law."""
    if old_ones:
        return c.convictions
    found = law_in_force(sim, DEATH_LAW)
    start = since(found[0], DEATH_LAW) if found is not None else None
    return sum(start is not None and tick >= start for tick in c.convicted_of_ticks)
