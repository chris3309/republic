"""The read views as JSON, taken between ticks and kept for pages that ask later.

A tick can take minutes when a real model is slow, and the world must never be
read half-way through one. So at the end of every tick of such a town the
views are built and kept, and a page that asks during the next tick gets those
at once. Each says which tick it is from (`as_of_tick`).

- Civics, relationships, families, agreements and minds: rebuilt after every tick.
- Citizens someone looked at in the last minute, and the facts for the life stories
  someone read: rebuilt after every tick.
- Everyone else: as many as fit in a small share of the time the tick took,
  oldest first, so that a first click during a long tick has an answer too. It
  may be a few ticks old.

Towns on the mock provider have ticks of a few milliseconds. For them a view is
built when asked for, at most once per tick.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from threading import Lock
from time import monotonic

from pydantic import BaseModel

from republic.api.families import family_overview
from republic.api.views import (
    agreement_list,
    citizen_detail,
    civic_overview,
    minds_view,
    relationship_graph,
)
from republic.simulation.engine import Simulation
from republic.story.facts import story_facts

RECENT_SECONDS = 60.0
MAX_RECENT = 32
# Time for citizens nobody is looking at: this share of the tick, within limits.
SPARE_SHARE = 0.05
MIN_SPARE_SECONDS = 0.01
MAX_SPARE_SECONDS = 0.5

SHARED: dict[str, Callable[[Simulation], BaseModel]] = {
    "civics": civic_overview,
    "relationships": relationship_graph,
    "families": family_overview,
    "minds": minds_view,
    "agreements": agreement_list,
    "agreements:open": lambda sim: agreement_list(sim, open_only=True),
}


STORY = "story:"  # followed by a citizen's id: the facts for their life story


@dataclass(frozen=True)
class FinishedView:
    tick: int  # ticks finished when it was built
    body: str


class FinishedViews:
    """`build` and `refresh` read the world: call them between ticks only (with
    the controller's lock held, or from the tick's own listener)."""

    def __init__(self, sim: Simulation) -> None:
        self.sim = sim
        self._kept: dict[str, FinishedView] = {}
        # Citizens people looked at, least recently first, and when. The event
        # loop adds to it while a tick's thread reads it, hence the lock.
        self._recent: OrderedDict[str, float] = OrderedDict()
        self._recent_lock = Lock()

    def kept(self, key: str) -> FinishedView | None:
        return self._kept.get(key)

    def looked_at(self, key: str) -> None:
        """`key`: a citizen's id, or `STORY` and their id."""
        with self._recent_lock:
            self._recent[key] = monotonic()
            self._recent.move_to_end(key)
            if len(self._recent) > MAX_RECENT:
                self._recent.popitem(last=False)

    def build(self, key: str) -> FinishedView:
        """Build a view, unless the one kept is already from the last finished tick."""
        tick = self.sim.clock.tick
        view = self._kept.get(key)
        if view is None or view.tick != tick:
            view = self._kept[key] = FinishedView(tick, self._make(key).model_dump_json())
        return view

    def _make(self, key: str) -> BaseModel:
        make = SHARED.get(key)
        if make is not None:
            return make(self.sim)
        if key.startswith(STORY):
            return story_facts(self.sim, self.sim.citizens[key.removeprefix(STORY)])
        return citizen_detail(self.sim, self.sim.citizens[key])

    def refresh(self, tick_seconds: float) -> None:
        """At the end of a tick that took `tick_seconds`: rebuild what pages will ask for."""
        for key in SHARED:
            self.build(key)
        now = monotonic()
        with self._recent_lock:
            recent = [key for key, at in self._recent.items() if now - at < RECENT_SECONDS]
        for key in recent:
            self.build(key)
        spare = min(MAX_SPARE_SECONDS, max(MIN_SPARE_SECONDS, tick_seconds * SPARE_SHARE))
        stop_at = monotonic() + spare

        def built_at(cid: str) -> int:
            view = self._kept.get(cid)
            return -1 if view is None else view.tick

        for cid in sorted(self.sim.citizens, key=built_at):
            if monotonic() >= stop_at:
                break
            self.build(cid)
            self.build(STORY + cid)
