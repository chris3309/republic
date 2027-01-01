"""Founding councils, membership, meetings and votes.

Nothing here creates a government by itself. The engine only offers citizens
new things they may choose to do, and enforces what they decide:

1. **Civic views** (daily, 06:00). Every adult decides whether they want a
   council, from their own hardship, personality and, once a council exists,
   how its laws treat them and whether their friends are in it. The draw and
   its factors are stored on the citizen (`Citizen.civic`).
2. **Founding.** An adult who wants a council may choose (Tier 2) to go to the
   town square and start a founding drive. The drive is posted on the notice
   board, seen by people at the square and passed on in conversation. Others
   who want a council and know of the drive may go and sign. With enough
   signatures within a few days the council is founded; otherwise it lapses.
3. **Membership.** Adults who support the council and know of it may join at
   the square. Members whose support falls away leave.
4. **Meetings.** Daily at the meeting hour, the members who chose to come to
   the square and are there hold a session, if enough of them came (quorum).
   They elect a leader when one is due, then one member may table a proposal
   (a new law, a change or a repeal) and the members present vote, each from
   their own interests. Laws that pass are enforced by the engine
   (`institutions/rules.py`).

A config-assigned ruler (experiments) founds a council at the start that
decides by decree. See docs/SIMULATION_RULES.md §9 for every number.
"""

from __future__ import annotations

import math
from functools import partial
from typing import TYPE_CHECKING

from republic.agents.actions import Action, ActionKind
from republic.agents.citizen import Activity, Citizen, IntentionKind
from republic.agents.insight_choices import advice_on, council_factor, leanings
from republic.agents.knowledge import money_need
from republic.crime.laws import crime_laws
from republic.events.models import EventType
from republic.institutions.models import (
    Ballot,
    CastVote,
    CivicView,
    FoundingDrive,
    Institution,
    InstitutionKind,
    Law,
    Procedure,
    VoteRecord,
)
from republic.institutions.rules import (
    REGISTRY,
    SPENDING_RULES,
    Factors,
    Outlook,
    Params,
    outlook,
)
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import belief_int, believe, remember
from republic.minds.assignment import uses_model
from republic.minds.desk import decide_later
from republic.minds.models import DecidedBy
from republic.rumours import tracking
from republic.simulation.config import FoundingLaw, RulerMode
from republic.simulation.rng import weighted_choice
from republic.simulation.state import Notice
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

ACTIONS = (ActionKind.FOUND, ActionKind.JOIN, ActionKind.ATTEND)
CIVIC_NOTICE_KINDS = ("drive", "council", "law")
VOTES_REMEMBERED = 6
COUNCIL_NAME = "Town Council"
# What a model mind can say about the council (minds/civic.py).
JOIN, SUPPORT, OPPOSE, LEAVE = "join", "support", "oppose", "leave"
NOTHING = "nothing"  # no proposal today


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


# -- lookups -----------------------------------------------------------------------


def council(sim: Simulation) -> Institution | None:
    for inst in sim.state.institutions:
        if inst.institution_kind == InstitutionKind.COUNCIL:
            return inst
    return None


def active_drive(sim: Simulation) -> FoundingDrive | None:
    return sim.state.drives[0] if sim.state.drives else None


def needed_signatures(sim: Simulation) -> int:
    cfg = sim.cfg.institutions
    adults = sum(1 for c in sim.alive if c.is_adult)
    return max(cfg.min_founders, math.ceil(cfg.founders_share * adults))


def grievance(sim: Simulation, c: Citizen) -> float:
    """0..1: how hard life is for this citizen right now, by their own lights."""

    hunger = max(0.0, (c.needs.hunger - 40.0) / 60.0)
    jobless = 1.0 if c.employer_id is None and c.days_unemployed >= 1 else 0.0
    unpaid = min(1.0, c.unpaid_wage_ticks / 16)
    g = 0.4 * money_need(sim, c) + 0.3 * hunger + 0.2 * jobless + 0.1 * unpaid
    return round(min(1.0, g), 4)


# -- daily rules (06:00) -----------------------------------------------------------------


def daily(sim: Simulation) -> None:
    """Enforce laws, expire drives, update every adult's civic view, post notices."""
    stats = sim.civic_stats
    stats.taxes_today = 0
    stats.aid_today = 0
    if not sim.cfg.institutions.enabled:
        return
    if sim.clock.tick > 0:
        for inst in sim.state.institutions:
            # Taxes first, then spending, so today's revenue can pay today's aid.
            # Guards come before aid, which would hand out whatever there is.
            for law in sorted(inst.laws, key=lambda law: (_spending(law), law.id)):
                REGISTRY[law.rule_type].daily(sim, inst, law)
    _expire_drives(sim)
    for c in sim.alive:
        if c.is_adult:
            _civic_view(sim, c)
        else:
            c.civic = None
    town_council = council(sim)
    for c in sim.alive:
        if town_council is not None and _has_a_say(town_council, c) and uses_model(sim, c):
            best = _best_option(sim, town_council, c)
            threshold = sim.cfg.institutions.propose_threshold
            rule = best[0].key if best is not None and best[1] > threshold else NOTHING
            decide_later(sim, c, "propose_law", rule)
    post_notices(sim)


def _has_a_say(inst: Institution, c: Citizen) -> bool:
    return c.id == inst.leader_id or (
        inst.procedure == Procedure.MAJORITY and c.id in inst.member_ids
    )


def _spending(law: Law) -> int:
    if law.rule_type == "guards":
        return 1
    return 2 if law.rule_type in SPENDING_RULES else 0


def _expire_drives(sim: Simulation) -> None:
    tick = sim.clock.tick
    for drive in list(sim.state.drives):
        if tick < drive.expires_tick:
            continue
        sim.state.drives.remove(drive)
        sim.civic_stats.drives_lapsed += 1
        sim.emit(
            EventType.DRIVE_LAPSED,
            f"The drive to found a {COUNCIL_NAME.lower()} lapsed with "
            f"{len(drive.signer_ids)} of {drive.needed} signatures.",
            list(drive.signer_ids),
            drive.location_id,
            data={
                "drive_id": drive.id,
                "signatures": len(drive.signer_ids),
                "needed": drive.needed,
            },
            importance=0.6,
        )
        organizer = sim.citizens.get(drive.organizer_id)
        if organizer is not None and organizer.alive:
            remember(
                organizer,
                tick,
                MemoryKind.LIFE_EVENT,
                "Not enough people signed up to found a council.",
                0.6,
                -0.4,
                KnowledgeSource.EXPERIENCE,
                tags=["civic", "council"],
                capacity=sim.cfg.memory.capacity,
            )


def view_factors(sim: Simulation, c: Citizen) -> Factors:
    """The named reasons behind a citizen's daily view on having a council."""

    p = c.personality
    mneed = money_need(sim, c)
    f: Factors = {
        "baseline": -0.7,
        "grievance": 0.9 * grievance(sim, c),
        "status": 0.3 * p.status_desire,
        "civic_duty": 0.2 * p.conscientiousness,
        "sociability": 0.12 * p.extraversion,
        "compassion": 0.15 * p.empathy,
        "distrust": -0.3 * (1 - p.agreeableness),
        "self_interest": -0.45 * p.greed * (1 - mneed),
    }
    inst = council(sim)
    if inst is not None and (c.id in inst.member_ids or f"council:{inst.id}" in c.beliefs):
        view = outlook(sim, c, inst)
        record = 0.0
        for rule_type, value in view.believed_laws.items():
            rule = REGISTRY.get(rule_type)
            if rule is None:
                continue
            params = {rule.main_param: value}
            if rule_type == "poor_relief":
                # The public notice quotes the amount only. Estimate the cutoff
                # with the same three-day reserve used when proposing relief.
                params["threshold"] = 9 * view.food_price
            record += max(-1.0, min(1.0, sum(rule.appraise(view, params).values())))
        if view.believed_laws:
            # Those the laws help approve of the council; anyone the laws touch,
            # for good or ill, wants a say in them.
            f["approval"] = 0.2 * record
            f["stake"] = 0.5 * min(1.0, abs(record))
        friends = [
            r.target_id
            for r in c.relationships.values()
            if r.label in ("friend", "family", "partner")
        ]
        if friends:
            inside = sum(1 for fid in friends if belief_int(c, f"member:{inst.id}:{fid}"))
            f["friends_inside"] = 0.3 * inside / len(friends)
        if c.id in inst.member_ids:
            f["member"] = 0.1
        if c.id == inst.leader_id:
            f["leader"] = 0.4
    if advice_on(sim.cfg.advice, sim.cfg.reflection) and sim.cfg.advice.council:
        # What their own dealings with the council, or others, taught them.
        f.update(council_factor(leanings(c.insights, sim.cfg.reflection), sim.cfg.reflection))
    if sim.cfg.crime.enabled:
        # People who are afraid for what is theirs want someone to see to it.
        f["insecurity"] = 0.4 * outlook(sim, c, inst).worry
    return {k: round(v, 4) for k, v in f.items()}


def _civic_view(sim: Simulation, c: Citizen) -> None:
    cfg = sim.cfg.institutions
    factors = view_factors(sim, c)
    prob = round(_sigmoid(sum(factors.values()) / cfg.view_temperature), 4)
    supports = sim.rng.civics.random() < prob
    tracking.weighed(sim, c, "council_view", factors, lambda: view_factors(sim, c))
    previous = c.civic
    c.civic = CivicView(
        day=sim.clock.day,
        supports=supports,
        probability=prob,
        factors=factors,
        recent_votes=list(previous.recent_votes) if previous else [],
        organised_day=previous.organised_day if previous else -1000,
    )
    inst = council(sim)
    leaves = inst is not None and may_leave(inst, c) and prob < cfg.leave_below
    if uses_model(sim, c):  # minds/civic.py carries on from here
        member = inst is not None and c.id in inst.member_ids
        rule = LEAVE if leaves else SUPPORT if supports or member else OPPOSE
        decide_later(sim, c, "council_view", rule)
    elif leaves and inst is not None:
        leave(sim, inst, c, "lost interest")


def may_leave(inst: Institution, c: Citizen) -> bool:
    ruler = inst.procedure == Procedure.DECREE and c.id == inst.leader_id
    return c.id in inst.member_ids and not ruler


def made_up_mind(sim: Simulation, c: Citizen, choice: str, by: DecidedBy) -> bool:
    """A model mind has a view on the council, and on taking part in it."""
    if c.civic is None:
        return False
    inst = council(sim)
    c.civic.decided_by = by
    if by in ("model", "cache"):
        c.civic.supports = choice not in (OPPOSE, LEAVE)
        c.civic.joins = choice == JOIN
    if choice == LEAVE:
        if inst is None or not may_leave(inst, c):
            return False
        leave(sim, inst, c, "lost interest")
    return True


# -- notices and perception ------------------------------------------------------------------


def post_notices(sim: Simulation) -> None:
    """Rewrite the civic part of the notice board (drives, councils, laws)."""
    if not sim.cfg.institutions.enabled:
        return
    tick = sim.clock.tick
    notices = [n for n in sim.state.notices if n.kind not in CIVIC_NOTICE_KINDS]
    for drive in sim.state.drives:
        notices.append(
            Notice(
                business_id=drive.id, kind="drive", value=len(drive.signer_ids), posted_tick=tick
            )
        )
    for inst in sim.state.institutions:
        notices.append(
            Notice(
                business_id=inst.id, kind="council", value=len(inst.member_ids), posted_tick=tick
            )
        )
        in_force = {law.rule_type for law in inst.laws}
        for law in inst.laws:
            value = law.params[REGISTRY[law.rule_type].main_param]
            notices.append(
                Notice(
                    business_id=f"{inst.id}:{law.rule_type}",
                    kind="law",
                    value=value,
                    posted_tick=tick,
                )
            )
        for rule_type in dict.fromkeys(law.rule_type for law in inst.repealed):
            if rule_type not in in_force:
                notices.append(
                    Notice(
                        business_id=f"{inst.id}:{rule_type}", kind="law", value=0, posted_tick=tick
                    )
                )
    sim.state.notices = notices


def notice_key(notice: Notice) -> str | None:
    """The belief a civic notice gives its reader (None for other notices)."""
    if notice.kind == "drive":
        return f"drive:{notice.business_id}"
    if notice.kind == "council":
        return f"council:{notice.business_id}"
    if notice.kind == "law":
        return f"law:{notice.business_id}"
    return None


def observe(sim: Simulation, c: Citizen) -> None:
    """Citizens at an institution's place see the drive or the council there."""
    loc = c.location_id
    if loc is None:
        return
    tick = sim.clock.tick
    obs = KnowledgeSource.OBSERVATION
    if loc == sim.first_location_id("square"):
        # Only a visit can correct stale news of a lapsed drive.
        for key in list(c.beliefs):
            if key.startswith("drive:") and not any(
                key == f"drive:{d.id}" for d in sim.state.drives
            ):
                del c.beliefs[key]
    for drive in sim.state.drives:
        if drive.location_id == loc:
            believe(c, f"drive:{drive.id}", len(drive.signer_ids), obs, tick)
            believe(c, f"organizer:{drive.id}", drive.organizer_id, obs, tick)
    for inst in sim.state.institutions:
        if inst.location_id == loc:
            believe(c, f"council:{inst.id}", len(inst.member_ids), obs, tick)
            # Recognize acquaintances on the public membership list at the square.
            for friend in c.relationships.values():
                if friend.label in ("friend", "family", "partner"):
                    believe(
                        c,
                        f"member:{inst.id}:{friend.target_id}",
                        friend.target_id in inst.member_ids,
                        obs,
                        tick,
                    )


def describe_belief(key: str, value: object) -> str | None:
    kind, _, ref = key.partition(":")
    if kind == "drive":
        return f"that people are signing up to found a council ({value} so far)"
    if kind == "council":
        return f"that the {COUNCIL_NAME} has {value} members"
    if kind == "law":
        rule = REGISTRY.get(ref.rsplit(":", 1)[-1])
        if rule is None or not isinstance(value, int):
            return None
        return "that " + rule.belief_text(value)
    return None


# -- validation and application ------------------------------------------------------------------


def _target(sim: Simulation, ref: str | None) -> FoundingDrive | Institution | None:
    for drive in sim.state.drives:
        if drive.id == ref:
            return drive
    for inst in sim.state.institutions:
        if inst.id == ref:
            return inst
    return None


def validate(sim: Simulation, c: Citizen, a: Action) -> str | None:
    cfg = sim.cfg.institutions
    if not cfg.enabled:
        return "there are no institutions in this world"
    if not c.is_adult:
        return "too young"
    if a.kind == ActionKind.FOUND:
        if not cfg.founding_allowed:
            return "founding a council is not allowed"
        if a.institution_id != InstitutionKind.COUNCIL.value:
            return "unknown kind of institution"
        if council(sim) is not None:
            return "the town already has a council"
        square = sim.first_location(LocationKind.SQUARE)
        if c.location_id != square.id:
            return "not at the town square"
        return None
    target = _target(sim, a.institution_id)
    if target is None:
        return "no such council or drive"
    if c.location_id != target.location_id:
        return "not at the meeting place"
    if a.kind == ActionKind.JOIN:
        if isinstance(target, FoundingDrive):
            return "already signed" if c.id in target.signer_ids else None
        if target.procedure != Procedure.MAJORITY:
            return "the council does not take members"
        return "already a member" if c.id in target.member_ids else None
    if a.kind == ActionKind.ATTEND:
        if not isinstance(target, Institution) or c.id not in target.member_ids:
            return "not a member"
        return None
    return "unknown action"


def apply_actions(sim: Simulation, by_kind: dict[ActionKind, list[Action]]) -> None:
    """Found, sign and join in this tick's priority order; mark attendance."""
    for a in by_kind.get(ActionKind.FOUND, []):
        c = sim.citizens[a.citizen_id]
        drive = active_drive(sim)
        if council(sim) is not None:
            _done(sim, c, "found", "too late")
        elif drive is None:
            _start_drive(sim, c)
        elif c.id in drive.signer_ids:
            _done(sim, c, "found", "already signed")
        else:
            _sign(sim, drive, c)  # learned of another drive on arrival
    for a in by_kind.get(ActionKind.JOIN, []):
        c = sim.citizens[a.citizen_id]
        target = _target(sim, a.institution_id)
        if isinstance(target, FoundingDrive):
            if c.id not in target.signer_ids:
                _sign(sim, target, c)
            else:
                _done(sim, c, "join", "already signed")
        elif isinstance(target, Institution):
            if c.id not in target.member_ids:
                join(sim, target, c)
            _done(sim, c, "join", "ok")
        else:
            _done(sim, c, "join", "drive already closed")
    for a in by_kind.get(ActionKind.ATTEND, []):
        c = sim.citizens[a.citizen_id]
        c.activity = Activity.ATTENDING_MEETING


def _done(sim: Simulation, c: Citizen, action: str, outcome: str) -> None:
    c.intention = None
    c.activity = Activity.IDLE
    sim.history(c, action, outcome)


def _start_drive(sim: Simulation, c: Citizen) -> None:
    cfg = sim.cfg.institutions
    tick = sim.clock.tick
    seq = sim.civic_stats.drives_started
    drive = FoundingDrive(
        id=f"drive-{seq}",
        kind=InstitutionKind.COUNCIL,
        organizer_id=c.id,
        location_id=c.location_id or sim.first_location_id("square"),
        signer_ids=[c.id],
        needed=needed_signatures(sim),
        started_tick=tick,
        expires_tick=tick + round(cfg.drive_days * sim.clock.ticks_per_day),
    )
    sim.state.drives.append(drive)
    sim.civic_stats.drives_started += 1
    if c.civic is not None:
        c.civic.organised_day = sim.clock.day
    ev = sim.emit(
        EventType.DRIVE_STARTED,
        f"{c.name} is gathering signatures to found a {COUNCIL_NAME.lower()} "
        f"({drive.needed} needed).",
        [c.id],
        drive.location_id,
        data={"drive_id": drive.id, "needed": drive.needed},
        importance=0.8,
    )
    remember(
        c,
        tick,
        MemoryKind.LIFE_EVENT,
        "I started gathering signatures to found a town council.",
        0.7,
        0.4,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["civic", "council"],
        capacity=sim.cfg.memory.capacity,
    )
    believe(c, f"drive:{drive.id}", 1, KnowledgeSource.EXPERIENCE, tick)
    believe(c, "signed_drive", drive.id, KnowledgeSource.EXPERIENCE, tick)
    _done(sim, c, "found", "drive started")
    post_notices(sim)
    _check_drive(sim, drive)


def _sign(sim: Simulation, drive: FoundingDrive, c: Citizen) -> None:
    drive.signer_ids.append(c.id)
    sim.emit(
        EventType.DRIVE_SIGNED,
        f"{c.name} signed up to found a {COUNCIL_NAME.lower()} "
        f"({len(drive.signer_ids)} of {drive.needed}).",
        [c.id, drive.organizer_id],
        drive.location_id,
        data={"drive_id": drive.id, "signatures": len(drive.signer_ids), "needed": drive.needed},
        importance=0.5,
    )
    believe(
        c, f"drive:{drive.id}", len(drive.signer_ids), KnowledgeSource.EXPERIENCE, sim.clock.tick
    )
    believe(c, "signed_drive", drive.id, KnowledgeSource.EXPERIENCE, sim.clock.tick)
    _done(sim, c, "join", "signed")
    _check_drive(sim, drive)
    post_notices(sim)


def _check_drive(sim: Simulation, drive: FoundingDrive) -> None:
    if len(drive.signer_ids) < drive.needed or drive not in sim.state.drives:
        return
    sim.state.drives.remove(drive)
    found(sim, drive.kind, drive.location_id, list(drive.signer_ids), Procedure.MAJORITY)


def found(
    sim: Simulation,
    kind: InstitutionKind,
    location_id: str,
    founder_ids: list[str],
    procedure: Procedure,
    leader_id: str | None = None,
) -> Institution:
    tick = sim.clock.tick
    seq = sim.civic_stats.institutions_founded
    inst = Institution(
        id=f"inst-{kind.value}-{seq}",
        name=COUNCIL_NAME if seq == 0 else f"{COUNCIL_NAME} ({seq + 1})",
        kind="institution",
        institution_kind=kind,
        location_id=location_id,
        procedure=procedure,
        founded_tick=tick,
        founder_ids=list(founder_ids),
        member_ids=list(founder_ids),
        leader_id=leader_id,
        leader_since_tick=tick if leader_id else None,
        next_election_day=sim.clock.day,
        objectives=["decide the town's rules"],
    )
    sim.add_institution(inst)
    sim.civic_stats.institutions_founded += 1
    names = ", ".join(sim.name_of(cid) for cid in founder_ids[:6])
    how = "rules by decree" if procedure == Procedure.DECREE else "decides by majority vote"
    ev = sim.emit(
        EventType.INSTITUTION_FOUNDED,
        f"The {inst.name} was founded by {names}; it {how}.",
        list(founder_ids),
        location_id,
        data={
            "institution_id": inst.id,
            "members": len(founder_ids),
            "procedure": procedure.value,
        },
        importance=1.0,
    )
    inst.record(tick, f"Founded by {names}")
    for cid in founder_ids:
        c = sim.citizens[cid]
        believe(c, f"council:{inst.id}", len(founder_ids), KnowledgeSource.EXPERIENCE, tick)
        remember(
            c,
            tick,
            MemoryKind.ACHIEVEMENT,
            f"We founded the {inst.name}.",
            0.8,
            0.6,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            tags=["civic", "council", inst.id],
            capacity=sim.cfg.memory.capacity,
        )
    for given in sim.cfg.institutions.founding_laws:
        _start_with(sim, inst, given)
    post_notices(sim)
    return inst


def check_founding_laws(sim: Simulation) -> None:
    """Refuse a config whose founding laws no council in this town could pass."""
    for given in sim.cfg.institutions.founding_laws:
        if given.rule_type not in rule_types(sim) or given.rule_type not in REGISTRY:
            raise ValueError(f"a council in this town cannot have the law {given.rule_type!r}")
        rule = REGISTRY[given.rule_type]
        try:
            rule.title(given.params)
            given.params[rule.main_param]
        except KeyError as exc:
            raise ValueError(f"the founding law {given.rule_type!r} needs {exc}") from exc


def _start_with(sim: Simulation, inst: Institution, given: FoundingLaw) -> None:
    """Put a law in force that nobody voted on (an experiment's config)."""
    tick, rule = sim.clock.tick, REGISTRY[given.rule_type]
    value = given.params[rule.main_param]
    law = Law(
        id=f"{inst.id}-law-{inst.next_law_seq}",
        rule_type=given.rule_type,
        params=dict(given.params),
        title=rule.title(given.params),
        enacted_tick=tick,
    )
    inst.next_law_seq += 1
    inst.laws.append(law)
    inst.rules[law.rule_type] = law.title
    sim.civic_stats.laws_enacted += 1
    sim.emit(
        EventType.LAW_ENACTED,
        f"The {inst.name} starts out with a law: {law.title}.",
        [],
        inst.location_id,
        data={
            "institution_id": inst.id,
            "law_id": law.id,
            "rule_type": law.rule_type,
            rule.main_param: value,
        },
        importance=0.9,
    )
    inst.record(tick, f"In force from the start: {law.title}")
    rule.on_enact(sim, inst, law)
    for cid in inst.member_ids:
        key = f"law:{inst.id}:{law.rule_type}"
        believe(sim.citizens[cid], key, value, KnowledgeSource.EXPERIENCE, tick)


def join(sim: Simulation, inst: Institution, c: Citizen) -> None:
    inst.member_ids.append(c.id)
    tick = sim.clock.tick
    sim.emit(
        EventType.MEMBER_JOINED,
        f"{c.name} joined the {inst.name} ({len(inst.member_ids)} members).",
        [c.id],
        inst.location_id,
        data={"institution_id": inst.id, "members": len(inst.member_ids)},
        importance=0.45,
    )
    inst.record(tick, f"{c.name} joined")
    believe(c, f"council:{inst.id}", len(inst.member_ids), KnowledgeSource.EXPERIENCE, tick)
    remember(
        c,
        tick,
        MemoryKind.LIFE_EVENT,
        f"I joined the {inst.name}.",
        0.6,
        0.3,
        KnowledgeSource.EXPERIENCE,
        tags=["civic", "council", inst.id],
        capacity=sim.cfg.memory.capacity,
    )


def leave(sim: Simulation, inst: Institution, c: Citizen, reason: str) -> None:
    if c.id not in inst.member_ids:
        return
    inst.member_ids.remove(c.id)
    tick = sim.clock.tick
    if inst.leader_id == c.id:
        inst.leader_id = None
        inst.leader_since_tick = None
    if c.alive:
        sim.emit(
            EventType.MEMBER_LEFT,
            f"{c.name} left the {inst.name} ({reason}).",
            [c.id],
            inst.location_id,
            data={"institution_id": inst.id, "members": len(inst.member_ids), "reason": reason},
            importance=0.45,
        )
        remember(
            c,
            tick,
            MemoryKind.LIFE_EVENT,
            f"I left the {inst.name}.",
            0.5,
            -0.2,
            KnowledgeSource.EXPERIENCE,
            tags=["civic", "council", inst.id],
            capacity=sim.cfg.memory.capacity,
        )
    inst.record(tick, f"{c.name} left ({reason})")


def on_death(sim: Simulation, c: Citizen) -> None:
    if not sim.cfg.institutions.enabled:
        return
    for drive in sim.state.drives:
        if c.id in drive.signer_ids:
            drive.signer_ids.remove(c.id)
    for inst in sim.state.institutions:
        was_ruler = inst.procedure == Procedure.DECREE and inst.leader_id == c.id
        leave(sim, inst, c, "died")
        if was_ruler:
            inst.procedure = Procedure.MAJORITY
            sim.emit(
                EventType.LEADER_ELECTED,
                f"The ruler {c.name} died; the {inst.name} now decides by majority vote "
                "and is open to members.",
                [c.id],
                inst.location_id,
                data={
                    "institution_id": inst.id,
                    "procedure": inst.procedure.value,
                    "winner": None,
                },
                importance=0.9,
            )
            inst.record(sim.clock.tick, "The ruler died; majority rule")
    post_notices(sim)


def install_ruler(sim: Simulation) -> None:
    """Experiments: a config-assigned ruler founds a council that decides by decree."""
    cfg = sim.cfg.institutions
    if not cfg.enabled or cfg.ruler == RulerMode.NONE:
        return
    adults = [c for c in sim.state.citizens if c.alive and c.is_adult]
    if not adults:
        return
    if cfg.ruler == RulerMode.CITIZEN:
        ruler = adults[min(cfg.ruler_index, len(adults) - 1)]
    else:
        ruler = max(adults, key=lambda c: (philosopher_score(c), c.id))
    square = sim.first_location(LocationKind.SQUARE)
    inst = found(sim, InstitutionKind.COUNCIL, square.id, [ruler.id], Procedure.DECREE, ruler.id)
    for c in sim.state.citizens:
        believe(c, f"council:{inst.id}", 1, KnowledgeSource.INNATE, sim.clock.tick)


def philosopher_score(c: Citizen) -> float:
    """Mean of wisdom (openness, conscientiousness, curiosity) and benevolence
    (empathy, honesty, agreeableness)."""
    p = c.personality
    wisdom = (p.openness + p.conscientiousness + p.curiosity) / 3
    benevolence = (p.empathy + p.honesty + p.agreeableness) / 3
    return round((wisdom + benevolence) / 2, 6)


# -- meetings --------------------------------------------------------------------------------------


def after_actions(sim: Simulation) -> None:
    """Hold the day's meetings at the meeting hour (lifecycle phase 7, last)."""
    if not sim.cfg.institutions.enabled:
        return
    for inst in sim.state.institutions:
        close_ballots(sim, inst)
    if not sim.clock.is_minute(sim.cfg.institutions.meeting_minute):
        return
    for inst in list(sim.state.institutions):
        if inst.last_meeting_day == sim.clock.day:
            continue
        inst.last_meeting_day = sim.clock.day
        if inst.procedure == Procedure.DECREE:
            _decree_session(sim, inst)
        else:
            _session(sim, inst)
    post_notices(sim)


def _attendees(sim: Simulation, inst: Institution) -> list[Citizen]:
    people = [
        sim.citizens[cid]
        for cid in inst.member_ids
        if sim.citizens[cid].alive
        and sim.citizens[cid].location_id == inst.location_id
        and sim.citizens[cid].activity != Activity.SLEEPING
    ]
    people.sort(key=lambda c: sim.priority.get(c.id, 0))
    return people


def quorum(sim: Simulation, inst: Institution) -> int:
    return max(2, math.ceil(sim.cfg.institutions.quorum_share * len(inst.member_ids)))


def _session(sim: Simulation, inst: Institution) -> None:
    present = _attendees(sim, inst)
    need = quorum(sim, inst)
    if len(present) < need:
        inst.meetings_failed += 1
        sim.emit(
            EventType.MEETING_FAILED,
            f"The {inst.name} could not meet: {len(present)} of {len(inst.member_ids)} "
            f"members came ({need} needed).",
            [c.id for c in present],
            inst.location_id,
            data={"institution_id": inst.id, "attendance": len(present), "quorum": need},
            importance=0.3,
        )
        _dismiss(present)
        return
    inst.meetings_held += 1
    for c in present:
        _learn_council(sim, inst, c)
    if inst.leader_id is None or sim.clock.day >= inst.next_election_day:
        _election(sim, inst, present)
    decided: list[str] = []
    for _ in range(sim.cfg.institutions.proposals_per_meeting):
        title = _agenda_item(sim, inst, present)
        if title is None:
            break
        decided.append(title)
    sim.emit(
        EventType.MEETING_HELD,
        f"The {inst.name} met with {len(present)} of {len(inst.member_ids)} members"
        + (f": {'; '.join(decided)}." if decided else "; nothing was proposed."),
        [c.id for c in present],
        inst.location_id,
        data={
            "institution_id": inst.id,
            "attendance": len(present),
            "members": len(inst.member_ids),
            "decisions": len(decided),
            "treasury": inst.balance,
        },
        importance=0.5,
    )
    _dismiss(present)


def _dismiss(people: list[Citizen]) -> None:
    for c in people:
        if c.intention is not None and c.intention.kind == IntentionKind.ATTEND_MEETING:
            c.intention = None
        if c.activity == Activity.ATTENDING_MEETING:
            c.activity = Activity.IDLE


def _learn_council(sim: Simulation, inst: Institution, c: Citizen) -> None:
    """Members at a meeting hear the treasury and the laws in force."""
    tick = sim.clock.tick
    obs = KnowledgeSource.OBSERVATION
    believe(c, f"council:{inst.id}", len(inst.member_ids), obs, tick)
    believe(c, f"treasury:{inst.id}", inst.balance, obs, tick)
    believe(c, "population", len(sim.alive), obs, tick)
    # The agenda includes the current laws. It corrects stale beliefs about repeals.
    for key in list(c.beliefs):
        if key.startswith(f"law:{inst.id}:") and inst.law_of(key.rsplit(":", 1)[-1]) is None:
            believe(c, key, 0, obs, tick)
    for law in inst.laws:
        main = REGISTRY[law.rule_type].main_param
        believe(c, f"law:{inst.id}:{law.rule_type}", law.params[main], obs, tick)


def _election(sim: Simulation, inst: Institution, present: list[Citizen]) -> None:
    cfg = sim.cfg.institutions
    rng = sim.rng.civics

    def stand(c: Citizen) -> float:
        p = c.personality
        return 0.5 * p.ambition + 0.5 * p.status_desire + 0.15 * p.extraversion

    candidates = [c for c in present if stand(c) >= 0.55 or c.id == inst.leader_id]
    if not candidates:
        candidates = [max(present, key=lambda c: (stand(c), c.id))]
    tally: dict[str, int] = {c.id: 0 for c in candidates}
    for voter in present:
        best_id = candidates[0].id
        best = -1e9
        for cand in candidates:
            if cand.id == voter.id:
                score = 0.3 + 0.4 * voter.personality.status_desire
            else:
                rel = voter.relationships.get(cand.id)
                score = (
                    rel.affinity + 0.5 * (rel.trust - 0.5) + 0.3 * rel.familiarity
                    if rel is not None
                    else -0.1
                )
                if cand.id == inst.leader_id:
                    score += 0.1 * voter.personality.loyalty
            score += rng.gauss(0.0, cfg.vote_noise)
            if score > best:
                best, best_id = score, cand.id
        tally[best_id] += 1
        _cast(voter, sim.clock.tick, "Election of a leader", best_id, best, {})
    order = {c.id: i for i, c in enumerate(present)}
    winner_id = sorted(tally, key=lambda cid: (-tally[cid], order[cid]))[0]
    previous = inst.leader_id
    inst.leader_id = winner_id
    if winner_id != previous:
        inst.leader_since_tick = sim.clock.tick
    inst.next_election_day = sim.clock.day + cfg.term_days
    winner = sim.citizens[winner_id]
    record = VoteRecord(
        tick=sim.clock.tick,
        day=sim.clock.day,
        kind="election",
        title=f"Election of a leader: {winner.name}",
        attendance=len(present),
        members=len(inst.member_ids),
        passed=True,
        tally=tally,
        winner_id=winner_id,
    )
    inst.add_vote(record)
    sim.civic_stats.votes_held += 1
    again = " again" if winner_id == previous else ""
    ev = sim.emit(
        EventType.LEADER_ELECTED,
        f"{winner.name} was elected{again} to lead the {inst.name} "
        f"({tally[winner_id]} of {len(present)} votes).",
        [winner_id],
        inst.location_id,
        data={
            "institution_id": inst.id,
            "winner": winner_id,
            "votes": tally[winner_id],
            "attendance": len(present),
            "candidates": len(candidates),
        },
        importance=0.8,
    )
    inst.record(sim.clock.tick, f"{winner.name} elected leader")
    remember(
        winner,
        sim.clock.tick,
        MemoryKind.ACHIEVEMENT,
        f"I was elected to lead the {inst.name}.",
        0.8,
        0.7,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["civic", "council", inst.id],
        capacity=sim.cfg.memory.capacity,
    )


def _cast(c: Citizen, tick: int, title: str, vote: str, support: float, factors: Factors) -> None:
    if c.civic is None:
        return
    c.civic.recent_votes.append(
        CastVote(
            tick=tick,
            title=title,
            vote=vote,
            support=round(support, 4),
            factors={k: round(v, 4) for k, v in factors.items()},
        )
    )
    if len(c.civic.recent_votes) > VOTES_REMEMBERED:
        del c.civic.recent_votes[: len(c.civic.recent_votes) - VOTES_REMEMBERED]


class Option:
    """A proposal a member could table: enact, change or repeal a law."""

    def __init__(self, action: str, rule_type: str, params: Params, replaces: Law | None) -> None:
        self.action = action  # "law" (enact or change) | "repeal"
        self.rule_type = rule_type
        self.params = params
        # Capture the public terms. Enforcement resolves the live law by id.
        self.replaces = dict(replaces.params) if replaces else None
        self.replaces_id = replaces.id if replaces else None

    @property
    def key(self) -> str:
        values = ",".join(f"{k}={v}" for k, v in sorted(self.params.items()))
        return f"{self.action}:{self.rule_type}:{values}"

    def title(self) -> str:
        rule = REGISTRY[self.rule_type]
        if self.action == "repeal":
            return f"Repeal the {rule.title(self.params).lower()}"
        if self.replaces is not None:
            return f"Change to a {rule.title(self.params).lower()}"
        return f"Introduce a {rule.title(self.params).lower()}"


def rule_types(sim: Simulation) -> list[str]:
    """The kinds of law the council can pass. Laws about theft need thefts."""
    return [*sim.cfg.institutions.rule_types, *crime_laws(sim)]


def options_for(sim: Simulation, inst: Institution, view: Outlook) -> list[Option]:
    out: list[Option] = []
    for rule_type in rule_types(sim):
        rule = REGISTRY.get(rule_type)
        if rule is None:
            continue
        current = inst.law_of(rule_type)
        if current is not None:
            # A law in force is left to settle for a few days before it is revisited.
            age = sim.clock.tick - current.enacted_tick
            if age < sim.cfg.institutions.revisit_days * sim.clock.ticks_per_day:
                continue
            out.append(Option("repeal", rule_type, dict(current.params), current))
        for params in rule.options(view):
            if current is not None and params == current.params:
                continue
            out.append(Option("law", rule_type, params, current))
    return out


def support(view: Outlook, option: Option) -> tuple[float, Factors]:
    """How much the citizen wants this option to pass, with the reasons."""
    rule = REGISTRY[option.rule_type]
    factors: Factors = {}
    if option.action == "repeal":
        for k, v in rule.appraise(view, option.params).items():
            factors[k] = -v
    else:
        factors = dict(rule.appraise(view, option.params))
        if option.replaces is not None:
            for k, v in rule.appraise(view, option.replaces).items():
                factors[k] = factors.get(k, 0.0) - v
    return sum(factors.values()), factors


def _recently_rejected(sim: Simulation, inst: Institution, key: str) -> bool:
    horizon = sim.clock.tick - 3 * sim.clock.ticks_per_day
    for v in inst.votes:
        if v.tick >= horizon and not v.passed and v.kind != "election":
            vkey = f"{v.kind}:{v.rule_type}:" + ",".join(
                f"{k}={x}" for k, x in sorted(v.params.items())
            )
            if vkey == key:
                return True
    return False


def _best_option(
    sim: Simulation, inst: Institution, c: Citizen
) -> tuple[Option, float, Factors] | None:
    view = outlook(sim, c, inst)
    best: tuple[Option, float, Factors] | None = None
    for opt in options_for(sim, inst, view):
        if _recently_rejected(sim, inst, opt.key):
            continue
        s, f = support(view, opt)
        if best is None or s > best[1]:
            best = (opt, s, f)
    return best


def proposals(
    sim: Simulation, inst: Institution, c: Citizen
) -> list[tuple[Option, float, Factors]]:
    """What a member could table, with how much they want each, best first."""
    view = outlook(sim, c, inst)
    pending = [b.rule_type for b in inst.ballots]
    found = [
        (opt, *support(view, opt))
        for opt in options_for(sim, inst, view)
        if opt.rule_type not in pending and not _recently_rejected(sim, inst, opt.key)
    ]
    return sorted(found, key=lambda f: -f[1])  # ties keep the order of the rules


def _wish(sim: Simulation, inst: Institution, c: Citizen) -> tuple[Option, float, Factors] | None:
    """The proposal this member wants to table, if any. Model minds made up
    their minds about it earlier in the day (minds/civic.py)."""
    if c.civic is not None and c.civic.proposal is not None:
        chosen = [p for p in proposals(sim, inst, c) if p[0].key == c.civic.proposal]
        return chosen[0] if chosen else None
    best = _best_option(sim, inst, c)
    return best if best is not None and best[1] > sim.cfg.institutions.propose_threshold else None


def _agenda_item(sim: Simulation, inst: Institution, present: list[Citizen]) -> str | None:
    """One member may table a proposal; everyone present votes. Returns a summary."""
    cfg = sim.cfg.institutions
    rng = sim.rng.civics
    wishes: list[tuple[Citizen, Option, float, Factors]] = []
    for c in present:
        wish = _wish(sim, inst, c)
        if wish is not None:
            wishes.append((c, *wish))
    if not wishes:
        return None
    weights = []
    for c, _opt, s, _f in wishes:
        p = c.personality
        # A model mind may table something it has little to gain from.
        w = max(s, cfg.propose_threshold) * (0.5 + 0.5 * p.extraversion + 0.5 * p.ambition)
        weights.append(w * (2.0 if c.id == inst.leader_id else 1.0))
    proposer, option, own, own_factors = weighted_choice(rng, wishes, weights)
    if proposer.civic is not None:
        proposer.civic.proposal = None if proposer.civic.proposal is None else NOTHING
    title = option.title()
    ballot = Ballot(
        no=inst.next_ballot,
        action=option.action,
        rule_type=option.rule_type,
        params=dict(option.params),
        replaces_id=option.replaces_id,
        title=title,
        proposer_id=proposer.id,
        factors=own_factors,
        attendance=len(present),
    )
    inst.next_ballot += 1
    ask: list[tuple[Citizen, str]] = []
    for voter in present:
        if voter.id == proposer.id:
            ballot.yes.append(voter.id)
            _cast(voter, sim.clock.tick, title, "yes", own, own_factors)
            continue
        s, factors = vote_factors(sim, inst, voter, option, proposer)
        again = partial(_reasons, sim, inst, voter, option, proposer)
        tracking.weighed(sim, voter, "vote", factors, again)
        s += rng.gauss(0.0, cfg.vote_noise)
        vote = "yes" if s > cfg.abstain_band else "no" if s < -cfg.abstain_band else "abstain"
        if uses_model(sim, voter):
            ballot.waiting.append(voter.id)
            ask.append((voter, vote))
        else:
            ballot.count(voter.id, vote)
            _cast(voter, sim.clock.tick, title, vote, s, factors)
    if not ask:
        passed = _count_votes(sim, inst, ballot)
        return (
            f"{title} {'passed' if passed else 'failed'} ({len(ballot.yes)}-{len(ballot.no_votes)})"
        )
    # The vote stays open until those who are still thinking have decided.
    inst.ballots.append(ballot)
    for voter, vote in ask:
        decide_later(sim, voter, "vote", vote, {"council": inst.id, "ballot": ballot.no})
    return f"{title} (still voting)"


def vote_factors(
    sim: Simulation, inst: Institution, voter: Citizen, option: Option, proposer: Citizen
) -> tuple[float, Factors]:
    s, factors = support(outlook(sim, voter, inst), option)
    rel = voter.relationships.get(proposer.id)
    if rel is not None:
        factors["proposer"] = 0.2 * rel.affinity
        s += factors["proposer"]
    return s, factors


def _reasons(
    sim: Simulation, inst: Institution, voter: Citizen, option: Option, proposer: Citizen
) -> Factors:
    return vote_factors(sim, inst, voter, option, proposer)[1]


def open_ballot(sim: Simulation, council_id: str, no: int) -> tuple[Institution, Ballot] | None:
    for inst in sim.state.institutions:
        for ballot in inst.ballots:
            if inst.id == council_id and ballot.no == no:
                return inst, ballot
    return None


def on_the_ballot(inst: Institution, ballot: Ballot) -> Option:
    """The proposal behind a vote that is still open."""
    law = inst.law_of(ballot.rule_type)
    replaces = law if law is not None and law.id == ballot.replaces_id else None
    return Option(ballot.action, ballot.rule_type, dict(ballot.params), replaces)


def late_vote(sim: Simulation, c: Citizen, council_id: str, no: int, vote: str) -> bool:
    """A model mind votes. The last vote settles the matter."""
    found = open_ballot(sim, council_id, no)
    if found is None or c.id not in found[1].waiting:
        return False
    inst, ballot = found
    ballot.waiting.remove(c.id)
    ballot.count(c.id, vote)
    proposer = sim.citizens[ballot.proposer_id]
    s, factors = vote_factors(sim, inst, c, on_the_ballot(inst, ballot), proposer)
    _cast(c, sim.clock.tick, ballot.title, vote, s, factors)
    close_ballots(sim, inst)
    return True


def close_ballots(sim: Simulation, inst: Institution) -> None:
    """Count every vote nobody is still thinking about. The dead do not vote."""
    for ballot in list(inst.ballots):
        ballot.waiting = [v for v in ballot.waiting if sim.citizens[v].alive]
        if not ballot.waiting:
            inst.ballots.remove(ballot)
            _count_votes(sim, inst, ballot)


def _count_votes(sim: Simulation, inst: Institution, ballot: Ballot) -> bool:
    yes, no = ballot.yes, ballot.no_votes
    passed = len(yes) > sim.cfg.institutions.pass_share * (len(yes) + len(no))
    _decide(
        sim,
        inst,
        sim.citizens[ballot.proposer_id],
        on_the_ballot(inst, ballot),
        ballot.factors,
        yes,
        no,
        ballot.abstained,
        ballot.attendance,
        passed,
    )
    return passed


def _decree_session(sim: Simulation, inst: Institution) -> None:
    """A ruler decides alone. They hear every adult (each one's support for each
    option, from that adult's own outlook) and weigh what they hear against
    their own view by their benevolence."""
    ruler = sim.citizens.get(inst.leader_id or "")
    if ruler is None or not ruler.alive:
        return
    inst.meetings_held += 1
    _learn_council(sim, inst, ruler)
    p = ruler.personality
    benevolence = (p.empathy + p.honesty + p.agreeableness) / 3
    people = [c for c in sim.alive if c.is_adult and c.id != ruler.id]
    views = {c.id: outlook(sim, c, inst) for c in people}
    own_view = outlook(sim, ruler, inst)
    if ruler.civic is not None and ruler.civic.proposal is not None:
        # A ruler with a model mind has already chosen what to decree today.
        wish = _wish(sim, inst, ruler)
        if wish is not None:
            _cast(ruler, sim.clock.tick, wish[0].title(), "decree", wish[1], wish[2])
            _decide(sim, inst, ruler, wish[0], wish[2], [ruler.id], [], 0, 1, True)
        return
    for _ in range(sim.cfg.institutions.proposals_per_meeting):
        best: tuple[Option, float, Factors] | None = None
        for opt in options_for(sim, inst, own_view):
            if _recently_rejected(sim, inst, opt.key):
                continue
            own, _f = support(own_view, opt)
            heard = [support(views[c.id], opt)[0] for c in people]
            public = sum(heard) / len(heard) if heard else 0.0
            factors = {
                "own_view": (1 - benevolence) * own,
                "the_people": benevolence * public,
            }
            total = sum(factors.values())
            if best is None or total > best[1]:
                best = (opt, total, factors)
        if best is None or best[1] <= sim.cfg.institutions.propose_threshold:
            return
        option, s, factors = best
        _cast(ruler, sim.clock.tick, option.title(), "decree", s, factors)
        _decide(sim, inst, ruler, option, factors, [ruler.id], [], 0, 1, True)


def _decide(
    sim: Simulation,
    inst: Institution,
    proposer: Citizen,
    option: Option,
    factors: Factors,
    yes: list[str],
    no: list[str],
    abstained: int,
    attendance: int,
    passed: bool,
) -> None:
    tick = sim.clock.tick
    title = option.title()
    record = VoteRecord(
        tick=tick,
        day=sim.clock.day,
        kind=option.action,
        title=title,
        proposer_id=proposer.id,
        rule_type=option.rule_type,
        params=dict(option.params),
        yes_ids=list(yes),
        no_ids=list(no),
        abstained=abstained,
        attendance=attendance,
        members=len(inst.member_ids),
        passed=passed,
        factors={k: round(v, 4) for k, v in factors.items()},
    )
    inst.add_vote(record)
    sim.civic_stats.votes_held += 1
    decree = inst.procedure == Procedure.DECREE
    how = "by decree" if decree else f"{len(yes)} to {len(no)}"
    if not passed:
        sim.emit(
            EventType.PROPOSAL_REJECTED,
            f"The {inst.name} rejected {proposer.name}'s proposal: {title} ({how}).",
            [proposer.id],
            inst.location_id,
            data={
                "institution_id": inst.id,
                "rule_type": option.rule_type,
                "yes": len(yes),
                "no": len(no),
                "abstained": abstained,
            },
            importance=0.55,
        )
        inst.record(tick, f"Rejected: {title} ({how})")
    elif option.action == "repeal":
        law = inst.law_of(option.rule_type)
        if law is not None and law.id == option.replaces_id:
            _retire(sim, inst, law)
        sim.civic_stats.laws_repealed += 1
        sim.emit(
            EventType.LAW_REPEALED,
            f"The {inst.name} repealed the {REGISTRY[option.rule_type].label.lower()} "
            f"({how}), proposed by {proposer.name}.",
            [proposer.id],
            inst.location_id,
            data={
                "institution_id": inst.id,
                "rule_type": option.rule_type,
                "yes": len(yes),
                "no": len(no),
            },
            importance=0.75,
        )
        inst.record(tick, f"Repealed: {REGISTRY[option.rule_type].label} ({how})")
    else:
        current = inst.law_of(option.rule_type)
        if current is not None and current.id == option.replaces_id:
            _retire(sim, inst, current)
        law = Law(
            id=f"{inst.id}-law-{inst.next_law_seq}",
            rule_type=option.rule_type,
            params=dict(option.params),
            title=REGISTRY[option.rule_type].title(option.params),
            enacted_tick=tick,
            proposer_id=proposer.id,
            votes_for=len(yes),
            votes_against=len(no),
        )
        inst.next_law_seq += 1
        inst.laws.append(law)
        inst.rules[law.rule_type] = law.title
        sim.civic_stats.laws_enacted += 1
        sim.emit(
            EventType.LAW_ENACTED,
            f"The {inst.name} passed: {law.title} ({how}), proposed by {proposer.name}.",
            [proposer.id],
            inst.location_id,
            data={
                "institution_id": inst.id,
                "law_id": law.id,
                "rule_type": law.rule_type,
                "yes": len(yes),
                "no": len(no),
                REGISTRY[law.rule_type].main_param: law.params[REGISTRY[law.rule_type].main_param],
            },
            importance=0.9,
        )
        inst.record(tick, f"Passed: {law.title} ({how})")
        REGISTRY[law.rule_type].on_enact(sim, inst, law)
    for cid in [*yes, *no]:
        c = sim.citizens[cid]
        voted = "for" if cid in yes else "against"
        outcome = "passed" if passed else "was rejected"
        happy = (cid in yes) == passed
        remember(
            c,
            tick,
            MemoryKind.EPISODIC,
            f"The council vote on '{title}' {outcome}; I voted {voted}."
            if not decree
            else f"I decreed: {title}.",
            0.5,
            0.3 if happy else -0.3,
            KnowledgeSource.EXPERIENCE,
            tags=["civic", "council", inst.id, option.rule_type],
            capacity=sim.cfg.memory.capacity,
        )
        if passed:
            main = REGISTRY[option.rule_type].main_param
            value = 0 if option.action == "repeal" else option.params[main]
            believe(c, f"law:{inst.id}:{option.rule_type}", value, KnowledgeSource.EXPERIENCE, tick)


def _retire(sim: Simulation, inst: Institution, law: Law) -> None:
    inst.laws.remove(law)
    law.repealed_tick = sim.clock.tick
    inst.repealed.append(law)
    inst.rules.pop(law.rule_type, None)
    if len(inst.repealed) > 40:
        del inst.repealed[: len(inst.repealed) - 40]


def enact_law(
    sim: Simulation, inst: Institution, rule_type: str, params: Params, proposer: Citizen
) -> Law:
    """Put a law in force as if `proposer` had passed it unopposed.

    For tests and future mid-run interventions (experiments); citizens' own
    laws come from meetings.
    """
    option = Option("law", rule_type, dict(params), inst.law_of(rule_type))
    _decide(sim, inst, proposer, option, {}, [proposer.id], [], 0, 1, True)
    law = inst.law_of(rule_type)
    assert law is not None
    return law
