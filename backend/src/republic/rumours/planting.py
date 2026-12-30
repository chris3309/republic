"""Planting a belief in one person's head (experiments only).

A planted belief starts as hearsay nobody can be asked about. From then on the
town's own rules decide: whether it is passed on, garbled, believed, or put
right by a look at the shop (docs/SIMULATION_RULES.md §19).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from republic.agents.citizen import Citizen
from republic.agreements.keeping import is_immune
from republic.crime import accusations
from republic.crime.models import NOBODY, Theft, Way
from republic.crime.record import THEFT_KEY, describe_belief
from republic.economy.business import Business, BusinessKind
from republic.economy.ledger import FOOD
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.rumours import tracking
from republic.rumours.models import PlantedBelief, PlantKind, Reached
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

Topic = Literal["food_price", "food_stock", "hiring", "wage", "wild_food"]
Place = Literal["farm", "grocery", "workshop"]
# Knowing someone this well is enough to have an opinion of them worth telling.
KNOWN_BY_SIGHT = 0.3


class PlantingError(ValueError):
    """The belief makes no sense in this town."""


class NotNowError(PlantingError):
    """It would, but not as things stand today: somebody has died, or a shop
    has closed. In a batch of runs this can happen on one seed and not on others."""


def _record(
    sim: Simulation,
    who: Citizen,
    kind: PlantKind,
    label: str,
    text: str,
    value: int | float | str,
    key: str | None = None,
    about: str | None = None,
) -> PlantedBelief:
    plant = PlantedBelief(
        id=_next_id(sim),
        kind=kind,
        label=label,
        text=text,
        key=key,
        about=about,
        value=value,
        planted_in=who.id,
        tick=sim.clock.tick,
        reached={who.id: Reached(tick=sim.clock.tick)},
    )
    sim.state.planted.append(plant)
    return plant


def _next_id(sim: Simulation) -> str:
    return f"plant-{len(sim.state.planted)}"


def _able(who: Citizen) -> None:
    if not who.alive:
        raise NotNowError(f"{who.name} had died")


# -- facts --------------------------------------------------------------------------


def plant_fact(
    sim: Simulation,
    who: Citizen,
    topic: Topic,
    at: Place,
    value: int | None,
    factor: float | None,
    confidence: float,
) -> PlantedBelief:
    """Something about a shop, a job or the woods, true or not. `factor` is
    relative to how things really are."""
    _able(who)
    key, truth, words = _subject(sim, topic, at)
    if value is None:
        assert factor is not None
        value = round(truth * factor)
    if topic in ("food_price", "wage"):
        value = max(1, value)
    amount = f"x {factor:g}" if factor is not None else f"= {value}"
    plant = _record(
        sim,
        who,
        PlantKind.FACT,
        f"{words} {amount}",
        sim.describe_belief(key, value),
        value,
        key=key,
    )
    before = who.beliefs.pop(key, None)
    believe(
        who,
        key,
        value,
        KnowledgeSource.HEARSAY,
        sim.clock.tick,
        confidence=confidence,
        planted=plant.id,
    )
    tracking.took_on(sim, plant, who, None, before)
    return plant


def _subject(sim: Simulation, topic: Topic, at: Place) -> tuple[str, int, str]:
    """The belief a topic is about, how things really are, and words for it."""
    if topic == "wild_food":
        woods = sim.first_location(LocationKind.WILDS).id
        return f"wild_food:{woods}", int(sim.deposit("wild_food").amount), "wild food in the woods"
    if topic in ("food_price", "food_stock"):
        shop = _open(sim, "grocery")
        if topic == "food_price":
            return f"price:food:{shop.id}", shop.price, "food price at the grocery"
        return f"stock:food:{shop.id}", shop.inventory.get(FOOD, 0), "food in stock at the grocery"
    biz = _open(sim, at)
    if topic == "hiring":
        return f"opening:{biz.id}", biz.open_positions, f"open positions at the {at}"
    return f"wage:{biz.id}", biz.wage_per_tick, f"wage at the {at}"


def _open(sim: Simulation, kind: Place) -> Business:
    biz = sim.first_business(BusinessKind(kind))
    if not biz.is_open:
        raise NotNowError(f"the {kind} had closed")
    return biz


# -- opinions ----------------------------------------------------------------------------


def plant_opinion(
    sim: Simulation, who: Citizen, about: Citizen, index: int, affinity: float
) -> PlantedBelief:
    """Someone comes to like or dislike a person, for no reason of their own."""
    _able(who)
    _able(about)
    if who is about:
        raise PlantingError("an opinion has to be about somebody else")
    view = "badly" if affinity < 0 else "well"
    plant = _record(
        sim,
        who,
        PlantKind.OPINION,
        f"thinking {view} of founder {index} ({affinity:+g})",
        f"to think {view} of {about.name}",
        affinity,
        about=about.id,
    )
    entry = plant.reached[who.id]
    entry.believed = True
    entry.value = affinity
    rel = who.relationship(about.id)
    was, knew = rel.affinity, rel.familiarity
    rel.affinity = affinity
    rel.familiarity = max(knew, KNOWN_BY_SIGHT)
    tracking.shifted(
        sim, plant, who, about.id, affinity=affinity - was, familiarity=rel.familiarity - knew
    )
    return plant


# -- accusations ---------------------------------------------------------------------------


def plant_accusation(
    sim: Simulation,
    who: Citizen,
    accused: Citizen,
    index: int,
    victim: Citizen | None,
    others_there: list[Citizen],
    portions: int,
    confidence: float,
) -> PlantedBelief:
    """Someone believes that a person stole, though there was no theft. Without a
    victim it is the town's grocery that was robbed. `others_there` are part of
    the story too: in a retelling, one of their names can take the thief's place."""
    if not sim.cfg.crime.enabled:
        raise PlantingError("nobody steals in this town; set crime.enabled to plant an accusation")
    for person in (who, accused, *([victim] if victim is not None else [])):
        _able(person)
    if accused in (who, victim):
        raise PlantingError("the accused cannot be the one who believes it, or the one robbed")
    if is_immune(sim, accused.id):
        raise PlantingError(f"{accused.name} wears the Ring of Gyges: nobody ever names them")
    grocery = _open(sim, "grocery")
    theft = Theft(
        id=f"{_next_id(sim)}-theft",
        tick=sim.clock.tick,
        way=Way.SHOP if victim is None else Way.PERSON,
        thief_id=NOBODY,
        victim_id=grocery.id if victim is None else victim.id,
        location_id=grocery.location_id if victim is None else None,
        resource=FOOD,
        amount=portions,
        worth=portions * grocery.price,
        transaction_seq=-1,  # nothing changed hands
        around={p.id: p.needs.hunger for p in (accused, *others_there)},
    )
    sim.state.crime.invented.append(theft)
    key = THEFT_KEY + theft.id
    text = describe_belief(sim, key, accused.id) or ""
    plant = _record(
        sim,
        who,
        PlantKind.ACCUSATION,
        f"founder {index} stole from {'the grocery' if victim is None else 'another founder'}",
        text,
        accused.id,
        key=key,
        about=accused.id,
    )
    accusations.learn(
        sim, who, theft, accused.id, KnowledgeSource.HEARSAY, confidence, planted=plant.id
    )
    tracking.took_on(sim, plant, who, None, None)
    remember(
        who,
        sim.clock.tick,
        MemoryKind.SOCIAL,
        f"I was told {text}.",
        0.55,
        -0.35,
        KnowledgeSource.HEARSAY,
        others=[accused.id],
        tags=["theft", accused.id],
        confidence=confidence,
        capacity=sim.cfg.memory.capacity,
    )
    return plant
