"""FastAPI application: REST endpoints and the live WebSocket feed.

Start with `uv run republic serve` (or `uvicorn republic.api.app:create_app
--factory`). With no towns in the database the server waits for the app's
start page to set one up (`POST /api/simulations`, defaults from
`GET /api/new-town`); with CREATE_FIRST_TOWN=true it creates a 20-citizen town
itself and runs it.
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

from republic.agents.generation import first_name_as, other_sex
from republic.api.experiments import (
    ExperimentDesk,
    ExperimentRunningError,
    preset_views,
    spec_for,
)
from republic.api.finished_views import STORY
from republic.api.life_story import life_story
from republic.api.manager import ManagedSimulation, SimulationManager
from republic.api.schemas import (
    MAX_POPULATION,
    MIN_POPULATION,
    AgreementList,
    CitizenDetail,
    CivicOverview,
    ControlRequest,
    CreateSimulation,
    DrawnFounder,
    ExperimentPreset,
    ExperimentSummary,
    ExperimentView,
    FamilyOverview,
    LifeStory,
    MindsView,
    NewTownDefaults,
    PerformanceReport,
    RelationshipGraph,
    RestoreRequest,
    SimulationSummary,
    SnapshotInfo,
    SnapshotRequest,
    StartExperiment,
    WorldView,
)
from republic.api.settings import Settings
from republic.api.timings import EndpointLog, TimeRequests
from republic.cognition.factory import ProviderConfigError
from republic.events.models import Event, EventCategory, EventType
from republic.persistence.repository import Repository, create_schema, make_engine
from republic.simulation.config import CrimeConfig, MindsConfig, SimulationConfig, government_preset
from republic.simulation.engine import preview_founders
from republic.simulation.runner import TownFailedError
from republic.story.build import Told
from republic.story.facts import StoryFacts
from republic.story.models import Summary
from republic.story.summary import NoBiographyError, write_summary

log = logging.getLogger("republic.api")
# Which tick an answer is from, for lists that have no room to say so themselves.
AS_OF_TICK = "X-As-Of-Tick"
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
        repo,
        default_population=settings.default_population,
        default_speed=settings.default_speed,
        default_minds=MindsConfig(
            model_share=settings.default_model_share, wait=settings.default_minds_wait
        ),
        default_crime=CrimeConfig(
            enabled=settings.default_theft,
            jail=settings.default_jail,
            executions=settings.default_executions,
        ),
        default_advice=settings.default_advice,
        create_first_town=settings.create_first_town,
    )
    desk = ExperimentDesk(Path(settings.experiments_dir))

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.run_migrations and ALEMBIC_DIR.exists():
            await migrate_when_ready(settings.database_url)
        else:
            create_schema(engine)
        await manager.start()
        yield
        await asyncio.to_thread(desk.shutdown)
        await manager.shutdown()
        engine.dispose()

    app = FastAPI(title="Republic", version="0.1.0", lifespan=lifespan)
    app.state.manager = manager
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in settings.cors_origins.split(",") if o.strip()],
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[AS_OF_TICK],
    )

    def endpoint_log(sim_id: str) -> EndpointLog | None:
        m = manager.sims.get(sim_id)
        return m.endpoints if m else None

    app.add_middleware(TimeRequests, log_for=endpoint_log)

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

    @app.get("/api/new-town")
    async def new_town_defaults() -> NewTownDefaults:
        """What the start page suggests for a new town, and the model it would use."""
        return manager.new_town_defaults()

    @app.get("/api/new-town/founders")
    def drawn_founders(
        population: Annotated[int, Query(ge=MIN_POPULATION, le=MAX_POPULATION)],
        seed: int = 42,
    ) -> list[DrawnFounder]:
        """Who would found a town of this size with this seed, in order."""
        config = SimulationConfig(seed=seed, population=population)
        return [
            DrawnFounder(
                first_name=c.first_name,
                last_name=c.last_name,
                age=c.age,
                sex=c.sex,
                other_first_name=first_name_as(c.first_name, c.sex, other_sex(c.sex)),
                home=home,
            )
            for c, home in preview_founders(config)
        ]

    @app.post("/api/simulations", status_code=201)
    async def create_simulation(body: CreateSimulation) -> SimulationSummary:
        config = SimulationConfig(
            name=body.name, seed=body.seed, population=body.population, founders=body.founders
        )
        config.institutions = government_preset(body.government)
        config.minds.model_share = body.model_share
        config.minds.wait = body.minds_wait
        config.crime.enabled = body.theft
        config.demographics.same_sex_partners = body.same_sex_partners
        config.advice.enabled = body.advice
        config.crime.jail = body.jail
        config.crime.executions = body.executions
        try:
            m = manager.create(config, speed=body.speed, running=body.start)
        except ProviderConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return m.summary()

    @app.get("/api/simulations/{sim_id}")
    async def get_simulation(sim_id: str) -> SimulationSummary:
        return managed(sim_id).summary()

    @app.get("/api/simulations/{sim_id}/performance")
    async def get_performance(sim_id: str) -> PerformanceReport:
        return managed(sim_id).performance()

    # The world is never read half-way through a tick. These views come from
    # the end of the last finished tick (see `ManagedSimulation.view`), already
    # turned into JSON, so with a slow model nobody waits for the running tick.

    async def finished(m: ManagedSimulation, key: str) -> Response:
        view = await m.view(key)
        return Response(content=view.body, media_type="application/json")

    @app.get("/api/simulations/{sim_id}/world", response_model=WorldView)
    async def get_world(sim_id: str) -> Response:
        m = managed(sim_id)
        return Response(content=await m.world_json(), media_type="application/json")

    @app.get("/api/simulations/{sim_id}/citizens/{citizen_id}", response_model=CitizenDetail)
    async def get_citizen(sim_id: str, citizen_id: str) -> Response:
        m = managed(sim_id)
        if citizen_id not in m.sim.citizens:
            raise HTTPException(status_code=404, detail="citizen not found")
        m.views.looked_at(citizen_id)
        return await finished(m, citizen_id)

    async def tell_story(
        m: ManagedSimulation, citizen_id: str
    ) -> tuple[StoryFacts, LifeStory, Told]:
        """The facts from the last finished tick, and the record up to then. The
        record is read on a worker thread, so nobody else waits for it."""
        if citizen_id not in m.sim.citizens:
            raise HTTPException(status_code=404, detail="citizen not found")
        key = STORY + citizen_id
        m.views.looked_at(key)
        facts = StoryFacts.model_validate_json((await m.view(key)).body)
        story, told = await asyncio.to_thread(life_story, m.repo, m.sim, facts)
        return facts, story, told

    @app.get("/api/simulations/{sim_id}/citizens/{citizen_id}/story")
    async def get_story(sim_id: str, citizen_id: str) -> LifeStory:
        """A citizen's life so far, put together from what the run recorded."""
        _, story, _ = await tell_story(managed(sim_id), citizen_id)
        return story

    @app.post("/api/simulations/{sim_id}/citizens/{citizen_id}/story/summary")
    async def write_story_summary(sim_id: str, citizen_id: str) -> Summary:
        """Have a short biography written from the timeline. Answers with the one on
        file if nothing has been added to the timeline since."""
        m = managed(sim_id)
        async with m.biography_lock:
            facts, _, told = await tell_story(m, citizen_id)
            try:
                return await asyncio.to_thread(
                    write_summary,
                    m.repo,
                    m.sim.cognition,
                    m.sim.cfg.story,
                    sim_id,
                    facts,
                    told.timeline,
                    lambda: manager.sims.get(sim_id) is m,
                )
            except NoBiographyError as exc:
                raise HTTPException(status_code=exc.status, detail=str(exc)) from exc

    @app.get("/api/simulations/{sim_id}/agreements", response_model=AgreementList)
    async def get_agreements(sim_id: str, open_only: bool = False) -> Response:
        """Open agreements and those closed in the last few days, newest first."""
        return await finished(managed(sim_id), "agreements:open" if open_only else "agreements")

    @app.get("/api/simulations/{sim_id}/civics", response_model=CivicOverview)
    async def get_civics(sim_id: str) -> Response:
        return await finished(managed(sim_id), "civics")

    @app.get("/api/simulations/{sim_id}/relationships", response_model=RelationshipGraph)
    async def get_relationships(sim_id: str) -> Response:
        return await finished(managed(sim_id), "relationships")

    @app.get("/api/simulations/{sim_id}/families", response_model=FamilyOverview)
    async def get_families(sim_id: str) -> Response:
        return await finished(managed(sim_id), "families")

    @app.get("/api/simulations/{sim_id}/minds", response_model=MindsView)
    async def get_minds(sim_id: str) -> Response:
        """Model minds next to rule-based ones, and how the model keeps up."""
        return await finished(managed(sim_id), "minds")

    # Handlers below that only query the database are plain `def` functions:
    # FastAPI runs those on a worker thread, so a slow query does not hold up
    # the event loop. The history was written at the end of the last tick.

    @app.get("/api/simulations/{sim_id}/events")
    def get_events(
        sim_id: str,
        response: Response,
        citizen_id: str | None = None,
        types: Annotated[list[str] | None, Query(alias="type")] = None,
        since_tick: int | None = None,
        until_tick: int | None = None,
        min_importance: float = 0.0,
        limit: Annotated[int, Query(ge=1, le=1000)] = 200,
    ) -> list[Event]:
        m = managed(sim_id)
        response.headers[AS_OF_TICK] = str(m.saved_tick)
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
    def get_metrics(
        sim_id: str,
        response: Response,
        limit: Annotated[int, Query(ge=1, le=5000)] = 720,
    ) -> list[dict[str, float]]:
        m = managed(sim_id)
        response.headers[AS_OF_TICK] = str(m.saved_tick)
        return m.repo.metrics_history(sim_id, limit=limit)

    @app.post("/api/simulations/{sim_id}/control")
    async def control(sim_id: str, body: ControlRequest) -> SimulationSummary:
        m = managed(sim_id)
        ctl = m.controller
        try:
            if body.action == "pause":
                # Answers at once; a tick already running finishes first.
                ctl.pause()
            elif body.action == "resume":
                ctl.resume()
            elif body.action == "step":
                ctl.pause()
                for _ in range(body.steps):
                    await ctl.step()
        except TownFailedError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from None
        if body.action == "speed":
            if body.speed is None:
                raise HTTPException(status_code=422, detail="speed is required")
            try:
                ctl.set_speed(body.speed)
            except ValueError as exc:
                raise HTTPException(status_code=422, detail=str(exc)) from None
        await asyncio.to_thread(m.save_status)
        m.broadcast_status()
        return m.summary()

    @app.get("/api/simulations/{sim_id}/snapshots")
    def list_snapshots(sim_id: str) -> list[SnapshotInfo]:
        managed(sim_id)
        return [
            SnapshotInfo(id=i, tick=t, label=label)
            for i, t, label in manager.repo.list_snapshots(sim_id)
        ]

    @app.post("/api/simulations/{sim_id}/snapshots", status_code=201)
    async def save_snapshot(sim_id: str, body: SnapshotRequest) -> SnapshotInfo:
        m = managed(sim_id)
        async with m.lock:
            if m.controller.failure is not None:
                raise HTTPException(
                    status_code=409, detail="this town stopped in the middle of a tick"
                )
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

    # Experiments (api/experiments.py). Plain functions: they read files, start a
    # process or wait for one to end, so they run on a worker thread.

    @app.get("/api/experiments/presets")
    def experiment_presets() -> list[ExperimentPreset]:
        return preset_views()

    @app.get("/api/experiments")
    def list_experiments() -> list[ExperimentSummary]:
        return desk.listed()

    @app.post("/api/experiments", status_code=201)
    def start_experiment(body: StartExperiment) -> ExperimentSummary:
        try:
            return desk.start(spec_for(body))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc.args[0])) from exc
        except ExperimentRunningError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    @app.get("/api/experiments/{experiment_id}")
    def get_experiment(experiment_id: str) -> ExperimentView:
        try:
            return desk.view(experiment_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="experiment not found") from None

    @app.post("/api/experiments/{experiment_id}/stop")
    def stop_experiment(experiment_id: str) -> ExperimentSummary:
        """End a running experiment. Seeds finished in every arm are kept."""
        try:
            return desk.stop(experiment_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="experiment not found") from None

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
        # A world kept from before a pause or a change of speed still shows the old one.
        queue.put_nowait(m.status_json())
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
