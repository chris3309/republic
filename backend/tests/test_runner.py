"""Headless runs, controller pause/resume, metrics and long-run stability."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from conftest import make_sim
from republic.analytics.metrics import gini
from republic.simulation.runner import SimulationController, TownFailedError, run_headless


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


def test_a_slow_tick_does_not_freeze_the_event_loop() -> None:
    """A tick waiting on a slow model runs on a thread; the loop keeps going."""
    import time

    async def scenario() -> None:
        sim = make_sim(population=8)
        real_step = sim.step

        def slow_step():  # type: ignore[no-untyped-def]
            time.sleep(0.6)  # stands in for a model call
            return real_step()

        sim.step = slow_step  # type: ignore[method-assign]
        ctl = SimulationController(sim, speed=64.0, running=True)
        task = asyncio.create_task(ctl.run_forever())
        beats = 0
        started = time.monotonic()
        while time.monotonic() - started < 0.5:
            await asyncio.sleep(0.02)
            beats += 1
        assert beats > 10  # the loop answered all along (frozen, it would be 1)
        assert sim.clock.tick == 0  # the first tick is still running
        # A reader waits for the tick to finish, then sees it whole.
        async with ctl.lock:
            assert sim.clock.tick >= 1
        ctl.stop()
        await asyncio.wait_for(task, 3.0)

    asyncio.run(scenario())


def test_stopping_mid_tick_waits_for_the_tick() -> None:
    import time

    async def scenario() -> None:
        sim = make_sim(population=8)
        real_step = sim.step

        def slow_step():  # type: ignore[no-untyped-def]
            time.sleep(0.4)
            return real_step()

        sim.step = slow_step  # type: ignore[method-assign]
        ctl = SimulationController(sim, speed=64.0, running=True)
        task = asyncio.create_task(ctl.run_forever())
        await asyncio.sleep(0.1)
        ctl.stop()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        # Cancelling did not abandon the tick halfway: it finished and the
        # lock is free again.
        assert sim.clock.tick == 1
        assert not ctl.lock.locked()

    asyncio.run(scenario())


def test_export_detaches_sinks_before_continuation(tmp_path: Path) -> None:
    sim = make_sim()
    run_headless(sim, 3, tmp_path)
    sim.run(10)
    again = run_headless(sim, 12, tmp_path)
    baseline = make_sim()
    baseline.run(25)
    assert again.digest == baseline.digest


def test_daily_planning_on_non_divisor_ticks() -> None:
    sim = make_sim(population=8, tick_minutes=7)
    dawns = []
    for _ in range(415):
        result = sim.step()
        for event in result.events:
            if event.type == "day_started":
                dawns.append(result.tick)
    assert dawns == [0, 206, 412]


def test_the_controller_slows_the_town_down_for_the_model_and_says_so() -> None:
    async def scenario() -> None:
        sim = make_sim(population=8)
        behind = True
        sim.minds.holds_back = lambda tick, elapsed: behind  # type: ignore[method-assign]
        ctl = SimulationController(sim, speed=64.0, running=True)
        told: list[bool] = []
        ctl.on_held_back = lambda: told.append(ctl.held_back)
        task = asyncio.create_task(ctl.run_forever())
        await asyncio.sleep(0.4)
        assert sim.clock.tick == 1 and ctl.held_back
        ctl.pause()  # takes effect while the town is held back
        await asyncio.sleep(0.2)
        assert sim.clock.tick == 1
        behind = False
        ctl.resume()
        await asyncio.sleep(0.4)
        assert sim.clock.tick > 3
        assert told == [True, False]
        ctl.stop()
        await asyncio.wait_for(task, 3.0)

    asyncio.run(scenario())


def test_a_failed_tick_stops_the_town_and_says_why() -> None:
    async def scenario() -> None:
        sim = make_sim(population=8)

        def broken():  # type: ignore[no-untyped-def]
            raise KeyError("word")

        sim.step = broken  # type: ignore[method-assign]
        ctl = SimulationController(sim, speed=64.0, running=True)
        told: list[str | None] = []
        ctl.on_failure = lambda: told.append(ctl.failure)
        task = asyncio.create_task(ctl.run_forever())
        await asyncio.sleep(0.2)
        assert not task.done() and not ctl.running
        assert told == ["KeyError: 'word'"]
        with pytest.raises(TownFailedError):
            ctl.resume()
        with pytest.raises(TownFailedError):
            await ctl.step()
        ctl.stop()
        await asyncio.wait_for(task, 1.0)

    asyncio.run(scenario())
