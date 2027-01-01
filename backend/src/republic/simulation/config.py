"""Simulation configuration.

Every tunable assumption of the world lives here so that experiments can change
it explicitly. Values are documented in docs/SIMULATION_RULES.md.
Currency amounts are integers (credits).
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field, model_validator

from republic.agents.founders import ChosenFounder, check_founders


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
    # Weight of the latest day in a business's smoothed profit, which its wages
    # follow. 0.2 looks back over roughly the last week.
    profit_smoothing: float = Field(default=0.2, gt=0.0, le=1.0)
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
    # Every citizen is female or male at even odds, unless a founder's sex was
    # picked (SIMULATION_RULES.md §3). Partnerships form between a woman and a
    # man only, unless this is on.
    # Two partners of the same sex can never have a child together.
    same_sex_partners: bool = False
    # Fertility: both partners must be within their window. A woman's ends at
    # `fertile_age_max`, a man's at `male_fertile_age_max`.
    fertile_age_min: int = 18
    fertile_age_max: int = 45
    male_fertile_age_max: int = 60
    # The mother carries the child: her hunger rises this much faster meanwhile.
    pregnancy_hunger_factor: float = Field(default=1.1, ge=1.0)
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


class HousingConfig(BaseModel):
    """Home ownership, rent, sales and evictions. Documented in SIMULATION_RULES.md §10.

    `enabled = False` turns the housing market off; runs are then identical to
    the engine without it (houses have no owners, nobody pays rent).
    Money amounts are credits; rents are per house per simulated day.
    """

    enabled: bool = True
    # Empty houses built at the start, as a share of the houses the founders
    # need (rounded up). They give the market room to move.
    vacant_house_share: float = Field(default=0.25, ge=0.0, le=2.0)
    # Share of occupied houses owned by someone who lives there; the rest
    # belong to a landlord among the founders, drawn by wealth.
    owner_occupier_share: float = Field(default=0.5, ge=0.0, le=1.0)
    initial_rent_per_day: int = Field(default=30, ge=0)
    min_rent_per_day: int = Field(default=5, ge=0)
    initial_house_price: int = Field(default=2400, ge=1)
    min_house_price: int = Field(default=600, ge=1)
    # Rent falls by this share each day a house stands empty for rent, and
    # rises by it when more people looked for a place yesterday than there
    # were empty houses.
    rent_adjust_rate: float = Field(default=0.05, ge=0.0, le=0.5)
    # Asking prices fall by this share each day a house is unsold.
    price_adjust_rate: float = Field(default=0.03, ge=0.0, le=0.5)
    # Rent is paid every `rent_period_days`, the first period on moving in.
    rent_period_days: int = Field(default=7, ge=1, le=60)
    # Tenants keep this many days of food money before paying rent.
    rent_food_reserve_days: float = Field(default=2.0, ge=0.0)
    # Buyers keep this many days of food money after paying for a house.
    purchase_reserve_days: float = Field(default=5.0, ge=0.0)
    # After this many short payments in a row the landlord may evict.
    missed_payments_before_eviction: int = Field(default=2, ge=1)
    # Initial value of the runtime rules (HousingRules): None = no cap.
    rent_cap_per_day: int | None = Field(default=None, ge=0)
    evictions: bool = True
    # A landlord lists an empty house for sale after this many days unlet.
    vacant_days_before_sale: int = Field(default=14, ge=1)
    # After this many days empty, a landlord lets a house without the first
    # period's rent upfront (it is then due one period after moving in).
    upfront_waived_after_days: int = Field(default=7, ge=0)
    # Sleeping rough (no house): energy recovers at this fraction of the
    # normal rate and health falls by this much per tick asleep.
    rough_sleep_energy_factor: float = Field(default=0.7, ge=0.0, le=1.0)
    rough_sleep_health_loss: float = Field(default=0.03, ge=0.0)


class RulerMode(StrEnum):
    NONE = "none"
    # The adult with the highest mean of wisdom (openness, conscientiousness,
    # curiosity) and benevolence (empathy, honesty, agreeableness).
    PHILOSOPHER_KING = "philosopher_king"
    # The founding citizen at `ruler_index` (in generation order).
    CITIZEN = "citizen"


class FoundingLaw(BaseModel):
    """A law a council has from the day it is founded (experiments)."""

    rule_type: str  # see institutions/rules.py and crime/laws.py
    params: dict[str, int]


class InstitutionsConfig(BaseModel):
    """Councils founded by citizens. Documented in SIMULATION_RULES.md §9.

    `enabled = False` removes the whole system (no civic views, candidates or
    draws): runs are then identical to the engine without it.
    `founding_allowed = False` keeps every other rule but nobody can found a
    council (a world where no government can form). A `ruler` installs a
    council with one ruler deciding by decree at the start (experiments).
    """

    enabled: bool = True
    founding_allowed: bool = True
    ruler: RulerMode = RulerMode.NONE
    ruler_index: int = 0
    # A founding drive needs max(min_founders, ceil(founders_share x adults))
    # signatures within drive_days, or it lapses.
    min_founders: int = Field(default=3, ge=1)
    founders_share: float = Field(default=0.1, ge=0.0, le=1.0)
    drive_days: float = Field(default=3.0, gt=0.0)
    # Days a citizen waits after organising a drive before organising another.
    organise_cooldown_days: int = 4
    # Daily civic view: P(supports) = sigmoid(sum of factors / temperature).
    view_temperature: float = Field(default=0.25, gt=0.0)
    # Members whose support probability falls below this leave.
    leave_below: float = Field(default=0.15, ge=0.0, le=1.0)
    # Meetings: daily at the institution's place, at this minute of the day.
    meeting_minute: int = Field(default=18 * 60, ge=0, lt=24 * 60)
    # Members may set out this many minutes before the meeting.
    meeting_call_minutes: int = 120
    # At least max(2, ceil(quorum_share x members)) members must attend.
    quorum_share: float = Field(default=0.3, ge=0.0, le=1.0)
    # A proposal passes with more than this share of the votes cast.
    pass_share: float = Field(default=0.5, ge=0.0, lt=1.0)
    proposals_per_meeting: int = Field(default=1, ge=0, le=5)
    # A member tables a proposal only if their support for it exceeds this.
    propose_threshold: float = 0.2
    # Noise on each vote (standard deviation, in support units).
    vote_noise: float = Field(default=0.12, ge=0.0)
    # Supports this close to zero abstain.
    abstain_band: float = Field(default=0.03, ge=0.0)
    # Days a law stays in force before anyone may propose to change or repeal it.
    revisit_days: int = Field(default=5, ge=0)
    # Days between leadership elections (majority procedure).
    term_days: int = Field(default=10, ge=1)
    # Law types that may be proposed (see institutions/rules.py).
    rule_types: list[str] = [
        "food_tax",
        "income_tax",
        "price_cap",
        "minimum_wage",
        "poor_relief",
        "food_aid",
    ]
    # Laws every council starts with, without a vote. Its members can change or
    # repeal them like any other.
    founding_laws: list[FoundingLaw] = []


GOVERNMENTS: tuple[str, ...] = ("free", "forbidden", "off", "philosopher_king", "ruler")


def government_preset(name: str) -> InstitutionsConfig:
    """Named starting conditions for government (CLI `--government`, API `government`).

    - free: no government at the start; citizens may found a council (default).
    - forbidden: nobody can found one (every other rule unchanged).
    - off: the institutions system is removed entirely.
    - philosopher_king: the wisest, most benevolent adult rules by decree.
    - ruler: the first founding citizen rules by decree.
    """
    if name == "free":
        return InstitutionsConfig()
    if name == "forbidden":
        return InstitutionsConfig(founding_allowed=False)
    if name == "off":
        return InstitutionsConfig(enabled=False)
    if name == "philosopher_king":
        return InstitutionsConfig(ruler=RulerMode.PHILOSOPHER_KING)
    if name == "ruler":
        return InstitutionsConfig(ruler=RulerMode.CITIZEN, ruler_index=0)
    raise ValueError(f"unknown government preset {name!r}; choose from {', '.join(GOVERNMENTS)}")


class AgreementsConfig(BaseModel):
    """Promises, deals and appointments made in conversation (agreements/).
    Documented in SIMULATION_RULES.md §12. `enabled = False` turns the whole
    section off; runs are then identical to the engine without it."""

    enabled: bool = True
    # Deferred handovers and meetings happen in a one-hour window at this time
    # of day: today if the deal is made before `same_day_cutoff_minute`,
    # otherwise tomorrow.
    handover_minute: int = Field(default=18 * 60, ge=0, lt=24 * 60)
    window_minutes: int = Field(default=60, ge=15, le=6 * 60)
    same_day_cutoff_minute: int = Field(default=15 * 60, ge=0, le=24 * 60)
    # At most this many proposals per speaker in one conversation.
    max_proposals_per_speaker: int = Field(default=1, ge=0, le=5)
    # Price a citizen offers or asks for a portion of food, as a share of the
    # grocery price they believe.
    spot_price_factor: float = Field(default=0.9, gt=0.0)
    credit_price_factor: float = Field(default=1.15, gt=0.0)
    service_price_factor: float = Field(default=0.75, gt=0.0)
    service_food_quantity: int = Field(default=2, ge=1, le=10)
    # Consequences for the beneficiary's view of the other party.
    kept_trust_gain: float = 0.06
    kept_affinity_gain: float = 0.05
    broken_trust_loss: float = 0.15
    broken_affinity_loss: float = 0.12
    # How far word of kept or broken promises moves a listener's trust.
    word_broke_trust_shift: float = 0.1
    word_kept_trust_shift: float = 0.04
    # Word of a kept or broken promise is passed on for this many days.
    word_days: int = Field(default=4, ge=0)
    # Hearsay about someone's word is passed on at most this many hops from
    # the person it happened to (1 = only first-hand accounts are retold).
    word_max_hops: int = Field(default=2, ge=0)
    # Closed agreements stay visible (citizen panel, API) for this many days.
    history_days: int = Field(default=3, ge=0)
    # The Ring of Gyges: citizens (ids or full names) whose broken promises
    # have no consequences for how others see them. Their own choices to make
    # and keep promises then leave out what it would do to their reputation.
    reputation_immune: list[str] = []


class GoalsConfig(BaseModel):
    """Goals citizens keep for days or weeks (agents/goals.py). Documented in
    SIMULATION_RULES.md §13. `enabled = False` turns the section off; runs are
    then identical to the engine without it."""

    enabled: bool = True
    # How many goals a citizen pursues at once, and how many of those may be
    # long-term (savings, a home, a business).
    max_active: int = Field(default=3, ge=1, le=6)
    max_long_term: int = Field(default=1, ge=0, le=3)
    # Daily choice to take a goal on: P(yes) = sigmoid(sum of factors / temperature).
    adoption_temperature: float = Field(default=0.15, gt=0.0)
    # Commitment (0..1): where it starts, what a day with headway adds, what a
    # day without costs (more for impatient, careless people), and the level
    # below which the goal is given up.
    initial_commitment: float = Field(default=0.6, gt=0.0, le=1.0)
    commitment_gain: float = Field(default=0.1, ge=0.0, le=1.0)
    commitment_loss: float = Field(default=0.08, ge=0.0, le=1.0)
    abandon_below: float = Field(default=0.2, ge=0.0, lt=1.0)
    # Days before a citizen takes on a kind of goal they gave up on again.
    cooldown_days: int = Field(default=4, ge=0)
    # Scales how strongly goals weigh on decisions. 0 = held, but without effect.
    influence: float = Field(default=1.0, ge=0.0, le=3.0)
    # Purpose gained on reaching a goal, and lost on giving one up.
    purpose_change: float = Field(default=8.0, ge=0.0, le=100.0)
    # Finished goals each citizen keeps on record.
    history_kept: int = Field(default=8, ge=1)


class PlanningConfig(BaseModel):
    """Plans that spread the steps towards a goal over several days
    (agents/plans.py). Documented in SIMULATION_RULES.md §14. `enabled = False`
    turns the section off; runs are then identical to the engine without it."""

    enabled: bool = True
    # How many days ahead people plan: from the most careless and impatient
    # person to the most conscientious and patient one.
    min_days: int = Field(default=2, ge=1, le=14)
    max_days: int = Field(default=7, ge=1, le=14)
    # Randomness in choosing an approach (softmax temperature).
    choice_temperature: float = Field(default=0.15, gt=0.0)
    # Scales how strongly a step weighs on decisions while it is due. 0 = plans
    # are made but pull nobody towards their steps.
    influence: float = Field(default=1.0, ge=0.0, le=3.0)
    # What is left of a goal's everyday pull when its next step is for later.
    off_plan_pull: float = Field(default=0.5, ge=0.0, le=1.0)
    # How much of a goal's daily loss of commitment is spared while its plan is
    # being followed: people give a plan time to work.
    steadiness: float = Field(default=0.5, ge=0.0, le=1.0)
    # How far one plan moves what a citizen thinks of an approach.
    learning_rate: float = Field(default=0.5, ge=0.0, le=1.0)
    # Earlier plans kept on record for each goal.
    history_kept: int = Field(default=5, ge=1)

    @model_validator(mode="after")
    def _days_in_order(self) -> PlanningConfig:
        if self.max_days < self.min_days:
            raise ValueError("max_days must be at least min_days")
        return self


class ReflectionConfig(BaseModel):
    """Learning from how things turn out (agents/reflection.py). Documented in
    SIMULATION_RULES.md §15. `enabled = False` turns the section off; runs are
    then identical to the engine without it."""

    enabled: bool = True
    # How much has to be on someone's mind before they think it over: the sum
    # of how far each experience was from what they expected (0..2 each).
    threshold: float = Field(default=1.5, ge=0.0)
    # Days until an experience they have not thought about slips away.
    keep_days: int = Field(default=3, ge=1)
    # Confidence in an insight = evidence / (evidence + doubt). One experience
    # is one unit of evidence, up to the most that counts.
    doubt: float = Field(default=2.0, gt=0.0)
    most_evidence: float = Field(default=8.0, ge=1.0)
    # Share of its evidence an insight loses each day.
    daily_fading: float = Field(default=0.1, ge=0.0, lt=1.0)
    # How much of a general insight applies to a place or person they have no
    # experience of their own with.
    carry_over: float = Field(default=0.5, ge=0.0, le=1.0)
    # Scales how strongly insights weigh on decisions. 0 = learned, but without
    # effect.
    influence: float = Field(default=1.0, ge=0.0, le=3.0)
    # Reflections each citizen keeps on record.
    history_kept: int = Field(default=5, ge=1)


class AdviceConfig(BaseModel):
    """Values that spread: passing on what experience taught them
    (agents/advice.py). Documented in SIMULATION_RULES.md §22. Off by default:
    with `enabled = False` nobody gives advice, children learn only from their
    own experience, and runs are identical to the engine without this section.
    It also needs `reflection.enabled`."""

    enabled: bool = False
    # Weight of the advice move for the rule-based speaker, before personality
    # (an average speaker's facts weigh about 0.6 together).
    weight: float = Field(default=0.3, ge=0.0, le=5.0)
    # Pieces of advice a speaker can choose from in one line.
    moves: int = Field(default=2, ge=1, le=5)
    # Only insights they are at least this sure of are worth passing on.
    min_confidence: float = Field(default=0.4, ge=0.0, lt=1.0)
    # Evidence a listener takes on = share x trust in the speaker x the
    # speaker's evidence. One experience of their own is 1.
    share: float = Field(default=0.3, ge=0.0, le=1.0)
    # The same for a child learning from a parent they live with.
    upbringing: float = Field(default=0.3, ge=0.0, le=1.0)
    # Insights a child takes on from each parent per day, the clearest first.
    from_parents_per_day: int = Field(default=2, ge=0, le=10)
    # Most evidence an insight can draw from what others said. Below the most
    # that experience can give (reflection.most_evidence), so hearsay never
    # counts for as much as what they went through themselves.
    most_heard: float = Field(default=2.0, gt=0.0, le=8.0)
    # Days before the same person's word on the same thing counts again.
    retell_days: int = Field(default=3, ge=1)
    # New kinds of insight that come with this section: whether people keep
    # their word (from promises to them), and whether the council looks after
    # them (from what it paid them and took from them).
    word: bool = True
    council: bool = True


class KindBudget(BaseModel):
    """Model calls a day for one kind of decision."""

    per_mind: int = Field(default=2, ge=0)
    per_town: int = Field(default=60, ge=0)


class MindDeadlines(BaseModel):
    """Ticks an answer may take before the rules decide instead (minds/desk.py).

    How long that is in real time depends on the model: the town slows down so
    that answers can meet these (see `MindsConfig.slowest_tick_seconds`).
    """

    crisis: int = Field(default=16, ge=1)
    life: int = Field(default=48, ge=1)
    plan: int = Field(default=24, ge=1)
    reflection: int = Field(default=96, ge=1)


class MindsConfig(BaseModel):
    """Citizens whose decisions a model makes. Documented in
    DECISION_ENGINE.md §7. With `model_share = 0` and no `founders`, nobody has
    a model mind and runs are identical to the engine without this section."""

    # Share of the founding citizens who start with a model mind, drawn on the
    # `minds` random stream. `founders` names them by index instead.
    model_share: float = Field(default=0.0, ge=0.0, le=1.0)
    founders: list[int] = []
    # Children take the mind of one of their parents; without this, they all
    # think by the rules. A minor's decisions always go by the rules.
    inherit: bool = True
    # False: the town goes on while a model thinks, and an answer is used from
    # the first tick after it arrives. True: the tick waits for its answers.
    wait: bool = False
    # With `wait = false`, ticks are spaced out just enough for the open questions
    # to be answered before their deadlines, but never further apart than this.
    # 0 never slows the town, however late the answers are. Changes nothing about
    # what happens in a tick, only when the next one starts.
    slowest_tick_seconds: float = Field(default=120.0, ge=0.0)
    # Questions waiting for a model before the least urgent go back to the rules.
    # None: five per model mind, and at least 100 (minds/desk.py `max_waiting`).
    max_waiting: int | None = Field(default=None, ge=1)
    deadline_ticks: MindDeadlines = MindDeadlines()
    # How long (ticks) an answer is reused for the same question in the same
    # situation. 0 asks every time.
    cache_ticks: int = Field(default=288, ge=0)
    # Whether an answer also serves other citizens in the same situation. Saves
    # calls, but makes citizens who are alike decide alike.
    share_answers: bool = False
    # Daily calls per kind of decision, for the kinds that should differ from
    # their defaults (minds/registry.py). A kind not named here keeps its
    # default per mind, and a town-wide limit that grows with the number of
    # model minds (minds/desk.py `budget`). The money caps in `cognition` apply too.
    budgets: dict[str, KindBudget] = {}
    # Most tokens in the answer to one question (plans and lessons get twice that).
    max_answer_tokens: int = Field(default=80, ge=16, le=1000)
    # How strongly the morning's plan pulls when its hour comes. 0 = no effect.
    plan_influence: float = Field(default=1.0, ge=0.0, le=3.0)
    # With `wait = false`, the longest one tick waits for spoken lines, which
    # have to be said within the tick. Lines a model would need longer for, going
    # by its latest calls, are not asked for. 0 leaves all of them to the rules.
    dialogue_seconds: float = Field(default=5.0, ge=0.0)
    # Latest decisions each citizen keeps on record.
    log_kept: int = Field(default=20, ge=1)

    @property
    def any_at_start(self) -> bool:
        return self.model_share > 0 or bool(self.founders)


class CrimeConfig(BaseModel):
    """Theft, accusations and justice (crime/). Documented in
    SIMULATION_RULES.md §18. Off by default: with `enabled = False` nobody can
    steal and runs are identical to the engine without this section."""

    enabled: bool = False
    # Added to the score of every theft a citizen considers (agents/crime_choices.py).
    # Above 0 the town is more thieving, below 0 less.
    baseline: float = 0.0
    # Most portions of food one theft takes, by where it is taken from.
    shop_portions: int = Field(default=3, ge=1)
    home_portions: int = Field(default=3, ge=1)
    person_portions: int = Field(default=2, ge=1)
    # Money taken from a person: a share of what they have, and never more than
    # this many days of food at the shop's price.
    purse_share: float = Field(default=0.35, gt=0.0, le=1.0)
    purse_days: float = Field(default=1.5, gt=0.0)
    # Chance that someone awake notices who did it: at the same place, close by
    # in the open, and for a guard on duty who could see it.
    notice_here: float = Field(default=0.5, ge=0.0, le=1.0)
    notice_near: float = Field(default=0.2, ge=0.0, le=1.0)
    notice_guard: float = Field(default=0.9, ge=0.0, le=1.0)
    # Chance that a victim who does not know who it was suspects someone they
    # saw nearby, and how sure they are of it.
    suspicion_chance: float = Field(default=0.4, ge=0.0, le=1.0)
    suspicion_confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    # Chance that a retelling names someone else who was there.
    misname_chance: float = Field(default=0.1, ge=0.0, le=1.0)
    # Word of a theft is passed on for this many days, over at most this many hops.
    word_days: int = Field(default=5, ge=0)
    word_max_hops: int = Field(default=3, ge=0)
    # What believing someone is a thief costs them in the believer's eyes.
    trust_loss: float = Field(default=0.25, ge=0.0, le=1.0)
    affinity_loss: float = Field(default=0.2, ge=0.0, le=1.0)
    # An accusation is enough for a fine when this share of the adults, and at
    # least this many people, believe it with this much confidence.
    believers_share: float = Field(default=0.15, ge=0.0, le=1.0)
    least_believers: int = Field(default=3, ge=1)
    sure_enough: float = Field(default=0.4, ge=0.0, le=1.0)
    # Days after a theft during which someone can still be fined for it.
    trial_days: int = Field(default=4, ge=1)
    # Whether a council may pass laws that send thieves to jail, or to their
    # death (crime/sentences.py). Off: it can only fine them.
    jail: bool = False
    executions: bool = False
    # When guards patrol.
    guard_start_minute: int = Field(default=9 * 60, ge=0, lt=24 * 60)
    guard_end_minute: int = Field(default=19 * 60, gt=0, le=24 * 60)
    # Thefts stay on record (and in the API) for this many days.
    history_days: int = Field(default=10, ge=1)

    @model_validator(mode="after")
    def _guard_hours(self) -> CrimeConfig:
        # Otherwise guards would never be on duty, yet still be paid for a day.
        if self.guard_end_minute <= self.guard_start_minute:
            raise ValueError("guard_end_minute must be after guard_start_minute")
        return self


class IllnessConfig(BaseModel):
    """An illness that spreads by contact (illness/). Documented in
    SIMULATION_RULES.md §20. It never breaks out by itself: an experiment's
    `illness` intervention brings it to town."""

    # Chance to catch it in a quarter of an hour within talking distance of
    # one person who has it.
    chance: float = Field(default=0.002, ge=0.0, le=1.0)
    days: float = Field(default=4.0, gt=0.0)  # on average
    immune_days: float = Field(default=60.0, ge=0.0)  # after getting over it
    # Health lost per 15 minutes in an average case; less while resting or asleep.
    health_loss: float = Field(default=0.18, ge=0.0)
    rest_factor: float = Field(default=0.5, ge=0.0, le=1.0)
    energy_loss: float = Field(default=0.3, ge=0.0)  # on top, per 15 minutes awake
    # Cases differ: between this much milder and this much harder than average.
    spread_of_severity: float = Field(default=0.5, ge=0.0, lt=1.0)


class StoryConfig(BaseModel):
    """Biographies written on demand for the life story page (story/summary.py).

    They are for whoever looks at the town and never go back into it, so they
    have limits of their own, on top of the money caps in `cognition`.
    """

    biographies_per_day: int = Field(default=20, ge=0)  # model calls per simulated day
    biography_cost_budget_micro_usd: int = Field(default=100_000, ge=0)  # whole run: $0.10
    biography_max_tokens: int = Field(default=260, ge=16, le=1000)


class WorldConfig(BaseModel):
    movement_points_per_tick: int = 10
    house_capacity: int = 3


class SimulationConfig(BaseModel):
    name: str = "Republic"
    seed: int = 42
    population: int = Field(default=20, ge=2, le=2000)
    # Names and ages picked for the first founding citizens, in order.
    founders: list[ChosenFounder] = []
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
    housing: HousingConfig = HousingConfig()
    institutions: InstitutionsConfig = InstitutionsConfig()
    agreements: AgreementsConfig = AgreementsConfig()
    goals: GoalsConfig = GoalsConfig()
    planning: PlanningConfig = PlanningConfig()
    reflection: ReflectionConfig = ReflectionConfig()
    advice: AdviceConfig = AdviceConfig()
    minds: MindsConfig = MindsConfig()
    crime: CrimeConfig = CrimeConfig()
    illness: IllnessConfig = IllnessConfig()
    story: StoryConfig = StoryConfig()
    # How often (in ticks) the engine runs full invariant checks. 0 = never.
    invariant_check_interval: int = 0
    # In-memory event tail length (older events only live in sinks).
    event_buffer: int = 5000

    @model_validator(mode="after")
    def _founders_fit(self) -> SimulationConfig:
        check_founders(self.founders, self.population)
        return self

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
