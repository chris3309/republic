"""What the town knows about a citizen right now, for their life story.

Taken between two ticks and kept like the other views (api/finished_views.py).
The rest of the story comes from the recorded history.
"""

from __future__ import annotations

from pydantic import BaseModel

from republic.agents.citizen import Appearance, Citizen, Sex
from republic.agents.insight_choices import confidence
from republic.minds.models import Mind
from republic.simulation.engine import Simulation
from republic.story.models import Lesson, StoryGoal, StoryPersonRef

# Lessons shown, and how sure they have to be of one.
MAX_LESSONS = 6
CLEAR = 0.2


class Tie(BaseModel):
    """Someone they know, seen from their side."""

    person: StoryPersonRef
    label: str
    familiarity: float
    affinity: float
    trust: float
    attachment: float
    former_partner: bool
    their_affinity: float | None
    times_talked: int
    promises_kept: int  # to them, by the other
    promises_broken: int


class OwnMemory(BaseModel):
    text: str
    event_seq: int | None
    emotion: float
    importance: float
    others: list[str]


class StoryFacts(BaseModel):
    """`as_of_tick` ticks were finished; the record up to then goes with it."""

    as_of_tick: int
    ticks_per_day: int
    next_event: int  # numbers the next event and transaction will get
    next_transaction: int
    id: str
    first_name: str
    last_name: str
    age: int
    sex: Sex
    life_stage: str
    appearance: Appearance
    mind: Mind
    biography: str
    occupation: str
    home_name: str
    alive: bool
    died_tick: int | None
    # For founders: their age when the town began. None for those born in it.
    founder_age: int | None
    balance: int
    partner_id: str | None
    parents: list[StoryPersonRef]
    children: list[StoryPersonRef]
    ties: list[Tie]
    memories: list[OwnMemory]
    lessons: list[Lesson]
    goals: list[StoryGoal]


def story_facts(sim: Simulation, c: Citizen) -> StoryFacts:
    from republic.api.views import occupation  # avoid an import cycle

    tpd = sim.clock.ticks_per_day
    return StoryFacts(
        as_of_tick=sim.clock.tick,
        ticks_per_day=tpd,
        next_event=sim.log.next_seq,
        next_transaction=sim.ledger.totals.next_seq,
        id=c.id,
        first_name=c.first_name,
        last_name=c.last_name,
        age=c.age,
        sex=c.sex.value,
        life_stage=c.life_stage.value,
        appearance=c.appearance,
        mind=c.mind,
        biography=c.biography,
        occupation=occupation(sim, c),
        home_name=sim.locations[c.home_id].name,
        alive=c.alive,
        died_tick=c.died_tick,
        founder_age=_founder_age(sim, c),
        balance=c.balance,
        partner_id=c.partner_id,
        parents=_people(sim, c.parent_ids),
        children=_people(sim, c.children_ids),
        ties=_ties(sim, c),
        memories=[
            OwnMemory(
                text=m.description,
                event_seq=m.event_seq,
                emotion=m.emotional_significance,
                importance=m.importance,
                others=m.associated_citizen_ids,
            )
            for m in c.memories
        ],
        lessons=_lessons(sim, c),
        goals=[
            StoryGoal(
                description=g.description,
                progress=round(g.progress, 3),
                since_day=g.adopted_tick // tpd + 1,
            )
            for g in c.goals
        ],
    )


def _people(sim: Simulation, ids: list[str]) -> list[StoryPersonRef]:
    # Python note: `:=` assigns and gives the value, so each citizen is looked up once.
    return [
        StoryPersonRef(id=c.id, name=c.name, alive=c.alive)
        for i in ids
        if (c := sim.citizens.get(i)) is not None
    ]


def _founder_age(sim: Simulation, c: Citizen) -> int | None:
    if c.generation != 0 or c.arrived_tick is not None:
        return None
    if c.birth_tick is None:
        return c.age
    # Founders were born before tick 0, so their birth tick is negative.
    return max(0, -c.birth_tick // sim.cfg.ticks_per_year)


def _ties(sim: Simulation, c: Citizen) -> list[Tie]:
    ties = []
    for rel in c.relationships.values():
        other = sim.citizens.get(rel.target_id)
        if other is None:
            continue
        back = other.relationships.get(c.id)
        ties.append(
            Tie(
                person=StoryPersonRef(id=other.id, name=other.name, alive=other.alive),
                label=rel.label,
                familiarity=rel.familiarity,
                affinity=rel.affinity,
                trust=rel.trust,
                attachment=rel.attachment,
                former_partner=rel.former_partner,
                their_affinity=back.affinity if back else None,
                times_talked=rel.interactions,
                promises_kept=rel.promises_kept,
                promises_broken=rel.promises_broken,
            )
        )
    return ties


def _lessons(sim: Simulation, c: Citizen) -> list[Lesson]:
    """What experience taught them, with what weighs most on their choices first."""
    found = [
        Lesson(
            text=i.text,
            own_words=i.own_words,
            value=i.value,
            confidence=round(confidence(i, sim.cfg.reflection), 4),
            times=i.times,
            since_day=i.formed_tick // sim.clock.ticks_per_day + 1,
        )
        for i in c.insights.values()
    ]
    clear = [x for x in found if abs(x.value) * x.confidence >= CLEAR]
    clear.sort(key=lambda x: (-abs(x.value) * x.confidence, x.text))
    return clear[:MAX_LESSONS]
