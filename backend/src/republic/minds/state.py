"""What the queue of questions keeps in the world state (and in snapshots)."""

from __future__ import annotations

from pydantic import BaseModel, JsonValue

from republic.cognition.mind import MindRequest, Pick


class Waiting(BaseModel):
    """A question that has not been settled yet."""

    no: int
    request: MindRequest
    priority: int
    deadline_tick: int
    # The rules' choice has been carried out already; an answer can only revise it.
    standing: bool
    # With the provider or waiting for a place there. False for questions that
    # are settled without an answer (an earlier one serves, no budget, no room).
    sent: bool = False
    reserve: int = 0  # micro-USD put aside for the call
    # The same question in the same situation has the same key (see `CachedAnswer`).
    same_as: str | None
    data: dict[str, JsonValue] = {}


class CachedAnswer(BaseModel):
    """A model's answer, reused for the same question for a while."""

    tick: int
    picks: list[Pick]
    why: str


class KindStats(BaseModel):
    """How the questions of one kind were settled, over the whole run."""

    asked: int = 0
    calls: int = 0  # questions that went to a model
    model: int = 0
    cache: int = 0
    fallback: dict[str, int] = {}  # by reason
    latency_ms: int = 0  # of all answered calls together


class MindsState(BaseModel):
    next_no: int = 0
    waiting: list[Waiting] = []  # oldest first
    cache: dict[str, CachedAnswer] = {}
    kinds: dict[str, KindStats] = {}
    calls_today: dict[str, int] = {}  # by kind, the whole town
    day_began: int = 0  # the tick `calls_today` counts from
    # Lines model minds said in conversation, and how many a model wrote.
    lines: int = 0
    lines_by_model: int = 0
