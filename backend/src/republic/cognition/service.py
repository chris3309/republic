"""Tier 3 orchestration: budgets, concurrency, timeouts, validation, recording.

Results are always returned in request order, regardless of which provider
call finishes first, so concurrency never changes the outcome of a run.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from functools import partial

from pydantic import BaseModel, Field

from republic.cognition.biography import BiographyRequest
from republic.cognition.calls import CallGate, Stopwatch, stoppable
from republic.cognition.mind import MindRequest
from republic.cognition.performance import RequestMonitor
from republic.cognition.provider import (
    CognitionProvider,
    CognitionRequest,
    CognitionResponse,
    ProviderResult,
    parse_response,
)
from republic.cognition.speech import SpeechRequest
from republic.simulation.config import CognitionConfig


class CognitionRecord(BaseModel):
    tick: int
    citizen_id: str
    trigger: str
    request_hash: str
    provider: str
    raw_text: str
    tokens_in: int
    tokens_out: int
    cost_micro_usd: int
    valid: bool
    error: str | None = None
    # Who settled the decision: "model", "cache" (an earlier answer) or
    # "fallback" (the rules, for `reason`). None in records from older runs.
    decided_by: str | None = None
    reason: str | None = None
    # For a model mind's question: when it was asked. `tick` is when the
    # answer was used, which can be later (minds/desk.py).
    asked_tick: int | None = None
    # False if no model ever worked on it (None in records from older runs).
    called: bool | None = None
    latency_ms: int = 0

    def as_result(self) -> ProviderResult:
        return ProviderResult(
            raw_text=self.raw_text,
            tokens_in=self.tokens_in,
            tokens_out=self.tokens_out,
            cost_micro_usd=self.cost_micro_usd,
            latency_ms=self.latency_ms,
        )


class CognitionStats(BaseModel):
    calls: int = 0
    failures: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_micro_usd: int = 0
    calls_today: int = 0
    cost_today_micro_usd: int = 0
    # Conversation lines written by a model (also counted in `calls`).
    speech_calls: int = 0
    speech_calls_today: int = 0
    # Questions to model minds (also counted in `calls`).
    mind_calls: int = 0
    budget_denials: int = 0
    peak_call_micro_usd: int = 0


class CognitionState(BaseModel):
    stats: CognitionStats = Field(default_factory=CognitionStats)
    records: list[CognitionRecord] = []


class Outcome(BaseModel):
    request: CognitionRequest
    response: CognitionResponse | None
    error: str | None
    denied: bool = False


RecordSink = Callable[[CognitionRecord], None]

# Recorded for a line the model was never asked for (see `SpeechRound`).
OUT_OF_TIME = "no time left this tick"
RAW_KEPT = 2000  # characters of an answer that are recorded


# Recorded for a line left to the rules because decisions were still waiting
# for the model (see `minds/desk.py`).
QUEUE_FULL = "queue_full"


class NotAskedError(Exception):
    """The model was never asked for a line, so it used up no budget."""


class OutOfTimeError(NotAskedError):
    """This tick's time for model-written lines ran out before the line was asked for."""

    def __init__(self) -> None:
        super().__init__(OUT_OF_TIME)


class QueueFullError(NotAskedError):
    """More pressing questions were waiting for the model."""

    def __init__(self) -> None:
        super().__init__(QUEUE_FULL)


class ReplayCognitionProvider:
    """Replays recorded responses: a finished run can be re-run with no model."""

    name = "replay"

    def __init__(self, records: list[CognitionRecord]) -> None:
        self._by_key = {
            (r.tick, r.citizen_id, r.trigger): r for r in records if r.asked_tick is None
        }
        self._minds = {
            (r.asked_tick, r.citizen_id, r.trigger): r for r in records if r.asked_tick is not None
        }
        # Report the original provider's name so replayed events are identical.
        if records:
            self.name = records[0].provider

    def decide(self, request: CognitionRequest) -> ProviderResult:
        return self._lookup(request.tick, request.citizen_id, request.trigger)

    def speak(self, request: SpeechRequest) -> ProviderResult:
        return self._lookup(request.tick, request.citizen_id, request.trigger)

    def recorded_answer(self, request: MindRequest) -> CognitionRecord | None:
        """How a question to a model mind was settled, and at which tick."""
        return self._minds.get((request.tick, request.citizen_id, request.trigger))

    def _lookup(self, tick: int, citizen_id: str, trigger: str) -> ProviderResult:
        rec = self._by_key.get((tick, citizen_id, trigger))
        if rec is None:
            raise LookupError("no recorded response for this request")
        # Treat lines nobody asked for as the run did: not a call, not counted as one.
        if rec.error == OUT_OF_TIME:
            raise OutOfTimeError
        if rec.error == QUEUE_FULL:
            raise QueueFullError
        return rec.as_result()


class SpeechRound:
    """The model calls of one tick's conversations, sharing one deadline.

    Lines of a conversation are asked for one after another, so without a
    shared deadline a slow model could hold up a tick for a timeout per line.
    A call still running at the deadline counts as timed out, and lines not yet
    asked for raise `OutOfTimeError`. The rule-based speaker takes over both.
    """

    def __init__(
        self,
        service: CognitionService,
        seconds: float | None = None,
        *,
        queue_full: bool = False,
    ) -> None:
        self._service = service
        # With less time than usual, a line that would not be ready is not asked for.
        self._hurried = seconds is not None
        limit = service.config.timeout_seconds
        self._deadline = time.monotonic() + (limit if seconds is None else min(limit, seconds))
        self._queue_full = queue_full
        # Calls get threads of their own, so that a late one can be left behind.
        # No line is asked for after the deadline, so late ones never block others.
        self._pool = ThreadPoolExecutor(max_workers=max(1, service.config.max_concurrency))

    def __enter__(self) -> SpeechRound:
        return self

    def __exit__(self, *exc: object) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)

    def speak(self, request: SpeechRequest) -> ProviderResult:
        """Safe to call from the threads that plan conversations in parallel."""
        speak = getattr(self._service.provider, "speak", None)
        if speak is None:
            raise LookupError("provider cannot speak")
        if isinstance(self._service.provider, ReplayCognitionProvider):
            result: ProviderResult = speak(request)  # answers at once: no clock involved
            return result
        if self._queue_full:
            raise QueueFullError
        service = self._service
        if not self._time_enough():
            raise OutOfTimeError
        place = service.gate.enter(self._left())
        if place is None:
            raise OutOfTimeError
        if not self._time_enough():  # waiting for a place took some of it
            service.gate.leave(place)
            raise OutOfTimeError
        monitor = service.monitor
        key = monitor.start(request)
        stop = threading.Event()
        call = self._pool.submit(service.run_call, place, stop, key, partial(speak, request))
        try:
            return call.result(timeout=self._left())
        except FutureTimeout:
            stop.set()
            timeout = TimeoutError("provider timed out")
            monitor.finish(key, timeout)
            raise timeout from None

    def _left(self) -> float:
        return max(0.0, self._deadline - time.monotonic())

    def _time_enough(self) -> bool:
        needed = self._service.stopwatch.usual() if self._hurried else 0.0
        return self._left() > needed


class CognitionService:
    def __init__(
        self,
        provider: CognitionProvider,
        config: CognitionConfig,
        state: CognitionState,
    ) -> None:
        self.provider = provider
        self.monitor = RequestMonitor()
        self.config = config
        self.state = state
        # A call may take a timeout per try, and a little more in between.
        self.gate = CallGate(
            lambda: config.max_concurrency,
            lambda: config.timeout_seconds * (config.max_retries + 1) + 10,
        )
        self.stopwatch = Stopwatch()
        self._sinks: list[RecordSink] = []

    def add_sink(self, sink: RecordSink) -> None:
        self._sinks.append(sink)

    def run_call(
        self,
        place: int,
        stop: threading.Event,
        key: int,
        call: Callable[[], ProviderResult],
    ) -> ProviderResult:
        """One call, on a thread of its own and from a place at the gate."""
        started = time.monotonic()
        try:
            with stoppable(stop):
                result = self.monitor.run(key, call)
            self.stopwatch.note(time.monotonic() - started, finished=True)
            return result
        except Exception:
            if stop.is_set():
                self.stopwatch.note(time.monotonic() - started, finished=False)
            raise
        finally:
            self.gate.leave(place)

    def has_global_budget(self, pending: int = 0) -> bool:
        """Count queued decisions here. Reserve money when dispatching each round."""
        stats, cfg = self.state.stats, self.config
        return stats.calls_today + pending < cfg.global_daily_budget and self.remaining_money() > 0

    def remaining_money(self) -> int:
        stats, cfg = self.state.stats, self.config
        return max(
            0,
            min(
                cfg.daily_cost_budget_micro_usd - stats.cost_today_micro_usd,
                cfg.total_cost_budget_micro_usd - stats.cost_micro_usd,
            ),
        )

    def reserve_for(
        self, request: CognitionRequest | SpeechRequest | MindRequest | BiographyRequest
    ) -> int:
        # Custom providers may report usage without offering an advance quote.
        quote = getattr(self.provider, "cost_reserve", None)
        estimate = int(quote(request)) if quote is not None else 0
        return max(estimate, self.state.stats.peak_call_micro_usd)

    def _charge(self, cost: int) -> None:
        stats = self.state.stats
        stats.cost_micro_usd += cost
        stats.cost_today_micro_usd += cost
        stats.peak_call_micro_usd = max(stats.peak_call_micro_usd, cost)

    def reset_daily(self) -> None:
        self.state.stats.calls_today = 0
        self.state.stats.cost_today_micro_usd = 0
        self.state.stats.speech_calls_today = 0

    # -- conversation lines -------------------------------------------------
    def speaks(self) -> bool:
        """True when a real model (not the rule-based mock) can write lines."""
        provider = self.provider
        return (
            provider.name != "mock"
            and hasattr(provider, "speak")
            and getattr(provider, "available", True)
        )

    def speech_room(self, daily_cap: int, allotted: int) -> int:
        """How many more model-written lines today, counting ones already allotted."""
        if not self.remaining_money():
            return 0
        return max(0, daily_cap - self.state.stats.speech_calls_today - allotted)

    def speech_round(
        self, seconds: float | None = None, *, queue_full: bool = False
    ) -> SpeechRound:
        """Open the one round of model-written lines for this tick's conversations."""
        return SpeechRound(self, seconds, queue_full=queue_full)

    # -- biographies (story/summary.py) ----------------------------------------
    def write_biography(self, request: BiographyRequest) -> ProviderResult:
        """One call for someone looking at the town, on the caller's own thread.

        It gets the next free place at the gate, since someone is waiting for it at
        their screen. The town waits for that one call at most. It changes nothing
        the simulation reads: no statistics, no record, no charge to the run's
        budget, and it does not count in how long a call usually takes.
        """
        write = getattr(self.provider, "write", None)
        if write is None:
            raise LookupError("provider cannot write biographies")
        place = self.gate.enter(self.config.timeout_seconds, ahead=True)
        if place is None:
            raise QueueFullError
        try:
            result: ProviderResult = self.monitor.run(
                self.monitor.start(request), partial(write, request)
            )
            return result
        finally:
            self.gate.leave(place)

    # -- questions to model minds (minds/desk.py) ------------------------------
    def can_answer(self) -> bool:
        provider = self.provider
        return getattr(provider, "available", True) and (
            hasattr(provider, "answer") or hasattr(provider, "recorded_answer")
        )

    def answerer(self) -> Callable[[MindRequest], ProviderResult]:
        answer: Callable[[MindRequest], ProviderResult] | None = getattr(
            self.provider, "answer", None
        )
        if answer is None:
            raise LookupError("provider cannot answer questions to model minds")
        return answer

    def record_mind(
        self,
        request: MindRequest,
        tick: int,
        result: ProviderResult | None,
        *,
        called: bool,
        cost: int,
        decided_by: str,
        reason: str | None,
        error: str | None,
        latency_ms: int,
    ) -> None:
        """Book and record how one question was settled. `cost` is what to charge
        for a call that brought no result (a provider may still bill it)."""
        stats = self.state.stats
        if called:
            stats.calls += 1
            stats.mind_calls += 1
            if result is None or error is not None:
                stats.failures += 1
        if result is not None:
            stats.tokens_in += result.tokens_in
            stats.tokens_out += result.tokens_out
            cost = result.cost_micro_usd
        self._charge(cost)
        self._add_record(
            CognitionRecord(
                tick=tick,
                citizen_id=request.citizen_id,
                trigger=request.trigger,
                request_hash=request.request_hash(),
                provider=self.provider.name,
                raw_text=result.raw_text[:RAW_KEPT] if result is not None else "",
                tokens_in=result.tokens_in if result is not None else 0,
                tokens_out=result.tokens_out if result is not None else 0,
                cost_micro_usd=cost,
                valid=decided_by in ("model", "cache"),
                error=error,
                decided_by=decided_by,
                reason=reason,
                asked_tick=request.tick,
                called=called,
                latency_ms=latency_ms,
            )
        )

    def record_speech(
        self,
        request: SpeechRequest,
        result: ProviderResult | Exception,
        valid: bool,
        error: str | None,
        timeout_cost: int = 0,
    ) -> None:
        if isinstance(result, NotAskedError):
            # The model was never asked, so this uses up no budget.
            reason = "queue_full" if isinstance(result, QueueFullError) else "late"
            self._store(request, "", 0, 0, 0, valid=False, error=error, reason=reason)
            return
        stats = self.state.stats
        stats.calls += 1
        stats.speech_calls += 1
        stats.speech_calls_today += 1
        if isinstance(result, Exception):
            stats.failures += 1
            self._charge(timeout_cost)
            reason = "timeout" if isinstance(result, TimeoutError) else "error"
            self._store(request, "", 0, 0, timeout_cost, valid=False, error=error, reason=reason)
            return
        stats.tokens_in += result.tokens_in
        stats.tokens_out += result.tokens_out
        self._charge(result.cost_micro_usd)
        if not valid:
            stats.failures += 1
        self._store(
            request,
            result.raw_text[:RAW_KEPT],
            result.tokens_in,
            result.tokens_out,
            result.cost_micro_usd,
            valid=valid,
            error=error,
            latency_ms=result.latency_ms,
        )

    def decide_batch(self, requests: list[CognitionRequest]) -> list[Outcome]:
        outcomes: list[Outcome] = []
        width = max(1, self.config.max_concurrency)
        while len(outcomes) < len(requests):
            start = len(outcomes)
            remaining = self.remaining_money()
            wave: list[CognitionRequest] = []
            reserves: list[int] = []
            for req in requests[start : start + width]:
                reserve = self.reserve_for(req)
                if not remaining or reserve > remaining:
                    break
                wave.append(req)
                reserves.append(reserve)
                remaining -= reserve
                # Learn the first actual price before multiplying it across workers.
                if not self.state.stats.calls and self.provider.name != "mock":
                    break
            if not wave:
                self.state.stats.budget_denials += 1
                outcomes.append(
                    Outcome(
                        request=requests[start],
                        response=None,
                        error="cost budget reached",
                        denied=True,
                    )
                )
                continue
            results = self._call_concurrently(wave)
            for req, res, reserve in zip(wave, results, reserves, strict=True):
                outcomes.append(self._finish(req, res, reserve))
        return outcomes

    def _call_concurrently(
        self, requests: list[CognitionRequest]
    ) -> list[ProviderResult | Exception]:
        """Wait at most one timeout for this round, even if there is only one call."""
        deadline = time.monotonic() + self.config.timeout_seconds
        pool = ThreadPoolExecutor(max_workers=len(requests))
        try:
            futures = {}
            stops: dict[int, threading.Event] = {}
            for request in requests:
                key = self.monitor.start(request)
                stops[key] = threading.Event()
                futures[key] = pool.submit(self._decide, request, key, stops[key])
            results: list[ProviderResult | Exception] = []
            for key, fut in futures.items():
                try:
                    left = max(0.0, deadline - time.monotonic())
                    results.append(fut.result(timeout=left))
                except FutureTimeout:
                    stops[key].set()
                    timeout = TimeoutError("provider timed out")
                    self.monitor.finish(key, timeout)
                    results.append(timeout)
                except Exception as exc:
                    results.append(exc)
            return results
        finally:
            # Don't wait for calls that timed out; drop ones not started yet.
            pool.shutdown(wait=False, cancel_futures=True)

    def _decide(self, request: CognitionRequest, key: int, stop: threading.Event) -> ProviderResult:
        with stoppable(stop):
            return self.monitor.run(key, partial(self.provider.decide, request))

    def _finish(
        self, request: CognitionRequest, res: ProviderResult | Exception, reserve: int
    ) -> Outcome:
        stats = self.state.stats
        stats.calls += 1
        stats.calls_today += 1
        if isinstance(res, Exception):
            stats.failures += 1
            # A provider may still bill a timed-out request.
            cost = reserve if isinstance(res, TimeoutError) else 0
            self._charge(cost)
            reason = "timeout" if isinstance(res, TimeoutError) else "error"
            self._store(request, "", 0, 0, cost, valid=False, error=str(res)[:200], reason=reason)
            return Outcome(request=request, response=None, error=str(res)[:200])
        stats.tokens_in += res.tokens_in
        stats.tokens_out += res.tokens_out
        self._charge(res.cost_micro_usd)
        error: str | None = None
        response: CognitionResponse | None = None
        try:
            response = parse_response(res.raw_text)
            allowed = {a.id for a in request.allowed_actions}
            if response.action_id not in allowed:
                error = f"action {response.action_id!r} is not one of the allowed actions"
                response = None
        except ValueError as exc:
            error = str(exc)[:200]
        if response is None:
            stats.failures += 1
        self._store(
            request,
            res.raw_text[:RAW_KEPT],
            res.tokens_in,
            res.tokens_out,
            res.cost_micro_usd,
            valid=response is not None,
            error=error,
            latency_ms=res.latency_ms,
        )
        return Outcome(request=request, response=response, error=error)

    def _store(
        self,
        request: CognitionRequest | SpeechRequest,
        raw: str,
        tokens_in: int,
        tokens_out: int,
        cost: int,
        valid: bool,
        error: str | None,
        reason: str = "invalid",
        latency_ms: int = 0,
    ) -> None:
        rec = CognitionRecord(
            tick=request.tick,
            citizen_id=request.citizen_id,
            trigger=request.trigger,
            request_hash=request.request_hash(),
            provider=self.provider.name,
            raw_text=raw,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost_micro_usd=cost,
            valid=valid,
            error=error,
            decided_by="model" if valid else "fallback",
            reason=None if valid else reason,
            latency_ms=latency_ms,
        )
        self._add_record(rec)

    def _add_record(self, rec: CognitionRecord) -> None:
        self.state.records.append(rec)
        for sink in self._sinks:
            sink(rec)
