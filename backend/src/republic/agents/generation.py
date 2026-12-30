"""Seeded population generation: names, personalities, households, looks."""

from __future__ import annotations

import random

from republic.agents.citizen import Appearance, Citizen, Personality, Relationship
from republic.agents.founders import ChosenFounder, Naming
from republic.simulation.rng import seeded_uuid
from republic.world.grid import Location

FIRST_NAMES = [
    "Ada", "Alma", "Amos", "Anya", "Arlo", "Basil", "Bea", "Bram", "Cara", "Cedric",
    "Clara", "Cole", "Dara", "Dell", "Edith", "Eli", "Elsa", "Emil", "Esme", "Ezra",
    "Faye", "Felix", "Flora", "Gus", "Greta", "Hal", "Hana", "Hugo", "Ida", "Ines",
    "Ira", "Isla", "Ivo", "Jada", "Joel", "Juno", "Kai", "Kira", "Lars", "Lena",
    "Levi", "Lila", "Lio", "Mabel", "Mara", "Milo", "Mira", "Nell", "Nico", "Nora",
    "Odin", "Olga", "Omar", "Opal", "Otto", "Pia", "Quinn", "Rafe", "Rhea", "Rosa",
    "Rue", "Sami", "Sela", "Silas", "Suri", "Tam", "Tess", "Theo", "Uma", "Vera",
    "Vito", "Wren", "Yara", "Yuri", "Zane", "Zoe", "Abel", "Bryn", "Cass", "Dov",
]  # fmt: skip

LAST_NAMES = [
    "Alder", "Ashby", "Barrow", "Birch", "Bramley", "Calder", "Carrow", "Dunmore",
    "Ellery", "Fairley", "Fenn", "Garrick", "Hale", "Harlan", "Hollis", "Ivers",
    "Keld", "Larkin", "Lowe", "Marsh", "Mercer", "Norland", "Orme", "Pell",
    "Quarles", "Rook", "Sable", "Selby", "Thorne", "Tilney", "Varga", "Wick",
    "Yarrow", "Voss", "Brannock", "Cobb", "Dray", "Emberly", "Frost", "Gale",
]  # fmt: skip

SKIN = ["#f1d3b3", "#e0b48f", "#c68e65", "#a26a45", "#7d4e33", "#5a3a28"]
HAIR = ["#2b2118", "#4a3222", "#7a5230", "#b08348", "#d9c07a", "#8c8c8c", "#5c2d1c", "#1c1c24"]
SHIRT = ["#6b8f71", "#8a6f9e", "#b86f52", "#4f7ca8", "#c9a24d", "#7a9e9f", "#a65e6f", "#5f6b3c"]
PANTS = ["#3b3f4a", "#4d3b2e", "#2f4a3d", "#55505a", "#40384f"]

TRAITS = list(Personality.model_fields)


def _trait(rng: random.Random) -> float:
    return round(min(1.0, max(0.0, rng.gauss(0.5, 0.18))), 3)


def _describe(p: Personality) -> list[str]:
    words: list[tuple[float, str]] = [
        (p.extraversion, "outgoing" if p.extraversion > 0.5 else "reserved"),
        (p.conscientiousness, "diligent" if p.conscientiousness > 0.5 else "easygoing"),
        (p.agreeableness, "warm" if p.agreeableness > 0.5 else "blunt"),
        (p.ambition, "ambitious" if p.ambition > 0.5 else "content with little"),
        (p.curiosity, "curious" if p.curiosity > 0.5 else "set in their ways"),
        (p.neuroticism, "anxious" if p.neuroticism > 0.5 else "steady"),
    ]
    words.sort(key=lambda w: -abs(w[0] - 0.5))
    return [w[1] for w in words[:3]]


def _biography(first: str, last: str, age: int, history: str, p: Personality) -> str:
    words = _describe(p)
    return f"{first} {last} is {age}, {history}, and is {words[0]}, {words[1]} and {words[2]}."


def unused_name(citizens: list[Citizen], last: str, rng: random.Random) -> tuple[str, str]:
    """A first name to go with `last` that nobody has, or has had, in town."""
    taken = {(c.first_name, c.last_name) for c in citizens}  # membership only
    for _ in range(200):
        first = rng.choice(FIRST_NAMES)
        if (first, last) not in taken:
            return first, last
    first = rng.choice(FIRST_NAMES)
    n = 2
    while (first, f"{last} {n}") in taken:
        n += 1
    return first, f"{last} {n}"


def random_adult(
    rng: random.Random, first: str, last: str, home: Location, history: str, age: int | None = None
) -> Citizen:
    """Someone with a character, looks and skills of their own. `history` is a
    few words on where they live or come from, for their biography."""
    personality = Personality(**{t: _trait(rng) for t in TRAITS})
    age = rng.randint(18, 74) if age is None else age
    cid = seeded_uuid(rng)
    citizen = Citizen(
        id=cid,
        first_name=first,
        last_name=last,
        age=age,
        biography=_biography(first, last, age, history, personality),
        home_id=home.id,
        appearance=Appearance(
            skin=rng.choice(SKIN),
            hair=rng.choice(HAIR),
            shirt=rng.choice(SHIRT),
            pants=rng.choice(PANTS),
        ),
        personality=personality,
        position=home.entrance,
        location_id=home.id,
        skills={
            "farming": round(rng.uniform(0.2, 0.8), 3),
            "crafting": round(rng.uniform(0.2, 0.8), 3),
            "retail": round(rng.uniform(0.2, 0.8), 3),
        },
    )
    citizen.needs.hunger = round(rng.uniform(10, 40), 2)
    citizen.needs.energy = round(rng.uniform(70, 95), 2)
    citizen.needs.social = round(rng.uniform(10, 40), 2)
    return citizen


def generate_citizens(
    population: int,
    houses: list[Location],
    house_capacity: int,
    rng: random.Random,
    chosen: list[ChosenFounder] | None = None,
) -> list[Citizen]:
    """`chosen` are names and ages picked for the first of them, in order."""
    naming = Naming(chosen or [], FIRST_NAMES, LAST_NAMES)
    full_names: list[tuple[str, str]] = []
    used: set[tuple[str, str]] = set()  # membership checks only, never iterated
    citizens: list[Citizen] = []

    # Households: each house gets 1..capacity residents, often sharing a surname.
    remaining = population
    house_idx = 0
    households: list[tuple[Location, int]] = []
    while remaining > 0:
        house = houses[house_idx % len(houses)]
        houses_left = len(houses) - house_idx
        min_size = max(1, -(-remaining // max(1, houses_left)))
        size = min(remaining, max(min_size, rng.randint(1, house_capacity)))
        households.append((house, size))
        remaining -= size
        house_idx += 1

    for house, size in households:
        family_name = rng.choice(LAST_NAMES)
        member_ids: list[str] = []
        for _ in range(size):
            last = family_name if rng.random() < 0.75 else rng.choice(LAST_NAMES)
            for _try in range(200):
                first = rng.choice(FIRST_NAMES)
                if (first, last) not in used:
                    break
                last = rng.choice(LAST_NAMES)
            used.add((first, last))
            full_names.append((first, last))
            age = naming.choice(len(citizens)).age
            first, last = naming.name(len(citizens), first, last)
            history = f"lives at {house.name}"
            # The age is drawn even if one was picked, so that the draws after it
            # stay the same.
            citizen = random_adult(rng, first, last, house, history)
            if age is not None:
                citizen.age = age
                citizen.biography = _biography(first, last, age, history, citizen.personality)
            citizens.append(citizen)
            member_ids.append(citizen.id)
        house.capacity = max(house.capacity, size)
        # Housemates sharing a surname are family; all housemates know each other.
        members = citizens[-size:]
        for a in members:
            for b in members:
                if a.id == b.id:
                    continue
                family = a.last_name == b.last_name
                if family:
                    a.family_ids.append(b.id)
                a.relationships[b.id] = Relationship(
                    target_id=b.id,
                    familiarity=0.8 if family else 0.5,
                    affinity=round(rng.uniform(0.3, 0.7) if family else rng.uniform(-0.1, 0.4), 3),
                    trust=round(rng.uniform(0.6, 0.9) if family else rng.uniform(0.4, 0.7), 3),
                    is_family=family,
                )
    return citizens
