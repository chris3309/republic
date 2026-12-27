"""Headless runs, controller pause/resume, metrics and long-run stability."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from conftest import make_sim
from republic.analytics.metrics import gini
from republic.simulation.runner import SimulationController, run_headless


def test_gini() -> None:
    assert gini([5, 5, 5, 5]) == 0.0
    assert gini([]) == 0.0
    assert gini([0, 0, 0, 100]) == pytest.approx(0.75)


def test_headless_run_writes_streams(tmp_path: Path) -> None:
    sim = make_sim(population=12)
    report = run_headless(sim, 96, tmp_path)
    assert report.invariant_violations == []
    lines = (tmp_path / "events.jsonl").read_text().splitlines()
    assert len(lines) == report.event_count
    tx_lines = (tmp_path / "transactions.jsonl").read_text().splitlines()
    assert len(tx_lines) == report.transaction_count
    assert (tmp_path / "snapshot.json").exists()


def test_controller_pause_resume_and_step() -> None:
    async def scenario() -> None:
        sim = make_sim(population=10)
        ctl = SimulationController(sim, speed=64.0, running=False)
        task = asyncio.create_task(ctl.run_forever())
        await asyncio.sleep(0.05)
        assert sim.clock.tick == 0  # paused: nothing happens
        await ctl.step()
        assert sim.clock.tick == 1  # single step while paused
        ctl.resume()
        await asyncio.sleep(0.2)
        ticked = sim.clock.tick
        assert ticked > 2
        ctl.pause()
        await asyncio.sleep(0.05)
        frozen = sim.clock.tick
        await asyncio.sleep(0.1)
        assert sim.clock.tick == frozen
        ctl.stop()
        await asyncio.wait_for(task, 1.0)

    asyncio.run(scenario())


@pytest.mark.slow
def test_long_run_is_stable() -> None:
    sim = make_sim(population=40, seed=13)
    report = run_headless(sim, 96 * 14, check_every=48)
    assert report.invariant_violations == []
    assert report.final_metrics["population"] > 0
    assert report.event_count > 1000
