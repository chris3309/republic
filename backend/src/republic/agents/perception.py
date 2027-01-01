"""Individual observations (lifecycle phase 3).

A citizen perceives only their surroundings: the business they are in
(prices, stock, openings, whether it is staffed), the wild food where they
forage, and the people near them. What they see becomes beliefs; surprises
become memories.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Activity, Citizen
from republic.agents.goal_choices import summary
from republic.agents.reflection import lessons
from republic.cognition.provider import CitizenContext, KnownPerson
from republic.economy.business import BusinessKind
from republic.economy.ledger import FOOD, RAW
from republic.institutions import civics
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import belief_int, believe, remember, retrieve
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

OBS = KnowledgeSource.OBSERVATION


def visibly_starving(c: Citizen) -> bool:
    return c.needs.hunger >= 80.0


def observe(sim: Simulation, c: Citizen) -> None:
    tick = sim.clock.tick
    loc_id = c.location_id
    if c.activity == Activity.SLEEPING:
        return
    if loc_id is not None:
        loc = sim.locations[loc_id]
        biz = sim.business_at.get(loc_id)
        if biz is not None:
            believe(c, f"opening:{biz.id}", biz.open_positions, OBS, tick)
            believe(c, f"wage:{biz.id}", biz.wage_per_tick, OBS, tick)
            if biz.business_kind == BusinessKind.FARM and c.employer_id == biz.id:
                believe(c, f"raw_shortage:{biz.id}", biz.inventory.get(RAW, 0) == 0, OBS, tick)
            if biz.business_kind == BusinessKind.GROCERY:
                stock = biz.inventory.get(FOOD, 0)
                previously = belief_int(c, f"stock:food:{biz.id}", -1)
                old_price = belief_int(c, f"price:food:{biz.id}", biz.price)
                believe(c, f"price:food:{biz.id}", biz.price, OBS, tick)
                believe(c, f"stock:food:{biz.id}", stock, OBS, tick)
                believe(c, f"open:{biz.id}", sim.is_staffed(biz), OBS, tick)
                if stock == 0 and previously != 0:
                    remember(
                        c,
                        tick,
                        MemoryKind.OBSERVATION,
                        f"{biz.name} had no food on the shelves.",
                        0.5,
                        -0.35,
                        OBS,
                        tags=["food", "scarcity", biz.id],
                        capacity=sim.cfg.memory.capacity,
                    )
                if old_price and abs(biz.price - old_price) >= max(2, old_price // 10):
                    direction = "risen" if biz.price > old_price else "fallen"
                    remember(
                        c,
                        tick,
                        MemoryKind.OBSERVATION,
                        f"Food prices at {biz.name} have {direction} to {biz.price}.",
                        0.35,
                        -0.2 if biz.price > old_price else 0.15,
                        OBS,
                        tags=["food", "price", biz.id],
                        capacity=sim.cfg.memory.capacity,
                    )
        if loc.kind == LocationKind.VACANT or (biz is not None and biz.founded_tick is not None):
            # Returning to a known shop also reveals if another business replaced it.
            for gone in sim.state.businesses:
                if (
                    gone.location_id == loc_id
                    and not gone.is_open
                    and (
                        f"price:food:{gone.id}" in c.beliefs
                        or f"opening:{gone.id}" in c.beliefs
                        or loc.kind == LocationKind.VACANT
                    )
                ):
                    believe(c, f"closed:{gone.id}", True, OBS, tick)
                    believe(c, f"opening:{gone.id}", 0, OBS, tick)
        if loc.kind == LocationKind.WILDS:
            deposit = sim.deposit("wild_food")
            believe(c, f"wild_food:{loc.id}", int(deposit.amount), OBS, tick)

    if sim.cfg.institutions.enabled:
        civics.observe(sim, c)

    # People nearby: note where acquaintances are.
    for other in sim.nearby(c):
        rel = c.relationships.get(other.id)
        if rel is not None and rel.familiarity > 0 and other.location_id is not None:
            believe(c, f"whereabouts:{other.id}", other.location_id, OBS, tick)


def read_notice_board(sim: Simulation, c: Citizen) -> int:
    """Learn every posted notice. Returns how many beliefs changed."""
    tick = sim.clock.tick
    changed = 0
    for notice in sim.state.notices:
        key = {
            "opening": f"opening:{notice.business_id}",
            "price": f"price:food:{notice.business_id}",
            "wage": f"wage:{notice.business_id}",
            "closed": f"closed:{notice.business_id}",
            # Housing listings: business_id holds the house's location id.
            "rent": f"rent:{notice.business_id}",
            "sale": f"sale:{notice.business_id}",
            "free": f"free:{notice.business_id}",
            # Who was punished for theft: business_id holds the theft's id.
            "fine": f"fined:{notice.business_id}",
            "jail": f"jailed:{notice.business_id}",
            "execution": f"executed:{notice.business_id}",
        }.get(notice.kind) or civics.notice_key(notice)
        if key is None:
            continue
        if believe(
            c,
            key,
            notice.value,
            KnowledgeSource.NOTICE_BOARD,
            tick,
            confidence=0.9,
            origin_tick=notice.posted_tick,
        ):
            changed += 1
    return changed


def citizen_context(sim: Simulation, c: Citizen, tags: list[str]) -> CitizenContext:
    """What citizen `c` knows about themselves and their world. Nothing global."""
    tick = sim.clock.tick
    beliefs = []
    for b in sorted(c.beliefs.values(), key=lambda b: (-b.learned_tick, b.key))[:10]:
        age_h = (tick - b.learned_tick) * sim.clock.tick_minutes // 60
        beliefs.append(f"{b.key} = {b.value} (learned {age_h}h ago via {b.source.value})")
    people = sorted(c.relationships.values(), key=lambda r: (-r.familiarity, r.target_id))[:6]
    employer = sim.businesses.get(c.employer_id) if c.employer_id else None
    return CitizenContext(
        name=c.name,
        age=c.age,
        sex=c.sex.value,
        occupation=(
            f"owner of {employer.name}"
            if employer is not None and employer.owner_id == c.id
            else employer.name
            if employer
            else "unemployed"
        ),
        personality=c.personality.model_dump(),
        needs={k: round(v, 1) for k, v in c.needs.model_dump().items()},
        emotion={k: round(v, 2) for k, v in c.emotion.model_dump().items()},
        balance=c.balance,
        food=c.food,
        location=sim.locations[c.location_id].name if c.location_id else None,
        time_of_day=sim.clock.now.strftime("%H:%M"),
        beliefs=beliefs,
        # Conclusions they drew are listed as lessons.
        memories=[
            m.description for m in retrieve(c, tick, k=5, tags=tags, leave_out=MemoryKind.SEMANTIC)
        ],
        lessons=lessons(sim, c),
        known_people=[
            KnownPerson(
                id=r.target_id,
                name=sim.name_of(r.target_id),
                relationship=r.label,
                affinity=round(r.affinity, 2),
                trust=round(r.trust, 2),
            )
            for r in people
        ],
        # What matters most to them first.
        goals=[
            summary(g, tick, sim.clock.ticks_per_day)
            for g in sorted(c.goals, key=lambda g: -g.commitment)
        ],
    )
