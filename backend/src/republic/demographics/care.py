"""Household care for children, and estates passing to the family.

Minors do not work or shop. A hungry minor with no food of their own is fed
by a carer who is at the same place, awake, and has food: a parent always
feeds them; another adult of the household does so with a probability set by
their empathy and how they feel about the child. The food moves through the
ledger (reason "care") and is then eaten (reason "meal"), so every meal a
child eats comes out of a real household's stock.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Activity, Citizen
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def dependants(sim: Simulation, c: Citizen) -> list[Citizen]:
    """This citizen's own living children who are not yet adults."""
    out: list[Citizen] = []
    for cid in c.children_ids:
        child = sim.citizens.get(cid)
        if child is not None and child.alive and not child.is_adult:
            out.append(child)
    return out


def home_crowding(sim: Simulation, home_id: str) -> float:
    """0 while a house has room; grows as residents exceed its capacity."""
    home = sim.locations[home_id]
    residents = sum(1 for c in sim.alive if c.home_id == home_id)
    return max(0.0, (residents - home.capacity + 1) / max(1, home.capacity))


def feed_children(sim: Simulation) -> None:
    """Phase 7, after actions: carers feed hungry minors at the same place."""
    cfg = sim.cfg.demographics
    hungry = [
        c
        for c in sim.alive
        if not c.is_adult and c.food == 0 and c.needs.hunger >= cfg.care_hunger_threshold
    ]
    if not hungry:
        return
    here: dict[str, list[Citizen]] = {}
    for c in sim.alive:
        if c.is_adult and c.location_id is not None and c.activity != Activity.SLEEPING:
            here.setdefault(c.location_id, []).append(c)
    rng = sim.rng.demographics
    for child in hungry:
        if child.location_id is None:
            continue
        nearby = [a for a in here.get(child.location_id, []) if a.food > 0]
        parents = [a for a in nearby if a.id in child.parent_ids]
        others = [a for a in nearby if a.id not in child.parent_ids and a.home_id == child.home_id]
        others.sort(key=lambda a: sim.priority.get(a.id, 0))
        carer: Citizen | None = parents[0] if parents else None
        if carer is None:
            for adult in others:
                rel = adult.relationship(child.id)
                willing = 0.3 + 0.5 * adult.personality.empathy + 0.3 * rel.affinity
                willing -= 0.3 * adult.personality.greed
                if rng.random() < willing:
                    carer = adult
                    break
        if carer is None:
            continue
        _feed(sim, carer, child)


def _feed(sim: Simulation, carer: Citizen, child: Citizen) -> None:
    sim.ledger.move_resource(carer.id, child.id, FOOD, 1, "care")
    sim.ledger.consume(child.id, FOOD, 1, "meal")
    child.needs.hunger = max(0.0, child.needs.hunger - sim.cfg.needs.meal_hunger_relief)
    child.last_meal_tick = sim.clock.tick
    carer.needs.purpose = min(100.0, carer.needs.purpose + 1.5)
    rel = child.relationship(carer.id)
    rel.affinity = min(1.0, rel.affinity + 0.02)
    rel.familiarity = min(1.0, rel.familiarity + 0.01)
    sim.emit(
        EventType.CHILD_FED,
        f"{carer.name} fed {child.name}.",
        [carer.id, child.id],
        child.location_id,
        data={"carer_food_left": carer.food},
        importance=0.05,
    )


def estate_heirs(sim: Simulation, dead: Citizen) -> list[Citizen]:
    """Partner, else living children, else adult housemates (people sleeping
    rough in the same place are not housemates)."""
    if dead.partner_id is not None and sim.citizens[dead.partner_id].alive:
        return [sim.citizens[dead.partner_id]]
    heirs = [sim.citizens[cid] for cid in dead.children_ids if sim.citizens[cid].alive]
    if heirs:
        return heirs
    if sim.locations[dead.home_id].kind != LocationKind.HOUSE:
        return []
    return [c for c in sim.alive if c.home_id == dead.home_id and c.is_adult]


def pass_on_estate(sim: Simulation, dead: Citizen) -> None:
    """Move a dead citizen's money and food to their heirs (partner, else
    living children, else adult housemates). Nothing is created or lost."""
    heirs = estate_heirs(sim, dead)
    if not heirs or (dead.balance <= 0 and dead.food <= 0):
        return
    money, food = dead.balance, dead.food
    n = len(heirs)
    for i, heir in enumerate(heirs):
        share = money // n + (1 if i < money % n else 0)
        if share > 0:
            sim.ledger.transfer(dead.id, heir.id, share, "inheritance")
        portion = food // n + (1 if i < food % n else 0)
        if portion > 0:
            sim.ledger.move_resource(dead.id, heir.id, FOOD, portion, "inheritance")
    names = ", ".join(h.name for h in heirs)
    ev = sim.emit(
        EventType.INHERITED,
        f"{dead.name}'s estate ({money} credits, {food} food) passed to {names}.",
        [dead.id, *[h.id for h in heirs]],
        dead.home_id,
        data={"money": money, "food": food, "heirs": n},
        importance=0.6,
    )
    for heir in heirs:
        remember(
            heir,
            sim.clock.tick,
            MemoryKind.LIFE_EVENT,
            f"I inherited part of {dead.name}'s estate.",
            0.6,
            0.0,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[dead.id],
            tags=["inheritance", dead.id],
            capacity=sim.cfg.memory.capacity,
        )
