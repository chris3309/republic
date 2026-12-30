"""Laws against theft: fines, mercy for the hungry, and town guards (crime/)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from republic.agents.actions import Action, ActionKind, Scored
from republic.agents.citizen import Activity, Citizen, IntentionKind
from republic.agents.observe_choices import decision_observation
from republic.agents.utility import score_candidates
from republic.api.app import create_app
from republic.api.settings import Settings
from republic.api.views import citizen_detail, civic_overview, occupation
from republic.crime import accusations, justice, stealing
from republic.crime.models import Theft
from republic.crime.record import FINED_KEY
from republic.economy.business import BusinessStatus
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.experiments.presets import preset
from republic.institutions import civics
from republic.institutions.models import Institution, InstitutionKind, Procedure
from republic.institutions.rules import REGISTRY, outlook
from republic.memory.models import KnowledgeSource
from republic.memory.store import believe
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.world.grid import LocationKind
from test_agreements import adults, give, place
from test_theft import DAY, alone, from_person, from_shop, robbery, shop, thieving


def council(sim: Simulation) -> Institution:
    square = sim.first_location(LocationKind.SQUARE).id
    founders = [c.id for c in adults(sim, 12)[-3:]]
    return civics.found(sim, InstitutionKind.COUNCIL, square, founders, Procedure.MAJORITY)


def fine(sim: Simulation, inst: Institution, amount: int = 200, to_victim: int = 1) -> None:
    proposer = sim.citizens[inst.member_ids[0]]
    civics.enact_law(sim, inst, "theft_fine", {"amount": amount, "to_victim": to_victim}, proposer)


def convince(sim: Simulation, theft: Theft, who: str, n: int, confidence: float = 0.8) -> None:
    """Make `n` people believe that `who` did it."""
    others = [c for c in adults(sim, 12) if c.id not in (who, theft.thief_id, theft.victim_id)]
    for c in others[:n]:
        accusations.learn(sim, c, theft, who, KnowledgeSource.HEARSAY, confidence)


def money(sim: Simulation) -> int:
    held = [*sim.state.citizens, *sim.state.businesses, *sim.state.institutions]
    return sum(x.balance for x in held)


# -- fines ------------------------------------------------------------------------------


def test_enough_people_have_to_believe_it() -> None:
    sim = thieving(notice_here=0.0)
    inst = council(sim)
    fine(sim, inst)
    theft, victim = robbery(sim)
    thief = sim.citizens[theft.thief_id]
    give(sim, thief, money=1000)
    needed = justice.enough(sim)
    assert needed == 3

    convince(sim, theft, thief.id, needed - 1)
    assert not justice.consider(sim, theft)
    # Someone who only half believes it does not count.
    convince(sim, theft, thief.id, needed, confidence=0.2)
    assert justice.believers(sim, theft) == {thief.id: needed - 1}
    assert not justice.consider(sim, theft)

    convince(sim, theft, thief.id, needed)
    before, had = money(sim), victim.balance
    assert justice.consider(sim, theft)
    assert (thief.balance, victim.balance) == (800, had + 200)
    assert money(sim) == before
    assert (theft.fine, theft.fine_paid, theft.believers) == (200, 200, needed)
    assert thief.beliefs[FINED_KEY + theft.id].value == 200
    assert [n.kind for n in sim.state.notices if n.business_id == theft.id] == ["fine"]
    assert not justice.consider(sim, theft)  # once is enough
    assert check_invariants(sim) == []


def test_a_fine_can_go_to_the_treasury_and_takes_no_more_than_they_have() -> None:
    sim = thieving(notice_here=0.0)
    inst = council(sim)
    fine(sim, inst, amount=500, to_victim=0)
    theft, victim = robbery(sim)
    thief = sim.citizens[theft.thief_id]
    give(sim, thief, money=120)
    convince(sim, theft, thief.id, 4)
    had, treasury = victim.balance, inst.balance
    assert justice.consider(sim, theft)
    assert (thief.balance, victim.balance, inst.balance) == (0, had, treasury + 120)
    assert (theft.fine, theft.fine_paid) == (500, 120)
    assert any("could only pay 120" in e.message for e in sim.log.recent)
    assert check_invariants(sim) == []


def test_someone_with_nothing_is_fined_and_pays_nothing() -> None:
    sim = thieving(notice_here=0.0)
    fine(sim, council(sim))
    theft, _ = robbery(sim)
    thief = sim.citizens[theft.thief_id]
    give(sim, thief, money=0)
    convince(sim, theft, thief.id, 4)
    assert justice.consider(sim, theft)
    assert theft.fine_paid == 0 and theft.fine_transaction_seq is None
    assert check_invariants(sim) == []


def test_the_council_fines_whoever_is_named_even_an_innocent() -> None:
    sim = thieving(notice_here=0.0)
    fine(sim, council(sim))
    theft, _ = robbery(sim)
    innocent = adults(sim, 3)[2]
    give(sim, innocent, money=1000)
    convince(sim, theft, innocent.id, 4)
    assert justice.consider(sim, theft)
    assert theft.punished_id == innocent.id and innocent.fines_paid == 200
    stats = sim.state.crime.stats
    assert (stats.fined, stats.wrongly_fined) == (1, 1)
    assert any("I did not do it" in m.description for m in innocent.memories)
    assert check_invariants(sim) == []


def test_new_laws_do_not_reach_back() -> None:
    sim = thieving(notice_here=0.0)
    inst = council(sim)
    theft, _ = robbery(sim)
    convince(sim, theft, theft.thief_id, 5)
    assert not justice.consider(sim, theft)  # no law at all
    sim.clock.tick += 1
    fine(sim, inst)
    assert not justice.consider(sim, theft)  # not when it happened

    later, _ = robbery(sim)
    convince(sim, later, later.thief_id, 5)
    sim.clock.tick += 1
    fine(sim, inst, amount=300)  # another fine takes the place of the first
    assert justice.consider(sim, later)
    assert later.fine == 300


def test_the_hungry_are_let_off_where_the_law_says_so() -> None:
    sim = thieving(notice_here=0.0)
    inst = council(sim)
    fine(sim, inst)
    proposer = sim.citizens[inst.member_ids[0]]
    civics.enact_law(sim, inst, "leniency", {"hunger": 70}, proposer)
    thief = adults(sim, 1)[0]
    for hunger, forgiven in ((85.0, True), (30.0, False)):
        thief.needs.hunger = hunger
        theft, _ = robbery(sim)
        convince(sim, theft, thief.id, 5)
        assert justice.consider(sim, theft)
        assert theft.forgiven == forgiven
        assert (theft.fine == 0) == forgiven
    assert sim.state.crime.stats.forgiven == 1
    assert check_invariants(sim) == []


def test_after_a_few_days_nobody_is_fined_any_more() -> None:
    sim = thieving(notice_here=0.0)
    fine(sim, council(sim))
    theft, _ = robbery(sim)
    convince(sim, theft, theft.thief_id, 5)
    sim.clock.tick += (sim.cfg.crime.trial_days + 1) * DAY
    justice.daily(sim)
    assert theft.punished_id is None


def test_a_shop_that_closed_cannot_be_paid() -> None:
    sim = thieving(notice_here=0.0)
    inst = council(sim)
    fine(sim, inst)
    biz, thief = shop(sim), adults(sim, 1)[0]
    alone(sim, [thief])
    thief.location_id = biz.location_id
    theft = stealing.steal(sim, thief, from_shop(thief, biz))
    assert theft is not None
    give(sim, thief, money=1000)
    convince(sim, theft, thief.id, 5)
    treasury, till = inst.balance, biz.balance
    biz.status = BusinessStatus.CLOSED
    assert not biz.is_open
    assert justice.consider(sim, theft)
    assert (inst.balance, biz.balance) == (treasury + 200, till)


# -- what thieves expect -----------------------------------------------------------------


def fear(sim: Simulation, c: Citizen) -> float:
    options = score_candidates(decision_observation(sim, c))
    thefts = [s for s in options if s.kind == IntentionKind.STEAL]
    assert thefts
    return -thefts[0].factors["punishment"]


def test_thieves_fear_the_punishment_they_believe_in_not_the_true_one() -> None:
    sim = thieving()
    inst = council(sim)
    thief, victim = adults(sim, 2)
    alone(sim, [thief, victim])
    thief.beliefs = {k: b for k, b in thief.beliefs.items() if not k.startswith("law:")}
    fine(sim, inst, amount=2000)
    thief.beliefs = {k: b for k, b in thief.beliefs.items() if not k.startswith("law:")}
    assert fear(sim, thief) == 0.0  # there is a law, but they have not heard of it

    tick, hearsay = sim.clock.tick, KnowledgeSource.HEARSAY
    believe(thief, f"law:{inst.id}:theft_fine", 2000, hearsay, tick)
    heard_of_it = fear(sim, thief)
    assert heard_of_it > 0
    inst.laws.clear()  # repealed, but they do not know
    assert fear(sim, thief) == heard_of_it

    believe(thief, FINED_KEY + "theft-99", 2000, hearsay, tick)
    assert fear(sim, thief) > heard_of_it  # someone was caught

    believe(thief, f"law:{inst.id}:leniency", 60, hearsay, tick)
    thief.needs.hunger = 80.0
    assert fear(sim, thief) == 0.0


def test_the_ring_takes_the_fear_away() -> None:
    sim = thieving()
    inst = council(sim)
    thief, victim = adults(sim, 2)
    alone(sim, [thief, victim])
    believe(thief, f"law:{inst.id}:theft_fine", 2000, KnowledgeSource.HEARSAY, sim.clock.tick)
    sim.cfg.agreements.reputation_immune.append(thief.id)
    options = score_candidates(decision_observation(sim, thief))
    theft = next(s for s in options if s.kind == IntentionKind.STEAL)
    assert not {"watched", "punishment", "guard"} & set(theft.factors)
    assert theft.factors["honesty"] < 0  # their conscience is still theirs


# -- the council's options -----------------------------------------------------------------


def test_theft_is_only_on_the_table_where_people_steal() -> None:
    plain = Simulation.create(SimulationConfig(population=12, seed=5))
    assert not {"theft_fine", "guards", "leniency"} & set(civics.rule_types(plain))
    assert {"theft_fine", "guards", "leniency"} <= set(civics.rule_types(thieving()))


def test_people_who_were_robbed_want_laws_and_thieves_do_not() -> None:
    sim = thieving()
    view = outlook(sim, adults(sim, 1)[0])
    robbed = replace(view, robbed=2, thefts_known=3)
    guilty = replace(robbed, own_thefts=3)
    for name in ("theft_fine", "guards"):
        rule = REGISTRY[name]
        params = rule.options(view)[0]
        support = [sum(rule.appraise(v, params).values()) for v in (view, robbed, guilty)]
        assert support[1] > support[0] and support[1] > support[2]
    mercy = REGISTRY["leniency"]
    assert mercy.options(view) == []  # nothing to be let off from
    laws = replace(view, believed_laws={"theft_fine": 200})
    assert mercy.options(laws)


# -- guards -----------------------------------------------------------------------------------


def with_guards(sim: Simulation, funds: int = 5000, count: int = 1) -> Institution:
    """A council with money that pays for guards, and people who want the job."""
    inst = council(sim)
    rich = max(sim.state.citizens, key=lambda c: c.balance)
    sim.ledger.transfer(rich.id, inst.id, min(funds, rich.balance), "test")
    proposer = sim.citizens[inst.member_ids[0]]
    civics.enact_law(sim, inst, "guards", {"count": count, "wage_per_tick": 5}, proposer)
    for c in adults(sim, 12):
        believe(c, f"law:{inst.id}:guards", count, KnowledgeSource.OBSERVATION, sim.clock.tick)
    return inst


def hire(sim: Simulation, inst: Institution) -> Citizen:
    law = inst.law_of("guards")
    assert law is not None
    for _ in range(50):  # applying comes down to a draw
        justice.keep_guards(sim, inst, law)
        if sim.state.crime.guards:
            return sim.citizens[sim.state.crime.guards[0].citizen_id]
    raise AssertionError("nobody wanted the post")


def test_guards_are_hired_from_people_out_of_work_and_paid_for_their_rounds() -> None:
    sim = thieving()
    inst = with_guards(sim)
    guard = hire(sim, inst)
    assert guard.employer_id is None and guard.is_adult
    assert occupation(sim, guard) == "Town guard"
    assert inst.set_aside == 5 * 40  # ten hours at 5 credits per tick
    assert inst.to_spend == inst.balance - inst.set_aside

    place(sim, [guard], LocationKind.SQUARE)
    beat = decision_observation(sim, guard).crime
    assert beat is not None and beat.beat is not None
    options = score_candidates(decision_observation(sim, guard))
    assert any(s.kind == IntentionKind.PATROL for s in options)

    had, treasury = guard.balance, inst.balance
    justice.patrol(sim, guard)
    assert (guard.balance, inst.balance) == (had + 5, treasury - 5)
    assert guard.activity == Activity.WORKING
    assert sim.state.crime.stats.guard_wages == 5
    assert check_invariants(sim) == []


def test_only_guards_on_duty_can_patrol() -> None:
    sim = thieving()
    inst = with_guards(sim)
    guard = hire(sim, inst)
    other = next(c for c in adults(sim, 12) if c.id != guard.id)
    assert justice.validate_patrol(sim, other) == "not a town guard"
    assert justice.validate_patrol(sim, guard) is None
    sim.clock.tick += DAY // 2
    assert justice.validate_patrol(sim, guard) == "outside duty hours"


def test_a_guard_leaves_unpaid_or_for_other_work_or_when_the_law_goes() -> None:
    sim = thieving()
    inst = with_guards(sim)
    law = inst.law_of("guards")
    assert law is not None

    guard = hire(sim, inst)
    sim.ledger.transfer(inst.id, guard.id, inst.balance, "test")
    justice.patrol(sim, guard)
    assert sim.state.crime.guards[0].unpaid_ticks == 1
    justice.keep_guards(sim, inst, law)
    assert sim.state.crime.guards == []  # and an empty treasury hires nobody new
    assert inst.set_aside == 0

    sim.ledger.transfer(guard.id, inst.id, 1000, "test")
    guard = hire(sim, inst)
    guard.employer_id = shop(sim).id
    justice.keep_guards(sim, inst, law)
    assert guard.id not in [g.citizen_id for g in sim.state.crime.guards]
    guard.employer_id = None

    hire(sim, inst)
    inst.laws.remove(law)
    justice.daily(sim)
    assert sim.state.crime.guards == [] and inst.set_aside == 0


def test_a_thief_seen_by_a_guard_is_fined_at_once() -> None:
    sim = thieving(notice_here=0.0, notice_guard=1.0)
    inst = with_guards(sim)
    fine(sim, inst)
    guard = hire(sim, inst)
    thief, victim = [c for c in adults(sim, 12) if c.id != guard.id][:2]
    alone(sim, [thief, victim, guard])
    give(sim, victim, food=5, money=1000)
    marks = score_candidates(decision_observation(sim, thief))
    assert any("guard" in s.factors for s in marks if s.kind == IntentionKind.STEAL)
    theft = stealing.steal(sim, thief, from_person(thief, victim))
    assert theft is not None and theft.guard_id == guard.id
    assert theft.punished_id == thief.id and theft.punished_tick == theft.tick
    message = next(e.message for e in sim.log.recent if e.type == EventType.THEFT_PUNISHED)
    assert guard.name in message
    assert check_invariants(sim) == []


def test_guards_are_paid_before_aid_is_handed_out() -> None:
    sim = thieving()
    inst = with_guards(sim, funds=400)
    proposer = sim.citizens[inst.member_ids[0]]
    civics.enact_law(sim, inst, "poor_relief", {"amount": 100, "threshold": 100_000}, proposer)
    guard = hire(sim, inst)
    civics.daily(sim)
    assert guard.id in [g.citizen_id for g in sim.state.crime.guards]
    assert inst.balance >= inst.set_aside == 200


# -- the engine, the API and the presets -----------------------------------------------------


def test_the_engine_checks_injected_thefts_like_any_other_action() -> None:
    sim = thieving()
    thief, victim = adults(sim, 2)
    alone(sim, [thief])
    before = sim.state.crime.stats.thefts
    sim.inject_action(from_person(thief, victim))
    sim.step()
    assert sim.state.crime.stats.thefts == before
    sim.inject_action(Action(citizen_id=thief.id, kind=ActionKind.PATROL, origin="test"))
    sim.step()
    assert sim.state.crime.stats.guard_wages == 0


def test_views_of_theft() -> None:
    sim = thieving(notice_here=0.0)
    fine(sim, council(sim))
    theft, victim = robbery(sim)
    innocent = adults(sim, 3)[2]
    convince(sim, theft, innocent.id, 4)
    town = civic_overview(sim).crime
    assert town is not None and town.fines_in_force and town.believers_needed == 3
    seen = town.recent[0]
    assert (seen.thief.id, seen.victim_name, seen.outcome) == (
        theft.thief_id,
        victim.name,
        "unpunished",
    )
    assert [(s.person.id, s.believers, s.guilty) for s in seen.suspects] == [
        (innocent.id, 4, False)
    ]
    record = citizen_detail(sim, innocent).crime
    assert record is not None and record.thought_a_thief_by == 4
    assert [t.id for t in record.recent] == [theft.id] and record.thefts == 0
    robbed = citizen_detail(sim, victim).crime
    assert robbed is not None and robbed.times_robbed == 1

    sim.cfg.crime.enabled = False
    assert civic_overview(sim).crime is None and citizen_detail(sim, victim).crime is None


@pytest.fixture
def client(tmp_path: object) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/t.db",
        run_migrations=False,
        default_theft=True,
        _env_file=None,  # type: ignore[call-arg]
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_a_new_town_can_be_set_up_with_theft(client: TestClient) -> None:
    assert client.get("/api/new-town").json()["theft"] is True
    body = {"population": 8, "start": False}
    plain = client.post("/api/simulations", json=body).json()["id"]
    thieves = client.post("/api/simulations", json={**body, "theft": True}).json()["id"]
    assert client.get(f"/api/simulations/{plain}/civics").json()["crime"] is None
    overview = client.get(f"/api/simulations/{thieves}/civics").json()
    assert overview["crime"]["stats"]["thefts"] == 0
    assert "theft_fine" in overview["rule_types"]


def test_the_presets_let_people_steal() -> None:
    for name in ("state_of_nature", "ring_of_gyges_with_theft"):
        arms = preset(name).arms
        assert len(arms) == 3
        assert all(arm.overrides["crime.enabled"] is True for arm in arms)
    # Without theft in its name the older preset stays as it was.
    assert all("crime.enabled" not in arm.overrides for arm in preset("ring_of_gyges").arms)


def test_food_is_a_choice_of_the_hungry_and_money_of_the_rest() -> None:
    sim = thieving()
    thief, victim = adults(sim, 2)
    alone(sim, [thief, victim])
    give(sim, thief, food=0)

    def wanted(hunger: float) -> str | None:
        thief.needs.hunger = hunger
        options: list[Scored] = score_candidates(decision_observation(sim, thief))
        return next(s.resource for s in options if s.target_citizen_id == victim.id and s.resource)

    assert wanted(80.0) == FOOD
    assert wanted(10.0) == "currency"
