"""Tier 1: routine behaviour. Deterministic, cheap, never calls a model.

Routines keep a citizen doing what they already chose (travelling, sleeping,
working a shift), wake them up, make them eat when very hungry and have food,
collapse them when exhausted, and decide when an intention is finished so
that Tier 2 (or Tier 3) can choose the next one.
"""

from __future__ import annotations

from dataclasses import dataclass

from republic.agents.citizen import (
    Activity,
    Intention,
    IntentionKind,
    IntentionSource,
    LifeStage,
)
from republic.agents.observation import RoutineObservation
from republic.agents.utility import is_night
from republic.events.models import EventType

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


@dataclass(frozen=True, slots=True)
class RoutineChange:
    intention: Intention | None = None
    event: EventType | None = None
    stop_travel: bool = False


def pre_decision(c: RoutineObservation) -> RoutineChange | None:
    """Finish, interrupt or continue the current intention (phase 4, first step)."""
    tick = c.clock.tick
    minute = c.clock.minute_of_day
    night = is_night(minute)
    it = c.intention
    employer = c.employer

    # Waking up.
    if c.activity == Activity.SLEEPING:
        shift_soon = employer is not None and 0 <= employer.start - minute <= 90
        late_morning = 9 * 60 <= minute < 20 * 60
        wake = (
            (not night and c.energy >= 80)
            or (late_morning and c.energy >= 50)
            or (shift_soon and c.energy >= 60)
            or (c.hunger >= 90 and c.energy >= 40)
        )
        return RoutineChange(event=EventType.WOKE_UP) if wake else None

    if c.stage == LifeStage.INFANT:
        return _infant_routine(c)

    # Exhaustion: fall asleep where they stand.
    if c.energy <= c.exhausted_at:
        intention = Intention(
            kind=IntentionKind.SLEEP,
            location_id=None,
            source=IntentionSource.ROUTINE,
            started_tick=tick,
            expires_tick=tick + c.clock.ticks_for_minutes(8 * 60),
        )
        return RoutineChange(intention, EventType.COLLAPSED, stop_travel=True)

    # Urgent eating takes priority over anything but sleep.
    if c.hunger >= URGENT_HUNGER and c.food > 0 and it != IntentionKind.EAT:
        intention = Intention(
            kind=IntentionKind.EAT,
            source=IntentionSource.ROUTINE,
            started_tick=tick,
            expires_tick=tick + 1,
        )
        return RoutineChange(intention)

    if it is None:
        return None

    done = False
    if tick >= c.expires_tick:
        done = True
    elif it == IntentionKind.WORK and employer is not None:
        done = minute >= employer.end or employer.id != c.work_target
    elif it == IntentionKind.WORK:
        done = True  # lost the job
    elif it in LEISURE and night:
        done = True
    elif it == IntentionKind.SLEEP and not night:
        # Still walking home to sleep but it is daytime now; reconsider.
        done = c.energy > 50

    # Re-evaluate periodically when a shift is near and they are not working.
    if (
        not done
        and employer is not None
        and it not in (IntentionKind.WORK, IntentionKind.EAT, IntentionKind.SLEEP)
        and employer.start - 60 <= minute < employer.end - 30
        and tick % 4 == 0
    ):
        done = True

    # Hungry with no food: reconsider leisure.
    if not done and c.hunger >= 70 and c.food == 0 and it in LEISURE and tick % 4 == 0:
        done = it != IntentionKind.FORAGE

    return RoutineChange(stop_travel=True) if done else None


def _infant_routine(c: RoutineObservation) -> RoutineChange | None:
    """Infants stay at home: they sleep or rest there, and eat food they hold.
    Their meals otherwise come from carers (see demographics/care.py)."""
    tick = c.clock.tick
    it = c.intention
    if c.food > 0 and c.hunger >= URGENT_HUNGER and it != IntentionKind.EAT:
        intention = Intention(
            kind=IntentionKind.EAT,
            source=IntentionSource.ROUTINE,
            started_tick=tick,
            expires_tick=tick + 1,
        )
        return RoutineChange(intention)
    tired = is_night(c.clock.minute_of_day) or c.energy < 60
    if it is not None and tick < c.expires_tick:
        resting_but_tired = it == IntentionKind.REST and tired and c.location_id == c.home_id
        if not resting_but_tired:
            return None
    intention = Intention(
        kind=IntentionKind.SLEEP if tired else IntentionKind.REST,
        location_id=c.home_id,
        source=IntentionSource.ROUTINE,
        started_tick=tick,
        expires_tick=tick + (c.clock.ticks_for_minutes(8 * 60) if tired else 4),
    )
    return RoutineChange(intention)
