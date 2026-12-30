"""Subjective knowledge: memories and beliefs.

Objective facts live in the world state. What a citizen *knows* lives here and
can be wrong, stale or forgotten.

- A `Memory` is a recollection of something that happened (episodic, social,
  a promise, a grievance...). Memories fade and can be forgotten.
- A `Belief` is a current working assumption about the world, keyed by a
  short string such as ``"price:food:biz-grocery"``. Beliefs carry
  provenance (who or what told the citizen) and a confidence.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field


class MemoryKind(StrEnum):
    EPISODIC = "episodic"
    SEMANTIC = "semantic"
    SOCIAL = "social"
    LIFE_EVENT = "life_event"
    OBSERVATION = "observation"
    CONVERSATION = "conversation"
    PROMISE = "promise"
    GRIEVANCE = "grievance"
    ACHIEVEMENT = "achievement"


class KnowledgeSource(StrEnum):
    OBSERVATION = "observation"  # saw it directly
    EXPERIENCE = "experience"  # it happened to them
    HEARSAY = "hearsay"  # another citizen told them
    NOTICE_BOARD = "notice_board"  # the town square notice board
    INNATE = "innate"  # known from the start (own home, employer...)


class Memory(BaseModel):
    id: str
    owner_id: str
    tick: int
    event_seq: int | None = None
    kind: MemoryKind
    description: str
    importance: float = Field(ge=0.0, le=1.0)
    emotional_significance: float = Field(ge=-1.0, le=1.0)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    source: KnowledgeSource
    source_citizen_id: str | None = None
    associated_citizen_ids: list[str] = []
    tags: list[str] = []
    # Reserved for semantic retrieval; None until embeddings are introduced.
    embedding: list[float] | None = None


BeliefValue = int | float | bool | str


class Belief(BaseModel):
    key: str
    value: BeliefValue
    confidence: float = Field(ge=0.0, le=1.0)
    source: KnowledgeSource
    source_citizen_id: str | None = None
    learned_tick: int
    # Where the information originally came from, for provenance chains.
    origin_tick: int
    hops: int = 0
    # Set if an experiment planted this belief in someone (rumours/): its id
    # there. Travels with every retelling. Nothing in the town ever reads it.
    planted: str | None = None
