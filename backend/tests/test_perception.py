"""Knowledge changes through observation. Unseen world changes must not affect a choice."""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest
from pydantic import ValidationError

from republic.agents.citizen import Activity, Citizen, IntentionKind
from republic.agents.knowledge import town_grocery
from republic.agents.observe_choices import decision_observation, routine_observation
from republic.agents.perception import citizen_context, observe
from republic.agents.utility import score_candidates
from republic.cognition.triggers import build_request, check_trigger
from republic.economy import enterprise, market
from republic.economy.business import BusinessKind
from republic.economy.ledger import FOOD, RAW
from republic.institutions import civics, rules
from republic.institutions.models import CivicView, InstitutionKind, Procedure
from republic.memory.models import KnowledgeSource
from republic.memory.store import believe
from republic.simulation.engine import Simulation


def place(sim: Simulation, c: Citizen, location_id: str) -> None:
    c.location_id = location_id
    c.position = sim.locations[location_id].entrance
    c.activity = Activity.IDLE
    sim._build_indexes()


@pytest.fixture
def adult(sim: Simulation) -> Citizen:
    sim.clock.tick = sim.clock.ticks_for_minutes(4 * 60)  # 10:00
    c = next(c for c in sim.alive if c.is_adult and c.employer_id is None)
    place(sim, c, c.home_id)
    c.beliefs.clear()
    return c


def test_hidden_market_changes_leave_scores_and_model_request_unchanged(
    sim: Simulation, adult: Citizen
) -> None:
    c = adult
    shop = town_grocery(sim)
    believe(c, f"opening:{shop.id}", 1, KnowledgeSource.HEARSAY, sim.clock.tick)
    if c.food:
        sim.ledger.consume(c.id, FOOD, c.food, "meal")
    price = sim.cfg.economy.initial_retail_food_price
    sim.ledger.transfer(c.id, shop.id, c.balance - (price - 1), "test")
    c.needs.hunger = 65

    def request() -> str:
        view = decision_observation(sim, c)
        assert view.food_price == price
        assert view.vacancies[0].wage == sim.cfg.economy.initial_wage_per_tick
        assert check_trigger(view) == "destitute"
        prompt, _ = build_request(
            view, citizen_context(sim, c, ["destitute"]), "destitute", score_candidates(view)
        )
        return prompt.model_dump_json()

    before = decision_observation(sim, c)
    outlook = rules.outlook(sim, c)
    prompt = request()
    shop.price = 1
    shop.wage_per_tick = 1
    shop.max_employees += 5
    shop.open_positions = 5
    place(sim, sim.citizens[shop.member_ids[0]], shop.location_id)
    assert decision_observation(sim, c) == before
    assert score_candidates(decision_observation(sim, c)) == score_candidates(before)
    assert rules.outlook(sim, c) == outlook
    assert request() == prompt

    place(sim, c, shop.location_id)
    observe(sim, c)
    learned = decision_observation(sim, c)
    assert learned.food_price == 1
    assert learned.vacancies[0].wage == 1
    assert check_trigger(learned) is None
    # An observation is a belief, never a live subscription to the shelf price.
    shop.price = price * 2
    assert decision_observation(sim, c) == learned
    assert any(
        s.kind == IntentionKind.BUY_FOOD and s.factors["affordability"] > 0
        for s in score_candidates(learned)
    )
    balance = c.balance
    assert market.purchase(sim, c, shop, 1) == "cannot_afford"
    assert c.balance == balance and c.food == 0
    assert decision_observation(sim, c).food_price == shop.price


def test_views_are_detached_and_read_only(sim: Simulation, adult: Citizen) -> None:
    view = decision_observation(sim, adult)
    routine = routine_observation(sim, adult)
    scores = score_candidates(view)
    sim.clock.tick += 1
    adult.needs.hunger += 1
    adult.last_trigger_day["destitute"] = 2
    adult.personality.empathy = 1.0 - adult.personality.empathy
    assert view.clock.tick == routine.clock.tick == sim.clock.tick - 1
    assert view.needs.hunger == routine.hunger != adult.needs.hunger
    assert view.personality.empathy != adult.personality.empathy
    assert not view.last_trigger_day
    assert score_candidates(view) == scores
    with pytest.raises(FrozenInstanceError):
        view.balance = 0
    with pytest.raises(ValidationError):
        view.needs.energy = 0
    with pytest.raises(TypeError):
        view.travel[view.park_id] = 0


def test_only_local_crowds_affect_socialising(sim: Simulation, adult: Citizen) -> None:
    park = sim.first_location_id("park")
    other = next(o for o in sim.alive if o.id != adult.id and o.home_id != adult.home_id)

    def crowd() -> float:
        return next(
            s.factors["crowd"]
            for s in score_candidates(decision_observation(sim, adult))
            if s.kind == IntentionKind.SOCIALIZE and s.location_id == park
        )

    place(sim, other, park)
    assert crowd() == 0
    place(sim, adult, park)
    assert crowd() == 0.04
    place(sim, other, other.home_id)
    assert crowd() == 0


def test_unreachable_known_place_is_not_an_option(
    sim: Simulation, adult: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    shop = town_grocery(sim)
    assert any(s.business_id == shop.id for s in score_candidates(decision_observation(sim, adult)))
    monkeypatch.setattr(sim, "travel_ticks", lambda c, loc: None)
    view = decision_observation(sim, adult)
    assert shop.location_id not in view.travel
    assert not any(s.business_id == shop.id for s in score_candidates(view))


def test_petitions_and_councils_need_news_or_a_visit(sim: Simulation, adult: Citizen) -> None:
    c = adult
    c.civic = CivicView(day=0, supports=True, probability=0.9)
    square = sim.first_location_id("square")
    founders = [o for o in sim.alive if o.is_adult and o.id != c.id][:3]
    for founder in founders:
        place(sim, founder, square)

    def choices() -> list[str | None]:
        return [
            s.institution_id
            for s in score_candidates(decision_observation(sim, c))
            if s.kind in (IntentionKind.JOIN_INSTITUTION, IntentionKind.FOUND_INSTITUTION)
        ]

    assert choices() == ["council"]
    civics._start_drive(sim, founders[0])
    drive = sim.state.drives[0]
    assert choices() == ["council"]
    place(sim, c, square)
    observe(sim, c)
    assert choices() == [drive.id]
    place(sim, c, c.home_id)
    sim.state.drives.clear()
    inst = civics.found(
        sim, InstitutionKind.COUNCIL, square, [o.id for o in founders], Procedure.MAJORITY
    )
    assert choices() == [drive.id]
    place(sim, c, square)
    observe(sim, c)
    assert choices() == [inst.id]


def test_a_farm_worker_learns_about_shortages_only_at_the_farm(sim: Simulation) -> None:
    farm = sim.first_business(BusinessKind.FARM)
    worker = sim.citizens[farm.member_ids[0]]
    place(sim, worker, worker.home_id)
    normal = enterprise.opportunity(sim, worker, BusinessKind.WORKSHOP)
    if farm.inventory.get(RAW, 0):
        sim.ledger.consume(farm.id, RAW, farm.inventory[RAW], "farm_input")
    assert enterprise.opportunity(sim, worker, BusinessKind.WORKSHOP) == normal
    place(sim, worker, farm.location_id)
    observe(sim, worker)
    assert enterprise.opportunity(sim, worker, BusinessKind.WORKSHOP) > normal
    sim.ledger.produce(farm.id, RAW, 1, "harvesting")
    assert enterprise.opportunity(sim, worker, BusinessKind.WORKSHOP) > normal
    observe(sim, worker)
    assert enterprise.opportunity(sim, worker, BusinessKind.WORKSHOP) == normal


def test_council_spending_is_judged_from_the_last_meeting(sim: Simulation, adult: Citizen) -> None:
    square = sim.first_location_id("square")
    place(sim, adult, square)
    council = civics.found(sim, InstitutionKind.COUNCIL, square, [adult.id], Procedure.MAJORITY)
    assert rules.outlook(sim, adult, council).treasury is None
    civics._learn_council(sim, council, adult)
    place(sim, adult, adult.home_id)
    before = rules.outlook(sim, adult, council)
    assert before.treasury == 0
    proposal = civics.Option("law", "poor_relief", {"amount": 20, "threshold": 200}, None)
    donor = next(o for o in sim.alive if o.id != adult.id and o.balance >= 100)
    sim.ledger.transfer(donor.id, council.id, 100, "donation")
    unseen = rules.outlook(sim, adult, council)
    assert unseen == before
    assert civics.support(unseen, proposal) == civics.support(before, proposal)
    place(sim, adult, square)
    civics._learn_council(sim, council, adult)
    updated = rules.outlook(sim, adult, council)
    assert updated.treasury == 100
    assert civics.support(updated, proposal)[0] > civics.support(before, proposal)[0]
