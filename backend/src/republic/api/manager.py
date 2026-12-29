"""Holds running simulations, persists their output and fans out live updates.

Ticks run on a worker thread (see `simulation/runner.py`), so the tick
listener below runs there too. It may write to the database, but it never
touches the asyncio queues directly: `broadcast` hands each message to the
event loop with `call_soon_threadsafe`, because asyncio queues are not
thread-safe. Code on the event loop that reads the world or flushes the
buffers takes `controller.lock` first.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import threading
import uuid

from republic.api.schemas import SimulationSummary, StatusMessage, TickMessage
from republic.api.views import (
    business_views,
    citizen_view,
    identity,
    property_views,
    summary,
    world_view,
)
from republic.cognition.factory import ProviderConfigError, ProviderSettings
from republic.cognition.service import CognitionRecord
from republic.economy.ledger import Transaction
from republic.events.models import Event
from republic.persistence.repository import Repository
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation, TickResult
from republic.simulation.runner import SimulationController

log = logging.getLogger("republic.manager")

FLUSH_EVERY_TICKS = 4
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
        self.task: asyncio.Task[None] | None = None
        self.subscribers: list[asyncio.Queue[str]] = []
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: int | None = None
        # The whole world as JSON at the end of the last tick, kept only for
        # runs with a real model, whose ticks can take a long time: a page
        # that opens mid-tick gets this at once instead of waiting.
        self._world_json: str | None = None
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

    @property
    def id(self) -> str:
        return self.sim.state.simulation_id

    @property
    def lock(self) -> asyncio.Lock:
        """Held for the whole of every tick; see the module docstring."""
        return self.controller.lock

    def summary(self) -> SimulationSummary:
        # Safe without the lock: it reads a few counters, never a structure
        # that a tick could leave half-changed.
        return summary(self.sim, self.controller.running, self.controller.speed, self.parent_id)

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
        async with self.lock:
            return self._build_world_json()

    def _build_world_json(self) -> str:
        return world_view(self.sim, self.summary()).model_dump_json()

    def _on_tick(self, result: TickResult) -> None:
        sim = self.sim
        if sim.cognition.provider.name != "mock":
            self._world_json = self._build_world_json()
        if sim.metrics and int(sim.metrics.get("tick", -1)) != self._last_metric_tick:
            self._last_metric_tick = int(sim.metrics["tick"])
            self._metrics.append(dict(sim.metrics))
        daily = sim.clock.day != self._last_snapshot_day
        if daily or result.tick % FLUSH_EVERY_TICKS == 0:
            try:
                self.flush()
                if daily:
                    self.save_snapshot("daily")
                    self._last_snapshot_day = sim.clock.day
            except Exception:
                # Retry on the next flush. Never checkpoint past uncommitted history.
                log.exception("failed to persist tick for %s", self.id)
        message = TickMessage(
            simulation=summary(sim, self.controller.running, self.controller.speed, self.parent_id),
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

    def broadcast_status(self) -> None:
        self.broadcast(
            StatusMessage(
                simulation=summary(
                    self.sim, self.controller.running, self.controller.speed, self.parent_id
                )
            ).model_dump_json()
        )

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
    ):
        self.repo = repo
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
        if not self.sims:
            config = SimulationConfig(population=self.default_population)
            try:
                self.create(config, self.default_speed)
            except ProviderConfigError as exc:
                # Start anyway so the town is visible; the UI shows "mock".
                log.error("%s; starting the first town with the mock provider", exc)
                self.provider_settings = ProviderSettings(cognition_provider="mock")
                self.create(
                    SimulationConfig(population=self.default_population), self.default_speed
                )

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
