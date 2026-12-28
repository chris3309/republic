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


class ConversationConfig(BaseModel):
    """Multi-turn and group conversations (agents/conversation.py)."""

    max_turns: int = Field(default=6, ge=2, le=20)
    # Extra turns allowed per participant beyond two, for groups.
    turns_per_extra_member: int = Field(default=2, ge=0, le=6)
    max_group_size: int = Field(default=5, ge=2, le=12)
    # Chance per tick that a nearby free citizen is drawn into a conversation,
    # scaled by their extraversion and how they feel about the speakers.
    join_chance: float = Field(default=0.12, ge=0.0, le=1.0)
    # With a real Tier 3 provider: the share of conversations whose lines the
    # model writes (the rest use the rule-based speaker), and a daily cap on
    # model-written lines for the whole town.
    model_share: float = Field(default=0.25, ge=0.0, le=1.0)
    model_turns_per_day: int = Field(default=120, ge=0)


class MemoryConfig(BaseModel):
    capacity: int = 80
    daily_confidence_decay: float = 0.04
    forget_threshold: float = 0.12
    decisions_kept: int = 25
    actions_kept: int = 40


class CognitionConfig(BaseModel):
    """Tier 3 settings that belong to a run (saved in every snapshot).

    Connection details (API keys, server URLs) are *not* here: they come from
    environment variables (`cognition/factory.py`) so snapshots never hold
    secrets.
    """

    enabled: bool = True
    # "mock" (default, deterministic, free), "openai" or "ollama".
    provider: str = "mock"
    # Model name for real providers; None means the provider's default.
    model: str | None = None
    # None leaves the model's own default (some OpenAI models reject it).
    temperature: float | None = Field(default=None, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=300, ge=16, le=4000)
    per_agent_daily_budget: int = 2
    global_daily_budget: int = 200
    # Money caps in micro-USD (1_000_000 = $1). When either is reached, Tier 3
    # stops and citizens fall back to Tier 2. Only paid providers report cost.
    daily_cost_budget_micro_usd: int = Field(default=500_000, ge=0)
    total_cost_budget_micro_usd: int = Field(default=5_000_000, ge=0)
    max_concurrency: int = 4
    timeout_seconds: float = 20.0
    # Extra attempts after a rate limit, server error or dropped connection.
    max_retries: int = Field(default=1, ge=0, le=5)


class DemographicsConfig(BaseModel):
    """Life course, partnerships and births. Documented in SIMULATION_RULES.md §8.

    Life-course rates are given per simulated *year of age*. `days_per_year`
    compresses the life course: by default a citizen ages one year every 12
    simulated days, so children grow up within a long run while daily life
    (shifts, meals, sleep) keeps its normal pace. Set it to 365 for real time.
    """

    enabled: bool = True
    days_per_year: float = Field(default=12.0, gt=0.0)
    # Life stages by age in years: infant < child_age <= child < adolescent_age
    # <= adolescent < adult_age <= adult.
    child_age: int = 3
    adolescent_age: int = 13
    adult_age: int = 18
    # Children eat less: hunger rises at this fraction of the adult rate.
    infant_hunger_factor: float = 0.5
    child_hunger_factor: float = 0.7
    adolescent_hunger_factor: float = 0.9
    # Household care: a hungry minor without food is fed by a carer at the same place.
    care_hunger_threshold: float = 45.0
    # Skills children pick up per simulated day while growing up (max child_skill_cap).
    child_skill_gain_per_day: float = 0.01
    child_skill_cap: float = 0.5
    # Old-age mortality (Gompertz): yearly death probability = a * exp(b * age).
    mortality_a: float = 0.00005
    mortality_b: float = 0.095
    # Attachment between adults, grown by good conversations.
    attachment_gain: float = 0.12
    attachment_decay_per_day: float = 0.01
    max_age_gap: int = 20
    # A partnership is proposed and accepted only when the proposer's and the
    # partner's *own* views both pass these thresholds.
    partnership_attachment: float = 0.4
    partnership_affinity: float = 0.35
    partnership_trust: float = 0.55
    proposal_chance: float = 0.3
    # Partnerships end when either side's view falls below these.
    separation_attachment: float = 0.1
    separation_affinity: float = -0.1
    # Fertility (both partners must be within the window).
    fertile_age_min: int = 18
    fertile_age_max: int = 45
    conception_chance_per_year: float = 0.85
    gestation_years: float = 0.75
    min_years_between_births: float = 1.5
    # Conversations between housemates who are at home and awake.
    home_chat_chance: float = 0.05
    # Estates pass to the partner, else children, else housemates.
    inheritance: bool = True
    # Inherited traits: child = 0.5 + heritability * (midparent - 0.5) + N(0, sd).
    trait_heritability: float = 0.5
    trait_noise_sd: float = 0.12


class BusinessesConfig(BaseModel):
    """Citizen-founded businesses. Documented in SIMULATION_RULES.md §9.

    `enabled = False` turns founding, owner decisions and bankruptcy off; the
    run is then identical to the engine without them.
    """

    enabled: bool = True
    # Start-up capital the founder moves from their savings into the
    # business's account, by kind of business.
    capital_grocery: int = Field(default=1200, ge=0)
    capital_farm: int = Field(default=1200, ge=0)
    capital_workshop: int = Field(default=900, ge=0)
    # Building on an empty lot uses raw materials bought from a workshop
    # (and consumed). Vacant premises need none.
    construction_raw_materials: int = Field(default=20, ge=0)
    # Founders keep at least this many days of food money after paying.
    founder_reserve_days: float = Field(default=7.0, ge=0.0)
    # Daily venture decision: P(yes) = sigmoid(sum of factors / temperature).
    venture_baseline: float = -1.9
    venture_temperature: float = Field(default=0.25, gt=0.0)
    # A founded business's staff limit (including the owner).
    max_employees: int = Field(default=4, ge=1)
    # 0 = no limit beyond the number of free sites.
    max_owned_businesses: int = Field(default=0, ge=0)
    # Owner pricing: base retail markup scaled by greed, and the softmax
    # temperature of the daily pricing choice.
    owner_markup_greed: float = 0.5
    pricing_temperature: float = Field(default=0.15, gt=0.0)
    # Owner draws: once cash covers `draw_reserve_days` of payroll and
    # restocking, the owner takes `draw_share_base + draw_share_greed * greed`
    # of the excess.
    draw_reserve_days: float = Field(default=6.0, ge=0.0)
    draw_share_base: float = Field(default=0.15, ge=0.0, le=1.0)
    draw_share_greed: float = Field(default=0.35, ge=0.0, le=1.0)
    # Owners may put their own savings in when the business cannot cover a
    # day of payroll (willingness depends on loyalty, risk tolerance, greed).
    owner_injections: bool = True
    # Bankruptcy: an owned business that is insolvent (unpaid wages, or cash
    # below a day of payroll while losing money) on this many consecutive
    # days is wound down. New businesses get a grace period.
    bankruptcy_after_days: int = Field(default=3, ge=1)
    grace_days: int = Field(default=2, ge=0)
    # Whether the town's founding businesses (no owner) can go bankrupt too.
    founding_businesses_can_fail: bool = False
    # Stock sold off in a wind-down fetches this share of the buyer's
    # reference price; what nobody buys goes to the owner.
    liquidation_price_factor: float = Field(default=0.5, ge=0.0, le=1.0)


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
    conversation: ConversationConfig = ConversationConfig()
    memory: MemoryConfig = MemoryConfig()
    cognition: CognitionConfig = CognitionConfig()
    world: WorldConfig = WorldConfig()
    demographics: DemographicsConfig = DemographicsConfig()
    businesses: BusinessesConfig = BusinessesConfig()
    # How often (in ticks) the engine runs full invariant checks. 0 = never.
    invariant_check_interval: int = 0
    # In-memory event tail length (older events only live in sinks).
    event_buffer: int = 5000

    @property
    def ticks_per_day(self) -> int:
        return (24 * 60) // self.tick_minutes

    @property
    def ticks_per_year(self) -> int:
        """Ticks in one year of age (life-course compression, see DemographicsConfig)."""
        return max(1, round(self.demographics.days_per_year * self.ticks_per_day))

    def scale(self, per_tick_at_15_minutes: float) -> float:
        """Rescale a per-tick rate defined for 15-minute ticks."""
        return per_tick_at_15_minutes * self.tick_minutes / 15.0
