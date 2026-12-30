"""Mid-run changes an experiment arm can make (see `spec.py` for the kinds).

Interventions run between ticks, at the start of their day (06:00, before the
day's planning), so the engine never sees a half-applied change. Money moves
through the ledger with a named reason; every intervention is recorded as an
`intervention` event so it shows in the event feed and the run's digest.

Founding citizens are named by index (`citizen: 0` is the first citizen the
town generated): the same index is the same person in every arm of a seed.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from pydantic import BaseModel

from republic.agents.citizen import Citizen, Personality
from republic.demographics.newcomers import arrive
from republic.events.models import EventType
from republic.experiments.spec import (
    BringIllness,
    Evictions,
    Intervention,
    Newcomer,
    NudgeTrait,
    PlantBelief,
    PlantedFact,
    PlantedOpinion,
    Redistribute,
    RentCap,
    ReputationImmune,
    SetConfig,
    SetDeposit,
    SetMinds,
    SplitLanguages,
)
from republic.housing.rules import set_evictions, set_rent_cap
from republic.illness.spread import can_catch, fall_ill
from republic.minds.assignment import set_mind
from republic.rumours import planting

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

REDISTRIBUTION = "redistribution"
PLANTED_IN = "a belief planted in"
NOT_PLANTED = "a belief could not be planted"
ILL = "an illness broke out"
NOT_ILL = "no illness broke out"
CAME = "came to live in town"
# Paths that cannot change once a run has its provider.
FROZEN_PATHS = ("cognition.provider", "cognition.model", "population", "seed", "tick_minutes")


class InterventionError(ValueError):
    pass


def founder_id(sim: Simulation, founders: list[str], index: int) -> str:
    if index >= len(founders):
        raise InterventionError(f"there is no founding citizen {index} (town of {len(founders)})")
    return founders[index]


def apply(sim: Simulation, iv: Intervention, founders: list[str]) -> str:
    """Apply one intervention now and return what it did, in words."""
    if isinstance(iv, SetConfig):
        text = _set_config(sim, iv)
    elif isinstance(iv, SetDeposit):
        text = _set_deposit(sim, iv)
    elif isinstance(iv, Redistribute):
        text = redistribute(sim, iv.share)
    elif isinstance(iv, NudgeTrait):
        text = _nudge(sim, iv, founders)
    elif isinstance(iv, SplitLanguages):
        text = split_languages(sim, iv.count)
    elif isinstance(iv, ReputationImmune):
        text = _immune(sim, iv, founders)
    elif isinstance(iv, RentCap):
        set_rent_cap(sim, iv.per_day)
        text = "rent cap lifted" if iv.per_day is None else f"rents capped at {iv.per_day} a day"
    elif isinstance(iv, Evictions):
        set_evictions(sim, iv.allowed)
        text = "evictions allowed" if iv.allowed else "evictions forbidden"
    elif isinstance(iv, SetMinds):
        text = _set_minds(sim, iv, founders)
    elif isinstance(iv, PlantBelief):
        text = _plant(sim, iv, founders)
    elif isinstance(iv, BringIllness):
        text = _bring_illness(sim, iv, founders)
    elif isinstance(iv, Newcomer):
        text = _newcomers(sim, iv)
    else:  # pragma: no cover - the union is exhaustive
        raise InterventionError(f"unknown intervention {iv!r}")
    sim.emit(
        EventType.INTERVENTION,
        f"Experiment: {text}.",
        data={"kind": iv.kind, "day": iv.day, "note": iv.note[:200]},
        importance=0.9,
    )
    return text


def _set_config(sim: Simulation, iv: SetConfig) -> str:
    if iv.path in FROZEN_PATHS:
        raise InterventionError(f"{iv.path} cannot change during a run")
    parts = iv.path.split(".")
    parent: BaseModel = sim.cfg
    for part in parts[:-1]:
        child = getattr(parent, part, None)
        if not isinstance(child, BaseModel):
            raise InterventionError(f"unknown config path {iv.path!r}")
        parent = child
    name = parts[-1]
    if name not in type(parent).model_fields:
        raise InterventionError(f"unknown config path {iv.path!r}")
    current = getattr(parent, name)
    value = iv.value
    if iv.factor is not None:
        if isinstance(current, bool) or not isinstance(current, int | float):
            raise InterventionError(f"{iv.path} is not a number, so it cannot be multiplied")
        value = round(current * iv.factor) if isinstance(current, int) else current * iv.factor
    # Validate against the field's own constraints (ranges, types) by building
    # a fresh copy, then set the value on the live config object, which the
    # engine and its services hold references to.
    checked = type(parent).model_validate({**parent.model_dump(), name: value})
    setattr(parent, name, getattr(checked, name))
    return f"{iv.path} changed from {current} to {getattr(parent, name)}"


def _set_deposit(sim: Simulation, iv: SetDeposit) -> str:
    dep = sim.deposit(iv.resource)
    pop = sim.cfg.population
    if iv.capacity_per_capita is not None:
        dep.capacity = float(iv.capacity_per_capita * pop)
    if iv.regrowth_per_capita_per_day is not None:
        dep.regrowth_per_day = iv.regrowth_per_capita_per_day * pop
    dep.amount = dep.capacity if iv.fill else min(dep.amount, dep.capacity)
    label = iv.resource.replace("_", " ")
    return (
        f"{label} now holds up to {dep.capacity:.0f} and regrows {dep.regrowth_per_day:.0f} a day"
    )


def redistribute(sim: Simulation, share: float) -> str:
    """Move each living citizen's balance `share` of the way to the average.

    Targets are whole credits that add up to the same total. Citizens above
    their target pay those below it, in the town's order of citizens.
    """
    alive = sim.alive
    if not alive or share <= 0:
        return "no money moved"
    total = sum(c.balance for c in alive)
    avg = total / len(alive)
    raw = [c.balance + share * (avg - c.balance) for c in alive]
    targets = [math.floor(x) for x in raw]
    # Hand the rounding remainder to the largest fractional parts (stable order).
    left = total - sum(targets)
    by_fraction = sorted(range(len(raw)), key=lambda i: (-(raw[i] - targets[i]), i))
    for i in by_fraction[:left]:
        targets[i] += 1
    givers = [(c, c.balance - t) for c, t in zip(alive, targets, strict=True) if c.balance > t]
    takers = [(c, t - c.balance) for c, t in zip(alive, targets, strict=True) if c.balance < t]
    moved = 0
    gi = 0
    spare = givers[0][1] if givers else 0
    for taker, need in takers:
        while need > 0 and gi < len(givers):
            amount = min(spare, need)
            sim.ledger.transfer(givers[gi][0].id, taker.id, amount, REDISTRIBUTION)
            moved += amount
            need -= amount
            spare -= amount
            if spare == 0:
                gi += 1
                spare = givers[gi][1] if gi < len(givers) else 0
    return f"{moved} credits redistributed among {len(alive)} citizens ({share:.0%} of the way)"


def _nudge(sim: Simulation, iv: NudgeTrait, founders: list[str]) -> str:
    if iv.trait not in Personality.model_fields:
        raise InterventionError(f"unknown trait {iv.trait!r}")
    c = sim.citizens[founder_id(sim, founders, iv.citizen)]
    old = getattr(c.personality, iv.trait)
    new = min(1.0, max(0.0, old + iv.delta))
    setattr(c.personality, iv.trait, new)
    return f"{c.name}'s {iv.trait} changed from {old:.4f} to {new:.4f}"


def split_languages(sim: Simulation, count: int) -> str:
    """Deal households (by current home, in the town's order) into languages."""
    language_of: dict[str, int] = {}
    for c in sim.state.citizens:
        if not c.alive:
            continue
        if c.home_id not in language_of:
            language_of[c.home_id] = len(language_of) % count
        c.language = language_of[c.home_id]
    used = min(count, len(language_of))
    return f"the town now speaks {used} language{'s' if used != 1 else ''}"


def _immune(sim: Simulation, iv: ReputationImmune, founders: list[str]) -> str:
    names = []
    ids = (
        [c.id for c in sim.alive]
        if iv.everyone
        else [founder_id(sim, founders, i) for i in iv.citizens]
    )
    for cid in ids:
        if cid not in sim.cfg.agreements.reputation_immune:
            sim.cfg.agreements.reputation_immune.append(cid)
        names.append(sim.citizens[cid].name)
    if iv.everyone:
        return f"all {len(names)} citizens wear the Ring of Gyges"
    return f"{', '.join(names)} wear{'s' if len(names) == 1 else ''} the Ring of Gyges"


def _plant(sim: Simulation, iv: PlantBelief, founders: list[str]) -> str:
    def founder(index: int) -> Citizen:
        return sim.citizens[founder_id(sim, founders, index)]

    who, belief = founder(iv.citizen), iv.belief
    try:
        if isinstance(belief, PlantedFact):
            plant = planting.plant_fact(
                sim, who, belief.topic, belief.at, belief.value, belief.factor, iv.confidence
            )
        elif isinstance(belief, PlantedOpinion):
            about = founder(belief.of)
            plant = planting.plant_opinion(sim, who, about, belief.of, belief.affinity)
        else:
            plant = planting.plant_accusation(
                sim,
                who,
                founder(belief.thief),
                belief.thief,
                founder(belief.victim) if belief.victim is not None else None,
                [founder(i) for i in belief.others_there],
                belief.portions,
                iv.confidence,
            )
    except planting.NotNowError as exc:
        return f"{NOT_PLANTED}: {exc}"
    except planting.PlantingError as exc:
        raise InterventionError(str(exc)) from exc
    return f"{PLANTED_IN} {who.name}: {plant.text}"


def _bring_illness(sim: Simulation, iv: BringIllness, founders: list[str]) -> str:
    chosen = [sim.citizens[founder_id(sim, founders, i)] for i in iv.citizens]
    struck = []
    for c in chosen:
        if can_catch(sim, c):
            fall_ill(sim, c, None)
            struck.append(c.name)
    if not struck:
        return f"{NOT_ILL}: nobody named could catch it"
    return f"{ILL}: {', '.join(struck)} fell ill first"


def _newcomers(sim: Simulation, iv: Newcomer) -> str:
    try:
        people = [arrive(sim, iv.money, iv.food, iv.age, iv.mind) for _ in range(iv.count)]
    except ValueError as exc:
        raise InterventionError(str(exc)) from exc
    each = " each" if len(people) > 1 else ""
    return f"{', '.join(c.name for c in people)} {CAME} with {iv.money} credits{each}"


def _set_minds(sim: Simulation, iv: SetMinds, founders: list[str]) -> str:
    people = (
        list(sim.alive)
        if iv.everyone
        else [sim.citizens[founder_id(sim, founders, i)] for i in iv.citizens]
    )
    for c in people:
        set_mind(sim, c, iv.mind)
    how = "a model" if iv.mind == "model" else "the rules"
    if iv.everyone:
        return f"all {len(people)} citizens now decide by {how}"
    names = ", ".join(c.name for c in people)
    return f"{names} now decide{'s' if len(people) == 1 else ''} by {how}"
