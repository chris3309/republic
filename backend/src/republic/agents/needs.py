"""Physiological and psychological need dynamics (lifecycle phase 2)."""

from __future__ import annotations

from republic.agents.citizen import Activity, Citizen
from republic.demographics.lifecycle import hunger_factor
from republic.simulation.config import SimulationConfig


def clamp(v: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return lo if v < lo else hi if v > hi else v


def update_needs(
    c: Citizen, cfg: SimulationConfig, sleeping_rough: bool = False, carrying: bool = False
) -> None:
    """`carrying`: she is expecting a child, and her hunger rises faster."""
    n = c.needs
    nc = cfg.needs
    s = cfg.scale
    asleep = c.activity == Activity.SLEEPING
    working = c.activity == Activity.WORKING
    resting = c.activity == Activity.RESTING

    hunger_rate = nc.hunger_per_tick_asleep if asleep else nc.hunger_per_tick_awake
    if not c.is_adult:
        hunger_rate *= hunger_factor(c, cfg.demographics)  # children eat less
    if carrying:
        hunger_rate *= cfg.demographics.pregnancy_hunger_factor
    n.hunger = clamp(n.hunger + s(hunger_rate))

    if asleep:
        gain = nc.energy_gain_sleeping
        if sleeping_rough:  # no house: worse sleep (SIMULATION_RULES.md §9)
            gain *= cfg.housing.rough_sleep_energy_factor
        n.energy = clamp(n.energy + s(gain))
    elif resting:
        n.energy = clamp(n.energy + s(nc.energy_gain_resting))
    else:
        loss = nc.energy_loss_awake + (nc.energy_loss_working_extra if working else 0.0)
        if c.illness is not None:
            loss += cfg.illness.energy_loss * c.illness.severity
        n.energy = clamp(n.energy - s(loss))

    if not asleep and c.activity != Activity.TALKING:
        rate = nc.social_gain_awake * (0.5 + c.personality.extraversion)
        n.social = clamp(n.social + s(rate))

    if working:
        n.purpose = clamp(n.purpose + s(nc.purpose_gain_working))
    elif not asleep and c.is_adult:  # children are not expected to work
        idle_loss = nc.purpose_loss_idle * (1.0 if c.employer_id is None else 0.3)
        n.purpose = clamp(n.purpose - s(idle_loss * (0.5 + c.personality.ambition)))

    damage = 0.0
    if n.hunger >= nc.starving_threshold:
        severity = (n.hunger - nc.starving_threshold) / max(1.0, 100.0 - nc.starving_threshold)
        damage += s(nc.starvation_health_loss) * (0.5 + severity)
    if n.energy <= nc.exhaustion_threshold:
        damage += s(nc.exhaustion_health_loss)
    if asleep and sleeping_rough:
        damage += s(cfg.housing.rough_sleep_health_loss)
    if c.illness is not None:
        ease = cfg.illness.rest_factor if asleep or resting else 1.0
        damage += s(cfg.illness.health_loss) * c.illness.severity * ease
    if damage > 0:
        n.health = clamp(n.health - damage)
    elif n.hunger < 50 and n.energy > 25:
        n.health = clamp(n.health + s(nc.health_recovery))

    update_emotion(c)


def update_emotion(c: Citizen) -> None:
    """Mood drifts towards a target set by needs; neuroticism amplifies the bad."""
    n = c.needs
    p = c.personality
    comfort = (
        0.35 * (1 - n.hunger / 100)
        + 0.2 * (n.energy / 100)
        + 0.2 * (1 - n.social / 100)
        + 0.15 * (n.purpose / 100)
        + 0.1 * (n.health / 100)
    )
    target = (comfort - 0.55) * 2.2
    if target < 0:
        target *= 1.0 + p.neuroticism
    target = max(-1.0, min(1.0, target))
    e = c.emotion
    e.valence = max(-1.0, min(1.0, e.valence + (target - e.valence) * 0.08))
    stress = max(n.hunger, n.social) / 100 * (0.5 + p.neuroticism)
    e.arousal = max(0.0, min(1.0, e.arousal + (stress - e.arousal) * 0.1))
