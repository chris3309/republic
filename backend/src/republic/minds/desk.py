"""Where questions to model minds wait and get settled.

The engine asks in one of two ways:

- `decide_later`: nothing happens until the question is settled. Then the
  kind's `carry_out` runs once, with the model's choice or, if that did not
  work out, with the choice the rules had made.
- `decide_now`: the engine needs a choice at once. If the model's answer is not
  there, it gets the rules' choice (a stand-in), and an answer that comes later
  may still revise it where that makes sense.

With `minds.wait = false` the town goes on while a model thinks. Answers are
used at the start of the first tick after they arrive (`collect`), and a
question past its deadline goes to the rules. With `minds.wait = true` the tick
waits for its answers (`settle`), each call up to `cognition.timeout_seconds`.

Only the calls themselves (minds/calls.py) depend on real time. Which tick used
which answer is recorded, so a replay settles every question at the same point
of the same tick and the run comes out the same.

A question never reaches a model if the same one was answered lately in the
same situation (the situation cache), if today's calls of its kind or the money
for them are used up, or if too much more pressing work is waiting.
"""

from __future__ import annotations

import hashlib
import string
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, MindDecision
from republic.cognition.mind import AnswerForm, MindOption, MindRequest, Pick, parse_answer
from republic.cognition.service import RAW_KEPT, CognitionRecord, CognitionService
from republic.events.models import EventType
from republic.minds import words
from republic.minds.calls import Arrival, CallBoard
from republic.minds.models import DecidedBy
from republic.minds.registry import Data, DecisionKind, Priority, Question, Verdict
from republic.minds.state import CachedAnswer, KindStats, MindsState, Waiting
from republic.simulation.config import KindBudget, MindsConfig
from republic.simulation.rng import derive_seed

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

# Reasons the rules stood in for a model.
BUDGET = "budget"  # today's calls of this kind are used up
MONEY = "money"  # the money caps in `cognition` are reached
QUEUE_FULL = "queue_full"  # more pressing questions were waiting
LATE = "late"  # no answer before the deadline, or too late to matter
OUTDATED = "outdated"  # the choice was no longer possible
INVALID = "invalid"  # the answer named something that was not offered
UNAVAILABLE = "unavailable"  # the provider cannot answer
# (and "timeout" and "error", from minds/calls.py)

SETTLED_AT_ONCE = (MONEY, UNAVAILABLE)
MAX_ROUNDS = 20  # of questions that lead to further questions within one tick


@dataclass(frozen=True, slots=True)
class Case:
    """One citizen's question for `decide_now`, with what the rules chose."""

    citizen: Citizen
    rule: str
    data: Data = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class _Ready:
    """How a waiting question turned out, and from which tick on it counts."""

    arrival: Arrival
    from_tick: int
    picks: list[Pick] | None = None  # an earlier answer, from the cache
    why: str = ""


class MindDesk:
    """The part of the queue that lives only while the program runs: calls in
    progress and answers not used yet. Everything else is in `MindsState`."""

    def __init__(
        self,
        kinds: dict[str, DecisionKind],
        service: CognitionService,
        cfg: MindsConfig,
        state: MindsState,
        tick: int,
    ) -> None:
        self.kinds = kinds
        self.service = service
        self.cfg = cfg
        self.state = state
        self.calls = CallBoard(service)
        self.ready: dict[int, _Ready] = {}
        for w in state.waiting:  # a saved town: ask again what was still open
            if w.sent:
                self.send(w, tick)

    def send(self, w: Waiting, tick: int) -> None:
        provider = self.service.provider
        recorded = getattr(provider, "recorded_answer", None)
        if recorded is not None:
            record: CognitionRecord | None = recorded(w.request)
            # Making way for a more pressing question is worked out again below.
            if record is not None and record.reason != QUEUE_FULL:
                self.ready[w.no] = _Ready(_arrival_from(record), record.tick)
        elif getattr(provider, "instant", False):
            # Arrives as a real answer would, just without taking any time.
            self.ready[w.no] = _Ready(Arrival(provider.answer(w.request)), tick)  # type: ignore[attr-defined]
        else:
            self.calls.send(w.no, w.priority, w.request)

    def answer_to(self, w: Waiting, tick: int) -> _Ready | None:
        """How this question turned out, if it has by this tick."""
        ready = self.ready.get(w.no)
        if ready is not None:
            if ready.from_tick > tick:
                return None
            return self.ready.pop(w.no)
        arrival = self.calls.take(w.no) if w.sent else None
        return _Ready(arrival, tick) if arrival is not None else None

    def wait_for(self, questions: list[Waiting]) -> None:
        self.calls.wait_for([w.no for w in questions if w.no not in self.ready])

    def behind(self) -> bool:
        """True while questions are waiting for a free place at the model."""
        return self.calls.not_started() > 0

    def reserved(self) -> int:
        return sum(w.reserve for w in self.state.waiting if w.sent)


def _arrival_from(record: CognitionRecord) -> Arrival:
    result = record.as_result() if record.raw_text else None
    return Arrival(result, record.reason, record.error, record.latency_ms, record.cost_micro_usd)


# -- asking ----------------------------------------------------------------------


def decide_later(
    sim: Simulation, c: Citizen, kind: str, rule: str | None, data: Data | None = None
) -> None:
    """Put a question to a model mind. `rule` is the option the rules chose
    (None: the rules would do nothing), carried out if the model does not answer."""
    data = data or {}
    spec = sim.minds.kinds[kind]
    if _ask(sim, spec, Case(c, rule or "", data), standing=False) is None:
        # Not a question at all (nothing to choose between): the rules decide.
        spec.carry_out(sim, c, by_rules(rule, "rules"), data)


def decide_now(sim: Simulation, kind: str, cases: Iterable[Case]) -> list[Verdict]:
    """Choices the engine needs at once, one per case."""
    spec = sim.minds.kinds[kind]
    asked: list[tuple[Case, Waiting | None]] = [
        (case, _ask(sim, spec, case, standing=True)) for case in cases
    ]
    desk = sim.minds
    if desk.cfg.wait:
        desk.wait_for([w for _, w in asked if w is not None])
    verdicts = []
    for case, w in asked:
        settled = w is not None and (desk.cfg.wait or not w.sent)
        verdict = _settle_now(sim, w) if w is not None and settled else None
        verdicts.append(verdict or by_rules(case.rule, "rules"))
    return verdicts


def is_waiting(sim: Simulation, c: Citizen, kind: str) -> bool:
    return any(
        w.request.kind == kind and w.request.citizen_id == c.id for w in sim.state.minds.waiting
    )


def asked_today(sim: Simulation, c: Citizen, kind: str) -> bool:
    """Whether they have thought about this today, or still are."""
    last = c.mind_asked.get(kind)
    per_day = 24 * 60
    today = last is not None and last * sim.clock.tick_minutes // per_day == sim.clock.day
    return today or is_waiting(sim, c, kind)


def budget(cfg: MindsConfig, kind: DecisionKind) -> KindBudget:
    return cfg.budgets.get(kind.name) or KindBudget(per_mind=kind.per_mind, per_town=kind.per_town)


def _ask(sim: Simulation, spec: DecisionKind, case: Case, *, standing: bool) -> Waiting | None:
    c = case.citizen
    question = spec.ask(sim, c, case.data)
    least = 2 if spec.form == AnswerForm.CHOICE else 1
    if question is None or len(question.options) < least:
        return None
    desk = sim.minds
    state = sim.state.minds
    tick = sim.clock.tick
    w = Waiting(
        no=state.next_no,
        request=_request(sim, spec, c, question, case.rule, state.next_no),
        priority=int(spec.priority),
        deadline_tick=tick + _deadline(sim.cfg.minds, spec.priority),
        standing=standing,
        same_as=_same_as(sim, c, spec, question) if spec.reuse else None,
        data=case.data,
    )
    state.next_no += 1
    c.mind_asked[spec.name] = tick
    _stats(state, spec.name).asked += 1
    state.waiting.append(w)
    earlier = _earlier_answer(sim, w)
    if earlier is not None:
        desk.ready[w.no] = _Ready(Arrival(None), tick, earlier.picks, earlier.why)
        return w
    reason = _why_not_call(sim, spec, c, w)
    if reason is not None:
        desk.ready[w.no] = _Ready(Arrival(None, reason), tick)
        return w
    w.sent = True
    c.model_calls += 1
    c.mind_calls_today[spec.name] = c.mind_calls_today.get(spec.name, 0) + 1
    state.calls_today[spec.name] = state.calls_today.get(spec.name, 0) + 1
    _stats(state, spec.name).calls += 1
    desk.send(w, tick)
    return w


def _why_not_call(sim: Simulation, spec: DecisionKind, c: Citizen, w: Waiting) -> str | None:
    """The reason the model is not asked, or None if it is."""
    state = sim.state.minds
    desk = sim.minds
    limit = budget(desk.cfg, spec)
    if (
        c.mind_calls_today.get(spec.name, 0) >= limit.per_mind
        or state.calls_today.get(spec.name, 0) >= limit.per_town
    ):
        return BUDGET
    recorded = getattr(desk.service.provider, "recorded_answer", None)
    if recorded is not None:
        # Prices and connections are not part of a replay: do as the run did.
        record: CognitionRecord | None = recorded(w.request)
        if record is not None and record.reason in SETTLED_AT_ONCE:
            return record.reason
    else:
        if not desk.service.can_answer():
            return UNAVAILABLE
        w.reserve = desk.service.reserve_for(w.request)
        left = desk.service.remaining_money() - desk.reserved()
        if left <= 0 or w.reserve > left:
            return MONEY
    return None if _make_room(sim, spec.priority) else QUEUE_FULL


def _make_room(sim: Simulation, priority: Priority) -> bool:
    """Whether another question fits. The least pressing one makes way if needed.

    A tick that waits for its answers is never behind, so it has no limit.
    """
    desk = sim.minds
    sent = [w for w in sim.state.minds.waiting if w.sent]
    if desk.cfg.wait or len(sent) < desk.cfg.max_waiting:
        return True
    last = max(sent, key=lambda w: (w.priority, w.no))
    if last.priority <= priority:
        return False
    desk.calls.drop(last.no)
    last.sent = False
    desk.ready[last.no] = _Ready(Arrival(None, QUEUE_FULL), sim.clock.tick)
    return True


def _deadline(cfg: MindsConfig, priority: Priority) -> int:
    ticks = cfg.deadline_ticks
    return {
        Priority.CRISIS: ticks.crisis,
        Priority.LIFE: ticks.life,
        Priority.PLAN: ticks.plan,
    }.get(priority, ticks.reflection)


def _request(
    sim: Simulation, spec: DecisionKind, c: Citizen, q: Question, rule: str, no: int
) -> MindRequest:
    trigger = f"mind:{spec.name}:{no}"
    several = 1 if spec.form == AnswerForm.CHOICE else 2
    return MindRequest(
        citizen_id=c.id,
        tick=sim.clock.tick,
        trigger=trigger,
        kind=spec.name,
        form=spec.form,
        about=words.about(sim, c),
        situation=[*q.facts, *q.considerations],
        question=q.text,
        options=[
            MindOption(id=string.ascii_lowercase[i], key=o.key, text=o.text)
            for i, o in enumerate(q.options[: len(string.ascii_lowercase)])
        ],
        most=spec.most,
        # Each citizen has a seed of their own, drawn when they got their mind.
        seed=derive_seed(c.mind_seed, trigger) % 2**31,
        max_tokens=sim.cfg.minds.max_answer_tokens * several,
        stand_in=rule,
    )


# -- the situation cache ---------------------------------------------------------


def _same_as(sim: Simulation, c: Citizen, spec: DecisionKind, q: Question) -> str:
    parts = [spec.name, q.topic, *sorted(o.key for o in q.options), *words.coarse(sim, c)]
    parts += sorted(q.considerations)
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()[:24]


def _earlier_answer(sim: Simulation, w: Waiting) -> CachedAnswer | None:
    if w.same_as is None or sim.cfg.minds.cache_ticks == 0:
        return None
    found = sim.state.minds.cache.get(w.same_as)
    if found is None or sim.clock.tick - found.tick >= sim.cfg.minds.cache_ticks:
        return None
    return found


# -- settling --------------------------------------------------------------------


def collect(sim: Simulation) -> None:
    """At the start of a tick: use the answers that have arrived since the last
    one, and leave to the rules what has waited past its deadline."""
    if not sim.state.minds.waiting:
        return
    sim.look_around()  # carrying out an answer may need to know who is where
    for w in list(sim.state.minds.waiting):
        ready = sim.minds.answer_to(w, sim.clock.tick)
        if ready is None and sim.clock.tick >= w.deadline_tick:
            sim.minds.calls.drop(w.no)
            ready = _Ready(Arrival(None, LATE, "no answer before the deadline"), sim.clock.tick)
        if ready is not None:
            _settle_one(sim, w, ready)


def settle(sim: Simulation) -> None:
    """Later in a tick: settle what needs no call and, with `minds.wait`, wait
    for the answers to everything else that was asked."""
    desk = sim.minds
    for _ in range(MAX_ROUNDS):
        due = [w for w in sim.state.minds.waiting if desk.cfg.wait or not w.sent]
        if not due:
            return
        if desk.cfg.wait:
            desk.wait_for(due)
        for w in due:
            _settle_now(sim, w)


def _settle_now(sim: Simulation, w: Waiting) -> Verdict | None:
    if all(w.no != other.no for other in sim.state.minds.waiting):
        return None  # settled in the meantime
    ready = sim.minds.answer_to(w, sim.clock.tick)
    if ready is None:  # only in a replay that has no record of it
        ready = _Ready(Arrival(None, "error", "no recorded answer"), sim.clock.tick)
    return _settle_one(sim, w, ready, at_once=True)


def _settle_one(
    sim: Simulation, w: Waiting, ready: _Ready, *, at_once: bool = False
) -> Verdict | None:
    """Carry out one question's outcome and record it. Returns the model's
    verdict, if there is one that can still be used."""
    state = sim.state.minds
    state.waiting.remove(w)
    spec = sim.minds.kinds[w.request.kind]
    c = sim.citizens[w.request.citizen_id]
    arrival = ready.arrival
    by: DecidedBy = "fallback"
    reason, error = arrival.reason, arrival.error
    verdict: Verdict | None = None
    if ready.picks is not None:
        by = "cache"
        verdict = Verdict(ready.picks, by, ready.why)
    elif arrival.result is not None:
        try:
            answer = parse_answer(w.request, arrival.result.raw_text[:RAW_KEPT])
        except ValueError as exc:
            reason, error = INVALID, str(exc)[:200]
        else:
            by, reason, error = "model", None, None
            verdict = Verdict(answer.picks, by, answer.why)
            if w.same_as is not None:
                state.cache[w.same_as] = CachedAnswer(
                    tick=sim.clock.tick, picks=answer.picks, why=answer.why
                )

    usable = c.alive and verdict is not None
    if verdict is not None and c.alive and not (w.standing and at_once):
        usable = spec.carry_out(sim, c, verdict, w.data)
    if verdict is not None and not usable:
        by, reason = "fallback", LATE if w.standing else OUTDATED
    if not usable and c.alive and not w.standing:
        spec.carry_out(sim, c, by_rules(w.request.stand_in, "fallback"), w.data)

    _record(sim, w, arrival, by, reason, error)
    shown = verdict if verdict is not None and usable else by_rules(w.request.stand_in, by)
    _tell(sim, c, spec, w, shown, by, reason, arrival.latency_ms)
    return verdict if usable else None


def by_rules(rule: str | None, by: DecidedBy) -> Verdict:
    return Verdict([Pick(key=rule)] if rule else [], by)


def _record(
    sim: Simulation,
    w: Waiting,
    arrival: Arrival,
    by: DecidedBy,
    reason: str | None,
    error: str | None,
) -> None:
    kind = _stats(sim.state.minds, w.request.kind)
    if by == "model":
        kind.model += 1
    elif by == "cache":
        kind.cache += 1
    else:
        kind.fallback[reason or "error"] = kind.fallback.get(reason or "error", 0) + 1
        sim.citizens[w.request.citizen_id].model_fallbacks += 1
    if arrival.result is not None:
        kind.latency_ms += arrival.latency_ms
    # A call given up on may still be billed.
    given_up = w.sent and arrival.result is None and arrival.reason in (LATE, "timeout")
    cost = w.reserve if given_up else 0
    sim.cognition.record_mind(
        w.request,
        sim.clock.tick,
        arrival.result,
        called=w.sent,
        cost=cost if arrival.cost is None else arrival.cost,
        decided_by=by,
        reason=reason,
        error=error,
        latency_ms=arrival.latency_ms,
    )


def _tell(
    sim: Simulation,
    c: Citizen,
    spec: DecisionKind,
    w: Waiting,
    verdict: Verdict,
    by: DecidedBy,
    reason: str | None,
    latency_ms: int,
) -> None:
    """Keep the decision in the citizen's log and show it in the event feed."""
    said = {o.key: o.text for o in w.request.options}
    choice = "; ".join(said[p.key] for p in verdict.picks if p.key in said)
    choice = choice or ("as usual" if by == "fallback" else "nothing")
    c.mind_log.append(
        MindDecision(
            tick=sim.clock.tick,
            asked_tick=w.request.tick,
            kind=spec.name,
            question=w.request.question,
            choice=choice,
            decided_by=by,
            reason=reason,
            why=verdict.why,
            latency_ms=latency_ms,
        )
    )
    del c.mind_log[: -sim.cfg.minds.log_kept]
    data: dict[str, int | float | str | bool | None] = {
        "kind": spec.name,
        "decided_by": by,
        "provider": sim.cognition.provider.name,
    }
    if by == "fallback":
        because = (reason or "error").replace("_", " ")
        sim.emit(
            EventType.COGNITION_FALLBACK,
            f"{c.name} went by habit: {spec.label.lower()} ({because}).",
            [c.id],
            c.location_id,
            data={**data, "reason": reason},
            importance=0.1,
        )
        return
    sim.emit(
        EventType.COGNITION_DECISION,
        f"{c.name} thought about it ({spec.label.lower()}) and chose: {choice}.",
        [c.id],
        c.location_id,
        data={**data, "rationale": verdict.why},
        importance=0.4 if by == "model" else 0.15,
    )


def _stats(state: MindsState, kind: str) -> KindStats:
    return state.kinds.setdefault(kind, KindStats())


def new_day(sim: Simulation) -> None:
    state = sim.state.minds
    state.calls_today = {}
    ttl = sim.cfg.minds.cache_ticks
    state.cache = {k: a for k, a in state.cache.items() if sim.clock.tick - a.tick < ttl}
