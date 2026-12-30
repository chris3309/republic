"""Falling ill, passing it on and getting better.

Nobody falls ill by themselves: an experiment brings the illness to town
(experiments/interventions.py) and from there it spreads by contact. While
nobody is ill nothing here does anything or draws a random number.

What it does to the body is in agents/needs.py, what it does to people's
choices in agents/illness_choices.py. See docs/SIMULATION_RULES.md §20.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.events.models import EventType
from republic.illness.models import Illness
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def can_catch(sim: Simulation, c: Citizen) -> bool:
    immune = c.immune_until is not None and sim.clock.tick < c.immune_until
    return c.alive and c.illness is None and not immune


def fall_ill(sim: Simulation, c: Citizen, source: Citizen | None) -> None:
    """`source` is who they caught it from; None if it came from outside."""
    cfg = sim.cfg.illness
    rng = sim.rng.illness
    severity = round(rng.uniform(1 - cfg.spread_of_severity, 1 + cfg.spread_of_severity), 3)
    days = cfg.days * rng.uniform(0.75, 1.25)
    tick = sim.clock.tick
    c.illness = Illness(
        since_tick=tick,
        until_tick=tick + max(1, round(days * sim.clock.ticks_per_day)),
        severity=severity,
        caught_from=source.id if source is not None else None,
    )
    stats = sim.state.illness
    stats.cases += 1
    stats.caught_from_others += source is not None
    ev = sim.emit(
        EventType.FELL_ILL,
        f"{c.name} fell ill.",
        [c.id],
        c.location_id,
        # Nobody in town knows who gave it to whom; the engine does.
        data={"severity": severity, "caught_from": c.illness.caught_from},
        importance=0.6,
    )
    remember(
        c,
        tick,
        MemoryKind.LIFE_EVENT,
        "I fell ill.",
        0.6,
        -0.5,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["illness"],
        capacity=sim.cfg.memory.capacity,
    )


def _recover(sim: Simulation, c: Citizen, illness: Illness) -> None:
    tick = sim.clock.tick
    c.illness = None
    c.immune_until = tick + round(sim.cfg.illness.immune_days * sim.clock.ticks_per_day)
    sim.state.illness.recovered += 1
    days = max(1, round((tick - illness.since_tick) / sim.clock.ticks_per_day))
    sim.emit(
        EventType.RECOVERED,
        f"{c.name} got over their illness after {days} day{'' if days == 1 else 's'}.",
        [c.id],
        c.location_id,
        data={"days": days, "health": round(c.needs.health, 1)},
        importance=0.45,
    )


def on_death(sim: Simulation, c: Citizen) -> None:
    if c.illness is not None:
        c.illness = None
        sim.state.illness.died += 1


def run_course(sim: Simulation) -> None:
    """Once a tick, when everyone is where they are: people get better, and
    those still ill may pass it on to anyone within talking distance."""
    ill = [c for c in sim.alive if c.illness is not None]
    if not ill:
        return
    contacts: dict[str, list[Citizen]] = {}
    for c in ill:
        assert c.illness is not None
        if sim.clock.tick >= c.illness.until_tick:
            _recover(sim, c, c.illness)
            continue
        for other in sim.nearby(c):
            if can_catch(sim, other) and sim.within_reach(c, other):
                contacts.setdefault(other.id, []).append(c)
    if not contacts:
        return
    # The chance is per quarter of an hour near one ill person.
    escape = (1 - sim.cfg.illness.chance) ** (sim.clock.tick_minutes / 15)
    rng = sim.rng.illness
    for c in sim.alive:
        near = contacts.get(c.id)
        if near and rng.random() < 1 - escape ** len(near):
            fall_ill(sim, c, rng.choice(near))
