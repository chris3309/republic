"""Following a planted belief through town.

Nothing in here changes what anybody does. To see what a planted belief does to
a decision, the decision is worked out a second time as if the citizen had never
heard it (`without`), from the same state and without drawing a random number,
and the two are compared. In a town where nothing was planted, which is every
town outside an experiment, each function returns at once.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from typing import TYPE_CHECKING

from republic.agents.actions import Scored
from republic.agents.citizen import Citizen, IntentionKind
from republic.agents.observation import Traits
from republic.memory.models import Belief, BeliefValue
from republic.rumours.models import PlantedBelief, PlantKind, Reached, Shift

if TYPE_CHECKING:
    from republic.cognition.provider import CitizenContext
    from republic.cognition.speech import SpeechRequest
    from republic.simulation.engine import Simulation

Factors = Mapping[str, float]
# Below this, someone keeps their opinion of another to themselves
# (agents/conversation.py). Repeated here to avoid an import cycle.
WORTH_SAYING = 0.35
# Where a citizen keeps the factors of a daily decision: the record and its field.
ON_RECORD = {
    "child": ("family_plan", "factors"),
    "home": ("housing_plan", "move_factors"),
    "venture": ("venture_decision", "factors"),
    "council_view": ("civic", "factors"),
}


def _clamp(x: float, low: float, high: float) -> float:
    return max(low, min(high, x))


# -- who carries it --------------------------------------------------------------


def by_id(sim: Simulation, plant_id: str) -> PlantedBelief:
    return next(p for p in sim.state.planted if p.id == plant_id)


def holds(c: Citizen, plant: PlantedBelief) -> bool:
    """Whether they still believe it. Finding out for themselves, or hearing
    something newer from elsewhere, replaces it."""
    if plant.key is None:
        reached = plant.reached.get(c.id)
        return reached is not None and bool(reached.shifts)
    fact = c.beliefs.get(plant.key)
    return fact is not None and fact.planted == plant.id


def weighing_on(sim: Simulation, c: Citizen) -> list[PlantedBelief]:
    """The planted beliefs that may change what this citizen decides: those they
    hold, and those that changed how they see someone."""
    if not sim.state.planted:
        return []
    there = [p for p in sim.state.planted if c.id in p.reached]
    return [p for p in there if p.reached[c.id].shifts or holds(c, p)]


# -- how it spreads ----------------------------------------------------------------


def _entry(sim: Simulation, plant: PlantedBelief, c: Citizen, told_by: str | None) -> Reached:
    # setdefault returns the entry that is there already, or adds this one.
    return plant.reached.setdefault(c.id, Reached(tick=sim.clock.tick, told_by=told_by))


def took_on(
    sim: Simulation, plant: PlantedBelief, c: Citizen, told_by: str | None, before: Belief | None
) -> None:
    """They hold it now. `before` is what they believed until then."""
    assert plant.key is not None
    entry, fact = _entry(sim, plant, c, told_by), c.beliefs[plant.key]
    if before is None or before.planted != plant.id:
        entry.before = before
    if not entry.believed:
        entry.believed = True
        entry.hops = fact.hops
    entry.value = fact.value


def told(
    sim: Simulation,
    plant_id: str,
    speaker: Citizen,
    listener: Citizen,
    said: BeliefValue,
    believed: BeliefValue,
    before: Belief | None,
) -> None:
    """The speaker, who believes `believed`, told the listener `said`."""
    plant = by_id(sim, plant_id)
    _count_telling(sim, plant, speaker, listener)
    plant.changed += said != believed  # True counts as 1
    assert plant.key is not None
    after = listener.beliefs.get(plant.key)
    if after is not before and after is not None and after.planted == plant.id:
        took_on(sim, plant, listener, speaker.id, before)


def _count_telling(
    sim: Simulation, plant: PlantedBelief, speaker: Citizen, listener: Citizen
) -> None:
    plant.tellings += 1
    plant.last_told_tick = sim.clock.tick
    _entry(sim, plant, listener, speaker.id).heard += 1
    if speaker.id in plant.reached:
        plant.reached[speaker.id].told += 1


def shifted(
    sim: Simulation,
    plant: PlantedBelief,
    c: Citizen,
    who: str,
    affinity: float = 0.0,
    trust: float = 0.0,
    familiarity: float = 0.0,
) -> None:
    """They see `who` differently because of it, by this much more."""
    seen = _entry(sim, plant, c, None).shifts.setdefault(who, Shift())
    seen.affinity += affinity
    seen.trust += trust
    seen.familiarity += familiarity


def opinion_behind(sim: Simulation, speaker: Citizen, about_id: str) -> PlantedBelief | None:
    """The planted opinion that makes them speak of someone the way they do, if
    they would not say it without."""
    if not sim.state.planted:
        return None
    now = speaker.relationships[about_id].affinity
    for plant in sim.state.planted:
        entry = plant.reached.get(speaker.id)
        if plant.kind != PlantKind.OPINION or plant.about != about_id or entry is None:
            continue
        shift = entry.shifts.get(about_id)
        if shift is None or now * float(plant.value) <= 0:
            continue
        otherwise = now - shift.affinity
        if abs(otherwise) < WORTH_SAYING or otherwise * now < 0:
            return plant
    return None


def opinion_told(
    sim: Simulation, plant: PlantedBelief, speaker: Citizen, listener: Citizen, shift: float
) -> None:
    _count_telling(sim, plant, speaker, listener)
    entry = plant.reached[listener.id]
    if not entry.believed:
        entry.believed = True
        entry.hops = plant.reached[speaker.id].hops + 1
    assert plant.about is not None
    shifted(sim, plant, listener, plant.about, affinity=shift)
    entry.value = round(entry.shifts[plant.about].affinity, 4)


def fined(sim: Simulation, key: str, who: str) -> None:
    """The council punished someone for a theft that never happened."""
    for plant in sim.state.planted:
        if plant.key == key:
            plant.fined_id = who


# -- what it does to decisions --------------------------------------------------------


@contextmanager
def without(c: Citizen, plant: PlantedBelief) -> Iterator[None]:
    """Inside this block the citizen has never heard of it.

    Python note: `@contextmanager` turns a generator into something for `with`:
    the code up to `yield` runs on entering the block, the rest on leaving it.
    Whatever is changed inside is changed on copies and thrown away.
    """
    beliefs, relationships = c.beliefs, c.relationships
    entry = plant.reached[c.id]
    # Some questions to a model mind are worded from the factors on record.
    records = {name: getattr(c, name) for name, _ in ON_RECORD.values()}
    for kind, factors in entry.otherwise.items():
        name, field = ON_RECORD.get(kind, ("", ""))
        if records.get(name) is not None:
            setattr(c, name, records[name].model_copy(update={field: factors}))
    c.beliefs, c.relationships = dict(beliefs), dict(relationships)
    if plant.key is not None and holds(c, plant):
        if entry.before is None:
            del c.beliefs[plant.key]
        else:
            c.beliefs[plant.key] = entry.before  # keeps its place in the order
    for who, shift in entry.shifts.items():
        rel = relationships.get(who)
        if rel is not None:
            c.relationships[who] = rel.model_copy(
                update={
                    "affinity": _clamp(rel.affinity - shift.affinity, -1.0, 1.0),
                    "trust": _clamp(rel.trust - shift.trust, 0.0, 1.0),
                    "familiarity": _clamp(rel.familiarity - shift.familiarity, 0.0, 1.0),
                }
            )
    try:
        yield
    finally:
        c.beliefs, c.relationships = beliefs, relationships
        for name, record in records.items():
            setattr(c, name, record)


def _same(a: Factors, b: Factors) -> bool:
    return a.keys() == b.keys() and all(math.isclose(a[k], b[k], abs_tol=1e-6) for k in a)


def _count(tally: dict[str, int], kind: str) -> None:
    tally[kind] = tally.get(kind, 0) + 1


def weighed(
    sim: Simulation,
    c: Citizen,
    kind: str,
    factors: Factors | None,
    again: Callable[[], Factors | None],
) -> None:
    """A daily decision was made on these factors; `again` works them out anew."""
    for plant in weighing_on(sim, c):
        with without(c, plant):
            otherwise = again()
        entry = plant.reached[c.id]
        entry.otherwise.pop(kind, None)
        if not _same(factors or {}, otherwise or {}):
            _count(plant.entered, kind)
            entry.otherwise[kind] = {k: round(v, 4) for k, v in (otherwise or {}).items()}


def chose(
    sim: Simulation,
    c: Citizen,
    personality: Traits,
    scored: list[Scored],
    pick: Scored,
    roll: float | None,
) -> None:
    """They picked what to do next. `roll` is the draw the pick came from; None
    if it did not come from the scores alone."""
    plants = weighing_on(sim, c)
    if not plants:
        return
    # Theft is put to a model mind apart from its other options (minds/crime.py),
    # so then it is not among those scored here.
    apart = c.mind == "model" and all(s.kind != IntentionKind.STEAL for s in scored)
    now = _options(sim, c, apart)
    for plant in plants:
        with without(c, plant):
            then = _options(sim, c, apart)
        if _recorded(now) == _recorded(then):
            continue
        _count(plant.entered, pick.kind.value)
        if roll is not None and now and then:
            same_roll = [_option(_choose(personality, found, roll)) for found in (now, then)]
            if same_roll[0] != same_roll[1]:
                _count(plant.tipped, pick.kind.value)


def _options(sim: Simulation, c: Citizen, theft_apart: bool) -> list[Scored]:
    # Imported here because these modules lead back to this one.
    from republic.agents.observe_choices import decision_observation
    from republic.agents.utility import score_candidates

    found = score_candidates(decision_observation(sim, c))
    return [s for s in found if not (theft_apart and s.kind == IntentionKind.STEAL)]


def _choose(personality: Traits, scored: list[Scored], roll: float) -> Scored:
    from republic.agents.utility import choose

    return choose(personality, scored, roll)[0]


def _recorded(scored: list[Scored]) -> dict[str, dict[str, float]]:
    """What the record of a decision keeps: the options that came out on top. A
    change to one that never stood a chance is no part in the decision."""
    from republic.agents.utility import OPTIONS_RECORDED

    best = scored[:OPTIONS_RECORDED]
    return {_option(s): {k: round(v, 4) for k, v in s.factors.items()} for s in best}


def _option(s: Scored) -> str:
    return f"{s.kind.value}:{s.target or ''}"


def asked(sim: Simulation, c: Citizen, kind: str, wording: Callable[[], list[str]]) -> None:
    """A question went to their model mind. `wording` writes it out."""
    for plant in weighing_on(sim, c):
        now = wording()
        with without(c, plant):
            then = wording()
        if now != then:
            _count(plant.shown, kind)


def in_context(sim: Simulation, c: Citizen, kind: str, context: CitizenContext) -> None:
    """A model was given this description of them and of what they know."""
    for plant in weighing_on(sim, c):
        if _mentions(plant, c, context):
            _count(plant.shown, kind)


def spoke(sim: Simulation, c: Citizen, request: SpeechRequest) -> None:
    """A model was asked for their next line."""
    for plant in weighing_on(sim, c):
        shifts = plant.reached[c.id].shifts
        names = [sim.name_of(who) for who in shifts]
        offered = any(m.ref is not None and m.ref in (plant.key, *shifts) for m in request.moves)
        present = any(p.name in names for p in request.participants)
        # A model mind gets a few lines about itself in place of the context.
        context = not request.about and _mentions(plant, c, request.context)
        if offered or present or context:
            _count(plant.shown, "speech")


def _mentions(plant: PlantedBelief, c: Citizen, context: CitizenContext) -> bool:
    line = f"{plant.key} = "
    if holds(c, plant) and any(b.startswith(line) for b in context.beliefs):
        return True
    return any(p.id in plant.reached[c.id].shifts for p in context.known_people)
