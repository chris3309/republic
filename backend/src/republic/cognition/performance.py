"""Runtime-only provider telemetry, never part of a snapshot or replay."""

from collections import deque
from collections.abc import Callable
from math import ceil
from threading import Lock
from time import monotonic
from typing import Literal

from pydantic import BaseModel

from republic.cognition.biography import BiographyRequest
from republic.cognition.mind import MindRequest
from republic.cognition.provider import CognitionRequest, ProviderResult
from republic.cognition.speech import SpeechRequest


class RequestTiming(BaseModel, frozen=True):
    id: int
    tick: int
    citizen_id: str
    kind: Literal["decision", "speech", "mind", "biography"]
    trigger: str
    status: Literal["running", "returned", "failed", "timeout"]
    elapsed_ms: int
    tokens_in: int | None = None
    tokens_out: int | None = None


class ModelPerformance(BaseModel):
    provider: str
    active: list[RequestTiming]
    recent: list[RequestTiming]
    average_ms: int | None
    p95_ms: int | None
    failures: int


class RequestMonitor:
    def __init__(self) -> None:
        self._lock = Lock()
        self._next_id = 0
        self._active: dict[int, tuple[float, RequestTiming]] = {}
        self._recent: deque[RequestTiming] = deque(maxlen=100)

    def start(
        self, request: CognitionRequest | SpeechRequest | MindRequest | BiographyRequest
    ) -> int:
        kind: Literal["decision", "speech", "mind", "biography"] = "decision"
        if isinstance(request, SpeechRequest):
            kind = "speech"
        elif isinstance(request, MindRequest):
            kind = "mind"
        elif isinstance(request, BiographyRequest):
            kind = "biography"
        with self._lock:
            self._next_id += 1
            row = RequestTiming(
                id=self._next_id,
                tick=request.tick,
                citizen_id=request.citizen_id,
                kind=kind,
                trigger=request.trigger,
                status="running",
                elapsed_ms=0,
            )
            self._active[row.id] = (monotonic(), row)
            return row.id

    def run(self, key: int, call: Callable[[], ProviderResult]) -> ProviderResult:
        # Measure on the worker so a fast sibling never inherits a slower call's wait.
        try:
            result = call()
        except Exception as exc:
            self.finish(key, exc)
            raise
        self.finish(key, result)
        return result

    def finish(self, key: int, result: ProviderResult | Exception) -> None:
        with self._lock:
            entry = self._active.pop(key, None)
            if entry is None:
                return  # A worker returned after the simulation timed out.
            started, row = entry
            elapsed = round((monotonic() - started) * 1000)
            if isinstance(result, Exception):
                status = "timeout" if isinstance(result, TimeoutError) else "failed"
                row = row.model_copy(update={"status": status, "elapsed_ms": elapsed})
            else:
                row = row.model_copy(
                    update={
                        "status": "returned",
                        "elapsed_ms": elapsed,
                        "tokens_in": result.tokens_in,
                        "tokens_out": result.tokens_out,
                    }
                )
            self._recent.appendleft(row)

    def snapshot(self, provider: str) -> ModelPerformance:
        with self._lock:
            now = monotonic()
            active = [
                row.model_copy(update={"elapsed_ms": round((now - start) * 1000)})
                for start, row in self._active.values()
            ]
            recent = list(self._recent)
        times = sorted(row.elapsed_ms for row in recent)
        return ModelPerformance(
            provider=provider,
            active=active,
            recent=recent,
            average_ms=round(sum(times) / len(times)) if times else None,
            p95_ms=times[ceil(len(times) * 0.95) - 1] if times else None,
            failures=sum(row.status in ("failed", "timeout") for row in recent),
        )
