"""Plans spread steps over days, bend when things change, and teach something."""

from __future__ import annotations

import json
from dataclasses import replace
from itertools import pairwise

import pytest
from pydantic import ValidationError

from conftest import make_sim
from republic.agents import goals, planning, plans
from republic.agents.actions import Action, ActionKind
from republic.agents.citizen import (
    Activity,
    Approach,
    Citizen,
    Goal,
    GoalKind,
    GoalStatus,
    IntentionKind,
    LifeStage,
    Plan,
    PlanOutcome,
    StepStatus,
)
from republic.agents.observation import Appointment, CitizenObservation
from republic.agents.observe_choices import decision_observation
from republic.agents.perception import citizen_context
from republic.agents.utility import choose, score_candidates
from republic.economy import market
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource
from republic.memory.store import believe
from republic.simulation.config import PlanningConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants

DAY = 96


def give(sim: Simulation, c: Citizen, kind: GoalKind) -> Goal:
    return goals._set_goal(sim, c, kind, {})


def look(sim: Simulation, c: Citizen) -> CitizenObservation:
    """What the engine does right before a citizen decides."""
    goals.take_stock(sim, c)
    return plans.look_ahead(sim, c, decision_observation(sim, c))


def insist(monkeypatch: pytest.MonkeyPatch, *approaches: Approach) -> None:
    """Everyone settles on the first of these that is open to them."""

    def pick(
        options: list[planning.Option], temperature: float, roll: float
    ) -> planning.Option | None:
        return next((o for a in approaches for o in options if o.approach == a), None)

    monkeypatch.setattr(planning, "choose_approach", pick)


def plan_of(goal: Goal) -> Plan:
    assert goal.plan is not None
    return goal.plan


def tell_of_opening(sim: Simulation, c: Citizen, kind: str = "farm") -> str:
    biz = sim.first_business_kind(kind)
    believe(c, f"opening:{biz.id}", 1, KnowledgeSource.OBSERVATION, sim.clock.tick)
    return biz.id


def employ(sim: Simulation, c: Citizen, kind: str = "farm") -> str:
    biz = sim.first_business_kind(kind)
    biz.member_ids.append(c.id)
    c.employer_id = biz.id
    return biz.id


@pytest.fixture
def jobless(sim: Simulation) -> Citizen:
    """An unemployed adult at home at 06:00, rested, fed, with no goals and
    nothing heard about openings. Plans five days ahead."""
    c = next(c for c in sim.alive if c.is_adult and c.employer_id is None)
    c.location_id = c.home_id
    c.position = sim.locations[c.home_id].entrance
    c.activity = Activity.IDLE
    c.needs.hunger, c.needs.energy = 20, 90
    c.personality.patience = c.personality.conscientiousness = 0.6
    c.beliefs = {k: b for k, b in c.beliefs.items() if not k.startswith("opening:")}
    sim._build_indexes()
    return c


# -- making a plan -------------------------------------------------------------


def test_a_plan_spreads_its_steps_over_several_days(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    insist(monkeypatch, Approach.WATCH_BOARD)
    goal = give(sim, jobless, GoalKind.FIND_WORK)
    look(sim, jobless)
    plan = plan_of(goal)
    assert [s.from_tick // DAY for s in plan.steps] == [0, 1, 2, 3, 4]
    assert all(s.status == StepStatus.PLANNED and s.to_tick > s.from_tick for s in plan.steps)
    assert sim.log.counts[EventType.PLAN_MADE.value] == 1
    # It is kept, not made afresh at the next decision or the next morning.
    sim.clock.tick += 1
    look(sim, jobless)
    assert goal.plan is plan


def test_patient_conscientious_people_plan_further_ahead(jobless: Citizen) -> None:
    p = jobless.personality
    p.patience = p.conscientiousness = 0.0
    assert planning.days_ahead(p, 2, 7) == 2  # type: ignore[arg-type]
    p.patience = p.conscientiousness = 1.0
    assert planning.days_ahead(p, 2, 7) == 7  # type: ignore[arg-type]


def test_steps_fit_around_shifts_promises_and_other_plans(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = jobless
    employ(sim, c)  # the farm: 07:00 to 15:00
    sim.ledger.consume(c.id, FOOD, c.food, "meal")
    insist(monkeypatch, Approach.FORAGE, Approach.MEET_IN_PARK)
    give(sim, c, GoalKind.SECURE_FOOD).commitment = 0.9
    give(sim, c, GoalKind.MAKE_FRIENDS)
    view = decision_observation(sim, c)
    evening = planning.tick_at(view.clock, 0, 18 * 60)
    promised = Appointment(
        id="t1",
        location_id=view.square_id,
        other_id="x",
        window_start=evening,
        window_end=evening + 4,
        owe=True,
        meeting=True,
        missing_goods=False,
        affinity=0.0,
        trust=0.5,
        worth=0,
    )
    plans.look_ahead(sim, c, replace(view, appointments=(promised,)))
    steps = [s for g in c.goals for s in plan_of(g).steps]
    assert len(steps) >= 4
    for s in steps:
        minute = (s.from_tick % DAY) * 15 + 6 * 60
        assert minute >= 15 * 60  # after the shift
        assert s.to_tick <= evening or s.from_tick >= evening + 4
    spans = sorted((s.from_tick, s.to_tick) for s in steps)
    assert all(a[1] <= b[0] for a, b in pairwise(spans))


def test_approaches_follow_from_beliefs_not_from_the_true_world(
    sim: Simulation, jobless: Citizen
) -> None:
    c = jobless
    goal = give(sim, c, GoalKind.FIND_WORK)

    def open_to_them() -> list[Approach]:
        view, outlook = decision_observation(sim, c), plans.outlook(sim, c, goal)
        return [o.approach for o in planning.options(view, goal.kind, outlook, 5)]

    assert open_to_them() == [Approach.WATCH_BOARD, Approach.ASK_AROUND]
    for b in sim.open_businesses:  # real openings nobody told them about
        b.max_employees += 5
        b.open_positions = 5
    assert open_to_them() == [Approach.WATCH_BOARD, Approach.ASK_AROUND]
    farm = tell_of_opening(sim, c)
    assert open_to_them() == [Approach.ASK_FOR_WORK]
    believe(c, f"closed:{farm}", True, KnowledgeSource.HEARSAY, sim.clock.tick)
    assert open_to_them() == [Approach.WATCH_BOARD, Approach.ASK_AROUND]


def test_taking_it_as_it_comes_is_a_choice(sim: Simulation, jobless: Citizen) -> None:
    dull = planning.Option(Approach.FORAGE, {"x": -5.0})
    good = planning.Option(Approach.STOCK_UP, {"x": 5.0})
    for roll in (0.01, 0.5, 0.99):
        assert planning.choose_approach([dull], 0.15, roll) is None
        assert planning.choose_approach([dull, good], 0.15, roll) is good
    # Having decided against a plan, they do not reconsider until tomorrow.
    c = jobless
    c.personality.conscientiousness = 0.0
    goal = give(sim, c, GoalKind.FIND_WORK)
    c.lessons = {f"find_work:{a.value}": -1.0 for a in Approach}
    look(sim, c)
    assert goal.plan is None
    drawn = sim.rng.plans.getstate()
    sim.clock.tick += 8
    look(sim, c)
    assert sim.rng.plans.getstate() == drawn
    sim.clock.tick += DAY
    look(sim, c)
    assert sim.rng.plans.getstate() != drawn


def test_a_full_week_leaves_no_room_for_a_plan(sim: Simulation, jobless: Citizen) -> None:
    view = decision_observation(sim, jobless)
    goal = give(sim, jobless, GoalKind.MAKE_FRIENDS)
    outlook = plans.outlook(sim, jobless, goal)
    everything = [(0, 30 * DAY)]
    assert planning.steps(view, goal.kind, Approach.MEET_IN_PARK, outlook, 5, everything) == []


def test_savers_can_tell_when_they_will_have_the_money(sim: Simulation, jobless: Citizen) -> None:
    c = jobless
    goal = give(sim, c, GoalKind.BUILD_SAVINGS)
    outlook = replace(plans.outlook(sim, c, goal), missing=1000, daily_pay=300, daily_costs=100)

    def arrival(o: planning.Prospects) -> int | None:
        view = decision_observation(sim, c)
        return planning.expected_arrival(view, goal.kind, Approach.WORK_SHIFTS, o)

    assert arrival(outlook) == 5 * DAY
    assert arrival(replace(outlook, daily_pay=100)) is None  # never, at this rate


# -- what a plan does to choices -----------------------------------------------


def test_a_due_step_pulls_and_the_goal_waits_its_turn(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = jobless
    insist(monkeypatch, Approach.WATCH_BOARD)
    goal = give(sim, c, GoalKind.FIND_WORK)
    before = {(s.kind, s.target) for s in score_candidates(decision_observation(sim, c))}

    def board() -> dict[str, float]:
        scored = score_candidates(look(sim, c))
        assert {(s.kind, s.target) for s in scored} == before  # nothing appears or vanishes
        return next(s for s in scored if s.kind == IntentionKind.READ_BOARD).factors

    early = board()  # 06:00; the step is due from 08:00
    assert plan_of(goal).steps[0].from_tick == 8
    assert "plan_find_work" not in early
    assert early["goal_find_work"] == pytest.approx(0.25 * goal.commitment * 0.5)
    sim.clock.tick = 8
    due = board()
    assert due["goal_find_work"] == pytest.approx(0.25 * goal.commitment)
    discipline = 0.5 + c.personality.conscientiousness
    assert due["plan_find_work"] == pytest.approx(0.8 * goal.commitment * discipline)
    c.needs.hunger = 100  # hunger crowds plans out like everything else
    hungry = score_candidates(look(sim, c))
    assert not any("plan_find_work" in s.factors for s in hungry)


def test_a_due_step_can_change_what_a_citizen_does(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same citizen, moment and random draws: only the plan differs."""
    c = jobless
    insist(monkeypatch, Approach.WATCH_BOARD)
    give(sim, c, GoalKind.FIND_WORK)
    look(sim, c)
    sim.clock.tick = 8

    def visits_to_the_board() -> int:
        view = look(sim, c)
        scored = score_candidates(view)
        rolls = [(i + 0.5) / 200 for i in range(200)]
        picks = [choose(view.personality, scored, roll)[0].kind for roll in rolls]
        return picks.count(IntentionKind.READ_BOARD)

    planned = visits_to_the_board()
    sim.cfg.planning.influence = 0.0
    assert planned > visits_to_the_board()


def test_a_model_is_told_the_plan_and_the_next_step(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    insist(monkeypatch, Approach.WATCH_BOARD)
    give(sim, jobless, GoalKind.FIND_WORK)
    look(sim, jobless)
    told = citizen_context(sim, jobless, []).goals[0]
    assert "plan: keep an eye on the notice board" in told
    assert told.endswith("next step: read the notice board later today")


# -- keeping to it, or not -----------------------------------------------------


def test_doing_a_step_ticks_it_off_but_an_empty_shop_does_not(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = jobless
    sim.ledger.consume(c.id, FOOD, c.food, "meal")
    insist(monkeypatch, Approach.STOCK_UP)
    goal = give(sim, c, GoalKind.SECURE_FOOD)
    look(sim, c)
    first = plan_of(goal).steps[0]
    shop = sim.first_business_kind("grocery")
    assert first.target == shop.id
    monkeypatch.setattr(sim, "is_staffed", lambda b: True)
    c.location_id, c.position = shop.location_id, sim.locations[shop.location_id].entrance
    stock = shop.inventory[FOOD]
    sim.ledger.consume(shop.id, FOOD, stock, "spoilage")
    buy = Action(citizen_id=c.id, kind=ActionKind.BUY, business_id=shop.id, quantity=1)
    sim._apply([buy])
    assert first.status == StepStatus.PLANNED
    sim.ledger.produce(shop.id, FOOD, 5, "farming")
    sim._apply([buy])
    assert first.status == StepStatus.DONE
    assert sim.state.plan_stats.steps_done == 1


def test_applying_elsewhere_does_not_count(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    insist(monkeypatch, Approach.ASK_FOR_WORK)
    farm = tell_of_opening(sim, jobless)
    goal = give(sim, jobless, GoalKind.FIND_WORK)
    look(sim, jobless)
    step = plan_of(goal).steps[0]
    plans.did(sim, jobless, IntentionKind.SEEK_JOB, "somewhere-else")
    assert step.status == StepStatus.PLANNED
    plans.did(sim, jobless, IntentionKind.SEEK_JOB, farm)
    assert step.status == StepStatus.DONE


def test_a_missed_step_is_put_off_once(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = jobless
    insist(monkeypatch, Approach.MEET_IN_PARK)
    goal = give(sim, c, GoalKind.MAKE_FRIENDS)
    look(sim, c)
    plan = plan_of(goal)
    assert [s.from_tick // DAY for s in plan.steps] == [0, 2, 4]
    sim.clock.tick = DAY
    look(sim, c)
    assert [(s.from_tick // DAY, s.status, s.moved) for s in plan.steps] == [
        (0, StepStatus.MISSED, False),
        (1, StepStatus.PLANNED, True),
        (2, StepStatus.PLANNED, False),
        (4, StepStatus.PLANNED, False),
    ]
    sim.clock.tick = 2 * DAY
    look(sim, c)
    assert [s.status for s in plan.steps].count(StepStatus.MISSED) == 2
    assert len(plan.steps) == 4  # not put off a second time
    assert sim.state.plan_stats.steps_missed == 2


# -- when things change --------------------------------------------------------


def test_news_of_an_opening_turns_watching_into_asking(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    insist(monkeypatch, Approach.ASK_FOR_WORK, Approach.WATCH_BOARD)
    goal = give(sim, jobless, GoalKind.FIND_WORK)
    look(sim, jobless)
    assert plan_of(goal).approach == Approach.WATCH_BOARD
    farm = tell_of_opening(sim, jobless)
    sim.clock.tick += 4
    look(sim, jobless)
    assert plan_of(goal).approach == Approach.ASK_FOR_WORK
    assert plan_of(goal).steps[0].target == farm
    assert [(t.approach, t.outcome) for t in goal.tried] == [
        (Approach.WATCH_BOARD, PlanOutcome.WORKED)
    ]


def test_a_filled_opening_is_dropped_without_a_lesson(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    insist(monkeypatch, Approach.ASK_FOR_WORK)
    farm = tell_of_opening(sim, jobless)
    goal = give(sim, jobless, GoalKind.FIND_WORK)
    look(sim, jobless)
    believe(jobless, f"opening:{farm}", 0, KnowledgeSource.OBSERVATION, sim.clock.tick)
    look(sim, jobless)
    assert goal.plan is None
    assert goal.tried[-1].outcome == PlanOutcome.OVERTAKEN
    assert jobless.lessons == {}


def test_losing_the_job_ends_a_plan_to_work(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = jobless
    farm = employ(sim, c)
    insist(monkeypatch, Approach.WORK_SHIFTS)
    goal = give(sim, c, GoalKind.BUILD_SAVINGS)
    look(sim, c)
    assert all(s.target == farm for s in plan_of(goal).steps)
    market.separate(sim, c, sim.businesses[farm], EventType.LAID_OFF, "test")
    look(sim, c)
    assert goal.plan is None and goal.tried[-1].outcome == PlanOutcome.OVERTAKEN


def test_a_new_job_moves_steps_that_no_longer_fit(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = jobless
    sim.ledger.consume(c.id, FOOD, c.food, "meal")
    insist(monkeypatch, Approach.FORAGE)
    goal = give(sim, c, GoalKind.SECURE_FOOD)
    look(sim, c)
    mornings = [s for s in plan_of(goal).steps if s.status == StepStatus.PLANNED]
    employ(sim, c)
    look(sim, c)
    assert all(s.status == StepStatus.DROPPED for s in mornings)
    ahead = [s for s in plan_of(goal).steps if s.status == StepStatus.PLANNED]
    assert ahead and all((s.from_tick % DAY) * 15 + 6 * 60 >= 15 * 60 for s in ahead)


# -- learning ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("done", "gained", "outcome", "lesson"),
    [
        (True, 0.2, PlanOutcome.WORKED, 0.5),
        (True, 0.0, PlanOutcome.NO_HEADWAY, -0.5),
        (False, 0.2, PlanOutcome.NOT_FOLLOWED, -0.25),
    ],
)
def test_how_a_plan_went_changes_what_they_try_next(
    sim: Simulation,
    jobless: Citizen,
    monkeypatch: pytest.MonkeyPatch,
    done: bool,
    gained: float,
    outcome: PlanOutcome,
    lesson: float,
) -> None:
    c = jobless
    insist(monkeypatch, Approach.MEET_IN_PARK)
    goal = give(sim, c, GoalKind.MAKE_FRIENDS)
    look(sim, c)
    plan = plan_of(goal)
    goal.progress = plan.start_progress + gained
    for step in plan.steps:
        step.status = StepStatus.DONE if done else StepStatus.MISSED
    plans.end(sim, c, goal)
    assert goal.plan is None and goal.tried[-1].outcome == outcome
    assert c.lessons == {"make_friends:meet_in_park": lesson}
    assert "look for company in the park" in c.memories[-1].description
    options = planning.options(
        decision_observation(sim, c), goal.kind, plans.outlook(sim, c, goal), 5
    )
    factor = {o.approach: o.factors["experience"] for o in options}
    assert factor[Approach.MEET_IN_PARK] == pytest.approx(0.4 * lesson)
    assert factor[Approach.MEET_AT_SQUARE] == 0


def test_a_plan_ends_with_its_goal(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = jobless
    insist(monkeypatch, Approach.WATCH_BOARD)
    goal = give(sim, c, GoalKind.FIND_WORK)
    look(sim, c)
    plans.did(sim, c, IntentionKind.READ_BOARD)
    employ(sim, c)
    look(sim, c)
    assert goal.status == GoalStatus.ACHIEVED and goal.plan is None
    assert goal.tried[-1].outcome == PlanOutcome.WORKED


def test_people_give_a_plan_time_to_work(
    sim: Simulation, jobless: Citizen, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = jobless
    insist(monkeypatch, Approach.WATCH_BOARD)
    goal = give(sim, c, GoalKind.FIND_WORK)
    look(sim, c)
    start = goal.commitment
    goals._review(sim, c)
    with_plan = start - goal.commitment
    goal.commitment = start
    for step in plan_of(goal).steps[:2]:
        step.status = StepStatus.MISSED  # not much of a plan if nobody follows it
    goals._review(sim, c)
    assert with_plan == pytest.approx((start - goal.commitment) / 2, abs=1e-3)


# -- who plans, switches, snapshots, bookkeeping -------------------------------


def test_children_do_not_plan_ahead(sim: Simulation, jobless: Citizen) -> None:
    goal = give(sim, jobless, GoalKind.MAKE_FRIENDS)
    jobless.life_stage = LifeStage.CHILD
    look(sim, jobless)
    assert goal.plan is None


def test_planning_can_be_switched_off() -> None:
    sim = make_sim(planning=PlanningConfig(enabled=False))
    untouched = sim.rng.plans.getstate()
    sim.run(DAY + 5)
    assert any(c.goals for c in sim.alive)
    assert not any(g.plan or g.tried for c in sim.state.citizens for g in c.goals)
    assert sim.rng.plans.getstate() == untouched
    assert not any(k.startswith("plan_") for k in sim.log.counts)
    with pytest.raises(ValidationError):
        PlanningConfig(min_days=5, max_days=3)


def test_a_run_resumed_in_the_middle_of_plans_goes_the_same_way(sim: Simulation) -> None:
    sim.run(DAY + 30)
    assert any(g.plan for c in sim.alive for g in c.goals)
    resumed = Simulation.from_snapshot_json(sim.snapshot_json())
    sim.run(DAY)
    resumed.run(DAY)
    assert resumed.digest == sim.digest


def test_snapshots_from_before_plans_still_load(sim: Simulation) -> None:
    sim.run(30)
    data = json.loads(sim.snapshot_json())
    for c in data["citizens"]:
        del c["lessons"]
        for g in c["goals"] + c["past_goals"]:
            del g["plan"], g["tried"], g["next_planning_tick"]
    del data["plan_stats"], data["config"]["planning"], data["rng"]["streams"]["plans"]
    old = Simulation.from_snapshot_json(json.dumps(data))
    old.run(DAY)
    assert any(g.plan for c in old.alive for g in c.goals)
    assert check_invariants(old) == []


def test_every_plan_is_accounted_for_over_a_run() -> None:
    sim = make_sim(seed=3, invariant_check_interval=24)
    sim.run(6 * DAY)
    assert sim.invariant_violations == []
    m = sim.metrics
    assert m["plans_worked"] > 0 and m["plans_no_headway"] > 0
    assert m["plan_steps_done"] > m["plan_steps_missed"] > 0
    assert any(c.lessons for c in sim.alive)
    days = [
        len({s.from_tick // DAY for s in g.plan.steps})
        for c in sim.alive
        for g in c.goals
        if g.plan
    ]
    assert max(days) >= 3
    plan = next(g.plan for c in sim.alive for g in c.goals if g.plan)
    ahead = next(s for s in plan.steps if s.status == StepStatus.PLANNED)
    ahead.kind = IntentionKind.FORAGE
    plan.steps.append(ahead.model_copy())
    assert any("two things for the same time" in p for p in check_invariants(sim))
