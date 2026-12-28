"""Home ownership, rent, sales, evictions and sleeping rough."""

from __future__ import annotations

import pytest

from conftest import make_sim
from republic.agents.citizen import Activity, Citizen
from republic.agents.needs import update_needs
from republic.demographics import partnership
from republic.events.models import EventType
from republic.housing import market, rent
from republic.housing.models import Property, Tenure
from republic.housing.registry import (
    adult_residents,
    free_room,
    is_vacant,
    owned_by,
    owner_lives_in,
    residents,
    shelter_id,
    tenure,
)
from republic.housing.rules import set_evictions, set_rent_cap
from republic.memory.models import KnowledgeSource
from republic.memory.store import believe
from republic.simulation.config import HousingConfig, SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.world.grid import LocationKind


def rented(sim: Simulation) -> Property:
    return next(p for p in sim.state.housing.properties if p.lease is not None)


def empty(sim: Simulation) -> Property:
    return next(p for p in sim.state.housing.properties if is_vacant(sim, p))


def to_next_rent_day(sim: Simulation, prop: Property) -> None:
    """Run until the start of the day on which the lease's rent is due."""
    assert prop.lease is not None
    sim.run(prop.lease.next_due_tick - sim.clock.tick + 1)


def rent_day_now(sim: Simulation, prop: Property) -> None:
    """Make the lease's rent due now and run the rent rules (no wages earned first)."""
    assert prop.lease is not None
    prop.lease.next_due_tick = sim.clock.tick
    rent.collect_rent(sim)


def tx_reasons(sim: Simulation) -> list[str]:
    return [t.reason for t in sim.ledger.recent]


def outsider(sim: Simulation, prop: Property) -> Citizen:
    """An adult who neither owns nor lives in `prop` and has no partner."""
    return next(
        c
        for c in sim.alive
        if c.is_adult
        and c.home_id != prop.house_id
        and c.id != prop.owner_id
        and c.partner_id is None
        and tenure(sim, c) != Tenure.OWNER
    )


# -- founding -------------------------------------------------------------------


def test_every_house_has_an_owner_and_some_stand_empty() -> None:
    sim = make_sim()
    houses = sim.state.town.by_kind(LocationKind.HOUSE)
    props = sim.state.housing.properties
    assert len(props) == len(houses)
    assert all(p.owner_id in sim.citizens for p in props)
    assert any(is_vacant(sim, p) for p in props)
    for p in props:
        assert (p.lease is not None) == (
            bool(adult_residents(sim, p.house_id)) and not owner_lives_in(sim, p)
        )
        assert p.history[0].reason == "founding"
    assert check_invariants(sim) == []


def test_housing_off_has_no_market() -> None:
    cfg = SimulationConfig(population=20, seed=42, housing=HousingConfig(enabled=False))
    sim = Simulation.create(cfg)
    sim.run(2 * sim.clock.ticks_per_day)
    assert sim.state.housing.properties == []
    assert "rent" not in tx_reasons(sim)
    assert "homeowners" not in sim.metrics
    houses = sim.state.town.by_kind(LocationKind.HOUSE)
    assert all(residents(sim, h.id) for h in houses)  # no empty houses were built


# -- rent -----------------------------------------------------------------------


def test_rent_is_paid_to_the_landlord_through_the_ledger() -> None:
    sim = make_sim()
    prop = rented(sim)
    assert prop.lease is not None
    for t in adult_residents(sim, prop.house_id):  # tenants who can certainly pay
        sim.ledger.transfer(sim.state.businesses[0].id, t.id, 1000, "test")
    landlord = sim.citizens[prop.owner_id]
    before = landlord.balance
    due = prop.lease.rent_per_day * sim.cfg.housing.rent_period_days
    to_next_rent_day(sim, prop)
    assert prop.lease.paid_total >= due
    assert prop.lease.missed_payments == 0
    rent_tx = [t for t in sim.ledger.recent if t.reason == "rent" and t.ref == prop.house_id]
    assert sum(t.amount for t in rent_tx) == prop.lease.paid_total
    assert all(t.to_id == landlord.id for t in rent_tx)
    del before
    assert check_invariants(sim) == []


def test_short_rent_becomes_arrears_and_tenants_keep_food_money() -> None:
    sim = make_sim()
    prop = rented(sim)
    tenants = adult_residents(sim, prop.house_id)
    landlord = sim.citizens[prop.owner_id]
    for t in tenants:  # broke tenants: their money goes to the landlord (conserved)
        if t.balance:
            sim.ledger.transfer(t.id, landlord.id, t.balance, "test")
    rent_day_now(sim, prop)
    assert prop.lease is not None
    assert prop.lease.missed_payments == 1
    assert prop.lease.arrears > 0
    assert EventType.RENT_MISSED in [e.type for e in sim.log.recent]


def test_eviction_after_missed_payments_leaves_the_house_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sim = make_sim()
    prop = rented(sim)
    tenants = residents(sim, prop.house_id)
    assert prop.lease is not None
    prop.lease.missed_payments = sim.cfg.housing.missed_payments_before_eviction - 1
    landlord = sim.citizens[prop.owner_id]
    for t in adult_residents(sim, prop.house_id):
        if t.balance:
            sim.ledger.transfer(t.id, landlord.id, t.balance, "test")
    monkeypatch.setattr(rent, "eviction_probability", lambda *_: 1.0)
    monkeypatch.setattr("republic.housing.registry._willing_family_host", lambda *_: None)
    rent_day_now(sim, prop)
    assert sim.state.housing.stats.evictions == 1
    assert prop.lease is None
    assert is_vacant(sim, prop) or all(c.home_id != prop.house_id for c in tenants)
    park = shelter_id(sim)
    assert all(
        t.home_id in (park, *[p.house_id for p in sim.state.housing.properties]) for t in tenants
    )
    assert any(t.home_id == park for t in tenants)
    assert EventType.EVICTED in [e.type for e in sim.log.recent]
    assert check_invariants(sim) == []


def test_no_evictions_when_the_rules_forbid_them(monkeypatch: pytest.MonkeyPatch) -> None:
    sim = make_sim()
    set_evictions(sim, False)
    prop = rented(sim)
    assert prop.lease is not None
    prop.lease.missed_payments = 5
    for t in adult_residents(sim, prop.house_id):
        if t.balance:
            sim.ledger.transfer(t.id, prop.owner_id, t.balance, "test")
    monkeypatch.setattr(rent, "eviction_probability", lambda *_: 1.0)
    rent_day_now(sim, prop)
    assert sim.state.housing.stats.evictions == 0
    assert prop.lease is not None and prop.lease.missed_payments == 6


def test_rent_cap_lowers_asking_and_agreed_rents() -> None:
    sim = make_sim()
    prop = rented(sim)
    assert prop.lease is not None
    set_rent_cap(sim, 10)
    assert all(p.rent_per_day <= 10 for p in sim.state.housing.properties)
    to_next_rent_day(sim, prop)
    assert prop.lease is not None and prop.lease.rent_per_day == 10
    assert check_invariants(sim) == []


def test_sleeping_rough_is_worse_for_energy_and_health() -> None:
    sim = make_sim()
    a, b = sim.alive[0].model_copy(deep=True), sim.alive[0].model_copy(deep=True)
    for c in (a, b):
        c.activity = Activity.SLEEPING
        c.needs.energy, c.needs.health, c.needs.hunger = 50.0, 80.0, 10.0
    update_needs(a, sim.cfg)
    update_needs(b, sim.cfg, sleeping_rough=True)
    assert b.needs.energy < a.needs.energy
    assert b.needs.health < a.needs.health


# -- moving, renting and buying ------------------------------------------------------


def test_a_seeker_rents_an_empty_house_they_know_about(monkeypatch: pytest.MonkeyPatch) -> None:
    sim = make_sim()
    house = empty(sim)
    seeker = outsider(sim, house)
    sim.ledger.transfer(sim.state.businesses[0].id, seeker.id, 3000, "test")
    believe(seeker, f"rent:{house.house_id}", house.rent_per_day, KnowledgeSource.NOTICE_BOARD, 0)
    landlord_before = sim.citizens[house.owner_id].balance
    monkeypatch.setattr(
        market,
        "move_factors",
        lambda s, c, u: {"forced": 10.0} if c.id == seeker.id else None,
    )
    monkeypatch.setattr(market, "_consider_investing", lambda *_: None)
    market.daily_housing_decisions(sim)
    assert seeker.home_id == house.house_id
    assert house.lease is not None and house.lease.origin == "market"
    first = house.lease.rent_per_day * sim.cfg.housing.rent_period_days
    assert sim.citizens[house.owner_id].balance == landlord_before + first
    assert seeker.housing_plan is not None and seeker.housing_plan.outcome == "rented"
    assert check_invariants(sim) == []


def test_without_knowing_of_a_listing_nobody_moves(monkeypatch: pytest.MonkeyPatch) -> None:
    sim = make_sim()
    house = empty(sim)
    seeker = outsider(sim, house)
    home = seeker.home_id
    for key in [k for k in seeker.beliefs if k.startswith(("rent:", "sale:"))]:
        del seeker.beliefs[key]
    monkeypatch.setattr(
        market, "move_factors", lambda s, c, u: {"forced": 10.0} if c.id == seeker.id else None
    )
    market.daily_housing_decisions(sim)
    assert seeker.home_id == home
    assert seeker.housing_plan is not None and seeker.housing_plan.outcome == "found nothing"
    assert sim.state.housing.stats.unmet_seekers == 1


def test_a_stale_listing_is_corrected_when_the_seeker_tries_it() -> None:
    sim = make_sim()
    prop = rented(sim)  # not empty: someone already lives there
    seeker = outsider(sim, prop)
    believe(seeker, f"rent:{prop.house_id}", 5, KnowledgeSource.HEARSAY, 0)
    unit = [seeker]
    assert not market._rent(sim, seeker, unit, prop)
    assert seeker.beliefs[f"rent:{prop.house_id}"].value == 0


def test_buying_an_empty_house_moves_the_buyer_in() -> None:
    sim = make_sim()
    house = empty(sim)
    market.list_for_sale(sim, house, "test")
    buyer = outsider(sim, house)
    seller_id = house.owner_id
    sim.ledger.transfer(sim.state.businesses[0].id, buyer.id, 4000, "test")
    seller_before = sim.citizens[seller_id].balance
    price = house.asking_price
    assert market._buy_home(sim, buyer, [buyer], house)
    assert house.owner_id == buyer.id and buyer.home_id == house.house_id
    assert tenure(sim, buyer) == Tenure.OWNER
    assert house.lease is None and not house.for_sale
    assert house.history[-1].reason == "sale" and house.history[-1].price == price
    assert sim.citizens[seller_id].balance == seller_before + price
    assert any(t.reason == "house_purchase" for t in sim.ledger.recent)
    assert check_invariants(sim) == []


def test_a_buyer_who_cannot_afford_it_buys_nothing() -> None:
    sim = make_sim()
    house = empty(sim)
    market.list_for_sale(sim, house, "test")
    buyer = outsider(sim, house)
    if buyer.balance:
        sim.ledger.transfer(buyer.id, house.owner_id, buyer.balance, "test")
    owner = house.owner_id
    assert not market.purchase(sim, [buyer], house, house.asking_price)
    assert house.owner_id == owner


def test_an_investor_buys_a_let_house_and_the_tenants_stay() -> None:
    sim = make_sim()
    prop = rented(sim)
    tenants = adult_residents(sim, prop.house_id)
    investor = outsider(sim, prop)
    sim.ledger.transfer(sim.state.businesses[0].id, investor.id, 6000, "test")
    market.list_for_sale(sim, prop, "test")
    assert market.purchase(sim, [investor], prop, prop.asking_price)
    assert prop.owner_id == investor.id
    assert all(t.home_id == prop.house_id for t in tenants)
    assert prop.lease is not None
    assert check_invariants(sim) == []


def test_an_owner_who_sells_their_home_stays_as_a_tenant() -> None:
    sim = make_sim()
    prop = next(p for p in sim.state.housing.properties if owner_lives_in(sim, p))
    seller = sim.citizens[prop.owner_id]
    buyer = outsider(sim, prop)
    sim.ledger.transfer(sim.state.businesses[0].id, buyer.id, 6000, "test")
    market.list_for_sale(sim, prop, "test")
    assert market.purchase(sim, [buyer], prop, prop.asking_price)
    assert seller.home_id == prop.house_id
    assert tenure(sim, seller) == Tenure.TENANT
    assert prop.lease is not None and prop.lease.origin == "sale"


def test_former_partners_sharing_a_house_want_to_move() -> None:
    sim = make_sim()
    for c in sim.alive:
        if c.is_adult and tenure(sim, c) != Tenure.OWNER:
            mates = [o for o in adult_residents(sim, c.home_id) if o.id != c.id]
            if mates and c.partner_id is None:
                break
    else:
        pytest.skip("no shared house in this town")
    c.relationship(mates[0].id).former_partner = True
    factors = market.move_factors(sim, c, [c])
    assert factors is not None and factors["former_partner"] > 0


def test_partners_move_into_the_house_one_of_them_owns() -> None:
    sim = make_sim()
    owners = [
        c
        for c in sim.alive
        if c.is_adult
        and tenure(sim, c) == Tenure.OWNER
        and c.partner_id is None
        and free_room(sim, c.home_id) >= 1
    ]
    if not owners:
        pytest.skip("no owner with room in this town")
    owner = owners[0]
    other = next(
        c
        for c in sim.alive
        if c.is_adult
        and c.home_id != owner.home_id
        and c.partner_id is None
        and not partnership.are_kin(owner, c)
        and sim.properties[c.home_id].owner_id not in (owner.id, c.id)
    )
    old_home = other.home_id
    for me, them in ((owner, other), (other, owner)):
        rel = me.relationship(them.id)
        rel.familiarity, rel.affinity, rel.trust, rel.attachment = 0.8, 0.8, 0.8, 0.8
    partnership.form_partnership(sim, owner, other)
    assert other.home_id == owner.home_id
    assert tenure(sim, other) == Tenure.HOUSEHOLD
    old = sim.properties[old_home]
    assert (old.lease is not None) == (
        bool(adult_residents(sim, old_home)) and not owner_lives_in(sim, old)
    )
    assert check_invariants(sim) == []


# -- death and estates -------------------------------------------------------------


def test_a_house_passes_to_the_heir() -> None:
    sim = make_sim()
    prop = next(p for p in sim.state.housing.properties if owner_lives_in(sim, p))
    owner = sim.citizens[prop.owner_id]
    heir = next(c for c in sim.alive if c.is_adult and c.id != owner.id)
    owner.partner_id, heir.partner_id = heir.id, owner.id  # make them partners
    owner.relationship(heir.id).is_partner = True
    heir.relationship(owner.id).is_partner = True
    sim.die(owner, "test")
    assert prop.owner_id == heir.id
    assert prop.history[-1].reason == "inheritance"
    assert check_invariants(sim) == []


def test_with_no_heirs_the_tenants_keep_the_house() -> None:
    cfg = SimulationConfig(population=20, seed=42)
    cfg.demographics.inheritance = False
    sim = Simulation.create(cfg)
    prop = rented(sim)
    tenants = adult_residents(sim, prop.house_id)
    sim.die(sim.citizens[prop.owner_id], "test")
    assert prop.owner_id == tenants[0].id
    assert prop.history[-1].reason == "possession"
    assert prop.lease is None
    assert check_invariants(sim) == []


def test_an_empty_house_with_no_heirs_is_sold_or_claimed() -> None:
    cfg = SimulationConfig(population=20, seed=42)
    cfg.demographics.inheritance = False
    sim = Simulation.create(cfg)
    house = empty(sim)
    owner = sim.citizens[house.owner_id]
    sim.die(owner, "test")
    assert house.owner_id == owner.id  # the estate keeps an empty house
    market.landlord_rules(sim)
    market.post_listings(sim)
    assert house.for_sale
    assert any(n.kind == "free" and n.business_id == house.house_id for n in sim.state.notices)
    claimant = outsider(sim, house)
    believe(claimant, f"free:{house.house_id}", 1, KnowledgeSource.NOTICE_BOARD, sim.clock.tick)
    assert market._claim(sim, claimant, [claimant], house)
    assert house.owner_id == claimant.id and claimant.home_id == house.house_id
    assert house.history[-1].reason == "claimed"
    assert check_invariants(sim) == []


def test_a_landlord_tired_of_waiting_waives_the_first_rent() -> None:
    sim = make_sim()
    house = empty(sim)
    seeker = outsider(sim, house)
    if seeker.balance:
        sim.ledger.transfer(seeker.id, house.owner_id, seeker.balance, "test")
    house.vacant_since_tick = sim.clock.tick
    assert not market._rent(sim, seeker, [seeker], house)  # fresh listing: pay upfront
    house.vacant_since_tick = sim.clock.tick - 8 * sim.clock.ticks_per_day
    assert market._rent(sim, seeker, [seeker], house)
    assert house.lease is not None and house.lease.paid_total == 0
    assert check_invariants(sim) == []


# -- information ------------------------------------------------------------------


def test_listings_go_on_the_notice_board_and_into_gossip() -> None:
    sim = make_sim()
    sim.run(sim.clock.ticks_per_day + 1)
    kinds = {n.kind for n in sim.state.notices}
    assert "rent" in kinds
    from republic.agents.perception import read_notice_board

    reader = sim.alive[0]
    read_notice_board(sim, reader)
    keys = [k for k in reader.beliefs if k.startswith("rent:")]
    assert keys
    text = sim.describe_belief(keys[0], reader.beliefs[keys[0]].value)
    assert "to let" in text or "no longer available" in text


# -- whole runs -----------------------------------------------------------------------


def test_housing_runs_are_deterministic_and_keep_the_invariants() -> None:
    def run() -> Simulation:
        cfg = SimulationConfig(
            population=16,
            seed=11,
            invariant_check_interval=24,
            housing=HousingConfig(initial_rent_per_day=120, initial_house_price=900),
        )
        sim = Simulation.create(cfg)
        sim.run(12 * sim.clock.ticks_per_day)
        return sim

    a, b = run(), run()
    assert a.digest == b.digest
    assert a.invariant_violations == []
    assert a.state.housing.stats.rent_paid > 0
    assert a.metrics["houses"] == len(a.state.housing.properties)


def test_snapshot_with_housing_restores_exactly() -> None:
    sim = make_sim(population=16, seed=5)
    sim.run(3 * sim.clock.ticks_per_day)
    snap = sim.snapshot_json()
    sim.run(4 * sim.clock.ticks_per_day)
    restored = Simulation.from_snapshot_json(snap)
    restored.run(4 * sim.clock.ticks_per_day)
    assert restored.digest == sim.digest
    assert owned_by(restored, restored.state.housing.properties[0].owner_id)
