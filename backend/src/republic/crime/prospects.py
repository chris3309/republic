"""What a citizen could steal, as far as they can tell.

Like every other choice, stealing is weighed on what the citizen believes: a
shop they think has food, people they can see right now, and the homes of
people they know and think are out. They cannot see how much money somebody
carries, whether a door is locked until they stand before it, or what the law
really says: only what they have heard about it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Activity, Citizen, LifeStage
from republic.agents.knowledge import MEALS_PER_DAY, food_price_at, known_groceries
from republic.agents.observation import Beat, CrimeObservation, Mark
from republic.crime import guards, lawbook
from republic.crime.record import believed_law, on_duty, punishments_heard_of
from republic.crime.stealing import within_reach
from republic.economy.ledger import CURRENCY, FOOD
from republic.housing.registry import is_house

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

MOST_PEOPLE = 2  # people at hand, and homes, they consider: the ones they like least
KNOWN_WELL = 0.15  # familiarity from which people know where someone lives
# How likely people expect to be noticed where they cannot look yet.
SHOP_WATCHED, HOME_WATCHED = 0.6, 0.3
# How likely people think a thief is to be punished: with a law but no news of
# anyone being punished, more with every case they heard of, and with guards about.
CAUGHT, CAUGHT_PER_CASE, CAUGHT_WITH_GUARDS, MOST_CAUGHT = 0.15, 0.12, 0.15, 0.8


def crime_observation(sim: Simulation, c: Citizen, food_price: int) -> CrimeObservation | None:
    if not sim.cfg.crime.enabled or not c.is_adult:
        return None
    beat = None
    if on_duty(sim, c):
        beat = Beat(guards.beat(sim, c), 60 - sim.clock.minute_of_day % 60)
    fine = believed_law(c, lawbook.FINE_LAW)
    days, death = believed_law(c, lawbook.JAIL_LAW), believed_law(c, lawbook.DEATH_LAW)
    counted = lawbook.convictions_that_count(sim, c, believed_law(c, lawbook.RECORD_LAW) > 0)
    caught = 0.0
    if fine > 0 or days > 0 or death > 0:
        caught = CAUGHT + CAUGHT_PER_CASE * punishments_heard_of(c)
        caught += CAUGHT_WITH_GUARDS if believed_law(c, lawbook.GUARD_LAW) > 0 else 0.0
    return CrimeObservation(
        marks=(*_shops(sim, c), *_people(sim, c, food_price), *_homes(sim, c, food_price)),
        fine=fine,
        caught=min(MOST_CAUGHT, caught),
        spared_from_hunger=believed_law(c, lawbook.MERCY_LAW) or None,
        baseline=sim.cfg.crime.baseline,
        beat=beat,
        jail_days=days,
        death_after=max(1, death - counted) if death > 0 else 0,
    )


def _watched_here(sim: Simulation, c: Citizen) -> tuple[float, bool]:
    """How likely it is that somebody around looks up, and whether a guard is one of them."""
    unseen = 1.0
    guarded = False
    for o in sim.nearby(c):
        if o.activity == Activity.SLEEPING or o.life_stage in (LifeStage.INFANT, LifeStage.CHILD):
            continue
        here = o.location_id is not None and o.location_id == c.location_id
        guard = on_duty(sim, o)
        guarded = guarded or guard
        unseen *= 1.0 - (0.9 if guard else 0.5 if here else 0.2)
    return 1.0 - unseen, guarded


def _shops(sim: Simulation, c: Citizen) -> list[Mark]:
    marks = []
    for b in known_groceries(sim, c):
        minute = sim.clock.minute_of_day
        stock = c.beliefs.get(f"stock:food:{b.id}")
        if not b.shift_start_minute <= minute < b.shift_end_minute or b.owner_id == c.id:
            continue
        if stock is not None and stock.value in (0, False) and stock.confidence > 0.5:
            continue
        rel = c.relationships.get(b.owner_id) if b.owner_id else None
        watched, guarded = SHOP_WATCHED, False
        if c.location_id == b.location_id:
            watched, guarded = _watched_here(sim, c)
        marks.append(
            Mark(
                location_id=b.location_id,
                business_id=b.id,
                citizen_id=None,
                what=f"steal food off the shelves of {b.name}",
                resource=FOOD,
                worth=sim.cfg.crime.shop_portions * food_price_at(sim, c, b.id),
                harm=0.6 if b.owner_id else 0.35,
                affinity=rel.affinity if rel else 0.0,
                watched=watched,
                guarded=guarded,
            )
        )
    return marks


def _household(c: Citizen, o: Citizen) -> bool:
    """People do not steal from their partner, their parents or their children."""
    return o.id == c.partner_id or o.id in c.parent_ids or o.id in c.children_ids


def _liking(c: Citizen, o: Citizen) -> float:
    rel = c.relationships.get(o.id)
    return rel.affinity if rel is not None else 0.0


def _people(sim: Simulation, c: Citizen, food_price: int) -> list[Mark]:
    cfg = sim.cfg.crime
    around = [
        o for o in sim.nearby(c) if o.is_adult and not _household(c, o) and within_reach(sim, c, o)
    ]
    if not around:
        return []
    around.sort(key=lambda o: (_liking(c, o), o.id))
    watched, guarded = _watched_here(sim, c)
    marks = []
    for o in around[:MOST_PEOPLE]:
        # Someone hungry with nothing to eat goes for food, everyone else for money.
        for_food = c.food == 0 and c.needs.hunger >= 50
        asleep = o.activity == Activity.SLEEPING
        what = "food" if for_food else "money"
        # Nobody can see how much is in a purse: they reckon with the usual.
        purse = cfg.purse_days * MEALS_PER_DAY * food_price * 0.7
        marks.append(
            Mark(
                location_id=c.location_id,
                business_id=None,
                citizen_id=o.id,
                what=f"steal {what} from {o.name}{', who is asleep' if asleep else ''}",
                resource=FOOD if for_food else CURRENCY,
                worth=cfg.person_portions * food_price if for_food else purse,
                harm=1.0,
                affinity=_liking(c, o),
                watched=watched,
                guarded=guarded,
            )
        )
    return marks


def _homes(sim: Simulation, c: Citizen, food_price: int) -> list[Mark]:
    """The homes of people they know, unless they think someone is up and in."""
    known = []
    for rel in c.relationships.values():
        o = sim.citizens[rel.target_id]
        if rel.familiarity < KNOWN_WELL or not o.alive or not o.is_adult or _household(c, o):
            continue
        if o.home_id == c.home_id or not is_house(sim, o.home_id):
            continue
        where = c.beliefs.get(f"whereabouts:{o.id}")
        recent = where is not None and sim.clock.tick - where.learned_tick <= 8
        if recent and where is not None and where.value == o.home_id:
            continue
        known.append((rel.affinity, o.id, o))
    known.sort(key=lambda k: k[:2])
    here = _watched_here(sim, c) if any(o.home_id == c.location_id for _, _, o in known) else None
    marks = []
    for affinity, _, o in known[:MOST_PEOPLE]:
        watched, guarded = here if here and o.home_id == c.location_id else (HOME_WATCHED, False)
        marks.append(
            Mark(
                location_id=o.home_id,
                business_id=None,
                citizen_id=o.id,
                what=f"steal food from the home of {o.name}",
                resource=FOOD,
                worth=sim.cfg.crime.home_portions * food_price,
                harm=1.0,
                affinity=affinity,
                watched=watched,
                guarded=guarded,
            )
        )
    return marks
