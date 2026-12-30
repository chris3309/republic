"""What became of a planted belief, in numbers for the experiment report."""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import BaseModel

from republic.rumours.models import PlantedBelief, PlantKind
from republic.rumours.tracking import holds

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


class PlantOutcome(BaseModel):
    kind: PlantKind
    label: str
    numbers: dict[str, float]
    # Decisions by kind (see `PlantedBelief`).
    entered: dict[str, int] = {}
    tipped: dict[str, int] = {}
    shown: dict[str, int] = {}


def outcome(sim: Simulation, plant: PlantedBelief) -> PlantOutcome:
    others = {cid: r for cid, r in plant.reached.items() if cid != plant.planted_in}
    believed = {cid: r for cid, r in others.items() if r.believed}
    hops = [r.hops for r in believed.values()]
    until = plant.last_told_tick if plant.last_told_tick is not None else plant.tick
    numbers = {
        "heard": len(others),
        "believed": len(believed),
        "still_believed": sum(holds(sim.citizens[cid], plant) for cid in believed),
        "furthest": max(hops, default=0),
        "average_hops": sum(hops) / len(hops) if hops else 0.0,
        "tellings": plant.tellings,
        "changed": plant.changed,
        "days_told": (until - plant.tick) / sim.clock.ticks_per_day,
        "entered": sum(plant.entered.values()),
        "tipped": sum(plant.tipped.values()),
        "shown": sum(plant.shown.values()),
    }
    if plant.kind == PlantKind.FACT:
        # What the people it reached made of it, next to what was planted.
        versions = [float(r.value) for r in believed.values() if r.value is not None]
        numbers |= {
            "planted_value": float(plant.value),
            "lowest_value": min(versions, default=float(plant.value)),
            "highest_value": max(versions, default=float(plant.value)),
        }
    else:
        assert plant.about is not None
        shifts = [r.shifts[plant.about] for r in believed.values() if plant.about in r.shifts]
        n = max(1, len(shifts))
        numbers["liking_shift"] = sum(s.affinity for s in shifts) / n
        numbers["trust_shift"] = sum(s.trust for s in shifts) / n
    if plant.kind == PlantKind.ACCUSATION:
        numbers["named_another"] = sum(r.value != plant.value for r in believed.values())
        numbers["fined"] = plant.fined_id is not None
    return PlantOutcome(
        kind=plant.kind,
        label=plant.label,
        numbers={k: round(float(v), 4) for k, v in numbers.items()},
        entered=dict(sorted(plant.entered.items())),
        tipped=dict(sorted(plant.tipped.items())),
        shown=dict(sorted(plant.shown.items())),
    )
