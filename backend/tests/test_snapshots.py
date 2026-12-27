"""Snapshots restore exactly and continue the same history."""

from __future__ import annotations

from conftest import make_sim
from republic.simulation.engine import Simulation


def test_snapshot_round_trip_is_lossless() -> None:
    sim = make_sim()
    sim.run(150)
    text = sim.snapshot_json()
    restored = Simulation.from_snapshot_json(text)
    assert restored.snapshot_json() == text


def test_restored_run_matches_uninterrupted_run() -> None:
    a = make_sim(seed=9)
    a.run(200)
    snap = a.snapshot_json()
    a.run(150)

    b = Simulation.from_snapshot_json(snap)
    b.run(150)
    assert b.digest == a.digest
    assert b.snapshot_json() == a.snapshot_json()


def test_snapshot_keeps_clock_and_rng() -> None:
    sim = make_sim()
    sim.run(37)
    restored = Simulation.from_snapshot_json(sim.snapshot_json())
    assert restored.clock.tick == 37
    assert restored.rng.decisions.random() == sim.rng.decisions.random()
