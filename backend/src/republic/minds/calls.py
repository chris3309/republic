"""Model calls that run while the town goes on.

`CallBoard` keeps at most `max_concurrency` questions with the provider and
starts the most urgent one next. Each call runs on a thread of its own, so a
call that hangs can be left behind: it counts as timed out `timeout_seconds`
after it started and frees its place.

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
from dataclasses import dataclass
from functools import partial

from republic.cognition.mind import MindRequest
from republic.cognition.provider import ProviderResult
from republic.cognition.service import CognitionService


@dataclass(frozen=True, slots=True)
class Arrival:
    """What came back for a question: a result, or the reason there is none."""

    result: ProviderResult | None
    reason: str | None = None
    error: str | None = None
    latency_ms: int = 0
    cost: int | None = None  # in a replay: what a call without a result was charged


class CallBoard:
    def __init__(self, service: CognitionService) -> None:
        self._service = service
        self._changed = threading.Condition()
        self._queue: list[tuple[int, int, MindRequest]] = []  # a heap: (priority, no, request)
        self._running: dict[int, tuple[float, int]] = {}  # no -> (started, monitor key)
        self._done: dict[int, Arrival] = {}

    def send(self, no: int, priority: int, request: MindRequest) -> None:
        with self._changed:
            heapq.heappush(self._queue, (priority, no, request))
            self._start_next()

    def drop(self, no: int) -> bool:
        """Forget a question. True if a model was already working on it."""
        with self._changed:
            self._queue = [entry for entry in self._queue if entry[1] != no]
            heapq.heapify(self._queue)
            self._done.pop(no, None)
            entry = self._running.pop(no, None)
            if entry is not None:
                self._service.monitor.finish(entry[1], TimeoutError("answer no longer needed"))
            self._start_next()
            return entry is not None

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
                first = min((s for s, _ in self._running.values()), default=time.monotonic())
                left = first + self._service.config.timeout_seconds - time.monotonic()
                self._changed.wait(timeout=max(0.001, left))

    # -- the methods below expect the lock to be held -----------------------
    def _start_next(self) -> None:
        while self._queue and len(self._running) < max(1, self._service.config.max_concurrency):
            _, no, request = heapq.heappop(self._queue)
            key = self._service.monitor.start(request)
            self._running[no] = (time.monotonic(), key)
            threading.Thread(
                target=self._call, args=(no, key, request), name=f"mind-{no}", daemon=True
            ).start()

    def _give_up_on_late_calls(self) -> None:
        limit = self._service.config.timeout_seconds
        now = time.monotonic()
        for no, (started, key) in list(self._running.items()):
            if now - started >= limit:
                del self._running[no]
                self._done[no] = Arrival(
                    None, "timeout", "provider timed out", round((now - started) * 1000)
                )
                self._service.monitor.finish(key, TimeoutError("provider timed out"))
        self._start_next()

    # -- on the call's own thread --------------------------------------------
    def _call(self, no: int, key: int, request: MindRequest) -> None:
        started = time.monotonic()
        try:
            answer = self._service.answerer()
            result = self._service.monitor.run(key, partial(answer, request))
            arrival = Arrival(result, latency_ms=round((time.monotonic() - started) * 1000))
        except Exception as exc:  # any provider failure means: use the rules
            reason = "timeout" if isinstance(exc, TimeoutError) else "error"
            elapsed = round((time.monotonic() - started) * 1000)
            arrival = Arrival(None, reason, str(exc)[:200], elapsed)
        with self._changed:
            if self._running.pop(no, None) is not None:  # otherwise nobody waits for it any more
                self._done[no] = arrival
            self._start_next()
            self._changed.notify_all()
