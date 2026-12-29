"""Deciding to have a child, pregnancy and birth.

Each partnered adult decides once a day whether they want a child now, by a
utility over named factors (recorded on the citizen as `family_plan`). A
child can be conceived only on a day when *both* partners want one, both are
adults within the fertile age window, neither is already expecting, and the
last birth was long enough ago. Conception then happens with a fixed daily
chance. Pregnancy is recorded for the couple; it does not model which partner
carries. Children inherit a blend of their parents' traits plus noise.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from republic.agents.citizen import (
    Appearance,
    Citizen,
    FamilyPlan,
    LifeStage,
    Personality,
    Relationship,
)
from republic.agents.generation import FIRST_NAMES, SHIRT, TRAITS
from republic.agents.knowledge import money_need
from republic.demographics.care import dependants, home_crowding
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.minds.assignment import inherit_mind, uses_model
from republic.minds.desk import decide_later, is_waiting
from republic.minds.models import DecidedBy
from republic.simulation.rng import seeded_uuid
from republic.simulation.state import Pregnancy

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

PLAN_TEMPERATURE = 0.25


def fertile(sim: Simulation, c: Citizen) -> bool:
    cfg = sim.cfg.demographics
    return c.alive and c.is_adult and cfg.fertile_age_min <= c.age <= cfg.fertile_age_max


def expecting(sim: Simulation, c: Citizen) -> Pregnancy | None:
    for p in sim.state.pregnancies:
        if c.id in p.parent_ids:
            return p
    return None


def _youngest_child_years(sim: Simulation, c: Citizen) -> float | None:
    births = [
        sim.citizens[cid].birth_tick
        for cid in c.children_ids
        if sim.citizens[cid].birth_tick is not None
    ]
    if not births:
        return None
    latest = max(b for b in births if b is not None)
    return (sim.clock.tick - latest) / sim.cfg.ticks_per_year


def plan_factors(sim: Simulation, c: Citizen, partner: Citizen) -> dict[str, float]:
    """Named utility factors for 'have a child now'. Positive favours yes."""
    p = c.personality
    cfg = sim.cfg.demographics
    rel = c.relationship(partner.id)
    kids = dependants(sim, c)
    crowded = home_crowding(sim, c.home_id)
    years_left = cfg.fertile_age_max - c.age
    return {
        "baseline": -0.2,
        "nurture": 0.55 * (p.agreeableness + p.empathy) / 2,
        "bond": 0.45 * rel.attachment,
        "partner_affinity": 0.2 * rel.affinity,
        "money_need": -0.7 * money_need(sim, c),
        "food_stock": 0.04 * min(c.food, 8) - 0.15,
        "hunger": -1.0 * max(0.0, c.needs.hunger / 100 - 0.5),
        "health": -0.6 * (1 - c.needs.health / 100),
        "children": -0.3 * len(kids),
        "crowding": -0.3 * crowded,
        "planning": -0.1 * p.conscientiousness * (1 if c.employer_id is None else 0),
        "time_left": 0.15 if years_left <= 5 else 0.0,
    }


def decide(sim: Simulation, c: Citizen, partner: Citizen) -> bool:
    factors = plan_factors(sim, c, partner)
    utility = sum(factors.values())
    prob = 1.0 / (1.0 + math.exp(-utility / PLAN_TEMPERATURE))
    wants = sim.rng.demographics.random() < prob
    c.family_plan = FamilyPlan(
        day=sim.clock.day,
        wants_child=wants,
        probability=round(prob, 4),
        factors={k: round(v, 4) for k, v in factors.items()},
    )
    return wants


def could_have_a_child(sim: Simulation, c: Citizen, partner: Citizen) -> bool:
    if not (fertile(sim, c) and fertile(sim, partner)):
        return False
    if expecting(sim, c) is not None or expecting(sim, partner) is not None:
        return False
    gaps = [_youngest_child_years(sim, c), _youngest_child_years(sim, partner)]
    shortest = sim.cfg.demographics.min_years_between_births
    return not any(g is not None and g < shortest for g in gaps)


def daily_family_planning(sim: Simulation) -> None:
    for c in sim.alive:
        if c.partner_id is None or c.id > c.partner_id:
            continue  # each couple once, from the lower id
        partner = sim.citizens[c.partner_id]
        if not could_have_a_child(sim, c, partner):
            continue
        # Both decide independently; both must want a child.
        wants = {c.id: decide(sim, c, partner), partner.id: decide(sim, partner, c)}
        asked = [p for p in (c, partner) if uses_model(sim, p)]
        if any(not wants[p.id] for p in (c, partner) if p not in asked):
            continue
        if not asked:
            _try_for_child(sim, c, partner)
        for p in asked:  # minds/family.py carries on from here
            decide_later(sim, p, "child", "yes" if wants[p.id] else "no")


def made_up_mind(sim: Simulation, c: Citizen, wants: bool, by: DecidedBy) -> bool:
    """A model mind knows whether it wants a child. Once both partners do, the
    couple tries. Returns False if the question no longer arises."""
    partner = sim.citizens.get(c.partner_id or "")
    if partner is None or c.family_plan is None or not could_have_a_child(sim, c, partner):
        return False
    c.family_plan = c.family_plan.model_copy(update={"wants_child": wants, "decided_by": by})
    theirs = partner.family_plan
    agreed = wants and theirs is not None and theirs.wants_child
    same_day = theirs is not None and theirs.day == c.family_plan.day
    if agreed and same_day and not is_waiting(sim, partner, "child"):
        _try_for_child(sim, c, partner)
    return True


def _try_for_child(sim: Simulation, c: Citizen, partner: Citizen) -> None:
    cfg = sim.cfg.demographics
    daily_conception = 1.0 - (1.0 - cfg.conception_chance_per_year) ** (1.0 / cfg.days_per_year)
    if sim.rng.demographics.random() < daily_conception:
        _conceive(sim, c, partner)


def _conceive(sim: Simulation, a: Citizen, b: Citizen) -> None:
    tick = sim.clock.tick
    gestation = max(1, round(sim.cfg.demographics.gestation_years * sim.cfg.ticks_per_year))
    home = a.home_id if a.home_id == b.home_id else min(a.home_id, b.home_id)
    preg = Pregnancy(
        id=seeded_uuid(sim.rng.demographics),
        parent_ids=[a.id, b.id],
        home_id=home,
        conceived_tick=tick,
        due_tick=tick + gestation,
    )
    sim.state.pregnancies.append(preg)
    ev = sim.emit(
        EventType.CHILD_EXPECTED,
        f"{a.name} and {b.name} are expecting a child.",
        [a.id, b.id],
        home,
        data={"due_tick": preg.due_tick},
        importance=0.8,
    )
    for me, other in ((a, b), (b, a)):
        remember(
            me,
            tick,
            MemoryKind.LIFE_EVENT,
            f"{other.name} and I are expecting a child.",
            0.9,
            0.7,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[other.id],
            tags=["family", "child"],
            capacity=sim.cfg.memory.capacity,
        )


def daily_births(sim: Simulation) -> None:
    tick = sim.clock.tick
    still: list[Pregnancy] = []
    due: list[Pregnancy] = []
    for preg in sim.state.pregnancies:
        (due if tick >= preg.due_tick else still).append(preg)
    sim.state.pregnancies = still
    for preg in due:
        parents = [sim.citizens[pid] for pid in preg.parent_ids if sim.citizens[pid].alive]
        if not parents:
            sim.state.demography.pregnancies_lost += 1
            sim.emit(
                EventType.PREGNANCY_LOST,
                "An expected child was never born: both parents had died.",
                list(preg.parent_ids),
                preg.home_id,
                importance=0.6,
            )
            continue
        give_birth(sim, preg, parents)


def blend_trait(sim: Simulation, a: float, b: float) -> float:
    cfg = sim.cfg.demographics
    mid = (a + b) / 2
    value = 0.5 + cfg.trait_heritability * (mid - 0.5)
    value += sim.rng.demographics.gauss(0.0, cfg.trait_noise_sd)
    return round(min(1.0, max(0.0, value)), 3)


def _child_name(sim: Simulation, last: str) -> tuple[str, str]:
    rng = sim.rng.demographics
    taken = {(c.first_name, c.last_name) for c in sim.state.citizens}  # membership only
    for _ in range(200):
        first = rng.choice(FIRST_NAMES)
        if (first, last) not in taken:
            return first, last
    first = rng.choice(FIRST_NAMES)
    n = 2
    while (first, f"{last} {n}") in taken:
        n += 1
    return first, f"{last} {n}"


def give_birth(sim: Simulation, preg: Pregnancy, parents: list[Citizen]) -> Citizen:
    rng = sim.rng.demographics
    tick = sim.clock.tick
    all_parents = [sim.citizens[pid] for pid in preg.parent_ids]
    pa, pb = all_parents[0], all_parents[-1]
    home_id = parents[0].home_id
    home = sim.locations[home_id]
    last = rng.choice([p.last_name.split(" ")[0] for p in all_parents])
    first, last = _child_name(sim, last)
    personality = Personality(
        **{
            t: blend_trait(sim, getattr(pa.personality, t), getattr(pb.personality, t))
            for t in TRAITS
        }
    )
    appearance = Appearance(
        skin=rng.choice([pa.appearance.skin, pb.appearance.skin]),
        hair=rng.choice([pa.appearance.hair, pb.appearance.hair]),
        shirt=rng.choice(SHIRT),
        pants=rng.choice([pa.appearance.pants, pb.appearance.pants]),
    )
    cid = seeded_uuid(rng)
    names = " and ".join(p.name for p in all_parents)
    child = Citizen(
        id=cid,
        first_name=first,
        last_name=last,
        age=0,
        biography=(
            f"{first} {last} was born on {sim.clock.now:%d %B %Y} to {names}, "
            f"and lives at {home.name}."
        ),
        home_id=home_id,
        appearance=appearance,
        personality=personality,
        position=home.entrance,
        location_id=home.id,
        birth_tick=tick,
        life_stage=LifeStage.INFANT,
        generation=max(p.generation for p in all_parents) + 1,
        parent_ids=[p.id for p in all_parents],
        language=pa.language,  # children learn their household's language
        skills={"farming": 0.0, "crafting": 0.0, "retail": 0.0},
    )
    child.needs.hunger = 15.0
    child.needs.energy = 70.0
    child.needs.social = 10.0
    child.needs.purpose = 60.0
    sim.add_citizen(child)
    inherit_mind(sim, child, all_parents)

    def bond(x: Citizen, y: Citizen, familiarity: float, affinity: float, trust: float) -> None:
        x.relationships[y.id] = Relationship(
            target_id=y.id,
            familiarity=familiarity,
            affinity=affinity,
            trust=trust,
            is_family=True,
        )
        if y.id not in x.family_ids:
            x.family_ids.append(y.id)

    siblings: list[Citizen] = []
    for parent in all_parents:
        for sid in parent.children_ids:
            sib = sim.citizens[sid]
            if sib.alive and sib.id != cid and all(s.id != sib.id for s in siblings):
                siblings.append(sib)
    for parent in all_parents:
        parent.children_ids.append(cid)
        if parent.alive:
            bond(parent, child, 0.7, 0.75, 0.8)
            bond(child, parent, 0.6, 0.7, 0.85)
        for gid in parent.parent_ids:
            grand = sim.citizens[gid]
            if grand.alive:
                bond(grand, child, 0.3, 0.5, 0.6)
                bond(child, grand, 0.2, 0.4, 0.6)
    for sib in siblings:
        bond(sib, child, 0.4, 0.35, 0.6)
        bond(child, sib, 0.3, 0.35, 0.6)

    sim.state.demography.births += 1
    ev = sim.emit(
        EventType.BIRTH,
        f"{child.name} was born to {names}.",
        [cid, *[p.id for p in all_parents]],
        home_id,
        data={"generation": child.generation, "home": home_id},
        importance=0.9,
    )
    for parent in parents:
        remember(
            parent,
            tick,
            MemoryKind.LIFE_EVENT,
            f"Our child {child.first_name} was born.",
            1.0,
            0.9,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[cid],
            tags=["family", "child", cid],
            capacity=sim.cfg.memory.capacity,
        )
    return child
