"""Social interaction: conversations, gossip and food sharing.

A conversation needs two awake citizens within interaction distance (or in the
same building or area) who have not already talked this tick. The target may
decline. The outcome's quality depends on both personalities, how they see
each other, their moods and chance; each side updates its *own* view of the
other, so relationships stay directional.

Information moves only through these conversations, the notice board and
direct observation. Gossip carries provenance (who told whom, how many hops,
when the fact was first observed) and can be distorted in the retelling.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Activity, Citizen
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

SHAREABLE_PREFIXES = ("price:food:", "opening:", "wage:", "stock:food:", "wild_food:")


def acceptance_probability(target: Citizen, initiator: Citizen) -> float:
    p = target.personality
    rel = target.relationships.get(initiator.id)
    affinity = rel.affinity if rel else 0.0
    busy = 0.2 if target.activity == Activity.WORKING else 0.0
    prob = 0.35 + 0.4 * p.extraversion + 0.3 * affinity + 0.1 * target.emotion.valence - busy
    return max(0.05, min(0.95, prob))


def converse(sim: Simulation, a: Citizen, b: Citizen) -> float:
    """Run a conversation that `b` agreed to. `a` initiated. Returns its quality."""
    rng = sim.rng.social
    tick = sim.clock.tick
    ra = a.relationship(b.id)
    rb = b.relationship(a.id)
    first_meeting = ra.familiarity == 0.0 and rb.familiarity == 0.0
    pa, pb = a.personality, b.personality
    quality = (
        0.12
        + 0.35 * (pa.agreeableness + pb.agreeableness) / 2
        + 0.25 * (ra.affinity + rb.affinity) / 2
        + 0.1 * (a.emotion.valence + b.emotion.valence) / 2
        - 0.3 * (pa.aggressiveness + pb.aggressiveness) / 2
        + rng.gauss(0.0, 0.25)
    )
    quality = max(-1.0, min(1.0, quality))
    relief = sim.cfg.social.conversation_social_relief
    for me, other, rel in ((a, b, ra), (b, a, rb)):
        me.needs.social = max(0.0, me.needs.social - relief * (0.6 + 0.4 * max(quality, 0.0)))
        rel.familiarity = min(1.0, rel.familiarity + 0.08 * (1.0 - rel.familiarity))
        agree = me.personality.agreeableness
        rel.affinity = max(-1.0, min(1.0, rel.affinity + 0.12 * quality * (0.5 + 0.5 * agree)))
        rel.trust = max(0.0, min(1.0, rel.trust + 0.04 * quality * (0.5 + me.personality.empathy)))
        rel.interactions += 1
        rel.last_interaction_tick = tick
        me.emotion.valence = max(-1.0, min(1.0, me.emotion.valence + 0.08 * quality))
        me.talked_tick = tick
        me.last_conversation_tick = tick
        me.activity = Activity.TALKING
        if other.location_id is not None:
            believe(
                me, f"whereabouts:{other.id}", other.location_id, KnowledgeSource.OBSERVATION, tick
            )

    tone = (
        "a friendly chat"
        if quality > 0.25
        else "a polite talk"
        if quality > -0.2
        else "an argument"
    )
    if first_meeting:
        message = f"{a.name} introduced themselves to {b.name}."
        ev_type = EventType.INTRODUCED
        importance = 0.45
    else:
        message = f"{a.name} and {b.name} had {tone}."
        ev_type = EventType.CONVERSATION
        importance = 0.25 if quality > -0.2 else 0.5
    ev = sim.emit(
        ev_type,
        message,
        [a.id, b.id],
        a.location_id,
        data={"quality": round(quality, 3)},
        importance=importance,
    )
    for me, other in ((a, b), (b, a)):
        remember(
            me,
            tick,
            MemoryKind.CONVERSATION,
            f"Met {other.name} for the first time."
            if first_meeting
            else f"Had {tone} with {other.name}.",
            0.2 + 0.4 * abs(quality) + (0.2 if first_meeting else 0.0),
            quality * 0.6,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[other.id],
            tags=["conversation", other.id],
            capacity=sim.cfg.memory.capacity,
        )

    if quality > -0.2:
        for speaker, listener in ((a, b), (b, a)):
            if rng.random() < 0.3 + 0.4 * speaker.personality.extraversion:
                gossip(sim, speaker, listener)
    for giver, receiver in ((a, b), (b, a)):
        maybe_share_food(sim, giver, receiver)
    return quality


def gossip(sim: Simulation, speaker: Citizen, listener: Citizen) -> None:
    rng = sim.rng.social
    tick = sim.clock.tick
    trust = listener.relationship(speaker.id).trust
    facts = [
        b
        for b in speaker.beliefs.values()
        if b.key.startswith(SHAREABLE_PREFIXES)
        and tick - b.origin_tick < 2 * sim.clock.ticks_per_day
    ]
    facts.sort(key=lambda b: (-b.origin_tick, b.key))
    opinions = [
        r
        for r in speaker.relationships.values()
        if r.target_id != listener.id and abs(r.affinity) >= 0.35 and r.familiarity >= 0.2
    ]
    opinions.sort(key=lambda r: (-abs(r.affinity), r.target_id))
    share_opinion = bool(opinions) and (not facts or rng.random() < 0.4)
    if share_opinion:
        about = opinions[0]
        listener_rel = listener.relationship(about.target_id)
        before = listener_rel.affinity
        shift = 0.1 * about.affinity * trust
        listener_rel.affinity = max(-1.0, min(1.0, before + shift))
        third = sim.name_of(about.target_id)
        view = "well" if about.affinity > 0 else "badly"
        ev = sim.emit(
            EventType.GOSSIP,
            f"{speaker.name} spoke {view} of {third} to {listener.name}.",
            [speaker.id, listener.id, about.target_id],
            speaker.location_id,
            data={"kind": "opinion", "about": about.target_id, "shift": round(shift, 3)},
            importance=0.3,
        )
        remember(
            listener,
            tick,
            MemoryKind.SOCIAL,
            f"{speaker.name} spoke {view} of {third}.",
            0.3,
            0.1 * about.affinity,
            KnowledgeSource.HEARSAY,
            event_seq=ev.seq,
            others=[speaker.id, about.target_id],
            tags=["gossip", about.target_id],
            source_citizen_id=speaker.id,
            confidence=trust,
            capacity=sim.cfg.memory.capacity,
        )
        return
    if not facts:
        return
    fact = facts[0]
    value = fact.value
    distorted = False
    if isinstance(value, int) and not isinstance(value, bool) and value > 2:
        chance = sim.cfg.social.gossip_distortion * (1.0 - listener.personality.conscientiousness)
        if rng.random() < chance:
            value = max(0, round(value * rng.uniform(0.85, 1.15)))
            distorted = value != fact.value
    changed = believe(
        listener,
        fact.key,
        value,
        KnowledgeSource.HEARSAY,
        tick,
        confidence=fact.confidence * 0.85 * (0.5 + 0.5 * trust),
        source_citizen_id=speaker.id,
        origin_tick=fact.origin_tick,
        hops=fact.hops + 1,
    )
    if changed:
        sim.emit(
            EventType.GOSSIP,
            f"{speaker.name} told {listener.name} {sim.describe_belief(fact.key, value)}.",
            [speaker.id, listener.id],
            speaker.location_id,
            data={
                "kind": "fact",
                "key": fact.key,
                "value": value if not isinstance(value, float) else round(value, 2),
                "hops": fact.hops + 1,
                "distorted": distorted,
            },
            importance=0.3,
        )


def maybe_share_food(sim: Simulation, giver: Citizen, receiver: Citizen) -> None:
    if receiver.needs.hunger < 60 or receiver.food > 0 or giver.food < 2:
        return
    rel = giver.relationship(receiver.id)
    p = giver.personality
    willingness = (
        0.5 * p.empathy
        + 0.35 * rel.affinity
        + (0.35 if rel.is_family or rel.is_partner else 0.0)
        - 0.3 * p.greed
    )
    if sim.rng.social.random() >= willingness:
        return
    sim.ledger.move_resource(giver.id, receiver.id, FOOD, 1, "gift")
    tick = sim.clock.tick
    receiver_rel = receiver.relationship(giver.id)
    receiver_rel.affinity = min(1.0, receiver_rel.affinity + 0.15)
    receiver_rel.trust = min(1.0, receiver_rel.trust + 0.1)
    giver.needs.purpose = min(100.0, giver.needs.purpose + 3.0)
    ev = sim.emit(
        EventType.FOOD_SHARED,
        f"{giver.name} gave {receiver.name} some food.",
        [giver.id, receiver.id],
        giver.location_id,
        data={"quantity": 1},
        importance=0.6,
    )
    remember(
        receiver,
        tick,
        MemoryKind.SOCIAL,
        f"{giver.name} gave me food when I was hungry.",
        0.7,
        0.7,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        others=[giver.id],
        tags=["food", "kindness", giver.id],
        capacity=sim.cfg.memory.capacity,
    )
    remember(
        giver,
        tick,
        MemoryKind.ACHIEVEMENT,
        f"I shared food with {receiver.name}.",
        0.45,
        0.4,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        others=[receiver.id],
        tags=["food", "kindness", receiver.id],
        capacity=sim.cfg.memory.capacity,
    )
