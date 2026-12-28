"""Tier 3 orchestration: budgets, concurrency, timeouts, validation, recording.

Results are always returned in request order, regardless of which provider
call finishes first, so concurrency never changes the outcome of a run.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout

from pydantic import BaseModel, Field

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
    budget_denials: int = 0


class CognitionState(BaseModel):
    stats: CognitionStats = Field(default_factory=CognitionStats)
    records: list[CognitionRecord] = []


class Outcome(BaseModel):
    request: CognitionRequest
    response: CognitionResponse | None
    error: str | None


RecordSink = Callable[[CognitionRecord], None]


class ReplayCognitionProvider:
    """Replays recorded responses: a finished run can be re-run with no model."""

    name = "replay"

    def __init__(self, records: list[CognitionRecord]) -> None:
        self._by_key = {(r.tick, r.citizen_id, r.trigger): r for r in records}
        # Report the original provider's name so replayed events are identical.
        if records:
            self.name = records[0].provider

    def decide(self, request: CognitionRequest) -> ProviderResult:
        return self._lookup(request.tick, request.citizen_id, request.trigger)

    def speak(self, request: SpeechRequest) -> ProviderResult:
        return self._lookup(request.tick, request.citizen_id, request.trigger)

    def _lookup(self, tick: int, citizen_id: str, trigger: str) -> ProviderResult:
        rec = self._by_key.get((tick, citizen_id, trigger))
        if rec is None:
            raise LookupError("no recorded response for this request")
        return ProviderResult(
            raw_text=rec.raw_text,
            tokens_in=rec.tokens_in,
            tokens_out=rec.tokens_out,
            cost_micro_usd=rec.cost_micro_usd,
        )


class CognitionService:
    def __init__(
        self,
        provider: CognitionProvider,
        config: CognitionConfig,
        state: CognitionState,
    ) -> None:
        self.provider = provider
        self.config = config
        self.state = state
        self._sinks: list[RecordSink] = []

    def add_sink(self, sink: RecordSink) -> None:
        self._sinks.append(sink)

    def has_global_budget(self, pending: int = 0) -> bool:
        """Room for one more call today, counting calls already queued this tick.

        Money caps are checked against what has been spent so far. Run one at a
        time (max_concurrency 1), a batch stops at the cap; run concurrently,
        the last batch before a cap can finish slightly past it.
        """
        stats, cfg = self.state.stats, self.config
        return (
            stats.calls_today + pending < cfg.global_daily_budget
            and stats.cost_today_micro_usd < cfg.daily_cost_budget_micro_usd
            and stats.cost_micro_usd < cfg.total_cost_budget_micro_usd
        )

    def _within_money_caps(self) -> bool:
        stats, cfg = self.state.stats, self.config
        return (
            stats.cost_today_micro_usd < cfg.daily_cost_budget_micro_usd
            and stats.cost_micro_usd < cfg.total_cost_budget_micro_usd
        )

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
        stats, cfg = self.state.stats, self.config
        if (
            stats.cost_today_micro_usd >= cfg.daily_cost_budget_micro_usd
            or stats.cost_micro_usd >= cfg.total_cost_budget_micro_usd
        ):
            return 0
        return max(0, daily_cap - stats.speech_calls_today - allotted)

    def record_speech(
        self,
        request: SpeechRequest,
        result: ProviderResult | Exception,
        valid: bool,
        error: str | None,
    ) -> None:
        stats = self.state.stats
        stats.calls += 1
        stats.speech_calls += 1
        stats.speech_calls_today += 1
        if isinstance(result, Exception):
            stats.failures += 1
            self._store(request, "", 0, 0, 0, valid=False, error=error)
            return
        stats.tokens_in += result.tokens_in
        stats.tokens_out += result.tokens_out
        stats.cost_micro_usd += result.cost_micro_usd
        stats.cost_today_micro_usd += result.cost_micro_usd
        if not valid:
            stats.failures += 1
        self._store(
            request,
            result.raw_text[:2000],
            result.tokens_in,
            result.tokens_out,
            result.cost_micro_usd,
            valid=valid,
            error=error,
        )

    def decide_batch(self, requests: list[CognitionRequest]) -> list[Outcome]:
        if not requests:
            return []
        results: list[ProviderResult | Exception] = []
        if self.config.max_concurrency <= 1 or len(requests) == 1:
            # One at a time: stop calling as soon as a money cap is reached, so
            # a large batch cannot run far past it.
            sequential: list[Outcome] = []
            for req in requests:
                if not self._within_money_caps():
                    self.state.stats.budget_denials += 1
                    sequential.append(
                        Outcome(request=req, response=None, error="cost budget reached")
                    )
                    continue
                sequential.append(self._finish(req, self._call(req)))
            return sequential
        else:
            results = self._call_concurrently(requests)

        outcomes: list[Outcome] = []
        for req, res in zip(requests, results, strict=True):
            outcomes.append(self._finish(req, res))
        return outcomes

    def _call_concurrently(
        self, requests: list[CognitionRequest]
    ) -> list[ProviderResult | Exception]:
        """Call the provider for every request, `max_concurrency` at a time.

        The whole batch gets one deadline: `timeout_seconds` for each round of
        `max_concurrency` calls. A call still running at the deadline counts
        as timed out and the tick goes on without it (that citizen falls back
        to Tier 2); its thread is left to finish on its own in the background
        and its answer is thrown away. Before, the tick waited for every slow
        call even after it had timed out.
        """
        workers = self.config.max_concurrency
        rounds = -(-len(requests) // workers)  # ceiling division
        deadline = time.monotonic() + self.config.timeout_seconds * rounds
        pool = ThreadPoolExecutor(max_workers=workers)
        try:
            futures = [pool.submit(self.provider.decide, r) for r in requests]
            results: list[ProviderResult | Exception] = []
            for fut in futures:
                try:
                    left = max(0.0, deadline - time.monotonic())
                    results.append(fut.result(timeout=left))
                except FutureTimeout:
                    results.append(TimeoutError("provider timed out"))
                except Exception as exc:
                    results.append(exc)
            return results
        finally:
            # Don't wait for calls that timed out; drop ones not started yet.
            pool.shutdown(wait=False, cancel_futures=True)

    def _call(self, request: CognitionRequest) -> ProviderResult | Exception:
        started = time.monotonic()
        try:
            result = self.provider.decide(request)
        except Exception as exc:
            return exc
        if time.monotonic() - started > self.config.timeout_seconds:
            return TimeoutError("provider timed out")
        return result

    def _finish(self, request: CognitionRequest, res: ProviderResult | Exception) -> Outcome:
        stats = self.state.stats
        stats.calls += 1
        stats.calls_today += 1
        if isinstance(res, Exception):
            stats.failures += 1
            self._store(request, "", 0, 0, 0, valid=False, error=str(res)[:200])
            return Outcome(request=request, response=None, error=str(res)[:200])
        stats.tokens_in += res.tokens_in
        stats.tokens_out += res.tokens_out
        stats.cost_micro_usd += res.cost_micro_usd
        stats.cost_today_micro_usd += res.cost_micro_usd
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
            res.raw_text[:2000],
            res.tokens_in,
            res.tokens_out,
            res.cost_micro_usd,
            valid=response is not None,
            error=error,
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
        )
        self.state.records.append(rec)
        for sink in self._sinks:
            sink(rec)
