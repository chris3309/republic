"""Score stealing, and a guard's round, from the citizen's own view.

What speaks for a theft is need and greed; what speaks against it is honesty,
empathy with whoever loses by it, liking for them, the eyes around, and the
punishment they *believe* thieves get. Nobody looks up the law or the odds.
"""

from __future__ import annotations

import math

from republic.agents.actions import Scored
from republic.agents.citizen import IntentionKind
from republic.agents.observation import CitizenObservation, CrimeObservation, Mark
from republic.economy.ledger import FOOD

# The factors that draw someone to a theft; the others hold them back.
TEMPTATIONS = ("hunger", "money_need", "greed")
# How bad jail (a long time of it) and death are, next to a heavy fine (1).
JAIL_HURTS, DEATH_HURTS = 1.2, 2.5


def crime_candidates(c: CitizenObservation) -> list[Scored]:
    if c.crime is None:
        return []
    out = [_theft(c, c.crime, mark) for mark in c.crime.marks]
    if c.crime.beat is not None:
        out.append(_patrol(c, c.crime))
    return out


def fear_of_punishment(c: CitizenObservation, crime: CrimeObservation) -> float:
    """What they think a theft may cost them: 0 (nothing) to about 1.5 for a
    fine, and more where thieves go to jail or are put to death."""
    spared = crime.spared_from_hunger
    if spared is not None and c.needs.hunger >= spared:
        return 0.0
    # Measured in meals: a fine of seven already hurts, twenty hurt little more.
    hurts = 1.0 - math.exp(-crime.fine / (7 * c.food_price))
    if crime.jail_days > 0:
        hurts += JAIL_HURTS * (1.0 - math.exp(-crime.jail_days / 3))
    if crime.death_after > 0:  # half as bad for every time they could still be caught
        hurts += DEATH_HURTS * 0.5 ** (crime.death_after - 1)
    return 1.6 * crime.caught * hurts * (1.4 - 0.8 * c.personality.risk_tolerance)


def _theft(c: CitizenObservation, crime: CrimeObservation, mark: Mark) -> Scored:
    p = c.personality
    h = c.needs.hunger / 100
    gain = 1.0 - math.exp(-mark.worth / (4 * c.food_price))
    starving = c.food == 0 and mark.resource == FOOD
    factors = {
        "hunger": (1.8 if starving else 0.2) * h**2,
        "money_need": 0.7 * c.money_need * gain,
        "greed": 0.8 * p.greed * gain,
        "honesty": -1.5 * p.honesty,
        "empathy": -0.7 * p.empathy * mark.harm,
        "affinity": -0.6 * mark.affinity,
        "effort": -0.2,
    }
    if crime.baseline:
        factors["baseline"] = crime.baseline
    # Whoever can never be named (the Ring of Gyges) has nothing to fear.
    if not c.reputation_immune:
        factors["watched"] = -0.8 * mark.watched * (1.2 - 0.6 * p.risk_tolerance)
        factors["punishment"] = -fear_of_punishment(c, crime)
        if mark.guarded:
            factors["guard"] = -0.6
    return Scored(
        kind=IntentionKind.STEAL,
        location_id=mark.location_id,
        target_citizen_id=mark.citizen_id,
        business_id=mark.business_id,
        resource=mark.resource,
        factors=factors,
        duration_ticks=2,
    )


def _patrol(c: CitizenObservation, crime: CrimeObservation) -> Scored:
    p = c.personality
    e = c.needs.energy / 100
    h = c.needs.hunger / 100
    assert crime.beat is not None
    return Scored(
        kind=IntentionKind.PATROL,
        location_id=crime.beat.location_id,
        factors={
            "duty": 0.6 + 1.0 * p.conscientiousness,
            "money_need": 0.6 * c.money_need,
            "fatigue": -0.9 * (1 - e) ** 2,
            "hunger": -0.9 * h**2,
        },
        duration_ticks=max(1, c.clock.ticks_for_minutes(crime.beat.until_minutes)),
    )
