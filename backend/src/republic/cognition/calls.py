"""Places at the model, and giving up on a call that takes too long.

A small machine answers one request at a time. When the town stops waiting for
an answer, the request is still there, and a new one on top only makes both
slower. So:

- `CallGate` hands out `max_concurrency` places, whoever is calling. A call
  that was given up keeps its place until it has really ended.
- `stoppable` and `check_wanted` let a provider notice that nobody waits for its
  answer any more, so it can hang up. Ollama then stops working on it.

Python notes: a `ContextVar` is a variable with a value of its own in every
thread, so a provider can look up "the call I am working on" without having it
passed in. A `Condition` is a lock threads can also wait on: `wait()` lets go of
the lock until another thread calls `notify_all()`.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar


class CallStoppedError(RuntimeError):
    """Nobody waits for this answer any more."""


_stop: ContextVar[threading.Event | None] = ContextVar("stop", default=None)


@contextmanager
def stoppable(stop: threading.Event) -> Iterator[None]:
    """Whatever this thread asks a provider in here ends early once `stop` is set."""
    token = _stop.set(stop)
    try:
        yield
    finally:
        _stop.reset(token)


def check_wanted() -> None:
    """For providers, between two steps of a call: raises if it has been given up."""
    stop = _stop.get()
    if stop is not None and stop.is_set():
        raise CallStoppedError("answer no longer needed")


class CallGate:
    """At most `places()` calls at once. One that never ends loses its place
    after `patience()` seconds, so that a hanging connection cannot block all others."""

    def __init__(self, places: Callable[[], int], patience: Callable[[], float]) -> None:
        self._places = places
        self._patience = patience
        self._changed = threading.Condition()
        self._inside: dict[int, float] = {}  # place -> since when
        self._next = 0
        self._ahead = 0  # callers waiting who go before everyone else
        # Called whenever a place becomes free, on the thread that freed it.
        self.on_free: list[Callable[[], None]] = []

    def enter(self, wait: float = 0.0, *, ahead: bool = False) -> int | None:
        """A place, or None if there is none within `wait` seconds.

        `ahead` gets the next place that becomes free. Without it a waiting caller
        may never get one: the town's questions take a free place at once.
        """
        until = time.monotonic() + wait
        with self._changed:
            self._ahead += ahead  # Python note: True counts as 1
            try:
                while self._taken() >= max(1, self._places()) or (self._ahead and not ahead):
                    left = until - time.monotonic()
                    if left <= 0:
                        return None
                    self._changed.wait(left)
                self._next += 1
                self._inside[self._next] = time.monotonic()
                return self._next
            finally:
                if ahead:
                    self._ahead -= 1
                    self._changed.notify_all()

    def leave(self, place: int) -> None:
        with self._changed:
            self._inside.pop(place, None)
            self._changed.notify_all()
        for tell in self.on_free:
            tell()

    def taken(self) -> int:
        with self._changed:
            return self._taken()

    def _taken(self) -> int:
        oldest = time.monotonic() - self._patience()
        return sum(1 for since in self._inside.values() if since > oldest)


class Stopwatch:
    """How long the latest calls took: what to expect of the next one."""

    def __init__(self, kept: int = 20) -> None:
        self._lock = threading.Lock()
        self._took: deque[float] = deque(maxlen=kept)

    def note(self, seconds: float, *, finished: bool) -> None:
        # A call that was given up took longer than this. That is only news if
        # it is already longer than usual.
        if finished or seconds > self.usual():
            with self._lock:
                self._took.append(seconds)

    def usual(self) -> float:
        """Seconds a call usually takes; 0 before the first one."""
        with self._lock:
            return sum(self._took) / len(self._took) if self._took else 0.0
