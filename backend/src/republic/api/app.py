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

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware

from republic.api.manager import ManagedSimulation, SimulationManager
from republic.api.schemas import (
    AgreementView,
    CitizenDetail,
    CivicOverview,
    ControlRequest,
    CreateSimulation,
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
    world_view,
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
            await asyncio.to_thread(run_migrations, settings.database_url)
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

    @app.get("/api/simulations/{sim_id}/world")
    async def get_world(sim_id: str) -> WorldView:
        m = managed(sim_id)
        return world_view(m.sim, m.summary())

    @app.get("/api/simulations/{sim_id}/citizens/{citizen_id}")
    async def get_citizen(sim_id: str, citizen_id: str) -> CitizenDetail:
        m = managed(sim_id)
        c = m.sim.citizens.get(citizen_id)
        if c is None:
            raise HTTPException(status_code=404, detail="citizen not found")
        return citizen_detail(m.sim, c)

    @app.get("/api/simulations/{sim_id}/agreements")
    async def get_agreements(sim_id: str, open_only: bool = False) -> list[AgreementView]:
        """Open agreements and those closed in the last few days, newest first."""
        sim = managed(sim_id).sim
        found = [a for a in sim.state.agreements.agreements if a.open or not open_only]
        found.sort(key=lambda a: (-a.made_tick, a.id))
        return [agreement_view(sim, a) for a in found[:200]]

    @app.get("/api/simulations/{sim_id}/civics")
    async def get_civics(sim_id: str) -> CivicOverview:
        return civic_overview(managed(sim_id).sim)

    @app.get("/api/simulations/{sim_id}/relationships")
    async def get_relationships(sim_id: str) -> RelationshipGraph:
        return relationship_graph(managed(sim_id).sim)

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
        m.flush()
        return m.repo.metrics_history(sim_id, limit=limit)

    @app.post("/api/simulations/{sim_id}/control")
    async def control(sim_id: str, body: ControlRequest) -> SimulationSummary:
        m = managed(sim_id)
        ctl = m.controller
        if body.action == "pause":
            ctl.pause()
        elif body.action == "resume":
            ctl.resume()
        elif body.action == "step":
            ctl.pause()
            for _ in range(body.steps):
                await ctl.step()
        elif body.action == "speed":
            if body.speed is None:
                raise HTTPException(status_code=422, detail="speed is required")
            try:
                ctl.set_speed(body.speed)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from None
        m.flush()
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
        m.flush()
        snap_id = m.save_snapshot(body.label)
        return SnapshotInfo(id=snap_id, tick=m.sim.clock.tick, label=body.label)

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
        queue = m.subscribe()
        try:
            await websocket.send_text(
                '{"type":"hello","world":' + world_view(m.sim, m.summary()).model_dump_json() + "}"
            )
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
