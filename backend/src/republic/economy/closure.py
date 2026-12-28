"""Succession and winding down a business. See economy/enterprise.py."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.economy import market
from republic.economy.business import (
    Business,
    BusinessKind,
    BusinessStatus,
)
from republic.economy.ledger import FOOD, RAW
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

OBS = KnowledgeSource.OBSERVATION


# -- succession and winding down -------------------------------------------------------


def owner_died(sim: Simulation, dead: Citizen) -> None:
    """Pass a dead owner's businesses to an heir, or wind them down.

    Heirs follow the estate order (SIMULATION_RULES.md §8): partner, then the
    oldest living adult child, then the oldest adult housemate. Runs before
    the estate passes, so a wind-down's proceeds become part of the estate.
    """
    for biz in [b for b in sim.open_businesses if b.owner_id == dead.id]:
        heir = _heir(sim, dead)
        if heir is None:
            wind_down(sim, biz, "owner_died")
            continue
        biz.owner_id = heir.id
        biz.leader_id = heir.id
        sim.state.enterprise.successions += 1
        if heir.employer_id is None and heir.id not in biz.member_ids:
            # An heir without a job comes to run it themselves.
            biz.member_ids.append(heir.id)
            heir.employer_id = biz.id
            heir.worked_this_shift = True
            heir.missed_shifts = 0
            heir.days_unemployed = 0
        ev = sim.emit(
            EventType.BUSINESS_INHERITED,
            f"{heir.name} took over {biz.name} after {dead.name} died.",
            [heir.id, dead.id],
            biz.location_id,
            data={"business_id": biz.id, "from": dead.id, "to": heir.id},
            importance=0.7,
        )
        biz.record(sim.clock.tick, f"Inherited by {heir.name}")
        remember(
            heir,
            sim.clock.tick,
            MemoryKind.LIFE_EVENT,
            f"I inherited {biz.name} from {dead.name}.",
            0.9,
            0.2,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[dead.id],
            tags=["business", "inheritance", biz.id],
            capacity=sim.cfg.memory.capacity,
        )


def _heir(sim: Simulation, dead: Citizen) -> Citizen | None:
    if dead.partner_id is not None:
        partner = sim.citizens[dead.partner_id]
        if partner.alive and partner.is_adult:
            return partner
    kids = [sim.citizens[k] for k in dead.children_ids]
    adults = [k for k in kids if k.alive and k.is_adult]
    if adults:
        return max(adults, key=lambda k: (k.age, k.id))
    mates = [o for o in sim.alive if o.id != dead.id and o.home_id == dead.home_id and o.is_adult]
    if mates:
        return max(mates, key=lambda o: (o.age, o.id))
    return None


def wind_down(sim: Simulation, biz: Business, reason: str) -> None:
    """Close a business: let staff go, sell stock, pay arrears, settle with the
    owner, vacate the premises. Every movement goes through the ledger."""
    tick = sim.clock.tick
    owner = sim.citizens.get(biz.owner_id) if biz.owner_id else None
    staff = list(biz.member_ids)
    biz.status = BusinessStatus.CLOSED
    biz.closed_tick = tick
    biz.closure_reason = reason
    biz.open_positions = 0
    for cid in staff:
        worker = sim.citizens[cid]
        if cid == biz.owner_id:
            # The owner simply stops working there (no "laid off" memory).
            biz.member_ids.remove(cid)
            worker.employer_id = None
            worker.worked_this_shift = False
            if worker.intention is not None and worker.intention.business_id == biz.id:
                worker.intention = None
            continue
        market.separate(sim, worker, biz, EventType.LAID_OFF, "business_closed")

    # Sell off stock to businesses that use it, at a discount.
    sold: dict[str, int] = {}
    for res in sorted(biz.inventory):
        qty = biz.inventory.get(res, 0)
        if qty <= 0:
            continue
        buyer_kind = BusinessKind.GROCERY if res == FOOD else BusinessKind.FARM
        ref_kind = BusinessKind.FARM if res == FOOD else BusinessKind.WORKSHOP
        unit = max(
            1,
            round(
                market.reference_price(sim, ref_kind) * sim.cfg.businesses.liquidation_price_factor
            ),
        )
        for buyer in sim.open_businesses:
            if qty <= 0:
                break
            if buyer.business_kind != buyer_kind or buyer.id == biz.id:
                continue
            reserve = buyer.daily_payroll(sim.clock.tick_minutes)
            take = min(qty, max(0, (buyer.balance - reserve) // unit))
            if take <= 0:
                continue
            cost = sim.ledger.trade(buyer.id, biz.id, res, take, unit, "liquidation")
            buyer.today.purchases += cost
            sold[res] = sold.get(res, 0) + take
            qty -= take
        if qty > 0 and owner is not None:
            sim.ledger.move_resource(biz.id, owner.id, res, qty, "liquidation")

    # Cash: wage arrears first (shared out pro rata if short), then the owner.
    owed = sum(biz.arrears.values())
    paid = 0
    if owed > 0 and biz.balance > 0:
        pot = min(owed, biz.balance)
        creditors = list(biz.arrears.items())
        shares = [pot * amount // owed for _, amount in creditors]
        left = pot - sum(shares)
        for i in range(left):
            shares[i % len(shares)] += 1
        for (cid, _), share in zip(creditors, shares, strict=True):
            if share > 0:
                sim.ledger.transfer(biz.id, cid, share, "wage_arrears")
                sim.citizens[cid].income_today += share
                paid += share
    written_off = owed - paid
    sim.state.enterprise.arrears_written_off += written_off
    biz.arrears = {}
    returned = 0
    if biz.balance > 0 and owner is not None:
        returned = biz.balance
        sim.ledger.transfer(biz.id, owner.id, returned, "liquidation")
        if owner.alive:
            owner.income_today += returned

    # The premises stand empty for the next founder.
    site = sim.locations[biz.location_id]
    site.kind = LocationKind.VACANT
    site.business_id = None
    site.name = f"Empty shop, {site.address}" if site.address else f"Empty shop (was {biz.name})"
    sim.business_closed(biz)
    stats = sim.state.enterprise
    stats.closed_by_reason[reason] = stats.closed_by_reason.get(reason, 0) + 1

    why = {
        "bankruptcy": "went bankrupt",
        "owner_died": "closed after its owner died",
    }.get(reason, "closed")
    ev = sim.emit(
        EventType.BUSINESS_CLOSED,
        f"{biz.name} {why}.",
        [owner.id] if owner is not None else [],
        biz.location_id,
        data={
            "business_id": biz.id,
            "reason": reason,
            "staff_let_go": len(staff),
            "food_sold": sold.get(FOOD, 0),
            "raw_sold": sold.get(RAW, 0),
            "arrears_paid": paid,
            "arrears_written_off": written_off,
            "returned_to_owner": returned,
            "capital_invested": biz.capital_invested,
            "owner_drawn": biz.owner_drawn,
        },
        importance=0.9,
    )
    biz.record(tick, f"Closed ({reason})")
    if owner is not None and owner.alive and reason == "bankruptcy":
        owner.ventures_failed += 1
        owner.emotion.valence = max(-1.0, owner.emotion.valence - 0.3)
        sim.emit(
            EventType.VENTURE_FAILED,
            f"{owner.name} lost their business, {biz.name}.",
            [owner.id],
            biz.location_id,
            data={"business_id": biz.id, "returned": returned},
            importance=0.6,
        )
        remember(
            owner,
            tick,
            MemoryKind.LIFE_EVENT,
            f"My business, {biz.name}, went bankrupt.",
            1.0,
            -0.9,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            tags=["work", "business", "grievance", biz.id],
            capacity=sim.cfg.memory.capacity,
        )
    for cid in staff:
        believe(sim.citizens[cid], f"closed:{biz.id}", True, OBS, tick)
