"""Put a life story together from the facts at the end of a tick and the record.

`tell` queries the database and may run on any thread, also while a tick runs:
it uses the record only up to the tick the facts are from. Of the town itself it
reads nothing but names, which never change.
"""

from __future__ import annotations

from dataclasses import dataclass

from republic.events.models import EventType
from republic.persistence.repository import Repository
from republic.simulation.engine import Simulation
from republic.story.facts import StoryFacts
from republic.story.models import (
    ImportantPerson,
    MoneyTrail,
    StoryPersonRef,
    Timeline,
)
from republic.story.money import between_people, money_trail
from republic.story.people import close_people, with_money
from republic.story.timeline import RULES, timeline


@dataclass(frozen=True)
class Told:
    timeline: Timeline
    people: list[ImportantPerson]
    money: MoneyTrail
    # The first day on record, if what came before is lost (a branched town whose
    # source was taken back to an earlier day).
    record_from_day: int | None


def tell(repo: Repository, sim: Simulation, sim_id: str, facts: StoryFacts) -> Told:
    known = {t.person.id: t.person for t in facts.ties}

    def person(citizen_id: str) -> StoryPersonRef | None:
        if citizen_id in known:
            return known[citizen_id]
        c = sim.citizens.get(citizen_id)
        if c is None:
            return None  # a business or council
        alive = c.died_tick is None or c.died_tick >= facts.as_of_tick
        return StoryPersonRef(id=c.id, name=c.name, alive=alive)

    lineage = repo.lineage(sim_id, facts.next_event, facts.next_transaction)
    events = repo.life_events(lineage, facts.id, [t for t in RULES if t != EventType.DIED])
    people = close_people(facts, events)
    # A death names only who died. The deaths of others are part of this story
    # if they mattered, so look at all of them.
    deaths = repo.town_events(lineage, EventType.DIED.value)
    sums = repo.money_by_day(lineage, facts.id, facts.ticks_per_day)
    lost = lineage.lost_before
    return Told(
        timeline=timeline(
            facts,
            [*events, *deaths],
            person,
            {p.person.id: p.role for p in people},
            sim.clock.start_time,
            sim.clock.tick_minutes,
        ),
        people=with_money(people, facts.first_name, between_people(sums)),
        money=money_trail(facts, sums, sim.name_of),
        record_from_day=None if lost is None else lost // facts.ticks_per_day + 1,
    )
