"""The people who mattered most to someone, and why.

A weight from recorded facts only: family and partners first, then how strongly
they feel about someone they know well, promises kept and broken, and the
strongest memory. Enemies count as much as friends.
"""

from __future__ import annotations

from collections.abc import Iterable

from republic.events.models import EventType
from republic.story.facts import OwnMemory, StoryFacts, Tie
from republic.story.models import ImportantPerson
from republic.story.timeline import RecordedEvent

MAX_PEOPLE = 8
MIN_WEIGHT = 0.35
ROLE_WEIGHT = {"partner": 3.0, "child": 2.5, "parent": 2.0, "former partner": 1.5, "family": 0.4}
KEPT_WEIGHT, BROKEN_WEIGHT, MOST_PROMISES = 0.03, 0.06, 15


def close_people(facts: StoryFacts, events: Iterable[RecordedEvent]) -> list[ImportantPerson]:
    """Most important first. Reasons about money are added by `with_money`."""
    met: dict[str, int] = {}
    partnered: dict[str, int] = {}
    for e in events:
        day = e.tick // facts.ticks_per_day + 1
        for other in e.actor_ids:
            if other == facts.id:
                continue
            if e.type == EventType.INTRODUCED:
                met.setdefault(other, day)
            elif e.type == EventType.PARTNERSHIP_FORMED:
                partnered.setdefault(other, day)
    found = []
    for tie in facts.ties:
        role = _role(facts, tie, partnered)
        memory = _strongest_memory(facts.memories, tie.person.id)
        weight = _weight(tie, role, memory)
        if weight < MIN_WEIGHT:
            continue
        found.append(
            ImportantPerson(
                person=tie.person,
                role=role,
                met_day=met.get(tie.person.id),
                affinity=round(tie.affinity, 3),
                trust=round(tie.trust, 3),
                their_affinity=None if tie.their_affinity is None else round(tie.their_affinity, 3),
                reasons=_reasons(facts, tie, role, partnered.get(tie.person.id)),
                remembered=memory.text if memory else None,
                weight=round(weight, 4),
            )
        )
    found.sort(key=lambda p: (-p.weight, p.person.id))
    return found[:MAX_PEOPLE]


def with_money(
    people: list[ImportantPerson], name: str, between: dict[str, tuple[int, int]]
) -> list[ImportantPerson]:
    """Adds what went between them and the citizen, whose first name is `name`."""
    for p in people:
        got, gave = between.get(p.person.id, (0, 0))
        if got:
            p.reasons.append(f"gave {name} {got:,} credits")
        if gave:
            p.reasons.append(f"got {gave:,} credits from {name}")
    return people


def _role(facts: StoryFacts, tie: Tie, partnered: dict[str, int]) -> str:
    other = tie.person.id
    if tie.former_partner and facts.partner_id != other:
        return "former partner"
    # A partnership that ends with a death is not a separation: they stay partners.
    if facts.partner_id == other or other in partnered:
        return "partner"
    if any(p.id == other for p in facts.children):
        return "child"
    if any(p.id == other for p in facts.parents):
        return "parent"
    return tie.label


def _weight(tie: Tie, role: str, memory: OwnMemory | None) -> float:
    kept, broken = min(tie.promises_kept, MOST_PROMISES), min(tie.promises_broken, MOST_PROMISES)
    return (
        ROLE_WEIGHT.get(role, 0.0)
        + abs(tie.affinity) * tie.familiarity
        + 0.5 * tie.attachment
        + KEPT_WEIGHT * kept
        + BROKEN_WEIGHT * broken
        + (0.3 * abs(memory.emotion) * memory.importance if memory else 0.0)
    )


def _strongest_memory(memories: list[OwnMemory], other_id: str) -> OwnMemory | None:
    about = [m for m in memories if other_id in m.others and m.emotion]
    # max() keeps the first of equals, and memories are stored in order.
    return max(about, key=lambda m: abs(m.emotion) * m.importance, default=None)


def _reasons(facts: StoryFacts, tie: Tie, role: str, partners_since: int | None) -> list[str]:
    reasons = []
    if role in ("partner", "former partner") and partners_since is not None:
        reasons.append(f"partners from day {partners_since}")
    if tie.times_talked:
        reasons.append(f"talked {tie.times_talked:,} time{'s' if tie.times_talked != 1 else ''}")
    for did, times in (("kept", tie.promises_kept), ("broke", tie.promises_broken)):
        if times:
            promises = "promise" if times == 1 else "promises"
            reasons.append(f"{did} {times} {promises} to {facts.first_name}")
    return reasons
