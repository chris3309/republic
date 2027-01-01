"""Running simulations: headless batch runs, benchmarks and a paced controller.

`run_headless` advances a simulation as fast as possible and can write the
full event and transaction streams to JSON Lines files.

`SimulationController` paces a simulation in real time for the API: pause,
resume, single-step and speed (ticks per real second). It is an asyncio
object; the engine itself stays synchronous.

Each tick runs on a worker thread (`asyncio.to_thread`), so a tick that waits
on a slow model does not freeze the server: the API and WebSocket keep
answering. Only one tick runs at a time, and anything that reads or writes the
world outside a tick takes `controller.lock` first (see `api/app.py`), so it
never sees a half-finished tick. The engine runs exactly the same code as
before, so runs stay deterministic.

With model minds that the town does not wait for (`minds.wait = false`), `speed`
is the most it does: ticks are spaced out while the model is behind.

Python notes: `asyncio.Event` is like a resettable promise; `await
event.wait()` suspends until someone calls `event.set()`. `asyncio.to_thread`
is like handing a blocking function to a worker and awaiting its promise.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from republic.economy.ledger import Transaction
from republic.events.models import Event
from republic.simulation.engine import Simulation, TickResult
from republic.simulation.invariants import check_invariants

log = logging.getLogger("republic.runner")

# How often a town that waits for its model looks whether it still has to.
LOOK_EVERY_SECONDS = 0.1

SPEEDS: tuple[float, ...] = (0.5, 1.0, 2.0, 4.0, 8.0, 16.0, 32.0)


class RunReport(BaseModel):
    simulation_id: str
    seed: int
    population_start: int
    population_end: int
    days: int
    ticks: int
    runtime_seconds: float
    ticks_per_second: float
    event_count: int
    events_by_type: dict[str, int]
    transaction_count: int
    invariant_violations: list[str]
    final_metrics: dict[str, float]
    digest: str
    cognition_provider: str = "mock"


def let_the_model_keep_up(sim: Simulation, started: float) -> None:
    """Between two ticks of a run as fast as possible: wait where a slow model
    needs it (`MindDesk.holds_back`). `started` is when the last tick began."""
    while sim.minds.holds_back(sim.clock.tick, time.monotonic() - started):
        time.sleep(min(LOOK_EVERY_SECONDS, 0.01 + (time.monotonic() - started) / 10))


def run_headless(
    sim: Simulation,
    ticks: int,
    out_dir: Path | None = None,
    check_every: int = 96,
    progress: bool = False,
) -> RunReport:
    with contextlib.ExitStack() as cleanup:
        if out_dir is not None:
            out_dir.mkdir(parents=True, exist_ok=True)
            ev_file = cleanup.enter_context((out_dir / "events.jsonl").open("w"))
            tx_file = cleanup.enter_context((out_dir / "transactions.jsonl").open("w"))

            def write_event(e: Event) -> None:
                ev_file.write(e.model_dump_json() + "\n")

            def write_tx(t: Transaction) -> None:
                tx_file.write(t.model_dump_json() + "\n")

            sim.log.add_sink(write_event)
            cleanup.callback(sim.log.remove_sink, write_event)
            sim.ledger.add_sink(write_tx)
            cleanup.callback(sim.ledger.remove_sink, write_tx)

        start_pop = len(sim.alive)
        tx_before = sim.ledger.totals.tx_count
        ev_before = sim.log.next_seq
        counts_before = dict(sim.log.counts)
        violations: list[str] = []
        started = time.perf_counter()
        for i in range(ticks):
            tick_began = time.monotonic()
            sim.step()
            if i + 1 < ticks:
                let_the_model_keep_up(sim, tick_began)
            if check_every and (i + 1) % check_every == 0:
                violations.extend(f"tick {sim.clock.tick}: {p}" for p in check_invariants(sim))
                if progress:
                    m = sim.metrics
                    print(
                        f"day {sim.clock.day:>3}  pop {m.get('population', 0):>4.0f}  "
                        f"employed {m.get('employed', 0):>4.0f}  "
                        f"food price {m.get('food_price', 0):>4.0f}  "
                        f"gini {m.get('gini', 0):.2f}  "
                        f"avg hunger {m.get('avg_hunger', 0):>5.1f}",
                        flush=True,
                    )
    violations.extend(f"tick {sim.clock.tick}: {p}" for p in check_invariants(sim))
    elapsed = time.perf_counter() - started
    if out_dir is not None:
        (out_dir / "snapshot.json").write_text(sim.snapshot_json())
    by_type = {
        k: v - counts_before.get(k, 0)
        for k, v in sorted(sim.log.counts.items())
        if v - counts_before.get(k, 0) > 0
    }
    report = RunReport(
        simulation_id=sim.state.simulation_id,
        cognition_provider=sim.cognition.provider.name,
        seed=sim.cfg.seed,
        population_start=start_pop,
        population_end=len(sim.alive),
        days=ticks // sim.clock.ticks_per_day,
        ticks=ticks,
        runtime_seconds=round(elapsed, 3),
        ticks_per_second=round(ticks / elapsed, 1) if elapsed > 0 else 0.0,
        event_count=sim.log.next_seq - ev_before,
        events_by_type=by_type,
        transaction_count=sim.ledger.totals.tx_count - tx_before,
        invariant_violations=violations,
        final_metrics=sim.metrics,
        digest=sim.digest,
    )
    if out_dir is not None:
        (out_dir / "report.json").write_text(json.dumps(report.model_dump(), indent=2))
    return report


class TownFailedError(RuntimeError):
    """A tick broke off with an error, so the town cannot go on from where it is."""


class SimulationController:
    """Paces one simulation in real time. Use from one event loop.

    `lock` is held for the whole of every tick. Code on the event loop that
    touches the simulation's state takes it with `async with controller.lock:`.

    A tick that raises an error leaves the world half-changed. The town then stops
    for good, `failure` says why, and only a snapshot can take it further.
    """

    def __init__(self, sim: Simulation, speed: float = 1.0, running: bool = True) -> None:
        self.sim = sim
        self.set_speed(speed)
        self._running = asyncio.Event()
        if running:
            self._running.set()
        self._stopped = False
        self.lock = asyncio.Lock()
        # Wall-clock lengths of the latest ticks, and when the one now running
        # began: shown on the Performance tab, never used by the simulation.
        self.tick_seconds: deque[float] = deque(maxlen=200)
        self.tick_started: float | None = None
        # True while ticks come more slowly than `speed`, for the model to keep up.
        self.held_back = False
        self.on_held_back: Callable[[], None] | None = None  # told when that changes
        # Why the town stopped, if a tick went wrong.
        self.failure: str | None = None
        # Told once about that, on a worker thread: it may write to the database.
        self.on_failure: Callable[[], None] | None = None

    @property
    def running(self) -> bool:
        return self._running.is_set()

    def pause(self) -> None:
        self._running.clear()

    def resume(self) -> None:
        self._check_whole()
        self._running.set()

    def set_speed(self, speed: float) -> None:
        if not 0 < speed <= 64:
            raise ValueError("speed must be in (0, 64] ticks per second")
        self.speed = speed

    def stop(self) -> None:
        self._stopped = True
        self._running.set()

    async def step(self) -> TickResult:
        """Advance exactly one tick (works while paused)."""
        async with self.lock:
            self._check_whole()
            return await self._tick()

    def _check_whole(self) -> None:
        if self.failure is not None:
            raise TownFailedError(f"this town stopped because of an error ({self.failure})")

    async def _fail(self, exc: Exception) -> None:
        log.error(
            "tick %s of %s failed", self.sim.clock.tick, self.sim.state.simulation_id, exc_info=exc
        )
        self.failure = f"{type(exc).__name__}: {exc}"[:200]
        self.held_back = False
        if not self._stopped:  # a stopping loop must not wait for `_running` again
            self.pause()
        if self.on_failure is not None:
            await asyncio.to_thread(self.on_failure)

    async def _tick(self) -> TickResult:
        """Run one tick on a worker thread. Call with `lock` held.

        A thread cannot be interrupted, so if this coroutine is cancelled
        (shutdown, restore) it still waits for the tick to finish before the
        lock is released: nothing else may touch the world mid-tick.
        """
        started = self.tick_started = time.monotonic()
        work = asyncio.ensure_future(asyncio.to_thread(self.sim.step))
        try:
            # `shield` keeps a cancellation from reaching the work itself.
            return await asyncio.shield(work)
        except asyncio.CancelledError:
            try:
                await work
            except Exception as exc:
                await self._fail(exc)
            raise
        except Exception as exc:
            await self._fail(exc)
            self._check_whole()
            raise  # not reached: `_check_whole` has raised
        finally:
            self.tick_started = None
            self.tick_seconds.append(time.monotonic() - started)

    async def run_forever(self) -> None:
        while not self._stopped:
            await self._running.wait()
            started = time.monotonic()
            async with self.lock:
                # Re-check under the lock: a pause may have arrived while waiting.
                if self._stopped:
                    break
                if not self.running:
                    continue
                try:
                    await self._tick()
                except TownFailedError:
                    continue  # paused for good now, until someone stops this loop
            await self._until_next_tick(started)

    async def _until_next_tick(self, started: float) -> None:
        """Keep the pace that was set, or a slower one if the model needs it."""
        await asyncio.sleep(max(0.0, 1.0 / self.speed - (time.monotonic() - started)))
        held = False
        while self.running and not self._stopped:
            if not self.sim.minds.holds_back(self.sim.clock.tick, time.monotonic() - started):
                break
            held = True
            self._note_held_back(True)
            await asyncio.sleep(LOOK_EVERY_SECONDS)
        if not held:
            self._note_held_back(False)

    def _note_held_back(self, held: bool) -> None:
        if held != self.held_back:
            self.held_back = held
            if self.on_held_back is not None:
                self.on_held_back()
