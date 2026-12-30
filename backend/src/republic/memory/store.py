"""Operations on a citizen's memories and beliefs.

Retrieval score (higher = more likely to come to mind)::

    score = 0.35 * recency + 0.30 * importance + 0.20 * |emotion|
          + 0.25 * relevance + 0.15 * relationship_context

where recency decays exponentially with age (half-life two days), relevance is
the share of query tags the memory carries, and relationship context is 1 when
the memory involves a citizen the query is about.

Forgetting: once a day every memory loses confidence in proportion to how
unimportant it is. Memories whose retention (confidence x weight) falls below
the threshold are forgotten, and if the store is over capacity the least
retained memories go first.
"""

from __future__ import annotations

import math

from republic.agents.citizen import Citizen
from republic.memory.models import Belief, BeliefValue, KnowledgeSource, Memory, MemoryKind
from republic.simulation.config import MemoryConfig

HALF_LIFE_TICKS = 192  # two days at 15-minute ticks


def remember(
    citizen: Citizen,
    tick: int,
    kind: MemoryKind,
    description: str,
    importance: float,
    emotion: float,
    source: KnowledgeSource,
    *,
    event_seq: int | None = None,
    others: list[str] | None = None,
    tags: list[str] | None = None,
    source_citizen_id: str | None = None,
    confidence: float = 1.0,
    capacity: int = 80,
) -> Memory:
    memory = Memory(
        id=f"{citizen.id[:8]}-{citizen.next_memory_id}",
        owner_id=citizen.id,
        tick=tick,
        event_seq=event_seq,
        kind=kind,
        description=description,
        importance=max(0.0, min(1.0, importance)),
        emotional_significance=max(-1.0, min(1.0, emotion)),
        confidence=max(0.0, min(1.0, confidence)),
        source=source,
        source_citizen_id=source_citizen_id,
        associated_citizen_ids=others or [],
        tags=tags or [],
    )
    citizen.next_memory_id += 1
    citizen.memories.append(memory)
    if len(citizen.memories) > capacity:
        _evict(citizen, tick, capacity)
    return memory


def _retention(memory: Memory, tick: int) -> float:
    age = max(0, tick - memory.tick)
    recency = math.pow(0.5, age / (HALF_LIFE_TICKS * 4))
    weight = 0.5 * memory.importance + 0.3 * abs(memory.emotional_significance) + 0.2 * recency
    return memory.confidence * weight


def _evict(citizen: Citizen, tick: int, capacity: int) -> None:
    ranked = sorted(
        range(len(citizen.memories)),
        key=lambda i: (_retention(citizen.memories[i], tick), citizen.memories[i].tick),
    )
    drop = set(ranked[: len(citizen.memories) - capacity])  # ints: never iterated
    citizen.memories = [m for i, m in enumerate(citizen.memories) if i not in drop]


def daily_forgetting(citizen: Citizen, tick: int, cfg: MemoryConfig) -> int:
    """Fade memories and forget the weakest. Returns how many were forgotten."""
    kept: list[Memory] = []
    forgotten = 0
    for m in citizen.memories:
        m.confidence = max(0.0, m.confidence - cfg.daily_confidence_decay * (1.0 - m.importance))
        if _retention(m, tick) < cfg.forget_threshold and m.kind != MemoryKind.LIFE_EVENT:
            forgotten += 1
            continue
        kept.append(m)
    citizen.memories = kept
    if len(citizen.memories) > cfg.capacity:
        before = len(citizen.memories)
        _evict(citizen, tick, cfg.capacity)
        forgotten += before - len(citizen.memories)
    return forgotten


def retrieve(
    citizen: Citizen,
    tick: int,
    k: int = 5,
    tags: list[str] | None = None,
    about: str | None = None,
    leave_out: MemoryKind | None = None,
) -> list[Memory]:
    query = tags or []

    def score(m: Memory) -> float:
        age = max(0, tick - m.tick)
        recency = math.exp(-age * math.log(2) / HALF_LIFE_TICKS)
        relevance = (sum(1 for t in query if t in m.tags) / len(query)) if query else 0.0
        social = 1.0 if about is not None and about in m.associated_citizen_ids else 0.0
        return (
            0.35 * recency
            + 0.30 * m.importance
            + 0.20 * abs(m.emotional_significance)
            + 0.25 * relevance
            + 0.15 * social
        ) * (0.5 + 0.5 * m.confidence)

    memories = [m for m in citizen.memories if m.kind != leave_out]
    ranked = sorted(memories, key=lambda m: (-score(m), -m.tick, m.id))
    return ranked[:k]


def believe(
    citizen: Citizen,
    key: str,
    value: BeliefValue,
    source: KnowledgeSource,
    tick: int,
    *,
    confidence: float = 1.0,
    source_citizen_id: str | None = None,
    origin_tick: int | None = None,
    hops: int = 0,
    planted: str | None = None,
) -> bool:
    """Set a belief. Returns True if the believed value changed.

    Second-hand information does not overwrite fresher first-hand knowledge.
    """
    origin = tick if origin_tick is None else origin_tick
    existing = citizen.beliefs.get(key)
    if existing is not None and source in (KnowledgeSource.HEARSAY, KnowledgeSource.NOTICE_BOARD):
        fresher = existing.origin_tick > origin
        more_sure = existing.origin_tick == origin and existing.confidence >= confidence
        if fresher or more_sure:
            return False
    changed = existing is None or existing.value != value
    if existing is not None and not changed and existing.source == source:
        # Same fact re-confirmed: refresh timestamps without rebuilding the model.
        existing.learned_tick = tick
        existing.origin_tick = max(existing.origin_tick, origin)
        existing.confidence = max(existing.confidence, min(1.0, confidence))
        return False
    citizen.beliefs[key] = Belief(
        key=key,
        value=value,
        confidence=max(0.0, min(1.0, confidence)),
        source=source,
        source_citizen_id=source_citizen_id,
        learned_tick=tick,
        origin_tick=origin,
        hops=hops,
        planted=planted,
    )
    return changed


def belief_value(citizen: Citizen, key: str) -> BeliefValue | None:
    b = citizen.beliefs.get(key)
    return None if b is None else b.value


def belief_int(citizen: Citizen, key: str, default: int = 0) -> int:
    b = citizen.beliefs.get(key)
    if b is None or isinstance(b.value, str):
        return default
    return int(b.value)
