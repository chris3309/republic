"""Plans citizens follow for several days: making them, keeping to them,
adjusting them, and learning from how they went.

- Whenever a citizen is about to decide what to do, they first look at their
  plans. Steps whose day has passed were missed and are put off once; steps
  that stopped making sense (the job is gone, the shop has closed) are dropped.
- A plan ends when it has served its purpose or has no steps left. Whether it
  got them anywhere changes what they think of that approach, and they work
  out what to try next.
- Doing what a step says counts, whatever made them do it. A plan never makes
  a choice: a step that is due adds a factor to an option they already have
  (agents/goal_choices.py).

How approaches are compared and spread over the days is in agents/planning.py.
Rules and numbers: docs/SIMULATION_RULES.md §14. Draws use the `plans` stream.
"""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from republic.agents import planning
from republic.agents.citizen import (
    Approach,
    Citizen,
    Goal,
    GoalKind,
    GoalStatus,
    IntentionKind,
    LifeStage,
    Plan,
    PlanOutcome,
    PlanStep,
    StepStatus,
    TriedPlan,
)
from republic.agents.goal_choices import in_a_sentence
from republic.agents.goal_measures import business_cost, home_cost
from republic.agents.knowledge import expected_daily_food_cost, expected_wage
from republic.agents.observation import CitizenObservation
from republic.agents.observe_choices import decision_observation, held_goals
from republic.agents.utility import is_night
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.minds.assignment import uses_model
from republic.minds.desk import decide_later
from republic.minds.models import DecidedBy

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

NO_PLAN = "none"  # what a model mind can answer besides an approach
PLANNERS = (LifeStage.ADOLESCENT, LifeStage.ADULT)
HEADWAY = 0.005  # smaller gains in progress do not count as getting anywhere

# What a plan teaches about its approach. One that was never put to the test
# because the world moved on teaches nothing.
LESSON = {PlanOutcome.WORKED: 1.0, PlanOutcome.NO_HEADWAY: -1.0, PlanOutcome.NOT_FOLLOWED: -0.5}
IN_HINDSIGHT = {
    PlanOutcome.WORKED: "It helped.",
    PlanOutcome.NO_HEADWAY: "It got me nowhere.",
    PlanOutcome.NOT_FOLLOWED: "I never got round to it.",
}
HOW_IT_WENT = {
    PlanOutcome.WORKED: "got them somewhere",
    PlanOutcome.NO_HEADWAY: "got them nowhere",
    PlanOutcome.NOT_FOLLOWED: "came to nothing: they never got round to it",
    PlanOutcome.OVERTAKEN: "was overtaken by events",
}


# -- the engine's entry points -------------------------------------------------


def look_ahead(sim: Simulation, c: Citizen, view: CitizenObservation) -> CitizenObservation:
    """Before a decision: follow up the plans they have and make missing ones.
    Returns the view with whatever is due now."""
    if not sim.cfg.planning.enabled or not c.goals or c.life_stage not in PLANNERS:
        return view
    if is_night(view.clock.minute_of_day):
        return view
    for goal in list(c.goals):
        if goal.plan is not None:
            _follow_up(sim, c, view, goal, goal.plan)
    # What matters most to them gets the first pick of the days.
    for goal in sorted(c.goals, key=lambda g: -g.commitment):
        if goal.plan is None and sim.clock.tick >= goal.next_planning_tick:
            _make(sim, c, view, goal)
    return replace(view, goals=held_goals(sim, c))


def did(sim: Simulation, c: Citizen, kind: IntentionKind, target: str | None = None) -> None:
    """The citizen just did something: does it tick off a step for today?"""
    midnight = _midnight(sim)
    for goal in c.goals:
        if goal.plan is None:
            continue
        for step in goal.plan.steps:
            if (
                step.status == StepStatus.PLANNED
                and step.kind == kind
                and midnight <= step.from_tick < midnight + sim.clock.ticks_per_day
                # Any shop will do for buying food; elsewhere the place matters.
                and (kind == IntentionKind.BUY_FOOD or step.target in (None, target))
            ):
                step.status = StepStatus.DONE
                sim.state.plan_stats.steps_done += 1
    if c.day_plan is not None and c.day_plan.day == sim.clock.day:
        if kind == IntentionKind.VISIT and c.intention is not None:
            target = c.intention.target_citizen_id
        for item in c.day_plan.items:
            anywhere = kind == IntentionKind.BUY_FOOD
            if item.kind == kind and (anywhere or item.target in (None, target)):
                item.done = True


def on_track(sim: Simulation, goal: Goal) -> bool:
    """They have a plan with steps ahead and have mostly kept to it so far."""
    if goal.plan is None or not sim.cfg.planning.enabled:
        return False
    ahead = _count(goal.plan, StepStatus.PLANNED)
    return ahead > 0 and _count(goal.plan, StepStatus.DONE) >= _count(goal.plan, StepStatus.MISSED)


def end(sim: Simulation, c: Citizen, goal: Goal, outcome: PlanOutcome | None = None) -> None:
    """Close the plan for a goal and learn from it. Without a given outcome,
    it is judged by what they did and how far it got them."""
    plan = goal.plan
    if plan is None:
        return
    if outcome is None:
        outcome = _judge(goal, plan)
    goal.plan = None
    goal.tried.append(
        TriedPlan(
            approach=plan.approach,
            description=plan.description,
            made_tick=plan.made_tick,
            ended_tick=sim.clock.tick,
            outcome=outcome,
            steps_done=_count(plan, StepStatus.DONE),
            steps_missed=_count(plan, StepStatus.MISSED),
        )
    )
    del goal.tried[: -sim.cfg.planning.history_kept]
    ended = sim.state.plan_stats.ended
    ended[outcome.value] = ended.get(outcome.value, 0) + 1
    ev = sim.emit(
        EventType.PLAN_ENDED,
        f"{c.name}'s plan to {in_a_sentence(goal.description)} {HOW_IT_WENT[outcome]} "
        f"({plan.description}).",
        [c.id],
        c.location_id,
        data={"goal": goal.kind.value, "approach": plan.approach.value, "outcome": outcome.value},
        importance=0.1,
    )
    if outcome not in LESSON:
        return
    key = _lesson(goal.kind, plan.approach)
    before = c.lessons.get(key, 0.0)
    c.lessons[key] = round(before + sim.cfg.planning.learning_rate * (LESSON[outcome] - before), 4)
    remember(
        c,
        sim.clock.tick,
        MemoryKind.EPISODIC,
        f"I set out to {plan.description} to {in_a_sentence(goal.description)}. "
        + IN_HINDSIGHT[outcome],
        0.25,
        0.2 if outcome == PlanOutcome.WORKED else -0.2,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["plan", goal.kind.value],
        capacity=sim.cfg.memory.capacity,
    )


# -- making a plan -------------------------------------------------------------


def outlook(sim: Simulation, c: Citizen, goal: Goal) -> planning.Prospects:
    """What the goal still takes and what each day brings, as they see it."""
    if goal.kind == GoalKind.OWN_HOME:
        missing = home_cost(sim, c) - c.balance
    elif goal.kind == GoalKind.START_BUSINESS:
        missing = business_cost(sim, c) - c.balance
    else:
        missing = goal.target - goal.current
    pay = 0
    if c.employer_id is not None:
        job = sim.businesses[c.employer_id]
        hours = job.shift_end_minute - job.shift_start_minute
        pay = expected_wage(sim, c, job.id) * sim.clock.ticks_for_minutes(hours)
    known = [r for r in c.relationships.values() if r.familiarity > 0]
    return planning.Prospects(
        missing=missing,
        daily_pay=pay,
        daily_costs=expected_daily_food_cost(sim, c),
        acquaintances=len(known),
        knows_house=any(
            key.startswith("sale:") and not isinstance(b.value, str) and b.value > 0
            for key, b in c.beliefs.items()
        ),
        seeks_work=any(g.kind == GoalKind.FIND_WORK for g in c.goals),
        lessons={a: c.lessons.get(_lesson(goal.kind, a), 0.0) for a in Approach},
    )


def _busy(c: Citizen, view: CitizenObservation) -> list[planning.Window]:
    """Promised meetings and handovers, and the steps of every plan they have."""
    taken = [(t.window_start, t.window_end) for t in view.appointments]
    for goal in c.goals:
        if goal.plan is not None:
            taken.extend(
                (s.from_tick, s.to_tick)
                for s in goal.plan.steps
                if s.status == StepStatus.PLANNED and s.kind != IntentionKind.WORK
            )
    return taken


def _make(sim: Simulation, c: Citizen, view: CitizenObservation, goal: Goal) -> None:
    cfg = sim.cfg.planning
    # Whatever they decide, they sleep on it before thinking it over again.
    goal.next_planning_tick = _midnight(sim) + sim.clock.ticks_per_day
    options = ways(sim, c, view, goal)
    if not options:
        return
    roll = sim.rng.plans.random()
    choice = planning.choose_approach(options, cfg.choice_temperature, roll)
    if uses_model(sim, c):  # minds/aims.py carries on from here
        rule = choice.approach.value if choice is not None else NO_PLAN
        decide_later(sim, c, "approach", rule, {"goal": goal.kind.value})
    elif choice is not None:
        _follow(sim, c, view, goal, choice)


def ways(
    sim: Simulation, c: Citizen, view: CitizenObservation, goal: Goal
) -> list[planning.Option]:
    """The approaches to this goal that are open to them."""
    cfg = sim.cfg.planning
    days = planning.days_ahead(view.personality, cfg.min_days, cfg.max_days)
    return planning.options(view, goal.kind, outlook(sim, c, goal), days)


def days_for(
    sim: Simulation, c: Citizen, view: CitizenObservation, goal: Goal, way: planning.Option
) -> list[PlanStep]:
    """When they would do what, going about it this way. Empty: no time for it."""
    cfg = sim.cfg.planning
    days = planning.days_ahead(view.personality, cfg.min_days, cfg.max_days)
    prospects = outlook(sim, c, goal)
    return planning.steps(view, goal.kind, way.approach, prospects, days, _busy(c, view))


def made_up_mind(sim: Simulation, c: Citizen, goal_kind: str, choice: str, by: DecidedBy) -> bool:
    """A model mind knows how to go about a goal, or leaves it for today."""
    goal = next((g for g in c.goals if g.kind == goal_kind), None)
    if goal is None or goal.plan is not None:
        return False
    if choice == NO_PLAN:
        return True
    view = decision_observation(sim, c)
    way = next((w for w in ways(sim, c, view, goal) if w.approach == choice), None)
    return way is not None and _follow(sim, c, view, goal, way, by)


def _follow(
    sim: Simulation,
    c: Citizen,
    view: CitizenObservation,
    goal: Goal,
    choice: planning.Option,
    by: DecidedBy = "rules",
) -> bool:
    """Spread the approach over the days ahead. False if there is no time for it."""
    cfg = sim.cfg.planning
    days = planning.days_ahead(view.personality, cfg.min_days, cfg.max_days)
    prospects = outlook(sim, c, goal)
    steps = days_for(sim, c, view, goal, choice)
    if not steps:
        return False
    method = planning.METHODS[choice.approach]
    goal.plan = Plan(
        approach=choice.approach,
        description=method.description,
        made_tick=sim.clock.tick,
        until_tick=_midnight(sim) + days * sim.clock.ticks_per_day,
        start_progress=goal.progress,
        steps=steps,
        expected_tick=planning.expected_arrival(view, goal.kind, choice.approach, prospects),
        factors={k: round(v, 4) for k, v in choice.factors.items()},
        decided_by=by,
    )
    made = sim.state.plan_stats.made
    made[choice.approach.value] = made.get(choice.approach.value, 0) + 1
    count = f"{len(steps)} step{'s' if len(steps) != 1 else ''}"
    last_day = (steps[-1].from_tick - _midnight(sim)) // sim.clock.ticks_per_day
    when = "today" if last_day == 0 else f"over {last_day + 1} days"
    sim.emit(
        EventType.PLAN_MADE,
        f"{c.name} made a plan to {in_a_sentence(goal.description)}: "
        f"{method.description} ({count} {when}).",
        [c.id],
        c.location_id,
        data={"goal": goal.kind.value, "approach": choice.approach.value, "steps": len(steps)},
        importance=0.1,
    )
    return True


# -- following up --------------------------------------------------------------


def _follow_up(
    sim: Simulation, c: Citizen, view: CitizenObservation, goal: Goal, plan: Plan
) -> None:
    prospects = outlook(sim, c, goal)
    if planning.served_its_purpose(view, plan.approach, prospects):
        end(sim, c, goal, PlanOutcome.WORKED)
        goal.next_planning_tick = sim.clock.tick  # straight on to the next thing
        return
    days_left = max(1, (plan.until_tick - sim.clock.tick) // sim.clock.ticks_per_day)
    sensible = planning.promise(view, goal.kind, plan.approach, prospects, days_left) is not None
    today = _midnight(sim)
    for step in [s for s in plan.steps if s.status == StepStatus.PLANNED]:
        if step.from_tick < today:
            step.status = StepStatus.MISSED
            sim.state.plan_stats.steps_missed += 1
        elif not sensible or not planning.still_possible(view, step):
            step.status = StepStatus.DROPPED
            continue
        elif _clashes_with_shift(sim, view, step):
            step.status = StepStatus.DROPPED
        else:
            continue
        if sensible and planning.still_possible(view, step):
            _put_off(sim, c, view, plan, step)
    if _count(plan, StepStatus.PLANNED) == 0:
        end(sim, c, goal)
        goal.next_planning_tick = sim.clock.tick


def _put_off(
    sim: Simulation, c: Citizen, view: CitizenObservation, plan: Plan, step: PlanStep
) -> None:
    """Move a step to the next day of the plan that has room for it. Shifts
    cannot be moved, and nothing is put off twice."""
    if step.moved or step.kind == IntentionKind.WORK:
        return
    method = planning.METHODS[plan.approach]
    today = _midnight(sim)
    per_day = sim.clock.ticks_per_day
    opening = next(((s.opens, s.closes) for s in view.shops if s.id == step.target), None)
    for day in range((plan.until_tick - today) // per_day):
        start = today + day * per_day
        if any(
            s.status != StepStatus.MISSED and start <= s.from_tick < start + per_day
            for s in plan.steps
        ):
            continue
        slot = planning.find_slot(view, method, day, _busy(c, view), opening)
        if slot is not None:
            later = step.model_copy(
                update={
                    "from_tick": slot[0],
                    "to_tick": slot[1],
                    "status": StepStatus.PLANNED,
                    "moved": True,
                }
            )
            plan.steps = sorted([*plan.steps, later], key=lambda s: s.from_tick)
            return


def _clashes_with_shift(sim: Simulation, view: CitizenObservation, step: PlanStep) -> bool:
    """They took a job after planning this, and it leaves no time for it."""
    if step.kind == IntentionKind.WORK:
        return False
    day = (step.from_tick - _midnight(sim)) // sim.clock.ticks_per_day
    shift = planning.shift_window(view, day)
    if shift is None:
        return False
    gap = planning.longest_gap((step.from_tick, step.to_tick), [shift])
    return gap[1] - gap[0] < sim.clock.ticks_for_minutes(planning.SHORTEST_STEP)


def _judge(goal: Goal, plan: Plan) -> PlanOutcome:
    if _count(plan, StepStatus.DONE) == 0:
        overtaken = _count(plan, StepStatus.MISSED) == 0 or goal.status == GoalStatus.ACHIEVED
        return PlanOutcome.OVERTAKEN if overtaken else PlanOutcome.NOT_FOLLOWED
    if goal.status == GoalStatus.ACHIEVED or goal.progress > plan.start_progress + HEADWAY:
        return PlanOutcome.WORKED
    return PlanOutcome.NO_HEADWAY


def _midnight(sim: Simulation) -> int:
    """The tick at which today began."""
    return sim.clock.tick - sim.clock.minute_of_day // sim.clock.tick_minutes


def _count(plan: Plan, status: StepStatus) -> int:
    return sum(1 for s in plan.steps if s.status == status)


def _lesson(goal: GoalKind, approach: Approach) -> str:
    return f"{goal.value}:{approach.value}"
