"""The families view: who belongs together, and how they feel about each other.

Read-only: everything here is derived from links and feelings the engine
already records. Couples, parents and children are exact links. The founders'
relatives are only recorded as "family" (a shared surname and house), so they
are reported as relatives, without guessing who is whose brother or cousin.
"""

from __future__ import annotations

from republic.agents.citizen import Citizen, Relationship
from republic.api.schemas import ClosePair, CoupleView, FamilyMember, FamilyOverview, FamilyTie
from republic.api.views import occupation
from republic.housing.registry import sleeps_rough
from republic.simulation.engine import Simulation

# Friends and rivals listed per person, closest (or coldest) first.
MAX_OTHERS = 4
# Pairs listed as growing close, and the least both must feel to be listed.
MAX_CLOSE_PAIRS = 6
MIN_CLOSE_ATTACHMENT = 0.1
STATUS_ORDER = {"together": 0, "widowed": 1, "apart": 2}


def family_overview(sim: Simulation) -> FamilyOverview:
    return FamilyOverview(
        as_of_tick=sim.clock.tick,
        people=[_member(sim, c) for c in sim.state.citizens],
        couples=_couples(sim),
        growing_close=_growing_close(sim),
        partnership_attachment=sim.cfg.demographics.partnership_attachment,
        separation_attachment=sim.cfg.demographics.separation_attachment,
        relatives=_founding_relatives(sim),
    )


def founding_relatives(sim: Simulation, c: Citizen) -> list[str]:
    """Fellow founders recorded as this founder's family. Family gained later
    (children, brothers and sisters, grandchildren) has exact links instead."""
    if c.generation != 0:
        return []
    return [fid for fid in c.family_ids if sim.citizens[fid].generation == 0]


def _former_partners(c: Citizen) -> list[str]:
    return [r.target_id for r in c.relationships.values() if r.former_partner and not r.is_partner]


def _member(sim: Simulation, c: Citizen) -> FamilyMember:
    per_day = sim.clock.ticks_per_day
    return FamilyMember(
        id=c.id,
        name=c.name,
        age=c.age,
        sex=c.sex,
        alive=c.alive,
        life_stage=c.life_stage.value,
        occupation=occupation(sim, c),
        home_name=sim.locations[c.home_id].name,
        homeless=sleeps_rough(sim, c),
        died_day=c.died_tick // per_day if c.died_tick is not None else None,
        partner_id=c.partner_id,
        former_partner_ids=_former_partners(c),
        parent_ids=c.parent_ids,
        children_ids=c.children_ids,
        relative_ids=founding_relatives(sim, c),
        ties=_ties(sim, c),
    )


def _ties(sim: Simulation, c: Citizen) -> list[FamilyTie]:
    """A living person's feelings about family, partners past and present, and
    their closest friends and rivals. The dead feel nothing any more."""
    if not c.alive:
        return []
    kin: list[FamilyTie] = []
    friends: list[Relationship] = []
    rivals: list[Relationship] = []
    for rel in c.relationships.values():
        if rel.is_partner or rel.is_family or rel.former_partner:
            kin.append(_tie(sim, c, rel))
        elif not sim.citizens[rel.target_id].alive:
            continue
        elif rel.label == "friend":
            friends.append(rel)
        elif rel.label == "rival":
            rivals.append(rel)
    friends.sort(key=lambda r: (-r.affinity * r.familiarity, r.target_id))
    rivals.sort(key=lambda r: (r.affinity, r.target_id))
    others = [*friends[:MAX_OTHERS], *rivals[:MAX_OTHERS]]
    return [*kin, *[_tie(sim, c, r) for r in others]]


def _tie(sim: Simulation, c: Citizen, rel: Relationship) -> FamilyTie:
    other = sim.citizens[rel.target_id]
    back = other.relationships.get(c.id) if other.alive else None
    former = rel.former_partner and not rel.is_partner
    return FamilyTie(
        person_id=other.id,
        label="former partner" if former else rel.label,
        affinity=round(rel.affinity, 3),
        trust=round(rel.trust, 3),
        attachment=round(rel.attachment, 3),
        their_affinity=round(back.affinity, 3) if back else None,
    )


def _couples(sim: Simulation) -> list[CoupleView]:
    """Every couple there is, was, or that had a child together."""
    # A dict keyed by the pair (in id order) keeps each couple once and, unlike
    # a set, keeps the order they were found in.
    pairs: dict[tuple[str, str], list[str]] = {}

    def pair(a: str, b: str) -> list[str]:
        return pairs.setdefault((a, b) if a < b else (b, a), [])

    for c in sim.state.citizens:
        if c.partner_id is not None:
            pair(c.id, c.partner_id)
        for former_id in _former_partners(c):
            pair(c.id, former_id)
        if len(c.parent_ids) == 2:
            pair(c.parent_ids[0], c.parent_ids[1]).append(c.id)
    couples = [_couple(sim, a, b, children) for (a, b), children in pairs.items()]
    couples.sort(
        key=lambda v: (
            STATUS_ORDER[v.status],
            -len(v.children_ids),
            v.since_day or 0,
            v.partner_ids,
        )
    )
    return couples


def _couple(sim: Simulation, a_id: str, b_id: str, children: list[str]) -> CoupleView:
    a, b = sim.citizens[a_id], sim.citizens[b_id]
    per_day = sim.clock.ticks_per_day
    together = a.partner_id == b.id
    parted = any(
        r is not None and r.former_partner
        for r in (a.relationships.get(b.id), b.relationships.get(a.id))
    )
    due = [
        p.due_tick for p in sim.state.pregnancies if sorted(p.parent_ids) == sorted((a_id, b_id))
    ]
    return CoupleView(
        partner_ids=[a.id, b.id],
        status="together"
        if together
        else "apart"
        if parted or (a.alive and b.alive)
        else "widowed",  # one died while they were together
        since_day=a.partnered_tick // per_day
        if together and a.partnered_tick is not None
        else None,
        same_home=together and a.home_id == b.home_id,
        children_ids=children,
        expecting_due_day=min(due) // per_day if due else None,
    )


def _growing_close(sim: Simulation) -> list[ClosePair]:
    pairs: list[ClosePair] = []
    for c in sim.alive:
        if c.partner_id is not None:
            continue
        for rel in c.relationships.values():
            other = sim.citizens[rel.target_id]
            # Each pair once, from the lower id.
            if c.id > other.id or not other.alive or other.partner_id is not None:
                continue
            back = other.relationships.get(c.id)
            if back is None or min(rel.attachment, back.attachment) < MIN_CLOSE_ATTACHMENT:
                continue
            pairs.append(
                ClosePair(
                    person_ids=[c.id, other.id],
                    attachments=[round(rel.attachment, 3), round(back.attachment, 3)],
                )
            )
    pairs.sort(key=lambda p: (-min(p.attachments), p.person_ids))
    return pairs[:MAX_CLOSE_PAIRS]


def _founding_relatives(sim: Simulation) -> list[list[str]]:
    groups: list[list[str]] = []
    grouped: dict[str, bool] = {}
    for c in sim.state.citizens:
        relatives = founding_relatives(sim, c)
        if not relatives or c.id in grouped:
            continue
        group = [c.id, *relatives]
        groups.append(group)
        grouped.update(dict.fromkeys(group, True))
    return groups
