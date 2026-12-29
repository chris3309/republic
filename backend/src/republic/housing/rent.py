"""Rent days and evictions.

A lease's rent falls due every `rent_period_days`. The adults living in the
house pay it together: each pays an equal share of what is due from money
above a small food reserve, and anyone who can pays the rest of a share
another could not. Rent moves through the ledger (reason "rent") to the
house's owner, even if the owner has died (it joins their estate).

What cannot be paid becomes arrears and counts as a missed payment. After
`missed_payments_before_eviction` short payments in a row, the landlord
decides whether to evict (more likely for a less empathetic, greedier
landlord who likes the tenants less; an estate always evicts). Evicted
households leave the same day; their arrears are written off.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.agents.knowledge import expected_daily_food_cost
from republic.events.models import EventType
from republic.housing.models import Property
from republic.housing.registry import (
    adult_residents,
    capped,
    moving_unit,
    refresh_house,
    rehouse,
    residents,
)
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.minds.assignment import uses_model
from republic.minds.desk import decide_later

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def spare_money(sim: Simulation, c: Citizen, reserve_days: float) -> int:
    """Money above a reserve of `reserve_days` of the citizen's food costs."""
    reserve = int(expected_daily_food_cost(sim, c) * reserve_days)
    return max(0, c.balance - reserve)


def pay_together(
    sim: Simulation, payers: list[Citizen], payee_id: str, amount: int, reason: str, ref: str
) -> int:
    """Payers split `amount` (equal shares first, then whoever has money left
    covers the rest), each keeping their food reserve. Returns what was paid."""
    reserve_days = sim.cfg.housing.rent_food_reserve_days
    left = {p.id: spare_money(sim, p, reserve_days) for p in payers}
    paid = 0
    share = -(-amount // max(1, len(payers)))  # ceiling division
    for rounds in range(2):
        for p in payers:
            if paid >= amount:
                break
            want = min(share, amount - paid) if rounds == 0 else amount - paid
            give = min(want, left[p.id])
            if give > 0 and p.id != payee_id:
                sim.ledger.transfer(p.id, payee_id, give, reason, ref)
                left[p.id] -= give
                paid += give
                p.spent_today += give
    return paid


def collect_rent(sim: Simulation) -> None:
    """Day start: every lease whose rent day has come is paid or falls behind."""
    tick = sim.clock.tick
    for prop in sim.state.housing.properties:
        lease = prop.lease
        if lease is None or tick < lease.next_due_tick:
            continue
        lease.rent_per_day = capped(sim, lease.rent_per_day)
        period = sim.cfg.housing.rent_period_days
        lease.next_due_tick += period * sim.clock.ticks_per_day
        payers = adult_residents(sim, prop.house_id)
        due = lease.rent_per_day * period + lease.arrears
        if due <= 0 or not payers:
            continue
        paid = pay_together(sim, payers, prop.owner_id, due, "rent", prop.house_id)
        lease.paid_total += paid
        stats = sim.state.housing.stats
        stats.rent_paid += paid
        stats.rent_paid_today += paid
        owner = sim.citizens.get(prop.owner_id)
        if owner is not None:
            owner.income_today += paid
        home = sim.locations[prop.house_id].name
        if paid >= due:
            lease.arrears = 0
            lease.missed_payments = 0
            sim.emit(
                EventType.RENT_PAID,
                f"The tenants of {home} paid {paid} in rent to {sim.name_of(prop.owner_id)}.",
                [*[p.id for p in payers], prop.owner_id],
                prop.house_id,
                data={"paid": paid},
                importance=0.1,
            )
            continue
        lease.arrears = due - paid
        lease.missed_payments += 1
        stats.rent_missed += 1
        ev = sim.emit(
            EventType.RENT_MISSED,
            f"The tenants of {home} could pay only {paid} of {due} in rent; "
            f"{lease.arrears} is owed to {sim.name_of(prop.owner_id)}.",
            [*[p.id for p in payers], prop.owner_id],
            prop.house_id,
            data={
                "paid": paid,
                "due": due,
                "arrears": lease.arrears,
                "missed": lease.missed_payments,
            },
            importance=0.45,
        )
        for p in payers:
            remember(
                p,
                tick,
                MemoryKind.LIFE_EVENT,
                f"We could not pay the full rent for {home}.",
                0.6,
                -0.5,
                KnowledgeSource.EXPERIENCE,
                event_seq=ev.seq,
                others=[prop.owner_id],
                tags=["home", "rent", prop.house_id],
                capacity=sim.cfg.memory.capacity,
            )
        if (
            not sim.state.housing.rules.evictions
            or lease.missed_payments < sim.cfg.housing.missed_payments_before_eviction
        ):
            continue
        evicts = _landlord_evicts(sim, prop, payers)
        if owner is not None and owner.alive and uses_model(sim, owner):
            rule = "evict" if evicts else "wait"
            decide_later(sim, owner, "evict", rule, {"house": prop.house_id})
        elif evicts:
            evict(sim, prop)


def tenants(sim: Simulation, house_id: str) -> list[Citizen]:
    return adult_residents(sim, house_id)


def may_evict(sim: Simulation, owner: Citizen, house_id: str) -> bool:
    """Whether this landlord may put the tenants of this house out right now."""
    prop = sim.properties.get(house_id)
    return (
        prop is not None
        and prop.owner_id == owner.id
        and prop.lease is not None
        and sim.state.housing.rules.evictions
        and prop.lease.missed_payments >= sim.cfg.housing.missed_payments_before_eviction
        and bool(tenants(sim, house_id))
    )


def eviction_probability(sim: Simulation, prop: Property, tenants: list[Citizen]) -> float:
    owner = sim.citizens.get(prop.owner_id)
    if owner is None or not owner.alive:
        return 1.0  # an estate cannot wait
    p = owner.personality
    likes = [owner.relationship(t.id).affinity for t in tenants]
    warmth = sum(likes) / len(likes) if likes else 0.0
    chance = 0.35 + 0.5 * (1 - p.empathy) + 0.3 * p.greed - 0.4 * max(0.0, warmth)
    return max(0.05, min(0.95, chance))


def _landlord_evicts(sim: Simulation, prop: Property, tenants: list[Citizen]) -> bool:
    return sim.rng.housing.random() < eviction_probability(sim, prop, tenants)


def evict(sim: Simulation, prop: Property) -> None:
    """Everyone living in the house leaves today; arrears are written off."""
    people = residents(sim, prop.house_id)
    lease = prop.lease
    arrears = lease.arrears if lease else 0
    tick = sim.clock.tick
    home = sim.locations[prop.house_id].name
    sim.state.housing.stats.evictions += 1
    ev = sim.emit(
        EventType.EVICTED,
        f"{sim.name_of(prop.owner_id)} evicted {', '.join(p.name for p in people)} "
        f"from {home} ({arrears} in unpaid rent).",
        [prop.owner_id, *[p.id for p in people]],
        prop.house_id,
        data={"arrears": arrears, "people": len(people)},
        importance=0.8,
    )
    owner = sim.citizens.get(prop.owner_id)
    for p in people:
        if p.is_adult:
            remember(
                p,
                tick,
                MemoryKind.GRIEVANCE,
                f"{sim.name_of(prop.owner_id)} evicted us from {home}.",
                0.9,
                -0.8,
                KnowledgeSource.EXPERIENCE,
                event_seq=ev.seq,
                others=[prop.owner_id],
                tags=["home", "eviction", prop.owner_id],
                capacity=sim.cfg.memory.capacity,
            )
            rel = p.relationship(prop.owner_id)
            rel.affinity = max(-1.0, rel.affinity - 0.3)
            rel.trust = max(0.0, rel.trust - 0.2)
    if owner is not None and owner.alive:
        remember(
            owner,
            tick,
            MemoryKind.LIFE_EVENT,
            f"I evicted my tenants from {home} for not paying the rent.",
            0.6,
            -0.1,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[p.id for p in people],
            tags=["home", "eviction", prop.house_id],
            capacity=sim.cfg.memory.capacity,
        )
    if lease is not None:
        lease.arrears = 0
    # Each household (a lead and the people who move with them) finds its own way.
    remaining = list(people)
    while remaining:
        adults = [p for p in remaining if p.is_adult]
        lead = adults[0] if adults else remaining[0]
        unit = [u for u in moving_unit(sim, lead) if u in remaining]
        rehouse(sim, unit, "evicted")
        remaining = [p for p in remaining if p not in unit]
    refresh_house(sim, prop.house_id, "market")
