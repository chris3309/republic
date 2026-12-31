"""Punishment and guards: what the council's laws against theft do.

A theft is punished only while a law against theft is in force (and was when it
happened), and only when

- a guard on duty saw who did it: at once; or
- enough people believe the same person did it, checked every morning: at least
  `least_believers` adults, and at least `believers_share` of all other adults,
  each at least `sure_enough` of it.

The council cannot know who really did it, so it fines whoever is named. The
fine goes through the ledger with the reason `theft_fine`; people who cannot
pay it all pay what they have. Where the law spares the hungry, those who were
hungry enough at the time are let off.

Guards are adults out of work whom the council pays from its treasury, with the
reason `guard_wage`, for every tick they are on their round.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from republic.agents import advice
from republic.agents.citizen import Activity, Citizen
from republic.agents.knowledge import money_need
from republic.agreements.keeping import is_immune
from republic.crime.models import Guard, Theft
from republic.crime.record import (
    FINED_KEY,
    THEFT_KEY,
    accusations,
    believed_law,
    goods,
    guard_post,
    on_duty,
    talked_about,
)
from republic.economy.business import BusinessKind
from republic.events.models import EventType
from republic.institutions.models import Institution, Law
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.rumours import tracking
from republic.simulation.state import Notice
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

FINE_REASON = "theft_fine"
WAGE_REASON = "guard_wage"
FINE_LAW = "theft_fine"
GUARD_LAW = "guards"
MERCY_LAW = "leniency"
NOTICE = "fine"  # kind of notice on the board
NOTICE_DAYS = 3
GUARD_TEMPERATURE = 0.2


def law_in_force(sim: Simulation, rule_type: str) -> tuple[Institution, Law] | None:
    for inst in sim.state.institutions:
        law = inst.law_of(rule_type)
        if law is not None:
            return inst, law
    return None


# -- accusations and fines ------------------------------------------------------


def believers(sim: Simulation, theft: Theft) -> dict[str, int]:
    """How many adults firmly believe each person did it. The accused and the
    thief do not count: they have their own reasons."""
    key = THEFT_KEY + theft.id
    named: dict[str, int] = {}
    for c in sim.alive:
        b = c.beliefs.get(key)
        if b is None or not c.is_adult or c.id == theft.thief_id:
            continue
        if b.confidence >= sim.cfg.crime.sure_enough and b.value != c.id:
            named[str(b.value)] = named.get(str(b.value), 0) + 1
    return named


def enough(sim: Simulation) -> int:
    """How many believers it takes to hold someone to have done it."""
    cfg = sim.cfg.crime
    adults = sum(c.is_adult for c in sim.alive)
    return max(cfg.least_believers, math.ceil(cfg.believers_share * (adults - 1)))


def consider(sim: Simulation, theft: Theft) -> bool:
    """Punish someone for this theft if there is a law and enough to go on."""
    found = law_in_force(sim, FINE_LAW)
    if found is None or theft.punished_id is not None:
        return False
    inst, law = found
    if not was_illegal(inst, theft):
        return False
    if theft.guard_id is not None:
        accused, said_so = theft.thief_id, 1
    else:
        named = believers(sim, theft)
        if not named:
            return False
        accused = min(named, key=lambda cid: (-named[cid], cid))
        said_so = named[accused]
        if said_so < enough(sim):
            return False
    if is_immune(sim, accused) or not sim.citizens[accused].alive:
        return False
    _punish(sim, inst, law, theft, accused, said_so)
    return True


def was_illegal(inst: Institution, theft: Theft) -> bool:
    """Whether the council's law fined theft when it happened. A law that was
    only replaced by another one, with a different fine, counts as well."""
    return any(
        law.rule_type == FINE_LAW
        and law.enacted_tick <= theft.tick
        and (law.repealed_tick is None or theft.tick < law.repealed_tick)
        for law in (*inst.laws, *inst.repealed)
    )


def _spared(sim: Simulation, theft: Theft, accused: str) -> bool:
    found = law_in_force(sim, MERCY_LAW)
    return found is not None and theft.around.get(accused, 0.0) >= found[1].params["hunger"]


def _punish(
    sim: Simulation, inst: Institution, law: Law, theft: Theft, accused: str, said_so: int
) -> None:
    c = sim.citizens[accused]
    stats = sim.state.crime.stats
    theft.punished_id, theft.punished_tick, theft.believers = accused, sim.clock.tick, said_so
    victim = sim.name_of(theft.victim_id)
    why = (
        f"{sim.name_of(theft.guard_id)}, on guard, saw it"
        if theft.guard_id is not None
        else f"{said_so} people say so"
    )
    data: dict[str, int | float | str | bool | None] = {
        "theft_id": theft.id,
        "institution_id": inst.id,
        "law_id": law.id,
        "believers": said_so,
        "guard_id": theft.guard_id,
        "guilty": accused == theft.thief_id,
    }
    if _spared(sim, theft, accused):
        theft.forgiven = True
        stats.forgiven += 1
        sim.emit(
            EventType.THEFT_FORGIVEN,
            f"{inst.name} let {c.name} off for stealing {goods(theft)} from {victim} ({why}): "
            "they were hungry.",
            [c.id],
            inst.location_id,
            data=data,
            importance=0.65,
        )
        return
    if theft.invented:
        tracking.fined(sim, THEFT_KEY + theft.id, accused)
    theft.fine = law.params["amount"]
    # A victim who died, or a shop that closed, cannot be paid: the treasury gets it.
    payee = inst.id
    if law.params.get("to_victim", 0) and theft.victim_id != accused:
        person, shop = sim.citizens.get(theft.victim_id), sim.businesses.get(theft.victim_id)
        if (person is not None and person.alive) or (shop is not None and shop.is_open):
            payee = theft.victim_id
    paid = min(theft.fine, c.balance)
    if paid > 0:
        tx = sim.ledger.transfer(c.id, payee, paid, FINE_REASON, ref=theft.id)
        advice.council_dealt(sim, c.id, -paid)
        theft.fine_paid, theft.fine_transaction_seq = paid, tx.seq
        c.fines_paid += paid
        stats.fines_paid += paid
        if payee == inst.id:
            law.collected += paid
        else:
            law.paid_out += paid
    stats.fined += 1
    if accused != theft.thief_id:
        stats.wrongly_fined += 1
    innocent = accused != theft.thief_id
    rest = "" if paid == theft.fine else f" They could only pay {paid}."
    if theft.invented:  # the event log knows better than the council
        rest += " But there had been no theft."
    elif innocent:
        rest += f" But it was {sim.name_of(theft.thief_id)}."
    event = sim.emit(
        EventType.THEFT_PUNISHED,
        f"{inst.name} fined {c.name} {theft.fine} credits for stealing {goods(theft)} from "
        f"{victim} ({why}).{rest}",
        [c.id, *([theft.victim_id] if theft.victim_id in sim.citizens else [])],
        inst.location_id,
        data={**data, "fine": theft.fine, "paid": paid, "payee": payee},
        importance=0.75,
    )
    c.emotion.valence = max(-1.0, c.emotion.valence - (0.4 if innocent else 0.25))
    remember(
        c,
        sim.clock.tick,
        MemoryKind.GRIEVANCE,
        f"I was fined {theft.fine} credits for stealing from {victim}"
        + (", and I did not do it." if innocent else "."),
        0.8,
        -0.8 if innocent else -0.6,
        KnowledgeSource.EXPERIENCE,
        event_seq=event.seq,
        tags=["theft", "fine", inst.id],
        capacity=sim.cfg.memory.capacity,
    )
    for cid in dict.fromkeys((accused, theft.victim_id, theft.guard_id or "")):
        knows = sim.citizens.get(cid)
        if knows is not None and knows.alive:
            believe(
                knows, FINED_KEY + theft.id, theft.fine, KnowledgeSource.EXPERIENCE, sim.clock.tick
            )
    post_notices(sim)


def post_notices(sim: Simulation) -> None:
    """The board says who was fined over the last days."""
    since = sim.clock.tick - NOTICE_DAYS * sim.clock.ticks_per_day
    sim.state.notices = [n for n in sim.state.notices if n.kind != NOTICE] + [
        Notice(business_id=t.id, kind=NOTICE, value=t.fine, posted_tick=t.punished_tick)
        for t in talked_about(sim)
        if t.punished_tick is not None and not t.forgiven and t.punished_tick >= since
    ]


# -- guards -----------------------------------------------------------------------------


def keep_guards(sim: Simulation, inst: Institution, law: Law) -> None:
    """Every morning, after the taxes are in: fill the posts the law provides
    for, or give them up, and set today's pay aside before any aid is paid."""
    state = sim.state.crime
    # An experiment can switch theft off half-way; nobody needs guards then.
    posts = law.params["count"] if sim.cfg.crime.enabled else 0
    wage = law.params["wage_per_tick"]
    for guard in list(state.guards):
        c = sim.citizens[guard.citizen_id]
        why = None
        if c.employer_id is not None:
            why = "found other work"
        elif len(state.guards) > posts:
            why = "there are fewer posts"
        elif guard.unpaid_ticks > 0:
            why = "they were not paid"
        guard.unpaid_ticks = 0
        if why is not None:
            dismiss(sim, c, why)
    pay = wage * _shift_ticks(sim)
    # A council that cannot pay for the day takes nobody on.
    free = min(posts - len(state.guards), inst.balance // max(1, pay) - len(state.guards))
    if free > 0:
        _hire(sim, inst, law, free)
    inst.set_aside = min(inst.balance, pay * len(state.guards))


def _hire(sim: Simulation, inst: Institution, law: Law, free: int) -> None:
    state = sim.state.crime
    wage = law.params["wage_per_tick"]
    willing = [c for c in sim.alive if _wants_post(sim, c)]
    # The council picks the people the town trusts most.
    willing.sort(key=lambda c: (-round(c.trustworthiness, 4), c.id))
    for c in willing[:free]:
        state.guards.append(Guard(citizen_id=c.id, since_tick=sim.clock.tick))
        c.days_unemployed = 0
        c.emotion.valence = min(1.0, c.emotion.valence + 0.15)
        sim.emit(
            EventType.GUARD_HIRED,
            f"{inst.name} took {c.name} on as a town guard for {wage} credits per tick.",
            [c.id],
            inst.location_id,
            data={"institution_id": inst.id, "law_id": law.id, "wage": wage},
            importance=0.6,
        )
        remember(
            c,
            sim.clock.tick,
            MemoryKind.LIFE_EVENT,
            "I became a town guard.",
            0.7,
            0.4,
            KnowledgeSource.EXPERIENCE,
            tags=["guard", inst.id],
            capacity=sim.cfg.memory.capacity,
        )


def _shift_ticks(sim: Simulation) -> int:
    cfg = sim.cfg.crime
    return max(1, sim.clock.ticks_for_minutes(cfg.guard_end_minute - cfg.guard_start_minute))


def _wants_post(sim: Simulation, c: Citizen) -> bool:
    """Whether someone out of work who knows of the posts applies today."""
    if not c.is_adult or c.employer_id is not None or guard_post(sim, c) is not None:
        return False
    if believed_law(c, GUARD_LAW) <= 0:
        return False
    p = c.personality
    x = (
        -0.35
        + 0.7 * money_need(sim, c)
        + 0.2 * p.status_desire
        + 0.2 * p.risk_tolerance
        + 0.2 * p.aggressiveness
        - 0.2 * (1.0 - p.conscientiousness)
    )
    return sim.rng.crime.random() < 1.0 / (1.0 + math.exp(-x / GUARD_TEMPERATURE))


def dismiss(sim: Simulation, c: Citizen, why: str) -> None:
    state = sim.state.crime
    state.guards = [g for g in state.guards if g.citizen_id != c.id]
    if not c.alive:
        return
    sim.emit(
        EventType.GUARD_LEFT,
        f"{c.name} is no longer a town guard: {why}.",
        [c.id],
        c.location_id,
        data={"reason": why},
        importance=0.5,
    )


def beat(sim: Simulation, c: Citizen) -> str:
    """Where a guard should be this hour: the round leads past the square and
    every open shop, and each guard is at a different stop."""
    stops = [sim.first_location(LocationKind.SQUARE).id]
    stops += [b.location_id for b in sim.open_businesses if b.business_kind == BusinessKind.GROCERY]
    stops.append(sim.first_location(LocationKind.PARK).id)
    place = next(i for i, g in enumerate(sim.state.crime.guards) if g.citizen_id == c.id)
    return stops[(sim.clock.minute_of_day // 60 + place) % len(stops)]


def validate_patrol(sim: Simulation, c: Citizen) -> str | None:
    if guard_post(sim, c) is None:
        return "not a town guard"
    return None if on_duty(sim, c) else "outside duty hours"


def patrol(sim: Simulation, c: Citizen) -> None:
    """One tick on duty, paid from the treasury as long as there is money in it."""
    guard, found = guard_post(sim, c), law_in_force(sim, GUARD_LAW)
    if guard is None or found is None:
        return
    inst, law = found
    wage = law.params["wage_per_tick"]
    c.activity = Activity.WORKING
    c.needs.purpose = min(
        100.0, c.needs.purpose + sim.cfg.scale(sim.cfg.needs.purpose_gain_working)
    )
    if inst.balance < wage:
        guard.unpaid_ticks += 1
        return
    sim.ledger.transfer(inst.id, c.id, wage, WAGE_REASON, ref=law.id)
    inst.set_aside = max(0, inst.set_aside - wage)
    guard.paid += wage
    law.paid_out += wage
    c.income_today += wage
    sim.state.crime.stats.guard_wages += wage


# -- every morning -----------------------------------------------------------------------


def daily(sim: Simulation) -> None:
    """After the council's own business: accusations and the record."""
    cfg = sim.cfg.crime
    state = sim.state.crime
    day = sim.clock.ticks_per_day
    for theft in talked_about(sim):
        if theft.punished_id is None and sim.clock.tick - theft.tick <= cfg.trial_days * day:
            consider(sim, theft)
    if law_in_force(sim, GUARD_LAW) is None:
        for guard in list(state.guards):
            dismiss(sim, sim.citizens[guard.citizen_id], "the council no longer pays for guards")
        for inst in sim.state.institutions:
            inst.set_aside = 0
    since = sim.clock.tick - cfg.history_days * day
    kept = [t for t in state.thefts if t.tick >= since]
    invented = [t for t in state.invented if t.tick >= since]
    if len(kept) < len(state.thefts) or len(invented) < len(state.invented):
        state.stats.archived += len(state.thefts) - len(kept)
        state.thefts, state.invented = kept, invented
        ids = {t.id for t in talked_about(sim)}  # only looked up in, never iterated
        for c in sim.alive:
            for theft_id in accusations(c):
                if theft_id not in ids:
                    del c.beliefs[THEFT_KEY + theft_id]
            for key in [k for k in c.beliefs if k.startswith(FINED_KEY)]:
                if key.removeprefix(FINED_KEY) not in ids:
                    del c.beliefs[key]
    post_notices(sim)
