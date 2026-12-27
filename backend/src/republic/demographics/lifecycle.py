"""Aging, life stages and old-age mortality.

Ages are counted in *years of age*, and one year of age lasts
`DemographicsConfig.days_per_year` simulated days (life-course compression,
see docs/SIMULATION_RULES.md §8). Ages and stages are updated once a day, at
06:00, together with the other daily rules.
"""

from __future__ import annotations

import math
import random
from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, LifeStage
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.simulation.config import DemographicsConfig

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

SKILLS = ("farming", "crafting", "retail")
STAGE_WORDS = {
    LifeStage.INFANT: "an infant",
    LifeStage.CHILD: "a child",
    LifeStage.ADOLESCENT: "a teenager",
    LifeStage.ADULT: "an adult",
}


def stage_for_age(age: int, cfg: DemographicsConfig) -> LifeStage:
    if age < cfg.child_age:
        return LifeStage.INFANT
    if age < cfg.adolescent_age:
        return LifeStage.CHILD
    if age < cfg.adult_age:
        return LifeStage.ADOLESCENT
    return LifeStage.ADULT


def age_at(c: Citizen, tick: int, ticks_per_year: int) -> int:
    if c.birth_tick is None:
        return c.age
    # Python's // floors towards negative infinity, so this is a whole-year age.
    return max(0, (tick - c.birth_tick) // ticks_per_year)


def hunger_factor(c: Citizen, cfg: DemographicsConfig) -> float:
    if c.life_stage == LifeStage.INFANT:
        return cfg.infant_hunger_factor
    if c.life_stage == LifeStage.CHILD:
        return cfg.child_hunger_factor
    if c.life_stage == LifeStage.ADOLESCENT:
        return cfg.adolescent_hunger_factor
    return 1.0


def assign_birth_ticks(
    citizens: list[Citizen], cfg: DemographicsConfig, ticks_per_year: int, rng: random.Random
) -> None:
    """Give the founding citizens birth dates spread through their year of age."""
    for c in citizens:
        if c.birth_tick is None:
            c.birth_tick = -(c.age * ticks_per_year + rng.randrange(ticks_per_year))
            c.life_stage = stage_for_age(c.age, cfg)


def legacy_birth_ticks(citizens: list[Citizen], now_tick: int, ticks_per_year: int) -> None:
    """Snapshots from before demographics existed: derive birth ticks from ages."""
    for c in citizens:
        if c.birth_tick is None:
            c.birth_tick = now_tick - c.age * ticks_per_year


def daily_aging(sim: Simulation) -> None:
    cfg = sim.cfg.demographics
    tick = sim.clock.tick
    tpy = sim.cfg.ticks_per_year
    for c in sim.alive:
        new_age = age_at(c, tick, tpy)
        if new_age != c.age:
            c.age = new_age
            sim.identity_changed(c.id)
        stage = stage_for_age(c.age, cfg)
        if stage != c.life_stage:
            _change_stage(sim, c, stage)
        if not c.is_adult:
            # Children pick up skills around them while growing up.
            for skill in SKILLS:
                gain = cfg.child_skill_gain_per_day * (0.5 + c.personality.conscientiousness)
                c.skills[skill] = round(
                    min(cfg.child_skill_cap, c.skills.get(skill, 0.0) + gain), 4
                )


def _change_stage(sim: Simulation, c: Citizen, stage: LifeStage) -> None:
    c.life_stage = stage
    sim.identity_changed(c.id)
    tick = sim.clock.tick
    if stage == LifeStage.ADULT:
        ev = sim.emit(
            EventType.CAME_OF_AGE,
            f"{c.name} came of age ({c.age}).",
            [c.id, *c.parent_ids],
            c.location_id,
            data={"age": c.age},
            importance=0.7,
        )
        remember(
            c,
            tick,
            MemoryKind.LIFE_EVENT,
            "I came of age and can now make my own way.",
            0.8,
            0.4,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            tags=["life", "adulthood"],
            capacity=sim.cfg.memory.capacity,
        )
    else:
        sim.emit(
            EventType.LIFE_STAGE_CHANGED,
            f"{c.name} is now {STAGE_WORDS[stage]}.",
            [c.id],
            c.location_id,
            data={"stage": stage.value, "age": c.age},
            importance=0.35,
        )


def yearly_mortality(age: int, cfg: DemographicsConfig) -> float:
    return min(1.0, cfg.mortality_a * math.exp(cfg.mortality_b * age))


def daily_mortality(age: int, cfg: DemographicsConfig) -> float:
    """Convert the yearly probability into the chance of dying on one simulated day."""
    q = yearly_mortality(age, cfg)
    if q >= 1.0:
        return 1.0
    return float(1.0 - (1.0 - q) ** (1.0 / cfg.days_per_year))


def old_age_deaths(sim: Simulation) -> None:
    cfg = sim.cfg.demographics
    rng = sim.rng.demographics
    for c in sim.alive:
        if rng.random() < daily_mortality(c.age, cfg):
            sim.die(c, "old age" if c.age >= 60 else "natural causes")
