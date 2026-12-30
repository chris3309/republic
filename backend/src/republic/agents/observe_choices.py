"""Project personal knowledge into the values used to choose an intention.

This adapter may read the simulation. Scoring, routine decisions and model
triggers only receive detached data. No live pathfinder or world callbacks.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, StepStatus
from republic.agents.insight_choices import leanings
from republic.agents.knowledge import (
    believed_food_price,
    expected_wage,
    food_price_at,
    known_groceries,
    money_need,
)
from republic.agents.observation import (
    Appointment,
    CitizenObservation,
    CivicObservation,
    ClockView,
    DueStep,
    Friend,
    HeldGoal,
    PersonalNeeds,
    RoutineObservation,
    Shift,
    Shop,
    Traits,
    Vacancy,
)
from republic.agreements.keeping import appointments, can_hand_over, is_immune, owed
from republic.agreements.models import CREDITS, TermKind
from republic.crime.prospects import crime_observation
from republic.crime.record import guard_post
from republic.demographics.care import dependants
from republic.economy.business import SHIFT, BusinessKind
from republic.economy.ledger import FOOD
from republic.institutions import civics
from republic.institutions.models import Procedure
from republic.memory.store import belief_int, belief_value
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def _clock(sim: Simulation) -> ClockView:
    clock = sim.clock
    return ClockView(tick=clock.tick, tick_minutes=clock.tick_minutes, start_time=clock.start_time)


def _shift(sim: Simulation, c: Citizen) -> Shift | None:
    if c.employer_id is None:
        return None
    b = sim.businesses[c.employer_id]
    return Shift(b.id, b.location_id, b.shift_start_minute, b.shift_end_minute, b.owner_id == c.id)


def routine_observation(sim: Simulation, c: Citizen) -> RoutineObservation:
    """Keep this cheap. Most ticks only need to continue an intention."""
    it = c.intention
    return RoutineObservation(
        clock=_clock(sim),
        activity=c.activity,
        stage=c.life_stage,
        home_id=c.home_id,
        location_id=c.location_id,
        energy=c.needs.energy,
        hunger=c.needs.hunger,
        food=c.food,
        exhausted_at=sim.cfg.needs.exhaustion_threshold,
        employer=_shift(sim, c),
        intention=it.kind if it else None,
        expires_tick=it.expires_tick if it else 0,
        work_target=it.business_id if it else None,
    )


def _shops(sim: Simulation, c: Citizen) -> tuple[Shop, ...]:
    opens, closes = SHIFT[BusinessKind.GROCERY]
    shops = []
    for b in known_groceries(sim, c):
        stock = c.beliefs.get(f"stock:food:{b.id}")
        opened = c.beliefs.get(f"open:{b.id}")
        shops.append(
            Shop(
                id=b.id,
                name=b.name,
                location_id=b.location_id,
                price=food_price_at(sim, c, b.id),
                opens=opens,
                closes=closes,
                empty_confidence=stock.confidence if stock and stock.value in (0, False) else 0.0,
                found_closed=opened is not None
                and opened.value is False
                and sim.clock.tick - opened.learned_tick < sim.clock.ticks_for_minutes(120),
            )
        )
    return tuple(shops)


def _vacancies(sim: Simulation, c: Citizen) -> tuple[Vacancy, ...]:
    jobs = []
    for b in sim.state.businesses:
        if belief_int(c, f"opening:{b.id}") <= 0 or belief_value(c, f"closed:{b.id}") is True:
            continue
        jobs.append(
            Vacancy(
                b.id,
                b.name,
                b.location_id,
                expected_wage(sim, c, b.id),
                c.beliefs[f"opening:{b.id}"].confidence,
            )
        )
    return tuple(jobs)


def _friends(sim: Simulation, c: Citizen) -> tuple[Friend, ...]:
    friends = sorted(
        (r for r in c.relationships.values() if r.affinity > 0.2 and r.familiarity > 0.1),
        key=lambda r: (-r.affinity, r.target_id),
    )[:3]
    result = []
    for rel in friends:
        where = c.beliefs.get(f"whereabouts:{rel.target_id}")
        if where and isinstance(where.value, str) and sim.clock.tick - where.learned_tick <= 8:
            result.append(
                Friend(
                    rel.target_id,
                    sim.name_of(rel.target_id),
                    rel.affinity,
                    rel.is_family,
                    where.value,
                )
            )
    return tuple(result)


def _appointments(sim: Simulation, c: Citizen, price: int) -> tuple[Appointment, ...]:
    result = []
    for _, term, role in appointments(sim, c):
        owe = role == "owe"
        # A creditor cannot inspect the debtor's sincerity or supplies.
        if term.location_id is None or (owe and not term.sincere):
            continue
        other = term.to_id if owe else term.from_id
        rel = c.relationships.get(other)
        result.append(
            Appointment(
                id=term.id,
                location_id=term.location_id,
                other_id=other,
                window_start=term.window_start,
                window_end=term.window_end,
                owe=owe,
                meeting=term.kind == TermKind.ATTEND,
                missing_goods=owe and term.kind == TermKind.DELIVER and not can_hand_over(c, term),
                affinity=rel.affinity if rel else 0.0,
                trust=rel.trust if rel else 0.5,
                worth=term.quantity if term.resource == CREDITS else term.quantity * price,
            )
        )
    return tuple(result)


def civic_observation(sim: Simulation, c: Citizen) -> CivicObservation | None:
    cfg = sim.cfg.institutions
    view = c.civic
    if not cfg.enabled or not c.is_adult or view is None:
        return None
    inst = civics.council(sim)
    member = inst is not None and c.id in inst.member_ids
    if inst is not None and not member and f"council:{inst.id}" not in c.beliefs:
        inst = None
    if inst is not None and inst.procedure != Procedure.MAJORITY:
        return None
    # A lapsed petition can still be believed until a visit or its news ages out.
    drives = [
        b
        for b in c.beliefs.values()
        if b.key.startswith("drive:")
        and sim.clock.tick - b.origin_tick < round(cfg.drive_days * sim.clock.ticks_per_day)
    ]
    drive = max(drives, key=lambda b: b.origin_tick, default=None)
    drive_id = drive.key.removeprefix("drive:") if drive else None
    organizer = belief_value(c, f"organizer:{drive_id}")
    rel = c.relationships.get(organizer) if isinstance(organizer, str) else None
    return CivicObservation(
        probability=view.probability,
        supports=view.supports,
        may_start=cfg.founding_allowed
        and drive_id is None
        and sim.clock.day - view.organised_day >= cfg.organise_cooldown_days,
        drive_id=drive_id
        if cfg.founding_allowed and drive_id != belief_value(c, "signed_drive")
        else None,
        organizer_affinity=rel.affinity if rel else 0.0,
        council_id=inst.id if inst else None,
        member=member,
        leader=member and inst is not None and inst.leader_id == c.id,
        election_due=member
        and inst is not None
        and (inst.leader_id is None or sim.clock.day >= inst.next_election_day),
        meeting_minute=cfg.meeting_minute,
        meeting_call_minutes=cfg.meeting_call_minutes,
        can_attend=member and inst is not None and inst.last_meeting_day != sim.clock.day,
        grievance=civics.grievance(sim, c),
        stake=view.factors.get("stake", 0.0),
        friends_inside=view.factors.get("friends_inside", 0.0),
        joins=view.joins,
    )


def held_goals(sim: Simulation, c: Citizen) -> tuple[HeldGoal, ...]:
    """Their goals, with the step of a plan that is due around now."""
    if not sim.cfg.goals.enabled:
        return ()
    cfg = sim.cfg.planning
    now = sim.clock.tick
    discipline = 0.5 + c.personality.conscientiousness
    held = []
    for goal in c.goals:
        strength = goal.commitment * sim.cfg.goals.influence
        if goal.plan is None or not cfg.enabled:
            held.append(HeldGoal(goal.kind, strength))
            continue
        step = next(
            (
                s
                for s in goal.plan.steps
                if s.status == StepStatus.PLANNED and s.from_tick <= now < s.to_tick
            ),
            None,
        )
        due = (
            DueStep(step.kind, step.target, strength * discipline * cfg.influence) if step else None
        )
        held.append(HeldGoal(goal.kind, strength, due, cfg.off_plan_pull))
    return tuple(held)


def _mind_plan(sim: Simulation, c: Citizen) -> tuple[DueStep, ...]:
    """The things on today's plan whose time has come and that are not done yet."""
    if c.day_plan is None or not c.day_plan.items:
        return ()
    strength = (0.5 + c.personality.conscientiousness) * sim.cfg.minds.plan_influence
    now = sim.clock.tick
    return tuple(
        DueStep(item.kind, item.target, strength)
        for item in c.day_plan.items
        if not item.done and item.from_tick <= now < item.to_tick
    )


def known_leanings(sim: Simulation, c: Citizen) -> dict[str, float]:
    """What experience has them expect, scaled by the run's influence setting."""
    cfg = sim.cfg.reflection
    if not cfg.enabled or cfg.influence == 0:
        return {}
    return {k: v * cfg.influence for k, v in leanings(c.insights, cfg).items()}


def _read_board_today(sim: Simulation, c: Citizen) -> bool:
    """Whether they have read the board since today's notices went up at 06:00."""
    since_dawn = (sim.clock.minute_of_day - 6 * 60) % (24 * 60)
    dawn = sim.clock.tick - since_dawn // sim.clock.tick_minutes
    return c.last_board_tick is not None and c.last_board_tick >= dawn


def decision_observation(sim: Simulation, c: Citizen) -> CitizenObservation:
    """Project only public landmarks, personally known destinations and route costs."""
    square = sim.first_location(LocationKind.SQUARE)
    park = sim.first_location(LocationKind.PARK)
    wilds = sim.first_location(LocationKind.WILDS)
    shift = _shift(sim, c)
    shops = _shops(sim, c)
    guard = guard_post(sim, c) is not None
    jobs = _vacancies(sim, c) if c.is_adult and shift is None and not guard else ()
    friends = _friends(sim, c)
    price = believed_food_price(sim, c)
    meetings = _appointments(sim, c, price)
    site = c.venture.site_id if c.venture else None
    names = {loc.id: loc.name for loc in (square, park, wilds)}
    names[c.home_id] = "home"
    if shift:
        names[shift.location_id] = sim.businesses[shift.id].name
    names.update((shop.location_id, shop.name) for shop in shops)
    names.update((job.location_id, job.name) for job in jobs)
    if site:
        names.setdefault(site, "the planned site")
    for friend in friends:
        names.setdefault(friend.whereabouts, "their last known location")
    for term in meetings:
        names.setdefault(term.location_id, "the agreed place")
    crime = crime_observation(sim, c, price)
    if crime is not None:
        for mark in crime.marks:
            if mark.location_id is not None:
                names.setdefault(mark.location_id, "the place")
        if crime.beat is not None:
            names.setdefault(crime.beat.location_id, "the round")
    travel: dict[str, float] = {}
    for loc_id in names:
        if loc_id not in sim.locations:
            continue
        distance = 0.0 if loc_id == c.location_id else sim.travel_ticks(c, loc_id)
        if distance is not None:
            travel[loc_id] = distance
    plan = c.housing_plan
    cfg = sim.cfg.cognition
    return CitizenObservation(
        id=c.id,
        clock=_clock(sim),
        personality=Traits(**c.personality.model_dump()),
        needs=PersonalNeeds(**c.needs.model_dump()),
        life_stage=c.life_stage,
        home_id=c.home_id,
        location_id=c.location_id,
        balance=c.balance,
        food=c.food,
        children=len(dependants(sim, c)),
        employer=shift,
        days_unemployed=c.days_unemployed,
        unpaid_wage_ticks=c.unpaid_wage_ticks,
        food_price=price,
        money_need=money_need(sim, c),
        shops=shops,
        vacancies=jobs,
        stale_openings=not any(
            b.key.startswith("opening:")
            and sim.clock.tick - b.learned_tick <= sim.clock.ticks_per_day
            for b in c.beliefs.values()
        ),
        house_hunting=bool(plan and plan.wants_move and plan.day == sim.clock.day),
        has_listings=bool(plan and plan.options),
        venture_site=site,
        friends=friends,
        crowd_here=sum(cid != c.id for cid in sim.occupants.get(c.location_id, ()))
        if c.location_id in (park.id, square.id)
        else 0,
        square_id=square.id,
        park_id=park.id,
        wilds_id=wilds.id,
        wild_food=belief_int(c, f"wild_food:{wilds.id}", 5),
        travel=MappingProxyType(travel),
        place_names=MappingProxyType(names),
        food_short=owed(sim, c, FOOD) > c.food,
        money_short=owed(sim, c, CREDITS) > c.balance,
        reputation_immune=is_immune(sim, c.id),
        appointments=meetings,
        goals=held_goals(sim, c),
        read_board_today=_read_board_today(sim, c),
        leanings=MappingProxyType(known_leanings(sim, c)),
        civic=civic_observation(sim, c),
        may_escalate=c.is_adult
        and cfg.enabled
        and c.cognition_calls_today < cfg.per_agent_daily_budget,
        last_trigger_day=MappingProxyType(dict(c.last_trigger_day)),
        mind_plan=_mind_plan(sim, c),
        crime=crime,
        illness=c.illness.severity if c.illness is not None else 0.0,
    )
