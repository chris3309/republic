"""Citizen-run businesses: founding, owners, competition and bankruptcy."""

from __future__ import annotations

import pytest

from conftest import make_sim
from republic.agents.actions import Action, ActionKind
from republic.agents.citizen import Activity, Citizen, VenturePlan
from republic.agents.observe_choices import decision_observation
from republic.agents.perception import observe
from republic.agents.utility import score_candidates
from republic.cognition.triggers import describe
from republic.economy import enterprise
from republic.economy.business import Business, BusinessKind, BusinessStatus
from republic.economy.ledger import FOOD, RAW
from republic.events.models import EventType
from republic.simulation.config import BusinessesConfig, SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.world.grid import Location, LocationKind, TileType


def _money(sim: Simulation) -> int:
    return sum(c.balance for c in sim.state.citizens) + sum(b.balance for b in sim.state.businesses)


def _lot(sim: Simulation) -> Location:
    return next(loc for loc in sim.state.town.locations if loc.kind == LocationKind.LOT)


def _fund(sim: Simulation, c: Citizen, amount: int) -> None:
    """Top a citizen up from other citizens through the ledger."""
    for donor in sim.state.citizens:
        if c.balance >= amount:
            return
        if donor.id == c.id or donor.balance <= 0:
            continue
        sim.ledger.transfer(donor.id, c.id, min(donor.balance, amount - c.balance), "test")


def _place(sim: Simulation, c: Citizen, site: Location) -> None:
    c.position = site.entrance
    c.location_id = site.id
    c.travel = None
    c.intention = None
    c.activity = Activity.IDLE


def _founder(
    sim: Simulation, kind: BusinessKind = BusinessKind.GROCERY
) -> tuple[Citizen, Location]:
    c = next(c for c in sim.state.citizens if c.is_adult and c.employer_id is None)
    site = _lot(sim)
    _fund(sim, c, 4000)
    workshop = sim.first_business(BusinessKind.WORKSHOP)
    sim.ledger.produce(workshop.id, RAW, 100, "harvesting")  # plenty to build with
    _place(sim, c, site)
    c.venture = VenturePlan(day=sim.clock.day, business_kind=kind.value, site_id=site.id)
    return c, site


def _found(sim: Simulation, c: Citizen, site: Location) -> Business:
    sim.inject_action(
        Action(citizen_id=c.id, kind=ActionKind.FOUND_BUSINESS, location_id=site.id, origin="test")
    )
    sim.step()
    owned = enterprise.owned_by(sim, c)
    assert owned, [r.outcome for r in c.action_history[-3:]]
    return owned[0]


def test_town_has_empty_lots_for_businesses() -> None:
    sim = make_sim(population=20)
    lots = [loc for loc in sim.state.town.locations if loc.kind == LocationKind.LOT]
    assert lots
    grid = sim.state.town.grid
    for lot in lots:
        assert lot.business_id is None and not lot.is_building
        assert lot.address is not None
        assert all(
            grid.tile(x, y) == TileType.GRASS.value
            for y in range(lot.y, lot.y + lot.height)
            for x in range(lot.x, lot.x + lot.width)
        )
        assert sim.pathfinder.path(sim.first_location(LocationKind.SQUARE).entrance, lot.entrance)


def test_switched_off_equals_nobody_able_to_afford_it() -> None:
    off = SimulationConfig(population=20, seed=9)
    off.businesses = BusinessesConfig(enabled=False)
    rich = SimulationConfig(population=20, seed=9)
    rich.businesses = BusinessesConfig(
        capital_grocery=10**9, capital_farm=10**9, capital_workshop=10**9
    )
    a, b = Simulation.create(off), Simulation.create(rich)
    a.run(96 * 2)
    b.run(96 * 2)
    assert a.digest == b.digest


def test_founding_moves_capital_and_builds_premises() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    workshop = sim.first_business(BusinessKind.WORKSHOP)
    raw_before = workshop.inventory[RAW]
    balance_before = c.balance
    money = _money(sim)
    consumed_raw = sim.ledger.totals.consumed.get(RAW, 0)
    biz = _found(sim, c, site)
    qty = sim.cfg.businesses.construction_raw_materials
    assert biz.owner_id == c.id and biz.founder_id == c.id
    assert biz.balance >= 0 and biz.capital_invested == sim.cfg.businesses.capital_grocery
    assert c.employer_id == biz.id and biz.member_ids == [c.id]
    assert workshop.inventory[RAW] <= raw_before - qty
    assert sim.ledger.totals.consumed[RAW] - consumed_raw >= qty  # building used them up
    assert c.balance < balance_before - sim.cfg.businesses.capital_grocery
    assert _money(sim) == money
    grid = sim.state.town.grid
    assert grid.tile(*site.entrance) == TileType.ENTRANCE.value
    assert grid.tile(site.x, site.y + 1) == TileType.BUILDING.value
    assert site.kind == LocationKind.GROCERY and site.business_id == biz.id
    assert sim.business_at[site.id] is biz
    assert any(e.type == EventType.BUSINESS_FOUNDED for e in sim.log.recent)
    assert check_invariants(sim) == []


def test_founding_fails_cleanly() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    poor = next(o for o in sim.state.citizens if o.is_adult and o.id != c.id)
    if poor.balance:
        sim.ledger.transfer(poor.id, c.id, poor.balance, "test")
    _place(sim, poor, site)
    poor.venture = VenturePlan(day=0, business_kind="grocery", site_id=site.id)
    wanderer = next(o for o in sim.state.citizens if o.is_adult and o.id not in (c.id, poor.id))
    wanderer.venture = VenturePlan(day=0, business_kind="grocery", site_id=site.id)
    _fund(sim, wanderer, 4000)
    money = _money(sim)
    for who in (poor, wanderer):
        sim.inject_action(
            Action(citizen_id=who.id, kind=ActionKind.FOUND_BUSINESS, location_id=site.id)
        )
    sim.step()
    reasons = {e.data.get("reason") for e in sim.log.recent if e.type == EventType.ACTION_REJECTED}
    assert "cannot afford it" in reasons
    assert "not at the site" in reasons
    assert not enterprise.owned_by(sim, poor) and not enterprise.owned_by(sim, wanderer)
    assert _money(sim) == money
    assert site.business_id is None


def test_two_founders_racing_for_one_lot() -> None:
    sim = make_sim(population=20, seed=4)
    a, site = _founder(sim)
    b = next(o for o in sim.state.citizens if o.is_adult and o.id != a.id and o.employer_id is None)
    _fund(sim, b, 4000)
    _place(sim, b, site)
    b.venture = VenturePlan(day=0, business_kind="farm", site_id=site.id)
    for who in (a, b):
        sim.inject_action(
            Action(citizen_id=who.id, kind=ActionKind.FOUND_BUSINESS, location_id=site.id)
        )
    sim.step()
    owners = [w for w in (a, b) if enterprise.owned_by(sim, w)]
    assert len(owners) == 1
    assert a.venture is None and b.venture is None
    winner = owners[0]
    assert sim.priority[winner.id] < sim.priority[(b if winner is a else a).id]
    assert check_invariants(sim) == []


def test_minors_cannot_found() -> None:
    sim = make_sim(population=20, seed=4)
    sim.step()  # past the 06:00 rules, which would recompute the life stage
    c, site = _founder(sim)
    c.age = 10
    from republic.agents.citizen import LifeStage

    c.life_stage = LifeStage.CHILD
    sim.inject_action(Action(citizen_id=c.id, kind=ActionKind.FOUND_BUSINESS, location_id=site.id))
    sim.step()
    assert not enterprise.owned_by(sim, c)
    assert any(
        e.type == EventType.ACTION_REJECTED and e.data.get("reason") == "too young"
        for e in sim.log.recent
    )


def test_lot_cannot_be_built_without_materials() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    workshop = sim.first_business(BusinessKind.WORKSHOP)
    sim.ledger.consume(workshop.id, RAW, workshop.inventory[RAW], "test")
    sim.inject_action(Action(citizen_id=c.id, kind=ActionKind.FOUND_BUSINESS, location_id=site.id))
    sim.step()
    assert not enterprise.owned_by(sim, c)
    assert any(
        e.data.get("reason") == "no building materials for sale"
        for e in sim.log.recent
        if e.type == EventType.ACTION_REJECTED
    )


def test_wind_down_settles_everyone_through_the_ledger() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim, BusinessKind.FARM)
    biz = _found(sim, c, site)
    worker = next(o for o in sim.state.citizens if o.is_adult and o.employer_id is None)
    from republic.economy import market

    market.hire(sim, worker, biz)
    biz.arrears[worker.id] = 10**6  # far more than it has: paid pro rata
    sim.ledger.produce(biz.id, FOOD, 30, "farming")
    money = _money(sim)
    food = sum(h.inventory.get(FOOD, 0) for h in [*sim.state.citizens, *sim.state.businesses])
    worker_before = worker.balance
    owner_before = c.balance
    cash = biz.balance
    enterprise.wind_down(sim, biz, "bankruptcy")
    assert biz.status == BusinessStatus.CLOSED and not biz.is_open
    assert biz.member_ids == [] and worker.employer_id is None and c.employer_id is None
    assert biz.balance == 0 and not any(biz.inventory.values())
    # Arrears come first: the cash and the stock's sale price all go to the
    # worker, and the owner gets none of the money (only the unsold food).
    assert worker.balance - worker_before >= cash
    assert c.balance == owner_before
    assert _money(sim) == money
    assert food == sum(
        h.inventory.get(FOOD, 0) for h in [*sim.state.citizens, *sim.state.businesses]
    )
    assert site.kind == LocationKind.VACANT and site.business_id is None
    assert site.id not in sim.business_at and biz not in sim.open_businesses
    assert c.ventures_failed == 1
    assert sim.state.enterprise.closed_by_reason == {"bankruptcy": 1}
    assert sim.state.enterprise.arrears_written_off > 0
    assert check_invariants(sim) == []
    # Vacant premises can be taken over without building anything.
    assert site in enterprise.free_sites(sim)
    assert enterprise.funds_needed(sim, worker, BusinessKind.GROCERY, site) is not None


def test_insolvent_business_goes_bankrupt_after_the_configured_days() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    biz = _found(sim, c, site)
    biz.founded_tick = -10 * sim.clock.ticks_per_day  # past the grace period
    sim.ledger.transfer(biz.id, c.id, biz.balance, "test")  # empty the till
    days = sim.cfg.businesses.bankruptcy_after_days
    biz.insolvent_days = days - 1
    sim.run(sim.clock.ticks_per_day + 1)  # through the next 06:00
    assert biz.status == BusinessStatus.CLOSED
    assert biz.closure_reason == "bankruptcy"
    assert any(e.type == EventType.BUSINESS_CLOSED for e in sim.log.recent)
    assert check_invariants(sim) == []


def test_founding_businesses_do_not_fail_by_default() -> None:
    sim = make_sim(population=20, seed=4)
    grocery = sim.first_business(BusinessKind.GROCERY)
    grocery.insolvent_days = 99
    grocery.yesterday.unpaid_worker_ticks = 5
    enterprise.check_insolvency(sim)
    assert grocery.is_open


def test_heir_takes_over_or_the_business_closes() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    biz = _found(sim, c, site)
    mates = [o for o in sim.alive if o.home_id == c.home_id and o.id != c.id and o.is_adult]
    assert c.partner_id is None and not c.children_ids
    mate = max(mates, key=lambda o: (o.age, o.id))  # the oldest housemate inherits
    sim.die(c, "test")
    assert biz.is_open and biz.owner_id == mate.id
    if mate.employer_id is None or mate.employer_id == biz.id:
        assert mate.id in biz.member_ids  # an heir without a job runs it
    assert sim.state.enterprise.successions == 1
    for o in list(sim.alive):  # nobody left to inherit it
        if o.home_id == mate.home_id and o.id != mate.id:
            sim.die(o, "test")
    assert mate.partner_id is None and not mate.children_ids
    money = _money(sim)
    sim.die(mate, "test")
    assert not biz.is_open and biz.closure_reason == "owner_died"
    assert _money(sim) == money
    assert check_invariants(sim) == []


def test_owner_pricing_is_recorded_and_respects_a_price_cap() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    biz = _found(sim, c, site)
    from republic.institutions import civics
    from test_institutions import _council

    leader = next(o for o in sim.alive if o.is_adult and o.id != c.id)
    civics.enact_law(sim, _council(sim, [leader]), "price_cap", {"max_price": 20}, leader)
    assert biz.price <= 20  # applied at once to every open shop
    enterprise.owner_price(sim, biz)
    assert biz.pricing is not None and biz.pricing.choice in biz.pricing.options
    assert biz.price <= 20
    corner = sim.first_business(BusinessKind.GROCERY)
    from republic.economy import market

    market.adjust_price(sim, corner)
    assert corner.price <= 20


def test_shoppers_prefer_the_cheaper_shop_they_know() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    biz = _found(sim, c, site)
    shopper = next(o for o in sim.alive if o.is_adult and o.id != c.id)
    corner = sim.first_business(BusinessKind.GROCERY)
    from republic.memory.models import KnowledgeSource
    from republic.memory.store import believe

    believe(shopper, f"price:food:{biz.id}", corner.price // 2, KnowledgeSource.OBSERVATION, 0)
    shopper.needs.hunger = 70
    shopper.inventory[FOOD] = 0
    while sim.clock.minute_of_day < 10 * 60:
        sim.step()
    options = [
        s
        for s in score_candidates(decision_observation(sim, shopper))
        if s.kind.value == "buy_food"
    ]
    by_shop = {s.business_id: s for s in options}
    assert set(by_shop) >= {corner.id, biz.id}
    assert by_shop[corner.id].factors["price"] < by_shop[biz.id].factors["price"] == 0.0


def test_a_replacement_business_is_unknown_until_the_next_visit() -> None:
    sim = make_sim(population=20, seed=4)
    owner, site = _founder(sim)
    old_shop = _found(sim, owner, site)
    shopper = next(c for c in sim.alive if c.is_adult and c.id != owner.id)
    _place(sim, shopper, site)
    observe(sim, shopper)
    _place(sim, shopper, sim.locations[shopper.home_id])
    enterprise.wind_down(sim, old_shop, "bankruptcy")
    _fund(sim, owner, 4000)
    _place(sim, owner, site)
    owner.venture = VenturePlan(day=sim.clock.day, business_kind="grocery", site_id=site.id)
    replacement = enterprise.found(sim, owner, site.id)
    assert replacement and replacement.name != old_shop.name

    view = decision_observation(sim, shopper)
    assert replacement.id not in [shop.id for shop in view.shops]
    choice = next(s for s in score_candidates(view) if s.business_id == old_shop.id)
    assert describe(choice, view) == f"Buy food at {old_shop.name}"
    _place(sim, shopper, site)
    observe(sim, shopper)
    known = [shop.id for shop in decision_observation(sim, shopper).shops]
    assert old_shop.id not in known and replacement.id in known


def test_daily_venture_decision_is_recorded_for_eligible_adults() -> None:
    sim = make_sim(population=30, seed=4)
    rich = next(c for c in sim.state.citizens if c.is_adult)
    _fund(sim, rich, 20_000)
    workshop = sim.first_business(BusinessKind.WORKSHOP)
    sim.ledger.produce(workshop.id, RAW, 200, "harvesting")  # materials to build with
    sim.run(sim.clock.ticks_per_day + 1)
    d = rich.venture_decision
    assert d is not None and 0.0 <= d.probability <= 1.0
    assert {"baseline", "ambition", "opportunity", "savings"} <= set(d.factors)
    assert d.funds_needed <= 20_000 + rich.balance


@pytest.mark.parametrize("seed", [3, 7])
def test_long_run_with_businesses_keeps_its_invariants(seed: int) -> None:
    config = SimulationConfig(population=30, seed=seed, invariant_check_interval=48)
    sim = Simulation.create(config)
    sim.run(96 * 20)
    assert sim.invariant_violations == []
    assert sim.state.enterprise.founded >= 1


def test_snapshot_with_a_founded_business_continues_identically() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    _found(sim, c, site)
    sim.run(40)
    text = sim.snapshot_json()
    restored = Simulation.from_snapshot_json(text)
    sim.run(200)
    restored.run(200)
    assert sim.digest == restored.digest
    assert restored.state.town.grid.rows == sim.state.town.grid.rows


def test_views_show_owners_and_the_map_change() -> None:
    from republic.api.views import business_views, citizen_detail

    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    seen: list[bool] = []
    sim.add_listener(lambda r: seen.append(r.map_changed))
    biz = _found(sim, c, site)
    assert seen == [True]
    sim.step()
    assert seen == [True, False]
    view = next(v for v in business_views(sim) if v.id == biz.id)
    assert view.owner_name == c.name and view.status == "open" and view.founded_day == 0
    detail = citizen_detail(sim, c)
    assert [b.id for b in detail.owns] == [biz.id] and detail.occupation.startswith("Owner")
    enterprise.wind_down(sim, biz, "bankruptcy")
    view = next(v for v in business_views(sim) if v.id == biz.id)
    assert view.status == "closed" and view.closure_reason == "bankruptcy"
    assert citizen_detail(sim, c).venture is not None


def test_dormant_business_is_wound_down_and_its_stock_sold() -> None:
    sim = make_sim(population=20, seed=4)
    c, site = _founder(sim)
    biz = _found(sim, c, site)
    biz.founded_tick = -10 * sim.clock.ticks_per_day
    sim.ledger.produce(biz.id, FOOD, 12, "farming")  # stock left on the shelves
    sim.ledger.transfer(biz.id, c.id, biz.balance, "test")  # no cash to hire with
    # The owner takes a job elsewhere; nobody works in the shop.
    biz.member_ids.remove(c.id)
    c.employer_id = None
    corner = sim.first_business(BusinessKind.GROCERY)
    corner_food = corner.inventory.get(FOOD, 0)
    sim.run(sim.clock.ticks_per_day * (sim.cfg.businesses.bankruptcy_after_days + 1))
    assert not biz.is_open
    assert corner.inventory.get(FOOD, 0) != corner_food or c.food > 0
    assert check_invariants(sim) == []
