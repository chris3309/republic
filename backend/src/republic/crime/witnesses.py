"""Who notices a theft, and what victims make of it.

Everyone awake who could see the thief may notice who it was, with a chance
that depends on how close and how attentive they are; guards on duty are hard
to miss. Victims find out about their loss later if they did not see it happen,
and may then suspect somebody they had seen nearby, rightly or wrongly.

People who wear the Ring of Gyges (`agreements.reputation_immune`) are never
seen and never suspected. Suspicion can still fall on others who were there.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Activity, Citizen, LifeStage
from republic.agreements.keeping import is_immune
from republic.crime import accusations, justice
from republic.crime.models import Theft, Way
from republic.crime.record import THEFT_KEY, goods, on_duty
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.simulation.rng import weighted_choice

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

BUSY = (Activity.TALKING, Activity.WORKING, Activity.READING_BOARD)


def attention(sim: Simulation, w: Citizen, theft: Theft) -> float:
    """How likely they are to look up, next to an average person at leisure."""
    p = w.personality
    alert = 0.6 + 0.4 * (p.conscientiousness + p.curiosity)
    if w.id == theft.victim_id or w.employer_id == theft.victim_id:
        return 1.2 * alert  # they are looking after what is theirs
    return (0.6 if w.activity in BUSY else 1.0) * alert


def chance_to_notice(sim: Simulation, w: Citizen, thief: Citizen, theft: Theft) -> float:
    cfg = sim.cfg.crime
    if on_duty(sim, w):
        return cfg.notice_guard
    here = w.location_id is not None and w.location_id == thief.location_id
    base = cfg.notice_here if here else cfg.notice_near
    return min(0.95, base * attention(sim, w, theft))


def look(sim: Simulation, thief: Citizen, theft: Theft) -> None:
    """Somebody may have seen it."""
    if is_immune(sim, thief.id):
        return
    victim = sim.name_of(theft.victim_id)
    for w in sim.nearby(thief):
        if not w.alive or w.activity == Activity.SLEEPING or w.collapsed:
            continue
        if w.life_stage in (LifeStage.INFANT, LifeStage.CHILD):
            continue
        if sim.rng.crime.random() >= chance_to_notice(sim, w, thief, theft):
            continue
        theft.seen_by.append(w.id)
        if len(theft.seen_by) == 1:
            sim.state.crime.stats.detected += 1
        guard = on_duty(sim, w)
        if guard and theft.guard_id is None:
            theft.guard_id = w.id
        accusations.learn(sim, w, theft, thief.id, KnowledgeSource.OBSERVATION, 1.0)
        own = w.id == theft.victim_id
        sim.emit(
            EventType.THEFT_SEEN,
            f"{w.name}{', on guard,' if guard else ''} saw {thief.name} steal "
            f"{goods(theft)} from {'them' if own else victim}.",
            [w.id, thief.id],
            theft.location_id,
            data={"theft_id": theft.id, "guard": guard, "victim": own},
            importance=0.6 if guard or own else 0.5,
        )
        if own:
            _found_out(sim, w, theft)
    if theft.guard_id is not None:
        justice.consider(sim, theft)


def _found_out(sim: Simulation, c: Citizen, theft: Theft) -> None:
    """The victim, or whoever looks after the shop, knows that something is gone."""
    theft.noticed_tick = sim.clock.tick
    sim.state.crime.stats.noticed += 1
    c.emotion.valence = max(-1.0, c.emotion.valence - 0.2)
    c.emotion.arousal = min(1.0, c.emotion.arousal + 0.2)
    mine = c.id == theft.victim_id
    remember(
        c,
        sim.clock.tick,
        MemoryKind.GRIEVANCE,
        f"Someone stole {goods(theft)} from {'me' if mine else sim.name_of(theft.victim_id)}.",
        0.7,
        -0.6,
        KnowledgeSource.EXPERIENCE,
        tags=["theft", theft.victim_id],
        capacity=sim.cfg.memory.capacity,
    )


def _keeper(sim: Simulation, theft: Theft) -> Citizen | None:
    """Who finds out about this theft. For a shop: whoever counts the stock in
    the morning, its owner or else the longest-serving member of staff."""
    if theft.way != Way.SHOP:
        victim = sim.citizens[theft.victim_id]
        return victim if victim.alive else None
    biz = sim.businesses[theft.victim_id]
    staff = [biz.owner_id] if biz.owner_id is not None else list(biz.member_ids)
    return next((sim.citizens[cid] for cid in staff if sim.citizens[cid].alive), None)


def discover(sim: Simulation) -> None:
    """Victims who did not see it happen come across the gap."""
    for theft in sim.state.crime.thefts:
        if theft.noticed_tick is not None or theft.tick == sim.clock.tick:
            continue
        if theft.way == Way.SHOP and not sim.clock.is_minute(6 * 60):
            continue
        keeper = _keeper(sim, theft)
        if keeper is None:
            continue
        if theft.way != Way.SHOP:
            if keeper.activity == Activity.SLEEPING:
                continue
            if theft.way == Way.HOME and keeper.location_id != keeper.home_id:
                continue
        _found_out(sim, keeper, theft)
        known = keeper.beliefs.get(THEFT_KEY + theft.id)
        suspect = None if known is not None else _suspect(sim, keeper, theft)
        whom = f" They suspect {sim.name_of(suspect)}." if suspect else ""
        mine = keeper.id == theft.victim_id
        sim.emit(
            EventType.THEFT_DISCOVERED,
            f"{keeper.name} found {goods(theft)} missing"
            f"{'' if mine else f' at {sim.name_of(theft.victim_id)}'}.{whom}",
            [keeper.id, *([suspect] if suspect else [])],
            keeper.location_id,
            data={"theft_id": theft.id, "suspect": suspect},
            importance=0.55 if suspect else 0.45,
        )


def _suspect(sim: Simulation, c: Citizen, theft: Theft) -> str | None:
    """They may put it down to someone they saw nearby, the likelier the less
    they trust and like them."""
    cfg = sim.cfg.crime
    p = c.personality
    if sim.rng.crime.random() >= cfg.suspicion_chance * (0.6 + 0.8 * p.neuroticism):
        return None
    was_there = c.id in theft.around
    options: list[str] = []
    weights: list[float] = []
    for cid in theft.around:
        if cid == c.id or is_immune(sim, cid) or not sim.citizens[cid].alive:
            continue
        # Away or asleep, they can only go by where they last knew people to be.
        seen = c.beliefs.get(f"whereabouts:{cid}")
        place = theft.location_id
        if not was_there and (seen is None or place is None or seen.value != place):
            continue
        rel = c.relationships.get(cid)
        trust = rel.trust if rel else 0.5
        liking = rel.affinity if rel else 0.0
        options.append(cid)
        weights.append(max(0.05, 1.1 - trust - 0.5 * liking))
    if not options:
        return None
    suspect = weighted_choice(sim.rng.crime, options, weights)
    accusations.learn(sim, c, theft, suspect, KnowledgeSource.EXPERIENCE, cfg.suspicion_confidence)
    return suspect
