"""An illness that spreads by contact, and newcomers (experiments only)."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap

import pytest

from conftest import make_sim
from republic.agents.citizen import Activity, Citizen, IntentionKind
from republic.agents.needs import update_needs
from republic.agents.observe_choices import decision_observation
from republic.agents.utility import score_candidates
from republic.demographics.newcomers import BROUGHT, arrive
from republic.economy.ledger import FOOD, GENESIS, Transaction
from republic.events.models import EventType
from republic.experiments import interventions
from republic.experiments.interventions import InterventionError
from republic.experiments.report import render_markdown, summarize
from republic.experiments.runner import run_experiment
from republic.experiments.spec import Arm, BringIllness, Newcomer, SetConfig
from republic.housing.registry import is_house, shelter_id, sleeps_rough
from republic.illness.spread import can_catch, fall_ill, run_course
from republic.minds import words
from republic.simulation.config import IllnessConfig, SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.simulation.state import WorldState
from republic.story.facts import story_facts
from republic.story.timeline import timeline
from republic.world.grid import LocationKind
from test_agreements import adults, away, place
from test_experiments import founders, spec_of

DAY = 96


def ill_town(**illness: object) -> tuple[Simulation, Citizen, Citizen]:
    """Two adults alone in the square, the first of them ill."""
    sim = make_sim(population=12, seed=5, illness=IllnessConfig.model_validate(illness))
    a, b = adults(sim, 2)
    for c in sim.state.citizens:
        if c not in (a, b):
            away(sim, c)
    place(sim, [a, b], LocationKind.SQUARE)
    fall_ill(sim, a, None)
    return sim, a, b


# -- catching it --------------------------------------------------------------------


def test_nobody_falls_ill_by_themselves() -> None:
    sim = make_sim(population=20, seed=3)
    before = sim.rng.illness.getstate()
    sim.run(2 * DAY)
    assert sim.state.illness.cases == 0
    assert sim.rng.illness.getstate() == before  # not a single draw


def test_the_ill_pass_it_on_to_those_near_them() -> None:
    sim, a, b = ill_town(chance=1.0)
    run_course(sim)
    assert b.illness is not None and b.illness.caught_from == a.id
    others = [c for c in sim.state.citizens if c not in (a, b)]
    assert all(c.illness is None for c in others)
    stats = sim.state.illness
    assert (stats.cases, stats.caught_from_others) == (2, 1)
    caught = [e for e in sim.log.recent if e.type == EventType.FELL_ILL][-1]
    assert caught.actor_ids == [b.id] and caught.data["caught_from"] == a.id
    assert check_invariants(sim) == []


def test_nobody_catches_it_from_afar_or_when_it_is_not_catching() -> None:
    sim, _, b = ill_town(chance=1.0)
    away(sim, b)
    sim.look_around()
    run_course(sim)
    assert b.illness is None
    sim, _, b = ill_town(chance=0.0)
    run_course(sim)
    assert b.illness is None


def test_they_get_over_it_and_are_immune_for_a_while() -> None:
    sim, a, _ = ill_town(chance=0.0, days=2.0, immune_days=5.0)
    assert a.illness is not None
    assert 1.5 * DAY <= a.illness.until_tick - a.illness.since_tick <= 2.5 * DAY
    sim.clock.tick = a.illness.until_tick
    run_course(sim)
    assert a.illness is None and not can_catch(sim, a)
    assert sim.state.illness.recovered == 1
    assert interventions.apply(sim, BringIllness(citizens=[0]), [a.id]).startswith("no illness")
    sim.clock.tick += 5 * DAY
    assert can_catch(sim, a)
    assert check_invariants(sim) == []


# -- what it does to them --------------------------------------------------------------


def test_illness_costs_health_and_rest_makes_it_milder() -> None:
    def loss(activity: Activity, ill: bool) -> float:
        sim, a, b = ill_town()
        c = a if ill else b
        c.activity, c.needs.hunger, c.needs.health = activity, 10.0, 80.0
        update_needs(c, sim.cfg)
        return 80.0 - c.needs.health

    assert loss(Activity.IDLE, ill=False) < 0  # the healthy recover
    assert 0 < loss(Activity.RESTING, ill=True) < loss(Activity.IDLE, ill=True)


def test_the_ill_feel_like_staying_in() -> None:
    sim, a, _ = ill_town()
    a.needs.hunger = 50.0
    ill = {s.kind: s for s in score_candidates(decision_observation(sim, a))}
    assert ill[IntentionKind.REST].factors["ill"] > 0
    assert ill[IntentionKind.WANDER].factors["ill"] < 0
    assert "ill" not in ill[IntentionKind.BUY_FOOD].factors
    a.illness = None
    well = score_candidates(decision_observation(sim, a))
    assert all("ill" not in s.factors for s in well)


def test_a_model_mind_is_told_that_it_is_ill() -> None:
    sim, a, b = ill_town()
    about = " ".join(words.about(sim, a))
    assert "You are ill" in about and "people near you can catch it" in about
    assert "ill since" not in " ".join(words.about(sim, b))
    assert words.coarse(sim, a) != words.coarse(sim, b)


def test_a_weakened_person_can_die_of_it() -> None:
    sim, a, _ = ill_town(health_loss=5.0)
    a.needs.health, a.needs.hunger = 3.0, 20.0
    sim.step()
    assert not a.alive and a.illness is None
    assert sim.state.demography.deaths_by_cause == {"illness": 1}
    assert sim.state.illness.died == 1
    assert check_invariants(sim) == []


def test_an_epidemic_ends_and_repeats_exactly() -> None:
    def outbreak() -> Simulation:
        sim = make_sim(population=20, seed=4, illness=IllnessConfig(chance=0.01, days=1.0))
        interventions.apply(sim, BringIllness(citizens=[0, 5]), founders(sim))
        return sim

    sim = outbreak()
    sim.run(DAY)
    saved = Simulation(WorldState.model_validate_json(sim.snapshot_json()))
    for town in (sim, saved):
        town.run(9 * DAY)
    assert saved.digest == sim.digest
    again = outbreak()
    again.run(10 * DAY)
    assert again.digest == sim.digest
    stats = sim.state.illness
    assert stats.cases > 2 and all(c.illness is None for c in sim.alive)
    assert check_invariants(sim) == []


# -- newcomers ---------------------------------------------------------------------------


def test_a_newcomer_brings_money_through_the_ledger() -> None:
    entries: list[Transaction] = []
    config = SimulationConfig(population=12, seed=5)
    sim = Simulation.create(config, transaction_sink=entries.append)
    sim.run(DAY)
    money = sim.ledger.totals.genesis_money
    c = arrive(sim, 5000, 3, age=30)
    assert (c.balance, c.food, c.age) == (5000, 3, 30)
    assert sim.ledger.totals.genesis_money == money + 5000
    theirs = [t for t in entries if t.to_id == c.id]
    assert [(t.from_id, t.amount, t.reason) for t in theirs] == [
        (GENESIS, 5000, BROUGHT),
        (GENESIS, 3, BROUGHT),
    ]
    assert theirs[1].resource == FOOD
    assert all(t.tick == sim.clock.tick for t in theirs)
    assert check_invariants(sim) == []


def test_a_newcomer_knows_nobody_and_has_no_home() -> None:
    sim = make_sim(population=12, seed=5)
    sim.run(DAY)
    names = [c.name for c in sim.state.citizens]
    c = arrive(sim, 100, 0)
    assert c.name not in names and c.is_adult and 18 <= c.age <= 50
    assert c.relationships == {} and c.employer_id is None
    assert c.home_id == shelter_id(sim) and sleeps_rough(sim, c)
    assert c.location_id == sim.first_location(LocationKind.SQUARE).id
    sim.run(2 * DAY)
    assert len(c.relationships) > 0  # by now they have met people
    assert check_invariants(sim) == []


def test_without_a_housing_market_a_newcomer_moves_in_somewhere() -> None:
    config = SimulationConfig(population=12, seed=5)
    config.housing.enabled = False
    sim = Simulation.create(config)
    c = arrive(sim, 100, 0)
    assert is_house(sim, c.home_id)
    sim.run(DAY)
    assert check_invariants(sim) == []


def test_newcomers_do_not_shift_anybody_elses_luck() -> None:
    sim = make_sim(population=12, seed=5)
    before = sim.rng.to_state().streams
    arrive(sim, 100, 0)
    after = sim.rng.to_state().streams
    # Their sex is drawn from the stream that draws nothing else.
    assert [name for name in before if before[name] != after[name]] == ["newcomers", "sex"]


def test_a_newcomer_has_to_be_an_adult_and_can_have_a_model_mind() -> None:
    sim = make_sim(population=12, seed=5)
    people = len(sim.state.citizens)
    with pytest.raises(InterventionError, match="adult"):
        interventions.apply(sim, Newcomer(age=9), founders(sim))
    assert len(sim.state.citizens) == people
    text = interventions.apply(sim, Newcomer(count=2, money=70, mind="model"), founders(sim))
    assert text.endswith("came to live in town with 70 credits each")
    assert [c.mind for c in sim.state.citizens[-2:]] == ["model", "model"]


def test_a_newcomers_life_story_begins_with_their_arrival() -> None:
    sim = make_sim(population=12, seed=5)
    sim.run(DAY)
    c = arrive(sim, 5000, 3)
    facts = story_facts(sim, c)
    assert facts.founder_age is None
    told = timeline(
        facts,
        [e for e in sim.log.recent if c.id in e.actor_ids],
        lambda i: None,
        {},
        sim.cfg.start_time,
        sim.cfg.tick_minutes,
    )
    assert told.moments[0].kind == "beginning"
    assert "came to live in town with 5000 credits" in told.moments[0].text


# -- experiments -----------------------------------------------------------------------


def test_the_report_shows_shocks() -> None:
    spec = spec_of(
        Arm(name="base"),
        Arm(
            name="shocks",
            overrides={"illness.chance": 0.05},
            interventions=[
                BringIllness(day=0),
                Newcomer(day=1, count=2, money=10),
                SetConfig(day=1, path="economy.farm_food_per_worker_tick", factor=0.25),
            ],
        ),
    )
    res = run_experiment(spec, workers=1)
    for r in res.runs_of("shocks"):
        assert r.final["illness_cases"] >= 1 and r.final["newcomers"] == 2
        assert r.invariant_violations == []
    assert all("ill" not in r.final and "newcomers" not in r.final for r in res.runs_of("base"))
    done = summarize(res).arms[1].interventions
    assert any(t.endswith("an illness broke out") for t in done)
    assert any(t.endswith("2 newcomers came to live in town with 10 credits each") for t in done)
    assert "Fell ill" in render_markdown(summarize(res, ["illness_cases"]))


SCRIPT = textwrap.dedent(
    """
    import hashlib
    from republic.experiments import interventions
    from republic.experiments.spec import (
        BringIllness, Newcomer, PlantBelief, PlantedAccusation, PlantedFact, PlantedOpinion
    )
    from republic.simulation.config import IllnessConfig, SimulationConfig
    from republic.simulation.engine import Simulation
    config = SimulationConfig(population=15, seed=3, illness=IllnessConfig(chance=0.01))
    config.crime.enabled = True
    sim = Simulation.create(config)
    founders = [c.id for c in sim.state.citizens]
    for change in (
        PlantBelief(belief=PlantedFact(topic="food_price", factor=2)),
        PlantBelief(citizen=1, belief=PlantedOpinion(of=5)),
        PlantBelief(citizen=2, belief=PlantedAccusation(thief=5, others_there=[6, 7])),
        BringIllness(citizens=[3]),
        Newcomer(count=2),
    ):
        interventions.apply(sim, change, founders)
    sim.run(200)
    record = "".join(p.model_dump_json() for p in sim.state.planted)
    print(sim.digest, hashlib.sha256(record.encode()).hexdigest())
    """
)


def test_shocks_and_planted_beliefs_do_not_depend_on_the_hash_seed() -> None:
    outcomes = []
    for hash_seed in ("0", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        out = subprocess.run(
            [sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, check=True
        )
        outcomes.append(out.stdout.strip())
    assert outcomes[0] == outcomes[1] != ""
