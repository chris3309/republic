"""Stealing: what can be taken, from whom, and the taking itself.

Three ways, and what the engine asks of each:

- **shop**: food off the shelves of an open shop, during its opening hours
  (outside them the door is locked);
- **home**: food of someone who lives there and is out, or asleep in bed;
- **person**: food or money from an adult within reach, awake or not.

Goods and money only change hands through the ledger, with the reason `theft`.
Where several people want the same thing, this tick's priority order decides,
as it does for buying and working.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.actions import Action
from republic.agents.citizen import Activity, Citizen
from republic.agents.knowledge import MEALS_PER_DAY, town_grocery
from republic.crime import witnesses
from republic.crime.models import Theft, Way
from republic.crime.record import goods
from republic.economy.business import BusinessKind
from republic.economy.ledger import CURRENCY, FOOD
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

REASON = "theft"


def way_of(sim: Simulation, a: Action) -> Way:
    if a.business_id is not None:
        return Way.SHOP
    victim = sim.citizens.get(a.target_citizen_id or "")
    thief = sim.citizens[a.citizen_id]
    if victim is not None and _is_burglary(thief, victim, a.location_id):
        return Way.HOME
    return Way.PERSON


def _is_burglary(thief: Citizen, victim: Citizen, location_id: str | None) -> bool:
    """At the victim's house, and not from under their eyes."""
    at_home = victim.location_id == victim.home_id and victim.activity != Activity.SLEEPING
    return location_id is not None and location_id == victim.home_id and not at_home


def within_reach(sim: Simulation, a: Citizen, b: Citizen) -> bool:
    if a.location_id is not None and a.location_id == b.location_id:
        return True
    for c in (a, b):
        if c.location_id is not None and sim.locations[c.location_id].is_building:
            return False
    away = abs(a.position[0] - b.position[0]) + abs(a.position[1] - b.position[1])
    return away <= sim.cfg.social.interaction_distance


def validate(sim: Simulation, c: Citizen, a: Action) -> str | None:
    """Why this theft cannot happen, or None if it can."""
    if not sim.cfg.crime.enabled:
        return "nobody steals in this town"
    if a.resource not in (FOOD, CURRENCY):
        return "nothing to steal"
    if a.location_id is not None and c.location_id != a.location_id:
        return "not there"
    if a.business_id is not None:
        biz = sim.businesses.get(a.business_id)
        if biz is None or biz.business_kind != BusinessKind.GROCERY or a.resource != FOOD:
            return "nothing to steal"
        if not biz.is_open:
            return "the shop has closed down"
        if c.location_id != biz.location_id:
            return "not at the shop"
        if biz.owner_id == c.id:
            return "it is their own"
        if not biz.shift_start_minute <= sim.clock.minute_of_day < biz.shift_end_minute:
            return "the shop is locked"
        return None if biz.inventory.get(FOOD, 0) > 0 else "there is nothing left to take"
    victim = sim.citizens.get(a.target_citizen_id or "")
    if victim is None or victim.id == c.id or not victim.alive or not victim.is_adult:
        return "nobody to steal from"
    if way_of(sim, a) == Way.HOME:
        if a.resource != FOOD:
            return "people keep their money on them"
    elif not within_reach(sim, c, victim):
        home = a.location_id == victim.home_id
        return "they are at home and awake" if home else "they are out of reach"
    has = victim.food if a.resource == FOOD else victim.balance
    return None if has > 0 else "there is nothing to take"


def _amount(sim: Simulation, a: Action, way: Way) -> int:
    cfg = sim.cfg.crime
    if way == Way.SHOP:
        stock = sim.businesses[a.business_id or ""].inventory.get(FOOD, 0)
        return min(cfg.shop_portions, stock)
    victim = sim.citizens[a.target_citizen_id or ""]
    if a.resource == FOOD:
        return min(cfg.home_portions if way == Way.HOME else cfg.person_portions, victim.food)
    most = round(cfg.purse_days * MEALS_PER_DAY * town_grocery(sim).price)
    return min(max(1, round(cfg.purse_share * victim.balance)), max(1, most))


def steal(sim: Simulation, c: Citizen, a: Action) -> Theft | None:
    """Carry out a theft that was possible when the tick began. Returns None if
    somebody was quicker and there is nothing left."""
    if validate(sim, c, a) is not None:
        return None
    state = sim.state.crime
    way = way_of(sim, a)
    resource = a.resource or FOOD
    victim_id = a.business_id or a.target_citizen_id or ""
    amount = _amount(sim, a, way)
    theft_id = f"theft-{state.next_theft}"
    if resource == FOOD:
        tx = sim.ledger.move_resource(victim_id, c.id, FOOD, amount, REASON, ref=theft_id)
    else:
        tx = sim.ledger.transfer(victim_id, c.id, amount, REASON, ref=theft_id)
    state.next_theft += 1
    present = [c, *(o for o in sim.nearby(c) if o.alive)]
    theft = Theft(
        id=theft_id,
        tick=sim.clock.tick,
        way=way,
        thief_id=c.id,
        victim_id=victim_id,
        location_id=c.location_id,
        resource=resource,
        amount=amount,
        worth=amount * town_grocery(sim).price if resource == FOOD else amount,
        transaction_seq=tx.seq,
        around={o.id: round(o.needs.hunger, 1) for o in present if o.is_adult},
    )
    state.thefts.append(theft)
    stats = state.stats
    stats.thefts += 1
    stats.worth_taken += theft.worth
    if resource == FOOD:
        stats.food_taken += amount
    else:
        stats.money_taken += amount
    c.thefts += 1
    if victim_id in sim.citizens:
        sim.citizens[victim_id].times_robbed += 1

    victim = sim.name_of(victim_id)
    source = f"{victim}'s home" if way == Way.HOME else victim
    event = sim.emit(
        EventType.THEFT,
        f"{c.name} stole {goods(theft)} from {source}.",
        [c.id, victim_id] if victim_id in sim.citizens else [c.id],
        c.location_id,
        data={
            "theft_id": theft.id,
            "way": way.value,
            "victim": victim_id,
            "resource": resource,
            "amount": amount,
            "worth": theft.worth,
        },
        importance=0.7,
    )
    # A bad conscience, for those who have one.
    guilt = c.personality.honesty * (0.5 + 0.5 * c.personality.empathy)
    c.emotion.valence = max(-1.0, c.emotion.valence - 0.2 * guilt)
    remember(
        c,
        sim.clock.tick,
        MemoryKind.EPISODIC,
        f"I stole {goods(theft)} from {source}.",
        0.6,
        -0.6 * guilt,
        KnowledgeSource.EXPERIENCE,
        event_seq=event.seq,
        others=[victim_id] if victim_id in sim.citizens else [],
        tags=["theft", victim_id],
        capacity=sim.cfg.memory.capacity,
    )
    witnesses.look(sim, c, theft)
    return theft
