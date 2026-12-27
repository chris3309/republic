"""Seeded initialisation and reproducible execution."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap

from conftest import make_sim


def test_initialisation_is_deterministic() -> None:
    a = make_sim(seed=11)
    b = make_sim(seed=11)
    assert a.snapshot_json() == b.snapshot_json()


def test_different_seeds_give_different_towns() -> None:
    a = make_sim(seed=1)
    b = make_sim(seed=2)
    assert [c.name for c in a.state.citizens] != [c.name for c in b.state.citizens]


def test_citizens_have_unique_names_and_ids() -> None:
    sim = make_sim(population=100)
    names = [c.name for c in sim.state.citizens]
    ids = [c.id for c in sim.state.citizens]
    assert len(set(names)) == len(names) == 100
    assert len(set(ids)) == 100


def test_same_seed_same_run() -> None:
    a = make_sim(seed=5)
    b = make_sim(seed=5)
    a.run(300)
    b.run(300)
    assert a.digest == b.digest
    assert a.snapshot_json() == b.snapshot_json()


def test_runs_diverge_with_different_seeds() -> None:
    a = make_sim(seed=5)
    b = make_sim(seed=6)
    a.run(100)
    b.run(100)
    assert a.digest != b.digest


SCRIPT = textwrap.dedent(
    """
    from republic.simulation.config import SimulationConfig
    from republic.simulation.engine import Simulation
    sim = Simulation.create(SimulationConfig(population=15, seed=3))
    sim.run(200)
    print(sim.digest)
    """
)


def test_digest_independent_of_hash_seed() -> None:
    """String hashing is randomised per process; results must not depend on it."""
    digests = set()
    for hash_seed in ("0", "12345"):
        env = {**os.environ, "PYTHONHASHSEED": hash_seed}
        out = subprocess.run(
            [sys.executable, "-c", SCRIPT], env=env, capture_output=True, text=True, check=True
        )
        digests.add(out.stdout.strip())
    assert len(digests) == 1
