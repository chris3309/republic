"""Individual observations (lifecycle phase 3).

A citizen perceives only their surroundings: the business they are in
(prices, stock, openings, whether it is staffed), the wild food where they
forage, and the people near them. What they see becomes beliefs; surprises
become memories.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Activity, Citizen
from republic.economy.business import BusinessKind
from republic.economy.ledger import FOOD
from republic.institutions import civics
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import belief_int, believe, remember
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

OBS = KnowledgeSource.OBSERVATION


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
        if loc.kind == LocationKind.VACANT:
            # Premises of a business that has closed: anyone here can see it.
            for gone in sim.state.businesses:
                if gone.location_id == loc_id and not gone.is_open:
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
