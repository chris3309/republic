from __future__ import annotations

import pytest

from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation


def make_sim(population: int = 20, seed: int = 42, **overrides: object) -> Simulation:
    config = SimulationConfig(population=population, seed=seed)
    for key, value in overrides.items():
        setattr(config, key, value)
    return Simulation.create(config)


@pytest.fixture
def sim() -> Simulation:
    return make_sim()
