"""Economic mechanics: work, production, retail, hiring and daily planning.

All money and goods move through the ledger. Business decisions follow the
transparent rules in docs/SIMULATION_RULES.md (prices follow stock, wages
follow cash runway, hiring follows cash). Nothing here guarantees solvency.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from republic.agents.citizen import Activity, Citizen
from republic.economy.business import Business, BusinessKind, DailyStats
from republic.economy.ledger import FOOD, RAW
from republic.events.models import EventType
from republic.institutions.rules import adjust_price as lawful_price
from republic.institutions.rules import adjust_wage as lawful_wage
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.simulation.state import Notice

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

SKILL_FOR = {
    BusinessKind.FARM: "farming",
    BusinessKind.WORKSHOP: "crafting",
    BusinessKind.GROCERY: "retail",
}


def skill_factor(c: Citizen, biz: Business) -> float:
    return 0.6 + 0.8 * c.skills.get(SKILL_FOR[biz.business_kind], 0.3)


# -- per-tick work ---------------------------------------------------------


def work_tick(sim: Simulation, c: Citizen, biz: Business) -> None:
    """One tick of work: produce, then get paid if the business can pay."""
    cfg = sim.cfg.economy
    s = sim.cfg.scale
    c.activity = Activity.WORKING
    c.worked_this_shift = True
    biz.today.worker_ticks += 1
    skill_name = SKILL_FOR[biz.business_kind]
    c.skills[skill_name] = min(1.0, c.skills.get(skill_name, 0.3) + cfg.skill_gain_per_work_tick)

    if biz.business_kind == BusinessKind.FARM:
        factor = 1.0 if biz.inventory.get(RAW, 0) > 0 else cfg.farm_food_without_raw_factor
        biz.production_progress += s(cfg.farm_food_per_worker_tick) * skill_factor(c, biz) * factor
        units = int(biz.production_progress)
        if units > 0:
            biz.production_progress -= units
            sim.ledger.produce(biz.id, FOOD, units, "farming")
            biz.today.units_produced += units
            biz.raw_progress += units * cfg.farm_raw_per_food
            need = int(biz.raw_progress)
            have = biz.inventory.get(RAW, 0)
            use = min(need, have)
            if use > 0:
                sim.ledger.consume(biz.id, RAW, use, "farm_input")
                biz.raw_progress -= use
            if have == 0:
                biz.raw_progress = min(biz.raw_progress, 1.0)
    elif biz.business_kind == BusinessKind.WORKSHOP:
        deposit = sim.deposit("timber")
        biz.production_progress += s(cfg.workshop_raw_per_worker_tick) * skill_factor(c, biz)
        units = min(int(biz.production_progress), int(deposit.amount))
        if units > 0:
            biz.production_progress -= units
            deposit.amount -= units
            sim.ledger.produce(biz.id, RAW, units, "harvesting")
            biz.today.units_produced += units
        biz.production_progress = min(biz.production_progress, 3.0)

    wage = biz.wage_per_tick
    if wage > 0 and biz.balance >= wage:
        sim.ledger.transfer(biz.id, c.id, wage, "wage")
        c.income_today += wage
        biz.today.wages_paid += wage
        c.unpaid_wage_ticks = max(0, c.unpaid_wage_ticks - 1)
    else:
        biz.today.unpaid_worker_ticks += 1
        if c.id == biz.owner_id:
            return  # an owner going without their own wage owes it to nobody
        c.unpaid_wage_ticks += 1
        if biz.is_owned and wage > 0:
            # Owned businesses owe unpaid wages (paid back before the owner
            # draws, and first in a wind-down). See economy/enterprise.py.
            biz.arrears[c.id] = biz.arrears.get(c.id, 0) + wage
        day = sim.clock.day
        if biz.unpaid_reported_day != day:
            biz.unpaid_reported_day = day
            sim.emit(
                EventType.WAGES_UNPAID,
                f"{biz.name} could not pay its workers.",
                [c.id],
                biz.location_id,
                data={"business_id": biz.id, "balance": biz.balance, "wage": wage},
                importance=0.7,
            )
        if c.unpaid_wage_ticks in (1, 8):
            remember(
                c,
                sim.clock.tick,
                MemoryKind.GRIEVANCE,
                f"{biz.name} did not pay my wages.",
                0.6,
                -0.6,
                KnowledgeSource.EXPERIENCE,
                tags=["wages", "grievance", biz.id],
                capacity=sim.cfg.memory.capacity,
            )


# -- retail ------------------------------------------------------------------


def purchase(sim: Simulation, c: Citizen, biz: Business, wanted: int) -> str:
    """Try to buy up to `wanted` food. Returns the outcome code."""
    tick = sim.clock.tick
    price = biz.price
    stock = biz.inventory.get(FOOD, 0)
    believe(c, f"price:food:{biz.id}", price, KnowledgeSource.OBSERVATION, tick)
    if not sim.is_staffed(biz):
        believe(c, f"open:{biz.id}", False, KnowledgeSource.OBSERVATION, tick)
        _failed(sim, c, biz, "store_closed", f"{c.name} found {biz.name} unstaffed and closed.")
        return "store_closed"
    if stock <= 0:
        believe(c, f"stock:food:{biz.id}", 0, KnowledgeSource.OBSERVATION, tick)
        _failed(sim, c, biz, "out_of_stock", f"{c.name} found no food at {biz.name}.")
        return "out_of_stock"
    affordable = c.balance // price
    if affordable <= 0:
        _failed(sim, c, biz, "cannot_afford", f"{c.name} could not afford groceries.")
        remember(
            c,
            tick,
            MemoryKind.EPISODIC,
            f"I could not afford food at {biz.name} (price {price}).",
            0.6,
            -0.6,
            KnowledgeSource.EXPERIENCE,
            tags=["food", "poverty", biz.id],
            capacity=sim.cfg.memory.capacity,
        )
        return "cannot_afford"
    qty = max(1, min(wanted, affordable, stock))
    cost = sim.ledger.trade(c.id, biz.id, FOOD, qty, price, "retail")
    c.spent_today += cost
    c.activity = Activity.SHOPPING
    biz.today.revenue += cost
    biz.today.units_sold += qty
    left = biz.inventory.get(FOOD, 0)
    believe(c, f"stock:food:{biz.id}", left, KnowledgeSource.OBSERVATION, tick)
    units = "unit" if qty == 1 else "units"
    sim.emit(
        EventType.FOOD_PURCHASED,
        f"{c.name} purchased {qty} {units} of food for {cost} credits.",
        [c.id],
        biz.location_id,
        data={"quantity": qty, "price": price, "cost": cost, "business_id": biz.id},
        importance=0.3,
    )
    if left == 0:
        sim.emit(
            EventType.STOCK_DEPLETED,
            f"{biz.name} ran out of food.",
            [],
            biz.location_id,
            data={"business_id": biz.id},
            importance=0.8,
        )
    return "ok"


def _failed(sim: Simulation, c: Citizen, biz: Business, reason: str, message: str) -> None:
    sim.emit(
        EventType.PURCHASE_FAILED,
        message,
        [c.id],
        biz.location_id,
        data={"reason": reason, "business_id": biz.id, "price": biz.price},
        importance=0.55,
    )


# -- employment -------------------------------------------------------------


def hire(sim: Simulation, c: Citizen, biz: Business) -> None:
    biz.member_ids.append(c.id)
    biz.open_positions = max(0, biz.open_positions - 1)
    c.employer_id = biz.id
    c.worked_this_shift = True  # no penalty for the shift already under way
    c.missed_shifts = 0
    c.unpaid_wage_ticks = 0
    c.days_unemployed = 0
    tick = sim.clock.tick
    believe(c, f"opening:{biz.id}", biz.open_positions, KnowledgeSource.OBSERVATION, tick)
    ev = sim.emit(
        EventType.HIRED,
        f"{c.name} accepted employment at {biz.name}.",
        [c.id],
        biz.location_id,
        data={"business_id": biz.id, "wage": biz.wage_per_tick},
        importance=0.7,
    )
    biz.record(tick, f"Hired {c.name}")
    remember(
        c,
        tick,
        MemoryKind.LIFE_EVENT,
        f"I started working at {biz.name}.",
        0.8,
        0.6,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["work", biz.id],
        capacity=sim.cfg.memory.capacity,
    )


def separate(sim: Simulation, c: Citizen, biz: Business, how: EventType, reason: str) -> None:
    """End employment (quit, fired, laid off)."""
    if c.id in biz.member_ids:
        biz.member_ids.remove(c.id)
    c.employer_id = None
    c.worked_this_shift = False
    tick = sim.clock.tick
    messages = {
        EventType.QUIT_JOB: f"{c.name} quit their job at {biz.name}.",
        EventType.FIRED: f"{biz.name} fired {c.name} for missing shifts.",
        EventType.LAID_OFF: f"{biz.name} laid off {c.name}.",
    }
    ev = sim.emit(
        how,
        messages[how],
        [c.id],
        biz.location_id,
        data={"business_id": biz.id, "reason": reason},
        importance=0.75,
    )
    biz.record(tick, messages[how])
    remember(
        c,
        tick,
        MemoryKind.LIFE_EVENT,
        messages[how]
        .replace(c.name, "I")
        .replace("fired I", "fired me")
        .replace("laid off I", "laid me off"),
        0.8,
        -0.2 if how == EventType.QUIT_JOB else -0.7,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["work", biz.id] + (["grievance"] if how != EventType.QUIT_JOB else []),
        capacity=sim.cfg.memory.capacity,
    )
    if c.intention is not None and c.intention.business_id == biz.id:
        c.intention = None


def process_applications(sim: Simulation, biz: Business, applicants: list[Citizen]) -> None:
    """Hire the best applicants this tick; ties broken by the tick's priority order."""
    skill = SKILL_FOR[biz.business_kind]
    ranked = sorted(
        applicants, key=lambda c: (-round(c.skills.get(skill, 0), 3), sim.priority[c.id])
    )
    for c in ranked:
        if biz.open_positions > 0:
            hire(sim, c, biz)
        else:
            believe(c, f"opening:{biz.id}", 0, KnowledgeSource.OBSERVATION, sim.clock.tick)
            sim.emit(
                EventType.APPLICATION_REJECTED,
                f"{c.name} applied at {biz.name} but there were no openings.",
                [c.id],
                biz.location_id,
                data={"business_id": biz.id},
                importance=0.4,
            )


# -- daily planning -----------------------------------------------------------


def daily_planning(sim: Simulation) -> None:
    """Run every business's daily rules at the start of each simulated day.

    Owned businesses (economy/enterprise.py) add steps: settling arrears and
    owner investment, the bankruptcy check, the owner's own pricing decision
    and owner draws.
    """
    # Imported here: enterprise imports this module.
    from republic.economy import enterprise

    owned = sim.cfg.businesses.enabled
    for biz in sim.open_businesses:
        _roll_stats(sim, biz)
        _spoil(sim, biz)
    for biz in sim.open_businesses:
        _attendance(sim, biz)
    if owned:
        enterprise.settle_accounts(sim)
        enterprise.check_insolvency(sim)
    for biz in sim.open_businesses:
        if owned and biz.owner_id is not None:
            enterprise.owner_price(sim, biz)
        else:
            _adjust_price(sim, biz)
    _restock(sim)
    if owned:
        enterprise.owner_draws(sim)
    for biz in sim.open_businesses:
        _adjust_wage(sim, biz)
        _staffing(sim, biz)
    _post_notices(sim)


def clamp_price(sim: Simulation, biz: Business, price: int) -> int:
    """The price a business may charge under the laws in force (a council's
    price cap, institutions/rules.py). Every pricing rule goes through here,
    owners' choices included."""
    return max(1, lawful_price(sim, biz, price))


def wage_floor(sim: Simulation, biz: Business) -> int:
    """The lowest wage this business may pay: the configured minimum, raised
    by any minimum-wage law in force."""
    floor = sim.cfg.economy.min_wage_per_tick
    return lawful_wage(sim, biz, floor)


def cheapest(sim: Simulation, kind: BusinessKind, with_stock: bool = False) -> Business | None:
    """The open business of this kind with the lowest price (ties: oldest)."""
    best: Business | None = None
    for b in sim.open_businesses:
        if b.business_kind != kind:
            continue
        if with_stock and b.inventory.get(b.product, 0) <= 0:
            continue
        if best is None or b.price < best.price:
            best = b
    return best


def reference_price(sim: Simulation, kind: BusinessKind) -> int:
    """The going price of what businesses of this kind sell."""
    best = cheapest(sim, kind)
    if best is not None:
        return best.price
    eco = sim.cfg.economy
    return {
        BusinessKind.FARM: eco.initial_wholesale_food_price,
        BusinessKind.WORKSHOP: eco.initial_raw_material_price,
        BusinessKind.GROCERY: eco.initial_retail_food_price,
    }[kind]


def _roll_stats(sim: Simulation, biz: Business) -> None:
    y = biz.today
    biz.yesterday = y
    biz.today = DailyStats()
    if sim.clock.tick > 0:
        biz.demand_ema = 0.7 * biz.demand_ema + 0.3 * y.units_sold
        weight = sim.cfg.economy.profit_smoothing
        biz.profit_ema = (1 - weight) * biz.profit_ema + weight * y.profit
        sim.emit(
            EventType.BUSINESS_REPORT,
            f"{biz.name}: revenue {y.revenue}, wages {y.wages_paid}, "
            f"sold {y.units_sold}, produced {y.units_produced}, balance {biz.balance}.",
            [],
            biz.location_id,
            data={
                "business_id": biz.id,
                "revenue": y.revenue,
                "wages_paid": y.wages_paid,
                "units_sold": y.units_sold,
                "units_produced": y.units_produced,
                "balance": biz.balance,
                "employees": len(biz.member_ids),
            },
            importance=0.3,
        )


def _spoil(sim: Simulation, biz: Business) -> None:
    """Stored food perishes at a fixed daily rate (a recorded resource sink)."""
    if sim.clock.tick == 0:
        return
    food = biz.inventory.get(FOOD, 0)
    lost = int(food * sim.cfg.economy.food_spoilage_per_day)
    if lost > 0:
        sim.ledger.consume(biz.id, FOOD, lost, "spoilage")


def _attendance(sim: Simulation, biz: Business) -> None:
    if sim.clock.tick == 0:
        return
    limit = sim.cfg.economy.missed_shifts_before_firing
    for cid in list(biz.member_ids):
        c = sim.citizens[cid]
        if not c.alive:
            separate(sim, c, biz, EventType.LAID_OFF, "deceased")
            continue
        if cid == biz.owner_id:
            c.worked_this_shift = False  # owners keep their own hours
            continue
        if c.worked_this_shift:
            c.missed_shifts = 0
        else:
            c.missed_shifts += 1
            sim.emit(
                EventType.SHIFT_MISSED,
                f"{c.name} missed a shift at {biz.name}.",
                [c.id],
                biz.location_id,
                data={"business_id": biz.id, "missed": c.missed_shifts},
                importance=0.45,
            )
            if c.missed_shifts >= limit:
                separate(sim, c, biz, EventType.FIRED, "missed_shifts")
                continue
        c.worked_this_shift = False


def _target_stock(sim: Simulation, biz: Business) -> float:
    if biz.business_kind == BusinessKind.GROCERY:
        return max(10.0, biz.demand_ema * 2.0)
    if biz.business_kind == BusinessKind.FARM:
        return max(10.0, biz.demand_ema * 1.5)
    return max(5.0, biz.demand_ema * 2.0)


def target_stock(sim: Simulation, biz: Business) -> float:
    """Stock the business aims to hold (see SIMULATION_RULES.md §4)."""
    return _target_stock(sim, biz)


def adjust_price(sim: Simulation, biz: Business) -> None:
    """The rule-based price step used by businesses without an owner."""
    _adjust_price(sim, biz)


def unit_cost(sim: Simulation, biz: Business) -> float:
    """Labour (and input) cost of one unit at today's wage and staff skills.

    Producers will not price far below this; they cut staff instead.
    """
    cfg = sim.cfg.economy
    staff = [sim.citizens[cid] for cid in biz.member_ids]
    skill = sum(skill_factor(c, biz) for c in staff) / len(staff) if staff else 1.0
    if biz.business_kind == BusinessKind.FARM:
        per_tick = sim.cfg.scale(cfg.farm_food_per_worker_tick) * skill
        raw_price = reference_price(sim, BusinessKind.WORKSHOP)
        return biz.wage_per_tick / per_tick + cfg.farm_raw_per_food * raw_price
    if biz.business_kind == BusinessKind.WORKSHOP:
        per_tick = sim.cfg.scale(cfg.workshop_raw_per_worker_tick) * skill
        return biz.wage_per_tick / per_tick
    return 0.0


def _adjust_price(sim: Simulation, biz: Business) -> None:
    rate = sim.cfg.economy.price_adjust_rate
    stock = biz.inventory.get(biz.product, 0)
    target = _target_stock(sim, biz)
    old = biz.price
    step = max(1, round(old * rate))
    new = old
    if stock < 0.5 * target:
        new = old + step
    elif stock > 1.5 * target:
        new = old - step
    floor = max(1, math.ceil(0.85 * unit_cost(sim, biz)))
    if biz.business_kind == BusinessKind.GROCERY:
        # Cost-plus pricing: aim for a markup over the wholesale price that
        # widens when shelves run short and narrows when they overflow.
        wholesale = reference_price(sim, BusinessKind.FARM)
        markup = sim.cfg.economy.retail_markup
        if stock < 0.5 * target:
            markup += 0.3
        elif stock > 1.5 * target:
            markup -= 0.25
        aim = max(1, round(wholesale * (1 + markup)))
        new = old + step if aim > old else old - step if aim < old else old
        if abs(aim - old) < step:
            new = aim
        floor = max(1, math.ceil(wholesale * 1.1))
    # Laws in force (a price cap) override the business's own rule.
    new = clamp_price(sim, biz, max(floor, new))
    if new != old:
        biz.price = new
        sim.emit(
            EventType.PRICE_CHANGED,
            f"{biz.name} {'raised' if new > old else 'lowered'} its price from {old} to {new}.",
            [],
            biz.location_id,
            data={"business_id": biz.id, "old": old, "new": new, "stock": stock},
            importance=0.35,
        )


def _buy_wholesale(sim: Simulation, buyer: Business, seller: Business, want: int) -> int:
    reserve = buyer.daily_payroll(sim.clock.tick_minutes)
    affordable = max(0, (buyer.balance - reserve) // max(1, seller.price))
    qty = min(want, seller.inventory.get(seller.product, 0), affordable)
    if qty <= 0:
        return 0
    cost = sim.ledger.trade(buyer.id, seller.id, seller.product, qty, seller.price, "wholesale")
    seller.today.revenue += cost
    seller.today.units_sold += qty
    buyer.today.purchases += cost
    sim.emit(
        EventType.WHOLESALE_TRADE,
        f"{buyer.name} bought {qty} {seller.product.replace('_', ' ')} from {seller.name} "
        f"for {cost} credits.",
        [],
        buyer.location_id,
        data={"buyer": buyer.id, "seller": seller.id, "quantity": qty, "cost": cost},
        importance=0.35,
    )
    return qty


def _sellers(sim: Simulation, kind: BusinessKind) -> list[Business]:
    """Open sellers of one kind, cheapest first (ties: oldest first)."""
    found = [b for b in sim.open_businesses if b.business_kind == kind]
    return sorted(found, key=lambda b: b.price)  # sorted() is stable


def _buy_from_cheapest(sim: Simulation, buyer: Business, kind: BusinessKind, want: int) -> None:
    for seller in _sellers(sim, kind):
        if want <= 0:
            return
        if seller.inventory.get(seller.product, 0) <= 0:
            continue
        want -= _buy_wholesale(sim, buyer, seller, want)


def raw_need(sim: Simulation, farm: Business) -> int:
    """Raw materials a farm wants to hold for two days of production."""
    cfg = sim.cfg.economy
    shift = farm.shift_ticks(sim.clock.tick_minutes)
    expected_food = len(farm.member_ids) * shift * cfg.farm_food_per_worker_tick
    return math.ceil(expected_food * cfg.farm_raw_per_food * 2) - farm.inventory.get(RAW, 0)


def food_need(sim: Simulation, grocery: Business) -> int:
    """Food a grocery wants to buy to reach 1.25 x its target stock."""
    return math.ceil(_target_stock(sim, grocery) * 1.25) - grocery.inventory.get(FOOD, 0)


def _restock(sim: Simulation) -> None:
    """Wholesale buying between businesses: farms buy raw materials, then
    groceries buy food, each from the cheapest seller that has stock."""
    for farm in sim.open_businesses:
        if farm.business_kind == BusinessKind.FARM:
            need = raw_need(sim, farm)
            if need > 0:
                _buy_from_cheapest(sim, farm, BusinessKind.WORKSHOP, need)
    for grocery in sim.open_businesses:
        if grocery.business_kind == BusinessKind.GROCERY:
            need = food_need(sim, grocery)
            if need > 0:
                _buy_from_cheapest(sim, grocery, BusinessKind.FARM, need)


def _adjust_wage(sim: Simulation, biz: Business) -> None:
    """Wages follow recent profit, so savings alone never pay for a raise.

    One day says little: a shop that restocks every other day looks profitable
    in between. Hence the smoothed profit.
    """
    cfg = sim.cfg.economy
    tm = sim.clock.tick_minutes
    employees = len(biz.member_ids)
    runway = biz.runway_days(tm, extra_employees=0 if employees else 1)
    old = biz.wage_per_tick
    step = max(1, round(old * cfg.wage_adjust_rate))
    new = old
    # With nobody on the payroll, a lower wage would save nothing.
    losing = employees > 0 and biz.profit_ema < 0
    if runway < 2 or losing:
        new = max(wage_floor(sim, biz), old - step)
    elif runway > 10 and biz.profit_ema > 0:
        new = old + step
    # Laws in force (a minimum wage) override the business's own rule.
    new = max(new, wage_floor(sim, biz))
    if new != old:
        biz.wage_per_tick = new
        sim.emit(
            EventType.WAGE_CHANGED,
            f"{biz.name} {'raised' if new > old else 'cut'} wages from {old} to {new} per tick.",
            [],
            biz.location_id,
            data={"business_id": biz.id, "old": old, "new": new, "runway_days": round(runway, 2)},
            importance=0.5,
        )


def expected_output(sim: Simulation, biz: Business) -> float:
    """Units per day the current staff would produce at their skill levels."""
    cfg = sim.cfg.economy
    rate = {
        BusinessKind.FARM: cfg.farm_food_per_worker_tick,
        BusinessKind.WORKSHOP: cfg.workshop_raw_per_worker_tick,
    }.get(biz.business_kind, 0.0)
    ticks = biz.shift_ticks(sim.clock.tick_minutes)
    return sum(
        sim.cfg.scale(rate) * skill_factor(sim.citizens[cid], biz) * ticks for cid in biz.member_ids
    )


def _staffing(sim: Simulation, biz: Business) -> None:
    """Hiring and layoffs. Producers staff to match demand; shops to match sales."""
    tm = sim.clock.tick_minutes
    employees = len(biz.member_ids)
    y = biz.yesterday
    if biz.staff_ids and biz.runway_days(tm) < 1 and y.unpaid_worker_ticks > 0:
        newest = sim.citizens[biz.staff_ids[-1]]  # an owner never lays themself off
        separate(sim, newest, biz, EventType.LAID_OFF, "cash_shortfall")
        employees -= 1

    stock = biz.inventory.get(biz.product, 0)
    target = _target_stock(sim, biz)
    if biz.business_kind == BusinessKind.GROCERY:
        needed = employees < 2 or biz.demand_ema > 40 * employees
        stocked_up = False
    else:
        output = expected_output(sim, biz)
        needed = (output < biz.demand_ema * 1.05 and stock < 1.5 * target) or stock < 0.5 * target
        stocked_up = stock > 2 * target
        if stock > 3 * target and output > biz.demand_ema and employees > 1:
            for _ in range(max(1, employees // 4)):
                if not biz.staff_ids:
                    break
                newest = sim.citizens[biz.staff_ids[-1]]
                separate(sim, newest, biz, EventType.LAID_OFF, "overstocked")
                employees -= 1

    before = biz.open_positions
    with_one_more = biz.runway_days(tm, extra_employees=1)
    if employees == 0 and biz.balance >= biz.wage_per_tick * biz.shift_ticks(tm) * 3:
        biz.open_positions = 1
    elif not stocked_up and needed and employees < biz.max_employees and with_one_more >= 5:
        biz.open_positions = min(biz.max_employees - employees, 1 + int(with_one_more // 15))
    else:
        biz.open_positions = 0
    if biz.open_positions > before:
        sim.emit(
            EventType.POSITION_OPENED,
            f"{biz.name} is hiring ({biz.open_positions} open).",
            [],
            biz.location_id,
            data={"business_id": biz.id, "openings": biz.open_positions},
            importance=0.45,
        )


def _post_notices(sim: Simulation) -> None:
    tick = sim.clock.tick
    notices: list[Notice] = []
    recent = 3 * sim.clock.ticks_per_day
    for biz in sim.state.businesses:
        if not biz.is_open:
            # Closures stay on the board for three days.
            if biz.closed_tick is not None and tick - biz.closed_tick <= recent:
                notices.append(
                    Notice(business_id=biz.id, kind="closed", value=1, posted_tick=biz.closed_tick)
                )
            continue
        notices.append(
            Notice(business_id=biz.id, kind="opening", value=biz.open_positions, posted_tick=tick)
        )
        notices.append(
            Notice(business_id=biz.id, kind="wage", value=biz.wage_per_tick, posted_tick=tick)
        )
        if biz.business_kind == BusinessKind.GROCERY:
            notices.append(
                Notice(business_id=biz.id, kind="price", value=biz.price, posted_tick=tick)
            )
    sim.state.notices = notices
    openings = sum(b.open_positions for b in sim.open_businesses)
    sim.emit(
        EventType.NOTICE_POSTED,
        f"The town notice board lists {openings} job opening{'s' if openings != 1 else ''}.",
        [],
        sim.first_location_id("square"),
        data={"openings": openings},
        importance=0.2,
    )
