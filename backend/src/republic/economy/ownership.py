"""Owners' daily decisions: arrears, investment, the insolvency count,
pricing and draws. See economy/enterprise.py for the overview."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.agents.knowledge import known_groceries
from republic.economy import market
from republic.economy.business import (
    Business,
    BusinessKind,
    PricingChoice,
)
from republic.economy.ledger import RAW
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource
from republic.minds.assignment import uses_model
from republic.minds.desk import decide_later
from republic.minds.models import DecidedBy
from republic.rumours import tracking

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation
from republic.economy.closure import wind_down
from republic.economy.founding import daily_food_cost

OBS = KnowledgeSource.OBSERVATION


# -- owners' daily money decisions --------------------------------------------------


def _owner(sim: Simulation, biz: Business) -> Citizen | None:
    if biz.owner_id is None:
        return None
    owner = sim.citizens[biz.owner_id]
    return owner if owner.alive else None


def _owner_keeps(sim: Simulation, owner: Citizen) -> int:
    return math.ceil(sim.cfg.businesses.founder_reserve_days * daily_food_cost(sim, owner))


def settle_accounts(sim: Simulation) -> None:
    """Daily, for owned businesses: pay back wage arrears, then let the owner
    put savings in if the business cannot cover a day of payroll."""
    tm = sim.clock.tick_minutes
    for biz in sim.open_businesses:
        if not biz.is_owned:
            continue
        _pay_arrears(sim, biz)
        owner = _owner(sim, biz)
        if owner is None or not sim.cfg.businesses.owner_injections:
            continue
        payroll = biz.daily_payroll(tm)
        if payroll <= 0 or biz.balance >= payroll:
            continue
        p = owner.personality
        willing = 0.4 + 0.4 * p.loyalty + 0.3 * p.risk_tolerance - 0.4 * p.greed
        spare = owner.balance - _owner_keeps(sim, owner)
        amount = min(2 * payroll - biz.balance, spare)
        if willing <= 0.5 or amount <= 0:
            continue
        sim.ledger.transfer(owner.id, biz.id, amount, "owner_investment")
        biz.capital_invested += amount
        sim.emit(
            EventType.OWNER_INVESTED,
            f"{owner.name} put {amount} credits of their savings into {biz.name}.",
            [owner.id],
            biz.location_id,
            data={"business_id": biz.id, "amount": amount, "balance": biz.balance},
            importance=0.3,
        )


def _pay_arrears(sim: Simulation, biz: Business) -> None:
    for cid in list(biz.arrears):
        owed = biz.arrears[cid]
        worker = sim.citizens[cid]
        if not worker.alive:
            sim.state.enterprise.arrears_written_off += owed
            del biz.arrears[cid]
            continue
        pay = min(owed, biz.balance)
        if pay <= 0:
            break
        sim.ledger.transfer(biz.id, cid, pay, "wage_arrears")
        worker.income_today += pay
        worker.unpaid_wage_ticks = 0 if pay == owed else worker.unpaid_wage_ticks
        if pay == owed:
            del biz.arrears[cid]
        else:
            biz.arrears[cid] = owed - pay


def check_insolvency(sim: Simulation) -> None:
    """Count consecutive insolvent days; wind down after the configured number."""
    cfg = sim.cfg.businesses
    if sim.clock.tick == 0:
        return
    tm = sim.clock.tick_minutes
    for biz in list(sim.open_businesses):
        if not biz.is_owned and not cfg.founding_businesses_can_fail:
            continue
        if biz.founded_tick is not None:
            age_days = (sim.clock.tick - biz.founded_tick) / sim.clock.ticks_per_day
            if age_days < cfg.grace_days:
                continue
        y = biz.yesterday
        payroll = biz.daily_payroll(tm, extra_employees=0 if biz.member_ids else 1)
        losing = y.revenue < y.wages_paid + y.purchases
        stockless = biz.inventory.get(biz.product, 0) == 0
        # Dormant: nobody works there and it sold nothing, so it cannot trade.
        dormant = not biz.member_ids and y.units_sold == 0
        insolvent = (
            y.unpaid_worker_ticks > 0
            or (biz.balance < payroll and losing)
            or (biz.balance < payroll and stockless and y.revenue == 0)
            or dormant
        )
        biz.insolvent_days = biz.insolvent_days + 1 if insolvent else 0
        if biz.insolvent_days >= cfg.bankruptcy_after_days:
            wind_down(sim, biz, "bankruptcy")


def competitor_price(sim: Simulation, biz: Business, owner: Citizen) -> int | None:
    """The lowest price among competitors, as the owner knows it.

    Grocers know rival shops' prices only through their own beliefs; producers
    see the wholesale prices they trade at.
    """
    best: int | None = None
    rivals = (
        known_groceries(sim, owner)
        if biz.business_kind == BusinessKind.GROCERY
        else sim.open_businesses
    )
    for other in rivals:
        if other.id == biz.id or other.business_kind != biz.business_kind:
            continue
        if biz.business_kind == BusinessKind.GROCERY:
            b = owner.beliefs.get(f"price:food:{other.id}")
            if b is None or isinstance(b.value, str | bool):
                continue
            price = int(b.value)
        else:
            price = other.price
        if best is None or price < best:
            best = price
    return best


def owner_price(sim: Simulation, biz: Business) -> None:
    """The owner's daily pricing choice: hold, raise, cut or undercut."""
    owner = _owner(sim, biz)
    if owner is None:
        market.adjust_price(sim, biz)
        return
    options = pricing_options(sim, biz, owner)
    tracking.weighed(
        sim,
        owner,
        "pricing",
        _by_option(options),
        lambda: _by_option(pricing_options(sim, biz, owner)),
    )
    names = list(options)
    utilities = {n: sum(factors.values()) for n, (_, factors) in options.items()}
    best = max(utilities.values())
    temperature = sim.cfg.businesses.pricing_temperature
    weights = [math.exp((utilities[n] - best) / temperature) for n in names]
    total = sum(weights)
    r = sim.rng.business.random() * total
    acc = 0.0
    choice = names[-1]
    for n, w in zip(names, weights, strict=True):
        acc += w
        if r < acc:
            choice = n
            break
    if uses_model(sim, owner):  # minds/business.py carries on from here
        decide_later(sim, owner, "pricing", choice, {"business": biz.id})
    else:
        set_price(sim, biz, choice)


def _by_option(options: dict[str, tuple[int, dict[str, float]]]) -> dict[str, float]:
    return {f"{n}:{k}": v for n, (_, factors) in options.items() for k, v in factors.items()}


def pricing_options(
    sim: Simulation, biz: Business, owner: Citizen
) -> dict[str, tuple[int, dict[str, float]]]:
    """Each thing the owner could do: the new price, and named factors for it."""
    p = owner.personality
    old = biz.price
    step = max(1, round(old * sim.cfg.economy.price_adjust_rate))
    stock = biz.inventory.get(biz.product, 0)
    target = market.target_stock(sim, biz)
    ratio = stock / target if target > 0 else 1.0
    y = biz.yesterday
    trend = (y.units_sold - biz.demand_ema) / max(1.0, biz.demand_ema)
    trend = max(-1.0, min(1.0, trend))
    losing = 1.0 if y.revenue < y.wages_paid + y.purchases else 0.0
    rival = competitor_price(sim, biz, owner)
    gap = (old - rival) / rival if rival else 0.0
    if biz.business_kind == BusinessKind.GROCERY:
        floor = max(1, math.ceil(market.reference_price(sim, BusinessKind.FARM) * 1.1))
    else:
        floor = max(1, math.ceil(0.85 * market.unit_cost(sim, biz)))

    options: dict[str, tuple[int, dict[str, float]]] = {
        "hold": (
            old,
            {"steady": 0.3 if 0.5 <= ratio <= 1.5 else 0.0, "patience": 0.15 * p.patience},
        ),
        "raise": (
            old + step,
            {
                "short_stock": 0.6 if ratio < 0.5 else 0.0,
                "selling_well": 0.4 * trend,
                "greed": 0.3 * p.greed,
                "losing_money": 0.25 * losing,
                "dearer_than_rivals": -0.8 * gap if gap > 0 else 0.0,
                "cheapest_in_town": 0.3 if rival is not None and gap < -0.1 else 0.0,
                "baseline": -0.2,
            },
        ),
        "cut": (
            old - step,
            {
                "overstocked": 0.6 if ratio > 1.5 else 0.0,
                "sales_falling": -0.4 * trend,
                "greed": -0.2 * p.greed,
                "dearer_than_rivals": 0.8 * gap if gap > 0 else 0.0,
                "baseline": -0.2,
            },
        ),
    }
    if rival is not None and rival - step < old - step:
        options["undercut"] = (
            rival - step,
            {
                "dearer_than_rivals": 0.5 + 1.0 * max(0.0, gap),
                "risk": 0.4 * (p.risk_tolerance - 0.5),
                "greed": -0.2 * p.greed,
                "baseline": -0.35,
            },
        )
    # Prices below cost are not an option.
    return {n: o for n, o in options.items() if o[0] >= floor or n == "hold"}


def set_price(sim: Simulation, biz: Business, choice: str, by: DecidedBy = "rules") -> bool:
    """Do what the owner chose. A cap in force limits the new price. Returns
    False if the choice is no longer open to them."""
    owner = _owner(sim, biz)
    options = pricing_options(sim, biz, owner) if owner is not None else {}
    if owner is None or choice not in options:
        return False
    utilities = {n: sum(factors.values()) for n, (_, factors) in options.items()}
    old = biz.price
    stock = biz.inventory.get(biz.product, 0)
    new = market.clamp_price(sim, biz, max(1, options[choice][0]))
    biz.pricing = PricingChoice(
        decided_by=by,
        day=sim.clock.day,
        choice=choice,
        old_price=old,
        new_price=new,
        options={n: round(u, 4) for n, u in utilities.items()},
        factors={k: round(v, 4) for k, v in options[choice][1].items()},
    )
    if new != old:
        biz.price = new
        sim.emit(
            EventType.PRICE_CHANGED,
            f"{biz.name} {'raised' if new > old else 'lowered'} its price from {old} to {new}.",
            [owner.id],
            biz.location_id,
            data={"business_id": biz.id, "old": old, "new": new, "stock": stock, "choice": choice},
            importance=0.35,
        )
    return True


def _restock_budget(sim: Simulation, biz: Business) -> int:
    if biz.business_kind == BusinessKind.GROCERY:
        want = max(0, math.ceil(market.target_stock(sim, biz) * 1.25))
        return want * market.reference_price(sim, BusinessKind.FARM)
    if biz.business_kind == BusinessKind.FARM:
        want = max(0, market.raw_need(sim, biz) + biz.inventory.get(RAW, 0))
        return want * market.reference_price(sim, BusinessKind.WORKSHOP)
    return 0


def owner_draws(sim: Simulation) -> None:
    """Owners take a share of the cash beyond what the business needs."""
    cfg = sim.cfg.businesses
    tm = sim.clock.tick_minutes
    for biz in sim.open_businesses:
        owner = _owner(sim, biz)
        if owner is None or biz.arrears:
            continue
        # Keep enough to pay one more worker too, so the business can grow.
        room = 1 if len(biz.member_ids) < biz.max_employees else 0
        keep = math.ceil(
            cfg.draw_reserve_days * biz.daily_payroll(tm, extra_employees=room)
            + _restock_budget(sim, biz)
        )
        excess = biz.balance - keep
        if excess <= 0:
            continue
        share = cfg.draw_share_base + cfg.draw_share_greed * owner.personality.greed
        amount = int(excess * min(1.0, share))
        if amount <= 0:
            continue
        sim.ledger.transfer(biz.id, owner.id, amount, "owner_draw")
        owner.income_today += amount
        biz.owner_drawn += amount
