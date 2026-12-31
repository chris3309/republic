"""Ordinary runs do exactly what they did before an optional feature was added.

Features that only experiments or model minds switch on (languages, for one)
must not change a run that leaves them off. The fingerprints below were
recorded from `main` at 39b804e, before the experiment runner was added. They
cover what happened, when, where and to whom, and every movement of money and
goods. Exact decimals in event data are left out, since those may differ in
their last digit between machines.

If you change a rule of the world on purpose, these runs change too: record
new fingerprints and say so in the pull request.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from republic.economy.ledger import Transaction
from republic.events.models import Event
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation


def fingerprint(population: int, seed: int, days: int, cognition: bool, theft: bool = False) -> str:
    config = SimulationConfig(population=population, seed=seed)
    config.cognition.enabled = cognition
    config.crime.enabled = theft
    digest = hashlib.sha256()

    def add_event(e: Event) -> None:
        digest.update(json.dumps([e.tick, e.type.value, e.actor_ids, e.location_id]).encode())

    def add_transaction(t: Transaction) -> None:
        digest.update(
            json.dumps([t.tick, t.resource, t.from_id, t.to_id, t.amount, t.reason]).encode()
        )

    sim = Simulation.create(config, event_sink=add_event, transaction_sink=add_transaction)
    sim.run(days * sim.clock.ticks_per_day)
    return digest.hexdigest()[:16]


@pytest.mark.parametrize(
    ("population", "seed", "cognition", "expected"),
    [
        (20, 42, True, "b3e21e852aac147e"),  # mock provider
        (15, 3, False, "20ba4cd72433352d"),  # cognition off
    ],
)
def test_ordinary_runs_match_main(
    population: int, seed: int, cognition: bool, expected: str
) -> None:
    assert fingerprint(population, seed, days=5, cognition=cognition) == expected


def test_towns_with_theft_match_main_unless_they_allow_jail_or_executions() -> None:
    # Recorded from `main` at 622071f, before there were jails.
    assert fingerprint(20, 42, days=5, cognition=True, theft=True) == "3d09378a96a3b3a6"
