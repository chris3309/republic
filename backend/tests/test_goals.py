"""Goals last for days, weigh on decisions, and end by being reached or given up."""

from __future__ import annotations

import json

import pytest

from conftest import make_sim
from republic.agents import goals
from republic.agents.citizen import (
    Activity,
    Citizen,
    Goal,
    GoalKind,
    GoalStatus,
    IntentionKind,
    LifeStage,
)
from republic.agents.observe_choices import decision_observation
from republic.agents.perception import citizen_context
from republic.agents.utility import choose, score_candidates
from republic.economy import market
from republic.economy.founding import daily_ventures
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.housing.market import move_factors
from republic.housing.registry import moving_unit
from republic.housing.registry import tenure as housing_tenure
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe
from republic.simulation.config import GoalsConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants


def give(sim: Simulation, c: Citizen, kind: GoalKind) -> Goal:
    return goals._set_goal(sim, c, kind, {})


def next_morning(sim: Simulation) -> None:
    sim.clock.tick += sim.clock.ticks_per_day
    goals.daily(sim)


def eager(monkeypatch: pytest.MonkeyPatch) -> None:
    """Everyone wants every goal that is open to them."""
    real = goals.appeal
    monkeypatch.setattr(
        goals, "appeal", lambda s, c, k: None if real(s, c, k) is None else {"x": 9.0}
    )


@pytest.fixture
def jobless(sim: Simulation) -> Citizen:
    """An unemployed adult at home at 10:00, rested, fed and holding no goals."""
    sim.clock.tick = sim.clock.ticks_for_minutes(4 * 60)
    c = next(c for c in sim.alive if c.is_adult and c.employer_id is None)
    c.location_id = c.home_id
    c.position = sim.locations[c.home_id].entrance
    c.activity = Activity.IDLE
    c.needs.hunger, c.needs.energy = 20, 90
    sim._build_indexes()
    return c


# -- persistence ---------------------------------------------------------------


def test_a_goal_is_kept_across_days_until_it_ends(sim: Simulation) -> None:
    sim.run(1)
    first = {(c.id, g.kind): g.adopted_tick for c in sim.alive for g in c.goals}
    assert first
    sim.run(sim.clock.ticks_per_day + 1)  # past the next morning's review
    kept = {(c.id, g.kind): g.adopted_tick for c in sim.alive for g in c.goals}
    assert [k for k, tick in kept.items() if tick == 0 and k in first]
    # Whatever is no longer held is on record as reached or given up.
    for c in sim.alive:
        for kind in GoalKind:
            if (c.id, kind) in first and kept.get((c.id, kind)) != 0:
                assert any(g.kind == kind and g.adopted_tick == 0 for g in c.past_goals)


def test_headway_strengthens_commitment_and_standing_still_wears_it_down(
    sim: Simulation, jobless: Citizen
) -> None:
    c = jobless
    goal = give(sim, c, GoalKind.BUILD_SAVINGS)
    begin = goal.commitment
    donor = next(o for o in sim.alive if o.id != c.id and o.balance > 200)
    sim.ledger.transfer(donor.id, c.id, 200, "test")
    next_morning(sim)
    assert goal.commitment > begin and goal.progress > 0
    peak = goal.commitment
    # Losing the money and earning it back is not headway: only a new best counts.
    sim.ledger.transfer(c.id, donor.id, 150, "test")
    next_morning(sim)
    sim.ledger.transfer(donor.id, c.id, 150, "test")
    next_morning(sim)
    assert goal in c.goals and goal.commitment < peak


def test_a_goal_that_goes_nowhere_is_given_up_and_left_alone_for_a_while(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = jobless
    c.beliefs.clear()
    monkeypatch.setattr(
        goals, "appeal", lambda s, o, k: {"x": 9.0} if k == GoalKind.FIND_WORK else None
    )
    goal = give(sim, c, GoalKind.FIND_WORK)
    purpose = c.needs.purpose
    days = 0
    while goal in c.goals:
        next_morning(sim)
        days += 1
        assert days < 30
    assert days >= 3
    assert goal.status == GoalStatus.ABANDONED and c.past_goals[-1] is goal
    assert c.needs.purpose < purpose
    assert sim.log.counts[EventType.GOAL_ABANDONED.value] == 1
    for _ in range(sim.cfg.goals.cooldown_days - 1):
        next_morning(sim)
        assert not c.goals
    next_morning(sim)
    assert [g.kind for g in c.goals] == [GoalKind.FIND_WORK]


def test_patient_people_hold_on_longer(sim: Simulation) -> None:
    patient, fickle = [c for c in sim.alive if c.is_adult][:2]
    lasted = []
    for c, trait in ((patient, 0.9), (fickle, 0.1)):
        c.personality.patience = c.personality.conscientiousness = trait
        goal = give(sim, c, GoalKind.OWN_HOME)
        goal.best_progress = 1.0  # nothing they do counts as headway
        days = 0
        while goal.status == GoalStatus.ACTIVE:
            # A review alone: measure() may see the home they already own.
            goal.target = 2.0
            goals._review(sim, c)
            days += 1
        assert goal.status == GoalStatus.ABANDONED
        lasted.append(days)
    assert lasted[0] > lasted[1]


def test_getting_a_job_is_noticed_at_the_next_decision(sim: Simulation, jobless: Citizen) -> None:
    c = jobless
    goal = give(sim, c, GoalKind.FIND_WORK)
    purpose = c.needs.purpose
    goals.take_stock(sim, c)
    assert goal in c.goals
    biz = sim.open_businesses[0]
    biz.member_ids.append(c.id)
    c.employer_id = biz.id
    goals.take_stock(sim, c)
    assert not c.goals and c.past_goals == [goal]
    assert goal.status == GoalStatus.ACHIEVED and goal.progress == 1.0
    assert goal.resolved_tick == sim.clock.tick
    assert c.needs.purpose > purpose
    assert sim.log.counts[EventType.GOAL_ACHIEVED.value] == 1
    memory = c.memories[-1]
    assert memory.kind == MemoryKind.ACHIEVEMENT and "find a job" in memory.description


# -- which goals people take on ------------------------------------------------


def test_limits_on_how_many_goals_are_held(monkeypatch: pytest.MonkeyPatch) -> None:
    eager(monkeypatch)
    sim = make_sim(goals=GoalsConfig(max_active=3, max_long_term=1))
    c = next(c for c in sim.alive if c.is_adult and c.employer_id is None)
    goals.daily(sim)
    assert len(c.goals) == 3
    assert sum(g.horizon == "long" for g in c.goals) <= 1


def test_goals_follow_from_the_citizens_situation(sim: Simulation, jobless: Citizen) -> None:
    c = jobless
    worker = next(o for o in sim.alive if o.employer_id is not None)
    assert goals.appeal(sim, c, GoalKind.FIND_WORK) is not None
    assert goals.appeal(sim, worker, GoalKind.FIND_WORK) is None
    sim.ledger.produce(c.id, FOOD, 6, "foraging")
    assert goals.appeal(sim, c, GoalKind.SECURE_FOOD) is None
    sim.ledger.consume(c.id, FOOD, c.food, "meal")
    assert goals.appeal(sim, c, GoalKind.SECURE_FOOD) is not None

    def wish() -> float:
        factors = goals.appeal(sim, c, GoalKind.START_BUSINESS)
        assert factors is not None
        return sum(factors.values())

    c.personality.ambition = 0.2
    modest = wish()
    c.personality.ambition = 0.9
    assert wish() > modest
    c.needs.hunger = 95
    assert wish() < modest  # nobody plans a business while starving
    shop = sim.first_business_kind("grocery")
    sim.ledger.transfer(c.id, shop.id, c.balance, "test")
    assert goals.appeal(sim, c, GoalKind.START_BUSINESS) is None  # hopelessly out of reach


def test_minors_only_look_for_friends_and_infants_have_no_goals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sim = make_sim()
    child, infant = sim.state.citizens[:2]
    child.life_stage, infant.life_stage = LifeStage.CHILD, LifeStage.INFANT
    eager(monkeypatch)
    goals.daily(sim)
    assert [g.kind for g in child.goals] == [GoalKind.MAKE_FRIENDS]
    assert infant.goals == []


# -- influence on decisions ----------------------------------------------------


def test_a_goal_adds_a_factor_to_the_options_that_serve_it(
    sim: Simulation, jobless: Citizen
) -> None:
    c = jobless
    farm = sim.first_business_kind("farm")
    believe(c, f"opening:{farm.id}", 1, KnowledgeSource.OBSERVATION, sim.clock.tick)
    before = {(s.kind, s.target): s for s in score_candidates(decision_observation(sim, c))}
    goal = give(sim, c, GoalKind.FIND_WORK)
    scored = score_candidates(decision_observation(sim, c))
    assert {(s.kind, s.target) for s in scored} == set(before)  # no option appears or vanishes
    for s in scored:
        old = before[(s.kind, s.target)]
        if s.kind in (IntentionKind.SEEK_JOB, IntentionKind.READ_BOARD):
            weight = 0.4 if s.kind == IntentionKind.SEEK_JOB else 0.25
            assert s.factors["goal_find_work"] == pytest.approx(weight * goal.commitment)
            assert s.utility == pytest.approx(old.utility + weight * goal.commitment)
        else:
            assert s == old


def test_a_goal_can_change_what_a_citizen_does(sim: Simulation, jobless: Citizen) -> None:
    """The same citizen, moment and random draws: only the goal differs."""
    c = jobless
    farm = sim.first_business_kind("farm")
    believe(c, f"opening:{farm.id}", 1, KnowledgeSource.OBSERVATION, sim.clock.tick)
    rolls = [(i + 0.5) / 200 for i in range(200)]

    def applications() -> int:
        view = decision_observation(sim, c)
        scored = score_candidates(view)
        picks = [choose(view.personality, scored, roll)[0].kind for roll in rolls]
        return picks.count(IntentionKind.SEEK_JOB)

    without = applications()
    give(sim, c, GoalKind.FIND_WORK)
    assert applications() > without
    sim.cfg.goals.influence = 0.0
    assert applications() == without


def test_hunger_and_exhaustion_crowd_out_goals(sim: Simulation, jobless: Citizen) -> None:
    c = jobless
    give(sim, c, GoalKind.MAKE_FRIENDS)
    give(sim, c, GoalKind.SECURE_FOOD)

    def pull(kind: IntentionKind, name: str) -> float:
        scored = score_candidates(decision_observation(sim, c))
        return next(s.factors.get(name, 0.0) for s in scored if s.kind == kind)

    social = pull(IntentionKind.SOCIALIZE, "goal_make_friends")
    food = pull(IntentionKind.BUY_FOOD, "goal_secure_food")
    assert social > 0 and food > 0
    c.needs.hunger = 90
    assert 0 < pull(IntentionKind.SOCIALIZE, "goal_make_friends") < social
    assert pull(IntentionKind.BUY_FOOD, "goal_secure_food") == food
    c.needs.hunger = 100
    assert pull(IntentionKind.SOCIALIZE, "goal_make_friends") == 0
    c.needs.hunger, c.needs.energy = 20, 10
    assert pull(IntentionKind.BUY_FOOD, "goal_secure_food") < food


def test_the_notice_board_serves_a_goal_once_a_day(sim: Simulation, jobless: Citizen) -> None:
    c = jobless
    give(sim, c, GoalKind.FIND_WORK)

    def pulled() -> bool:
        scored = score_candidates(decision_observation(sim, c))
        board = next(s for s in scored if s.kind == IntentionKind.READ_BOARD)
        return "goal_find_work" in board.factors

    assert pulled()
    c.last_board_tick = sim.clock.tick
    sim.clock.tick += 4
    assert not pulled()
    sim.clock.tick += sim.clock.ticks_per_day
    assert pulled()


def test_goals_weigh_on_starting_a_business_and_on_moving_house() -> None:
    sim = make_sim()
    c = next(c for c in sim.alive if c.is_adult and housing_tenure(sim, c).value == "tenant")
    for donor in sim.alive:  # enough for either
        if donor.id != c.id and donor.balance > 0:
            sim.ledger.transfer(donor.id, c.id, donor.balance, "test")
    house = next(p for p in sim.state.housing.properties if p.owner_id != c.id)
    believe(c, f"sale:{house.house_id}", 700, KnowledgeSource.NOTICE_BOARD, 0)
    unit = moving_unit(sim, c)

    def venture_chance() -> float:
        c.venture = None
        daily_ventures(sim)
        assert c.venture_decision is not None
        return c.venture_decision.probability

    plain_venture = venture_chance()
    plain_move = move_factors(sim, c, unit)
    give(sim, c, GoalKind.START_BUSINESS)
    give(sim, c, GoalKind.OWN_HOME)
    assert venture_chance() > plain_venture
    move = move_factors(sim, c, unit)
    assert plain_move is not None and move is not None
    assert move.pop("goal_own_home") > 0
    assert move == plain_move


def test_a_model_is_told_the_goals_and_how_far_along_they_are(
    sim: Simulation, jobless: Citizen
) -> None:
    c = jobless
    give(sim, c, GoalKind.FIND_WORK)
    give(sim, c, GoalKind.START_BUSINESS).commitment = 0.9
    sim.clock.tick += 2 * sim.clock.ticks_per_day
    told = citizen_context(sim, c, []).goals
    assert [t.split(" (")[0] for t in told] == ["Start a business", "Find a job"]
    assert all("% there, held for 2 days)" in t for t in told)


# -- what a citizen can know ---------------------------------------------------


def test_progress_uses_beliefs_not_the_true_world(sim: Simulation, jobless: Citizen) -> None:
    c = jobless
    c.beliefs.clear()
    work = goals.measure(sim, c, GoalKind.FIND_WORK)
    home = goals.measure(sim, c, GoalKind.OWN_HOME)
    for b in sim.open_businesses:
        b.max_employees += 5
        b.open_positions = 5
    for prop in sim.state.housing.properties:
        prop.for_sale, prop.asking_price = True, 1
    assert goals.measure(sim, c, GoalKind.FIND_WORK) == work == 0
    assert goals.measure(sim, c, GoalKind.OWN_HOME) == home
    farm = sim.first_business_kind("farm")
    believe(c, f"opening:{farm.id}", 5, KnowledgeSource.HEARSAY, sim.clock.tick)
    assert goals.measure(sim, c, GoalKind.FIND_WORK) > work
    believe(c, f"closed:{farm.id}", True, KnowledgeSource.OBSERVATION, sim.clock.tick)
    assert goals.measure(sim, c, GoalKind.FIND_WORK) == work


def test_a_failed_purchase_leaves_the_food_goal_open(sim: Simulation, jobless: Citizen) -> None:
    c = jobless
    sim.ledger.consume(c.id, FOOD, c.food, "meal")
    goal = give(sim, c, GoalKind.SECURE_FOOD)
    shop = sim.first_business_kind("grocery")
    sim.ledger.transfer(c.id, shop.id, c.balance, "test")
    assert market.purchase(sim, c, shop, 3) != "ok"
    goals.take_stock(sim, c)
    assert c.goals == [goal] and goal.progress == 0


# -- switches, snapshots, bookkeeping ------------------------------------------


def test_goals_can_be_switched_off() -> None:
    sim = make_sim(goals=GoalsConfig(enabled=False))
    untouched = sim.rng.goals.getstate()
    sim.run(sim.clock.ticks_per_day + 5)
    assert not any(c.goals or c.past_goals for c in sim.state.citizens)
    assert sim.rng.goals.getstate() == untouched
    assert not any(k.startswith("goal_") for k in sim.log.counts)


def test_snapshots_from_before_goals_lasted_still_load(sim: Simulation) -> None:
    sim.run(50)
    data = json.loads(sim.snapshot_json())
    label = {"kind": "explore", "description": "Look around", "priority": 0.3, "horizon": "long"}
    for c in data["citizens"]:
        c["goals"] = [label]
        del c["past_goals"], c["last_board_tick"], c["lessons"]
    del data["goal_stats"], data["config"]["goals"], data["rng"]["streams"]["goals"]
    del data["plan_stats"], data["config"]["planning"], data["rng"]["streams"]["plans"]
    old = Simulation.from_snapshot_json(json.dumps(data))
    assert all(c.goals == [] for c in old.state.citizens)
    old.run(old.clock.ticks_per_day)
    assert any(c.goals for c in old.alive)
    assert check_invariants(old) == []


def test_every_goal_is_accounted_for_over_a_run() -> None:
    sim = make_sim(seed=3, invariant_check_interval=24)
    sim.run(6 * sim.clock.ticks_per_day)
    assert sim.invariant_violations == []
    m = sim.metrics
    assert m["goals_achieved"] > 0 and m["goals_abandoned"] > 0
    assert m["goals_set"] == m["goals_active"] + m["goals_achieved"] + m["goals_abandoned"]
    tipped = [
        f
        for c in sim.alive
        for d in c.recent_decisions
        for cand in d.candidates
        for f in cand.factors
        if f.startswith("goal_")
    ]
    assert tipped
    c = next(c for c in sim.alive if c.goals)
    c.goals.append(c.goals[0].model_copy())
    assert any("two goals of the same kind" in p for p in check_invariants(sim))
