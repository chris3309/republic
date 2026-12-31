"""Seeded population generation: sexes, names, personalities, households, looks."""

from __future__ import annotations

import random

from republic.agents.citizen import Appearance, Citizen, Personality, Relationship, Sex
from republic.agents.founders import ChosenFounder, Naming
from republic.agents.names import FEMALE_NAMES, MALE_NAMES

# Python note: "import X as X" re-exports the name, for code that imports it from here.
from republic.agents.names import FIRST_NAMES as FIRST_NAMES
from republic.agents.names import LAST_NAMES as LAST_NAMES
from republic.simulation.rng import seeded_uuid
from republic.world.grid import Location

NAMES_BY_SEX = {Sex.FEMALE: FEMALE_NAMES, Sex.MALE: MALE_NAMES}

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


def draw_sex(rng: random.Random, female_share: float) -> Sex:
    """One draw, always, whatever comes of it."""
    return Sex.FEMALE if rng.random() < female_share else Sex.MALE


def same_place(first: str, drawn: Sex, sex: Sex) -> str:
    """The name at the place of `first` on the other list, if the sex was
    picked and differs from the one drawn."""
    if sex is drawn:
        return first
    return NAMES_BY_SEX[sex][NAMES_BY_SEX[drawn].index(first)]


def other_sex(sex: Sex) -> Sex:
    return Sex.MALE if sex is Sex.FEMALE else Sex.FEMALE


def first_name_as(first: str, sex: Sex, wanted: Sex) -> str:
    """The first name someone of `sex` called `first` gets if `wanted` is
    picked for them instead: the same place on the other list. Names that are
    on neither list stay as they are."""
    if first not in NAMES_BY_SEX[sex]:
        return first
    return same_place(first, sex, wanted)


def _biography(first: str, last: str, sex: Sex, age: int, history: str, p: Personality) -> str:
    words = _describe(p)
    who = f"a {age}-year-old {sex.noun(adult=True)}"
    return f"{first} {last} is {who}, {history}, and is {words[0]}, {words[1]} and {words[2]}."


def unused_name(
    citizens: list[Citizen], last: str, sex: Sex, rng: random.Random
) -> tuple[str, str]:
    """A first name for `sex` to go with `last` that nobody has, or has had, in town."""
    names = NAMES_BY_SEX[sex]
    taken = {(c.first_name, c.last_name) for c in citizens}  # membership only
    for _ in range(200):
        first = rng.choice(names)
        if (first, last) not in taken:
            return first, last
    first = rng.choice(names)
    n = 2
    while (first, f"{last} {n}") in taken:
        n += 1
    return first, f"{last} {n}"


def random_adult(
    rng: random.Random,
    first: str,
    last: str,
    sex: Sex,
    home: Location,
    history: str,
    age: int | None = None,
) -> Citizen:
    """Someone with a character, looks and skills of their own. `history` is a
    few words on where they live or come from, for their biography. Their sex
    changes none of the draws."""
    personality = Personality(**{t: _trait(rng) for t in TRAITS})
    age = rng.randint(18, 74) if age is None else age
    cid = seeded_uuid(rng)
    citizen = Citizen(
        id=cid,
        first_name=first,
        last_name=last,
        age=age,
        sex=sex,
        biography=_biography(first, last, sex, age, history, personality),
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
    *,
    sex_rng: random.Random,
    female_share: float = 0.5,
) -> list[Citizen]:
    """`chosen` are names, ages and sexes picked for the first of them, in
    order. Each founder's sex is drawn from `sex_rng`, so that it changes no
    other draw; a first name is drawn from the list for the sex drawn, and moved
    to the same place on the other list if the other sex was picked."""
    naming = Naming(chosen or [], NAMES_BY_SEX, LAST_NAMES)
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
            drawn = draw_sex(sex_rng, female_share)
            choice = naming.choice(len(citizens))
            sex = choice.sex or drawn
            last = family_name if rng.random() < 0.75 else rng.choice(LAST_NAMES)
            for _try in range(200):
                first = rng.choice(NAMES_BY_SEX[drawn])
                if (first, last) not in used:
                    break
                last = rng.choice(LAST_NAMES)
            used.add((first, last))
            full_names.append((first, last))
            age = choice.age
            first, last = naming.name(len(citizens), same_place(first, drawn, sex), last, sex)
            history = f"lives at {house.name}"
            # The age is drawn even if one was picked, so that the draws after it
            # stay the same.
            citizen = random_adult(rng, first, last, sex, house, history)
            if age is not None:
                citizen.age = age
                citizen.biography = _biography(first, last, sex, age, history, citizen.personality)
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
