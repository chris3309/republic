"""What people believe about who stole, and what it does to the accused.

An accusation is an ordinary belief, `theft:<id>`, whose value is the citizen
they think did it. It starts with a witness or a victim's suspicion and spreads
in conversation, less certain with every hop, and now and then a retelling
names somebody else who was there. Consequences follow the belief, not the
truth: whoever is named loses trust and affection in the believer's eyes, and
gets most of it back if the believer comes to think it was someone else.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.agreements.keeping import is_immune
from republic.crime.models import Theft
from republic.crime.record import PUNISHED_KEYS, THEFT_KEY, describe_belief, goods, theft_by_id
from republic.events.models import EventType
from republic.memory.models import Belief, KnowledgeSource, MemoryKind
from republic.memory.store import belief_value, believe, remember
from republic.rumours import tracking

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

PER_HOP = 0.85  # what is left of the teller's certainty
SET_RIGHT = 0.8  # how much of the lost standing comes back when they were wrong
MOST_TOLD = 2  # thefts someone brings up in one conversation


def _clamp(x: float, low: float, high: float) -> float:
    return max(low, min(high, x))


def _weight(sim: Simulation, c: Citizen, theft: Theft) -> float:
    """How much this theft concerns them."""
    if c.id == theft.victim_id:
        return 1.5
    biz = sim.businesses.get(theft.victim_id)
    if biz is not None:
        return 1.5 if biz.owner_id == c.id else 0.8
    rel = c.relationships.get(theft.victim_id)
    return 1.0 + 0.4 * max(0.0, rel.affinity) if rel is not None else 1.0


def _shift(
    sim: Simulation, c: Citizen, theft: Theft, who: str, amount: float, planted: str | None
) -> None:
    """Move how `c` sees someone; `amount` is negative for a loss."""
    cfg = sim.cfg.crime
    temper = 0.6 + 0.4 * (1.0 - c.personality.agreeableness)
    scale = amount * _weight(sim, c, theft) * temper
    rel = c.relationship(who)
    trust, affinity = rel.trust, rel.affinity
    rel.trust = _clamp(trust + cfg.trust_loss * scale, 0.0, 1.0)
    rel.affinity = _clamp(affinity + cfg.affinity_loss * scale, -1.0, 1.0)
    if planted is not None:
        plant = tracking.by_id(sim, planted)
        tracking.shifted(sim, plant, c, who, rel.affinity - affinity, rel.trust - trust)


def learn(
    sim: Simulation,
    c: Citizen,
    theft: Theft,
    accused_id: str,
    source: KnowledgeSource,
    confidence: float,
    *,
    told_by: str | None = None,
    hops: int = 0,
    planted: str | None = None,
) -> bool:
    """`c` comes to believe that `accused_id` did it. Returns whether that is new."""
    if c.id in (accused_id, theft.thief_id) or is_immune(sim, accused_id):
        return False  # they know better, or there is nobody to name
    if theft.invented and c.id == theft.victim_id and told_by is not None:
        return False  # they are missing nothing
    key = THEFT_KEY + theft.id
    before = c.beliefs.get(key)
    if before is not None and before.source == KnowledgeSource.OBSERVATION:
        return False  # nobody talks them out of what they saw
    was = (str(before.value), before.confidence) if before is not None else None
    if not believe(
        c,
        key,
        accused_id,
        source,
        sim.clock.tick,
        confidence=confidence,
        source_citizen_id=told_by,
        origin_tick=theft.tick,
        hops=hops,
        planted=planted,
    ):
        return False
    if was is not None:
        _shift(sim, c, theft, was[0], SET_RIGHT * was[1], planted)
    _shift(sim, c, theft, accused_id, -confidence, planted)
    if accused_id not in theft.blamed:
        if accused_id != theft.thief_id and not wrongly_blamed(theft):
            sim.state.crime.stats.wrongly_blamed += 1
        theft.blamed.append(accused_id)
    return True


def wrongly_blamed(theft: Theft) -> list[str]:
    return [cid for cid in theft.blamed if cid != theft.thief_id]


def _fresh(sim: Simulation, c: Citizen, fact: Belief) -> bool:
    cfg = sim.cfg.crime
    age = sim.clock.tick - fact.origin_tick
    return age <= cfg.word_days * sim.clock.ticks_per_day and fact.hops < cfg.word_max_hops


def to_tell(sim: Simulation, c: Citizen, listeners: list[str]) -> list[tuple[str, str]]:
    """Accusations they could bring up now, as (belief, what it says), latest first."""
    if not sim.cfg.crime.enabled:
        return []
    out = []
    facts = sorted(
        (b for key, b in c.beliefs.items() if key.startswith(THEFT_KEY)),
        key=lambda b: (-b.origin_tick, b.key),
    )
    for fact in facts:
        theft = theft_by_id(sim, fact.key.removeprefix(THEFT_KEY))
        named = str(fact.value)
        if theft is None or not _fresh(sim, c, fact) or named in listeners:
            continue
        # The thief is not told, and neither is anybody who thinks so already.
        news = [
            cid
            for cid in listeners
            if cid != theft.thief_id and belief_value(sim.citizens[cid], fact.key) != named
        ]
        if not news:
            continue
        what = describe_belief(sim, fact.key, named)
        if what is not None:
            out.append((fact.key, what))
        if len(out) == MOST_TOLD:
            break
    return out


def saw_it(c: Citizen, key: str) -> bool:
    fact = c.beliefs.get(key)
    return fact is not None and fact.source == KnowledgeSource.OBSERVATION


def in_words(sim: Simulation, speaker: Citizen, key: str) -> str:
    """The accusation in the speaker's mouth: "Ana Reyes stole 2 portions of food from me"."""
    fact, theft = speaker.beliefs.get(key), theft_by_id(sim, key.removeprefix(THEFT_KEY))
    if fact is None or theft is None:
        return "there are thieves about"
    victim = "me" if theft.victim_id == speaker.id else sim.name_of(theft.victim_id)
    return f"{sim.name_of(str(fact.value))} stole {goods(theft)} from {victim}"


def _named(sim: Simulation, speaker: Citizen, theft: Theft, fact: Belief, to: list[str]) -> str:
    """Whose name comes out in this retelling: now and then the wrong one."""
    named = str(fact.value)
    others = [
        cid
        for cid in theft.around
        if cid not in (named, speaker.id, theft.victim_id, *to)
        and sim.citizens[cid].alive
        and not is_immune(sim, cid)
    ]
    # Only what they heard themselves gets mixed up, not what they saw.
    second_hand = fact.source == KnowledgeSource.HEARSAY
    if others and second_hand and sim.rng.crime.random() < sim.cfg.crime.misname_chance:
        return sim.rng.crime.choice(others)
    return named


def tell(sim: Simulation, speaker: Citizen, listeners: list[Citizen], key: str) -> None:
    """The speaker says who stole. Each listener makes of it what they will."""
    fact = speaker.beliefs.get(key)
    theft = theft_by_id(sim, key.removeprefix(THEFT_KEY))
    if fact is None or theft is None:
        return
    named = _named(sim, speaker, theft, fact, [c.id for c in listeners])
    # What came of it goes with the story.
    told = [speaker.beliefs.get(prefix + theft.id) for prefix in PUNISHED_KEYS]
    for c in listeners:
        for punished in told:
            if punished is None:
                continue
            believe(
                c,
                punished.key,
                punished.value,
                KnowledgeSource.HEARSAY,
                sim.clock.tick,
                confidence=punished.confidence * PER_HOP,
                source_citizen_id=speaker.id,
                origin_tick=punished.origin_tick,
                hops=punished.hops + 1,
            )
        rel = c.relationships.get(speaker.id)
        trust = rel.trust if rel is not None else 0.5
        before = c.beliefs.get(key)
        convinced = learn(
            sim,
            c,
            theft,
            named,
            KnowledgeSource.HEARSAY,
            fact.confidence * PER_HOP * (0.5 + 0.5 * trust),
            told_by=speaker.id,
            hops=fact.hops + 1,
            planted=fact.planted,
        )
        if fact.planted is not None:
            tracking.told(sim, fact.planted, speaker, c, named, fact.value, before)
        if not convinced:
            continue
        victim = "me" if c.id == theft.victim_id else sim.name_of(theft.victim_id)
        event = sim.emit(
            EventType.GOSSIP,
            f"{speaker.name} told {c.name} that {sim.name_of(named)} stole {goods(theft)} "
            f"from {'them' if victim == 'me' else victim}.",
            [speaker.id, c.id, named],
            c.location_id,
            data={
                "kind": "theft",
                "theft_id": theft.id,
                "about": named,
                "mixed_up": named != str(fact.value),
                "hops": fact.hops + 1,
            },
            importance=0.45,
        )
        remember(
            c,
            sim.clock.tick,
            MemoryKind.SOCIAL,
            f"{speaker.first_name} told me that {sim.name_of(named)} stole {goods(theft)} "
            f"from {victim}.",
            0.55,
            -0.35,
            KnowledgeSource.HEARSAY,
            event_seq=event.seq,
            others=[named, speaker.id],
            tags=["theft", named],
            source_citizen_id=speaker.id,
            confidence=fact.confidence * PER_HOP,
            capacity=sim.cfg.memory.capacity,
        )
