"""Jail and the death penalty: laws only some towns allow (crime/sentences.py)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from republic.agents.actions import Action, ActionKind
from republic.agents.citizen import Activity, Citizen, LifeStage, Sex
from republic.agents.crime_choices import fear_of_punishment
from republic.agents.observe_choices import decision_observation
from republic.agents.perception import read_notice_board
from republic.api.app import create_app
from republic.api.settings import Settings
from republic.api.views import citizen_detail, civic_overview, occupation
from republic.cognition.service import ReplayCognitionProvider
from republic.crime import accusations, jail, justice, lawbook
from republic.crime.models import Prisoner, Theft
from republic.crime.record import EXECUTED_KEY, JAILED_KEY, THEFT_KEY, sentence_of
from republic.demographics import births
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.experiments.presets import preset
from republic.institutions import civics
from republic.institutions.models import Institution, Procedure
from republic.institutions.rules import REGISTRY, outlook
from republic.memory.models import KnowledgeSource
from republic.memory.store import believe
from republic.minds import crime as crime_minds
from republic.minds.words import about
from republic.simulation.config import MindsConfig, SimulationConfig
from republic.simulation.engine import Simulation
from republic.simulation.invariants import check_invariants
from republic.simulation.state import Pregnancy
from republic.world.grid import LocationKind
from test_agreements import adults, give
from test_justice import convince, council, money
from test_minds import Scripted, recorded
from test_theft import DAY, NOON, robbery


def harsh(population: int = 12, seed: int = 5, **crime: object) -> Simulation:
    """Noon of the first day in a town whose council may jail and execute."""
    config = SimulationConfig(population=population, seed=seed)
    settings = {"enabled": True, "jail": True, "executions": True, "baseline": -10.0}
    for key, value in {**settings, **crime}.items():
        setattr(config.crime, key, value)
    sim = Simulation.create(config)
    sim.run(NOON)
    return sim


def pass_law(sim: Simulation, inst: Institution, rule_type: str, **params: int) -> None:
    civics.enact_law(sim, inst, rule_type, params, sim.citizens[inst.member_ids[0]])


def caught(sim: Simulation, **laws: dict[str, int]) -> tuple[Theft, Citizen, Institution]:
    """Someone is found guilty of a robbery under these laws."""
    sim.cfg.crime.notice_here = 0.0
    inst = council(sim)
    give_money(sim, inst, 1000)
    for rule_type, params in laws.items():
        pass_law(sim, inst, rule_type, **params)
    theft, _ = robbery(sim)
    convince(sim, theft, theft.thief_id, 5)
    assert justice.consider(sim, theft)
    return theft, sim.citizens[theft.thief_id], inst


def give_money(sim: Simulation, inst: Institution, amount: int) -> None:
    payer = max(sim.alive, key=lambda c: c.balance)
    give(sim, payer, money=amount)
    sim.ledger.transfer(payer.id, inst.id, amount, "deal")


def said(sim: Simulation, event_type: EventType) -> list[str]:
    return [e.message for e in sim.log.recent if e.type == event_type]


def until(sim: Simulation, tick: int) -> None:
    sim.run(tick - sim.clock.tick)


# -- which laws there are ------------------------------


def test_a_council_can_only_pass_what_the_town_allows() -> None:
    kinds = {"theft_jail", "theft_death"}
    assert kinds <= set(civics.rule_types(harsh()))
    assert kinds & set(civics.rule_types(harsh(executions=False))) == {"theft_jail"}
    assert kinds & set(civics.rule_types(harsh(jail=False))) == {"theft_death"}
    assert not kinds & set(civics.rule_types(harsh(jail=False, executions=False)))
    # Without theft there is nothing to punish.
    assert not kinds & set(civics.rule_types(harsh(enabled=False)))


def test_only_towns_that_allow_it_have_a_jail() -> None:
    for sim, has_one in (
        (harsh(), True),
        (harsh(jail=False), True),
        (harsh(jail=False, executions=False), False),
        (harsh(enabled=False), False),
    ):
        assert (jail.building(sim) is not None) == has_one
    built = jail.building(harsh())
    assert built is not None and built.is_building and built.business_id is None


def test_laws_say_what_they_do() -> None:
    title = {
        "theft_jail": ({"days": 5}, "Jail sentence of 5 days for theft"),
        "theft_death": ({"after": 1}, "Death penalty for theft"),
    }
    for name, (params, text) in title.items():
        assert REGISTRY[name].title(params) == text
    assert REGISTRY["theft_death"].title({"after": 3}) == "Death penalty for a third theft"
    assert REGISTRY["leniency"].title({"hunger": 60}).startswith("No fine")
    assert REGISTRY["leniency"].title({"hunger": 60, "any": 1}).startswith("No punishment")


# -- jail ------------------------------


def test_a_thief_goes_to_jail_and_comes_out_again() -> None:
    sim = harsh()
    theft, thief, _ = caught(sim, theft_jail={"days": 2})
    assert (theft.jail_days, theft.fine, theft.to_die) == (2, 0, False)
    assert (thief.convictions, thief.jail_terms) == (1, 1)
    assert any("to jail for 2 days" in m for m in said(sim, EventType.THEFT_PUNISHED))
    assert [n.kind for n in sim.state.notices if n.business_id == theft.id] == ["jail"]
    held = sentence_of(sim, thief)
    assert held is not None and held.until_tick == sim.clock.tick + 2 * DAY

    building = jail.building(sim)
    assert building is not None
    arrived = False
    while sim.clock.tick < held.until_tick:
        sim.step()
        assert check_invariants(sim) == []
        arrived = arrived or thief.location_id == building.id
        # Once inside they stay there, and do nothing a prisoner cannot do.
        assert not arrived or thief.location_id == building.id
        assert thief.activity not in (Activity.WORKING, Activity.SHOPPING, Activity.FORAGING)
    assert arrived and thief.alive and occupation(sim, thief) == "In jail"
    sim.step()
    assert sentence_of(sim, thief) is None and occupation(sim, thief) != "In jail"
    assert said(sim, EventType.LEFT_JAIL) == [
        f"{thief.name} was let out of jail: they had served their time."
    ]


def test_a_fine_and_jail_go_together() -> None:
    sim = harsh()
    theft, thief, _ = caught(
        sim, theft_fine={"amount": 100, "to_victim": 1}, theft_jail={"days": 2}
    )
    assert theft.fine == 100 and theft.jail_days == 2
    assert sentence_of(sim, thief) is not None
    assert any(
        f"fined {thief.name} 100 credits and sent them to jail for 2 days" in m
        for m in said(sim, EventType.THEFT_PUNISHED)
    )
    assert check_invariants(sim) == []


@pytest.mark.parametrize(
    "kind", [ActionKind.WORK, ActionKind.BUY, ActionKind.FORAGE, ActionKind.STEAL, ActionKind.MOVE]
)
def test_a_prisoner_cannot_do_as_they_like(kind: ActionKind) -> None:
    sim = harsh()
    _, thief, _ = caught(sim, theft_jail={"days": 2})
    sim.run(12)
    before = thief.location_id
    square = sim.first_location(LocationKind.SQUARE).id
    sim.inject_action(Action(citizen_id=thief.id, kind=kind, location_id=square, quantity=1))
    sim.step()
    assert any("in jail" in m for m in said(sim, EventType.ACTION_REJECTED))
    assert thief.location_id == before


def test_another_theft_makes_it_longer() -> None:
    sim = harsh()
    first, thief, _ = caught(sim, theft_jail={"days": 2})
    second = first.model_copy(
        update={"id": "theft-old", "punished_id": None, "punished_tick": None, "jail_days": 0}
    )
    sim.state.crime.thefts.append(second)
    convince(sim, second, thief.id, 5)
    assert justice.consider(sim, second)
    held = sim.state.crime.prisoners
    assert len(held) == 1 and held[0].until_tick == sim.clock.tick + 4 * DAY
    assert thief.jail_terms == 2


def test_the_council_feeds_prisoners() -> None:
    sim = harsh()
    _, thief, inst = caught(sim, theft_jail={"days": 2})
    sim.run(12)
    give(sim, thief, food=0, money=500)
    thief.needs.hunger = 60.0
    had, treasury, total = thief.balance, inst.balance, money(sim)
    sim.step()
    spent = treasury - inst.balance
    assert spent > 0 and thief.balance == had and money(sim) == total
    assert sim.state.crime.stats.jail_food == spent
    assert thief.food == 1 or thief.needs.hunger < 60
    assert check_invariants(sim) == []


def test_a_prisoner_pays_when_the_treasury_is_empty() -> None:
    sim = harsh()
    _, thief, inst = caught(sim, theft_jail={"days": 2})
    sim.run(12)
    sim.ledger.transfer(inst.id, sim.alive[0].id, inst.balance, "deal")
    give(sim, thief, food=0, money=500)
    thief.needs.hunger = 60.0
    had = thief.balance
    sim.step()
    assert thief.balance < had
    assert check_invariants(sim) == []


def test_nobody_is_starved_in_jail() -> None:
    sim = harsh()
    _, thief, inst = caught(sim, theft_jail={"days": 5})
    sim.run(12)
    sim.ledger.transfer(inst.id, sim.alive[0].id, inst.balance, "deal")
    give(sim, thief, food=0, money=0)
    thief.needs.hunger = 99.0
    sim.step()
    assert sentence_of(sim, thief) is None and thief.alive
    assert any("nothing to feed them" in m for m in said(sim, EventType.LEFT_JAIL))


def test_repealing_the_law_opens_the_jail() -> None:
    sim = harsh()
    _, thief, inst = caught(sim, theft_jail={"days": 5})
    inst.laws = [law for law in inst.laws if law.rule_type != "theft_jail"]
    sim.step()
    assert sentence_of(sim, thief) is None
    assert any("repealed" in m for m in said(sim, EventType.LEFT_JAIL))


def test_someone_who_dies_in_jail_is_a_prisoner_no_more() -> None:
    sim = harsh()
    _, thief, _ = caught(sim, theft_jail={"days": 5})
    sim.die(thief, "old age")
    assert sim.state.crime.prisoners == []
    assert check_invariants(sim) == []


# -- death ------------------------------


def test_an_execution_waits_until_noon_of_the_next_day() -> None:
    sim = harsh()
    theft, thief, _ = caught(sim, theft_death={"after": 1})
    assert theft.to_die and thief.alive and theft.jail_days == 0
    assert occupation(sim, thief) == "In jail, sentenced to death"
    held = sentence_of(sim, thief)
    assert held is not None
    when = sim.clock.time_at(held.until_tick)
    assert (when.hour, when.minute) == (12, 0) and when.date() > sim.clock.now.date()
    assert EXECUTED_KEY + theft.id not in sim.citizens[theft.victim_id].beliefs

    total = money(sim)
    until(sim, held.until_tick)
    assert thief.alive
    sim.step()
    assert not thief.alive and theft.executed_tick == thief.died_tick
    assert sim.state.demography.deaths_by_cause == {"execution": 1}
    assert sim.state.crime.prisoners == []
    assert any(
        m.startswith(f"{thief.name} was executed for stealing") for m in said(sim, EventType.DIED)
    )
    assert money(sim) == total  # what they had passed to their heirs
    assert sim.citizens[theft.victim_id].beliefs[EXECUTED_KEY + theft.id].value == 1
    assert "execution" in [n.kind for n in sim.state.notices if n.business_id == theft.id]
    assert check_invariants(sim) == []


def condemned_mother_to_be(days: int) -> tuple[Simulation, Theft, Citizen]:
    """A woman sentenced to death, with a child due in some days."""
    sim = harsh()
    sim.cfg.crime.notice_here = 0.0
    inst = council(sim)
    give_money(sim, inst, 3000)
    pass_law(sim, inst, "theft_death", after=1)
    theft, _ = robbery(sim)
    thief = sim.citizens[theft.thief_id]
    father = next(c for c in adults(sim, 12) if c.id not in (thief.id, theft.victim_id))
    thief.sex, father.sex = Sex.FEMALE, Sex.MALE
    tick = sim.clock.tick
    sim.state.pregnancies = [
        Pregnancy(
            id="expected",
            parent_ids=[father.id, thief.id],
            mother_id=thief.id,
            home_id=thief.home_id,
            conceived_tick=tick - DAY,
            due_tick=tick + days * DAY,
        )
    ]
    convince(sim, theft, thief.id, 5)
    assert justice.consider(sim, theft)
    return sim, theft, thief


def test_an_execution_waits_for_a_birth() -> None:
    sim, theft, thief = condemned_mother_to_be(days=3)
    held = sentence_of(sim, thief)
    assert theft.to_die and held is not None
    when = sim.clock.time_at(held.until_tick)
    assert (when.hour, when.minute) == (12, 0)
    assert (when.date() - sim.clock.now.date()).days == 4
    assert "once her child is born" in said(sim, EventType.THEFT_PUNISHED)[-1]
    until(sim, held.until_tick)
    assert thief.alive and len(thief.children_ids) == 1 and sim.state.pregnancies == []
    sim.step()
    assert not thief.alive and sim.citizens[thief.children_ids[0]].alive
    assert sim.state.demography.pregnancies_lost == 0
    assert check_invariants(sim) == []


def test_a_sentence_from_before_executions_waited_is_put_off_too() -> None:
    sim, _, thief = condemned_mother_to_be(days=3)
    held = sentence_of(sim, thief)
    assert held is not None
    right = held.until_tick
    held.until_tick = sim.clock.tick + DAY
    sim.run(DAY + 1)
    assert thief.alive and held.until_tick == right


def test_a_father_to_be_is_not_spared() -> None:
    sim, _, thief = condemned_mother_to_be(days=3)
    father = sim.citizens[sim.state.pregnancies[0].parent_ids[0]]
    assert jail.execution_tick(sim, father) < jail.execution_tick(sim, thief)


def test_repealing_the_law_in_time_saves_them() -> None:
    sim = harsh()
    theft, thief, inst = caught(sim, theft_death={"after": 1})
    sim.run(20)
    inst.laws = [law for law in inst.laws if law.rule_type != "theft_death"]
    sim.run(2 * DAY)
    assert thief.alive and theft.executed_tick is None
    assert any("spared and set free" in m.description for m in thief.memories)
    assert sim.state.crime.stats.executed == 0
    town = civic_overview(sim).crime
    assert town is not None and town.recent[-1].outcome == "reprieved"


def test_the_law_can_ask_for_a_third_theft() -> None:
    sim = harsh()
    theft, thief, _ = caught(sim, theft_death={"after": 3})
    assert theft.warned and not theft.to_die and sentence_of(sim, thief) is None
    assert thief.convictions == 1
    assert any("only the third theft" in m for m in said(sim, EventType.THEFT_WARNED))
    for n in (2, 3):
        again = theft.model_copy(
            update={"id": f"theft-{n}x", "punished_id": None, "punished_tick": None}
        )
        again.warned = False
        sim.state.crime.thefts.append(again)
        convince(sim, again, thief.id, 5)
        assert justice.consider(sim, again)
        assert again.to_die == (n == 3)
    held = sentence_of(sim, thief)
    assert held is not None and held.to_die


def test_an_innocent_can_be_executed() -> None:
    sim = harsh(notice_here=0.0)
    inst = council(sim)
    pass_law(sim, inst, "theft_death", after=1)
    theft, _ = robbery(sim)
    innocent = adults(sim, 3)[2]
    convince(sim, theft, innocent.id, 5)
    assert justice.consider(sim, theft)
    held = sentence_of(sim, innocent)
    assert held is not None
    until(sim, held.until_tick)
    sim.step()
    stats = sim.state.crime.stats
    assert not innocent.alive and (stats.executed, stats.wrongly_executed) == (1, 1)
    thief = sim.citizens[theft.thief_id]
    assert thief.alive
    # The event log knows better than the council did.
    assert said(sim, EventType.DIED)[-1].endswith(f"It was {thief.name} who did it.")
    assert check_invariants(sim) == []


# -- who is spared ------------------------------


def test_new_punishments_do_not_reach_back() -> None:
    sim = harsh(notice_here=0.0)
    inst = council(sim)
    pass_law(sim, inst, "theft_fine", amount=50, to_victim=0)
    theft, _ = robbery(sim)
    sim.clock.tick += 1
    pass_law(sim, inst, "theft_death", after=1)
    pass_law(sim, inst, "theft_jail", days=5)
    convince(sim, theft, theft.thief_id, 5)
    assert justice.consider(sim, theft)
    assert theft.fine == 50 and not theft.jail_days and not theft.to_die


def test_mercy_for_the_hungry_covers_everything() -> None:
    sim = harsh(notice_here=0.0)
    inst = council(sim)
    pass_law(sim, inst, "theft_death", after=1)
    pass_law(sim, inst, "theft_jail", days=5)
    pass_law(sim, inst, "leniency", hunger=60, any=1)
    adults(sim, 2)[0].needs.hunger = 80.0
    theft, _ = robbery(sim)
    convince(sim, theft, theft.thief_id, 5)
    assert justice.consider(sim, theft)
    thief = sim.citizens[theft.thief_id]
    assert theft.forgiven and sentence_of(sim, thief) is None and thief.convictions == 0


def test_a_ruler_is_above_jail_and_death() -> None:
    sim = harsh(notice_here=0.0)
    inst = council(sim)
    pass_law(sim, inst, "theft_death", after=1)
    pass_law(sim, inst, "theft_jail", days=5)
    theft, _ = robbery(sim)
    inst.procedure, inst.leader_id = Procedure.DECREE, theft.thief_id
    convince(sim, theft, theft.thief_id, 5)
    assert justice.consider(sim, theft)
    assert theft.warned and sim.state.crime.prisoners == []


def test_a_child_is_not_locked_up() -> None:
    sim = harsh(notice_here=0.0)
    inst = council(sim)
    pass_law(sim, inst, "theft_death", after=1)
    pass_law(sim, inst, "theft_jail", days=5)
    theft, _ = robbery(sim)
    accused = adults(sim, 3)[2]
    convince(sim, theft, accused.id, 5)
    accused.life_stage = LifeStage.ADOLESCENT
    assert justice.consider(sim, theft)
    assert theft.warned and sim.state.crime.prisoners == []


def test_the_only_carer_of_a_child_is_not_jailed() -> None:
    sim = harsh(notice_here=0.0)
    inst = council(sim)
    pass_law(sim, inst, "theft_jail", days=5)
    theft, _ = robbery(sim)
    thief = sim.citizens[theft.thief_id]
    child = next(c for c in sim.alive if c.id not in (thief.id, theft.victim_id))
    child.life_stage = LifeStage.CHILD
    child.home_id, child.parent_ids = "nowhere-else", [thief.id]
    thief.children_ids = [child.id]
    convince(sim, theft, thief.id, 5)
    assert justice.consider(sim, theft)
    assert theft.warned and sentence_of(sim, thief) is None


def test_without_a_jail_there_is_nowhere_to_hold_them() -> None:
    sim = harsh(jail=False, executions=False, notice_here=0.0)
    sim.cfg.crime.jail = True  # an experiment allows it half-way
    for loc in sim.state.town.locations:
        if loc.kind in (LocationKind.LOT, LocationKind.VACANT):
            loc.kind = LocationKind.PARK
    theft, _, _ = caught(sim, theft_jail={"days": 2})
    assert theft.warned and any("nowhere" in m for m in said(sim, EventType.THEFT_WARNED))


def test_a_jail_is_put_up_when_an_experiment_allows_it_half_way() -> None:
    sim = harsh(jail=False, executions=False)
    sim.cfg.crime.jail = True
    _, thief, _ = caught(sim, theft_jail={"days": 2})
    assert jail.building(sim) is not None and sentence_of(sim, thief) is not None
    sim.run(20)
    assert thief.location_id == jail.building(sim).id  # type: ignore[union-attr]


# -- what people make of it ------------------------------


def test_people_fear_jail_and_death_more_than_a_fine() -> None:
    sim = harsh()
    c = adults(sim, 1)[0]
    c.needs.hunger = 10.0

    def fear(**laws: int) -> float:
        for key in [k for k in c.beliefs if k.startswith("law:")]:
            del c.beliefs[key]
        for rule_type, value in laws.items():
            believe(c, f"law:x:{rule_type}", value, KnowledgeSource.OBSERVATION, sim.clock.tick)
        view = decision_observation(sim, c)
        assert view.crime is not None
        return fear_of_punishment(view, view.crime)

    assert fear() == 0.0
    assert 0 < fear(theft_jail=2) < fear(theft_jail=5)
    assert fear(theft_jail=5) < fear(theft_jail=5, theft_fine=400)
    first, third = fear(theft_death=1), fear(theft_death=3)
    assert fear(theft_jail=5) < first and 0 < third < first
    c.convictions = 2  # the next one is their third
    # Unless the council says otherwise, only thefts since it became law count.
    assert fear(theft_death=3) == third
    assert fear(theft_death=3, old_convictions=1) == first


def test_word_of_a_punishment_travels_with_the_story() -> None:
    sim = harsh()
    theft, _, _ = caught(sim, theft_jail={"days": 2})
    victim = sim.citizens[theft.victim_id]
    assert victim.beliefs[JAILED_KEY + theft.id].value == 2
    listener = next(
        c
        for c in adults(sim, 12)
        if THEFT_KEY + theft.id not in c.beliefs
        and c.id != victim.id
        and c.id != theft.thief_id
        and JAILED_KEY + theft.id not in c.beliefs
    )
    believe(
        victim, THEFT_KEY + theft.id, theft.thief_id, KnowledgeSource.EXPERIENCE, sim.clock.tick
    )
    accusations.tell(sim, victim, [listener], THEFT_KEY + theft.id)
    heard = listener.beliefs[JAILED_KEY + theft.id]
    assert heard.source == KnowledgeSource.HEARSAY and heard.value == 2
    del listener.beliefs[JAILED_KEY + theft.id]
    read_notice_board(sim, listener)
    assert listener.beliefs[JAILED_KEY + theft.id].source == KnowledgeSource.NOTICE_BOARD
    assert "sent to jail" in sim.describe_belief(JAILED_KEY + theft.id, 2)


def test_a_harsh_law_costs_the_council_the_friends_of_those_it_hits() -> None:
    sim = harsh()
    theft, thief, inst = caught(sim, theft_death={"after": 1})
    friend = next(c for c in adults(sim, 12) if c.id not in (thief.id, theft.victim_id))
    law = REGISTRY["theft_death"]
    friend.relationship(thief.id).affinity = 0.9
    before = sum(law.appraise(outlook(sim, friend, inst), {"after": 1}).values())
    sim.run(2 * DAY)
    friend.relationship(thief.id).affinity = 0.9
    believe(friend, EXECUTED_KEY + theft.id, 1, KnowledgeSource.HEARSAY, sim.clock.tick)
    factors = law.appraise(outlook(sim, friend, inst), {"after": 1})
    assert factors["own_people"] < -1.0 and sum(factors.values()) < before


def test_a_model_mind_is_told_what_it_risks() -> None:
    sim = harsh()
    c = adults(sim, 1)[0]
    believe(c, "law:x:theft_jail", 5, KnowledgeSource.OBSERVATION, sim.clock.tick)
    believe(c, "law:x:theft_death", 1, KnowledgeSource.OBSERVATION, sim.clock.tick)
    crime = decision_observation(sim, c).crime
    assert crime is not None
    told = " ".join(crime_minds._expected(crime, c, immune=False))
    assert "go to jail for 5 days and are put to death" in told
    assert "costs you your life" in told

    held = Prisoner(
        citizen_id=c.id, theft_id="t", institution_id="i", since_tick=0, until_tick=DAY, to_die=True
    )
    sim.state.crime.prisoners.append(held)
    assert any("to be executed at" in line for line in about(sim, c))


# -- the run as a whole ------------------------------


def lawless(population: int = 24, seed: int = 4, share: float = 0.0) -> SimulationConfig:
    """People here steal a lot, and there is a ruler who may pass anything."""
    config = SimulationConfig(population=population, seed=seed)
    config.crime.enabled = config.crime.jail = config.crime.executions = True
    config.crime.baseline = 0.8
    config.minds = MindsConfig(model_share=share, wait=True)
    return config


def harsh_run(sim: Simulation, days: int = 6) -> None:
    """Both laws from the first day, and then let things take their course."""
    inst = council(sim)
    pass_law(sim, inst, "theft_jail", days=2)
    pass_law(sim, inst, "theft_death", after=2)
    sim.run(days * DAY)


def test_a_run_survives_being_saved_half_way() -> None:
    whole = Simulation.create(lawless())
    harsh_run(whole, days=3)
    assert whole.state.crime.stats.jailed > 0
    copy = Simulation.from_snapshot_json(whole.snapshot_json())
    whole.run(3 * DAY)
    copy.run(3 * DAY)
    assert copy.digest == whole.digest
    assert whole.invariant_violations == []


def test_a_run_with_model_minds_replays() -> None:
    original = Simulation.create(lawless(share=0.5), provider=Scripted(instant=True))
    records = recorded(original)
    harsh_run(original, days=4)
    assert original.state.crime.stats.convicted > 0
    again = Simulation.create(lawless(share=0.5), provider=ReplayCognitionProvider(records))
    harsh_run(again, days=4)
    assert again.digest == original.digest


SCRIPT = """
from test_punishment import harsh_run, lawless
from republic.simulation.engine import Simulation
sim = Simulation.create(lawless())
harsh_run(sim, days=4)
print(sim.digest)
"""


def test_the_hash_seed_makes_no_difference() -> None:
    here = os.path.dirname(__file__)  # noqa: PTH120
    digests = []
    for seed in ("1", "77"):
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": here}
        out = subprocess.run(
            [sys.executable, "-c", SCRIPT], capture_output=True, text=True, env=env, check=True
        )
        digests.append(out.stdout.strip())
    assert digests[0] == digests[1] and digests[0]


# -- what is shown ------------------------------


def test_views_of_prisoners() -> None:
    sim = harsh()
    theft, thief, _ = caught(sim, theft_jail={"days": 2})
    town = civic_overview(sim).crime
    assert town is not None and town.punishments == ["thieves go to jail for 2 days"]
    assert [(p.person.id, p.to_die, p.guilty) for p in town.prisoners] == [(thief.id, False, True)]
    seen = next(t for t in town.recent if t.id == theft.id)
    assert (seen.outcome, seen.jail_days) == ("jailed", 2)
    record = citizen_detail(sim, thief).crime
    assert record is not None and record.prisoner is not None
    assert (record.convictions, record.jail_terms) == (1, 1)
    assert sim.metrics["in_jail"] in (0.0, 1.0)
    json.dumps(town.model_dump(mode="json"))


@pytest.fixture
def client(tmp_path: object) -> Iterator[TestClient]:
    settings = Settings(
        database_url=f"sqlite:///{tmp_path}/t.db",
        run_migrations=False,
        default_theft=True,
        default_jail=True,
        _env_file=None,  # type: ignore[call-arg]
    )
    with TestClient(create_app(settings)) as c:
        yield c


def test_a_new_town_can_be_set_up_with_harsher_laws(client: TestClient) -> None:
    defaults = client.get("/api/new-town").json()
    assert (defaults["theft"], defaults["jail"], defaults["executions"]) == (True, True, False)
    body = {"population": 8, "start": False, "theft": True}
    for extra, allowed in (
        ({}, set()),
        ({"jail": True}, {"theft_jail"}),
        ({"jail": True, "executions": True}, {"theft_jail", "theft_death"}),
    ):
        town = client.post("/api/simulations", json={**body, **extra}).json()["id"]
        rules = client.get(f"/api/simulations/{town}/civics").json()["rule_types"]
        assert {"theft_jail", "theft_death"} & set(rules) == allowed


def test_the_preset_compares_punishments() -> None:
    fines, locked_up, executed = preset("crime_and_punishment").arms
    assert "crime.jail" not in fines.overrides
    assert locked_up.overrides["crime.jail"] and "crime.executions" not in locked_up.overrides
    assert executed.overrides["crime.executions"] is True


def test_lawbook_knows_what_applied_when() -> None:
    sim = harsh(notice_here=0.0)
    inst = council(sim)
    theft, _ = robbery(sim)
    assert lawbook.laws_against(sim, theft) is None and not lawbook.was_illegal(inst, theft)
    pass_law(sim, inst, "theft_jail", days=2)
    found = lawbook.laws_against(sim, theft)
    assert found is not None and list(found[1]) == ["theft_jail"]
    sim.cfg.crime.jail = False  # what the town no longer allows does not count
    assert lawbook.laws_against(sim, theft) is None


# -- after the first review ------------------------------


@pytest.mark.parametrize("laws", [{"theft_jail": {"days": 5}}, {"theft_death": {"after": 1}}])
def test_a_starving_thief_is_fed_on_the_way_to_jail(laws: dict[str, dict[str, int]]) -> None:
    sim = harsh(notice_here=0.0)
    inst = council(sim)
    give_money(sim, inst, 1000)
    for rule_type, params in laws.items():
        pass_law(sim, inst, rule_type, **params)
    theft, _ = robbery(sim)
    thief = sim.citizens[theft.thief_id]
    give(sim, thief, food=0, money=0)
    thief.needs.hunger = 90.0
    convince(sim, theft, thief.id, 5)
    assert justice.consider(sim, theft)
    place = jail.building(sim)
    assert place is not None and thief.location_id != place.id
    sim.step()
    assert sentence_of(sim, thief) is not None and inst.balance < 1000
    assert said(sim, EventType.LEFT_JAIL) == []
    assert thief.needs.hunger < 70  # they ate it at once
    assert check_invariants(sim) == []


def test_the_councils_own_food_goes_first() -> None:
    sim = harsh()
    _, thief, inst = caught(sim, theft_jail={"days": 2})
    farm = max(sim.state.businesses, key=lambda b: b.inventory.get(FOOD, 0))
    sim.ledger.move_resource(farm.id, inst.id, FOOD, 1, "deal")
    give(sim, thief, food=0)
    thief.needs.hunger = 60.0
    treasury = inst.balance
    sim.step()
    assert inst.inventory.get(FOOD, 0) == 0 and inst.balance == treasury
    assert sentence_of(sim, thief) is not None
    assert check_invariants(sim) == []


def retry(sim: Simulation, theft: Theft, new_id: str, tick: int | None = None) -> Theft:
    """The same thief is found guilty of another theft."""
    again = theft.model_copy(
        update={
            "id": new_id,
            "tick": theft.tick if tick is None else tick,
            "punished_id": None,
            "punished_tick": None,
            "fine": 0,
            "fine_paid": 0,
            "fine_transaction_seq": None,
            "jail_days": 0,
            "warned": False,
        }
    )
    sim.state.crime.thefts.append(again)
    convince(sim, again, theft.thief_id, 5)
    assert justice.consider(sim, again)
    return again


@pytest.mark.parametrize("jail_stays", [True, False])
def test_a_repealed_death_penalty_leaves_the_jail_term(jail_stays: bool) -> None:
    sim = harsh()
    theft, thief, inst = caught(sim, theft_jail={"days": 5}, theft_death={"after": 3})
    held = sentence_of(sim, thief)
    assert held is not None
    retry(sim, theft, "theft-2x")
    term = held.until_tick
    assert retry(sim, theft, "theft-3x").to_die and held.until_tick < term
    gone = ("theft_death",) if jail_stays else ("theft_death", "theft_jail")
    inst.laws = [law for law in inst.laws if law.rule_type not in gone]
    sim.step()
    assert (sentence_of(sim, thief) is not None) == jail_stays
    if jail_stays:
        assert not held.to_die and (held.until_tick, held.theft_id) == (term, "theft-2x")
        assert len(said(sim, EventType.EXECUTION_CALLED_OFF)) == 1
        until(sim, term + 1)
        assert sentence_of(sim, thief) is None and thief.alive


def test_nobody_has_a_child_with_someone_in_jail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(births, "fertile", lambda sim, c: True)
    sim = harsh()
    _, thief, _ = caught(sim, theft_jail={"days": 2})
    partner = next(
        c
        for c in adults(sim, 12)
        if c.id != thief.id and not c.children_ids and c.sex is not thief.sex  # a child needs both
    )
    thief.children_ids = []
    assert not births.could_have_a_child(sim, thief, partner)
    assert not births.could_have_a_child(sim, partner, thief)
    jail.release(sim, thief, "they had served their time")
    assert births.could_have_a_child(sim, thief, partner)


@pytest.mark.parametrize("old_ones", [True, False])
def test_the_council_decides_whether_old_convictions_count(old_ones: bool) -> None:
    sim = harsh()
    theft, thief, inst = caught(sim, theft_fine={"amount": 10, "to_victim": 0})
    retry(sim, theft, "theft-2x")
    sim.run(1)
    pass_law(sim, inst, "theft_death", after=3)
    if old_ones:
        pass_law(sim, inst, "old_convictions", count=1)
    for c in (thief, *(sim.citizens[i] for i in inst.member_ids)):
        for law in inst.laws:
            value = law.params[REGISTRY[law.rule_type].main_param]
            believe(
                c,
                f"law:{inst.id}:{law.rule_type}",
                value,
                KnowledgeSource.OBSERVATION,
                sim.clock.tick,
            )
    crime = decision_observation(sim, thief).crime
    assert crime is not None and crime.death_after == (1 if old_ones else 3)
    assert retry(sim, theft, "theft-3x", sim.clock.tick).to_die == old_ones
    assert thief.convictions == 3
    if not old_ones:
        # A new version of the law is no fresh start; two more make three.
        sim.run(1)
        pass_law(sim, inst, "theft_death", after=2)
        assert retry(sim, theft, "theft-4x", sim.clock.tick).to_die


def test_old_convictions_are_only_on_the_table_with_a_third_theft() -> None:
    assert "old_convictions" in civics.rule_types(harsh())
    assert "old_convictions" not in civics.rule_types(harsh(executions=False))
    sim = harsh()
    member = sim.citizens[council(sim).member_ids[0]]
    view = outlook(sim, member)
    rule = REGISTRY["old_convictions"]
    assert rule.options(view) == []
    assert rule.options(replace(view, believed_laws={"theft_death": 1})) == []
    assert rule.options(replace(view, believed_laws={"theft_death": 3})) == [{"count": 1}]
