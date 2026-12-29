"""How long ticks take, and how long people wait for each endpoint.

Runtime-only telemetry for the Performance tab, like the model request timings
in `cognition/performance.py`. It is never part of a snapshot, and nothing in
the simulation reads it. Everything here runs on the event loop's thread.

Python note: a `ContextVar` is a variable with a separate value for each
request being handled, like AsyncLocalStorage in Node.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from math import ceil
from time import monotonic

from pydantic import BaseModel
from starlette.types import ASGIApp, Receive, Scope, Send

KEPT = 200  # timings kept per tick series and per endpoint
SIMULATION_PATH = "/api/simulations/{sim_id}"


class Spread(BaseModel):
    """How a list of durations is spread. Zeroes when there are none yet."""

    count: int
    p50_ms: int
    p95_ms: int
    max_ms: int

    @classmethod
    def of(cls, seconds: Iterable[float]) -> Spread:
        ms = sorted(round(s * 1000) for s in seconds)
        if not ms:
            return cls(count=0, p50_ms=0, p95_ms=0, max_ms=0)
        return cls(
            count=len(ms),
            p50_ms=ms[ceil(len(ms) * 0.5) - 1],
            p95_ms=ms[ceil(len(ms) * 0.95) - 1],
            max_ms=ms[-1],
        )


class TickTimings(Spread):
    running_ms: int | None  # how long the tick now running has taken so far


class EndpointTimings(BaseModel):
    endpoint: str  # e.g. "GET /citizens/{citizen_id}"
    response: Spread
    lock_wait: Spread  # the part spent waiting for a tick to finish


@dataclass
class _Waited:
    seconds: float = 0.0


# How long the request now being handled has waited for a tick.
_waited: ContextVar[_Waited | None] = ContextVar("waited", default=None)


def note_lock_wait(seconds: float) -> None:
    waited = _waited.get()
    if waited is not None:
        waited.seconds += seconds


class EndpointLog:
    def __init__(self) -> None:
        self._seconds: dict[str, deque[tuple[float, float]]] = {}

    def add(self, endpoint: str, response: float, lock_wait: float) -> None:
        kept = self._seconds.setdefault(endpoint, deque(maxlen=KEPT))
        kept.append((response, lock_wait))

    def report(self) -> list[EndpointTimings]:
        """Slowest first."""
        rows = [
            EndpointTimings(
                endpoint=name,
                response=Spread.of(r for r, _ in kept),
                lock_wait=Spread.of(w for _, w in kept),
            )
            for name, kept in self._seconds.items()
        ]
        return sorted(rows, key=lambda row: (-row.response.p95_ms, row.endpoint))


class TimeRequests:
    """Middleware: time every request about one simulation, by endpoint."""

    def __init__(self, app: ASGIApp, log_for: Callable[[str], EndpointLog | None]) -> None:
        self.app = app
        self.log_for = log_for

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        waited = _Waited()
        token = _waited.set(waited)
        started = monotonic()
        try:
            await self.app(scope, receive, send)
        finally:
            _waited.reset(token)
            # The router fills these in once it knows which handler answers.
            path = getattr(scope.get("route"), "path", "")
            log = self.log_for(scope.get("path_params", {}).get("sim_id", ""))
            if log is not None and path.startswith(SIMULATION_PATH):
                name = f"{scope['method']} {path.removeprefix(SIMULATION_PATH) or '/'}"
                log.add(name, monotonic() - started, waited.seconds)
