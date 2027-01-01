"""API, persistence and WebSocket tests (SQLite by default, PostgreSQL if configured)."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from republic.api.app import create_app
from republic.api.settings import Settings


def _url(tmp_path: Path) -> str:
    return os.environ.get("REPUBLIC_TEST_DATABASE_URL") or f"sqlite:///{tmp_path / 'test.db'}"


def _reset_postgres() -> None:
    url = os.environ.get("REPUBLIC_TEST_DATABASE_URL")
    if not url:
        return
    from sqlalchemy import create_engine, text

    eng = create_engine(url)
    with eng.begin() as conn:
        for table in (
            "biographies",
            "event_actors",
            "cognition_records",
            "metrics",
            "transactions",
            "events",
            "snapshots",
            "simulations",
            "alembic_version",
        ):
            conn.execute(text(f"DROP TABLE IF EXISTS {table} CASCADE"))
    eng.dispose()


@pytest.fixture(autouse=True)
def clean_database() -> Iterator[None]:
    _reset_postgres()
    yield
    _reset_postgres()


@pytest.fixture
def client(tmp_path: Path) -> Iterator[TestClient]:
    settings = Settings(
        create_first_town=True,
        database_url=_url(tmp_path),
        default_population=12,
        default_speed=0.5,
    )
    with TestClient(create_app(settings)) as c:
        yield c


def _default_id(client: TestClient) -> str:
    sims = client.get("/api/simulations").json()
    assert len(sims) == 1
    return str(sims[0]["id"])


def test_default_simulation_is_created(client: TestClient) -> None:
    sim_id = _default_id(client)
    world = client.get(f"/api/simulations/{sim_id}/world").json()
    assert world["simulation"]["population"] == 12
    assert len(world["rows"]) == world["height"]
    assert len(world["citizens"]) == 12
    assert {loc["kind"] for loc in world["locations"]} >= {
        "house",
        "grocery",
        "farm",
        "workshop",
        "park",
        "square",
        "wilds",
    }


def test_controls_step_pause_resume_speed(client: TestClient) -> None:
    sim_id = _default_id(client)
    paused = client.post(f"/api/simulations/{sim_id}/control", json={"action": "pause"}).json()
    assert paused["running"] is False
    # A pause answers at once, maybe in the middle of a tick. A step waits for that one.
    first = client.post(f"/api/simulations/{sim_id}/control", json={"action": "step"}).json()
    tick = first["tick"]
    stepped = client.post(
        f"/api/simulations/{sim_id}/control", json={"action": "step", "steps": 5}
    ).json()
    assert stepped["tick"] == tick + 5
    time.sleep(0.3)
    assert client.get(f"/api/simulations/{sim_id}").json()["tick"] == tick + 5
    fast = client.post(
        f"/api/simulations/{sim_id}/control", json={"action": "speed", "speed": 32}
    ).json()
    assert fast["speed"] == 32
    bad = client.post(f"/api/simulations/{sim_id}/control", json={"action": "speed", "speed": 0})
    assert bad.status_code == 422
    resumed = client.post(f"/api/simulations/{sim_id}/control", json={"action": "resume"}).json()
    assert resumed["running"] is True


def test_events_citizen_detail_and_metrics(client: TestClient) -> None:
    sim_id = _default_id(client)
    client.post(f"/api/simulations/{sim_id}/control", json={"action": "pause"})
    for _ in range(4):
        client.post(f"/api/simulations/{sim_id}/control", json={"action": "step", "steps": 48})
    events = client.get(f"/api/simulations/{sim_id}/events", params={"limit": 50}).json()
    assert events and events[0]["seq"] > events[-1]["seq"]
    world = client.get(f"/api/simulations/{sim_id}/world").json()
    cid = world["citizens"][0]["id"]
    detail = client.get(f"/api/simulations/{sim_id}/citizens/{cid}").json()
    assert detail["identity"]["id"] == cid
    assert "openness" in detail["personality"]
    assert detail["decisions"]
    held = [
        g
        for c in world["citizens"]
        for key in ("goals", "past_goals")
        for g in client.get(f"/api/simulations/{sim_id}/citizens/{c['id']}").json()[key]
    ]
    assert {"active", "achieved"} <= {g["status"] for g in held}
    assert all(0 <= g["progress"] <= 1 and g["factors"] for g in held)
    planned = [g["plan"] for g in held if g["plan"]]
    assert planned and all(p["steps"] and p["factors"] for p in planned)
    assert any(t["outcome"] == "worked" for g in held for t in g["tried"])
    people = [
        client.get(f"/api/simulations/{sim_id}/citizens/{c['id']}").json()
        for c in world["citizens"]
    ]
    learned = [p["insights"] for p in people if p["insights"]]
    assert learned and any(p["experiences"] for p in people)
    assert all(i["text"] and i["because"] and 0 < i["confidence"] < 1 for i in learned[0])
    weights = [abs(i["value"]) * i["confidence"] for i in learned[0]]
    assert weights == sorted(weights, reverse=True)
    assert all(p["reflections"][0]["considered"] > 0 for p in people if p["insights"])
    family = detail["family"]
    assert family["life_stage"] == "adult" and family["home_name"]
    housing = detail["housing"]
    assert housing["tenure"] in ("owner", "tenant", "household", "homeless")
    assert housing["home_name"]
    assert len(world["properties"]) == sum(
        1 for loc in world["locations"] if loc["kind"] == "house"
    )
    assert all(p["owner_name"] for p in world["properties"])
    assert detail["identity"]["life_stage"] == "adult"
    mine = client.get(f"/api/simulations/{sim_id}/events", params={"citizen_id": cid}).json()
    assert all(cid in e["actor_ids"] for e in mine)
    typed = client.get(f"/api/simulations/{sim_id}/events", params={"type": "day_started"}).json()
    assert typed and all(e["type"] == "day_started" for e in typed)
    metrics = client.get(f"/api/simulations/{sim_id}/metrics").json()
    assert len(metrics) >= 40
    assert metrics[-1]["money_supply"] == metrics[0]["money_supply"]
    graph = client.get(f"/api/simulations/{sim_id}/relationships").json()
    assert graph["nodes"]
    assert set(detail["promises"]) == {"kept", "broken", "trustworthiness", "reputation_immune"}
    assert isinstance(detail["agreements"], list)
    deals = client.get(f"/api/simulations/{sim_id}/agreements").json()
    assert deals["as_of_tick"] == 193
    for deal in deals["agreements"]:
        assert deal["terms"] and deal["outcome"] in ("open", "kept", "broken", "lapsed", "void")
        involved = client.get(f"/api/simulations/{sim_id}/citizens/{deal['proposer']['id']}")
        assert deal["id"] in [a["id"] for a in involved.json()["agreements"]]
    assert "promise_keep_rate" in metrics[-1]
    assert client.get(f"/api/simulations/{sim_id}/citizens/nope").status_code == 404
    assert client.get("/api/simulations/nope").status_code == 404


def test_snapshot_restore_and_branch(client: TestClient) -> None:
    sim_id = _default_id(client)
    client.post(f"/api/simulations/{sim_id}/control", json={"action": "pause"})
    client.post(f"/api/simulations/{sim_id}/control", json={"action": "step", "steps": 10})
    snap = client.post(f"/api/simulations/{sim_id}/snapshots", json={"label": "t10"}).json()
    client.post(f"/api/simulations/{sim_id}/control", json={"action": "step", "steps": 20})
    restored = client.post(
        f"/api/simulations/{sim_id}/restore", json={"snapshot_id": snap["id"]}
    ).json()
    assert restored["tick"] == snap["tick"]
    events = client.get(f"/api/simulations/{sim_id}/events", params={"limit": 1000}).json()
    assert all(e["tick"] < snap["tick"] for e in events)
    branch = client.post(
        f"/api/simulations/{sim_id}/branch", json={"snapshot_id": snap["id"]}
    ).json()
    assert branch["id"] != sim_id
    assert branch["parent_id"] == sim_id
    assert len(client.get("/api/simulations").json()) == 2


def test_websocket_streams_ticks(client: TestClient) -> None:
    sim_id = _default_id(client)
    client.post(f"/api/simulations/{sim_id}/control", json={"action": "speed", "speed": 32})
    client.post(f"/api/simulations/{sim_id}/control", json={"action": "resume"})
    with client.websocket_connect(f"/ws/simulations/{sim_id}") as ws:
        hello = json.loads(ws.receive_text())
        assert hello["type"] == "hello"
        assert hello["world"]["width"] > 0
        ticks = []
        for _ in range(20):
            msg = json.loads(ws.receive_text())
            if msg["type"] == "tick":
                ticks.append(msg["simulation"]["tick"])
                assert isinstance(msg["identities"], list)
                assert msg["properties"]
            if len(ticks) >= 3:
                break
        assert len(ticks) >= 3
        assert ticks == sorted(ticks)


def test_resume_after_restart(tmp_path: Path) -> None:
    settings = Settings(
        create_first_town=True,
        database_url=_url(tmp_path),
        default_population=10,
        default_speed=0.5,
    )
    with TestClient(create_app(settings)) as c:
        sim_id = _default_id(c)
        c.post(f"/api/simulations/{sim_id}/control", json={"action": "pause"})
        tick = c.post(
            f"/api/simulations/{sim_id}/control", json={"action": "step", "steps": 7}
        ).json()["tick"]
    with TestClient(create_app(settings)) as c:
        again = c.get(f"/api/simulations/{sim_id}").json()
        assert again["tick"] == tick
        assert again["running"] is False


def test_a_failed_town_says_so_and_goes_on_from_its_last_snapshot(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from republic.simulation.engine import Simulation

    settings = Settings(
        create_first_town=True, database_url=_url(tmp_path), default_population=10, default_speed=64
    )
    real_step = Simulation.step

    def breaks_at_five(sim: Simulation) -> object:
        if sim.clock.tick == 5:
            sim.state.citizens[0].first_name = "Halfdone"
            raise KeyError("word")
        return real_step(sim)

    monkeypatch.setattr(Simulation, "step", breaks_at_five)
    with TestClient(create_app(settings)) as c:
        sim_id = _default_id(c)
        url = f"/api/simulations/{sim_id}"
        until = time.monotonic() + 10
        while c.get(url).json()["failure"] is None and time.monotonic() < until:
            time.sleep(0.02)
        town = c.get(url).json()
        assert town["failure"] == "KeyError: 'word'" and town["running"] is False
        for action in ("resume", "step"):
            refused = c.post(f"{url}/control", json={"action": action})
            assert refused.status_code == 409 and "KeyError" in refused.json()["detail"]
        assert c.post(f"{url}/snapshots", json={"label": "mine"}).status_code == 409
        snaps = c.get(f"{url}/snapshots").json()
        back = c.post(f"{url}/restore", json={"snapshot_id": snaps[-1]["id"]}).json()
        assert back["failure"] is None and back["tick"] == snaps[-1]["tick"]
        # Let it fail once more, then restart the server with the error fixed.
        c.post(f"{url}/control", json={"action": "step", "steps": 6})
        assert c.get(url).json()["failure"] is not None
    monkeypatch.setattr(Simulation, "step", real_step)
    with TestClient(create_app(settings)) as c:
        town = c.get(url).json()
        assert town["failure"] is None and town["tick"] == snaps[-1]["tick"]
        assert "Halfdone" not in c.get(f"{url}/world").text
        stepped = c.post(f"{url}/control", json={"action": "step", "steps": 8}).json()
        assert stepped["tick"] == snaps[-1]["tick"] + 8


def test_families_endpoint(client: TestClient) -> None:
    sim_id = _default_id(client)
    view = client.get(f"/api/simulations/{sim_id}/families").json()
    assert len(view["people"]) == 12
    assert view["couples"] == []
    assert view["separation_attachment"] < view["partnership_attachment"]
    assert client.get("/api/simulations/nope/families").status_code == 404


def test_civics_endpoint_and_government_presets(client: TestClient) -> None:
    sim_id = _default_id(client)
    overview = client.get(f"/api/simulations/{sim_id}/civics").json()
    assert overview["enabled"] is True and overview["founding_allowed"] is True
    assert overview["institutions"] == [] and overview["needed_signatures"] >= 3
    assert "income_tax" in overview["rule_types"]
    created = client.post(
        "/api/simulations",
        json={"population": 10, "start": False, "government": "philosopher_king"},
    ).json()
    client.post(f"/api/simulations/{created['id']}/control", json={"action": "step", "steps": 96})
    king = client.get(f"/api/simulations/{created['id']}/civics").json()
    assert king["ruler_mode"] == "philosopher_king"
    council = king["institutions"][0]
    assert council["procedure"] == "decree" and council["leader"]["id"]
    detail = client.get(
        f"/api/simulations/{created['id']}/citizens/{council['leader']['id']}"
    ).json()
    assert detail["roles"] == ["Ruler of the Town Council"]
    assert detail["civic"]["day"] == 0
    bad = client.post("/api/simulations", json={"government": "anarchy-ish"})
    assert bad.status_code == 422


def test_server_answers_while_a_tick_waits_on_a_model(tmp_path: Path) -> None:
    settings = Settings(
        create_first_town=True,
        database_url=_url(tmp_path),
        default_population=10,
        default_speed=0.5,
    )
    with TestClient(create_app(settings)) as c:
        sim_id = _default_id(c)
        c.post(f"/api/simulations/{sim_id}/control", json={"action": "pause"})
        sim = c.app.state.manager.get(sim_id).sim  # type: ignore[attr-defined]
        # Pretend a real model is in use: the server then keeps the world from
        # the end of each tick for pages that open mid-tick.
        sim.cognition.provider.name = "ollama:fake"
        c.post(f"/api/simulations/{sim_id}/control", json={"action": "step", "steps": 1})
        real_step = sim.step

        def slow_step():  # type: ignore[no-untyped-def]
            time.sleep(1.5)  # a slow model call
            return real_step()

        sim.step = slow_step
        c.post(f"/api/simulations/{sim_id}/control", json={"action": "speed", "speed": 32})
        c.post(f"/api/simulations/{sim_id}/control", json={"action": "resume"})
        time.sleep(0.2)  # a tick is now running
        started = time.monotonic()
        assert c.get("/api/health").json() == {"status": "ok"}
        assert c.get("/api/simulations").status_code == 200
        paused = c.post(f"/api/simulations/{sim_id}/control", json={"action": "pause"})
        assert paused.json()["running"] is False
        world = c.get(f"/api/simulations/{sim_id}/world")
        assert world.status_code == 200 and world.json()["width"] > 0
        with c.websocket_connect(f"/ws/simulations/{sim_id}") as ws:
            assert json.loads(ws.receive_text())["type"] == "hello"
            # The world is from before the pause; the status after it is not.
            assert json.loads(ws.receive_text())["simulation"]["running"] is False
        civics = c.get(f"/api/simulations/{sim_id}/civics")
        assert civics.json()["as_of_tick"] == world.json()["simulation"]["tick"]
        assert time.monotonic() - started < 1.0  # none of these waited for the tick
        sim.step = real_step


def test_migrations_retry_while_the_database_starts(monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from sqlalchemy.exc import OperationalError

    from republic.api import app as app_module

    calls: list[str] = []

    def flaky(url: str) -> None:
        calls.append(url)
        if len(calls) < 3:
            raise OperationalError("connect", {}, Exception("connection refused"))

    monkeypatch.setattr(app_module, "run_migrations", flaky)
    asyncio.run(app_module.migrate_when_ready("postgresql://x", attempts=5, wait_seconds=0))
    assert len(calls) == 3
    calls.clear()
    with pytest.raises(OperationalError):
        asyncio.run(app_module.migrate_when_ready("postgresql://x", attempts=2, wait_seconds=0))


@pytest.mark.parametrize("speed", [0, -1, 65])
def test_invalid_initial_speed_is_rejected(client: TestClient, speed: int) -> None:
    response = client.post("/api/simulations", json={"speed": speed})
    assert response.status_code == 422
    assert len(client.get("/api/simulations").json()) == 1


def test_same_seed_creates_independent_runs(client: TestClient) -> None:
    body = {"population": 12, "seed": 42, "start": False}
    ids = [_default_id(client)]
    for _ in range(2):
        response = client.post("/api/simulations", json=body)
        assert response.status_code == 201
        ids.append(response.json()["id"])
    assert len(set(ids)) == 3
    worlds = [client.get(f"/api/simulations/{i}/world").json() for i in ids[1:]]
    assert worlds[0]["citizens"] == worlds[1]["citizens"]


def test_restore_preserves_genesis_and_paused_cursor(tmp_path: Path) -> None:
    from republic.persistence.models import TransactionRow

    app = create_app(
        Settings(create_first_town=True, database_url=_url(tmp_path), default_population=10)
    )
    with TestClient(app) as client:
        sim_id = _default_id(client)
        path = f"/api/simulations/{sim_id}"
        client.post(f"{path}/control", json={"action": "pause"})
        snap = client.get(f"{path}/snapshots").json()[0]
        client.post(f"{path}/control", json={"action": "step", "steps": 3})
        response = client.post(f"{path}/restore", json={"snapshot_id": snap["id"]})
        assert response.json()["tick"] == 0
        manager = app.state.manager
        row = manager.repo.get_simulation(sim_id)
        assert (row.current_tick, row.status) == (0, "paused")
        sim = manager.get(sim_id).sim
        with manager.repo.session() as session:
            assert session.query(TransactionRow).count() == sim.ledger.totals.tx_count > 0
        events = client.get(f"{path}/events").json()
        assert len(events) == sim.log.next_seq > 0
        assert any(e["type"] == "simulation_started" for e in events)
        assert client.post(f"{path}/control", json={"action": "step"}).is_success


def test_failed_batch_retries_once_without_replaying_committed_data(tmp_path: Path) -> None:
    from unittest.mock import patch

    from republic.api.manager import ManagedSimulation
    from republic.persistence.models import TransactionRow
    from republic.persistence.repository import Repository, create_schema, make_engine
    from republic.simulation.config import SimulationConfig
    from republic.simulation.engine import Simulation

    engine = make_engine(f"sqlite:///{tmp_path / 'retry.db'}")
    create_schema(engine)
    repo = Repository(engine)
    sim = Simulation.create(SimulationConfig(population=10))
    repo.create_simulation(sim.state.simulation_id, sim.cfg)
    managed = ManagedSimulation(sim, repo, speed=1, running=False)
    before = sim.ledger.totals.tx_count
    with patch.object(repo, "write_batch", side_effect=RuntimeError("transient disconnect")):
        sim.step()
    with (
        patch.object(repo, "update_simulation", side_effect=RuntimeError("status failed")),
        pytest.raises(RuntimeError),
    ):
        managed.flush()
    managed.flush()
    with repo.session() as session:
        assert session.query(TransactionRow).count() == sim.ledger.totals.tx_count - before > 0
    assert repo.metrics_history(managed.id)
    assert repo.query_events(managed.id)
    engine.dispose()


def test_request_performance(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from republic.cli import sample_request
    from republic.cognition.performance import RequestMonitor
    from republic.cognition.provider import ProviderResult

    sim_id = _default_id(client)
    url = f"/api/simulations/{sim_id}/performance"
    assert client.get("/api/simulations/missing/performance").status_code == 404
    monitor = RequestMonitor()
    service = client.app.state.manager.get(sim_id).sim.cognition  # type: ignore[attr-defined]
    monkeypatch.setattr(service, "monitor", monitor)
    now = 10.0
    monkeypatch.setattr("republic.cognition.performance.monotonic", lambda: now)
    request = sample_request()
    key = monitor.start(request)
    now += 0.25
    live = client.get(url).json()
    assert live["active"][0]["elapsed_ms"] == 250
    assert live["average_ms"] is None and live["recent"] == []
    result = ProviderResult(raw_text="private response", tokens_in=42, tokens_out=7)
    monitor.finish(key, TimeoutError("private error"))
    monitor.finish(key, result)  # late response must not replace or duplicate the timeout
    key = monitor.start(request)
    now += 0.75
    monitor.finish(key, result)
    report = client.get(url).json()
    assert report["active"] == []
    assert report["average_ms"] == 500 and report["p95_ms"] == 750
    assert report["failures"] == 1
    assert [row["status"] for row in report["recent"]] == ["returned", "timeout"]
    assert report["recent"][0]["tokens_in"] == 42
    assert "private" not in json.dumps(report)
    for _ in range(101):
        monitor.finish(monitor.start(request), RuntimeError())
    latest = client.get(url).json()
    assert len(latest["recent"]) == latest["failures"] == 100


def test_a_town_with_model_minds(client: TestClient) -> None:
    body = {"name": "Minds", "seed": 5, "population": 8, "start": False, "model_share": 0.5}
    body["minds_wait"] = True
    sim_id = client.post("/api/simulations", json=body).json()["id"]
    client.post(f"/api/simulations/{sim_id}/control", json={"action": "step", "steps": 2})
    identities = client.get(f"/api/simulations/{sim_id}/world").json()["identities"]
    minds = [c["id"] for c in identities if c["mind"] == "model"]
    assert len(minds) == 4
    view = client.get(f"/api/simulations/{sim_id}/minds").json()
    assert view["in_use"] and view["waits"] and view["as_of_tick"] == 2
    assert view["done"] > 0
    assert {g["mind"]: g["people"] for g in view["groups"]} == {"rules": 4, "model": 4}
    detail = client.get(f"/api/simulations/{sim_id}/citizens/{minds[0]}").json()
    assert detail["identity"]["mind"] == "model"
    assert detail["day_plan"]["items"]
    assert detail["mind_log"][0]["decided_by"] in ("model", "cache", "fallback")
    share = {**body, "model_share": 1.5}
    assert client.post("/api/simulations", json=share).status_code == 422


def test_the_first_town_gets_the_minds_of_the_settings(tmp_path: Path) -> None:
    settings = Settings(
        create_first_town=True,
        database_url=_url(tmp_path),
        default_population=10,
        default_speed=0.5,
        default_model_share=0.2,
        default_minds_wait=True,
    )
    with TestClient(create_app(settings)) as c:
        view = c.get(f"/api/simulations/{_default_id(c)}/minds").json()
        assert view["waits"]
        assert {g["mind"]: g["people"] for g in view["groups"]} == {"rules": 8, "model": 2}


def test_an_empty_database_waits_for_the_start_page(tmp_path: Path) -> None:
    settings = Settings(
        database_url=_url(tmp_path),
        default_population=9,
        default_speed=0.5,
        default_model_share=0.25,
    )
    with TestClient(create_app(settings)) as c:
        assert c.get("/api/simulations").json() == []
        defaults = c.get("/api/new-town").json()
        assert defaults["population"] == 9
        assert defaults["speed"] == 0.5
        assert defaults["tick_minutes"] == 15
        assert defaults["model_share"] == 0.25
        assert defaults["minds_wait"] is False
        assert (defaults["min_population"], defaults["max_population"]) == (2, 500)
        assert defaults["cognition_provider"] == "mock"
        assert defaults["cognition_problem"] is None
        made = c.post(
            "/api/simulations",
            json={"name": "Eden", "seed": 7, "population": 6, "start": False, "government": "off"},
        )
        assert made.status_code == 201
        town = made.json()
        assert (town["name"], town["seed"], town["population"], town["running"]) == (
            "Eden",
            7,
            6,
            False,
        )
        assert [t["id"] for t in c.get("/api/simulations").json()] == [town["id"]]


def test_the_start_page_hears_when_the_model_cannot_be_set_up(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("COGNITION_PROVIDER", "openai")
    monkeypatch.setenv("COGNITION_MODEL", "gpt-4o-mini")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    with TestClient(create_app(Settings(database_url=_url(tmp_path)))) as c:
        defaults = c.get("/api/new-town").json()
        assert defaults["cognition_provider"] == "openai:gpt-4o-mini"
        assert "OPENAI_API_KEY" in defaults["cognition_problem"]
        refused = c.post("/api/simulations", json={"population": 4})
        assert refused.status_code == 400
        assert "OPENAI_API_KEY" in refused.json()["detail"]
