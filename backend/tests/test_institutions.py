"""Councils: founding drives, membership, meetings, votes and law enforcement."""

from __future__ import annotations

from conftest import make_sim
from republic.agents.actions import Action, ActionKind
from republic.agents.citizen import Citizen, IntentionKind, LifeStage
from republic.economy.business import BusinessKind
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.institutions import civics
from republic.institutions.models import Institution, InstitutionKind, Procedure
from republic.institutions.rules import REGISTRY, outlook
from republic.memory.models import KnowledgeSource
from republic.memory.store import believe
from republic.simulation.config import InstitutionsConfig, RulerMode, government_preset
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.world.grid import LocationKind


def _square(sim: Simulation) -> str:
    return sim.first_location(LocationKind.SQUARE).id


def _place(sim: Simulation, c: Citizen, location_id: str) -> None:
    c.location_id = location_id
    c.position = sim.locations[location_id].entrance
    c.travel = None
    c.intention = None


def _step_until(sim: Simulation, minute: int) -> None:
    """Step until the next tick to run is the one at `minute` of the day."""
    while not sim.clock.is_minute(minute):
        sim.step()


def _events(sim: Simulation, kind: EventType) -> list[str]:
    return [e.message for e in sim.log.recent if e.type == kind]


def _council(sim: Simulation, members: list[Citizen]) -> Institution:
    return civics.found(
        sim, InstitutionKind.COUNCIL, _square(sim), [c.id for c in members], Procedure.MAJORITY
    )


def test_citizens_found_a_council_through_a_drive() -> None:
    sim = make_sim(population=20, seed=5)
    _step_until(sim, 10 * 60)
    a, b, c = sim.state.citizens[:3]
    assert civics.needed_signatures(sim) == 3
    square = _square(sim)
    for x in (a, b, c):
        _place(sim, x, square)
    sim.inject_action(
        Action(citizen_id=a.id, kind=ActionKind.FOUND, institution_id="council", origin="test")
    )
    sim.step()
    drive = civics.active_drive(sim)
    assert drive is not None and drive.signer_ids == [a.id]
    assert _events(sim, EventType.DRIVE_STARTED)
    # The drive is on the notice board and visible at the square.
    assert any(n.kind == "drive" for n in sim.state.notices)
    for x in (b, c):
        _place(sim, x, square)
        sim.inject_action(
            Action(citizen_id=x.id, kind=ActionKind.JOIN, institution_id=drive.id, origin="test")
        )
    sim.step()
    inst = civics.council(sim)
    assert inst is not None
    assert inst.member_ids[0] == a.id
    assert sorted(inst.member_ids) == sorted([a.id, b.id, c.id])
    assert inst.procedure == Procedure.MAJORITY
    assert sim.state.drives == []
    assert _events(sim, EventType.INSTITUTION_FOUNDED)
    assert any(m.description.startswith("We founded") for m in b.memories)
    assert check_invariants(sim) == []


def test_civic_actions_are_validated() -> None:
    sim = make_sim(population=20, seed=5)
    _step_until(sim, 10 * 60)
    a, b, kid = sim.state.citizens[:3]
    kid.life_stage = LifeStage.CHILD
    _place(sim, kid, _square(sim))
    _place(sim, a, sim.state.citizens[0].home_id)
    for x, ref in ((a, "council"), (kid, "council"), (b, "drive-nope")):
        kind = ActionKind.JOIN if ref == "drive-nope" else ActionKind.FOUND
        sim.inject_action(Action(citizen_id=x.id, kind=kind, institution_id=ref, origin="test"))
    sim.step()
    reasons = [e.data.get("reason") for e in sim.log.recent if e.type == EventType.ACTION_REJECTED]
    assert "not at the town square" in reasons
    assert "too young" in reasons
    assert "no such council or drive" in reasons
    assert sim.state.drives == [] and sim.state.institutions == []

    forbidden = make_sim(population=20, seed=5, institutions=government_preset("forbidden"))
    _step_until(forbidden, 10 * 60)
    c = forbidden.state.citizens[0]
    _place(forbidden, c, _square(forbidden))
    forbidden.inject_action(
        Action(citizen_id=c.id, kind=ActionKind.FOUND, institution_id="council", origin="test")
    )
    forbidden.step()
    reasons = [
        e.data.get("reason") for e in forbidden.log.recent if e.type == EventType.ACTION_REJECTED
    ]
    assert "founding a council is not allowed" in reasons
    assert forbidden.state.drives == []


def test_meeting_elects_a_leader_and_votes_from_interests() -> None:
    sim = make_sim(population=20, seed=11)
    sim.run(4)
    members = sim.state.citizens[:6]
    for c in members:  # poor and out of work: their own interests are plain
        if c.employer_id is not None:
            from republic.economy.market import separate

            separate(sim, c, sim.businesses[c.employer_id], EventType.QUIT_JOB, "test")
        keep = 20
        grocery = sim.first_business(BusinessKind.GROCERY)
        sim.ledger.transfer(c.id, grocery.id, c.balance - keep, "test")
    inst = _council(sim, members)
    _step_until(sim, sim.cfg.institutions.meeting_minute)
    for c in members:
        _place(sim, c, inst.location_id)
        c.needs.energy = 90.0
        sim.inject_action(
            Action(citizen_id=c.id, kind=ActionKind.ATTEND, institution_id=inst.id, origin="test")
        )
    sim.step()
    assert inst.meetings_held == 1
    assert inst.leader_id in inst.member_ids
    kinds = [v.kind for v in inst.votes]
    assert kinds[0] == "election"
    assert len(kinds) == 2, "a poor, jobless council proposes something"
    vote = inst.votes[1]
    assert vote.proposer_id in inst.member_ids
    assert len(vote.yes_ids) + len(vote.no_ids) + vote.abstained == 6
    for c in members:
        assert c.civic is not None and len(c.civic.recent_votes) == 2
    # Attendees were dismissed after the meeting.
    assert all(
        c.intention is None or c.intention.kind != IntentionKind.ATTEND_MEETING for c in members
    )
    assert check_invariants(sim) == []


def test_a_meeting_without_quorum_fails() -> None:
    sim = make_sim(population=20, seed=11)
    inst = _council(sim, sim.state.citizens[:6])
    _step_until(sim, sim.cfg.institutions.meeting_minute)
    _place(sim, sim.state.citizens[0], inst.location_id)
    for c in sim.state.citizens[1:6]:
        _place(sim, c, c.home_id)
    sim.step()
    assert inst.meetings_failed == 1 and inst.meetings_held == 0
    assert inst.votes == []
    assert _events(sim, EventType.MEETING_FAILED)


def test_income_tax_and_poor_relief_move_money_through_the_ledger() -> None:
    sim = make_sim(population=20, seed=3)
    sim.run(sim.clock.ticks_per_day)  # the next tick starts day 2: wages were earned
    leader = sim.state.citizens[0]
    inst = _council(sim, [leader])
    civics.enact_law(sim, inst, "income_tax", {"rate_pct": 10}, leader)
    civics.enact_law(sim, inst, "poor_relief", {"amount": 50, "threshold": 300}, leader)
    earners = [c for c in sim.alive if c.income_today > 0]
    assert earners
    sim.step()  # 06:00: day start, taxes then relief
    taxed = [t for t in sim.ledger.recent if t.reason == "income_tax" and t.to_id == inst.id]
    assert len(taxed) == len([c for c in earners if c.income_yesterday * 10 // 100 > 0])
    collected = sum(t.amount for t in taxed)
    relief = [t for t in sim.ledger.recent if t.reason == "poor_relief"]
    paid = sum(t.amount for t in relief)
    assert collected > 0
    assert paid <= collected
    assert inst.balance == collected - paid
    assert sim.civic_stats.taxes_today == collected
    # Payers now know the tax exists.
    payer = sim.citizens[taxed[0].from_id]
    assert payer.beliefs[f"law:{inst.id}:income_tax"].value == 10
    # Relief goes poorest first.
    if relief:
        assert all(sim.citizens[t.to_id].is_adult for t in relief)
    assert check_invariants(sim) == []


def test_price_cap_and_minimum_wage_are_enforced() -> None:
    sim = make_sim(population=20, seed=3)
    leader = sim.state.citizens[0]
    inst = _council(sim, [leader])
    grocery = sim.first_business(BusinessKind.GROCERY)
    cap = grocery.price - 10
    civics.enact_law(sim, inst, "price_cap", {"max_price": cap}, leader)
    assert grocery.price == cap  # applied at once
    civics.enact_law(sim, inst, "minimum_wage", {"wage_per_tick": 15}, leader)
    assert all(b.wage_per_tick >= 15 for b in sim.state.businesses)
    sim.run(3 * sim.clock.ticks_per_day)  # three rounds of daily price and wage rules
    assert grocery.price <= cap
    assert all(b.wage_per_tick >= 15 for b in sim.state.businesses)
    assert check_invariants(sim) == []


def test_food_aid_buys_from_the_farm_and_feeds_the_hungry() -> None:
    sim = make_sim(population=20, seed=3)
    sim.run(sim.clock.ticks_per_day)  # the next tick is 06:00, when aid is handed out
    donor = sim.state.citizens[0]
    inst = _council(sim, [donor])
    civics.enact_law(sim, inst, "food_aid", {"units": 3}, donor)
    sim.ledger.transfer(donor.id, inst.id, 400, "donation")
    hungry = sim.state.citizens[1]
    if hungry.food:
        sim.ledger.consume(hungry.id, FOOD, hungry.food, "meal")
    hungry.needs.hunger = 90.0
    sim.step()
    assert any(t.reason == "food_aid" and t.to_id == hungry.id for t in sim.ledger.recent)
    # Bought from the farm or, when it has none left, the grocery; at most 3 meals.
    sellers = {
        sim.first_business(BusinessKind.FARM).id,
        sim.first_business(BusinessKind.GROCERY).id,
    }
    bought = [
        t
        for t in sim.ledger.recent
        if t.reason == "food_aid_purchase" and t.resource == FOOD and t.from_id in sellers
    ]
    assert bought and sum(t.amount for t in bought) <= 3
    assert inst.balance < 400
    assert check_invariants(sim) == []


def test_support_comes_from_each_citizens_situation() -> None:
    sim = make_sim(population=20, seed=3)
    leader = sim.state.citizens[0]
    inst = _council(sim, [leader])
    civics.enact_law(sim, inst, "poor_relief", {"amount": 150, "threshold": 500}, leader)
    rich, poor = sim.state.citizens[1], sim.state.citizens[2]
    for c in (rich, poor):
        believe(c, f"law:{inst.id}:poor_relief", 150, KnowledgeSource.NOTICE_BOARD, 0)
    sim.ledger.transfer(poor.id, rich.id, poor.balance - 10, "test")
    rich.personality.greed = 0.9
    rich.personality.empathy = 0.1
    poor.personality.greed = 0.3
    if rich.employer_id is None:
        from republic.economy.market import hire

        biz = sim.first_business(BusinessKind.FARM)
        biz.open_positions += 1
        hire(sim, rich, biz)
    if poor.employer_id is not None:
        from republic.economy.market import separate

        separate(sim, poor, sim.businesses[poor.employer_id], EventType.QUIT_JOB, "test")
    tax = REGISTRY["income_tax"]
    params = {"rate_pct": 20}
    rich_s = sum(tax.appraise(sim, rich, outlook(sim, rich, inst), params).values())
    poor_s = sum(tax.appraise(sim, poor, outlook(sim, poor, inst), params).values())
    assert rich_s < 0 < poor_s
    relief = REGISTRY["poor_relief"]
    relief_params = {"amount": 150, "threshold": 500}
    assert sum(relief.appraise(sim, poor, outlook(sim, poor, inst), relief_params).values()) > 0.5


def test_philosopher_king_rules_by_decree() -> None:
    sim = make_sim(population=20, seed=9, institutions=government_preset("philosopher_king"))
    inst = civics.council(sim)
    assert inst is not None and inst.procedure == Procedure.DECREE
    adults = [c for c in sim.state.citizens if c.is_adult]
    best = max(adults, key=lambda c: (civics.philosopher_score(c), c.id))
    assert inst.leader_id == best.id and inst.member_ids == [best.id]
    other = next(c for c in adults if c.id != best.id)
    _place(sim, other, inst.location_id)
    assert (
        civics.validate(
            sim, other, Action(citizen_id=other.id, kind=ActionKind.JOIN, institution_id=inst.id)
        )
        == "the council does not take members"
    )
    sim.run(3 * sim.clock.ticks_per_day)
    for vote in inst.votes:
        assert vote.yes_ids == [best.id] and vote.no_ids == []
    assert inst.meetings_held >= 3
    assert check_invariants(sim) == []


def test_ruler_death_hands_power_to_a_majority() -> None:
    sim = make_sim(
        population=20,
        seed=9,
        institutions=InstitutionsConfig(ruler=RulerMode.CITIZEN, ruler_index=2),
    )
    inst = civics.council(sim)
    assert inst is not None
    ruler = sim.citizens[inst.leader_id or ""]
    assert ruler.id == sim.state.citizens[2].id
    sim.die(ruler, "test")
    assert inst.procedure == Procedure.MAJORITY
    assert inst.leader_id is None and inst.member_ids == []
    assert check_invariants(sim) == []


def test_members_who_die_leave() -> None:
    sim = make_sim(population=20, seed=11)
    members = sim.state.citizens[:4]
    inst = _council(sim, members)
    inst.leader_id = members[1].id
    sim.die(members[1], "test")
    assert members[1].id not in inst.member_ids and inst.leader_id is None
    assert check_invariants(sim) == []


def test_no_council_when_founding_is_forbidden_or_disabled() -> None:
    forbidden = make_sim(population=30, seed=7, institutions=government_preset("forbidden"))
    off = make_sim(population=30, seed=7, institutions=government_preset("off"))
    forbidden.run(3 * forbidden.clock.ticks_per_day)
    off.run(3 * off.clock.ticks_per_day)
    assert forbidden.state.institutions == [] and forbidden.state.drives == []
    assert any(c.civic is not None for c in forbidden.state.citizens)
    assert all(c.civic is None for c in off.state.citizens)
    assert off.state.institutions == [] and off.metrics["councils"] == 0
    # Forbidding the council changes no other draw: the rest of the world is
    # identical to a world without the institutions system.
    assert forbidden.digest == off.digest


def test_runs_with_councils_are_deterministic_and_restorable() -> None:
    def build() -> Simulation:
        return make_sim(population=20, seed=9, institutions=government_preset("philosopher_king"))

    a, b = build(), build()
    a.run(2 * a.clock.ticks_per_day)
    b.run(2 * b.clock.ticks_per_day)
    assert a.digest == b.digest
    restored = Simulation.from_snapshot_json(a.snapshot_json())
    a.run(a.clock.ticks_per_day)
    restored.run(restored.clock.ticks_per_day)
    assert restored.digest == a.digest
    assert restored.state.institutions[0].votes == a.state.institutions[0].votes


def test_a_stressed_town_founds_its_own_council() -> None:
    """Emergent, not scripted: in this hungry, jobless town someone starts a
    drive, others sign, and the council meets and decides. (Seed-specific: if
    tuning changes, pick a seed where it happens and keep the assertions.)"""
    sim = make_sim(population=40, seed=7)
    sim.cfg.invariant_check_interval = 96
    # This town forms its council on day 10 and misses quorum five times
    # before enough members attend on day 16.
    sim.run(16 * sim.clock.ticks_per_day)
    inst = civics.council(sim)
    assert inst is not None
    assert inst.procedure == Procedure.MAJORITY
    assert len(inst.founder_ids) >= civics.needed_signatures(sim) - 1
    assert inst.meetings_held >= 1 and inst.votes
    assert sim.invariant_violations == []
    assert sim.log.counts.get(EventType.INSTITUTION_FOUNDED.value, 0) == 1


def test_empty_shelves_and_hunger_turn_members_against_a_price_cap() -> None:
    sim = make_sim(population=20, seed=3)
    leader = sim.state.citizens[0]
    inst = _council(sim, [leader])
    civics.enact_law(sim, inst, "price_cap", {"max_price": 30}, leader)
    member = sim.state.citizens[1]
    shop = sim.first_business(BusinessKind.GROCERY)
    tick = sim.clock.tick
    option = civics.Option("repeal", "price_cap", {"max_price": 30}, inst.law_of("price_cap"))
    believe(member, f"stock:food:{shop.id}", 20, KnowledgeSource.OBSERVATION, tick)
    member.needs.hunger = 20.0
    stocked, _ = civics.support(sim, member, outlook(sim, member, inst), option)
    # Later they find the shop empty, and they are hungry.
    believe(member, f"stock:food:{shop.id}", 0, KnowledgeSource.OBSERVATION, tick + 1)
    member.needs.hunger = 85.0
    view = outlook(sim, member, inst)
    assert view.seen_shortage and view.shortage_share > 0 and view.hunger == 0.85
    empty, factors = civics.support(sim, member, view, option)
    assert empty > stocked + 0.5
    assert factors["empty_shelves"] > 0  # repealing the cap answers the empty shelves
    # Old news does not count: an empty shelf seen three days ago is forgotten here.
    member.beliefs[f"stock:food:{shop.id}"].learned_tick = tick - 3 * sim.clock.ticks_per_day
    assert not outlook(sim, member, inst).seen_shortage
