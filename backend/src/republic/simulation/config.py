"""Simulation configuration.

Every tunable assumption of the world lives here so that experiments can change
it explicitly. Values are documented in docs/SIMULATION_RULES.md.
Currency amounts are integers (credits).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class WealthDistribution(StrEnum):
    EQUAL = "equal"
    UNIFORM = "uniform"
    LOGNORMAL = "lognormal"


class NeedsConfig(BaseModel):
    # Needs are on a 0..100 scale. Hunger and social: 0 = satisfied, 100 = worst.
    # Energy, health and purpose: 100 = best.
    hunger_per_tick_awake: float = 1.2
    hunger_per_tick_asleep: float = 0.45
    meal_hunger_relief: float = 34.0
    starving_threshold: float = 85.0
    starvation_health_loss: float = 0.35
    energy_loss_awake: float = 1.05
    energy_loss_working_extra: float = 0.35
    energy_gain_sleeping: float = 2.4
    energy_gain_resting: float = 0.4
    exhaustion_threshold: float = 6.0
    exhaustion_health_loss: float = 0.15
    social_gain_awake: float = 0.7
    health_recovery: float = 0.08
    purpose_gain_working: float = 0.6
    purpose_loss_idle: float = 0.12


class EconomyConfig(BaseModel):
    initial_wealth_distribution: WealthDistribution = WealthDistribution.LOGNORMAL
    initial_wealth_mean: int = 1500
    initial_food_min: int = 2
    initial_food_max: int = 6
    initial_employment_rate: float = Field(default=0.85, ge=0.0, le=1.0)
    # Job slots per citizen.
    farm_jobs_per_capita: float = 0.3
    grocery_jobs_per_capita: float = 0.15
    workshop_jobs_per_capita: float = 0.08
    initial_wage_per_tick: int = 9
    min_wage_per_tick: int = 1
    initial_retail_food_price: int = 60
    initial_wholesale_food_price: int = 34
    initial_raw_material_price: int = 20
    business_initial_balance_per_capita: int = 450
    farm_food_per_worker_tick: float = 0.4
    farm_food_without_raw_factor: float = 0.3
    farm_raw_per_food: float = 0.2
    workshop_raw_per_worker_tick: float = 0.45
    wild_food_capacity_per_capita: int = 6
    wild_food_regrowth_per_capita_per_day: float = 0.8
    forage_food_per_tick: float = 0.3
    timber_capacity_per_capita: int = 30
    timber_regrowth_per_capita_per_day: float = 3.0
    price_adjust_rate: float = 0.06
    retail_markup: float = 0.6
    food_spoilage_per_day: float = 0.04
    wage_adjust_rate: float = 0.05
    skill_gain_per_work_tick: float = 0.002
    missed_shifts_before_firing: int = 2


class SocialConfig(BaseModel):
    interaction_distance: int = 2
    perception_radius: int = 5
    conversation_social_relief: float = 22.0
    gossip_distortion: float = 0.15


class MemoryConfig(BaseModel):
    capacity: int = 80
    daily_confidence_decay: float = 0.04
    forget_threshold: float = 0.12
    decisions_kept: int = 25
    actions_kept: int = 40


class CognitionConfig(BaseModel):
    enabled: bool = True
    provider: str = "mock"
    per_agent_daily_budget: int = 2
    global_daily_budget: int = 200
    max_concurrency: int = 4
    timeout_seconds: float = 20.0


class WorldConfig(BaseModel):
    movement_points_per_tick: int = 10
    house_capacity: int = 3


class SimulationConfig(BaseModel):
    name: str = "Republic"
    seed: int = 42
    population: int = Field(default=20, ge=2, le=2000)
    tick_minutes: int = Field(default=15, ge=1, le=240)
    start_time: datetime = datetime(2030, 3, 1, 6, 0)
    needs: NeedsConfig = NeedsConfig()
    economy: EconomyConfig = EconomyConfig()
    social: SocialConfig = SocialConfig()
    memory: MemoryConfig = MemoryConfig()
    cognition: CognitionConfig = CognitionConfig()
    world: WorldConfig = WorldConfig()
    # How often (in ticks) the engine runs full invariant checks. 0 = never.
    invariant_check_interval: int = 0
    # In-memory event tail length (older events only live in sinks).
    event_buffer: int = 5000

    @property
    def ticks_per_day(self) -> int:
        return (24 * 60) // self.tick_minutes

    def scale(self, per_tick_at_15_minutes: float) -> float:
        """Rescale a per-tick rate defined for 15-minute ticks."""
        return per_tick_at_15_minutes * self.tick_minutes / 15.0
