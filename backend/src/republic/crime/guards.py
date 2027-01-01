"""Town guards: adults out of work whom the council pays to keep watch.

They get their wage from its treasury, with the reason `guard_wage`, for every
tick they are on their round. What a guard sees is enough to punish someone at
once (crime/justice.py).
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from republic.agents.citizen import Activity, Citizen
from republic.agents.knowledge import money_need
from republic.crime.lawbook import GUARD_LAW, law_in_force
from republic.crime.models import Guard
from republic.crime.record import believed_law, guard_post, on_duty, sentence_of
from republic.economy.business import BusinessKind
from republic.events.models import EventType
from republic.institutions.models import Institution, Law
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

WAGE_REASON = "guard_wage"
GUARD_TEMPERATURE = 0.2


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
    if believed_law(c, GUARD_LAW) <= 0 or sentence_of(sim, c) is not None:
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
