"""Views served from the last finished tick, their timings, and one citizen's events."""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import make_sim
from republic.api.app import create_app, run_migrations
from republic.api.finished_views import MAX_RECENT, SHARED, FinishedViews
from republic.api.manager import ManagedSimulation
from republic.api.settings import Settings
from republic.api.timings import Spread
from republic.api.view_benchmark import SlowProvider, run_view_benchmark
from republic.persistence.repository import Repository, make_engine
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation

VIEWS = ["civics", "relationships", "families", "agreements"]


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        create_first_town=True,
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        default_population=12,
        default_speed=0.5,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def _managed(client: TestClient) -> ManagedSimulation:
    (managed,) = client.app.state.manager.sims.values()  # type: ignore[attr-defined]
    assert isinstance(managed, ManagedSimulation)
    return managed


def _wait_for(check: Any, seconds: float = 20.0) -> Any:
    stop_at = time.monotonic() + seconds
    while time.monotonic() < stop_at:
        found = check()
        if found:
            return found
        time.sleep(0.02)
    raise AssertionError("it never happened")


def test_views_answer_during_a_slow_tick_with_the_previous_ticks_data(client: TestClient) -> None:
    managed = _managed(client)
    sim, url = managed.sim, f"/api/simulations/{managed.id}"
    client.post(f"{url}/control", json={"action": "pause"})
    client.post(f"{url}/control", json={"action": "step", "steps": 40})
    provider = SlowProvider(0.0)
    sim.cognition.provider = provider
    sim.cfg.conversation.model_share = 1.0
    sim.cfg.conversation.model_turns_per_day = 10_000
    client.post(f"{url}/control", json={"action": "step"})
    provider.seconds = 3.0  # from now on, a tick with a conversation takes long
    client.post(f"{url}/control", json={"action": "speed", "speed": 32})
    client.post(f"{url}/control", json={"action": "resume"})
    # Wait until a tick is held up by the model.
    _wait_for(lambda: client.get(f"{url}/performance").json()["active"])

    finished = sim.clock.tick
    cid = sim.state.citizens[-1].id  # someone nobody has looked at before
    started = time.monotonic()
    for path in [*VIEWS, "agreements?open_only=true", f"citizens/{cid}"]:
        assert client.get(f"{url}/{path}").json()["as_of_tick"] == finished, path
    for path in ["events", f"events?citizen_id={cid}", "metrics"]:
        answer = client.get(f"{url}/{path}")
        assert answer.json() and answer.headers["X-As-Of-Tick"] == str(finished), path
    assert time.monotonic() - started < 1.0
    report = client.get(f"{url}/performance").json()
    assert sim.clock.tick == finished and report["ticks"]["running_ms"] > 0  # still the same tick

    # Once it is over, the views move on.
    client.post(f"{url}/control", json={"action": "pause"})
    provider.seconds = 0.0
    _wait_for(lambda: not managed.lock.locked())
    assert client.get(f"{url}/civics").json()["as_of_tick"] == sim.clock.tick > finished
    slowest = client.get(f"{url}/performance").json()
    assert slowest["ticks"]["max_ms"] >= 2000
    civics = next(e for e in slowest["endpoints"] if e["endpoint"] == "GET /civics")
    assert civics["response"]["count"] == 2 and civics["lock_wait"]["max_ms"] < 1000


def test_a_view_is_built_once_per_tick(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    managed = _managed(client)
    url = f"/api/simulations/{managed.id}"
    client.post(f"{url}/control", json={"action": "pause"})
    built: list[int] = []
    real = SHARED["civics"]

    def counted(sim: Simulation) -> Any:
        built.append(sim.clock.tick)
        return real(sim)

    monkeypatch.setitem(SHARED, "civics", counted)
    client.post(f"{url}/control", json={"action": "step"})
    first, again = (client.get(f"{url}/civics").json() for _ in range(2))
    client.post(f"{url}/control", json={"action": "step"})
    later = client.get(f"{url}/civics").json()
    assert first == again and later["as_of_tick"] == first["as_of_tick"] + 1
    # On the mock provider nothing is prepared that nobody asks for.
    assert built == [first["as_of_tick"], later["as_of_tick"]]


def test_time_spent_waiting_for_a_tick_is_reported(client: TestClient) -> None:
    managed = _managed(client)
    url = f"/api/simulations/{managed.id}"
    client.post(f"{url}/control", json={"action": "pause"})
    real_step = managed.sim.step

    def slow_step() -> Any:
        time.sleep(0.6)
        return real_step()

    # On the mock provider no views are kept, so the first one waits for the tick.
    managed.sim.step = slow_step  # type: ignore[method-assign]
    client.post(f"{url}/control", json={"action": "resume"})
    _wait_for(managed.lock.locked)
    tick = managed.sim.clock.tick
    assert client.get(f"{url}/families").json()["as_of_tick"] > tick
    client.post(f"{url}/control", json={"action": "pause"})
    report = client.get(f"{url}/performance").json()
    families = next(e for e in report["endpoints"] if e["endpoint"] == "GET /families")
    assert 200 < families["lock_wait"]["max_ms"] <= families["response"]["max_ms"]
    assert client.get("/api/simulations/nope/families").status_code == 404


def test_a_view_that_cannot_be_built_does_not_stop_the_town(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    managed = _managed(client)
    url = f"/api/simulations/{managed.id}"
    client.post(f"{url}/control", json={"action": "pause"})
    managed.sim.cognition.provider = SlowProvider(0.0)

    def broken(sim: Simulation) -> Any:
        raise ValueError("no view today")

    monkeypatch.setitem(SHARED, "civics", broken)
    tick = managed.sim.clock.tick
    stepped = client.post(f"{url}/control", json={"action": "step", "steps": 2})
    assert stepped.json()["tick"] == tick + 2


def test_citizens_looked_at_lately_are_refreshed_first(monkeypatch: pytest.MonkeyPatch) -> None:
    now = 1000.0
    monkeypatch.setattr("republic.api.finished_views.monotonic", lambda: now)
    monkeypatch.setattr("republic.api.finished_views.MIN_SPARE_SECONDS", 0.0)
    sim = make_sim(population=MAX_RECENT + 8)
    views = FinishedViews(sim)
    ids = list(sim.citizens)
    for cid in ids[: MAX_RECENT + 2]:
        views.looked_at(cid)
    views.refresh(0.0)  # no time to spare for anyone else
    # Only so many are remembered: the two looked at longest ago made room.
    assert [cid for cid in ids if views.kept(cid)] == ids[2 : MAX_RECENT + 2]
    assert all(views.kept(key) for key in SHARED)
    now += 59
    views.looked_at(ids[5])
    now += 2  # a minute after all the others
    sim.step()
    views.refresh(0.0)

    def up_to_date() -> list[str]:
        return [cid for cid in ids if (v := views.kept(cid)) and v.tick == sim.clock.tick]

    assert up_to_date() == [ids[5]]
    # With time to spare everyone is brought up to date (this clock stands still).
    views.refresh(10.0)
    assert up_to_date() == ids


def test_reading_views_does_not_change_the_run() -> None:
    watched, plain = make_sim(population=12), make_sim(population=12)
    views = FinishedViews(watched)
    for _ in range(96 * 2):
        watched.step()
        views.refresh(10.0)
    plain.run(96 * 2)
    assert watched.digest == plain.digest
    assert watched.snapshot_json() == plain.snapshot_json()


def test_spread() -> None:
    assert Spread.of([]) == Spread(count=0, p50_ms=0, p95_ms=0, max_ms=0)
    spread = Spread.of(i / 1000 for i in range(100, 0, -1))
    assert (spread.p50_ms, spread.p95_ms, spread.max_ms) == (50, 95, 100)


def test_view_benchmark_reports_every_view() -> None:
    report = run_view_benchmark(citizens=8, seconds=1.0, call_seconds=0.05)
    assert report.failures == 0
    assert {"citizen", "civics", "relationships"} <= set(report.views)
    assert all(v.count > 0 for v in report.views.values())


# -- one citizen's events ----------------------------------------------------------


def _recorded_town(repo: Repository, days: int) -> tuple[Simulation, list[Any]]:
    events: list[Any] = []
    transactions: list[Any] = []
    sim = Simulation.create(
        SimulationConfig(population=20, seed=5),
        event_sink=events.append,
        transaction_sink=transactions.append,
    )
    sim.run(96 * days)
    repo.create_simulation(sim.state.simulation_id, sim.cfg)
    repo.write_batch(sim.state.simulation_id, events, transactions, [], [])
    return sim, events


def test_one_citizens_events_are_complete_and_indexed(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'events.db'}"
    run_migrations(url)
    engine = make_engine(url)
    repo = Repository(engine)
    sim, events = _recorded_town(repo, days=3)
    sim_id = sim.state.simulation_id
    for c in sim.state.citizens:
        mine = [e.seq for e in reversed(events) if c.id in e.actor_ids]
        # Few enough that the old way, a window of the town's latest events, missed some.
        assert [r.seq for r in repo.query_events(sim_id, citizen_id=c.id, limit=10)] == mine[:10]
        assert [r.seq for r in repo.query_events(sim_id, citizen_id=c.id, limit=9999)] == mine
    c = sim.state.citizens[0]
    bought = repo.query_events(
        sim_id, citizen_id=c.id, types=["food_purchased"], since_tick=96, min_importance=0.1
    )
    assert [r.seq for r in bought] == [
        e.seq
        for e in reversed(events)
        if c.id in e.actor_ids and e.type == "food_purchased" and e.tick >= 96
        if e.importance >= 0.1
    ][:200]
    assert repo.query_events(sim_id, citizen_id="nobody") == []
    with repo.session() as s:
        plan = s.execute(
            text(
                "EXPLAIN QUERY PLAN SELECT e.* FROM events e JOIN event_actors a"
                " ON a.simulation_id = e.simulation_id AND a.seq = e.seq"
                " WHERE a.simulation_id = 'x' AND a.actor_id = 'y' ORDER BY a.seq DESC LIMIT 10"
            )
        )
        steps = [str(row[3]) for row in plan]
        assert all("USING" in step and "INDEX" in step for step in steps), steps

    # Rewinding forgets the later rows of both tables.
    half = events[len(events) // 2].seq
    repo.rewind(sim_id, 0, next_event=half, next_tx=0, status="paused", speed=1.0)
    left = repo.query_events(sim_id, citizen_id=c.id, limit=9999)
    assert left and all(r.seq < half for r in left)
    with repo.session() as s:
        assert s.scalar(text("SELECT max(seq) FROM event_actors")) < half
    repo.delete_simulation(sim_id)
    with repo.session() as s:
        assert s.scalar(text("SELECT count(*) FROM event_actors")) == 0
    engine.dispose()


def test_the_migration_fills_in_who_took_part_in_older_events(tmp_path: Path) -> None:
    from alembic import command
    from alembic.config import Config

    from republic.api.app import ALEMBIC_DIR

    url = f"sqlite:///{tmp_path / 'old.db'}"
    cfg = Config()
    cfg.set_main_option("script_location", str(ALEMBIC_DIR))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    engine = make_engine(url)
    repo = Repository(engine)
    sim, _ = _recorded_town(repo, days=1)

    def rows() -> list[Any]:
        with repo.session() as s:
            found = s.execute(text("SELECT * FROM event_actors ORDER BY actor_id, seq"))
            return [tuple(r) for r in found]

    written = rows()
    assert written and {r[1] for r in written} >= set(sim.citizens)
    # Go back to the older schema, which has the events but not this table.
    command.downgrade(cfg, "0001")
    command.upgrade(cfg, "head")
    assert rows() == written
    engine.dispose()
