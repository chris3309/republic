"""The kinds of decisions a model mind makes.

A new mechanic adds a kind by writing the question and what to do with the
answer, and registering both:

    register(DecisionKind(name="child", ..., ask=_ask, carry_out=_carry_out))

`ask` builds the question from what the citizen knows: its options must all be
things the engine would allow. `carry_out` does what was chosen. The world may
have moved on since the question was asked, so it checks again and returns
False if the choice is no longer possible.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum
from typing import TYPE_CHECKING

from pydantic import JsonValue

from republic.agents.citizen import Citizen
from republic.cognition.mind import AnswerForm, Pick
from republic.minds.models import DecidedBy

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

# What `ask` and `carry_out` need to know about the case (saved with the question).
Data = dict[str, JsonValue]


class Priority(IntEnum):
    """Lower comes first. When too much is waiting, the highest goes to the rules."""

    CRISIS = 0
    LIFE = 1
    PLAN = 2
    REFLECTION = 3
    DIALOGUE = 4  # spoken lines (agents/conversation.py); never queued


@dataclass(frozen=True, slots=True)
class Option:
    key: str
    text: str


@dataclass(frozen=True, slots=True)
class Question:
    text: str
    options: list[Option]
    # Exact facts ("You have 40 credits") are shown to the model but leave the
    # situation the same; considerations ("money is tight") are what makes two
    # situations differ (see `MindsConfig.cache_ticks`).
    facts: list[str] = field(default_factory=list)
    considerations: list[str] = field(default_factory=list)
    # What it is about, if the options do not say so: also part of the situation.
    topic: str = ""


@dataclass(frozen=True, slots=True)
class Verdict:
    """How a question was settled."""

    picks: list[Pick]
    by: DecidedBy
    why: str = ""  # untrusted

    @property
    def choice(self) -> str:
        return self.picks[0].key if self.picks else ""


@dataclass(frozen=True, slots=True)
class DecisionKind:
    name: str
    label: str  # shown in the UI, e.g. "Having a child"
    priority: Priority
    # Calls a day, unless `minds.budgets` says otherwise.
    per_mind: int
    per_town: int
    ask: Callable[[Simulation, Citizen, Data], Question | None]
    carry_out: Callable[[Simulation, Citizen, Verdict, Data], bool]
    form: AnswerForm = AnswerForm.CHOICE
    most: int = 1  # options an answer may name
    reuse: bool = True  # whether an answer may serve again (the situation cache)


REGISTRY: dict[str, DecisionKind] = {}


def register(kind: DecisionKind) -> DecisionKind:
    if kind.name in REGISTRY:
        raise ValueError(f"decision kind {kind.name!r} is registered twice")
    REGISTRY[kind.name] = kind
    return kind
