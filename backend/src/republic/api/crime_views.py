"""Views of thefts, accusations and guards. Read-only, like the other views."""

from __future__ import annotations

from typing import Literal

from republic.agents.citizen import Citizen
from republic.agreements.keeping import is_immune
from republic.api.refs import person_ref
from republic.api.schemas import CrimeOverview, CrimeRecord, GuardView, SuspectView, TheftView
from republic.crime import justice
from republic.crime.models import Guard, Theft
from republic.crime.record import accusations, goods, guard_post, talked_about
from republic.simulation.engine import Simulation

RECENT = 12  # thefts shown in the overview
RECENT_OF_ONE = 6  # thefts shown for one citizen


def theft_view(sim: Simulation, theft: Theft) -> TheftView:
    outcome: Literal["unpunished", "no_law", "fined", "forgiven"]
    if theft.forgiven:
        outcome = "forgiven"
    elif theft.punished_id is not None:
        outcome = "fined"
    elif any(justice.was_illegal(inst, theft) for inst in sim.state.institutions):
        outcome = "unpunished"
    else:
        outcome = "no_law"
    named = justice.believers(sim, theft)
    return TheftView(
        id=theft.id,
        tick=theft.tick,
        day=theft.tick // sim.clock.ticks_per_day,
        way=theft.way.value,
        goods=goods(theft),
        worth=theft.worth,
        thief=None if theft.invented else person_ref(sim, theft.thief_id),
        victim_id=theft.victim_id,
        victim_name=sim.name_of(theft.victim_id),
        victim_is_citizen=theft.victim_id in sim.citizens,
        seen_by=[person_ref(sim, cid) for cid in theft.seen_by],
        guard=person_ref(sim, theft.guard_id) if theft.guard_id is not None else None,
        noticed=theft.noticed_tick is not None,
        suspects=[
            SuspectView(person=person_ref(sim, cid), believers=n, guilty=cid == theft.thief_id)
            for cid, n in sorted(named.items(), key=lambda item: (-item[1], item[0]))
        ],
        outcome=outcome,
        punished=person_ref(sim, theft.punished_id) if theft.punished_id is not None else None,
        believers_then=theft.believers,
        fine=theft.fine,
        fine_paid=theft.fine_paid,
    )


def _in_order(sim: Simulation) -> list[Theft]:
    """Oldest first, with those that never happened (an experiment's rumours)."""
    return sorted(talked_about(sim), key=lambda t: t.tick)


def _guard_view(sim: Simulation, guard: Guard) -> GuardView:
    return GuardView(
        person=person_ref(sim, guard.citizen_id), since_tick=guard.since_tick, paid=guard.paid
    )


def crime_overview(sim: Simulation) -> CrimeOverview | None:
    """The whole town. None where nobody steals."""
    if not sim.cfg.crime.enabled:
        return None
    state = sim.state.crime
    return CrimeOverview(
        stats=state.stats,
        fines_in_force=justice.law_in_force(sim, justice.FINE_LAW) is not None,
        believers_needed=justice.enough(sim),
        guards=[_guard_view(sim, g) for g in state.guards],
        recent=[theft_view(sim, t) for t in reversed(_in_order(sim)[-RECENT:])],
    )


def crime_record(sim: Simulation, c: Citizen) -> CrimeRecord | None:
    """One citizen: what they did, what was done to them, what people think."""
    if not sim.cfg.crime.enabled:
        return None
    blamed_for = {
        theft_id
        for other in sim.alive
        if other.id != c.id
        for theft_id, belief in accusations(other).items()
        if belief.value == c.id
    }
    theirs = [
        t
        for t in _in_order(sim)
        if c.id in (t.thief_id, t.victim_id, t.punished_id) or t.id in blamed_for
    ]
    guard = guard_post(sim, c)
    return CrimeRecord(
        thefts=c.thefts,
        times_robbed=c.times_robbed,
        fines_paid=c.fines_paid,
        thought_a_thief_by=sum(
            any(b.value == c.id for b in accusations(other).values())
            for other in sim.alive
            if other.id != c.id
        ),
        never_named=is_immune(sim, c.id),
        guard=_guard_view(sim, guard) if guard is not None else None,
        recent=[theft_view(sim, t) for t in reversed(theirs[-RECENT_OF_ONE:])],
    )
