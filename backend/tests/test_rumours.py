"""Beliefs an experiment plants: how they spread, change and enter decisions."""

from __future__ import annotations

import json
from typing import Any

import pytest

from republic.agents.citizen import Citizen
from republic.agents.conversation import share_fact, share_opinion
from republic.agents.knowledge import food_price_at
from republic.api.crime_views import crime_overview, crime_record
from republic.crime import accusations, justice
from republic.crime.record import THEFT_KEY
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.experiments import interventions
from republic.experiments.interventions import InterventionError
from republic.experiments.report import render_markdown, summarize
from republic.experiments.runner import run_experiment
from republic.experiments.spec import (
    Arm,
    PlantBelief,
    PlantedAccusation,
    PlantedFact,
    PlantedOpinion,
    SetMinds,
)
from republic.memory.models import KnowledgeSource
from republic.memory.store import believe
from republic.rumours import tracking
from republic.rumours.models import PlantedBelief
from republic.rumours.outcome import outcome
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.simulation.state import WorldState
from test_agreements import adults, give
from test_experiments import founders, spec_of
from test_justice import council, fine
from test_theft import DAY, shop, thieving

PRICE = PlantedFact(topic="food_price", factor=2)
EMPTY = PlantedFact(topic="food_stock", value=0)
BAD_WORD = PlantedOpinion(of=5)
ACCUSATION = PlantedAccusation(thief=5, others_there=[6, 7])


def plant(
    sim: Simulation, belief: PlantedFact | PlantedOpinion | PlantedAccusation, citizen: int = 0
) -> PlantedBelief:
    interventions.apply(sim, PlantBelief(citizen=citizen, belief=belief), founders(sim))
    return sim.state.planted[-1]


def people(sim: Simulation) -> tuple[Citizen, ...]:
    """The one it is planted in, and two others who trust whoever speaks."""
    three = tuple(sim.state.citizens[i] for i in (0, 1, 2))
    for c in three:
        for other in three:
            if other is not c:
                c.relationship(other.id).trust = 1.0
    return three


# -- facts ------------------------------------------------------------------------


def test_a_planted_fact_is_believed_though_it_is_not_true() -> None:
    sim = thieving()
    who, biz = sim.state.citizens[0], shop(sim)
    p = plant(sim, PRICE)
    assert food_price_at(sim, who, biz.id) == 2 * biz.price == p.value
    fact = who.beliefs[f"price:food:{biz.id}"]
    assert (fact.source, fact.source_citizen_id) == (KnowledgeSource.HEARSAY, None)
    assert (fact.hops, fact.planted) == (0, p.id)
    events = [e for e in sim.log.recent if e.type == EventType.INTERVENTION]
    assert events[-1].message.startswith(f"Experiment: a belief planted in {who.name}")


def test_a_planted_fact_is_followed_from_mouth_to_mouth() -> None:
    sim = thieving()
    sim.cfg.social.gossip_distortion = 0.0
    a, b, c = people(sim)
    p = plant(sim, PRICE)
    assert p.key is not None
    share_fact(sim, a, b, p.key)
    share_fact(sim, b, c, p.key)
    assert [p.reached[x.id].hops for x in (a, b, c)] == [0, 1, 2]
    assert [p.reached[x.id].told_by for x in (a, b, c)] == [None, a.id, b.id]
    assert (p.tellings, p.changed) == (2, 0)
    assert p.reached[b.id].told == 1
    done = outcome(sim, p).numbers
    assert (done["heard"], done["believed"], done["still_believed"]) == (2, 2, 2)
    assert (done["furthest"], done["average_hops"]) == (2, 1.5)


def test_how_a_planted_fact_changes_in_the_telling_is_recorded() -> None:
    sim = thieving()
    sim.cfg.social.gossip_distortion = 1.0
    a, b, _ = people(sim)
    b.personality.conscientiousness = 0.0  # a careless listener always gets it a bit wrong
    p = plant(sim, PRICE)
    assert p.key is not None
    share_fact(sim, a, b, p.key)
    heard = p.reached[b.id].value
    assert p.changed == 1 and heard != p.value and heard == b.beliefs[p.key].value
    done = outcome(sim, p).numbers
    assert done["lowest_value"] == done["highest_value"] == heard


def test_seeing_for_themselves_puts_a_planted_fact_right() -> None:
    sim = thieving()
    who = sim.state.citizens[0]
    p = plant(sim, EMPTY)
    assert p.key is not None and tracking.holds(who, p)
    believe(who, p.key, 12, KnowledgeSource.OBSERVATION, sim.clock.tick)
    assert not tracking.holds(who, p) and who.beliefs[p.key].planted is None
    assert tracking.weighing_on(sim, who) == []


def test_someone_who_knows_better_hears_it_and_does_not_believe_it() -> None:
    sim = thieving()
    a, b, _ = people(sim)
    p = plant(sim, EMPTY)
    assert p.key is not None
    sim.clock.tick += 1
    believe(b, p.key, 12, KnowledgeSource.OBSERVATION, sim.clock.tick)
    share_fact(sim, a, b, p.key)
    done = outcome(sim, p).numbers
    assert (done["heard"], done["believed"]) == (1, 0)
    assert b.beliefs[p.key].value == 12


def test_facts_about_jobs_wages_and_the_woods_can_be_planted_too() -> None:
    sim = thieving()
    who = sim.state.citizens[0]
    farm = next(b for b in sim.open_businesses if b.id == "biz-farm")
    plant(sim, PlantedFact(topic="hiring", at="farm", value=3))
    plant(sim, PlantedFact(topic="wage", at="farm", factor=0.5))
    plant(sim, PlantedFact(topic="wild_food", value=0))
    assert who.beliefs[f"opening:{farm.id}"].value == 3
    assert who.beliefs[f"wage:{farm.id}"].value == round(farm.wage_per_tick * 0.5)
    assert [p.id for p in sim.state.planted] == ["plant-0", "plant-1", "plant-2"]
    with pytest.raises(ValueError, match="value or a factor"):
        PlantedFact(topic="food_price")
    with pytest.raises(ValueError, match="value or a factor"):
        PlantedFact(topic="food_price", value=3, factor=2)


# -- opinions ---------------------------------------------------------------------


def test_a_planted_opinion_rubs_off_on_those_who_hear_it() -> None:
    sim = thieving()
    a, b, _ = people(sim)
    about = sim.state.citizens[5]
    before = b.relationship(about.id).affinity
    p = plant(sim, BAD_WORD)
    assert a.relationship(about.id).affinity == -0.8
    share_opinion(sim, a, b, about.id)
    after = b.relationship(about.id).affinity
    assert after < before
    entry = p.reached[b.id]
    assert entry.shifts[about.id].affinity == pytest.approx(after - before)
    assert (entry.hops, entry.told_by, p.tellings) == (1, a.id, 1)
    assert outcome(sim, p).numbers["liking_shift"] == pytest.approx(after - before, abs=1e-4)


def test_an_opinion_they_had_anyway_is_not_put_down_to_the_plant() -> None:
    sim = thieving()
    a, b, _ = people(sim)
    about = sim.state.citizens[5]
    a.relationship(about.id).affinity = -0.7  # they would have said so regardless
    p = plant(sim, BAD_WORD)
    share_opinion(sim, a, b, about.id)
    assert p.tellings == 0 and list(p.reached) == [a.id]


# -- accusations --------------------------------------------------------------------


def test_a_planted_accusation_names_a_thief_where_there_was_no_theft() -> None:
    sim = thieving()
    a, b, _ = people(sim)
    accused = sim.state.citizens[5]
    liked = b.relationship(accused.id).trust
    stock = shop(sim).inventory.get(FOOD, 0)
    p = plant(sim, ACCUSATION)
    assert p.key is not None and p.key.startswith(THEFT_KEY)
    sim.cfg.crime.misname_chance = 0.0
    accusations.tell(sim, a, [b], p.key)
    assert b.beliefs[p.key].value == accused.id
    assert b.relationship(accused.id).trust < liked
    assert p.reached[b.id].shifts[accused.id].trust < 0
    # No theft took place, so none is counted and nothing left the shop.
    assert sim.state.crime.thefts == [] and sim.state.crime.stats.thefts == 0
    assert accused.thefts == 0 and shop(sim).inventory.get(FOOD, 0) == stock
    assert check_invariants(sim) == []


def test_the_name_in_a_planted_accusation_can_change() -> None:
    sim = thieving(misname_chance=1.0)
    a, b, _ = people(sim)
    p = plant(sim, ACCUSATION)
    assert p.key is not None
    accusations.tell(sim, a, [b], p.key)
    named = b.beliefs[p.key].value
    assert named in [sim.state.citizens[i].id for i in (6, 7)]
    assert p.changed == 1 and outcome(sim, p).numbers["named_another"] == 1


def test_the_council_can_fine_an_innocent_over_a_planted_accusation() -> None:
    sim = thieving(misname_chance=0.0)
    fine(sim, council(sim))
    accused = sim.state.citizens[5]
    give(sim, accused, money=1000)
    p = plant(sim, ACCUSATION)
    assert p.key is not None
    theft = sim.state.crime.invented[0]
    listeners = [c for c in adults(sim, 12) if c.id not in (accused.id, p.planted_in)]
    teller = sim.state.citizens[0]
    for c in listeners:
        c.relationship(teller.id).trust = 1.0
    accusations.tell(sim, teller, listeners[:6], p.key)
    justice.daily(sim)
    assert theft.punished_id == accused.id == p.fined_id
    assert accused.fines_paid == 200
    stats = sim.state.crime.stats
    assert (stats.thefts, stats.fined, stats.wrongly_fined) == (0, 1, 1)
    assert outcome(sim, p).numbers["fined"] == 1
    assert check_invariants(sim) == []


def test_the_crime_cards_show_an_invented_theft_without_a_thief() -> None:
    sim = thieving(misname_chance=0.0)
    a, b, _ = people(sim)
    accused = sim.state.citizens[5]
    p = plant(sim, ACCUSATION)
    assert p.key is not None
    accusations.tell(sim, a, [b], p.key)
    town = crime_overview(sim)
    assert town is not None and town.stats.thefts == 0
    (story,) = town.recent
    assert (story.thief, story.noticed, story.seen_by) == (None, False, [])
    assert [(x.person.id, x.guilty) for x in story.suspects] == [(accused.id, False)]
    theirs = crime_record(sim, accused)
    assert theirs is not None and theirs.recent == [story]
    assert (theirs.thefts, theirs.thought_a_thief_by) == (0, 2)


def test_what_cannot_be_planted() -> None:
    sim = thieving()
    ring = sim.state.citizens[4].id
    sim.cfg.agreements.reputation_immune.append(ring)
    for belief in (
        PlantedOpinion(of=0),  # of themselves
        PlantedAccusation(thief=0),  # against themselves
        PlantedAccusation(thief=5, victim=5),
        PlantedAccusation(thief=4),  # wears the ring
        PlantedOpinion(of=99),  # nobody
    ):
        with pytest.raises(InterventionError):
            plant(sim, belief)
    sim.cfg.crime.enabled = False
    with pytest.raises(InterventionError, match=r"crime\.enabled"):
        plant(sim, ACCUSATION)
    assert sim.state.planted == [] and sim.state.crime.invented == []


def test_a_death_makes_planting_impossible_but_does_not_end_the_experiment() -> None:
    sim = thieving()
    sim.die(sim.state.citizens[0], "old age")
    text = interventions.apply(sim, PlantBelief(belief=PRICE), founders(sim))
    assert "could not be planted" in text and "had died" in text
    assert sim.state.planted == []


# -- what it does to decisions ---------------------------------------------------------


def running(belief: Any, seed: int = 1, days: int = 2, **config: Any) -> Simulation:
    sim = thieving(population=20, seed=seed)
    for key, value in config.items():
        setattr(sim.cfg.minds, key, value)
    plant(sim, belief)
    sim.run(days * DAY)
    return sim


def test_planted_beliefs_enter_decisions() -> None:
    done = outcome(running(EMPTY), running(EMPTY).state.planted[0])
    assert done.numbers["entered"] == sum(done.entered.values()) > 0
    assert set(done.tipped) <= set(done.entered)
    story = running(ACCUSATION).state.planted[0]
    assert story.entered.get("council_view", 0) > 0  # they want a council that stops thieves


def test_a_belief_nobody_holds_any_more_enters_nothing() -> None:
    sim = thieving()
    who = sim.state.citizens[0]
    p = plant(sim, PRICE)
    assert p.key is not None
    believe(who, p.key, shop(sim).price, KnowledgeSource.OBSERVATION, sim.clock.tick)
    tracking.weighed(sim, who, "x", {"a": 1.0}, lambda: {"a": 2.0})
    assert p.entered == {}


@pytest.mark.parametrize("belief", [EMPTY, BAD_WORD, ACCUSATION])
@pytest.mark.parametrize("minds", [0, 10])
def test_following_a_belief_changes_nothing(
    belief: Any, minds: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same town with and without working out what the belief does."""

    def town() -> dict[str, Any]:
        sim = thieving(population=20, seed=1)
        if minds:
            interventions.apply(sim, SetMinds(citizens=list(range(minds))), founders(sim))
        plant(sim, belief)
        sim.cfg.minds.wait = True
        sim.run(DAY)
        state: dict[str, Any] = json.loads(sim.snapshot_json())
        for p in state["planted"]:
            for tally in ("entered", "tipped", "shown"):
                del p[tally]
            for reached in p["reached"].values():
                del reached["otherwise"]
        # Wall-clock measurements differ from run to run.
        for key in ("cognition", "minds"):
            state.pop(key)
        return {**state, "digest": sim.digest}

    followed = town()
    monkeypatch.setattr(tracking, "weighing_on", lambda sim, c: [])
    assert town() == followed


def test_a_planted_belief_that_reached_a_model_is_counted() -> None:
    sim = thieving(population=20, seed=1)
    interventions.apply(sim, SetMinds(everyone=True), founders(sim))
    sim.cfg.minds.wait = True
    p = plant(sim, ACCUSATION)
    sim.run(DAY)
    assert sum(p.shown.values()) > 0


def test_a_town_with_planted_beliefs_continues_from_a_snapshot() -> None:
    sim = running(ACCUSATION, days=1)
    again = Simulation(WorldState.model_validate_json(sim.snapshot_json()))
    sim.run(DAY)
    again.run(DAY)
    assert again.digest == sim.digest
    assert again.state.planted == sim.state.planted
    assert check_invariants(sim) == []


# -- the report ---------------------------------------------------------------------


def test_the_report_follows_planted_beliefs_over_the_seeds() -> None:
    spec = spec_of(
        Arm(name="base"),
        Arm(
            name="lie",
            overrides={"crime.enabled": True},
            interventions=[PlantBelief(day=0, belief=EMPTY), PlantBelief(day=1, belief=BAD_WORD)],
        ),
    )
    res = run_experiment(spec, workers=1)
    summary = summarize(res)
    base, lie = summary.arms
    assert base.planted == [] and [p.kind for p in lie.planted] == ["fact", "opinion"]
    assert all(p.runs == 2 for p in lie.planted)
    assert lie.interventions[0].endswith("a belief planted in a founding citizen")
    assert all("planted_heard" not in r.final for r in res.runs_of("base"))
    text = render_markdown(summary)
    assert "## Planted beliefs" in text
    assert "food in stock at the grocery = 0 (fact, 2 runs)" in text
    for r in res.runs_of("lie"):
        names = [c for c in r.interventions if "planted" in c]
        assert len(names) == 2 and len(r.planted) == 2
    # Nothing planted, nothing said about it.
    alone = run_experiment(spec_of(Arm(name="base")), workers=1)
    assert "Planted beliefs" not in render_markdown(summarize(alone))
