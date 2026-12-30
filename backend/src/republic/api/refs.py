"""Small references to people, shared by the views."""

from __future__ import annotations

from republic.api.schemas import PersonRef
from republic.simulation.engine import Simulation


def person_ref(sim: Simulation, citizen_id: str) -> PersonRef:
    other = sim.citizens[citizen_id]
    return PersonRef(id=other.id, name=other.name, age=other.age, alive=other.alive)
