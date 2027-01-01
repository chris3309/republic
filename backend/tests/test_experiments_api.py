"""Experiments over the API: choosing, starting, following, stopping, reading.

These start real jobs (a process of their own each), so the towns are tiny.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import republic.api.experiments as desk_module
from republic.api.app import create_app
from republic.api.settings import Settings
from republic.cli import main

TINY = {"preset": "free_will", "arms": ["replay"], "seeds": [3, 8], "days": 1, "population": 6}
# Far more than a test waits for.
LONG = {"preset": "free_will", "seeds": [1], "days": 365, "population": 200}


@pytest.fixture
def results(tmp_path: Path) -> Path:
    return tmp_path / "experiments"


@pytest.fixture
def client(tmp_path: Path, results: Path) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        create_first_town=False,
        run_migrations=False,
        experiments_dir=str(results),
    )
    with TestClient(create_app(settings)) as c:
        yield c


def wait_for_end(client: TestClient, experiment_id: str) -> dict[str, Any]:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        view: dict[str, Any] = client.get(f"/api/experiments/{experiment_id}").json()
        if view["experiment"]["state"] != "running":
            return view
        time.sleep(0.05)
    raise AssertionError("the experiment did not end")


def start(client: TestClient, body: dict[str, object]) -> dict[str, Any]:
    res = client.post("/api/experiments", json=body)
    assert res.status_code == 201, res.text
    started: dict[str, Any] = res.json()
    return started


def test_presets_say_what_can_be_chosen(client: TestClient) -> None:
    presets = {p["name"]: p for p in client.get("/api/experiments/presets").json()}
    reset = presets["great_reset"]
    assert reset["title"] == "Great Reset"
    assert [a["name"] for a in reset["arms"]] == ["baseline", "reset"]
    # The reset happens on day 30, so it takes 31 days to see it.
    assert [a["min_days"] for a in reset["arms"]] == [1, 31]


def test_start_follow_and_read_the_comparison(client: TestClient, results: Path) -> None:
    assert client.get("/api/experiments").json() == []
    started = start(client, TINY)
    assert started["state"] == "running"
    assert started["arms"] == ["baseline", "replay"]  # the baseline always runs
    assert (started["runs_done"], started["runs_total"]) == (0, 4)

    view = wait_for_end(client, started["id"])
    assert view["experiment"]["state"] == "finished", view
    assert view["experiment"]["runs_done"] == 4
    comparison = view["comparison"]
    assert (comparison["seeds"], comparison["days"], comparison["population"]) == ([3, 8], 1, 6)
    replay = comparison["arms"][1]
    # The replay arm changes nothing: identical on every seed.
    assert replay["divergence"] == {"3": None, "8": None}
    assert all(d["mean"] == 0 for d in replay["vs_baseline"].values())
    assert view["labels"]["population"] == "Population"
    assert view["report"].startswith("# Free Will")
    # The same files as from the command line, and nothing half-written.
    assert [p.name for p in results.iterdir()] == [started["id"]]
    assert (results / started["id"] / "daily.csv").exists()
    # Finished results do not depend on this server having run them.
    other = desk_module.ExperimentDesk(results)
    assert [e.id for e in other.listed()] == [started["id"]]


def test_runs_are_reported_as_they_finish(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desk_module, "web_workers", lambda: 1)
    # One tiny run after another; enough of them to be seen part of the way.
    started = start(client, {**TINY, "seeds": list(range(6)), "days": 3})
    seen = []
    while True:
        view = client.get(f"/api/experiments/{started['id']}").json()
        if view["experiment"]["state"] != "running":
            break
        assert view["comparison"] is None
        assert len(view["runs"]) == view["experiment"]["runs_done"]
        seen.append(view["runs"])
        time.sleep(0.02)
    partial = [runs for runs in seen if 0 < len(runs) < 12]
    assert partial
    assert partial[0][0]["arm"] == "baseline"
    assert partial[0][0]["seed"] == 0


def test_one_at_a_time_and_stop(client: TestClient, results: Path) -> None:
    started = start(client, LONG)
    refused = client.post("/api/experiments", json=TINY)
    assert refused.status_code == 409
    assert "already running" in refused.json()["detail"]

    stopped = client.post(f"/api/experiments/{started['id']}/stop").json()
    assert stopped["state"] == "stopped"
    assert stopped["error"] is None
    assert list(results.iterdir()) == []
    # Stopping again changes nothing, and it stays listed until the next one.
    assert client.post(f"/api/experiments/{started['id']}/stop").json()["state"] == "stopped"
    assert [e["state"] for e in client.get("/api/experiments").json()] == ["stopped"]
    after = start(client, TINY)
    wait_for_end(client, after["id"])
    assert [e["id"] for e in client.get("/api/experiments").json()] == [after["id"]]


def test_stopping_keeps_the_seeds_that_were_finished(
    client: TestClient, results: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(desk_module, "web_workers", lambda: 1)
    # Seeds run one after the other, both arms of each: three runs are one seed
    # and a half.
    seeds = list(range(20))
    started = start(client, {**TINY, "seeds": seeds, "days": 5})
    path = f"/api/experiments/{started['id']}"
    deadline = time.monotonic() + 60
    while client.get(path).json()["experiment"]["runs_done"] < 3:
        assert time.monotonic() < deadline
        time.sleep(0.02)
    stopped = client.post(f"{path}/stop").json()
    assert stopped["state"] == "finished"
    kept = stopped["seeds"]
    assert 1 <= len(kept) < 20 and kept == seeds[: len(kept)]
    view = client.get(path).json()
    assert view["comparison"]["arms"][1]["seeds"] == kept
    assert f"stopped early: {len(kept)} of 20 seeds" in view["report"]
    assert [p.name for p in results.iterdir()] == [started["id"]]  # nothing left over


def test_shutdown_ends_a_running_experiment(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path / 'test.db'}",
        run_migrations=False,
        experiments_dir=str(tmp_path / "experiments"),
    )
    app = create_app(settings)
    with TestClient(app) as c:
        start(c, LONG)
        began = time.monotonic()
    assert time.monotonic() - began < 10


def test_a_failure_says_why(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # A preset that asks for a real model is refused by the runner, not run.
    make = desk_module.PRESETS["free_will"]

    def with_model() -> object:
        spec = make()
        spec.arms[1].overrides["cognition.provider"] = "openai"
        return spec

    monkeypatch.setitem(desk_module.PRESETS, "free_will", with_model)  # type: ignore[arg-type]
    view = wait_for_end(client, start(client, TINY)["id"])
    assert view["experiment"]["state"] == "failed"
    assert "real model" in view["experiment"]["error"]
    assert view["comparison"] is None


@pytest.mark.parametrize(
    ("change", "status", "says"),
    [
        ({"preset": "nope"}, 404, "no experiment called"),
        ({"arms": ["nope"]}, 404, "no arm called"),
        ({"preset": "great_reset", "arms": ["reset"], "days": 30}, 422, "never happens"),
        ({"seeds": []}, 422, "at least 1 item"),
        ({"seeds": [1, 1]}, 422, "same seed"),
        ({"seeds": [-1]}, 422, "greater than or equal to 0"),
        ({"population": 100_000}, 422, "less than or equal to 500"),
    ],
)
def test_what_cannot_run_is_refused(
    client: TestClient, results: Path, change: dict[str, object], status: int, says: str
) -> None:
    res = client.post("/api/experiments", json={**TINY, **change})
    assert res.status_code == status
    assert says in json.dumps(res.json())
    assert not results.exists()


def test_unknown_and_unreadable_experiments(client: TestClient, results: Path) -> None:
    assert client.get("/api/experiments/nope").status_code == 404
    assert client.post("/api/experiments/nope/stop").status_code == 404
    (results / "broken").mkdir(parents=True)
    (results / "broken" / "summary.json").write_text("{")
    outside = results.parent / "outside"
    outside.mkdir()
    (outside / "summary.json").write_text("{}")
    assert client.get("/api/experiments").json() == []
    assert client.get("/api/experiments/broken").status_code == 404
    assert client.get("/api/experiments/..%2Foutside").status_code == 404
    assert client.get("/api/experiments/%2E%2E").status_code == 404


def test_command_line_results_show_up(client: TestClient, results: Path) -> None:
    out = results / "mine"
    args = "--arms replay --seeds 1 --days 1 --citizens 6 --workers 1 --quiet --out"
    assert main(["experiment", "run", "free_will", *args.split(), str(out)]) == 0
    (listed,) = client.get("/api/experiments").json()
    assert (listed["id"], listed["state"], listed["runs_total"]) == ("mine", "finished", 2)
    assert client.get("/api/experiments/mine").json()["comparison"]["name"] == "free_will"
