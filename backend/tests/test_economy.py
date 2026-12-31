"""Ledger rules, conservation, purchases and wages."""

from __future__ import annotations

import pytest

from conftest import make_sim
from republic.agents.actions import Action, ActionKind
from republic.economy import market
from republic.economy.business import Business, BusinessKind, DailyStats
from republic.economy.ledger import FOOD, LedgerError
from republic.events.models import EventType
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants


def test_money_and_food_are_conserved_over_a_run() -> None:
    sim = make_sim(population=25, seed=3)
    for _ in range(6):
        sim.run(48)
        assert check_invariants(sim) == []
    money = sum(c.balance for c in sim.state.citizens) + sum(
        b.balance for b in sim.state.businesses
    )
    assert money == sim.ledger.totals.genesis_money
    assert sim.ledger.totals.produced.get(FOOD, 0) > 0
    assert sim.ledger.totals.consumed.get(FOOD, 0) > 0


def test_transfer_requires_funds_and_changes_nothing_on_failure() -> None:
    sim = make_sim()
    a, b = sim.state.citizens[0], sim.state.citizens[1]
    before = (a.balance, b.balance, sim.ledger.totals.tx_count)
    with pytest.raises(LedgerError):
        sim.ledger.transfer(a.id, b.id, a.balance + 1, "test")
    assert (a.balance, b.balance, sim.ledger.totals.tx_count) == before
    with pytest.raises(LedgerError):
        sim.ledger.transfer(a.id, b.id, 0, "test")
    with pytest.raises(LedgerError):
        sim.ledger.transfer(a.id, b.id, -5, "test")


def test_trade_is_atomic() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    grocery = sim.first_business(BusinessKind.GROCERY)
    sim.ledger.transfer(c.id, grocery.id, c.balance, "drain")
    stock = grocery.inventory[FOOD]
    with pytest.raises(LedgerError):
        sim.ledger.trade(c.id, grocery.id, FOOD, 1, grocery.price, "retail")
    assert grocery.inventory[FOOD] == stock
    assert c.balance == 0


def test_purchase_without_money_fails_cleanly() -> None:
    sim = make_sim()
    grocery = sim.first_business(BusinessKind.GROCERY)
    c = next(c for c in sim.state.citizens if c.employer_id is None)
    sim.ledger.transfer(c.id, grocery.id, c.balance, "drain")
    # Place the citizen in the open, staffed shop.
    sim.run(4 * 4)  # reach 10:00
    while sim.clock.minute_of_day < 11 * 60:
        sim.step()
    c.location_id = grocery.location_id
    c.position = sim.locations[grocery.location_id].entrance
    assert sim.is_staffed(grocery)
    from republic.economy.market import purchase

    food_before = c.food
    assert purchase(sim, c, grocery, 3) == "cannot_afford"
    assert c.food == food_before
    assert c.balance == 0
    assert check_invariants(sim) == []


def test_buying_away_from_the_shop_is_rejected() -> None:
    sim = make_sim()
    grocery = sim.first_business(BusinessKind.GROCERY)
    c = sim.state.citizens[0]
    sim.inject_action(
        Action(citizen_id=c.id, kind=ActionKind.BUY, business_id=grocery.id, quantity=2)
    )
    result = sim.step()
    rejected = [e for e in result.events if e.type == EventType.ACTION_REJECTED]
    assert any(c.id in e.actor_ids for e in rejected)


def test_business_without_funds_cannot_pay_wages() -> None:
    sim = make_sim(seed=4)
    sim.step()  # run the 06:00 planning (wholesale sales) first
    farm = sim.first_business(BusinessKind.FARM)
    grocery = sim.first_business(BusinessKind.GROCERY)
    sim.ledger.transfer(farm.id, grocery.id, farm.balance, "drain")
    assert farm.balance == 0
    unpaid_seen = False
    for _ in range(40):
        result = sim.step()
        assert farm.balance >= 0
        if any(e.type == EventType.WAGES_UNPAID for e in result.events):
            unpaid_seen = True
    assert unpaid_seen
    workers = [sim.citizens[cid] for cid in farm.member_ids]
    assert any(w.unpaid_wage_ticks > 0 for w in workers) or not workers
    assert check_invariants(sim) == []


def test_competing_buyers_cannot_buy_more_than_stock() -> None:
    sim = make_sim(seed=8)
    grocery = sim.first_business(BusinessKind.GROCERY)
    while sim.clock.minute_of_day < 11 * 60:
        sim.step()
    # Leave exactly one unit on the shelf.
    extra = grocery.inventory[FOOD] - 1
    sim.ledger.consume(grocery.id, FOOD, extra, "test")
    buyers = [c for c in sim.state.citizens if c.alive][:5]
    for c in buyers:
        sim.ledger.transfer(sim.first_business(BusinessKind.FARM).id, c.id, 500, "test")
        c.location_id = grocery.location_id
        c.position = sim.locations[grocery.location_id].entrance
        c.travel = None
    clerk = sim.citizens[grocery.member_ids[0]]
    clerk.location_id = grocery.location_id
    clerk.position = sim.locations[grocery.location_id].entrance
    for c in buyers:
        sim.inject_action(
            Action(citizen_id=c.id, kind=ActionKind.BUY, business_id=grocery.id, quantity=2)
        )
    result = sim.step()
    bought = [e for e in result.events if e.type == EventType.FOOD_PURCHASED]
    assert sum(int(e.data["quantity"] or 0) for e in bought) == 1
    assert grocery.inventory[FOOD] == 0
    failed = [e for e in result.events if e.type == EventType.PURCHASE_FAILED]
    assert any(e.data["reason"] == "out_of_stock" for e in failed)
    assert check_invariants(sim) == []


def test_competition_winner_is_not_fixed_by_order() -> None:
    """The priority permutation is redrawn each tick, so first place rotates."""
    sim = make_sim(seed=10)
    firsts = set()
    for _ in range(30):
        sim.step()
        first = min(sim.priority, key=sim.priority.__getitem__)
        firsts.add(first)
    assert len(firsts) > 5


def test_food_consumption_removes_food() -> None:
    sim = make_sim()
    c = next(c for c in sim.state.citizens if c.food > 0)
    c.activity = c.activity.IDLE
    before_food = c.food
    before_consumed = sim.ledger.totals.consumed.get(FOOD, 0)
    c.needs.hunger = 60
    for other in sim.alive:  # everyone else waits, so this is the only meal
        sim.inject_action(Action(citizen_id=other.id, kind=ActionKind.IDLE))
    sim.inject_action(Action(citizen_id=c.id, kind=ActionKind.EAT))
    sim.step()
    assert c.food == before_food - 1
    assert sim.ledger.totals.consumed.get(FOOD, 0) == before_consumed + 1
    assert c.needs.hunger < 60


def test_eating_without_food_is_rejected() -> None:
    sim = make_sim()
    c = sim.state.citizens[0]
    sim.ledger.consume(c.id, FOOD, c.food, "test")
    sim.inject_action(Action(citizen_id=c.id, kind=ActionKind.EAT))
    result = sim.step()
    assert any(e.type == EventType.ACTION_REJECTED and c.id in e.actor_ids for e in result.events)
    assert c.food == 0


def test_last_clerk_quitting_closes_shop_before_sales() -> None:
    sim = make_sim()
    shop = sim.first_business(BusinessKind.GROCERY)
    sim.run((shop.shift_start_minute - sim.clock.minute_of_day) // sim.clock.tick_minutes)
    clerk = sim.citizens[shop.member_ids[0]]
    buyer = next(c for c in sim.alive if c.employer_id is None)
    for c in sim.alive:
        c.location_id = shop.location_id if c.id in (clerk.id, buyer.id) else c.home_id
        kind = ActionKind.IDLE
        if c.id == clerk.id:
            kind = ActionKind.QUIT
        elif c.id == buyer.id:
            kind = ActionKind.BUY
        sim.inject_action(Action(citizen_id=c.id, kind=kind, business_id=shop.id, quantity=1))
    before = (buyer.balance, buyer.food)
    assert sim.is_staffed(shop)
    result = sim.step()
    assert not sim.is_staffed(shop)
    assert (buyer.balance, buyer.food) == before
    assert any(e.data.get("reason") == "store_closed" for e in result.events)


def _wage_after(
    sim: Simulation, shop: Business, *, profit_ema: float, yesterday: int, days_of_cash: int
) -> int:
    """The shop's wage after one daily wage decision, starting from 20."""
    shop.wage_per_tick = 20
    shop.profit_ema = profit_ema
    shop.yesterday = DailyStats(revenue=max(0, yesterday), wages_paid=max(0, -yesterday))
    payroll = shop.daily_payroll(sim.clock.tick_minutes, extra_employees=not shop.member_ids)
    shop.balance = days_of_cash * payroll
    market._adjust_wage(sim, shop)
    return shop.wage_per_tick


@pytest.mark.parametrize(
    ("profit_ema", "yesterday", "days_of_cash", "expected"),
    [
        (50.0, 100, 30, 21),  # profitable and rich: a raise
        (50.0, -100, 30, 21),  # one bad day does not undo a good week
        (-50.0, 100, 30, 19),  # one good day is no reason for a raise
        (-50.0, -100, 30, 19),  # savings do not hide losses
        (50.0, 100, 5, 20),  # profitable, but no cushion yet
        (50.0, 100, 1, 19),  # nearly out of cash
        (0.0, 0, 30, 20),  # nothing to go by yet
    ],
)
def test_wages_follow_recent_profit(
    profit_ema: float, yesterday: int, days_of_cash: int, expected: int
) -> None:
    sim = make_sim()
    shop = sim.first_business(BusinessKind.GROCERY)
    assert shop.member_ids
    after = _wage_after(
        sim, shop, profit_ema=profit_ema, yesterday=yesterday, days_of_cash=days_of_cash
    )
    assert after == expected


def test_a_losing_business_without_staff_keeps_its_wage_offer() -> None:
    sim = make_sim()
    shop = sim.first_business(BusinessKind.GROCERY)
    shop.member_ids = []
    after = _wage_after(sim, shop, profit_ema=-50.0, yesterday=0, days_of_cash=30)
    assert after == 20


def test_losses_never_cut_wages_below_the_minimum() -> None:
    sim = make_sim()
    sim.cfg.economy.min_wage_per_tick = 20
    shop = sim.first_business(BusinessKind.GROCERY)
    after = _wage_after(sim, shop, profit_ema=-50.0, yesterday=-100, days_of_cash=30)
    assert after == 20


def test_recent_profit_is_smoothed_over_days() -> None:
    sim = make_sim()
    sim.run(1)
    shop = sim.first_business(BusinessKind.GROCERY)
    shop.profit_ema = 100.0
    shop.today = DailyStats(revenue=500, wages_paid=300, purchases=400)
    market._roll_stats(sim, shop)
    assert shop.profit_ema == pytest.approx(0.8 * 100 + 0.2 * -200)
