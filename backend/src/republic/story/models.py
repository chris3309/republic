"""What a citizen's life story consists of. Mirrored by frontend/src/lib/types.ts."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

MomentKind = Literal[
    "beginning",
    "death",
    "family",
    "friendship",
    "home",
    "work",
    "business",
    "council",
    "promise",
    "crime",
    "goal",
    "lesson",
    "hardship",
    "kindness",
]


class StoryPersonRef(BaseModel):
    id: str
    name: str
    alive: bool


class Moment(BaseModel):
    """Something that happened to them, in the words of the event log."""

    seq: int  # of the event; -1 for the founding of the town, which has none
    tick: int
    day: int  # 1 is the first day
    time: str
    kind: MomentKind
    text: str
    people: list[StoryPersonRef] = []  # others who were part of it
    # The same thing happened more often: how many times in all, and until when.
    times: int = 1
    until_day: int | None = None
    # How they remember it, if they still do (their own memory of this event).
    remembered: str | None = None
    # How much it matters to the story, 0..1 (story/timeline.py).
    weight: float
    turning_point: bool = False  # always told, however much else there is


class Timeline(BaseModel):
    moments: list[Moment]  # oldest first
    left_out: int  # smaller moments there was no room for


class ImportantPerson(BaseModel):
    """Someone who mattered to them, and why, by the numbers."""

    person: StoryPersonRef
    role: str  # "partner", "child", "friend", "rival"...
    met_day: int | None  # None if they knew each other from the start, or it is not on record
    affinity: float  # how they feel about them, -1..1
    trust: float  # 0..1
    their_affinity: float | None  # how the other feels about them
    reasons: list[str]
    remembered: str | None = None  # their strongest memory of this person
    weight: float


class MoneyParty(BaseModel):
    id: str
    name: str
    amount: int


class MoneyFlow(BaseModel):
    """All money that came in, or went out, for one reason."""

    reason: str  # the ledger's name for it
    label: str
    amount: int
    times: int
    first_day: int
    last_day: int
    parties: list[MoneyParty]  # who it came from or went to, most first


class DayBalance(BaseModel):
    day: int
    balance: int  # when the day ended


class MoneyTrail(BaseModel):
    """Every credit they ever had: `before + total_in - total_out == balance`."""

    balance: int
    total_in: int
    total_out: int
    # What they had when the record begins. 0 unless part of the record is lost.
    before: int
    came_from: list[MoneyFlow]  # most first
    went_to: list[MoneyFlow]
    savings: list[DayBalance]


class Lesson(BaseModel):
    text: str
    own_words: bool  # worded by their model mind, not by the engine
    value: float  # -1 (goes badly) .. 1 (goes well)
    confidence: float
    times: int
    since_day: int


class StoryGoal(BaseModel):
    description: str
    progress: float
    since_day: int


class Summary(BaseModel):
    """A short biography, written from the timeline alone."""

    text: str
    written_by: str  # the provider, e.g. "ollama:llama3.2:3b"; "mock" for the template
    tick: int
    day: int
    # Nothing has been added to the timeline since.
    up_to_date: bool
