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
    settings = Settings(database_url=_url(tmp_path), default_population=12, default_speed=0.5)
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
    tick = paused["tick"]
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
    assert isinstance(deals, list)
    for deal in deals:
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
    settings = Settings(database_url=_url(tmp_path), default_population=10, default_speed=0.5)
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
