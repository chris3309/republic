"""The important moments of a life, picked from the event log.

A citizen is part of hundreds of events a day: meals, small talk, sleep. `RULES`
lists the kinds that belong in a life story, with a weight for how much each
changes a life. Everything from `TURNING_POINT` up is told. Things that keep
happening (promises to the same person, meals gone without) are told once, with
how often. What is left is told by weight as far as there is room.

A new mechanic adds its events to the story by adding a rule. The words are those
of the event log: nothing here makes anything up.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from republic.agents.citizen import GoalKind
from republic.agents.goals import LONG_TERM
from republic.events.models import EventType
from republic.story.facts import StoryFacts
from republic.story.models import Moment, MomentKind, StoryPersonRef, Timeline

TURNING_POINT = 0.7
MAX_MOMENTS = 60
# Of the smaller moments, at most this many of each kind.
MAX_SMALL = 8


class RecordedEvent(Protocol):
    """An event as the log or the database has it.

    Python note: a Protocol is like a TypeScript interface: anything with these
    attributes fits, without saying so. They are properties so that read-only
    and more specific types fit too.
    """

    @property
    def seq(self) -> int: ...
    @property
    def tick(self) -> int: ...
    @property
    def type(self) -> str: ...
    @property
    def message(self) -> str: ...
    @property
    def actor_ids(self) -> list[str]: ...
    @property
    def data(self) -> dict[str, Any]: ...


@dataclass(frozen=True)
class Rule:
    kind: MomentKind
    weight: float
    # For those in it who are not named first, if it means less to them.
    aside: float | None = None
    # Told once for everything with the same type and `together` key.
    together: Callable[[RecordedEvent], str] | None = None


def _all(e: RecordedEvent) -> str:
    return ""


def _same_people(e: RecordedEvent) -> str:
    return "|".join(e.actor_ids)  # in order: who did it to whom


def _same_goal(e: RecordedEvent) -> str:
    return str(e.data.get("goal"))


def _same_business(e: RecordedEvent) -> str:
    return str(e.data.get("business_id"))


RULES: dict[str, Rule] = {
    EventType.NEWCOMER: Rule("beginning", 1.0),
    # Family and friends.
    EventType.BIRTH: Rule("family", 0.95),
    EventType.CAME_OF_AGE: Rule("family", 0.8, aside=0.5),
    EventType.LIFE_STAGE_CHANGED: Rule("family", 0.5),
    EventType.PARTNERSHIP_FORMED: Rule("family", 0.95),
    EventType.PARTNERSHIP_ENDED: Rule("family", 0.9),
    EventType.PARTNERSHIP_DECLINED: Rule("family", 0.55, together=_same_people),
    EventType.CHILD_EXPECTED: Rule("family", 0.6),
    EventType.INHERITED: Rule("family", 0.75),
    # Work and business. A bankruptcy also has a `venture_failed` event, which
    # says the same as `business_closed`.
    EventType.HIRED: Rule("work", 0.75),
    EventType.QUIT_JOB: Rule("work", 0.7),
    EventType.FIRED: Rule("work", 0.75),
    EventType.LAID_OFF: Rule("work", 0.75),
    EventType.WAGES_UNPAID: Rule("work", 0.5, together=_same_business),
    EventType.APPLICATION_REJECTED: Rule("work", 0.35, together=_same_business),
    EventType.BUSINESS_FOUNDED: Rule("business", 0.95),
    EventType.BUSINESS_CLOSED: Rule("business", 0.85),
    EventType.BUSINESS_INHERITED: Rule("business", 0.8),
    # Home.
    EventType.MOVED_HOME: Rule("home", 0.7, aside=0.5),
    EventType.LEASE_SIGNED: Rule("home", 0.55),
    EventType.HOUSE_SOLD: Rule("home", 0.8),
    EventType.EVICTED: Rule("home", 0.8),
    EventType.BECAME_HOMELESS: Rule("home", 0.9),
    EventType.RENT_MISSED: Rule("home", 0.45, together=_same_people),
    # The council.
    EventType.DRIVE_STARTED: Rule("council", 0.6),
    EventType.INSTITUTION_FOUNDED: Rule("council", 0.9),
    EventType.MEMBER_JOINED: Rule("council", 0.55),
    EventType.MEMBER_LEFT: Rule("council", 0.55),
    EventType.LEADER_ELECTED: Rule("council", 0.85, together=_all),
    EventType.LAW_ENACTED: Rule("council", 0.7),
    EventType.LAW_REPEALED: Rule("council", 0.6),
    EventType.PROPOSAL_REJECTED: Rule("council", 0.4),
    # Dealings with others.
    EventType.PROMISE_BROKEN: Rule("promise", 0.6, together=_same_people),
    EventType.PROMISE_KEPT: Rule("promise", 0.4, together=_same_people),
    EventType.FOOD_SHARED: Rule("kindness", 0.45, together=_same_people),
    # Theft: what they did, what was done to them, and what came of it.
    EventType.THEFT: Rule("crime", 0.6, together=_same_people),
    EventType.THEFT_SEEN: Rule("crime", 0.5, together=_same_people),
    EventType.THEFT_DISCOVERED: Rule("crime", 0.4, together=_same_people),
    EventType.THEFT_PUNISHED: Rule("crime", 0.85, aside=0.6),
    EventType.THEFT_FORGIVEN: Rule("crime", 0.75),
    EventType.THEFT_WARNED: Rule("crime", 0.7, aside=0.45),
    EventType.LEFT_JAIL: Rule("crime", 0.8),
    EventType.EXECUTION_CALLED_OFF: Rule("crime", 0.9),
    EventType.GUARD_HIRED: Rule("work", 0.75),
    EventType.GUARD_LEFT: Rule("work", 0.6),
    # Goals and lessons.
    EventType.GOAL_ACHIEVED: Rule("goal", 0.4, together=_same_goal),
    EventType.GOAL_ABANDONED: Rule("goal", 0.3, together=_same_goal),
    EventType.REFLECTED: Rule("lesson", 0.3),
    # Advice that changed someone's mind: more of a moment for the one told.
    EventType.ADVICE_TAKEN: Rule("lesson", 0.2, aside=0.3),
    # Bad times.
    EventType.STARVING: Rule("hardship", 0.75, together=_all),
    EventType.COLLAPSED: Rule("hardship", 0.6, together=_all),
    EventType.FELL_ILL: Rule("hardship", 0.7),
    EventType.RECOVERED: Rule("hardship", 0.4),
    EventType.DIED: Rule("death", 1.0),
    # Only told for people who came to matter (see `timeline`).
    EventType.INTRODUCED: Rule("friendship", 0.5),
}
# Reaching or giving up a goal of this kind is worth more.
BIG_GOALS = tuple(kind.value for kind in GoalKind if kind in LONG_TERM)
BIG_GOAL_BONUS = 0.35
# A lesson they still hold matters more than one they have moved on from.
HELD_BONUS = 0.35


def timeline(
    facts: StoryFacts,
    events: Iterable[RecordedEvent],
    names: Callable[[str], StoryPersonRef | None],
    mattered: dict[str, str],
    start: datetime,
    tick_minutes: int,
) -> Timeline:
    """`mattered`: the people close to them, by id, with what they were to them."""
    tpd, name = facts.ticks_per_day, f"{facts.first_name} {facts.last_name}"
    held = [x.text for x in facts.lessons]
    memories = {m.event_seq: m.text for m in facts.memories if m.event_seq is not None}
    told: dict[str, Moment] = {}  # by what is told together, or the event's own number
    for e in sorted(events, key=lambda e: e.seq):
        weight = _weight(e, facts.id, mattered, held)
        if weight <= 0:
            continue
        rule = RULES[e.type]
        group = f"{e.type}:{rule.together(e)}" if rule.together else str(e.seq)
        day = e.tick // tpd + 1
        earlier = told.get(group)
        if earlier is not None:
            earlier.times += 1
            earlier.until_day = day
            earlier.weight = round(min(1.0, earlier.weight + 0.01), 4)
            continue
        others = [names(a) for a in dict.fromkeys(e.actor_ids) if a != facts.id]
        told[group] = Moment(
            seq=e.seq,
            tick=e.tick,
            day=day,
            time=(start + timedelta(minutes=e.tick * tick_minutes)).isoformat(),
            kind="beginning" if e.type == EventType.BIRTH and _leads(e, facts.id) else rule.kind,
            text=e.message,
            people=[p for p in others if p is not None],
            remembered=_own_words(memories.get(e.seq), e.message, name),
            weight=weight,
        )
    moments = [*_founding(facts, start), *told.values()]
    chosen = _choose(moments)
    return Timeline(
        moments=chosen, left_out=sum(m.times for m in moments) - sum(m.times for m in chosen)
    )


def _own_words(memory: str | None, message: str, name: str) -> str | None:
    """A memory of the event, unless it only says the same with "I" for the name."""
    if memory is None or memory.removesuffix(".") in message.replace(name, "I"):
        return None
    return memory


def _founding(facts: StoryFacts, start: datetime) -> list[Moment]:
    """Founders have no birth on record: their story begins with the town's."""
    if facts.founder_age is None:
        return []
    return [
        Moment(
            seq=-1,
            tick=0,
            day=1,
            time=start.isoformat(),
            kind="beginning",
            text=f"{facts.first_name} {facts.last_name} was one of the founders of the town, "
            f"aged {facts.founder_age}.",
            weight=1.0,
        )
    ]


def _leads(e: RecordedEvent, citizen_id: str) -> bool:
    return bool(e.actor_ids) and e.actor_ids[0] == citizen_id


def _weight(e: RecordedEvent, citizen_id: str, mattered: dict[str, str], held: list[str]) -> float:
    """How much an event matters to this citizen's story; 0 leaves it out."""
    rule = RULES.get(e.type)
    if rule is None:
        return 0.0
    if e.type == EventType.DIED:
        if _leads(e, citizen_id):
            return rule.weight
        role = mattered.get(e.actor_ids[0]) if e.actor_ids else None
        if role is None:
            return 0.0
        return 0.98 if role in ("partner", "child") else 0.75
    if e.type == EventType.INTRODUCED:
        return rule.weight if any(a in mattered for a in e.actor_ids if a != citizen_id) else 0.0
    if e.type == EventType.LAID_OFF and e.data.get("reason") == "deceased":
        return 0.0  # bookkeeping: they had died
    weight = rule.weight
    if rule.aside is not None and not _leads(e, citizen_id):
        weight = rule.aside
    if e.data.get("goal") in BIG_GOALS:
        weight += BIG_GOAL_BONUS
    if e.type == EventType.REFLECTED and any(text in e.message for text in held):
        weight += HELD_BONUS
    return round(weight, 4)


def _choose(moments: list[Moment]) -> list[Moment]:
    chosen: list[Moment] = []
    small: dict[str, int] = {}
    for m in sorted(moments, key=lambda m: (-m.weight, m.seq)):
        if len(chosen) >= MAX_MOMENTS:
            break
        if m.weight < TURNING_POINT:
            if small.get(m.kind, 0) >= MAX_SMALL:
                continue
            small[m.kind] = small.get(m.kind, 0) + 1
        else:
            m.turning_point = True
        chosen.append(m)
    return sorted(chosen, key=lambda m: (m.tick, m.seq))
