"""Model calls that run while the town goes on.

`CallBoard` starts as many questions as there are places at the provider
(cognition/calls.py), the one that is needed first next. Each call runs on a
thread of its own, so a call that hangs can be left behind: it counts as timed
out `timeout_seconds` after it started. It keeps its place until it has really
ended, because until then the model is still busy with it.

This is the only part of `minds/` that knows about real time. The simulation
only ever asks "has this been answered?", and the tick at which it uses an
answer is recorded.

Python notes: a `Condition` is a lock threads can also wait on: `wait()` lets
go of the lock until another thread calls `notify_all()`. `heapq` keeps the
smallest entry first. A daemon thread does not keep the program from ending.
"""

from __future__ import annotations

import heapq
import threading
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import partial

from republic.cognition.mind import MindRequest
from republic.cognition.provider import ProviderResult
from republic.cognition.service import CognitionService

Rank = tuple[int, int]  # lower goes to the model first


@dataclass(frozen=True, slots=True)
class Arrival:
    """What came back for a question: a result, or the reason there is none."""

    result: ProviderResult | None
    reason: str | None = None
    error: str | None = None
    latency_ms: int = 0
    called: bool = True  # False: no model ever worked on it
    cost: int | None = None  # in a replay: what a call without a result was charged


@dataclass(slots=True)
class _Call:
    key: int  # at the monitor (cognition/performance.py)
    started: float = field(default_factory=time.monotonic)
    stop: threading.Event = field(default_factory=threading.Event)

    def seconds(self) -> float:
        return time.monotonic() - self.started


class CallBoard:
    def __init__(self, service: CognitionService) -> None:
        self._service = service
        self._changed = threading.Condition()
        self._queue: list[tuple[Rank, int, MindRequest]] = []  # a heap
        self._running: dict[int, _Call] = {}
        self._done: dict[int, Arrival] = {}
        service.gate.on_free.append(self._place_is_free)

    def send(self, no: int, rank: Rank, request: MindRequest) -> None:
        with self._changed:
            heapq.heappush(self._queue, (rank, no, request))
            self._start_next()

    def drop(self, no: int) -> bool:
        """Forget a question. True if a model has worked on it."""
        with self._changed:
            waiting = len(self._queue)
            self._queue = [entry for entry in self._queue if entry[1] != no]
            heapq.heapify(self._queue)
            self._done.pop(no, None)
            call = self._running.pop(no, None)
            if call is not None:
                call.stop.set()
                self._service.monitor.finish(call.key, TimeoutError("answer no longer needed"))
            return len(self._queue) == waiting

    def take(self, no: int) -> Arrival | None:
        with self._changed:
            self._give_up_on_late_calls()
            return self._done.pop(no, None)

    def not_started(self) -> int:
        with self._changed:
            return len(self._queue)

    def wait_for(self, numbers: Iterable[int]) -> None:
        """Block until each of these has been answered or has timed out."""
        wanted = list(numbers)
        with self._changed:
            while True:
                self._give_up_on_late_calls()
                open_calls = [*self._running, *(no for _, no, _ in self._queue)]
                if not any(no in open_calls for no in wanted):
                    return
                longest = max((c.seconds() for c in self._running.values()), default=0.0)
                left = self._service.config.timeout_seconds - longest
                self._changed.wait(timeout=max(0.001, left))

    def seconds_left(self) -> dict[int, float]:
        """How long each open question will take to be answered, going by how
        long the latest calls took and what is in front of it."""
        with self._changed:
            self._give_up_on_late_calls()
            so_far = {no: call.seconds() for no, call in self._running.items()}
            # Before the first answer all there is to go by is how long it is taking.
            usual = max(self._service.stopwatch.usual(), *so_far.values(), 0.0)
            left = {no: max(usual - s, usual / 4) for no, s in so_far.items()}
            places = max(1, self._service.config.max_concurrency)
            free_at = [*left.values(), *[0.0] * (places - len(left))]
            heapq.heapify(free_at)
            for _, no, _ in sorted(self._queue, key=lambda entry: entry[:2]):
                left[no] = heapq.heappop(free_at) + usual
                heapq.heappush(free_at, left[no])
            return left

    def _place_is_free(self) -> None:
        with self._changed:
            self._start_next()
            self._changed.notify_all()

    # -- the methods below expect the lock to be held -----------------------
    def _start_next(self) -> None:
        while self._queue:
            place = self._service.gate.enter()
            if place is None:
                return
            _, no, request = heapq.heappop(self._queue)
            call = self._running[no] = _Call(self._service.monitor.start(request))
            threading.Thread(
                target=self._run, args=(no, place, call, request), name=f"mind-{no}", daemon=True
            ).start()

    def _give_up_on_late_calls(self) -> None:
        limit = self._service.config.timeout_seconds
        for no, call in list(self._running.items()):
            if call.seconds() >= limit:
                del self._running[no]
                call.stop.set()
                self._done[no] = Arrival(
                    None, "timeout", "provider timed out", round(call.seconds() * 1000)
                )
                self._service.monitor.finish(call.key, TimeoutError("provider timed out"))
        self._start_next()

    # -- on the call's own thread --------------------------------------------
    def _run(self, no: int, place: int, call: _Call, request: MindRequest) -> None:
        try:
            answer = partial(self._answer, request)
            result = self._service.run_call(place, call.stop, call.key, answer)
            arrival = Arrival(result, latency_ms=round(call.seconds() * 1000))
        except Exception as exc:  # any provider failure means: use the rules
            reason = "timeout" if isinstance(exc, TimeoutError) else "error"
            arrival = Arrival(None, reason, str(exc)[:200], round(call.seconds() * 1000))
        with self._changed:
            if self._running.pop(no, None) is not None:  # otherwise nobody waits for it any more
                self._done[no] = arrival
            self._changed.notify_all()

    def _answer(self, request: MindRequest) -> ProviderResult:
        return self._service.answerer()(request)
