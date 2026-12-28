"""The event log: an append-only stream with sinks and a bounded memory tail.

Every event is hashed into a running digest. Two runs with the same seed and
config must end with the same digest; snapshot/restore must continue it.
"""

from __future__ import annotations

import hashlib
from collections import deque
from collections.abc import Callable

from republic.events.models import Event

EventSink = Callable[[Event], None]


class EventLog:
    def __init__(self, buffer_size: int, next_seq: int = 0, digest: str = "") -> None:
        self.recent: deque[Event] = deque(maxlen=buffer_size)
        self.next_seq = next_seq
        self.digest = digest or hashlib.sha256(b"republic").hexdigest()
        self.counts: dict[str, int] = {}
        self._sinks: list[EventSink] = []
        self._pending: list[Event] = []

    def add_sink(self, sink: EventSink) -> None:
        self._sinks.append(sink)

    def remove_sink(self, sink: EventSink) -> None:
        self._sinks.remove(sink)

    def append(self, event: Event) -> Event:
        self.recent.append(event)
        self._pending.append(event)
        self.counts[event.type.value] = self.counts.get(event.type.value, 0) + 1
        payload = event.model_dump_json().encode()
        self.digest = hashlib.sha256(self.digest.encode() + payload).hexdigest()
        for sink in self._sinks:
            sink(event)
        return event

    def take_pending(self) -> list[Event]:
        """Events added since the last call (used to build per-tick deltas)."""
        out = self._pending
        self._pending = []
        return out

    def allocate_seq(self) -> int:
        seq = self.next_seq
        self.next_seq += 1
        return seq
