"""Attachment, partnerships, separations and moving in together.

Attachment is a directional number (0..1) that grows from good conversations
between two adults who are not close kin, scaled by how compatible their
personalities are and how close they are in age. Unless the town allows
partners of the same sex, it grows only between a woman and a man. A
partnership is formed only
by mutual consent: the proposer's own attachment, affinity and trust must
pass the thresholds, and so must the other citizen's own view of the
proposer. Children never gain attachment and can never be proposed to.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.agents.conversation import Conversation, pair_tone
from republic.events.models import EventType
from republic.housing.registry import housing_on, is_house, relocate, settle_moves
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.minds.assignment import uses_model
from republic.minds.desk import asked_today, decide_later

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

COMPAT_TRAITS = ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism")


def are_kin(a: Citizen, b: Citizen) -> bool:
    """Close family: recorded family ties, parents, children, siblings."""
    if b.id in a.family_ids or a.id in b.family_ids:
        return True
    if b.id in a.parent_ids or a.id in b.parent_ids:
        return True
    return any(p in b.parent_ids for p in a.parent_ids)


def eligible_pair(a: Citizen, b: Citizen) -> bool:
    """Both adults, both alive, different people, not close kin."""
    return a.id != b.id and a.alive and b.alive and a.is_adult and b.is_adult and not are_kin(a, b)


def may_partner(sim: Simulation, a: Citizen, b: Citizen) -> bool:
    """An eligible pair of a woman and a man, or of any two where the town
    allows partners of the same sex."""
    same_sex_ok = sim.cfg.demographics.same_sex_partners or a.sex is not b.sex
    return same_sex_ok and eligible_pair(a, b)


def compatibility(sim: Simulation, a: Citizen, b: Citizen) -> float:
    """0..1 from personality similarity and age gap."""
    diffs = [abs(getattr(a.personality, t) - getattr(b.personality, t)) for t in COMPAT_TRAITS]
    similarity = max(0.0, 1.0 - 2.5 * sum(diffs) / len(diffs))
    gap = abs(a.age - b.age)
    age_fit = max(0.0, 1.0 - gap / max(1, sim.cfg.demographics.max_age_gap))
    return round(similarity * age_fit, 4)


def after_conversation(sim: Simulation, a: Citizen, b: Citizen, quality: float) -> None:
    """Update attachment after a conversation `a` started; maybe propose."""
    cfg = sim.cfg.demographics
    if not cfg.enabled or not may_partner(sim, a, b):
        return
    compat = compatibility(sim, a, b)
    for me, other in ((a, b), (b, a)):
        rel = me.relationship(other.id)
        if me.partner_id is not None and me.partner_id != other.id:
            continue  # committed elsewhere: no new attachment
        if quality > 0:
            openness = 0.6 + 0.4 * me.personality.openness
            gain = cfg.attachment_gain * quality * compat * openness * (1.0 - rel.attachment)
            rel.attachment = round(min(1.0, rel.attachment + gain), 5)
        elif quality < -0.2:
            rel.attachment = round(
                max(0.0, rel.attachment + 0.5 * cfg.attachment_gain * quality), 5
            )
    if a.partner_id is None and b.partner_id is None:
        _maybe_propose(sim, a, b)


def after_conversations(sim: Simulation, convos: list[Conversation]) -> None:
    """Attachment from this tick's conversations: for every pair present, the
    tone of the lines between them (or the conversation's overall tone, at a
    group's lower weight, if they never spoke to each other directly)."""
    for convo in convos:
        people = [sim.citizens[p] for p in convo.participants]
        if len(people) < 2 or not convo.turns:
            continue
        overall = sum(t.tone for t in convo.turns) / len(convo.turns)
        group_weight = 1.0 / (len(people) - 1)
        for i, a in enumerate(people):
            for b in people[i + 1 :]:
                q = pair_tone(convo, a.id, b.id)
                weight = group_weight if q is not None else 0.4 * group_weight
                quality = (overall if q is None else q) * weight
                after_conversation(sim, a, b, max(-1.0, min(1.0, quality)))


def wants_partner(sim: Simulation, me: Citizen, other: Citizen) -> bool:
    cfg = sim.cfg.demographics
    rel = me.relationships.get(other.id)
    return (
        rel is not None
        and rel.attachment >= cfg.partnership_attachment
        and rel.affinity >= cfg.partnership_affinity
        and rel.trust >= cfg.partnership_trust
    )


def _maybe_propose(sim: Simulation, a: Citizen, b: Citizen) -> None:
    cfg = sim.cfg.demographics
    if not wants_partner(sim, a, b):
        return
    p = a.personality
    chance = cfg.proposal_chance * (0.5 + 0.5 * p.risk_tolerance + 0.3 * p.extraversion)
    asks = sim.rng.demographics.random() < chance
    if uses_model(sim, a):
        if not asked_today(sim, a, "propose"):
            decide_later(sim, a, "propose", "ask" if asks else "wait", {"other": b.id})
        return
    if asks:
        propose(sim, a, b)


def propose(sim: Simulation, a: Citizen, b: Citizen) -> None:
    accepts = wants_partner(sim, b, a) and sim.rng.demographics.random() < 0.9
    if uses_model(sim, b):
        decide_later(sim, b, "accept", "yes" if accepts else "no", {"other": a.id})
        return
    if accepts:
        form_partnership(sim, a, b)
    else:
        decline(sim, a, b)


def decline(sim: Simulation, a: Citizen, b: Citizen) -> None:
    """`b` says no: the proposer is hurt a little; both remember it."""
    tick = sim.clock.tick
    rel = a.relationship(b.id)
    rel.attachment = round(max(0.0, rel.attachment - 0.15), 5)
    rel.affinity = max(-1.0, rel.affinity - 0.05)
    ev = sim.emit(
        EventType.PARTNERSHIP_DECLINED,
        f"{b.name} turned down {a.name}'s offer to become partners.",
        [a.id, b.id],
        a.location_id,
        importance=0.4,
    )
    for me, other, text, feel in (
        (a, b, f"{b.name} did not want to be my partner.", -0.5),
        (b, a, f"{a.name} asked to be my partner; I said no.", -0.1),
    ):
        remember(
            me,
            tick,
            MemoryKind.SOCIAL,
            text,
            0.6,
            feel,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[other.id],
            tags=["partnership", other.id],
            capacity=sim.cfg.memory.capacity,
        )


def form_partnership(sim: Simulation, a: Citizen, b: Citizen) -> None:
    tick = sim.clock.tick
    for me, other in ((a, b), (b, a)):
        me.partner_id = other.id
        me.partnered_tick = tick
        rel = me.relationship(other.id)
        rel.is_partner = True
    sim.state.demography.partnerships_formed += 1
    ev = sim.emit(
        EventType.PARTNERSHIP_FORMED,
        f"{a.name} and {b.name} became partners.",
        [a.id, b.id],
        a.location_id,
        data={"compatibility": compatibility(sim, a, b)},
        importance=0.85,
    )
    for me, other in ((a, b), (b, a)):
        remember(
            me,
            tick,
            MemoryKind.LIFE_EVENT,
            f"{other.name} and I became partners.",
            0.9,
            0.8,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[other.id],
            tags=["partnership", other.id],
            capacity=sim.cfg.memory.capacity,
        )
    move_in_together(sim, a, b)


def end_partnership(sim: Simulation, a: Citizen, b: Citizen, reason: str) -> None:
    tick = sim.clock.tick
    for me, other in ((a, b), (b, a)):
        if me.partner_id == other.id:
            me.partner_id = None
            me.partnered_tick = None
        rel = me.relationships.get(other.id)
        if rel is not None:
            rel.is_partner = False
            if reason != "death":
                rel.former_partner = True
    sim.state.demography.partnerships_ended += 1
    if reason == "death":
        return  # the death itself is the event; grief memories are written there
    ev = sim.emit(
        EventType.PARTNERSHIP_ENDED,
        f"{a.name} and {b.name} separated.",
        [a.id, b.id],
        a.location_id,
        data={"reason": reason},
        importance=0.75,
    )
    for me, other in ((a, b), (b, a)):
        remember(
            me,
            tick,
            MemoryKind.LIFE_EVENT,
            f"{other.name} and I separated.",
            0.85,
            -0.6,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[other.id],
            tags=["partnership", other.id],
            capacity=sim.cfg.memory.capacity,
        )


def adults_at_home(sim: Simulation, home_id: str) -> list[Citizen]:
    return [c for c in sim.alive if c.home_id == home_id and c.is_adult]


def move_in_together(sim: Simulation, a: Citizen, b: Citizen) -> bool:
    """One partner moves to the other's house if it has room for another adult.

    Their own children under adult age move with them. Children do not count
    against a house's capacity, adults do. With the housing market on, a
    house one of them owns is preferred, and the house the mover leaves is
    re-let or left empty (housing/registry.py).
    """
    if a.home_id == b.home_id:
        return False
    market = housing_on(sim)
    options: list[tuple[int, int, int, Citizen, Citizen]] = []
    for order, (mover, stayer) in enumerate(((a, b), (b, a))):
        dest = sim.locations[stayer.home_id]
        if market and not is_house(sim, dest.id):
            continue  # nobody moves in with a partner who sleeps rough
        free = dest.capacity - len(adults_at_home(sim, dest.id))
        # With the housing market on, a house one of them owns comes first.
        owned = 0 if market and sim.properties[dest.id].owner_id in (a.id, b.id) else 1
        if free >= 1:
            options.append((owned, -free, order, mover, stayer))
    if not options:
        return False
    options.sort(key=lambda o: (o[0], o[1], o[2]))
    _owned, _free, _order, mover, stayer = options[0]
    old_home = mover.home_id
    dependants = [
        sim.citizens[cid]
        for cid in mover.children_ids
        if sim.citizens[cid].alive
        and not sim.citizens[cid].is_adult
        and sim.citizens[cid].home_id == old_home
    ]
    new_home = stayer.home_id
    if market:
        left = relocate(sim, [mover, *dependants], new_home)
        settle_moves(sim, left, new_home, "owner_moved_out")
    else:
        for person in (mover, *dependants):
            person.home_id = new_home
            sim.identity_changed(person.id)
            if person.intention is not None and person.intention.location_id == old_home:
                person.intention = None
                person.travel = None
    home_name = sim.locations[new_home].name
    ev = sim.emit(
        EventType.MOVED_HOME,
        f"{mover.name} moved in with {stayer.name} at {home_name}.",
        [mover.id, stayer.id, *[d.id for d in dependants]],
        new_home,
        data={"from": old_home, "to": new_home, "children": len(dependants)},
        importance=0.6,
    )
    remember(
        mover,
        sim.clock.tick,
        MemoryKind.LIFE_EVENT,
        f"I moved in with {stayer.name} at {home_name}.",
        0.7,
        0.5,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        others=[stayer.id],
        tags=["home", new_home],
        capacity=sim.cfg.memory.capacity,
    )
    return True


def daily_partnerships(sim: Simulation) -> None:
    """Attachment fades a little each day; weak partnerships end; partners
    living apart move in together when a house has room."""
    cfg = sim.cfg.demographics
    keep = 1.0 - cfg.attachment_decay_per_day
    for c in sim.alive:
        for rel in c.relationships.values():
            if rel.attachment > 0.0:
                rel.attachment = round(rel.attachment * keep, 5)
                if rel.attachment < 0.005:
                    rel.attachment = 0.0
    for c in sim.alive:
        if c.partner_id is None:
            continue
        other = sim.citizens[c.partner_id]
        if c.id > other.id:
            continue  # handle each pair once, from the lower id
        weakest = min(
            (c.relationship(other.id), other.relationship(c.id)), key=lambda r: r.attachment
        )
        coldest = min(c.relationship(other.id).affinity, other.relationship(c.id).affinity)
        if weakest.attachment < cfg.separation_attachment or coldest < cfg.separation_affinity:
            end_partnership(sim, c, other, "drifted apart")
        elif c.home_id != other.home_id:
            move_in_together(sim, c, other)
