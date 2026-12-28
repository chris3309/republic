"""Tier 1: routine behaviour. Deterministic, cheap, never calls a model.

Routines keep a citizen doing what they already chose (travelling, sleeping,
working a shift), wake them up, make them eat when very hungry and have food,
collapse them when exhausted, and decide when an intention is finished so
that Tier 2 (or Tier 3) can choose the next one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import (
    Activity,
    Citizen,
    Intention,
    IntentionKind,
    IntentionSource,
    LifeStage,
)
from republic.agents.utility import is_night
from republic.events.models import EventType

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

URGENT_HUNGER = 65.0
LEISURE = (
    IntentionKind.SOCIALIZE,
    IntentionKind.WANDER,
    IntentionKind.REST,
    IntentionKind.READ_BOARD,
    IntentionKind.FORAGE,
    IntentionKind.VISIT,
    # Waiting for someone at an agreed place: hunger can still call them away.
    IntentionKind.APPOINTMENT,
)


def pre_decision(sim: Simulation, c: Citizen) -> None:
    """Finish, interrupt or continue the current intention (phase 4, first step)."""
    tick = sim.clock.tick
    minute = sim.clock.minute_of_day
    night = is_night(minute)
    n = c.needs
    it = c.intention
    employer = sim.businesses.get(c.employer_id) if c.employer_id else None

    # Waking up.
    if c.activity == Activity.SLEEPING:
        shift_soon = employer is not None and 0 <= employer.shift_start_minute - minute <= 90
        late_morning = 9 * 60 <= minute < 20 * 60
        wake = (
            (not night and n.energy >= 80)
            or (late_morning and n.energy >= 50)
            or (shift_soon and n.energy >= 60)
            or (n.hunger >= 90 and n.energy >= 40)
        )
        if wake:
            c.activity = Activity.IDLE
            c.intention = None
            c.collapsed = False
            sim.emit(
                EventType.WOKE_UP,
                f"{c.name} woke up.",
                [c.id],
                c.location_id,
                importance=0.05,
            )
        return

    if c.life_stage == LifeStage.INFANT:
        _infant_routine(sim, c)
        return

    # Exhaustion: fall asleep where they stand.
    if n.energy <= sim.cfg.needs.exhaustion_threshold:
        c.intention = Intention(
            kind=IntentionKind.SLEEP,
            location_id=None,
            source=IntentionSource.ROUTINE,
            started_tick=tick,
            expires_tick=tick + sim.clock.ticks_for_minutes(8 * 60),
        )
        c.collapsed = True
        c.travel = None
        sim.emit(
            EventType.COLLAPSED,
            f"{c.name} collapsed from exhaustion.",
            [c.id],
            c.location_id,
            importance=0.6,
        )
        return

    # Urgent eating takes priority over anything but sleep.
    if n.hunger >= URGENT_HUNGER and c.food > 0 and (it is None or it.kind != IntentionKind.EAT):
        c.intention = Intention(
            kind=IntentionKind.EAT,
            source=IntentionSource.ROUTINE,
            started_tick=tick,
            expires_tick=tick + 1,
        )
        return

    if it is None:
        return

    done = False
    if tick >= it.expires_tick:
        done = True
    elif it.kind == IntentionKind.WORK and employer is not None:
        done = minute >= employer.shift_end_minute or c.employer_id != it.business_id
    elif it.kind == IntentionKind.WORK:
        done = True  # lost the job
    elif it.kind in LEISURE and night:
        done = True
    elif it.kind == IntentionKind.SLEEP and not night:
        # Still walking home to sleep but it is daytime now; reconsider.
        done = n.energy > 50

    # Re-evaluate periodically when a shift is near and they are not working.
    if (
        not done
        and employer is not None
        and it.kind not in (IntentionKind.WORK, IntentionKind.EAT, IntentionKind.SLEEP)
        and employer.shift_start_minute - 60 <= minute < employer.shift_end_minute - 30
        and tick % 4 == 0
    ):
        done = True

    # Hungry with no food: reconsider leisure.
    if not done and n.hunger >= 70 and c.food == 0 and it.kind in LEISURE and tick % 4 == 0:
        done = it.kind != IntentionKind.FORAGE

    if done:
        c.intention = None
        c.travel = None


def _infant_routine(sim: Simulation, c: Citizen) -> None:
    """Infants stay at home: they sleep or rest there, and eat food they hold.
    Their meals otherwise come from carers (see demographics/care.py)."""
    tick = sim.clock.tick
    n = c.needs
    it = c.intention
    if c.food > 0 and n.hunger >= URGENT_HUNGER and (it is None or it.kind != IntentionKind.EAT):
        c.intention = Intention(
            kind=IntentionKind.EAT,
            source=IntentionSource.ROUTINE,
            started_tick=tick,
            expires_tick=tick + 1,
        )
        return
    tired = is_night(sim.clock.minute_of_day) or n.energy < 60
    if it is not None and tick < it.expires_tick:
        resting_but_tired = it.kind == IntentionKind.REST and tired and c.location_id == c.home_id
        if not resting_but_tired:
            return
    c.intention = Intention(
        kind=IntentionKind.SLEEP if tired else IntentionKind.REST,
        location_id=c.home_id,
        source=IntentionSource.ROUTINE,
        started_tick=tick,
        expires_tick=tick + (sim.clock.ticks_for_minutes(8 * 60) if tired else 4),
    )
