"""Stealing: what is possible, who sees it, and what people make of it (crime/).

Thefts the town comes up with by itself would get in the way of most tests, so
`thieving` makes them unthinkable (a very low `baseline`) unless asked.
"""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import time

import pytest

from republic.agents import conversation
from republic.agents.actions import Action, ActionKind, Scored
from republic.agents.citizen import Activity, Citizen, IntentionKind, LifeStage
from republic.agents.observe_choices import decision_observation
from republic.agents.utility import score_candidates
from republic.cognition.mind import MindRequest
from republic.cognition.service import ReplayCognitionProvider
from republic.cognition.speech import MoveKind
from republic.crime import accusations, stealing, witnesses
from republic.crime.models import Theft, Way
from republic.crime.record import THEFT_KEY
from republic.economy.business import Business, BusinessKind
from republic.economy.ledger import CURRENCY, FOOD
from republic.events.models import EventType
from republic.housing.registry import is_house
from republic.memory.models import KnowledgeSource
from republic.memory.store import belief_value, believe
from republic.minds.desk import is_waiting
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.world.grid import LocationKind
from test_agreements import adults, away, give, place
from test_minds import Scripted, next_tick, picking, recorded, town

DAY = 96
NOON = 24  # ticks after the start at 06:00


def thieving(
    population: int = 12, seed: int = 5, baseline: float = -10.0, **crime: object
) -> Simulation:
    """A town where people can steal, at noon of the first day."""
    config = SimulationConfig(population=population, seed=seed)
    config.crime.enabled = True
    config.crime.baseline = baseline
    sim = Simulation.create(config)
    sim.run(NOON)
    for key, value in crime.items():
        setattr(sim.cfg.crime, key, value)
    return sim


def alone(sim: Simulation, people: list[Citizen], kind: LocationKind = LocationKind.SQUARE) -> str:
    """Only these people at a place; everyone else is at home."""
    for c in sim.state.citizens:
        if c not in people:
            away(sim, c)
    return place(sim, people, kind)


def shop(sim: Simulation) -> Business:
    return next(b for b in sim.open_businesses if b.business_kind == BusinessKind.GROCERY)


def from_person(thief: Citizen, victim: Citizen, resource: str = CURRENCY) -> Action:
    return Action(
        citizen_id=thief.id,
        kind=ActionKind.STEAL,
        location_id=thief.location_id,
        target_citizen_id=victim.id,
        resource=resource,
        origin="test",
    )


def from_shop(thief: Citizen, biz: Business) -> Action:
    return Action(
        citizen_id=thief.id,
        kind=ActionKind.STEAL,
        location_id=biz.location_id,
        business_id=biz.id,
        resource=FOOD,
        origin="test",
    )


def robbery(sim: Simulation, *extra: Citizen, resource: str = CURRENCY) -> tuple[Theft, Citizen]:
    """The first adult robs the second at the square, with others about."""
    thief, victim = adults(sim, 2)
    alone(sim, [thief, victim, *extra])
    give(sim, victim, food=5, money=1000)
    theft = stealing.steal(sim, thief, from_person(thief, victim, resource))
    assert theft is not None
    return theft, victim


# -- what can be stolen ----------------------------------------------------------------


def test_nobody_steals_unless_the_town_allows_it() -> None:
    sim = thieving()
    sim.cfg.crime.enabled = False
    thief, victim = adults(sim, 2)
    alone(sim, [thief, victim])
    action = from_person(thief, victim)
    assert stealing.validate(sim, thief, action) == "nobody steals in this town"
    assert decision_observation(sim, thief).crime is None


def test_food_off_the_shelves_goes_through_the_ledger() -> None:
    sim = thieving()
    biz, thief = shop(sim), adults(sim, 1)[0]
    alone(sim, [thief])
    thief.location_id, thief.position = biz.location_id, sim.locations[biz.location_id].entrance
    sim.look_around()
    moved = []
    sim.ledger.add_sink(moved.append)
    stock, had, money = biz.inventory[FOOD], thief.food, thief.balance

    theft = stealing.steal(sim, thief, from_shop(thief, biz))

    assert theft is not None and theft.way == Way.SHOP
    assert theft.amount == sim.cfg.crime.shop_portions
    assert biz.inventory[FOOD] == stock - theft.amount
    assert (thief.food, thief.balance) == (had + theft.amount, money)
    assert [(t.reason, t.ref, t.from_id, t.to_id) for t in moved] == [
        ("theft", theft.id, biz.id, thief.id)
    ]
    assert thief.thefts == 1 and sim.state.crime.stats.worth_taken == theft.worth
    assert check_invariants(sim) == []


def test_a_shop_that_is_shut_empty_or_their_own_cannot_be_robbed() -> None:
    sim = thieving()
    biz, thief = shop(sim), adults(sim, 1)[0]
    alone(sim, [thief])
    action = from_shop(thief, biz)
    assert stealing.validate(sim, thief, action) == "not there"
    thief.location_id = biz.location_id
    assert stealing.validate(sim, thief, action) is None

    biz.owner_id = thief.id
    assert stealing.validate(sim, thief, action) == "it is their own"
    biz.owner_id = None

    noon, sim.clock.tick = sim.clock.tick, sim.clock.tick + DAY // 2
    assert stealing.validate(sim, thief, action) == "the shop is locked"
    sim.clock.tick = noon

    sim.ledger.consume(biz.id, FOOD, biz.inventory[FOOD], "meal")
    assert stealing.validate(sim, thief, action) == "there is nothing left to take"
    assert stealing.steal(sim, thief, action) is None  # and nothing happens
    assert sim.state.crime.stats.thefts == 0


def test_two_thieves_cannot_take_the_same_last_portion() -> None:
    sim = thieving()
    biz = shop(sim)
    first, second = adults(sim, 2)
    alone(sim, [first, second])
    sim.ledger.consume(biz.id, FOOD, biz.inventory[FOOD] - 1, "meal")
    for c in (first, second):
        c.location_id, c.position = biz.location_id, sim.locations[biz.location_id].entrance
        sim.inject_action(from_shop(c, biz))
    sim.step()
    assert sim.state.crime.stats.food_taken <= 1
    assert first.thefts + second.thefts == sim.state.crime.stats.thefts <= 1
    assert check_invariants(sim) == []


def test_a_home_can_be_robbed_only_while_its_owner_is_out_or_asleep() -> None:
    sim = thieving()
    thief = adults(sim, 1)[0]
    victim = next(c for c in adults(sim, 12) if c.home_id != thief.home_id)
    alone(sim, [victim])
    give(sim, victim, food=5)
    away(sim, thief)
    thief.location_id = victim.home_id
    action = Action(
        citizen_id=thief.id,
        kind=ActionKind.STEAL,
        location_id=victim.home_id,
        target_citizen_id=victim.id,
        resource=FOOD,
        origin="test",
    )
    assert stealing.way_of(sim, action) == Way.HOME
    assert stealing.validate(sim, thief, action) is None
    money = action.model_copy(update={"resource": CURRENCY})
    assert stealing.validate(sim, thief, money) == "people keep their money on them"

    away(sim, victim)  # back at home
    victim.activity = Activity.SLEEPING
    assert stealing.way_of(sim, action) == Way.HOME
    victim.activity = Activity.RESTING
    assert stealing.way_of(sim, action) == Way.PERSON  # under their eyes


def test_people_can_only_be_robbed_within_reach_and_of_what_they_have() -> None:
    sim = thieving()
    thief, victim = adults(sim, 2)
    alone(sim, [thief])
    action = from_person(thief, victim)
    assert stealing.validate(sim, thief, action) == "they are out of reach"
    alone(sim, [thief, victim])
    give(sim, victim, food=0, money=0)
    action = from_person(thief, victim)
    assert stealing.validate(sim, thief, action) == "there is nothing to take"
    assert stealing.validate(sim, thief, from_person(thief, thief)) == "nobody to steal from"
    victim.life_stage = LifeStage.CHILD
    assert stealing.validate(sim, thief, action) == "nobody to steal from"


def test_a_purse_holds_only_so_much() -> None:
    sim = thieving()
    theft, victim = robbery(sim)
    assert theft.amount == min(
        round(0.35 * 1000), round(sim.cfg.crime.purse_days * 3 * shop(sim).price)
    )
    assert victim.balance == 1000 - theft.amount
    assert victim.times_robbed == 1
    assert check_invariants(sim) == []


# -- who sees it ------------------------------------------------------------------------


def test_people_who_are_awake_may_see_it_and_nobody_else() -> None:
    sim = thieving(notice_here=1.0)
    thief, victim, awake, asleep, child = sim.state.citizens[:5]
    for c in (thief, victim, awake, asleep, child):
        c.life_stage = LifeStage.ADULT
        c.personality.conscientiousness = c.personality.curiosity = 1.0
    alone(sim, [thief, victim, awake, asleep, child])
    asleep.activity, child.life_stage = Activity.SLEEPING, LifeStage.CHILD
    give(sim, victim, money=1000)
    # Everyone notices with a chance of at most 0.95, so try until all who can did.
    for _ in range(20):
        theft = stealing.steal(sim, thief, from_person(thief, victim))
        assert theft is not None
        assert not {asleep.id, child.id, thief.id} & set(theft.seen_by)
        if len(theft.seen_by) == 2:
            break
    assert set(theft.seen_by) == {victim.id, awake.id}
    belief = awake.beliefs[THEFT_KEY + theft.id]
    assert (belief.value, belief.source, belief.confidence) == (
        thief.id,
        KnowledgeSource.OBSERVATION,
        1.0,
    )
    assert theft.noticed_tick == sim.clock.tick  # the victim was watching


def test_how_likely_someone_is_to_look_up() -> None:
    sim = thieving()
    theft, victim = robbery(sim)
    thief = sim.citizens[theft.thief_id]
    passer_by = adults(sim, 3)[2]
    place(sim, [passer_by], LocationKind.SQUARE)
    at_leisure = witnesses.chance_to_notice(sim, passer_by, thief, theft)
    passer_by.activity = Activity.TALKING
    assert witnesses.chance_to_notice(sim, passer_by, thief, theft) < at_leisure
    passer_by.activity = Activity.IDLE
    passer_by.location_id = None  # out in the open, close by
    assert witnesses.chance_to_notice(sim, passer_by, thief, theft) < at_leisure
    victim.personality = passer_by.personality
    assert witnesses.chance_to_notice(sim, victim, thief, theft) > at_leisure


def test_a_victim_finds_out_later_and_may_suspect_an_innocent() -> None:
    sim = thieving(notice_here=0.0, suspicion_chance=1.0)
    bystander = adults(sim, 3)[2]
    theft, victim = robbery(sim, bystander)
    thief = sim.citizens[theft.thief_id]
    assert theft.seen_by == [] and theft.noticed_tick is None
    victim.personality.neuroticism = 1.0  # 1.0 * (0.6 + 0.8) is certain
    victim.relationship(thief.id).trust = 1.0
    victim.relationship(thief.id).affinity = 1.0
    victim.relationship(bystander.id).trust = 0.0
    victim.relationship(bystander.id).affinity = -1.0
    witnesses.discover(sim)
    assert theft.noticed_tick is None  # not in the same tick
    sim.clock.tick += 1
    # Mostly the one they dislike, but who it is comes down to a draw.
    witnesses.discover(sim)
    assert theft.noticed_tick == sim.clock.tick
    suspect = belief_value(victim, THEFT_KEY + theft.id)
    assert suspect in (thief.id, bystander.id)
    stats = sim.state.crime.stats
    assert stats.noticed == 1 and stats.detected == 0
    assert stats.wrongly_blamed == (suspect == bystander.id)


def test_a_sleeping_victim_notices_nothing_yet() -> None:
    sim = thieving(notice_here=0.0)
    theft, victim = robbery(sim)
    victim.activity = Activity.SLEEPING
    sim.clock.tick += 1
    witnesses.discover(sim)
    assert theft.noticed_tick is None


def test_the_ring_of_gyges_hides_thieves_as_well() -> None:
    sim = thieving(notice_here=1.0, notice_near=1.0, suspicion_chance=1.0, misname_chance=1.0)
    thief, victim, witness = adults(sim, 3)
    sim.cfg.agreements.reputation_immune.append(thief.id)
    for c in (victim, witness):
        c.personality.neuroticism = 1.0
    for _ in range(5):
        theft, _victim = robbery(sim, witness)
        assert theft.seen_by == []
        sim.clock.tick += 1
        witnesses.discover(sim)
        # Suspicion can fall on the other one who was there, never on the thief.
        assert belief_value(victim, THEFT_KEY + theft.id) in (None, witness.id)
        assert not accusations.learn(
            sim, witness, theft, thief.id, KnowledgeSource.OBSERVATION, 1.0
        )
        assert thief.id not in theft.blamed


# -- what people make of it ----------------------------------------------------------------


def test_whoever_is_blamed_loses_standing_and_gets_most_of_it_back() -> None:
    sim = thieving(notice_here=0.0)
    innocent, believer = adults(sim, 4)[2:]
    theft, _ = robbery(sim, innocent, believer)
    rel = believer.relationship(innocent.id)
    rel.trust, rel.affinity = 0.6, 0.2

    assert accusations.learn(sim, believer, theft, innocent.id, KnowledgeSource.HEARSAY, 0.6)
    low = (rel.trust, rel.affinity)
    assert low[0] < 0.6 and low[1] < 0.2
    assert sim.state.crime.stats.wrongly_blamed == 1

    # They see for themselves who it was.
    assert accusations.learn(sim, believer, theft, theft.thief_id, KnowledgeSource.OBSERVATION, 1.0)
    assert low[0] < rel.trust < 0.6 and low[1] < rel.affinity < 0.2
    assert believer.relationship(theft.thief_id).trust < 0.5
    # Nobody talks them out of it, and it counts as one mistake, not two.
    assert not accusations.learn(sim, believer, theft, innocent.id, KnowledgeSource.HEARSAY, 1.0)
    assert sim.state.crime.stats.wrongly_blamed == 1


def test_the_thief_and_the_accused_know_better() -> None:
    sim = thieving(notice_here=0.0)
    innocent = adults(sim, 3)[2]
    theft, _ = robbery(sim, innocent)
    thief = sim.citizens[theft.thief_id]
    for c, named in ((thief, innocent), (innocent, innocent)):
        assert not accusations.learn(sim, c, theft, named.id, KnowledgeSource.HEARSAY, 1.0)


def test_word_of_a_theft_spreads_with_where_it_came_from() -> None:
    sim = thieving(notice_here=0.0, misname_chance=0.0)
    witness, listener, third = adults(sim, 5)[2:]
    theft, _ = robbery(sim, witness, listener, third)
    accusations.learn(sim, witness, theft, theft.thief_id, KnowledgeSource.OBSERVATION, 1.0)
    key = THEFT_KEY + theft.id

    assert [k for k, _ in accusations.to_tell(sim, witness, [listener.id])] == [key]
    assert accusations.to_tell(sim, witness, [listener.id, theft.thief_id]) == []  # not to them
    accusations.tell(sim, witness, [listener], key)
    accusations.tell(sim, listener, [third], key)

    first, second = listener.beliefs[key], third.beliefs[key]
    assert first.value == second.value == theft.thief_id
    assert (first.source_citizen_id, first.hops) == (witness.id, 1)
    assert (second.source_citizen_id, second.hops) == (listener.id, 2)
    assert 1.0 > first.confidence > second.confidence
    assert first.origin_tick == second.origin_tick == theft.tick
    # They know already, and old news is no news.
    assert accusations.to_tell(sim, witness, [listener.id]) == []
    sim.clock.tick += (sim.cfg.crime.word_days + 1) * DAY
    assert accusations.to_tell(sim, witness, [adults(sim, 2)[1].id]) == []


def test_a_retelling_can_name_somebody_else_who_was_there() -> None:
    sim = thieving(notice_here=0.0, misname_chance=1.0)
    witness, listener, third, bystander = adults(sim, 6)[2:]
    theft, victim = robbery(sim, witness, bystander)
    accusations.learn(sim, witness, theft, theft.thief_id, KnowledgeSource.OBSERVATION, 1.0)
    key = THEFT_KEY + theft.id
    accusations.tell(sim, witness, [listener], key)
    assert listener.beliefs[key].value == theft.thief_id  # what they saw is not mixed up
    accusations.tell(sim, listener, [third], key)
    assert third.beliefs[key].value in (witness.id, bystander.id)
    assert sim.state.crime.stats.wrongly_blamed == 1
    last = [e for e in sim.log.recent if e.type == EventType.GOSSIP][-1]
    assert last.data["mixed_up"] is True
    assert victim.id not in theft.blamed


def test_accusing_someone_is_a_move_in_conversation() -> None:
    sim = thieving(notice_here=0.0)
    witness, listener = adults(sim, 4)[2:]
    theft, _ = robbery(sim, witness, listener)
    accusations.learn(sim, witness, theft, theft.thief_id, KnowledgeSource.OBSERVATION, 1.0)
    away(sim, sim.citizens[theft.thief_id])
    key = THEFT_KEY + theft.id
    sim.cfg.agreements.max_proposals_per_speaker = 0  # no deals, only talk
    plan = conversation._Plan([witness.id, listener.id], {witness.id: 0, listener.id: 0})
    convo = conversation.Conversation("test", None, [witness.id, listener.id])
    moves = conversation.available_moves(sim, witness, plan, 1, convo)
    move = next(m for m in moves if m.kind == MoveKind.ACCUSE)
    assert move.ref == key and sim.name_of(theft.thief_id) in move.description
    assert "credits from" in accusations.in_words(sim, witness, key)
    # To the thief's face, or in a town without theft, it does not come up.
    plan.present.append(theft.thief_id)
    plan.food[theft.thief_id] = 0
    told = conversation.available_moves(sim, witness, plan, 1, convo)
    assert all(m.kind != MoveKind.ACCUSE for m in told)


# -- the choice --------------------------------------------------------------------------


def score_of(sim: Simulation, c: Citizen) -> Scored:
    options = score_candidates(decision_observation(sim, c))
    return next(s for s in options if s.kind == IntentionKind.STEAL)


def test_need_and_greed_speak_for_it_and_character_against() -> None:
    sim = thieving(baseline=0.0)
    thief, victim = adults(sim, 2)
    alone(sim, [thief, victim])
    give(sim, thief, food=0, money=50)
    p = thief.personality
    p.honesty, p.empathy, p.greed = 0.2, 0.2, 0.8
    thief.needs.hunger = 90.0
    desperate = score_of(sim, thief)
    assert desperate.factors["hunger"] > 1.0 and desperate.factors["money_need"] > 0

    thief.needs.hunger = 10.0
    assert score_of(sim, thief).utility < desperate.utility
    thief.needs.hunger = 90.0
    for trait in ("honesty", "empathy"):
        setattr(p, trait, 0.9)
        assert score_of(sim, thief).utility < desperate.utility
        setattr(p, trait, 0.2)
    thief.relationship(victim.id).affinity = 0.9
    fond = [s for s in score_candidates(decision_observation(sim, thief)) if s.target == victim.id]
    assert all(s.factors["affinity"] < -0.5 for s in fond if s.kind == IntentionKind.STEAL)


def test_nobody_robs_their_own_family() -> None:
    sim = thieving()
    thief, partner = adults(sim, 2)
    alone(sim, [thief, partner])
    marks = lambda: [m.citizen_id for m in decision_observation(sim, thief).crime.marks]  # type: ignore[union-attr]  # noqa: E731
    assert partner.id in marks()
    thief.partner_id, partner.partner_id = partner.id, thief.id
    assert partner.id not in marks()


# -- model minds -----------------------------------------------------------------------------


def tempted(provider: Scripted, **minds: object) -> tuple[Simulation, Citizen, Citizen]:
    """Someone desperate with a model mind next to someone well off."""
    sim = town(provider, model_share=0.0, **minds)
    sim.cfg.crime.enabled = True
    sim.run(NOON)
    sim.minds.kinds = {"steal": sim.minds.kinds["steal"]}
    thief, victim = adults(sim, 2)
    alone(sim, [thief, victim])
    give(sim, thief, food=0, money=20)
    give(sim, victim, food=5, money=1000)
    thief.needs.hunger = 95.0
    thief.mind, thief.mind_seed = "model", 7
    sim.cfg.crime.baseline = 1.0  # tempting whatever their character
    return sim, thief, victim


def think(sim: Simulation, c: Citizen) -> list[Scored]:
    from republic.minds import crime

    view = decision_observation(sim, c)
    return crime.set_aside(sim, c, view, score_candidates(view))


def test_a_model_mind_is_asked_before_anything_is_taken() -> None:
    provider = Scripted(seconds=5.0)
    sim, thief, victim = tempted(provider)
    left = think(sim, thief)
    assert left and all(s.kind != IntentionKind.STEAL for s in left)
    assert is_waiting(sim, thief, "steal")
    assert thief.intention is None and thief.thefts == 0

    request = provider.asked[0]
    text = " ".join([request.question, *request.situation, *(o.text for o in request.options)])
    assert victim.name in text and "leave it" in text
    assert "_" not in text.replace("leave_it", "")  # no names from inside the engine
    assert request.options[0].key == "leave_it"


@pytest.mark.parametrize("steals", [True, False])
def test_the_model_decides_whether_they_steal(steals: bool) -> None:
    provider = Scripted(lambda r: picking(r.options[1 if steals else 0].key)(r))
    sim, thief, _ = tempted(provider)
    think(sim, thief)
    next_tick(sim, 0.05)
    if steals:
        assert thief.intention is not None and thief.intention.kind == IntentionKind.STEAL
        assert thief.recent_decisions[-1].trigger == "steal"
    else:
        assert thief.intention is None
    assert thief.mind_log[-1].decided_by == "model"
    # The thought does not come up again at once.
    asked = len(provider.asked)
    think(sim, thief)
    assert len(provider.asked) == asked


@pytest.mark.parametrize("at_home", [True, False])
def test_robbing_someone_in_person_and_at_home_are_two_options(at_home: bool) -> None:
    def pick(request: MindRequest) -> str:
        option = next(
            o for o in request.options if ("home of" in o.text) == at_home and o.key != "leave_it"
        )
        return picking(option.key)(request)

    provider = Scripted(pick)
    sim, thief, _ = tempted(provider)
    # Someone from another house, whose home the thief knows.
    victim = next(
        o
        for o in sim.state.citizens
        if o.is_adult and o.home_id != thief.home_id and is_house(sim, o.home_id)
    )
    alone(sim, [thief, victim])
    give(sim, victim, food=5, money=1000)
    thief.relationship(victim.id).familiarity = 0.5  # they know where the victim lives
    think(sim, thief)
    keys = [o.key for o in provider.asked[0].options]
    texts = [o.text for o in provider.asked[0].options]
    assert len(keys) == len(set(keys))
    assert any("home of" in t for t in texts) and any(
        victim.name in t and "home" not in t for t in texts
    )
    next_tick(sim, 0.05)
    assert thief.intention is not None and thief.intention.kind == IntentionKind.STEAL
    assert (thief.intention.location_id == victim.home_id) == at_home


def test_only_model_minds_are_asked_about_stealing() -> None:
    config = SimulationConfig(population=16, seed=3)
    config.crime.enabled, config.crime.baseline = True, 0.6
    config.minds.model_share, config.minds.wait = 0.5, True
    sim = Simulation.create(config)
    records = recorded(sim)
    sim.run(4 * DAY)
    asked = {r.citizen_id for r in records if r.trigger.startswith("mind:steal")}
    assert asked and asked <= {c.id for c in sim.state.citizens if c.mind == "model"}
    assert any(c.thefts for c in sim.state.citizens if c.mind == "rules")


# -- whole runs ------------------------------------------------------------------------------


def busy(seed: int = 3, share: float = 0.0, **changes: object) -> SimulationConfig:
    config = SimulationConfig(population=16, seed=seed, invariant_check_interval=1)
    config.crime.enabled, config.crime.baseline = True, 0.8
    config.minds.model_share = share
    for key, value in changes.items():
        setattr(config.minds, key, value)
    return config


def test_the_books_add_up_in_a_thieving_town() -> None:
    sim = Simulation.create(busy())
    sim.run(8 * DAY)
    stats = sim.state.crime.stats
    assert stats.thefts > 10 and 0 < stats.detected < stats.thefts
    assert stats.noticed <= stats.thefts and stats.wrongly_blamed > 0
    assert check_invariants(sim) == []
    metrics = sim.state.metrics_history[-1]
    assert metrics["thefts"] == stats.thefts and metrics["wrongly_blamed"] == stats.wrongly_blamed


def test_old_thefts_leave_the_record_and_peoples_minds() -> None:
    sim = Simulation.create(busy())
    sim.cfg.crime.history_days = 2
    sim.run(6 * DAY)
    state = sim.state.crime
    assert state.stats.archived > 0
    assert min(t.tick for t in state.thefts) >= sim.clock.tick - 3 * DAY
    known = {THEFT_KEY + t.id for t in state.thefts}
    for c in sim.alive:
        assert {k for k in c.beliefs if k.startswith(THEFT_KEY)} <= known


def test_a_saved_town_goes_on_the_same() -> None:
    straight = Simulation.create(busy())
    straight.run(5 * DAY)
    first = Simulation.create(busy())
    first.run(3 * DAY + 7)
    second = Simulation.from_snapshot_json(first.snapshot_json())
    second.run(2 * DAY - 7)
    assert second.digest == straight.digest


def test_a_run_with_model_thieves_can_be_replayed() -> None:
    def slowly(request: object) -> float:
        return 0.004

    original = Simulation.create(busy(share=0.6), provider=Scripted(seconds=slowly))
    original.cfg.conversation.model_turns_per_day = 0
    records = recorded(original)
    for _ in range(4 * DAY):
        original.step()
        if original.state.minds.waiting:
            time.sleep(0.001)
    assert any(r.trigger.startswith("mind:steal") for r in records)
    again = Simulation.create(busy(share=0.6), provider=ReplayCognitionProvider(records))
    again.cfg.conversation.model_turns_per_day = 0
    again.run(4 * DAY)
    assert again.digest == original.digest


def test_settings_for_theft_change_nothing_while_it_is_off() -> None:
    plain, tuned = SimulationConfig(population=15, seed=3), SimulationConfig(population=15, seed=3)
    tuned.crime.baseline, tuned.crime.notice_here = 5.0, 1.0
    a, b = Simulation.create(plain), Simulation.create(tuned)
    a.run(2 * DAY)
    b.run(2 * DAY)
    assert a.digest == b.digest
    assert b.state.crime.stats.thefts == 0


SCRIPT = textwrap.dedent(
    """
    from republic.simulation.config import SimulationConfig
    from republic.simulation.engine import Simulation
    config = SimulationConfig(population=15, seed=3)
    config.crime.enabled, config.crime.baseline = True, 0.6
    config.minds.model_share, config.minds.wait = 0.4, True
    sim = Simulation.create(config)
    sim.run(4 * 96)
    print(sim.digest, sim.state.crime.stats.thefts)
    """
)


def test_theft_does_not_depend_on_the_hash_seed() -> None:
    outputs = [
        subprocess.run(
            [sys.executable, "-c", SCRIPT],
            env={**os.environ, "PYTHONHASHSEED": seed},
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
        for seed in ("0", "12345")
    ]
    assert outputs[0] == outputs[1]
    assert int(outputs[0][1]) > 0


def test_what_someone_believes_is_not_changed_by_better_known_facts() -> None:
    """A planted or mistaken belief stands until something surer comes along."""
    sim = thieving(notice_here=0.0)
    innocent, believer = adults(sim, 4)[2:]
    theft, _ = robbery(sim, innocent, believer)
    key = THEFT_KEY + theft.id
    believe(believer, key, innocent.id, KnowledgeSource.EXPERIENCE, sim.clock.tick, confidence=0.9)
    assert not accusations.learn(sim, believer, theft, theft.thief_id, KnowledgeSource.HEARSAY, 0.3)
    assert belief_value(believer, key) == innocent.id


def test_guard_hours_must_be_in_order() -> None:
    from pydantic import ValidationError

    from republic.simulation.config import CrimeConfig

    with pytest.raises(ValidationError):
        CrimeConfig(guard_start_minute=19 * 60, guard_end_minute=9 * 60)
