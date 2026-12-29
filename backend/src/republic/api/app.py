"""FastAPI application: REST endpoints and the live WebSocket feed.

Start with `uv run republic serve` (or `uvicorn republic.api.app:create_app
--factory`). On first start the server creates a 20-citizen town and runs it.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import timedelta
from pathlib import Path
from typing import Annotated

from fastapi import FastAPI, HTTPException, Query, Response, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from republic.api.families import family_overview
from republic.api.manager import ManagedSimulation, SimulationManager
from republic.api.schemas import (
    AgreementView,
    CitizenDetail,
    CivicOverview,
    ControlRequest,
    CreateSimulation,
    FamilyOverview,
    ModelPerformance,
    RelationshipGraph,
    RestoreRequest,
    SimulationSummary,
    SnapshotInfo,
    SnapshotRequest,
    WorldView,
)
from republic.api.settings import Settings
from republic.api.views import (
    agreement_view,
    citizen_detail,
    civic_overview,
    relationship_graph,
)
from republic.cognition.factory import ProviderConfigError
from republic.events.models import Event, EventCategory, EventType
from republic.persistence.repository import Repository, create_schema, make_engine
from republic.simulation.config import SimulationConfig, government_preset

log = logging.getLogger("republic.api")
ALEMBIC_DIR = Path(__file__).resolve().parents[3] / "alembic"


def run_migrations(database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config()
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    cfg.set_main_option("sqlalchemy.url", database_url)
    command.upgrade(cfg, "head")


MIGRATION_ATTEMPTS = 15
MIGRATION_RETRY_SECONDS = 2.0


async def migrate_when_ready(
    database_url: str,
    attempts: int = MIGRATION_ATTEMPTS,
    wait_seconds: float = MIGRATION_RETRY_SECONDS,
) -> None:
    """Run migrations, retrying while the database is still starting up.

    A database that has just been created may refuse connections for a few
    seconds. Errors other than a refused or failed connection are raised at
    once.
    """
    from sqlalchemy.exc import OperationalError

    for attempt in range(1, attempts + 1):
        try:
            await asyncio.to_thread(run_migrations, database_url)
            return
        except OperationalError:
            if attempt == attempts:
                raise
            log.warning(
                "database not ready (attempt %d of %d); retrying in %.0f s",
                attempt,
                attempts,
                wait_seconds,
            )
            await asyncio.sleep(wait_seconds)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    engine = make_engine(settings.database_url)
    repo = Repository(engine)
    manager = SimulationManager(
        repo, default_population=settings.default_population, default_speed=settings.default_speed
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.run_migrations and ALEMBIC_DIR.exists():
            await migrate_when_ready(settings.database_url)
        else:
            create_schema(engine)
        await manager.start()
        yield
        await manager.shutdown()
        engine.dispose()

    app = FastAPI(title="Republic", version="0.1.0", lifespan=lifespan)
    app.state.manager = manager
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def managed(sim_id: str) -> ManagedSimulation:
        try:
            return manager.get(sim_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="simulation not found") from None

    @app.get("/api/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/simulations")
    async def list_simulations() -> list[SimulationSummary]:
        return [m.summary() for m in manager.sims.values()]

    @app.post("/api/simulations", status_code=201)
    async def create_simulation(body: CreateSimulation) -> SimulationSummary:
        config = SimulationConfig(name=body.name, seed=body.seed, population=body.population)
        config.institutions = government_preset(body.government)
        try:
            m = manager.create(config, speed=body.speed, running=body.start)
        except ProviderConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return m.summary()

    @app.get("/api/simulations/{sim_id}")
    async def get_simulation(sim_id: str) -> SimulationSummary:
        return managed(sim_id).summary()

    @app.get("/api/simulations/{sim_id}/performance")
    async def get_performance(sim_id: str) -> ModelPerformance:
        # Never wait for the tick lock: the request being inspected may hold it.
        service = managed(sim_id).sim.cognition
        return service.monitor.snapshot(service.provider.name)

    # Handlers that read the world take `m.lock`, so they wait for a running
    # tick to finish instead of reading it half-done. Ticks run on a worker
    # thread, so waiting here does not stop the server answering other calls.
    # The world itself is served from the end of the last tick when a model
    # makes ticks slow (see `ManagedSimulation.world_json`).

    @app.get("/api/simulations/{sim_id}/world", response_model=WorldView)
    async def get_world(sim_id: str) -> Response:
        m = managed(sim_id)
        return Response(content=await m.world_json(), media_type="application/json")

    @app.get("/api/simulations/{sim_id}/citizens/{citizen_id}")
    async def get_citizen(sim_id: str, citizen_id: str) -> CitizenDetail:
        m = managed(sim_id)
        async with m.lock:
            c = m.sim.citizens.get(citizen_id)
            if c is None:
                raise HTTPException(status_code=404, detail="citizen not found")
            return citizen_detail(m.sim, c)

    @app.get("/api/simulations/{sim_id}/agreements")
    async def get_agreements(sim_id: str, open_only: bool = False) -> list[AgreementView]:
        """Open agreements and those closed in the last few days, newest first."""
        m = managed(sim_id)
        async with m.lock:
            sim = m.sim
            found = [a for a in sim.state.agreements.agreements if a.open or not open_only]
            found.sort(key=lambda a: (-a.made_tick, a.id))
            return [agreement_view(sim, a) for a in found[:200]]

    @app.get("/api/simulations/{sim_id}/civics")
    async def get_civics(sim_id: str) -> CivicOverview:
        m = managed(sim_id)
        async with m.lock:
            return civic_overview(m.sim)

    @app.get("/api/simulations/{sim_id}/relationships")
    async def get_relationships(sim_id: str) -> RelationshipGraph:
        m = managed(sim_id)
        async with m.lock:
            return relationship_graph(m.sim)

    @app.get("/api/simulations/{sim_id}/families")
    async def get_families(sim_id: str) -> FamilyOverview:
        m = managed(sim_id)
        async with m.lock:
            return family_overview(m.sim)

    @app.get("/api/simulations/{sim_id}/events")
    async def get_events(
        sim_id: str,
        citizen_id: str | None = None,
        types: Annotated[list[str] | None, Query(alias="type")] = None,
        since_tick: int | None = None,
        until_tick: int | None = None,
        min_importance: float = 0.0,
        limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    ) -> list[Event]:
        m = managed(sim_id)
        async with m.lock:
            m.flush()
        rows = m.repo.query_events(
            sim_id,
            citizen_id=citizen_id,
            types=types,
            since_tick=since_tick,
            until_tick=until_tick,
            min_importance=min_importance,
            limit=limit,
        )
        sim = m.sim
        return [
            Event(
                seq=r.seq,
                tick=r.tick,
                time=(sim.clock.start_time + _minutes(r.tick * sim.clock.tick_minutes)).isoformat(),
                type=EventType(r.type),
                category=EventCategory(r.category),
                message=r.message,
                actor_ids=r.actor_ids,
                location_id=r.location_id,
                data=r.data,
                importance=r.importance,
            )
            for r in rows
        ]

    @app.get("/api/simulations/{sim_id}/metrics")
    async def get_metrics(
        sim_id: str, limit: Annotated[int, Query(ge=1, le=5000)] = 720
    ) -> list[dict[str, float]]:
        m = managed(sim_id)
        async with m.lock:
            m.flush()
        return m.repo.metrics_history(sim_id, limit=limit)

    @app.post("/api/simulations/{sim_id}/control")
    async def control(sim_id: str, body: ControlRequest) -> SimulationSummary:
        m = managed(sim_id)
        ctl = m.controller
        if body.action == "pause":
            # Answers at once; a tick already running finishes first.
            ctl.pause()
        elif body.action == "resume":
            ctl.resume()
        elif body.action == "step":
            ctl.pause()
            for _ in range(body.steps):
                await ctl.step()
            async with m.lock:
                m.flush()
        elif body.action == "speed":
            if body.speed is None:
                raise HTTPException(status_code=422, detail="speed is required")
            try:
                ctl.set_speed(body.speed)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from None
        m.save_status()
        m.broadcast_status()
        return m.summary()

    @app.get("/api/simulations/{sim_id}/snapshots")
    async def list_snapshots(sim_id: str) -> list[SnapshotInfo]:
        managed(sim_id)
        return [
            SnapshotInfo(id=i, tick=t, label=label)
            for i, t, label in manager.repo.list_snapshots(sim_id)
        ]

    @app.post("/api/simulations/{sim_id}/snapshots", status_code=201)
    async def save_snapshot(sim_id: str, body: SnapshotRequest) -> SnapshotInfo:
        m = managed(sim_id)
        async with m.lock:
            m.flush()
            snap_id = m.save_snapshot(body.label)
            tick = m.sim.clock.tick
        return SnapshotInfo(id=snap_id, tick=tick, label=body.label)

    @app.post("/api/simulations/{sim_id}/restore")
    async def restore(sim_id: str, body: RestoreRequest) -> SimulationSummary:
        managed(sim_id)
        try:
            m = await manager.restore(sim_id, body.snapshot_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="snapshot not found") from None
        return m.summary()

    @app.post("/api/simulations/{sim_id}/branch", status_code=201)
    async def branch(sim_id: str, body: RestoreRequest) -> SimulationSummary:
        managed(sim_id)
        try:
            m = manager.branch(sim_id, body.snapshot_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="snapshot not found") from None
        return m.summary()

    @app.websocket("/ws/simulations/{sim_id}")
    async def live(websocket: WebSocket, sim_id: str) -> None:
        await websocket.accept()
        try:
            m = manager.get(sim_id)
        except KeyError:
            await websocket.close(code=4404)
            return
        # Take the world and subscribe with no `await` in between, so the
        # first tick message is the one right after the world we send.
        # (Mid-tick, `world_json` gives the world from the end of the last
        # tick at once, and the running tick's message follows.)
        world = await m.world_json()
        queue = m.subscribe()
        hello = '{"type":"hello","world":' + world + "}"
        try:
            await websocket.send_text(hello)
            receiver = asyncio.create_task(_drain(websocket))
            while not receiver.done():
                getter = asyncio.create_task(queue.get())
                done, _ = await asyncio.wait(
                    {getter, receiver}, return_when=asyncio.FIRST_COMPLETED
                )
                if getter in done:
                    await websocket.send_text(getter.result())
                else:
                    getter.cancel()
        except WebSocketDisconnect:
            pass
        finally:
            m.unsubscribe(queue)
            if sim_id in manager.sims:  # a restore may have replaced the object
                manager.sims[sim_id].unsubscribe(queue)
            with contextlib.suppress(Exception):
                await websocket.close()

    return app


async def _drain(websocket: WebSocket) -> None:
    """Read (and ignore) client messages so disconnects are noticed."""
    with contextlib.suppress(WebSocketDisconnect):
        while True:
            await websocket.receive_text()


def _minutes(n: int) -> timedelta:
    return timedelta(minutes=n)
