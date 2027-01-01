"""Women and men: who they are, who can have a child with whom, and who carries it."""

from __future__ import annotations

import json
import random
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from conftest import make_sim
from republic.agents.citizen import Citizen, Sex
from republic.agents.founders import ChosenFounder
from republic.agents.generation import draw_sex
from republic.agents.names import FEMALE_NAMES, MALE_NAMES
from republic.agents.needs import update_needs
from republic.agents.perception import citizen_context
from republic.agents.sex import sex_for_old_save, sexes_for_old_save
from republic.analytics.metrics import compute_metrics
from republic.api.app import create_app
from republic.api.settings import Settings
from republic.cognition.biography import BiographyRequest, user_message
from republic.cognition.prompt import user_message as cognition_message
from republic.cognition.provider import CognitionRequest
from republic.demographics import births, partnership
from republic.demographics.newcomers import arrive
from republic.events.models import EventType
from republic.minds.words import about, bond
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.simulation.state import Pregnancy
from test_demographics import adults_in_window, make_couple, woman_and_man

NAMES = {Sex.FEMALE: FEMALE_NAMES, Sex.MALE: MALE_NAMES}


def expect(sim: Simulation, woman: Citizen, man: Citizen) -> Pregnancy:
    """She conceives, today."""
    sim.cfg.demographics.conception_chance_per_year = 1.0
    births._conceive(sim, man, woman)  # the order the two come in does not matter
    return sim.state.pregnancies[-1]


# -- founders, newcomers and names ----------------------------------------------


def test_founders_are_women_and_men_with_matching_names() -> None:
    people = make_sim(population=60, seed=7).state.citizens
    women = [c for c in people if c.sex is Sex.FEMALE]
    assert 15 < len(women) < 45  # about half
    for c in people:
        assert c.first_name in NAMES[c.sex]
        assert f"-year-old {c.sex.noun(adult=True)}," in c.biography


def test_every_draw_is_even_odds() -> None:
    draws = [draw_sex(random.Random(seed)) for seed in range(2000)]
    assert 0.46 < draws.count(Sex.FEMALE) / len(draws) < 0.54
    founders = make_sim(population=400, seed=11).state.citizens
    assert 0.43 < sum(c.sex is Sex.FEMALE for c in founders) / len(founders) < 0.57


def test_a_picked_sex_changes_nobody_else() -> None:
    drawn = make_sim(population=12, seed=5).state.citizens
    first = drawn[0]
    other = Sex.MALE if first.sex is Sex.FEMALE else Sex.FEMALE
    sim = make_sim(population=12, seed=5, founders=[ChosenFounder(sex=other)])
    people = sim.state.citizens
    assert people[0].sex is other
    # Their drawn name moves to the same place on the other list.
    assert people[0].first_name == NAMES[other][NAMES[first.sex].index(first.first_name)]
    assert people[0].age == first.age and people[0].personality == first.personality
    assert people[1:] == drawn[1:]
    sim.run(96)
    assert check_invariants(sim) == []


def test_newcomers_are_women_or_men_with_matching_names() -> None:
    sim = make_sim(population=6, seed=3)
    for _ in range(6):
        c = arrive(sim, money=50, food=2)
        assert c.first_name in NAMES[c.sex]


# -- partners -----------------------------------------------------------------


def two_of_a_sex(sim: Simulation) -> tuple[Citizen, Citizen]:
    pool = adults_in_window(sim)
    for sex in (Sex.FEMALE, Sex.MALE):
        same = [c for c in pool if c.sex is sex]
        for b in same[1:]:
            if not partnership.are_kin(same[0], b):
                return same[0], b
    raise AssertionError("test town needs two unrelated adults of one sex")


def fond_of_each_other(a: Citizen, b: Citizen) -> None:
    for me, other in ((a, b), (b, a)):
        rel = me.relationship(other.id)
        rel.familiarity, rel.affinity, rel.trust, rel.attachment = 0.8, 0.8, 0.8, 0.0


def test_by_default_only_a_woman_and_a_man_grow_attached() -> None:
    sim = make_sim(population=20, seed=4)
    a, b = two_of_a_sex(sim)
    fond_of_each_other(a, b)
    partnership.after_conversation(sim, a, b, 1.0)
    assert a.relationship(b.id).attachment == 0.0
    woman, man = woman_and_man(sim)
    fond_of_each_other(woman, man)
    partnership.after_conversation(sim, woman, man, 1.0)
    assert woman.relationship(man.id).attachment > 0.0


def test_partners_of_the_same_sex_cannot_have_a_child(monkeypatch: pytest.MonkeyPatch) -> None:
    sim = make_sim(population=20, seed=4)
    sim.cfg.demographics.same_sex_partners = True
    a, b = two_of_a_sex(sim)
    assert partnership.may_partner(sim, a, b)
    fond_of_each_other(a, b)
    partnership.form_partnership(sim, a, b)
    assert a.partner_id == b.id
    sim.cfg.demographics.conception_chance_per_year = 1.0
    monkeypatch.setattr(births, "decide", lambda s, c, partner: True)
    for _ in range(5):
        births.daily_family_planning(sim)
    assert sim.state.pregnancies == []


# -- fertility, pregnancy and birth ---------------------------------------------


def test_a_woman_carries_the_child(monkeypatch: pytest.MonkeyPatch) -> None:
    sim = make_sim(population=12, seed=4)
    sim.cfg.demographics.conception_chance_per_year = 1.0
    woman, man = make_couple(sim)
    monkeypatch.setattr(births, "decide", lambda s, c, partner: True)
    births.daily_family_planning(sim)
    preg = sim.state.pregnancies[0]
    assert preg.mother_id == woman.id and births.mother_of(sim, preg) is woman
    assert preg.home_id == woman.home_id
    texts = [m.description for m in woman.memories] + [m.description for m in man.memories]
    assert f"I am expecting {man.name}'s child." in texts
    assert f"{woman.name} is expecting my child." in texts


def test_a_man_stays_fertile_for_longer() -> None:
    sim = make_sim(population=12, seed=4)
    cfg = sim.cfg.demographics
    woman, man = make_couple(sim)
    man.age = cfg.fertile_age_max + 5
    assert births.could_have_a_child(sim, woman, man)
    man.age = cfg.male_fertile_age_max + 1
    assert not births.could_have_a_child(sim, woman, man)
    man.age = cfg.fertile_age_max
    woman.age = cfg.fertile_age_max + 1
    assert not births.could_have_a_child(sim, woman, man)


def test_she_is_hungrier_while_she_expects() -> None:
    sim = make_sim(population=12, seed=4)
    woman, man = make_couple(sim)
    expect(sim, woman, man)
    assert births.mothers_to_be(sim) == {woman.id}
    woman.needs.hunger = man.needs.hunger = 10.0
    update_needs(woman, sim.cfg, carrying=True)
    update_needs(man, sim.cfg)
    assert woman.needs.hunger > man.needs.hunger


def test_the_child_dies_with_its_mother() -> None:
    sim = make_sim(population=12, seed=4)
    woman, man = make_couple(sim)
    expect(sim, woman, man)
    sim.die(woman, "starvation")
    assert sim.state.pregnancies == []
    assert sim.state.demography.pregnancies_lost == 1
    assert EventType.PREGNANCY_LOST in [e.type for e in sim.log.recent]
    assert check_invariants(sim) == []


def test_the_child_is_born_after_its_father_dies() -> None:
    sim = make_sim(population=12, seed=4)
    woman, man = make_couple(sim)
    preg = expect(sim, woman, man)
    sim.die(man, "starvation")
    assert sim.state.pregnancies == [preg]
    sim.clock.tick = preg.due_tick
    births.daily_births(sim)
    child = sim.citizens[woman.children_ids[-1]]
    assert child.parent_ids == preg.parent_ids and child.home_id == woman.home_id


@pytest.mark.parametrize("sex", [Sex.FEMALE, Sex.MALE])
def test_a_child_is_a_girl_or_a_boy(sex: Sex, monkeypatch: pytest.MonkeyPatch) -> None:
    sim = make_sim(population=12, seed=4)
    monkeypatch.setattr(births, "draw_sex", lambda rng: sex)
    woman, man = make_couple(sim)
    child = births.give_birth(sim, expect(sim, woman, man), [woman, man])
    assert child.sex is sex and child.first_name in NAMES[sex]
    assert child.biography.startswith(f"{child.name}, a {sex.noun(adult=False)}, was born")
    assert sim.state.demography.births_by_sex == {sex.value: 1}
    assert compute_metrics(sim)["girls_born" if sex is Sex.FEMALE else "boys_born"] == 1.0


def test_metrics_count_women_and_men() -> None:
    sim = make_sim(population=20, seed=2)
    sim.run(sim.clock.ticks_per_day)
    m = compute_metrics(sim)
    assert m["female"] + m["male"] == m["population"]
    assert m["female_adults"] + m["male_adults"] == m["adults"]
    women = [c for c in sim.alive if c.sex is Sex.FEMALE]
    assert m["female"] == len(women)
    assert 0.0 <= m["female_unemployment_rate"] <= 1.0


# -- what minds are told --------------------------------------------------------


def test_model_minds_know_their_sex_and_that_of_others() -> None:
    sim = make_sim(population=12, seed=4)
    woman, man = make_couple(sim)
    assert f"You are {woman.name}, a {woman.age}-year-old woman," in about(sim, woman)[0]
    assert bond(sim, woman, man.id) == f"{man.name} is your partner, and you trust him."
    assert bond(sim, man, woman.id) == f"{woman.name} is your partner, and you trust her."
    expect(sim, woman, man)
    assert "You are expecting a child." in " ".join(about(sim, woman))
    assert "Your partner is expecting your child." in " ".join(about(sim, man))


def test_the_cognition_prompt_and_biography_say_who_they_are() -> None:
    sim = make_sim(population=12, seed=4)
    woman, _man = make_couple(sim)
    context = citizen_context(sim, woman, [])
    assert context.sex == "female"
    request = CognitionRequest(
        citizen_id=woman.id,
        tick=0,
        trigger="test",
        situation="Nothing much.",
        context=context,
        allowed_actions=[],
    )
    assert '"sex": "female"' in cognition_message(request)
    story = BiographyRequest(
        citizen_id=woman.id, tick=0, name=woman.name, pronouns="she/her", alive=True, notes=[],
        max_tokens=100,
    )  # fmt: skip
    assert user_message(story).startswith(f"Notes about {woman.name} (she/her), who")


# -- saves from before ------------------------------------------------------------


def test_a_town_saved_before_sexes_loads_with_them() -> None:
    sim = make_sim(population=12, seed=4)
    woman, man = make_couple(sim)
    expect(sim, woman, man)
    state = json.loads(sim.snapshot_json())
    for c in state["citizens"]:
        del c["sex"]
    for p in state["pregnancies"]:
        del p["mother_id"]
    loaded = Simulation.from_snapshot_json(json.dumps(state))
    for c in sim.state.citizens:  # every name is on one of the lists
        assert loaded.citizens[c.id].sex is c.sex
    assert births.mother_of(loaded, loaded.state.pregnancies[0]).id == woman.id
    loaded.run(48)
    assert check_invariants(loaded) == []


def old_save(sim: Simulation) -> str:
    """The town as it would have been saved before citizens had a sex."""
    state = json.loads(sim.snapshot_json())
    for c in state["citizens"]:
        del c["sex"]
    for p in state["pregnancies"]:
        del p["mother_id"]
    return json.dumps(state)


def test_couples_saved_before_sexes_are_a_woman_and_a_man() -> None:
    sim = make_sim(population=12, seed=4)
    woman, man = make_couple(sim)
    expect(sim, woman, man)
    man.first_name = "Ada"  # two names from the same list, as couples used to have
    loaded = Simulation.from_snapshot_json(old_save(sim))
    one, other = loaded.citizens[woman.id], loaded.citizens[man.id]
    assert births.can_conceive_together(one, other)
    assert births.mother_of(loaded, loaded.state.pregnancies[0]).is_female
    for c in sim.state.citizens:  # and nobody else is any different
        if c.id not in (woman.id, man.id):
            assert loaded.citizens[c.id].sex is c.sex
    again = Simulation.from_snapshot_json(loaded.snapshot_json())
    assert [c.sex for c in again.state.citizens] == [c.sex for c in loaded.state.citizens]


def test_sexes_for_old_saves_follow_names_as_far_as_couples_allow() -> None:
    names = {"a": "Ada", "b": "Clara", "c": "Greta", "d": "Hugo", "e": "Ida"}
    # b had a child with a, and is now with c: a and c fit their names, b cannot.
    sexes = sexes_for_old_save(names, [("b", "c"), ("c", "b"), ("a", "b")])
    assert sexes == {
        "a": Sex.FEMALE, "b": Sex.MALE, "c": Sex.FEMALE, "d": Sex.MALE, "e": Sex.FEMALE,
    }  # fmt: skip
    # Three who cannot all be couples of a woman and a man: the first pairs are.
    sexes = sexes_for_old_save(names, [("a", "b"), ("b", "c"), ("a", "c")])
    assert sexes["a"] is not sexes["b"] and sexes["b"] is not sexes["c"]
    assert sexes_for_old_save(names, [("a", "gone")]) == sexes_for_old_save(names, [])


def test_a_name_on_neither_list_gets_a_sex_from_the_id() -> None:
    assert sex_for_old_save("Zebedee", "abc") is sex_for_old_save("Zebedee", "abc")
    assert {sex_for_old_save("Zebedee", str(i)) for i in range(20)} == {Sex.FEMALE, Sex.MALE}


# -- the API ----------------------------------------------------------------------


@pytest.fixture
def client(tmp_path: Path):  # type: ignore[no-untyped-def]
    settings = Settings(database_url=f"sqlite:///{tmp_path}/test.db")
    with TestClient(create_app(settings)) as c:
        yield c


def test_the_api_shows_and_sets_sexes(client: TestClient) -> None:
    drawn = client.get("/api/new-town/founders?population=8&seed=5").json()
    for d in drawn:
        other = MALE_NAMES if d["sex"] == "female" else FEMALE_NAMES
        assert d["other_first_name"] in other
    picked = ["male" if d["sex"] == "female" else "female" for d in drawn]
    made = client.post(
        "/api/simulations",
        json={
            "population": 8,
            "seed": 5,
            "start": False,
            "same_sex_partners": True,
            "founders": [{"sex": sex} for sex in picked],
        },
    ).json()
    world = client.get(f"/api/simulations/{made['id']}/world").json()
    assert [c["sex"] for c in world["identities"]] == picked
    assert [c["first_name"] for c in world["identities"]] == [d["other_first_name"] for d in drawn]
    assert client.get("/api/new-town").json()["same_sex_partners"] is False
