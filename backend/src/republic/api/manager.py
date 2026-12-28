"""Holds running simulations, persists their output and fans out live updates."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import uuid

from republic.api.schemas import SimulationSummary, StatusMessage, TickMessage
from republic.api.views import business_views, citizen_view, identity, property_views, summary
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

    def summary(self) -> SimulationSummary:
        return summary(self.sim, self.controller.running, self.controller.speed, self.parent_id)

    def start(self) -> None:
        if self.task is None:
            self.task = asyncio.create_task(self.controller.run_forever(), name=f"sim-{self.id}")

    async def stop(self) -> None:
        was_running = self.controller.running
        self.controller.stop()
        if self.task is not None:
            with contextlib.suppress(asyncio.CancelledError, TimeoutError):
                await asyncio.wait_for(self.task, timeout=5)
        self.flush(status="running" if was_running else "paused")
        self.save_snapshot("shutdown")

    def _on_tick(self, result: TickResult) -> None:
        sim = self.sim
        if sim.metrics and int(sim.metrics.get("tick", -1)) != self._last_metric_tick:
            self._last_metric_tick = int(sim.metrics["tick"])
            self._metrics.append(dict(sim.metrics))
        if result.tick % FLUSH_EVERY_TICKS == 0:
            self.flush()
        if sim.clock.day != self._last_snapshot_day:
            self._last_snapshot_day = sim.clock.day
            self.flush()
            self.save_snapshot("daily")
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

    def flush(self, status: str | None = None) -> None:
        # Copy then clear in place: the sinks hold references to these lists.
        events, txs = list(self._events), list(self._transactions)
        metrics, cognition = list(self._metrics), list(self._cognition)
        self._events.clear()
        self._transactions.clear()
        self._metrics.clear()
        self._cognition.clear()
        try:
            self.repo.write_batch(self.id, events, txs, metrics, cognition)
            self.repo.update_simulation(
                self.id,
                status=status or ("running" if self.controller.running else "paused"),
                speed=self.controller.speed,
                tick=self.sim.clock.tick,
            )
        except Exception:
            log.exception("failed to persist a batch for %s", self.id)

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
            self.repo.prune_from(row.id, snap.tick)
            managed = ManagedSimulation(
                sim,
                self.repo,
                speed=row.speed,
                running=row.status == "running",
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
        sim = Simulation.create(config)
        self.repo.create_simulation(sim.state.simulation_id, config)
        managed = ManagedSimulation(sim, self.repo, speed=speed, running=running)
        self.sims[managed.id] = managed
        managed.flush()
        managed.save_snapshot("initial")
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
        old.flush()
        self.repo.prune_from(sim_id, snap.tick)
        sim = Simulation.from_snapshot_json(snap.state)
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
