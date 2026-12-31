"""Aging, partnerships, births and household care."""

from __future__ import annotations

import pytest

from conftest import make_sim
from republic.agents.actions import Action, ActionKind
from republic.agents.citizen import Citizen, LifeStage, Sex
from republic.agents.observe_choices import decision_observation
from republic.agents.utility import score_candidates
from republic.demographics import births, partnership
from republic.demographics.care import feed_children, pass_on_estate
from republic.demographics.lifecycle import daily_aging, stage_for_age
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.simulation.config import DemographicsConfig, SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.simulation.state import Pregnancy


def adults_in_window(sim: Simulation) -> list[Citizen]:
    cfg = sim.cfg.demographics
    out = [c for c in sim.alive if cfg.fertile_age_min <= c.age <= cfg.fertile_age_max]
    assert len(out) >= 2, "test town needs two fertile adults"
    return out


def woman_and_man(sim: Simulation, apart: bool = False) -> tuple[Citizen, Citizen]:
    """A fertile woman and a man (not kin), living apart if `apart`."""
    pool = adults_in_window(sim)
    a = next(c for c in pool if c.sex is Sex.FEMALE)
    b = next(
        c
        for c in pool
        if c.sex is Sex.MALE
        and not partnership.are_kin(a, c)
        and (not apart or c.home_id != a.home_id)
    )
    return a, b


def make_couple(sim: Simulation) -> tuple[Citizen, Citizen]:
    """A fertile woman and man (not kin) who feel strongly about each other, partnered."""
    a, b = woman_and_man(sim)
    for me, other in ((a, b), (b, a)):
        rel = me.relationship(other.id)
        rel.familiarity, rel.affinity, rel.trust, rel.attachment = 0.8, 0.8, 0.8, 0.8
    partnership.form_partnership(sim, a, b)
    return a, b


def birth_child(sim: Simulation, a: Citizen, b: Citizen) -> Citizen:
    preg = Pregnancy(
        id="test-preg",
        parent_ids=[a.id, b.id],
        home_id=a.home_id,
        conceived_tick=sim.clock.tick,
        due_tick=sim.clock.tick + 1,
    )
    return births.give_birth(sim, preg, [a, b])


def event_types(sim: Simulation) -> list[EventType]:
    return [e.type for e in sim.log.recent]


# -- life course --------------------------------------------------------------


def test_founders_get_birth_ticks_matching_their_age() -> None:
    sim = make_sim()
    tpy = sim.cfg.ticks_per_year
    for c in sim.state.citizens:
        assert c.birth_tick is not None and c.birth_tick < 0
        assert (0 - c.birth_tick) // tpy == c.age
        assert c.life_stage == LifeStage.ADULT


def test_life_stages_follow_age() -> None:
    cfg = make_sim(population=4).cfg.demographics
    assert stage_for_age(0, cfg) == LifeStage.INFANT
    assert stage_for_age(cfg.child_age, cfg) == LifeStage.CHILD
    assert stage_for_age(cfg.adolescent_age, cfg) == LifeStage.ADOLESCENT
    assert stage_for_age(cfg.adult_age - 1, cfg) == LifeStage.ADOLESCENT
    assert stage_for_age(cfg.adult_age, cfg) == LifeStage.ADULT


def test_child_grows_up_and_comes_of_age() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    child = birth_child(sim, a, b)
    stages = []
    tpy = sim.cfg.ticks_per_year
    for years in range(sim.cfg.demographics.adult_age + 1):
        sim.clock.tick = child.birth_tick + years * tpy  # type: ignore[operator]
        daily_aging(sim)
        stages.append(child.life_stage)
    assert stages[0] == LifeStage.INFANT
    assert LifeStage.CHILD in stages and LifeStage.ADOLESCENT in stages
    assert stages[-1] == LifeStage.ADULT
    assert child.age == sim.cfg.demographics.adult_age
    assert EventType.CAME_OF_AGE in event_types(sim)
    assert 0 < child.skills["farming"] <= sim.cfg.demographics.child_skill_cap


def test_old_age_deaths_pass_the_estate_to_the_partner() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    money_before = a.balance + b.balance
    food_before = a.food + b.food
    sim.die(a, "old age")
    assert not a.alive
    assert a.balance == 0 and a.food == 0
    assert b.balance == money_before and b.food == food_before
    assert b.partner_id is None
    assert EventType.INHERITED in event_types(sim)
    assert check_invariants(sim) == []


def test_high_mortality_kills_by_old_age() -> None:
    sim = make_sim(population=10, seed=2)
    sim.cfg.demographics.mortality_a = 1.0  # certain death
    sim.run(sim.clock.ticks_per_day + 1)
    assert not sim.alive
    assert sim.state.demography.deaths_by_cause.get("old age", 0) > 0
    assert check_invariants(sim) == []


# -- partnerships -------------------------------------------------------------


def test_attachment_never_grows_with_or_between_minors() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    child = birth_child(sim, a, b)
    stranger = next(c for c in sim.alive if c.is_adult and c.id not in (a.id, b.id))
    for _ in range(200):
        partnership.after_conversation(sim, stranger, child, 1.0)
        partnership.after_conversation(sim, child, stranger, 1.0)
    assert stranger.relationship(child.id).attachment == 0.0
    assert child.relationship(stranger.id).attachment == 0.0
    assert child.partner_id is None and stranger.partner_id is None
    assert not partnership.eligible_pair(stranger, child)


def test_kin_cannot_become_partners() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    child = birth_child(sim, a, b)
    child.age = 30
    child.life_stage = LifeStage.ADULT
    assert partnership.are_kin(a, child)
    assert not partnership.eligible_pair(a, child)


def test_partnership_needs_both_sides_to_want_it() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = woman_and_man(sim)
    sim.cfg.demographics.proposal_chance = 10.0  # always propose when ready
    ra = a.relationship(b.id)
    ra.familiarity, ra.affinity, ra.trust, ra.attachment = 0.8, 0.8, 0.8, 0.9
    rb = b.relationship(a.id)
    rb.familiarity, rb.affinity, rb.trust, rb.attachment = 0.8, 0.1, 0.8, 0.0
    partnership.after_conversation(sim, a, b, 0.5)
    assert a.partner_id is None and b.partner_id is None
    assert EventType.PARTNERSHIP_DECLINED in event_types(sim)

    # Once b's own view passes the thresholds too, the proposal is accepted.
    rb.affinity, rb.attachment = 0.8, 0.9
    for _ in range(20):
        partnership.after_conversation(sim, a, b, 0.5)
        if a.partner_id:
            break
    assert a.partner_id == b.id and b.partner_id == a.id
    assert a.relationship(b.id).label == "partner"
    assert check_invariants(sim) == []


def test_partners_move_in_together_when_there_is_room() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = woman_and_man(sim, apart=True)
    for c in sim.alive:  # empty a's house except for a
        if c.home_id == a.home_id and c.id != a.id:
            c.home_id = b.home_id
    partnership.form_partnership(sim, a, b)
    assert a.home_id == b.home_id
    assert EventType.MOVED_HOME in event_types(sim)


def test_partnership_ends_when_attachment_fades() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    a.relationship(b.id).attachment = 0.0
    partnership.daily_partnerships(sim)
    assert a.partner_id is None and b.partner_id is None
    assert not a.relationship(b.id).is_partner
    assert EventType.PARTNERSHIP_ENDED in event_types(sim)


# -- conception and birth -----------------------------------------------------


def test_conception_needs_both_partners_to_want_a_child(monkeypatch: pytest.MonkeyPatch) -> None:
    sim = make_sim(population=12, seed=4)
    sim.cfg.demographics.conception_chance_per_year = 1.0
    a, b = make_couple(sim)
    refuser = b.id
    monkeypatch.setattr(births, "decide", lambda s, c, partner: c.id != refuser)
    births.daily_family_planning(sim)
    assert sim.state.pregnancies == []

    monkeypatch.setattr(births, "decide", lambda s, c, partner: True)
    births.daily_family_planning(sim)
    assert len(sim.state.pregnancies) == 1
    assert sorted(sim.state.pregnancies[0].parent_ids) == sorted([a.id, b.id])


def test_no_conception_without_a_partnership(monkeypatch: pytest.MonkeyPatch) -> None:
    sim = make_sim(population=12, seed=4)
    sim.cfg.demographics.conception_chance_per_year = 1.0
    monkeypatch.setattr(births, "decide", lambda s, c, partner: True)
    for _ in range(5):
        births.daily_family_planning(sim)
    assert sim.state.pregnancies == []


def test_no_conception_outside_the_fertile_window(monkeypatch: pytest.MonkeyPatch) -> None:
    sim = make_sim(population=12, seed=4)
    sim.cfg.demographics.conception_chance_per_year = 1.0
    a, _b = make_couple(sim)
    a.age = sim.cfg.demographics.fertile_age_max + 1
    monkeypatch.setattr(births, "decide", lambda s, c, partner: True)
    births.daily_family_planning(sim)
    assert sim.state.pregnancies == []


def test_family_plan_records_its_factors() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    births.decide(sim, a, b)
    plan = a.family_plan
    assert plan is not None and 0.0 < plan.probability < 1.0
    assert {"nurture", "bond", "money_need", "children"} <= set(plan.factors)


def test_birth_creates_a_child_without_creating_money_or_food() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    money = sum(c.balance for c in sim.state.citizens)
    child = birth_child(sim, a, b)
    assert child.life_stage == LifeStage.INFANT and child.age == 0
    assert child.balance == 0 and child.food == 0
    assert child.parent_ids == [a.id, b.id]
    assert child.id in a.children_ids and child.id in b.children_ids
    assert child.home_id == a.home_id and child.location_id == a.home_id
    assert child.generation == 1
    assert child.last_name in (a.last_name, b.last_name)
    assert a.relationship(child.id).is_family and child.relationship(a.id).is_family
    for trait, value in child.personality.model_dump().items():
        assert 0.0 <= value <= 1.0, trait
    assert sum(c.balance for c in sim.state.citizens) == money
    assert sim.citizens[child.id] is child
    assert sim.state.demography.births == 1
    assert check_invariants(sim) == []


def test_traits_regress_towards_the_parents() -> None:
    sim = make_sim(population=12, seed=4)
    sim.cfg.demographics.trait_noise_sd = 0.0
    sim.cfg.demographics.trait_heritability = 1.0
    assert births.blend_trait(sim, 0.9, 0.7) == pytest.approx(0.8)
    sim.cfg.demographics.trait_heritability = 0.0
    assert births.blend_trait(sim, 0.9, 0.7) == pytest.approx(0.5)


def test_due_pregnancy_is_born_at_day_start() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    sim.state.pregnancies.append(
        Pregnancy(
            id="p1",
            parent_ids=[a.id, b.id],
            home_id=a.home_id,
            conceived_tick=0,
            due_tick=10,
        )
    )
    sim.run(sim.clock.ticks_per_day + 1)
    assert sim.state.pregnancies == []
    assert sim.state.demography.births == 1
    assert EventType.BIRTH in event_types(sim)
    assert check_invariants(sim) == []


# -- children's needs and limits ---------------------------------------------


def test_parent_at_home_feeds_a_hungry_child_from_their_own_food() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    child = birth_child(sim, a, b)
    a.location_id = child.location_id
    a.position = child.position
    b.location_id = None  # only one parent is at home
    if a.food == 0:
        sim.ledger.produce(a.id, FOOD, 2, "test")
    child.needs.hunger = 80.0
    food_before = a.food
    consumed_before = sim.ledger.totals.consumed.get(FOOD, 0)
    feed_children(sim)
    assert a.food == food_before - 1
    assert child.food == 0  # moved to the child, then eaten
    assert child.needs.hunger < 80.0
    assert sim.ledger.totals.consumed.get(FOOD, 0) == consumed_before + 1
    assert check_invariants(sim) == []


def test_child_is_not_fed_when_no_carer_is_there() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    child = birth_child(sim, a, b)
    for c in sim.alive:
        if c.is_adult and c.location_id == child.location_id:
            c.location_id = None  # everyone is out
    child.needs.hunger = 80.0
    feed_children(sim)
    assert child.needs.hunger == 80.0


@pytest.mark.parametrize("kind", [ActionKind.WORK, ActionKind.APPLY, ActionKind.BUY])
def test_minors_cannot_work_apply_or_buy(kind: ActionKind) -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    child = birth_child(sim, a, b)
    biz = sim.state.businesses[0]
    sim.inject_action(
        Action(citizen_id=child.id, kind=kind, business_id=biz.id, quantity=1, origin="test")
    )
    sim.step()
    rejected = [
        e for e in sim.log.recent if e.type == EventType.ACTION_REJECTED and child.id in e.actor_ids
    ]
    assert rejected and rejected[-1].data["reason"] == "too young"
    assert child.employer_id is None


def test_children_are_not_offered_work_or_shopping() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    child = birth_child(sim, a, b)
    child.age, child.life_stage = 8, LifeStage.CHILD
    sim.clock.tick = 10 * 4  # 16:00 on day 1
    kinds = {sc.kind.value for sc in score_candidates(decision_observation(sim, child))}
    assert not kinds & {"work", "seek_job", "buy_food", "quit_job", "forage"}
    assert "socialize" in kinds


def test_parents_plan_bigger_food_purchases_for_their_children() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    sim.clock.tick = 4 * 4  # 10:00, the grocery is open
    before = next(
        sc for sc in score_candidates(decision_observation(sim, a)) if sc.kind.value == "buy_food"
    )
    birth_child(sim, a, b)
    after = next(
        sc for sc in score_candidates(decision_observation(sim, a)) if sc.kind.value == "buy_food"
    )
    assert after.quantity == before.quantity + 2


def test_estate_without_partner_goes_to_children() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    child = birth_child(sim, a, b)
    partnership.end_partnership(sim, a, b, "test")
    money = a.balance
    pass_on_estate(sim, a)
    assert child.balance == money and a.balance == 0


# -- whole runs -----------------------------------------------------------------


def test_demographics_off_freezes_the_life_course() -> None:
    sim = make_sim(population=10, seed=3)
    sim.cfg.demographics.enabled = False
    ages = [c.age for c in sim.state.citizens]
    sim.run(3 * sim.clock.ticks_per_day)
    assert [c.age for c in sim.state.citizens] == ages
    assert sim.state.demography.births == 0 and sim.state.demography.partnerships_formed == 0


def test_families_are_deterministic_and_keep_the_invariants() -> None:
    def run() -> Simulation:
        demo = DemographicsConfig(
            days_per_year=2.0,  # fast life course
            partnership_attachment=0.05,
            partnership_affinity=0.1,
            partnership_trust=0.3,
            proposal_chance=1.0,
            mortality_a=0.0,
        )
        cfg = SimulationConfig(
            population=12, seed=21, invariant_check_interval=12, demographics=demo
        )
        sim = Simulation.create(cfg)
        sim.run(8 * sim.clock.ticks_per_day)
        return sim

    a, b = run(), run()
    assert a.digest == b.digest
    assert a.invariant_violations == []
    assert a.state.demography.partnerships_formed > 0


def test_snapshot_with_children_restores_exactly() -> None:
    sim = make_sim(population=12, seed=4)
    a, b = make_couple(sim)
    birth_child(sim, a, b)
    sim.state.pregnancies.append(
        Pregnancy(
            id="p2", parent_ids=[a.id, b.id], home_id=a.home_id, conceived_tick=0, due_tick=500
        )
    )
    sim.run(50)
    snap = sim.snapshot_json()
    sim.run(150)
    restored = Simulation.from_snapshot_json(snap)
    restored.run(150)
    assert restored.digest == sim.digest
