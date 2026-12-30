"""The record of beliefs an experiment planted in someone's head.

The town does not know any of this: a planted belief is an ordinary belief (or
an ordinary dislike) to whoever holds it, and spreads, fades and is corrected
like any other. The record only watches. It says who heard it from whom, how
it changed on the way, and which decisions it had a part in.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

from republic.memory.models import Belief, BeliefValue


class PlantKind(StrEnum):
    FACT = "fact"  # something about a shop, a job or the woods
    OPINION = "opinion"  # what to think of somebody
    ACCUSATION = "accusation"  # that somebody stole


class Shift(BaseModel):
    """How much a planted belief changed the way someone sees another person."""

    affinity: float = 0.0
    trust: float = 0.0
    familiarity: float = 0.0


class Reached(BaseModel):
    """Someone who was told, whether or not they came to believe it."""

    tick: int  # when they first heard it
    told_by: str | None = None  # None: it was planted in them
    heard: int = 0  # how often they were told
    told: int = 0  # to how many people they passed it on, repeats included
    believed: bool = False  # whether they ever took it on
    hops: int = 0  # how many mouths it went through to convince them
    value: BeliefValue | None = None  # the version they (last) believed
    # What they thought before (None: nothing), to tell what the planted belief
    # changes in their decisions.
    before: Belief | None = None
    # The factors of their latest daily decisions as they would have been without
    # it, by kind of decision; only where it made a difference.
    otherwise: dict[str, dict[str, float]] = {}
    shifts: dict[str, Shift] = {}  # by the person they now see differently


class PlantedBelief(BaseModel):
    id: str
    kind: PlantKind
    label: str  # in words that fit every seed: "food price at the grocery x 2"
    text: str  # in this town's names: "that food costs 110 at Town Grocery"
    # The belief it is (`Belief.key`); for an opinion there is none.
    key: str | None
    about: str | None = None  # the person it is about
    value: BeliefValue  # what was planted
    planted_in: str
    tick: int
    reached: dict[str, Reached] = {}  # by citizen, in the order they heard it
    tellings: int = 0
    changed: int = 0  # tellings that came out differently from what the teller believed
    last_told_tick: int | None = None
    fined_id: str | None = None  # who the council punished over a planted accusation
    # Decisions it had a part in, by kind: one of the recorded factors would have
    # been different without it.
    entered: dict[str, int] = {}
    tipped: dict[str, int] = {}  # of those, how many would have gone another way
    shown: dict[str, int] = {}  # questions to a model that it changed the text of
