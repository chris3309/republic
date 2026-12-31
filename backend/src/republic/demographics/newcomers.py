"""Someone from elsewhere comes to live in town.

They bring money and food of their own, which is new to the town, so it enters
through the ledger under its own reason. They know nobody and have no home.
See docs/SIMULATION_RULES.md §21.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, LifeStage
from republic.agents.generation import LAST_NAMES, draw_sex, random_adult, unused_name
from republic.demographics.lifecycle import stage_for_age
from republic.economy.business import BusinessKind
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.housing.registry import free_room, housing_on, shelter_id
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.minds.assignment import set_mind
from republic.minds.models import Mind
from republic.world.grid import Location, LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

BROUGHT = "brought_to_town"  # the ledger's reason
AGES = (18, 50)  # when no age is given


def arrive(
    sim: Simulation, money: int, food: int, age: int | None = None, mind: Mind = "rules"
) -> Citizen:
    """A new adult walks into the town square."""
    rng = sim.rng.newcomers
    adult_from = sim.cfg.demographics.adult_age
    if age is None:
        age = rng.randint(max(AGES[0], adult_from), max(AGES[1], adult_from))
    if stage_for_age(age, sim.cfg.demographics) != LifeStage.ADULT:
        raise ValueError(f"a newcomer has to be an adult, not {age}")
    tick = sim.clock.tick
    square = sim.first_location(LocationKind.SQUARE)
    sex = draw_sex(sim.rng.sex, sim.cfg.demographics.founding_female_share)
    first, last = unused_name(sim.state.citizens, rng.choice(LAST_NAMES), sex, rng)
    history = f"came to town on {sim.clock.now:%d %B %Y}"
    c = random_adult(rng, first, last, sex, _lodging(sim), history, age)
    c.position = square.entrance
    c.location_id = square.id
    c.birth_tick = tick - age * sim.cfg.ticks_per_year
    c.arrived_tick = tick
    sim.add_citizen(c)
    set_mind(sim, c, mind)
    sim.ledger.tick = tick  # between ticks it still stands at the last one
    sim.ledger.genesis(c.id, money, BROUGHT)
    sim.ledger.genesis_resource(c.id, FOOD, food, BROUGHT)
    # All they know is what food costs, like anyone who asks on the way in.
    grocery = sim.first_business(BusinessKind.GROCERY)
    believe(c, f"price:food:{grocery.id}", grocery.price, KnowledgeSource.INNATE, tick)
    ev = sim.emit(
        EventType.NEWCOMER,
        f"{c.name}, {age}, came to live in town with {money} credits.",
        [c.id],
        square.id,
        data={"age": age, "money": money, "food": food},
        importance=0.9,
    )
    remember(
        c,
        tick,
        MemoryKind.LIFE_EVENT,
        "I came to this town to start over, not knowing a soul.",
        0.95,
        0.2,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["arrival"],
        capacity=sim.cfg.memory.capacity,
    )
    return c


def _lodging(sim: Simulation) -> Location:
    """Where a housing market exists they sleep rough until they find a home on
    it. Without one homes cost nothing, and they get the one with most room."""
    if housing_on(sim):
        return sim.locations[shelter_id(sim)]
    houses = sim.state.town.by_kind(LocationKind.HOUSE)
    # Python note: max() keeps the first of equals, so ties go to the first house.
    return max(houses, key=lambda h: free_room(sim, h.id))
