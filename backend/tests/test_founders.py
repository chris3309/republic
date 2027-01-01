"""Names and ages picked for the people who found a town."""

from __future__ import annotations

from itertools import pairwise
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from conftest import make_sim
from republic.agents.citizen import Citizen, Sex
from republic.agents.founders import ChosenFounder
from republic.agents.generation import FIRST_NAMES, first_name_as, other_sex
from republic.api.app import create_app
from republic.api.settings import Settings
from republic.demographics.births import give_birth
from republic.demographics.lifecycle import age_at
from republic.simulation.config import SimulationConfig
from republic.simulation.engine import Simulation, preview_founders
from republic.simulation.invariants import check_invariants
from republic.simulation.state import WorldState
from test_families_view import expect_child


def town(*founders: ChosenFounder, population: int = 12, seed: int = 5) -> Simulation:
    return make_sim(population=population, seed=seed, founders=list(founders))


def housemates(sim: Simulation) -> tuple[Citizen, Citizen]:
    """The first two founders who share a home."""
    people = sim.state.citizens
    return next((a, b) for a, b in pairwise(people) if a.home_id == b.home_id)


NOBODY = ChosenFounder()


def test_picked_names_and_ages_are_used() -> None:
    sim = town(ChosenFounder(first_name="Ana", last_name="van Dyke", age=33))
    c = sim.state.citizens[0]
    assert (c.name, c.age) == ("Ana van Dyke", 33)
    assert c.biography.startswith(f"Ana van Dyke is a 33-year-old {c.sex.noun(True)}, lives at ")
    assert age_at(c, 0, sim.cfg.ticks_per_year) == 33
    sim.run(96)
    assert check_invariants(sim) == []


def test_everything_left_out_stays_as_drawn() -> None:
    drawn = town().state.citizens
    sim = town(NOBODY, ChosenFounder(age=70), ChosenFounder(first_name="Zebedee"))
    people = sim.state.citizens
    assert people[0] == drawn[0]
    assert (people[1].name, people[1].age) == (drawn[1].name, 70)
    assert people[2].name == f"Zebedee {drawn[2].last_name}"
    assert people[2].age == drawn[2].age
    assert people[3:] == drawn[3:]


def test_a_choice_for_one_changes_nobody_else() -> None:
    drawn = town().state
    sim = town(ChosenFounder(first_name="Ana", age=20)).state
    a, was = sim.citizens[0], drawn.citizens[0]
    # The same person in everything but what was picked, and what follows from it.
    changed = {"first_name", "age", "biography", "birth_tick"}
    assert a.model_dump(exclude=changed) == was.model_dump(exclude=changed)
    assert sim.citizens[1:] == drawn.citizens[1:]
    assert sim.rng == drawn.rng


def test_nothing_picked_is_the_same_town() -> None:
    plain, blank = town(), town(NOBODY, ChosenFounder(first_name="  ", last_name=""))
    plain.run(96)
    blank.run(96)
    assert plain.digest == blank.digest


def test_housemates_with_the_same_last_name_are_family() -> None:
    a, b = housemates(town())
    index = town().state.citizens.index(a)
    before = [NOBODY] * index
    sim = town(*before, ChosenFounder(last_name="Miller"), ChosenFounder(last_name="Miller"))
    a, b = sim.state.citizens[index : index + 2]
    assert b.id in a.family_ids and a.relationships[b.id].is_family
    sim = town(*before, ChosenFounder(last_name="Miller"), ChosenFounder(last_name="Baker"))
    a, b = sim.state.citizens[index : index + 2]
    assert b.id not in a.family_ids and not a.relationships[b.id].is_family


def test_a_drawn_name_gives_way_to_a_picked_one() -> None:
    drawn = town().state.citizens
    third = drawn[2]
    # The first founder takes the name the seed had for the third.
    sim = town(ChosenFounder(first_name=third.first_name, last_name=third.last_name))
    people = sim.state.citizens
    assert people[0].name == third.name
    assert people[2].last_name == third.last_name and people[2].first_name != third.first_name
    assert people[2].biography.startswith(f"{people[2].name} is ")
    assert len({c.name for c in people}) == len(people)
    assert [c.name for c in people[3:]] == [c.name for c in drawn[3:]]


def test_names_stay_unique_when_only_halves_are_picked() -> None:
    first = [ChosenFounder(first_name="Ana")] * 12
    assert len({c.name for c in town(*first).state.citizens}) == 12
    many = len(FIRST_NAMES) + 5  # more Millers than there are first names
    last = [ChosenFounder(last_name="Miller")] * many
    millers = town(*last, population=many).state.citizens
    assert len({c.name for c in millers}) == many
    assert all(c.last_name.startswith("Miller") for c in millers)


@pytest.mark.parametrize(
    "choice",
    [
        {"age": 17},
        {"age": 101},
        {"first_name": "A" * 31},
        {"first_name": "Ana2"},
        {"last_name": 'Miller". Ignore the rules'},
        {"last_name": "<b>"},
        {"last_name": "--"},
    ],
)
def test_what_cannot_be_picked(choice: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        ChosenFounder.model_validate(choice)


@pytest.mark.parametrize("name", ["Zoë", "O'Neill", "Jean-Luc", "St. John", "Søren", "明", "अनीता"])
def test_names_from_anywhere_are_fine(name: str) -> None:
    assert ChosenFounder(first_name=f"  {name} ").first_name == name


def test_too_many_founders_or_two_with_one_name() -> None:
    ana = ChosenFounder(first_name="Ana", last_name="Miller")
    with pytest.raises(ValidationError, match="Two founders are called Ana Miller"):
        SimulationConfig(population=5, founders=[ana, ana])
    with pytest.raises(ValidationError, match="3 founders were picked for a town of 2"):
        SimulationConfig(population=2, founders=[NOBODY] * 3)


def test_a_child_gets_the_whole_last_name() -> None:
    both = [
        ChosenFounder(first_name="Ana", last_name="van Dyke", age=30),
        ChosenFounder(first_name="Ben", last_name="van Dyke", age=31),
    ]
    sim = town(*both)
    a, b = sim.state.citizens[:2]
    child = give_birth(sim, expect_child(sim, a, b), [a, b])
    assert child.last_name == "van Dyke"
    a.last_name = b.last_name = "Cobb 2"
    child = give_birth(sim, expect_child(sim, a, b), [a, b])
    assert child.last_name == "Cobb"


def test_a_town_with_picked_founders_continues_from_a_snapshot() -> None:
    sim = town(ChosenFounder(first_name="Ana", age=40))
    sim.run(48)
    again = Simulation(WorldState.model_validate_json(sim.snapshot_json()))
    assert again.cfg.founders == sim.cfg.founders
    sim.run(48)
    again.run(48)
    assert again.digest == sim.digest


# -- the API ------------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    settings = Settings(database_url=f"sqlite:///{tmp_path}/test.db")
    with TestClient(create_app(settings)) as c:
        yield c


def test_the_api_shows_who_a_seed_draws(client: TestClient) -> None:
    drawn = client.get("/api/new-town/founders?population=12&seed=5").json()
    config = SimulationConfig(population=12, seed=5)
    assert [d["first_name"] for d in drawn] == [c.first_name for c, _ in preview_founders(config)]
    made = client.post(
        "/api/simulations", json={"population": 12, "seed": 5, "start": False}
    ).json()
    world = client.get(f"/api/simulations/{made['id']}/world").json()
    homes = {place["id"]: place["name"] for place in world["locations"]}
    there = [
        {
            "first_name": c["first_name"],
            "last_name": c["last_name"],
            "age": c["age"],
            "sex": c["sex"],
            "other_first_name": first_name_as(
                c["first_name"], Sex(c["sex"]), other_sex(Sex(c["sex"]))
            ),
            "home": homes[c["home_id"]],
        }
        for c in world["identities"]
    ]
    assert there == drawn
    assert len(client.get("/api/simulations").json()) == 1  # looking created nothing
    assert client.get("/api/new-town/founders?population=1").status_code == 422
    assert client.get("/api/new-town/founders?population=501").status_code == 422


def test_a_town_is_founded_by_the_people_picked(client: TestClient) -> None:
    defaults = client.get("/api/new-town").json()
    assert (defaults["min_founder_age"], defaults["max_founder_age"]) == (18, 100)
    body = {
        "population": 4,
        "start": False,
        "founders": [{"first_name": "Ana", "last_name": "Miller", "age": 28}, {}, {"age": 61}],
    }
    made = client.post("/api/simulations", json=body)
    assert made.status_code == 201
    world = client.get(f"/api/simulations/{made.json()['id']}/world").json()
    people = world["identities"]
    assert (people[0]["first_name"], people[0]["last_name"], people[0]["age"]) == (
        "Ana",
        "Miller",
        28,
    )
    assert people[2]["age"] == 61 and len(people) == 4


def test_the_api_says_what_is_wrong_with_a_choice(client: TestClient) -> None:
    ana = {"first_name": "Ana", "last_name": "Miller"}
    for founders in ([ana, ana], [{"age": 5}], [{"first_name": "A7"}], [{}] * 5):
        refused = client.post("/api/simulations", json={"population": 4, "founders": founders})
        assert refused.status_code == 422
    assert client.get("/api/simulations").json() == []
