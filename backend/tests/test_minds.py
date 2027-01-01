"""Model minds: who has one, and how their questions are asked and settled.

Nothing here talks to a real model. `Scripted` stands in for one: it answers
at once or after a while, with whatever a test tells it to.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
import threading
import time
from collections.abc import Callable
from typing import Any

import httpx
import pytest

from republic.agents import reflection
from republic.agents.citizen import Activity, Citizen, DayItem, DayPlan, Experience, IntentionKind
from republic.agents.observe_choices import decision_observation
from republic.agents.utility import score_candidates
from republic.agreements import keeping
from republic.agreements.models import AgreementKind, Term, TermStatus
from republic.analytics.minds import mind_overview
from republic.cognition.calls import CallGate
from republic.cognition.mind import MindRequest, parse_answer, user_message
from republic.cognition.ollama_provider import OllamaCognitionProvider
from republic.cognition.provider import ProviderResult
from republic.cognition.service import CognitionRecord, ReplayCognitionProvider
from republic.cognition.speech import SpeechRequest
from republic.minds import aims, home, words
from republic.minds.assignment import in_use, inherit_mind, set_mind
from republic.minds.desk import Case, decide_later, decide_now
from republic.minds.kinds import KINDS
from republic.minds.registry import DecisionKind, Option, Priority, Question, Verdict
from republic.simulation.config import KindBudget, MindDeadlines, MindsConfig, SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.simulation.runner import let_the_model_keep_up
from republic.world.grid import LocationKind
from test_agreements import away, deliver, give, place
from test_demographics import make_couple

DAY = 96


class Scripted:
    """A pretend model. `choose` returns the raw text of an answer."""

    name = "scripted"

    def __init__(
        self,
        choose: Callable[[MindRequest], str] | None = None,
        seconds: float | Callable[[MindRequest], float] = 0.0,
        instant: bool = False,
    ) -> None:
        self.choose = choose or follow_the_rules
        self.seconds = seconds
        self.instant = instant  # answers without a thread, like the mock
        self.asked: list[MindRequest] = []

    def decide(self, request: object) -> ProviderResult:
        raise AssertionError("only model minds may use the model in these towns")

    def answer(self, request: MindRequest) -> ProviderResult:
        self.asked.append(request)
        wait = self.seconds(request) if callable(self.seconds) else self.seconds
        if wait:
            time.sleep(wait)
        return ProviderResult(raw_text=self.choose(request), tokens_in=10, tokens_out=5)


def follow_the_rules(request: MindRequest) -> str:
    """Pick what the rules picked, or the first options."""
    if request.form == "day":
        plan = [{"id": o.id, "hour": 9 + i} for i, o in enumerate(request.options[:4])]
        return json.dumps({"plan": plan, "why": "A plain day."})
    if request.form == "lessons":
        first = request.options[0].id
        return json.dumps({"lessons": [{"id": first, "good": True, "lesson": "It pays."}]})
    pick = next((o for o in request.options if o.key == request.stand_in), request.options[-1])
    return json.dumps({"pick": pick.id, "why": "It is what I always do."})


def picking(key: str) -> Callable[[MindRequest], str]:
    def choose(request: MindRequest) -> str:
        option = next(o for o in request.options if o.key == key)
        return json.dumps({"pick": option.id, "why": "Because I say so."})

    return choose


def town(provider: Any = None, population: int = 12, seed: int = 5, **minds: Any) -> Simulation:
    config = SimulationConfig(population=population, seed=seed)
    config.minds = MindsConfig(**minds)
    return Simulation.create(config, provider=provider)


# A made-up decision, to test the queue without the rest of the town.


class Tea:
    """Tea or coffee: notes every time a choice is carried out."""

    def __init__(
        self, name: str = "tea", valid: bool = True, priority: Priority = Priority.LIFE
    ) -> None:
        self.done: list[tuple[str, str]] = []
        self.valid = valid
        self.kind = DecisionKind(
            name, "Something to drink", priority, 2, 5, self._ask, self._carry_out
        )

    def _ask(self, sim: Simulation, c: Citizen, data: dict[str, Any]) -> Question:
        return Question("Tea or coffee?", [Option("tea", "tea"), Option("coffee", "coffee")])

    def _carry_out(
        self, sim: Simulation, c: Citizen, verdict: Verdict, data: dict[str, Any]
    ) -> bool:
        if verdict.by in ("model", "cache") and not self.valid:
            return False
        self.done.append((verdict.choice, verdict.by))
        return True


def quiet_town(provider: Scripted, tea: Tea, **minds: Any) -> tuple[Simulation, Citizen]:
    """A town where the made-up decision is the only one there is."""
    sim = town(provider, **minds)
    sim.minds.kinds = {"tea": tea.kind}
    citizen = sim.state.citizens[0]
    citizen.mind, citizen.mind_seed = "model", 7
    return sim, citizen


def next_tick(sim: Simulation, seconds: float = 0.0) -> None:
    """What the start of a tick does with the queue, a moment later."""
    from republic.minds import desk

    time.sleep(seconds)
    sim.clock.tick += 1
    desk.collect(sim)


# -- who has a model mind --------------------------------------------------------


def test_nobody_has_a_model_mind_by_default() -> None:
    sim = town()
    sim.run(DAY)
    assert all(c.mind == "rules" for c in sim.state.citizens)
    assert sim.state.minds.kinds == {}
    assert not mind_overview(sim).in_use


def test_a_share_or_a_list_of_founders_gets_model_minds() -> None:
    by_share = town(population=20, model_share=0.25)
    assert sum(c.mind == "model" for c in by_share.state.citizens) == 5
    by_index = town(founders=[0, 3, 99])  # nobody is number 99
    assert [i for i, c in enumerate(by_index.state.citizens) if c.mind == "model"] == [0, 3]


def test_two_towns_that_differ_only_in_minds_start_out_the_same() -> None:
    plain = town(population=20).state
    mixed = town(population=20, model_share=0.5).state
    for a, b in zip(plain.citizens, mixed.citizens, strict=True):
        ignore = {"mind", "mind_seed"}
        assert a.model_dump(exclude=ignore) == b.model_dump(exclude=ignore)


def test_children_take_a_parents_mind_unless_told_not_to() -> None:
    for inherit, expected in ((True, "model"), (False, "rules")):
        sim = town(inherit=inherit)
        father, mother, child = sim.state.citizens[:3]
        for parent in (father, mother):
            set_mind(sim, parent, "model")
        inherit_mind(sim, child, [father, mother])
        assert child.mind == expected


def test_a_minor_decides_by_the_rules_whatever_their_mind() -> None:
    from republic.agents.citizen import LifeStage
    from republic.minds.assignment import uses_model

    sim = town(founders=[0])
    c = sim.state.citizens[0]
    assert uses_model(sim, c)
    c.life_stage = LifeStage.ADOLESCENT
    assert not uses_model(sim, c)


# -- unchanged, deterministic and replayable ---------------------------------------


def test_a_share_of_zero_changes_nothing() -> None:
    """tests/test_unchanged_runs.py compares with the engine before model minds."""
    plain = Simulation.create(SimulationConfig(population=15, seed=3))
    zero = town(population=15, seed=3, model_share=0.0, wait=True, cache_ticks=0)
    plain.run(3 * DAY)
    zero.run(3 * DAY)
    assert plain.digest == zero.digest


SCRIPT = textwrap.dedent(
    """
    from republic.simulation.config import MindsConfig, SimulationConfig
    from republic.simulation.engine import Simulation
    config = SimulationConfig(population=15, seed=3, minds=MindsConfig(model_share=0.5))
    sim = Simulation.create(config)
    sim.run(300)
    print(sim.digest)
    """
)


def test_mock_minds_do_not_depend_on_the_hash_seed() -> None:
    digests = []
    for hash_seed in ("0", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        out = subprocess.run(
            [sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, check=True
        )
        digests.append(out.stdout.strip())
    assert digests[0] and digests[0] == digests[1]


def recorded(sim: Simulation) -> list[CognitionRecord]:
    records: list[CognitionRecord] = []
    sim.cognition.add_sink(records.append)
    return records


@pytest.mark.parametrize("wait", [False, True])
def test_a_run_replays_from_its_records(wait: bool) -> None:
    """Answers that come after a different time each: only the records say when."""

    def seconds(request: MindRequest) -> float:
        return (request.seed % 7) * 0.002

    def config() -> SimulationConfig:
        c = SimulationConfig(population=12, seed=8)
        c.cognition.max_concurrency = 3
        c.minds = MindsConfig(model_share=0.7, wait=wait, max_waiting=8)
        return c

    original = Simulation.create(config(), provider=Scripted(seconds=seconds))
    records = recorded(original)
    for _ in range(4 * DAY):
        original.step()
        if original.state.minds.waiting:
            time.sleep(0.001)
    settled = [r for r in records if r.asked_tick is not None]
    late = [r for r in settled if r.tick > (r.asked_tick or 0)]
    assert len(settled) > 50
    assert bool(late) != wait  # a tick that waits has its answers at once

    replayed = Simulation.create(config(), provider=ReplayCognitionProvider(records))
    replayed.run(4 * DAY)
    assert replayed.digest == original.digest


def test_a_saved_town_asks_again_what_was_still_open() -> None:
    sim, c = quiet_town(Scripted(seconds=5.0), tea := Tea())
    decide_later(sim, c, "tea", "tea")
    assert tea.done == []
    saved = sim.snapshot_json()

    loaded = Simulation.from_snapshot_json(saved, provider=Scripted(picking("coffee")))
    assert [w.request.question for w in loaded.state.minds.waiting] == ["Tea or coffee?"]
    loaded.minds.kinds = {"tea": tea.kind}
    next_tick(loaded, 0.1)
    assert tea.done == [("coffee", "model")]


# -- the queue ---------------------------------------------------------------------


def test_a_slow_model_does_not_hold_up_the_tick() -> None:
    sim, c = quiet_town(Scripted(picking("coffee"), seconds=0.4), tea := Tea())
    started = time.monotonic()
    [verdict] = decide_now(sim, "tea", [Case(c, "tea")])
    decide_later(sim, c, "tea", "tea")
    next_tick(sim)
    assert time.monotonic() - started < 0.2
    assert (verdict.choice, verdict.by) == ("tea", "rules")  # the stand-in
    assert tea.done == []
    next_tick(sim, 1.0)
    assert tea.done == [("coffee", "model"), ("coffee", "model")]
    assert [d.tick - d.asked_tick for d in c.mind_log] == [2, 2]


def test_a_late_answer_leaves_the_choice_to_the_rules() -> None:
    provider = Scripted(picking("coffee"), seconds=0.6)
    sim, c = quiet_town(provider, tea := Tea(), deadline_ticks=MindDeadlines(life=2))
    decide_later(sim, c, "tea", "tea")
    next_tick(sim)
    assert tea.done == []
    next_tick(sim)
    assert tea.done == [("tea", "fallback")]
    next_tick(sim, 0.8)  # the answer arrives after all, and changes nothing
    assert tea.done == [("tea", "fallback")]
    assert c.mind_log[-1].reason == "late"
    assert sim.state.minds.kinds["tea"].fallback == {"late": 1}


def test_waiting_ticks_wait_for_the_answer() -> None:
    from republic.minds import desk

    provider = Scripted(picking("coffee"), seconds=0.1)
    sim, c = quiet_town(provider, tea := Tea(), wait=True, cache_ticks=0)
    [verdict] = decide_now(sim, "tea", [Case(c, "tea")])
    assert (verdict.choice, verdict.by) == ("coffee", "model")
    assert tea.done == []  # the engine carries out what it asked for at once itself
    decide_later(sim, c, "tea", "tea")
    desk.settle(sim)
    assert tea.done == [("coffee", "model")]
    assert c.mind_log[-1].latency_ms >= 100


def test_waiting_ticks_wait_no_longer_than_the_timeout() -> None:
    sim, c = quiet_town(Scripted(seconds=3.0), Tea(), wait=True)
    sim.cfg.cognition.timeout_seconds = 0.2
    started = time.monotonic()
    [verdict] = decide_now(sim, "tea", [Case(c, "tea")])
    assert time.monotonic() - started < 1.0
    assert verdict.choice == "tea"
    assert c.mind_log[-1].reason == "timeout"


@pytest.mark.parametrize(
    "raw",
    ['{"pick": "z", "why": "x"}', '{"pick": 1}', "coffee, please", "[]", '{"choice": "a"}'],
)
def test_an_answer_that_was_not_offered_is_not_used(raw: str) -> None:
    sim, c = quiet_town(Scripted(lambda _: raw, instant=True), tea := Tea())
    decide_later(sim, c, "tea", "tea")
    next_tick(sim)
    assert tea.done == [("tea", "fallback")]
    assert c.mind_log[-1].reason == "invalid"


def test_an_answer_that_is_no_longer_possible_is_not_used() -> None:
    sim, c = quiet_town(Scripted(picking("coffee"), instant=True), tea := Tea(valid=False))
    decide_later(sim, c, "tea", "tea")
    next_tick(sim)
    assert tea.done == [("tea", "fallback")]
    assert c.mind_log[-1].reason == "outdated"


def test_the_least_pressing_question_makes_way_when_the_queue_is_full() -> None:
    sim, c = quiet_town(Scripted(seconds=5.0), Tea(), max_waiting=2)
    chores, crisis = (
        Tea("chores", priority=Priority.REFLECTION),
        Tea("crisis", priority=Priority.CRISIS),
    )
    sim.minds.kinds = {"chores": chores.kind, "crisis": crisis.kind}
    for _ in range(2):
        decide_later(sim, c, "chores", "tea")
    decide_later(sim, c, "crisis", "tea")
    decide_later(sim, sim.state.citizens[1], "chores", "tea")  # no room for this one either
    next_tick(sim)
    assert chores.done == [("tea", "fallback")] * 2
    assert crisis.done == []
    reasons = [d.reason for x in sim.state.citizens for d in x.mind_log]
    assert reasons == ["queue_full", "queue_full"]


def test_a_question_that_never_reached_the_model_costs_no_call() -> None:
    sim, c = quiet_town(Scripted(seconds=0.5), Tea(), max_waiting=2)
    sim.cfg.cognition.max_concurrency = 1
    chores = Tea("chores", priority=Priority.REFLECTION)
    crisis = Tea("crisis", priority=Priority.CRISIS)
    sim.minds.kinds = {"chores": chores.kind, "crisis": crisis.kind}
    decide_later(sim, c, "chores", "tea")  # goes to the model at once
    decide_later(sim, c, "chores", "tea")  # waits, and makes way for the crisis
    decide_later(sim, c, "crisis", "tea")
    assert c.mind_calls_today == {"chores": 1, "crisis": 1}
    assert sim.state.minds.calls_today == {"chores": 1, "crisis": 1}
    assert sim.state.minds.kinds["chores"].calls == 1 and c.model_calls == 2
    records = recorded(sim)
    next_tick(sim)
    assert [(r.reason, r.called) for r in records] == [("queue_full", False)]
    assert sim.cognition.state.stats.mind_calls == 0


def test_a_question_left_waiting_past_its_deadline_costs_no_call() -> None:
    late = MindDeadlines(life=1)
    sim, c = quiet_town(Scripted(seconds=0.5), tea := Tea(), deadline_ticks=late)
    sim.cfg.cognition.max_concurrency = 1
    records = recorded(sim)
    for _ in range(2):
        decide_later(sim, c, "tea", "tea")
    next_tick(sim)
    assert tea.done == [("tea", "fallback")] * 2
    assert [(r.reason, r.called) for r in records] == [("late", True), ("late", False)]
    assert c.mind_calls_today == {"tea": 1}


# -- keeping up with a slow model ------------------------------------------------------


def ticks_at_full_speed(sim: Simulation, n: int) -> None:
    """The queue's side of `n` ticks, as fast as whoever runs them may go."""
    for _ in range(n):
        began = time.monotonic()
        next_tick(sim)
        let_the_model_keep_up(sim, began)


def test_the_town_slows_down_until_a_slow_model_keeps_up() -> None:
    late = MindDeadlines(life=6)
    for slowest, expected in ((5.0, "model"), (0.0, "fallback")):
        provider = Scripted(picking("coffee"), seconds=0.1)
        sim, _c = quiet_town(
            provider, tea := Tea(), deadline_ticks=late, slowest_tick_seconds=slowest, cache_ticks=0
        )
        sim.cfg.cognition.max_concurrency = 1
        people = sim.state.citizens[:4]
        for person in people:  # four calls, one after another
            decide_later(sim, person, "tea", "tea")
        let_the_model_keep_up(sim, time.monotonic())
        ticks_at_full_speed(sim, 7)
        assert [by for _, by in tea.done] == [expected] * 4, slowest


def test_the_town_is_held_back_no_longer_than_it_has_to_be() -> None:
    sim, c = quiet_town(Scripted(seconds=0.3), Tea(), deadline_ticks=MindDeadlines(life=2))
    assert not sim.minds.holds_back(sim.clock.tick, 0.0)  # nobody is waiting for anything
    decide_later(sim, c, "tea", "tea")
    time.sleep(0.05)
    last_chance = sim.clock.tick + 2
    assert sim.minds.holds_back(last_chance, 1.0)
    assert not sim.minds.holds_back(last_chance, sim.cfg.minds.slowest_tick_seconds)
    assert not sim.minds.holds_back(sim.clock.tick - 1000, 1.0)  # there is time enough
    time.sleep(0.5)
    assert not sim.minds.holds_back(last_chance, 0.0)  # it has been answered

    sim, c = quiet_town(Scripted(seconds=0.3), Tea(), wait=True)
    decide_later(sim, c, "tea", "tea")
    assert not sim.minds.holds_back(sim.clock.tick, 0.0)  # the tick itself waits


class Counting(Scripted):
    """Knows how many calls it is working on at once."""

    def __init__(self, seconds: float) -> None:
        super().__init__(seconds=seconds)
        self.lock = threading.Lock()
        self.now = self.most = 0

    def answer(self, request: MindRequest) -> ProviderResult:
        with self.lock:
            self.now += 1
            self.most = max(self.most, self.now)
        try:
            return super().answer(request)
        finally:
            with self.lock:
                self.now -= 1


@pytest.mark.parametrize("given_up", ["late", "timeout"])
def test_a_call_that_was_given_up_still_takes_its_place(given_up: str) -> None:
    provider = Counting(0.15)
    late = MindDeadlines(life=1 if given_up == "late" else 50)
    sim, c = quiet_town(provider, _tea := Tea(), deadline_ticks=late, cache_ticks=0)
    sim.cfg.minds.budgets = {"tea": KindBudget(per_mind=100, per_town=100)}
    sim.cfg.cognition.max_concurrency = 2
    if given_up == "timeout":
        sim.cfg.cognition.timeout_seconds = 0.02
    for _ in range(12):
        decide_later(sim, c, "tea", "tea")
        next_tick(sim, 0.03)
    assert provider.most == 2
    assert sim.state.minds.kinds["tea"].fallback[given_up] >= 2


def test_a_call_that_never_ends_loses_its_place() -> None:
    gate = CallGate(lambda: 1, lambda: 0.05)
    assert gate.enter() is not None
    assert gate.enter() is None
    assert gate.enter(0.0) is None
    time.sleep(0.06)
    assert gate.enter() is not None


# -- calls per day ---------------------------------------------------------------------


def test_calls_per_day_are_limited_for_each_kind() -> None:
    provider = Scripted(instant=True)
    sim, c = quiet_town(
        provider, Tea(), cache_ticks=0, budgets={"tea": KindBudget(per_mind=2, per_town=3)}
    )
    other = sim.state.citizens[1]
    for citizen in (c, c, c, other, other):
        decide_later(sim, citizen, "tea", "tea")
        next_tick(sim)
    assert len(provider.asked) == 3  # two of the first citizen, one of the other
    assert sim.state.minds.kinds["tea"].fallback == {"budget": 2}


def test_town_wide_limits_grow_with_the_number_of_model_minds() -> None:
    from republic.minds import desk

    few = town(population=10, model_share=1.0)
    many = town(population=60, model_share=1.0)
    goal = many.minds.kinds["goal"]
    assert desk.model_minds(many) > desk.MINDS_PER_DEFAULT
    assert desk.budget(few, goal).per_town == goal.per_town  # never below the default
    scaled = desk.budget(many, goal)
    assert scaled.per_mind == goal.per_mind
    assert scaled.per_town >= goal.per_town * desk.model_minds(many) / desk.MINDS_PER_DEFAULT
    assert desk.max_waiting(few) == desk.LEAST_WAITING
    assert desk.max_waiting(many) == desk.WAITING_PER_MIND * desk.model_minds(many)


def test_limits_that_were_set_stay_as_they_are() -> None:
    from republic.minds import desk

    sim = town(
        population=60,
        model_share=1.0,
        max_waiting=7,
        budgets={"goal": KindBudget(per_mind=1, per_town=5)},
    )
    assert desk.budget(sim, sim.minds.kinds["goal"]) == KindBudget(per_mind=1, per_town=5)
    assert desk.max_waiting(sim) == 7


def test_the_money_caps_hold_for_model_minds_too() -> None:
    provider = Scripted(instant=True)
    sim, c = quiet_town(provider, tea := Tea())
    sim.cfg.cognition.total_cost_budget_micro_usd = 0
    decide_later(sim, c, "tea", "tea")
    next_tick(sim)
    assert provider.asked == []
    assert tea.done == [("tea", "fallback")]
    assert c.mind_log[-1].reason == "money"


def test_the_same_question_in_the_same_situation_reuses_the_answer_for_a_while() -> None:
    provider = Scripted(picking("coffee"), instant=True)
    sim, c = quiet_town(provider, tea := Tea(), cache_ticks=3)
    for _ in range(2):  # the answer is from tick 1
        decide_later(sim, c, "tea", "tea")
        next_tick(sim)
    assert tea.done == [("coffee", "model"), ("coffee", "cache")]
    assert len(provider.asked) == 1
    c.balance = 0  # now their situation is another one
    decide_later(sim, c, "tea", "tea")
    next_tick(sim)
    assert tea.done[-1] == ("coffee", "model")
    sim.clock.tick += 3
    decide_later(sim, c, "tea", "tea")
    next_tick(sim)
    assert tea.done[-1][1] == "fallback"  # out of date, and the budget of two is used up


@pytest.mark.parametrize("share", [False, True])
def test_an_answer_is_someones_own_unless_answers_are_shared(share: bool) -> None:
    provider = Scripted(picking("coffee"), instant=True)
    sim, c = quiet_town(provider, tea := Tea(), share_answers=share)
    twin = sim.state.citizens[1]
    keep = {"id", "first_name", "last_name", "mind_seed", "mind_log"}
    for name, value in c.model_copy(deep=True):
        if name not in keep:
            setattr(twin, name, value)
    for citizen in (c, twin):
        decide_later(sim, citizen, "tea", "tea")
        next_tick(sim)
    assert [by for _, by in tea.done] == ["model", "cache" if share else "model"]


def test_only_a_crisis_left_to_the_rules_makes_the_news() -> None:
    sim, c = quiet_town(Scripted(lambda _: "?", instant=True), tea := Tea())
    crisis = Tea("crisis", priority=Priority.CRISIS)
    sim.minds.kinds = {"tea": tea.kind, "crisis": crisis.kind}
    decide_later(sim, c, "tea", "tea")
    next_tick(sim)
    assert sim.log.counts.get("cognition_fallback", 0) == 0
    assert c.mind_log[-1].reason == "invalid"  # the inspector shows it all the same
    decide_later(sim, c, "crisis", "tea")
    next_tick(sim)
    assert sim.log.counts["cognition_fallback"] == 1


def test_the_rules_keep_the_town_after_the_last_model_mind_died() -> None:
    sim = town(founders=[0])
    sim.state.citizens[0].alive = False
    assert in_use(sim)


# -- promises ------------------------------------------------------------------------


def owing(provider: Scripted, **minds: Any) -> tuple[Simulation, Citizen, Citizen, Term]:
    """A model mind owes a neighbour a portion of food, and they stand together."""
    sim = town(provider, **minds)
    debtor, creditor = [c for c in sim.state.citizens if c.is_adult][:2]
    set_mind(sim, debtor, "model")
    place(sim, [debtor, creditor], LocationKind.PARK)
    give(sim, debtor, food=3)
    term = deliver(sim, debtor, creditor, hours=12)
    ag = keeping.make_agreement(sim, AgreementKind.PROMISE, debtor.id, [term], "a promise")
    assert ag is not None
    return sim, debtor, creditor, ag.terms[0]


def meet(sim: Simulation) -> None:
    keeping.tick(sim)
    next_tick(sim)


def by_kind(**choices: str) -> Callable[[MindRequest], str]:
    return lambda request: picking(choices[request.kind])(request)


def test_a_model_mind_can_break_a_promise_the_rules_would_keep(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(keeping, "keep_probability", lambda *_: 1.0)
    choose = by_kind(mean_promise=keeping.MEANT, keep_promise=keeping.HOLD_BACK)
    sim, debtor, creditor, term = owing(Scripted(choose, instant=True))
    had = creditor.food
    while sim.clock.tick < 60 and term.status == TermStatus.OPEN:
        meet(sim)
        if len([r for r in debtor.mind_log if r.kind == "keep_promise"]) >= 4:
            # Its calls for the day are used up: from here the rules decide.
            break
    assert (creditor.food, term.status) == (had, TermStatus.OPEN)
    assert {d.decided_by for d in debtor.mind_log if d.kind == "keep_promise"} <= {"model", "cache"}


def test_nothing_is_handed_over_before_they_have_made_up_their_mind() -> None:
    choose = by_kind(mean_promise=keeping.MEANT, keep_promise=keeping.KEEP)
    sim, _debtor, _creditor, term = owing(Scripted(choose, seconds=0.1))
    keeping.tick(sim)
    assert term.status == TermStatus.OPEN
    next_tick(sim)
    keeping.tick(sim)
    assert [w.request.kind for w in sim.state.minds.waiting].count("keep_promise") == 1
    next_tick(sim, 0.3)
    assert term.status == TermStatus.KEPT
    assert not check_invariants(sim)


def test_someone_who_decided_to_keep_their_word_does_so_when_they_next_meet() -> None:
    choose = by_kind(mean_promise=keeping.MEANT, keep_promise=keeping.KEEP)
    provider = Scripted(choose, instant=True)
    sim, debtor, creditor, term = owing(provider)
    keeping.tick(sim)
    away(sim, creditor)
    next_tick(sim)
    assert term.status == TermStatus.OPEN and term.will_keep
    asked = len(provider.asked)
    place(sim, [debtor, creditor], LocationKind.PARK)
    keeping.tick(sim)
    assert term.status == TermStatus.KEPT and not term.will_keep
    assert len(provider.asked) == asked


@pytest.mark.parametrize("keeps", [True, False])
def test_without_an_answer_the_rules_settle_a_promise_before_it_runs_out(
    keeps: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(keeping, "keep_probability", lambda *_: 1.0 if keeps else 0.0)
    sim, _debtor, _creditor, term = owing(Scripted(seconds=5.0))
    term.window_end = sim.clock.tick + 3
    for _ in range(3):
        meet(sim)
    assert term.status == (TermStatus.KEPT if keeps else TermStatus.BROKEN)


def test_what_is_at_stake_makes_another_question_of_it() -> None:
    provider = Scripted(instant=True)
    sim, debtor, creditor, term = owing(provider)
    questions = []
    for quantity in (1, 1, 40):
        term.quantity = quantity
        question = KINDS["keep_promise"].ask(sim, debtor, {"term": term.id, "to": creditor.id})
        assert question is not None
        questions.append(question.considerations)
    assert questions[0] == questions[1] != questions[2]


# -- what model minds decide ---------------------------------------------------------


def test_a_reason_against_is_never_the_reason_for() -> None:
    tables = [words.COMMON, aims.WHY, aims.HOPE, home.MOVE]
    for table in tables:
        assert [k for k, (pro, con) in table.items() if pro == con] == []


@pytest.fixture(scope="module")
def busy_town() -> Simulation:
    """Everyone has a model mind (the mock's) for long enough to meet every
    kind of decision. Read-only: the tests below share it."""
    # Whether anyone proposes within three weeks depends on the run: seed 9 has
    # every kind of decision, with the town-wide limits for 30 model minds.
    sim = town(population=30, seed=9, model_share=1.0, wait=True)
    sim.cfg.crime.enabled = True  # for the questions about stealing
    make_couple(sim)  # few find each other this soon, and some questions are for couples
    sim.run(21 * DAY)
    return sim


def test_every_kind_of_decision_comes_up_and_the_rules_of_the_world_hold(
    busy_town: Simulation,
) -> None:
    asked = busy_town.state.minds.kinds
    assert sorted(asked) == sorted(busy_town.minds.kinds)
    assert all(k.model > 0 for k in asked.values())
    assert check_invariants(busy_town) == []


def test_only_model_minds_are_asked() -> None:
    sim = town(population=20, seed=2, model_share=0.5, wait=True)
    records = recorded(sim)
    sim.run(6 * DAY)
    asked = {r.citizen_id for r in records if r.asked_tick is not None}
    assert asked == {c.id for c in sim.state.citizens if c.mind == "model"}
    # Nobody else uses the model, not even in a crisis.
    assert all(r.asked_tick is not None for r in records)
    assert all(not c.mind_log for c in sim.state.citizens if c.mind == "rules")


def test_questions_are_in_plain_words(busy_town: Simulation) -> None:
    """No names from inside the engine, and short enough for a small model."""
    seen: list[MindRequest] = []

    class Listening(Scripted):
        def answer(self, request: MindRequest) -> ProviderResult:
            seen.append(request)
            return super().answer(request)

    sim = town(Listening(instant=True), population=20, seed=2, model_share=1.0, wait=True)
    sim.run(4 * DAY)
    assert len({r.kind for r in seen}) >= 8
    for request in seen:
        text = user_message(request)
        assert "_" not in text, text
        assert not any(o.key in text for o in request.options if "-" in o.key), text
        assert len(text) < 2500


def test_answers_only_change_what_the_engine_offered() -> None:
    """A model that always picks the last option can bend no rule."""

    def last(request: MindRequest) -> str:
        if request.form != "choice":
            return follow_the_rules(request)
        return json.dumps({"pick": request.options[-1].id, "why": "x" * 5000})

    sim = town(Scripted(last, instant=True), population=20, seed=4, model_share=1.0, wait=True)
    sim.run(8 * DAY)
    assert check_invariants(sim) == []
    assert all(len(d.why) <= 160 for c in sim.state.citizens for d in c.mind_log)


# -- the morning plan ----------------------------------------------------------------


def test_the_morning_plan_is_made_once_a_day_and_remembered() -> None:
    provider = Scripted(instant=True)
    sim = town(provider, founders=[0], wait=True)
    c = sim.state.citizens[0]
    sim.step()
    assert c.day_plan is not None and 1 <= len(c.day_plan.items) <= 4
    assert any("planned my day" in m.description for m in c.memories)
    first = c.day_plan
    sim.run(DAY - 1)
    assert c.day_plan is first
    assert sum(1 for r in provider.asked if r.kind == "morning") == 1
    sim.step()
    assert c.day_plan is not first


def test_a_plan_pulls_when_its_hour_comes_unless_hunger_is_stronger() -> None:
    sim = town(founders=[0])
    c = sim.state.citizens[0]
    c.needs.hunger, c.needs.energy = 0.0, 100.0
    c.activity = Activity.IDLE
    item = DayItem(kind=IntentionKind.READ_BOARD, target=None, what="read", from_tick=8, to_tick=16)
    c.day_plan = DayPlan(day=0, made_tick=0, items=[item])

    def pull() -> float:
        options = score_candidates(decision_observation(sim, c))
        board = next(o for o in options if o.kind == IntentionKind.READ_BOARD)
        return board.factors.get("mind_plan", 0.0)

    assert pull() == 0.0  # not yet
    sim.clock.tick = 8
    calm = pull()
    assert calm > 0
    c.needs.hunger = 80.0
    assert 0 < pull() < calm
    c.needs.hunger = 100.0
    assert pull() == 0.0
    c.needs.hunger = 0.0
    item.done = True
    assert pull() == 0.0


# -- reflection ----------------------------------------------------------------------


def thoughtful(provider: Scripted) -> tuple[Simulation, Citizen]:
    sim = town(provider, founders=[0], wait=True)
    c = sim.state.citizens[0]
    c.experiences = [
        Experience(tick=0, topic="forage", about=None, outcome=0.8, text="I found plenty."),
        Experience(tick=0, topic="forage", about=None, outcome=0.6, text="I found a lot."),
        Experience(tick=0, topic="read_board", about=None, outcome=-0.5, text="Nothing new."),
    ]
    return sim, c


def lesson(subject: str, good: bool, text: str) -> Callable[[MindRequest], str]:
    def choose(request: MindRequest) -> str:
        option = next(o for o in request.options if o.key == subject)
        return json.dumps({"lessons": [{"id": option.id, "good": good, "lesson": text}]})

    return choose


def reflect(sim: Simulation, c: Citizen) -> None:
    from republic.minds import desk

    decide_later(sim, c, "lessons", None, {"until": sim.clock.tick})
    desk.settle(sim)


def test_a_model_words_a_lesson_but_cannot_add_evidence() -> None:
    subject = reflection.key("forage", None)
    sim, c = thoughtful(Scripted(lesson(subject, True, "The woods feed you."), instant=True))
    by_rules, twin = thoughtful(Scripted())
    reflection.reflect(by_rules, twin)
    reflect(sim, c)
    mine, theirs = c.insights[subject], twin.insights[subject]
    assert mine.text == "The woods feed you." and mine.own_words
    # What it is worth comes from what happened, exactly as for anyone else.
    assert (mine.value, mine.evidence) == (theirs.value, theirs.evidence)
    assert c.experiences == []
    assert c.reflections[-1].decided_by == "model"
    assert c.reflections[-1].considered == 3


def test_a_model_mind_can_think_over_every_kind_of_experience() -> None:
    from republic.agents.insight_choices import COUNCIL, GOAL, WORD
    from republic.minds import lessons

    assert set(lessons.ABOUT) == set(reflection.ABOUT_ONE) - {GOAL}
    sim, c = thoughtful(Scripted(instant=True))
    other = sim.state.citizens[1]
    c.experiences = [
        Experience(tick=0, topic=WORD, about=other.id, outcome=-1.0, text="They broke it."),
        Experience(tick=0, topic=COUNCIL, about=None, outcome=0.5, text="It paid me."),
    ]
    reflect(sim, c)
    provider: Any = sim.cognition.provider
    offered = " / ".join(o.text for o in provider.asked[-1].options)
    assert f"whether {other.name} keeps their word" in offered
    assert "how the council treats you" in offered
    assert c.experiences == [] and len(c.insights) == 2


def test_a_model_mind_learns_as_much_as_anyone_from_what_it_did_not_pick() -> None:
    subject = reflection.key("forage", None)
    sim, c = thoughtful(Scripted(lesson(subject, True, "The woods feed you."), instant=True))
    by_rules, twin = thoughtful(Scripted())
    reflection.reflect(by_rules, twin)
    reflect(sim, c)
    ours = {"text", "own_words"}  # all that may differ
    assert list(c.insights) == list(twin.insights)
    for k, mine in c.insights.items():
        assert mine.model_dump(exclude=ours) == twin.insights[k].model_dump(exclude=ours)
    board = reflection.key("read_board", None)
    assert c.insights[board].text == twin.insights[board].text


def test_a_lesson_that_contradicts_what_happened_keeps_the_engines_words() -> None:
    subject = reflection.key("forage", None)
    sim, c = thoughtful(Scripted(lesson(subject, False, "The woods are a curse."), instant=True))
    reflect(sim, c)
    assert c.insights[subject].value > 0
    assert "curse" not in c.insights[subject].text
    assert not c.insights[subject].own_words


def test_without_an_answer_they_reflect_by_the_rules() -> None:
    sim, c = thoughtful(Scripted(lambda _: "no idea", instant=True))
    reflect(sim, c)
    assert reflection.key("read_board", None) in c.insights or c.reflections
    assert c.reflections[-1].decided_by == "fallback"


# -- dialogue ------------------------------------------------------------------------


class Talkative(Scripted):
    def __init__(self) -> None:
        super().__init__(instant=True)
        self.lines: list[SpeechRequest] = []

    def speak(self, request: SpeechRequest) -> ProviderResult:
        self.lines.append(request)
        answer = {"move": request.moves[0].id, "to": "everyone", "tone": "warm", "text": "Hello!"}
        return ProviderResult(raw_text=json.dumps(answer))


def test_model_minds_speak_for_themselves_and_nobody_else() -> None:
    provider = Talkative()
    sim = town(provider, population=12, founders=[0, 1, 2, 3], wait=True)
    sim.run(2 * DAY)
    minds = {c.id for c in sim.state.citizens if c.mind == "model"}
    assert provider.lines and {r.citizen_id for r in provider.lines} <= minds
    assert sim.state.minds.lines == sim.state.minds.lines_by_model == len(provider.lines)
    assert all(
        r.about and "{" not in r.prompt_payload().split("Answer:")[0] for r in provider.lines
    )


def test_a_line_the_model_would_need_too_long_for_is_not_asked_for() -> None:
    provider = Talkative()
    sim = town(provider, population=12, model_share=1.0, dialogue_seconds=2.0)
    sim.cognition.stopwatch.note(3.0, finished=True)
    sim.run(DAY)
    assert provider.lines == [] and sim.state.minds.lines > 0
    quick = town(provider, population=12, model_share=1.0, dialogue_seconds=5.0)
    quick.cognition.stopwatch.note(3.0, finished=True)
    quick.run(DAY)
    assert provider.lines


def test_lines_stop_at_the_daily_limit() -> None:
    provider = Talkative()
    config = SimulationConfig(population=12, seed=5)
    config.minds = MindsConfig(model_share=1.0, wait=True)
    config.conversation.model_turns_per_day = 7
    sim = Simulation.create(config, provider=provider)
    sim.run(DAY)
    assert len(provider.lines) == 7
    assert sim.state.minds.lines > 7


# -- Ollama --------------------------------------------------------------------------


def test_what_ollama_is_sent() -> None:
    """The same system prompt first, a seed of the citizen's own, a short answer."""
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        schema = body["format"]["properties"]
        ids = schema["pick"]["enum"] if "pick" in schema else ["a"]
        content = json.dumps({"pick": ids[0], "why": "Fine.", "plan": [{"id": "a", "hour": 9}]})
        return httpx.Response(200, json={"message": {"content": content}, "done": True})

    provider = OllamaCognitionProvider(transport=httpx.MockTransport(handler))
    sim = town(provider, founders=[0, 1], wait=True)
    sim.step()
    questions = [b for b in sent if "plan" in b["format"]["properties"]]
    assert len(questions) == 2
    assert len({b["messages"][0]["content"] for b in sent}) == 1
    assert len({b["options"]["seed"] for b in questions}) == 2
    assert all(b["options"]["num_predict"] <= 160 for b in sent)
    assert sim.state.minds.kinds["morning"].model == 2
    again = town(provider, founders=[0, 1], wait=True)
    before = len(sent)
    again.step()
    assert [b["options"]["seed"] for b in sent[before:]] == [
        b["options"]["seed"] for b in sent[:before]
    ]


def test_parse_answer_drops_what_goes_over_the_limit() -> None:
    request = MindRequest(
        citizen_id="c",
        tick=0,
        trigger="mind:morning:1",
        kind="morning",
        form="day",  # type: ignore[arg-type]
        about=[],
        situation=[],
        question="?",
        options=[{"id": i, "key": i.upper(), "text": i} for i in "abc"],  # type: ignore[misc]
        most=2,
        seed=1,
        max_tokens=80,
    )
    plan = [{"id": i, "hour": 9} for i in ("a", "a", "b", "c")]
    answer = parse_answer(request, json.dumps({"plan": plan, "why": "\x1b[31mred"}))
    assert [p.key for p in answer.picks] == ["A", "B"]
    assert "\x1b" not in answer.why
    with pytest.raises(ValueError, match="hour"):
        parse_answer(request, json.dumps({"plan": [{"id": "a", "hour": 3}]}))


# -- counting ------------------------------------------------------------------------


def test_the_overview_adds_up(busy_town: Simulation) -> None:
    view = mind_overview(busy_town)
    for k in view.kinds:
        assert k.asked == k.model + k.cache + sum(k.fallback.values()) + k.waiting
        assert k.calls <= k.asked
    model = next(g for g in view.groups if g.mind == "model")
    assert model.people == len(busy_town.state.citizens)
    stats = busy_town.state.agreements.stats
    assert model.outcomes["promises_kept"] == stats.terms_kept
    assert model.outcomes["promises_broken"] == stats.terms_broken
    assert model.outcomes["businesses_founded"] == busy_town.state.enterprise.founded


def test_the_estimate_counts_calls_without_making_any() -> None:
    from republic.minds.estimate import estimate_minds

    config = SimulationConfig(population=12, seed=5)
    config.minds.model_share = 0.5
    config.cognition.provider = "openai"  # must not be used, or even set up
    estimate = estimate_minds(config, days=2, seconds_per_call=10.0, at_once=2)
    assert config.cognition.provider == "openai"
    assert estimate.model_minds == 6
    morning = next(k for k in estimate.kinds if k.kind == "morning")
    assert morning.calls_per_day + morning.reused_per_day == 6
    assert estimate.calls_per_day == pytest.approx(
        sum(k.calls_per_day for k in estimate.kinds), abs=0.2
    )
    assert estimate.seconds_per_day == pytest.approx(estimate.calls_per_day * 5, abs=1)
    # At 10 s a line the town would not wait for the model to speak, at 1 s it would.
    quick = estimate_minds(config, days=2, seconds_per_call=1.0)
    lines = next(k for k in quick.kinds if k.kind == "dialogue").calls_per_day
    assert (estimate.lines_by_rules, quick.lines_by_rules) == (lines, 0)
    assert quick.calls_per_day == pytest.approx(estimate.calls_per_day + lines, abs=0.2)
