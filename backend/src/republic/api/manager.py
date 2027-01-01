"""Holds running simulations, persists their output and fans out live updates.

Ticks run on a worker thread (see `simulation/runner.py`), so the tick
listener below runs there too. It may write to the database, but it never
touches the asyncio queues directly: `broadcast` hands each message to the
event loop with `call_soon_threadsafe`, because asyncio queues are not
thread-safe. Code on the event loop that reads the world or flushes the
buffers takes `controller.lock` first, which waits for a running tick to end.
Pages do not have to wait like that: `view` gives them what the last finished
tick left (`finished_views.py`).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import uuid
from collections.abc import AsyncIterator
from math import inf
from time import monotonic

from republic.api.finished_views import FinishedView, FinishedViews
from republic.api.schemas import (
    NewTownDefaults,
    PerformanceReport,
    SimulationSummary,
    StatusMessage,
    TickMessage,
)
from republic.api.timings import EndpointLog, Spread, TickTimings, note_lock_wait
from republic.api.views import (
    business_views,
    citizen_view,
    identity,
    property_views,
    summary,
    world_view,
)
from republic.cognition.factory import (
    ProviderConfigError,
    ProviderSettings,
    provider_label,
    setup_problem,
)
from republic.cognition.service import CognitionRecord
from republic.economy.ledger import Transaction
from republic.events.models import Event
from republic.persistence.repository import Repository
from republic.simulation.config import CognitionConfig, CrimeConfig, MindsConfig, SimulationConfig
from republic.simulation.engine import Simulation, TickResult
from republic.simulation.runner import SimulationController

log = logging.getLogger("republic.manager")

QUEUE_SIZE = 64


class ManagedSimulation:
    def __init__(
        self,
        sim: Simulation,
        repo: Repository,
        speed: float,
        running: bool,
        parent_id: str | None = None,
    ) -> None:
        self.sim = sim
        self.repo = repo
        self.parent_id = parent_id
        self.controller = SimulationController(sim, speed=speed, running=running)
        self.controller.on_held_back = self.broadcast_status
        self.controller.on_failure = self._on_failure
        self.task: asyncio.Task[None] | None = None
        self.subscribers: list[asyncio.Queue[str]] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: int | None = None
        # The whole world as JSON at the end of the last tick, kept only for
        # runs with a real model, whose ticks can take a long time: a page
        # that opens mid-tick gets this at once instead of waiting.
        self._world_json: str | None = None
        # The other read views, kept the same way.
        self.views = FinishedViews(sim)
        # One biography at a time (story/summary.py).
        self.biography_lock = asyncio.Lock()
        self.endpoints = EndpointLog()
        # Ticks finished when the history in the database was last brought up to date.
        self.saved_tick = sim.clock.tick
        self._events: list[Event] = []
        self._transactions: list[Transaction] = []
        self._cognition: list[CognitionRecord] = []
        self._metrics: list[dict[str, float]] = []
        self._last_metric_tick = -1
        self._last_snapshot_day = sim.clock.day
        sim.log.add_sink(self._events.append)
        sim.ledger.add_sink(self._transactions.append)
        sim.cognition.add_sink(self._cognition.append)
        sim.add_listener(self._on_tick)
        if self.keeps_views:  # a town loaded with a real model: ready before its first tick
            self._keep_views(inf)  # take the time to prepare everyone

    @property
    def id(self) -> str:
        return self.sim.state.simulation_id

    @property
    def lock(self) -> asyncio.Lock:
        """Held for the whole of every tick; see the module docstring."""
        return self.controller.lock

    @property
    def keeps_views(self) -> bool:
        """A real model can make ticks slow, so views are kept at the end of each."""
        return self.sim.cognition.provider.name != "mock"

    @contextlib.asynccontextmanager
    async def between_ticks(self) -> AsyncIterator[None]:
        """Hold the lock while reading the world, and note how long that took to get."""
        asked = monotonic()
        async with self.lock:
            note_lock_wait(monotonic() - asked)
            yield

    def summary(self) -> SimulationSummary:
        # Safe without the lock: it reads a few counters, never a structure
        # that a tick could leave half-changed.
        ctl = self.controller
        return summary(self.sim, ctl.running, ctl.speed, self.parent_id, ctl.held_back, ctl.failure)

    def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._loop_thread = threading.get_ident()
        if self.task is None:
            self.task = asyncio.create_task(self.controller.run_forever(), name=f"sim-{self.id}")

    async def stop(self) -> None:
        was_running = self.controller.running
        self.controller.stop()
        if self.task is not None:
            # If a tick is running, cancelling still waits for it to finish
            # (the controller shields it), so the flush below is safe.
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(self.task, timeout=5)
        if self.controller.failure is not None:
            # Keep nothing of a tick that broke off: the last snapshot is still good.
            return
        self.flush(status="running" if was_running else "paused")
        self.save_snapshot("shutdown")

    async def world_json(self) -> str:
        """The world as JSON, between ticks.

        While a tick is running, the world as it was when the last tick ended
        (if kept), otherwise wait for the running tick to finish.
        """
        cached = self._world_json
        if cached is not None and self.lock.locked():
            return cached
        async with self.between_ticks():
            return self._build_world_json()

    async def view(self, key: str) -> FinishedView:
        """A read view (a name in `finished_views.SHARED`, or a citizen's id).

        Never read mid-tick: while a tick runs, this is the view as the last
        finished tick left it. Only a town that does not keep views (ticks take
        milliseconds), or someone not reached yet, waits for the tick to end.
        """
        kept = self.views.kept(key)
        if kept is not None and (
            kept.tick == self.sim.clock.tick or (self.keeps_views and self.lock.locked())
        ):
            return kept
        async with self.between_ticks():
            return self.views.build(key)

    def performance(self) -> PerformanceReport:
        # Never waits for the lock: the tick being looked into may hold it.
        service, ctl = self.sim.cognition, self.controller
        started = ctl.tick_started
        ticks = TickTimings(
            **Spread.of(ctl.tick_seconds).model_dump(),
            running_ms=None if started is None else round((monotonic() - started) * 1000),
        )
        return PerformanceReport(
            **service.monitor.snapshot(service.provider.name).model_dump(),
            tick=self.sim.clock.tick,
            ticks=ticks,
            endpoints=self.endpoints.report(),
        )

    def _build_world_json(self) -> str:
        return world_view(self.sim, self.summary()).model_dump_json()

    def _on_tick(self, result: TickResult) -> None:
        sim = self.sim
        took = monotonic() - (self.controller.tick_started or monotonic())
        if sim.metrics and int(sim.metrics.get("tick", -1)) != self._last_metric_tick:
            self._last_metric_tick = int(sim.metrics["tick"])
            self._metrics.append(dict(sim.metrics))
        # Every tick, so that reading the history never has to write it first.
        try:
            self.flush()
            if sim.clock.day != self._last_snapshot_day:
                self.save_snapshot("daily")
                self._last_snapshot_day = sim.clock.day
        except Exception:
            # Retry on the next flush. Never checkpoint past uncommitted history.
            log.exception("failed to persist tick for %s", self.id)
        # After the history is written, so that a view never knows more than it.
        if self.keeps_views:
            self._keep_views(took)
        message = TickMessage(
            simulation=self.summary(),
            citizens=[citizen_view(c) for c in sim.state.citizens],
            businesses=business_views(sim),
            properties=property_views(sim),
            events=result.events,
            metrics=sim.metrics,
            identities=[identity(sim.citizens[cid]) for cid in result.identity_changes],
            rows=sim.state.town.grid.rows if result.map_changed else None,
            locations=sim.state.town.locations if result.map_changed else None,
        ).model_dump_json()
        self.broadcast(message)

    def _keep_views(self, tick_seconds: float) -> None:
        self._world_json = self._build_world_json()
        try:
            self.views.refresh(tick_seconds)
        except Exception:
            # A view that cannot be built must not stop the town.
            log.exception("failed to prepare the views of %s", self.id)

    def broadcast(self, message: str) -> None:
        """Send a message to every subscriber. Safe to call from a tick's thread."""
        loop = self._loop
        if loop is None or threading.get_ident() == self._loop_thread:
            self._deliver(message)
            return
        # Called from the tick's worker thread: let the event loop deliver it.
        with contextlib.suppress(RuntimeError):  # the loop has already closed
            loop.call_soon_threadsafe(self._deliver, message)

    def _deliver(self, message: str) -> None:
        for queue in list(self.subscribers):
            if queue.full():
                # Slow client: drop its oldest update rather than block the simulation.
                with contextlib.suppress(asyncio.QueueEmpty):
                    queue.get_nowait()
            queue.put_nowait(message)

    def status_json(self) -> str:
        return StatusMessage(simulation=self.summary()).model_dump_json()

    def _on_failure(self) -> None:
        self.save_status()
        self.broadcast_status()

    def broadcast_status(self) -> None:
        self.broadcast(self.status_json())

    def subscribe(self) -> asyncio.Queue[str]:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self.subscribers.append(queue)
        return queue

    def unsubscribe(self, queue: asyncio.Queue[str]) -> None:
        if queue in self.subscribers:
            self.subscribers.remove(queue)

    def save_status(self) -> None:
        """Record running/paused, speed and tick without waiting for a tick to end."""
        try:
            self.repo.update_simulation(
                self.id,
                status="running" if self.controller.running else "paused",
                speed=self.controller.speed,
                tick=self.sim.clock.tick,
            )
        except Exception:
            log.exception("failed to save the status of %s", self.id)

    def flush(self, status: str | None = None) -> None:
        """Write buffered events, transactions, metrics and model calls.

        Call from inside a tick, or with `lock` held, so the buffers are not
        being appended to while they are copied.
        """
        # write_batch commits on return. Keep every buffer intact on rollback.
        self.repo.write_batch(
            self.id, self._events, self._transactions, self._metrics, self._cognition
        )
        # The sinks reference these lists. A separate status failure must not replay rows.
        self._events.clear()
        self._transactions.clear()
        self._metrics.clear()
        self._cognition.clear()
        self.saved_tick = self.sim.clock.tick
        self.repo.update_simulation(
            self.id,
            status=status or ("running" if self.controller.running else "paused"),
            speed=self.controller.speed,
            tick=self.sim.clock.tick,
        )

    def save_snapshot(self, label: str) -> int:
        return self.repo.save_snapshot(
            self.id, self.sim.clock.tick, self.sim.snapshot_json(), label=label
        )


class SimulationManager:
    def __init__(
        self,
        repo: Repository,
        default_population: int = 20,
        default_speed: float = 2.0,
        provider_settings: ProviderSettings | None = None,
        default_minds: MindsConfig | None = None,
        default_crime: CrimeConfig | None = None,
        default_advice: bool = False,
        create_first_town: bool = False,
    ):
        self.repo = repo
        # Off, a database with no towns stays empty until someone sets one up
        # (the app's start page); on, the server creates and runs one itself.
        self.create_first_town = create_first_town
        self.default_minds = default_minds or MindsConfig()
        self.default_crime = default_crime or CrimeConfig()
        self.default_advice = default_advice
        # New simulations use the Tier 3 provider chosen in the environment;
        # resumed ones keep the provider saved in their snapshot.
        self.provider_settings = provider_settings or ProviderSettings()
        self.default_population = default_population
        self.default_speed = default_speed
        self.sims: dict[str, ManagedSimulation] = {}

    async def start(self) -> None:
        for row in self.repo.list_simulations():
            snap = self.repo.latest_snapshot(row.id)
            if snap is None:
                continue
            sim = Simulation.from_snapshot_json(snap.state)
            # Drop anything recorded after the snapshot so history stays consistent.
            # Older servers accepted invalid speeds. Recover these worlds paused.
            valid_speed = 0 < row.speed <= 64
            speed = row.speed if valid_speed else self.default_speed
            status = row.status if valid_speed else "paused"
            self.repo.rewind(
                row.id,
                snap.tick,
                next_event=sim.log.next_seq,
                next_tx=sim.ledger.totals.next_seq,
                status=status,
                speed=speed,
            )
            managed = ManagedSimulation(
                sim,
                self.repo,
                speed=speed,
                running=status == "running",
                parent_id=row.parent_id,
            )
            self.sims[row.id] = managed
            managed.start()
            log.info("resumed %s at tick %s", row.id, sim.clock.tick)
        if not self.sims and self.create_first_town:
            try:
                self.create(self._first_town(), self.default_speed)
            except ProviderConfigError as exc:
                # Start anyway so the town is visible; the UI shows "mock".
                log.error("%s; starting the first town with the mock provider", exc)
                self.provider_settings = ProviderSettings(cognition_provider="mock")
                self.create(self._first_town(), self.default_speed)

    def new_town_defaults(self) -> NewTownDefaults:
        """What a new town gets unless asked otherwise, and the model it would use."""
        cognition = CognitionConfig()
        self.provider_settings.apply_defaults(cognition)
        return NewTownDefaults(
            population=self.default_population,
            speed=self.default_speed,
            tick_minutes=SimulationConfig().tick_minutes,
            model_share=self.default_minds.model_share,
            minds_wait=self.default_minds.wait,
            theft=self.default_crime.enabled,
            jail=self.default_crime.jail,
            executions=self.default_crime.executions,
            advice=self.default_advice,
            cognition_provider=provider_label(cognition),
            cognition_problem=setup_problem(cognition, self.provider_settings),
        )

    def _first_town(self) -> SimulationConfig:
        minds = self.default_minds.model_copy(deep=True)
        crime = self.default_crime.model_copy(deep=True)
        config = SimulationConfig(population=self.default_population, minds=minds, crime=crime)
        config.advice.enabled = self.default_advice
        return config

    def create(
        self, config: SimulationConfig, speed: float = 2.0, running: bool = True
    ) -> ManagedSimulation:
        self.provider_settings.apply_defaults(config.cognition)
        events: list[Event] = []
        transactions: list[Transaction] = []
        sim = Simulation.create(
            config, event_sink=events.append, transaction_sink=transactions.append
        )
        sim.log.remove_sink(events.append)
        sim.ledger.remove_sink(transactions.append)
        # Keep the engine's seeded ID draw so API and CLI consume identical RNG streams.
        sim.state.simulation_id = str(uuid.uuid4())
        managed = ManagedSimulation(sim, self.repo, speed=speed, running=running)
        self.repo.create_simulation(managed.id, config)
        self.repo.write_batch(managed.id, events, transactions, [], [])
        managed.save_status()
        managed.save_snapshot("initial")
        self.sims[managed.id] = managed
        managed.start()
        return managed

    def branch(self, source_id: str, snapshot_id: int) -> ManagedSimulation:
        snap = self.repo.get_snapshot(snapshot_id)
        if snap is None or snap.simulation_id != source_id:
            raise KeyError("snapshot not found")
        sim = Simulation.from_snapshot_json(snap.state)
        new_id = str(uuid.uuid4())  # metadata only; does not affect the run
        sim.state.simulation_id = new_id
        sim.cfg.name = f"{sim.cfg.name} (branch @ tick {snap.tick})"
        self.repo.create_simulation(new_id, sim.cfg, parent_id=source_id, parent_tick=snap.tick)
        managed = ManagedSimulation(
            sim, self.repo, speed=self.default_speed, running=False, parent_id=source_id
        )
        self.sims[new_id] = managed
        managed.save_snapshot("branch")
        managed.start()
        return managed

    async def restore(self, sim_id: str, snapshot_id: int) -> ManagedSimulation:
        old = self.sims[sim_id]
        snap = self.repo.get_snapshot(snapshot_id)
        if snap is None or snap.simulation_id != sim_id:
            raise KeyError("snapshot not found")
        old.controller.stop()
        if old.task is not None:
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(old.task, timeout=5)
        # Snapshots already have their history committed. Discard later buffered ticks.
        sim = Simulation.from_snapshot_json(snap.state)
        self.repo.rewind(
            sim_id,
            snap.tick,
            next_event=sim.log.next_seq,
            next_tx=sim.ledger.totals.next_seq,
            status="paused",
            speed=old.controller.speed,
        )
        managed = ManagedSimulation(
            sim, self.repo, speed=old.controller.speed, running=False, parent_id=old.parent_id
        )
        managed.subscribers = old.subscribers
        managed.endpoints = old.endpoints
        self.sims[sim_id] = managed
        managed.save_snapshot("restored")
        managed.start()
        managed.broadcast_status()
        return managed

    def get(self, sim_id: str) -> ManagedSimulation:
        return self.sims[sim_id]

    async def shutdown(self) -> None:
        for managed in list(self.sims.values()):
            await managed.stop()
