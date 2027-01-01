"""The simulation engine: the only authority over world state.

`Simulation.step()` advances one tick through the eleven lifecycle phases
documented in docs/ARCHITECTURE.md §4. Citizens propose; the engine
validates, resolves conflicts and applies.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Callable

from pydantic import BaseModel

from republic.agents import advice, conversation, experience, goals, plans, reflection
from republic.agents.actions import Action, ActionKind, Scored
from republic.agents.citizen import (
    ActionRecord,
    Activity,
    Citizen,
    IntentionKind,
    IntentionSource,
    LifeStage,
    TravelState,
)
from republic.agents.generation import generate_citizens
from republic.agents.needs import update_needs
from republic.agents.observation import CitizenObservation
from republic.agents.observe_choices import decision_observation, routine_observation
from republic.agents.perception import citizen_context, observe, read_notice_board
from republic.agents.routine import pre_decision
from republic.agents.social import acceptance_probability
from republic.agents.utility import (
    choose,
    decision_record,
    score_candidates,
    to_intention,
)
from republic.agreements import keeping as agreements
from republic.analytics.metrics import compute_metrics
from republic.cognition.factory import ProviderConfigError, UnavailableProvider, make_provider
from republic.cognition.provider import CognitionProvider, CognitionRequest
from republic.cognition.service import CognitionService
from republic.cognition.triggers import build_request, check_trigger, describe, sanitize
from republic.crime import guards, jail, justice, stealing, witnesses
from republic.crime.record import describe_belief as describe_crime
from republic.crime.record import guard_post, sentence_of
from republic.demographics.births import lose_on_mother_death, mothers_to_be
from republic.demographics.care import estate_heirs, feed_children, pass_on_estate
from republic.demographics.daily import daily_demographics
from republic.demographics.lifecycle import assign_birth_ticks, legacy_birth_ticks
from republic.demographics.partnership import after_conversations, end_partnership
from republic.economy import enterprise, market
from republic.economy.business import SHIFT, Business, BusinessKind
from republic.economy.ledger import FOOD, RAW, AccountHolder, Ledger, LedgerTotals, TransactionSink
from republic.events.log import EventLog, EventSink
from republic.events.models import Event, EventCategory, EventType
from republic.housing.daily import daily_housing
from republic.housing.market import describe_listing, setup_housing
from republic.housing.models import Property
from republic.housing.registry import housing_on, on_death, sleeps_rough
from republic.illness import spread as illness
from republic.institutions import civics
from republic.institutions.models import CivicStats, Institution
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, daily_forgetting, remember
from republic.minds import crime as crime_minds
from republic.minds import crisis, morning
from republic.minds import desk as minds
from republic.minds.assignment import assign_founders, in_use, uses_model
from republic.minds.desk import MindDesk
from republic.minds.kinds import KINDS
from republic.rumours import tracking
from republic.simulation.clock import SimClock
from republic.simulation.config import SimulationConfig, WealthDistribution
from republic.simulation.invariants import check_invariants
from republic.simulation.rng import RngStreams, seeded_uuid, weighted_choice
from republic.simulation.state import Deposit, EventLogState, WorldState
from republic.world.generation import generate_town
from republic.world.grid import Location, LocationKind, Tile, TileType
from republic.world.pathfinding import Pathfinder
from republic.world.town import Town

CATEGORY: dict[EventType, EventCategory] = {
    EventType.SIMULATION_STARTED: EventCategory.SYSTEM,
    EventType.DAY_STARTED: EventCategory.SYSTEM,
    EventType.NOTICE_POSTED: EventCategory.SYSTEM,
    EventType.INTERVENTION: EventCategory.SYSTEM,
    EventType.FOOD_PURCHASED: EventCategory.ECONOMY,
    EventType.PURCHASE_FAILED: EventCategory.ECONOMY,
    EventType.WAGE_CHANGED: EventCategory.ECONOMY,
    EventType.PRICE_CHANGED: EventCategory.ECONOMY,
    EventType.BUSINESS_REPORT: EventCategory.ECONOMY,
    EventType.STOCK_DEPLETED: EventCategory.ECONOMY,
    EventType.WHOLESALE_TRADE: EventCategory.ECONOMY,
    EventType.WAGES_UNPAID: EventCategory.ECONOMY,
    EventType.FORAGED: EventCategory.ECONOMY,
    EventType.HIRED: EventCategory.EMPLOYMENT,
    EventType.APPLICATION_REJECTED: EventCategory.EMPLOYMENT,
    EventType.QUIT_JOB: EventCategory.EMPLOYMENT,
    EventType.FIRED: EventCategory.EMPLOYMENT,
    EventType.LAID_OFF: EventCategory.EMPLOYMENT,
    EventType.SHIFT_MISSED: EventCategory.EMPLOYMENT,
    EventType.POSITION_OPENED: EventCategory.EMPLOYMENT,
    EventType.FOOD_EATEN: EventCategory.NEEDS,
    EventType.STARVING: EventCategory.NEEDS,
    EventType.FELL_ASLEEP: EventCategory.NEEDS,
    EventType.WOKE_UP: EventCategory.NEEDS,
    EventType.COLLAPSED: EventCategory.NEEDS,
    EventType.DIED: EventCategory.LIFE,
    EventType.FELL_ILL: EventCategory.LIFE,
    EventType.RECOVERED: EventCategory.LIFE,
    EventType.NEWCOMER: EventCategory.LIFE,
    EventType.INTRODUCED: EventCategory.SOCIAL,
    EventType.CONVERSATION: EventCategory.SOCIAL,
    EventType.UTTERANCE: EventCategory.SOCIAL,
    EventType.GOSSIP: EventCategory.SOCIAL,
    EventType.FOOD_SHARED: EventCategory.SOCIAL,
    EventType.ARRIVED: EventCategory.MOVEMENT,
    EventType.TRAVEL_FAILED: EventCategory.MOVEMENT,
    EventType.ACTION_REJECTED: EventCategory.SYSTEM,
    EventType.COGNITION_DECISION: EventCategory.COGNITION,
    EventType.COGNITION_FALLBACK: EventCategory.COGNITION,
    EventType.PARTNERSHIP_PROPOSED: EventCategory.SOCIAL,
    EventType.PARTNERSHIP_DECLINED: EventCategory.SOCIAL,
    EventType.PARTNERSHIP_FORMED: EventCategory.LIFE,
    EventType.PARTNERSHIP_ENDED: EventCategory.LIFE,
    EventType.MOVED_HOME: EventCategory.LIFE,
    EventType.CHILD_EXPECTED: EventCategory.LIFE,
    EventType.BIRTH: EventCategory.LIFE,
    EventType.PREGNANCY_LOST: EventCategory.LIFE,
    EventType.CHILD_FED: EventCategory.NEEDS,
    EventType.LIFE_STAGE_CHANGED: EventCategory.LIFE,
    EventType.CAME_OF_AGE: EventCategory.LIFE,
    EventType.INHERITED: EventCategory.ECONOMY,
    EventType.AGREEMENT_MADE: EventCategory.SOCIAL,
    EventType.DEAL_DECLINED: EventCategory.SOCIAL,
    EventType.DEAL_FAILED: EventCategory.SOCIAL,
    EventType.PROMISE_KEPT: EventCategory.SOCIAL,
    EventType.PROMISE_BROKEN: EventCategory.SOCIAL,
    EventType.PROMISE_LAPSED: EventCategory.SOCIAL,
    EventType.GOAL_SET: EventCategory.LIFE,
    EventType.GOAL_ACHIEVED: EventCategory.LIFE,
    EventType.GOAL_ABANDONED: EventCategory.LIFE,
    EventType.PLAN_MADE: EventCategory.LIFE,
    EventType.PLAN_ENDED: EventCategory.LIFE,
    EventType.REFLECTED: EventCategory.LIFE,
    EventType.ADVICE_TAKEN: EventCategory.SOCIAL,
    EventType.VENTURE_PLANNED: EventCategory.ECONOMY,
    EventType.BUSINESS_FOUNDED: EventCategory.ECONOMY,
    EventType.VENTURE_FAILED: EventCategory.ECONOMY,
    EventType.OWNER_INVESTED: EventCategory.ECONOMY,
    EventType.BUSINESS_INHERITED: EventCategory.ECONOMY,
    EventType.BUSINESS_CLOSED: EventCategory.ECONOMY,
    EventType.LEASE_SIGNED: EventCategory.HOUSING,
    EventType.LEASE_ENDED: EventCategory.HOUSING,
    EventType.RENT_PAID: EventCategory.HOUSING,
    EventType.RENT_MISSED: EventCategory.HOUSING,
    EventType.RENT_CHANGED: EventCategory.HOUSING,
    EventType.EVICTED: EventCategory.HOUSING,
    EventType.HOUSE_LISTED: EventCategory.HOUSING,
    EventType.HOUSE_SOLD: EventCategory.HOUSING,
    EventType.BECAME_HOMELESS: EventCategory.HOUSING,
    EventType.DRIVE_STARTED: EventCategory.POLITICS,
    EventType.DRIVE_SIGNED: EventCategory.POLITICS,
    EventType.DRIVE_LAPSED: EventCategory.POLITICS,
    EventType.INSTITUTION_FOUNDED: EventCategory.POLITICS,
    EventType.MEMBER_JOINED: EventCategory.POLITICS,
    EventType.MEMBER_LEFT: EventCategory.POLITICS,
    EventType.MEETING_HELD: EventCategory.POLITICS,
    EventType.MEETING_FAILED: EventCategory.POLITICS,
    EventType.LEADER_ELECTED: EventCategory.POLITICS,
    EventType.LAW_ENACTED: EventCategory.POLITICS,
    EventType.LAW_REPEALED: EventCategory.POLITICS,
    EventType.PROPOSAL_REJECTED: EventCategory.POLITICS,
    EventType.TAX_COLLECTED: EventCategory.POLITICS,
    EventType.AID_PAID: EventCategory.POLITICS,
    EventType.THEFT: EventCategory.CRIME,
    EventType.THEFT_SEEN: EventCategory.CRIME,
    EventType.THEFT_DISCOVERED: EventCategory.CRIME,
    EventType.THEFT_PUNISHED: EventCategory.CRIME,
    EventType.THEFT_FORGIVEN: EventCategory.CRIME,
    EventType.THEFT_WARNED: EventCategory.CRIME,
    EventType.LEFT_JAIL: EventCategory.CRIME,
    EventType.EXECUTION_CALLED_OFF: EventCategory.CRIME,
    EventType.GUARD_HIRED: EventCategory.CRIME,
    EventType.GUARD_LEFT: EventCategory.CRIME,
}

EventValue = int | float | str | bool | None


class TickResult(BaseModel):
    tick: int
    time: str
    day: int
    events: list[Event]
    metrics: dict[str, float]
    # Citizens born this tick or whose identity (age, stage, home) changed.
    identity_changes: list[str] = []
    # True when the map changed this tick (a business built or closed).
    map_changed: bool = False


TickListener = Callable[[TickResult], None]


log = logging.getLogger("republic.engine")


def _provider_for_saved_run(state: WorldState) -> CognitionProvider:
    """A saved run whose provider is not set up here still loads and runs.

    For example, a snapshot made with OpenAI opened on a machine without
    OPENAI_API_KEY: Tier 3 calls fail with the reason and citizens use Tier 2.
    """
    cfg = state.config.cognition
    try:
        return make_provider(cfg)
    except ProviderConfigError as exc:
        log.warning("cognition provider unavailable for %s: %s", state.simulation_id, exc)
        name = f"{cfg.provider}:{cfg.model}" if cfg.model else cfg.provider
        return UnavailableProvider(name, str(exc))


def _first_people(config: SimulationConfig, rngs: RngStreams) -> tuple[Town, list[Citizen]]:
    """The town as it is built, and the people who move in."""
    cap = config.world.house_capacity
    founder_houses = math.ceil(config.population / cap)
    extra = (
        math.ceil(founder_houses * config.housing.vacant_house_share)
        if config.housing.enabled
        else 0
    )
    town = generate_town(config.population, cap, rngs.world, extra_houses=extra)
    houses = town.by_kind(LocationKind.HOUSE)[:founder_houses]
    people = generate_citizens(
        config.population,
        houses,
        cap,
        rngs.init,
        config.founders,
        sex_rng=rngs.sex,
    )
    return town, people


def preview_founders(config: SimulationConfig) -> list[tuple[Citizen, str]]:
    """Who would found this town, each with the name of their home. Creates nothing."""
    town, citizens = _first_people(config, RngStreams(config.seed))
    homes = {house.id: house.name for house in town.by_kind(LocationKind.HOUSE)}
    return [(c, homes[c.home_id]) for c in citizens]


class Simulation:
    # -- construction ------------------------------------------------------
    def __init__(self, state: WorldState, provider: CognitionProvider | None = None) -> None:
        self.state = state
        self.cfg = state.config
        self.clock: SimClock = state.clock
        self.rng = RngStreams.from_state(state.rng)
        self.citizens: dict[str, Citizen] = {c.id: c for c in state.citizens}
        self.businesses: dict[str, Business] = {b.id: b for b in state.businesses}
        self.locations: dict[str, Location] = {loc.id: loc for loc in state.town.locations}
        self._open: list[Business] = [b for b in state.businesses if b.is_open]
        self.business_at: dict[str, Business] = {b.location_id: b for b in self._open}
        self.properties: dict[str, Property] = {p.house_id: p for p in state.housing.properties}
        self.institutions: dict[str, Institution] = {i.id: i for i in state.institutions}
        self.pathfinder = Pathfinder(state.town.grid)
        self.ledger = Ledger(self._holder, totals=state.ledger)
        self.ledger.recent.extend(state.recent_transactions)
        ev = state.events
        self.log = EventLog(self.cfg.event_buffer, next_seq=ev.next_seq, digest=ev.digest)
        self.log.counts = dict(ev.counts)
        self.log.recent.extend(ev.recent)
        self.cognition = CognitionService(
            provider or make_provider(self.cfg.cognition),
            self.cfg.cognition,
            state.cognition,
        )
        self.minds = MindDesk(KINDS, self.cognition, self.cfg.minds, state.minds, state.clock.tick)
        self.occupants: dict[str, list[str]] = {}
        self.cells: dict[tuple[int, int], list[str]] = {}
        self.priority: dict[str, int] = {}
        self._injected: dict[str, Action] = {}
        self._conversations: list[conversation.Conversation] = []
        self._listeners: list[TickListener] = []
        self.metrics: dict[str, float] = (
            dict(state.metrics_history[-1]) if state.metrics_history else {}
        )
        self.invariant_violations: list[str] = []
        self._identity_changes: list[str] = []
        self._map_changed = False
        legacy_birth_ticks(state.citizens, state.clock.tick, self.cfg.ticks_per_year)

    @classmethod
    def create(
        cls,
        config: SimulationConfig,
        provider: CognitionProvider | None = None,
        simulation_id: str | None = None,
        *,
        event_sink: EventSink | None = None,
        transaction_sink: TransactionSink | None = None,
    ) -> Simulation:
        rngs = RngStreams(config.seed)
        town, citizens = _first_people(config, rngs)
        assign_birth_ticks(citizens, config.demographics, config.ticks_per_year, rngs.demographics)
        eco = config.economy
        pop = config.population

        def make_business(
            kind: BusinessKind,
            loc_kind: LocationKind,
            product: str,
            price: int,
            per_capita: float,
        ) -> Business:
            shift = SHIFT[kind]
            loc = town.first(loc_kind)
            biz_id = f"biz-{kind.value}"
            loc.business_id = biz_id
            return Business(
                id=biz_id,
                name=loc.name,
                kind="business",
                business_kind=kind,
                location_id=loc.id,
                product=product,
                price=price,
                wage_per_tick=eco.initial_wage_per_tick,
                max_employees=max(1, round(per_capita * pop)),
                shift_start_minute=shift[0],
                shift_end_minute=shift[1],
                objectives=["stay solvent", "sell its product"],
                rules={"price": "follows stock", "wage": "follows cash runway"},
            )

        businesses = [
            make_business(
                BusinessKind.FARM,
                LocationKind.FARM,
                FOOD,
                eco.initial_wholesale_food_price,
                eco.farm_jobs_per_capita,
            ),
            make_business(
                BusinessKind.WORKSHOP,
                LocationKind.WORKSHOP,
                RAW,
                eco.initial_raw_material_price,
                eco.workshop_jobs_per_capita,
            ),
            make_business(
                BusinessKind.GROCERY,
                LocationKind.GROCERY,
                FOOD,
                eco.initial_retail_food_price,
                eco.grocery_jobs_per_capita,
            ),
        ]
        wilds = town.first(LocationKind.WILDS)
        deposits = [
            Deposit(
                resource="wild_food",
                location_id=wilds.id,
                amount=float(eco.wild_food_capacity_per_capita * pop),
                capacity=float(eco.wild_food_capacity_per_capita * pop),
                regrowth_per_day=eco.wild_food_regrowth_per_capita_per_day * pop,
            ),
            Deposit(
                resource="timber",
                location_id=wilds.id,
                amount=float(eco.timber_capacity_per_capita * pop),
                capacity=float(eco.timber_capacity_per_capita * pop),
                regrowth_per_day=eco.timber_regrowth_per_capita_per_day * pop,
            ),
        ]
        state = WorldState(
            simulation_id=simulation_id or seeded_uuid(rngs.init),
            config=config,
            clock=SimClock(tick=0, tick_minutes=config.tick_minutes, start_time=config.start_time),
            town=town,
            citizens=citizens,
            businesses=businesses,
            deposits=deposits,
            ledger=LedgerTotals(),
            events=EventLogState(),
            rng=rngs.to_state(),
        )
        sim = cls(state, provider)
        sim.rng = rngs
        assign_founders(sim)
        if event_sink is not None:
            sim.log.add_sink(event_sink)
        if transaction_sink is not None:
            sim.ledger.add_sink(transaction_sink)
        sim._initialise_economy()
        if config.housing.enabled:
            setup_housing(sim)
        if jail.needed(sim):
            jail.put_up(sim)
        civics.check_founding_laws(sim)
        civics.install_ruler(sim)
        sim.emit(
            EventType.SIMULATION_STARTED,
            f"{config.name} begins with {pop} citizens (seed {config.seed}).",
            data={"seed": config.seed, "population": pop},
            importance=0.9,
        )
        return sim

    def _initialise_economy(self) -> None:
        cfg = self.cfg.economy
        rng = self.rng.init
        pop = self.cfg.population
        for c in self.state.citizens:
            if cfg.initial_wealth_distribution == WealthDistribution.EQUAL:
                money = cfg.initial_wealth_mean
            elif cfg.initial_wealth_distribution == WealthDistribution.UNIFORM:
                money = rng.randint(0, 2 * cfg.initial_wealth_mean)
            else:
                sigma = 0.6
                mu = math.log(cfg.initial_wealth_mean) - sigma * sigma / 2
                money = int(rng.lognormvariate(mu, sigma))
            self.ledger.genesis(c.id, money)
            self.ledger.genesis_resource(
                c.id, FOOD, rng.randint(cfg.initial_food_min, cfg.initial_food_max)
            )
        weights = {BusinessKind.FARM: 1.2, BusinessKind.GROCERY: 1.0, BusinessKind.WORKSHOP: 0.6}
        stock = {
            BusinessKind.FARM: (FOOD, 2 * pop),
            BusinessKind.GROCERY: (FOOD, 3 * pop),
            BusinessKind.WORKSHOP: (RAW, pop),
        }
        for b in self.state.businesses:
            self.ledger.genesis(
                b.id, int(cfg.business_initial_balance_per_capita * pop * weights[b.business_kind])
            )
            res, qty = stock[b.business_kind]
            self.ledger.genesis_resource(b.id, res, qty)
            if b.business_kind == BusinessKind.FARM:
                self.ledger.genesis_resource(b.id, RAW, pop)
            b.demand_ema = (
                pop * 2.5 if b.product == FOOD else pop * 2.5 * self.cfg.economy.farm_raw_per_food
            )

        # Initial employment: fill a share of each business's slots with the
        # most skilled citizens not yet employed.
        skill_of = {BusinessKind.FARM: "farming", BusinessKind.WORKSHOP: "crafting",
                    BusinessKind.GROCERY: "retail"}  # fmt: skip
        for b in self.state.businesses:
            slots = round(b.max_employees * cfg.initial_employment_rate)
            pool = [c for c in self.state.citizens if c.employer_id is None]
            pool.sort(key=lambda c: (-c.skills[skill_of[b.business_kind]], c.id))
            for c in pool[:slots]:
                b.member_ids.append(c.id)
                c.employer_id = b.id
                c.worked_this_shift = True

        # Innate knowledge: where they live, where they work, what food costs.
        grocery = self.first_business(BusinessKind.GROCERY)
        for c in self.state.citizens:
            believe(c, f"price:food:{grocery.id}", grocery.price, KnowledgeSource.INNATE, 0)
            if c.employer_id is not None:
                emp = self.businesses[c.employer_id]
                believe(c, f"wage:{emp.id}", emp.wage_per_tick, KnowledgeSource.INNATE, 0)

    def _holder(self, holder_id: str) -> AccountHolder:
        if holder_id in self.citizens:
            return self.citizens[holder_id]
        if holder_id in self.institutions:
            return self.institutions[holder_id]
        return self.businesses[holder_id]

    def ledger_holder(self, holder_id: str) -> AccountHolder:
        return self._holder(holder_id)

    @property
    def civic_stats(self) -> CivicStats:
        return self.state.civic_stats

    def add_institution(self, inst: Institution) -> None:
        """Register an institution founded by citizens (or by an experiment's config)."""
        self.state.institutions.append(inst)
        self.institutions[inst.id] = inst

    def history(self, c: Citizen, action: str, outcome: str, detail: str | None = None) -> None:
        self._history(c, action, outcome, detail)

    # -- helpers used by the agent and economy modules -------------------------
    def emit(
        self,
        type_: EventType,
        message: str,
        actors: list[str] | None = None,
        location_id: str | None = None,
        data: dict[str, EventValue] | None = None,
        importance: float = 0.5,
    ) -> Event:
        event = Event(
            seq=self.log.allocate_seq(),
            tick=self.clock.tick,
            time=self.clock.now.isoformat(),
            type=type_,
            category=CATEGORY[type_],
            message=message,
            actor_ids=actors or [],
            location_id=location_id,
            data=data or {},
            importance=importance,
        )
        return self.log.append(event)

    def name_of(self, entity_id: str) -> str:
        if entity_id in self.citizens:
            return self.citizens[entity_id].name
        if entity_id in self.businesses:
            return self.businesses[entity_id].name
        if entity_id in self.locations:
            return self.locations[entity_id].name
        if entity_id in self.institutions:
            return self.institutions[entity_id].name
        return entity_id

    def describe_belief(self, key: str, value: object) -> str:
        kind, _, ref = key.partition(":")
        if kind == "price":
            biz_id = ref.split(":", 1)[1]
            return f"that food costs {value} at {self.name_of(biz_id)}"
        if kind == "stock":
            biz_id = ref.split(":", 1)[1]
            return f"that {self.name_of(biz_id)} has {value} food in stock"
        if kind == "opening":
            if value in (0, False):
                return f"that {self.name_of(ref)} is not hiring"
            return f"that {self.name_of(ref)} is hiring"
        if kind == "wage":
            return f"that {self.name_of(ref)} pays {value} per tick"
        if kind == "wild_food":
            return f"that there is wild food ({value}) in {self.name_of(ref)}"
        if kind in ("rent", "sale", "free"):
            return describe_listing(kind, self.name_of(ref), value)
        civic = civics.describe_belief(key, value)
        if civic is not None:
            return civic
        return describe_crime(self, key, value) or f"about {key}"

    @property
    def open_businesses(self) -> list[Business]:
        """Businesses still trading, in the order they were created."""
        return self._open

    def first_business(self, kind: BusinessKind) -> Business:
        """The oldest open business of a kind (the town's founding one while
        it trades)."""
        for b in self._open:
            if b.business_kind == kind:
                return b
        for b in self.state.businesses:
            if b.business_kind == kind:
                return b
        raise KeyError(kind)

    def register_business(self, biz: Business) -> None:
        """Add a newly founded business (its account starts empty)."""
        if biz.balance != 0 or any(q != 0 for q in biz.inventory.values()):
            raise ValueError("new businesses must start with nothing")
        self.state.businesses.append(biz)
        self.businesses[biz.id] = biz
        self._open.append(biz)
        self.business_at[biz.location_id] = biz

    def business_closed(self, biz: Business) -> None:
        if biz in self._open:
            self._open.remove(biz)
        if self.business_at.get(biz.location_id) is biz:
            del self.business_at[biz.location_id]
        self.map_changed()

    def map_changed(self) -> None:
        self._map_changed = True

    def build_premises(self, site: Location) -> None:
        """Put up a building on an empty lot: its tiles become walls with a
        door at the lot's entrance. Anyone standing on the new walls steps out
        to the door, and walks that crossed the plot are re-planned."""
        grid = self.state.town.grid
        rows = [list(r) for r in grid.rows]
        for y in range(site.y, site.y + site.height):
            for x in range(site.x, site.x + site.width):
                rows[y][x] = TileType.BUILDING.value
        ex, ey = site.entrance
        rows[ey][ex] = TileType.ENTRANCE.value
        grid.rows = ["".join(r) for r in rows]
        self.pathfinder = Pathfinder(grid)
        for c in self.alive:
            if site.contains(c.position) and c.position != site.entrance:
                c.position = site.entrance
            if c.travel is not None and any(
                site.contains(t) and t != site.entrance for t in c.travel.path
            ):
                c.travel = None  # re-planned on the next move
        self.map_changed()

    def first_business_kind(self, kind: str) -> Business:
        return self.first_business(BusinessKind(kind))

    def first_location(self, kind: LocationKind) -> Location:
        return self.state.town.first(kind)

    def first_location_id(self, kind: str) -> str:
        return self.state.town.first(LocationKind(kind)).id

    def deposit(self, resource: str) -> Deposit:
        for d in self.state.deposits:
            if d.resource == resource:
                return d
        raise KeyError(resource)

    def is_staffed(self, biz: Business) -> bool:
        # Movement, sleep and resignations can change staffing between observation and sale.
        return (
            biz.is_open
            and biz.shift_start_minute <= self.clock.minute_of_day < biz.shift_end_minute
            and any(
                self.citizens[cid].location_id == biz.location_id
                and self.citizens[cid].activity != Activity.SLEEPING
                for cid in biz.member_ids
            )
        )

    def movement_points(self) -> int:
        return max(1, round(self.cfg.scale(self.cfg.world.movement_points_per_tick)))

    def travel_ticks(self, c: Citizen, location_id: str) -> float | None:
        loc = self.locations[location_id]
        path = self.pathfinder.path(c.position, loc.entrance)
        if path is None:
            return None
        return self.pathfinder.path_cost(path) / self.movement_points()

    def nearby(self, c: Citizen) -> list[Citizen]:
        """Citizens this one can perceive (same place, or close by in the open)."""
        found: dict[str, Citizen] = {}
        here = self.locations.get(c.location_id) if c.location_id else None
        if here is not None:
            for cid in self.occupants.get(here.id, []):
                if cid != c.id:
                    found[cid] = self.citizens[cid]
            if here.is_building:
                return list(found.values())
        radius = self.cfg.social.perception_radius
        cx, cy = c.position[0] // radius, c.position[1] // radius
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for cid in self.cells.get((cx + dx, cy + dy), []):
                    if cid == c.id or cid in found:
                        continue
                    o = self.citizens[cid]
                    if (
                        abs(o.position[0] - c.position[0]) + abs(o.position[1] - c.position[1])
                        <= radius
                    ):
                        found[cid] = o
        return list(found.values())

    def can_talk(self, a: Citizen, b: Citizen) -> bool:
        return a.language == b.language and self.within_reach(a, b)

    def within_reach(self, a: Citizen, b: Citizen) -> bool:
        """In the same place, or close enough out in the open to talk."""
        if a.location_id is not None and a.location_id == b.location_id:
            return True
        if self._inside(a) or self._inside(b):
            return False
        dist = abs(a.position[0] - b.position[0]) + abs(a.position[1] - b.position[1])
        return dist <= self.cfg.social.interaction_distance

    def _inside(self, c: Citizen) -> bool:
        return c.location_id is not None and self.locations[c.location_id].is_building

    def identity_changed(self, citizen_id: str) -> None:
        if citizen_id not in self._identity_changes:
            self._identity_changes.append(citizen_id)

    def add_citizen(self, c: Citizen) -> None:
        """Add a newborn or a newcomer. Their balance and inventory start empty,
        so no money or food is created here; what a newcomer brings goes
        through the ledger."""
        if c.balance != 0 or any(q != 0 for q in c.inventory.values()):
            raise ValueError("new citizens must start with nothing")
        self.state.citizens.append(c)
        self.citizens[c.id] = c
        self.identity_changed(c.id)

    def add_listener(self, listener: TickListener) -> None:
        self._listeners.append(listener)

    def inject_action(self, action: Action) -> None:
        """Replace a citizen's proposal for the next tick (tests, future tools).

        Injected actions go through the same validation as any other.
        """
        self._injected[action.citizen_id] = action

    @property
    def alive(self) -> list[Citizen]:
        return [c for c in self.state.citizens if c.alive]

    # -- the tick ------------------------------------------------------------
    def step(self) -> TickResult:
        tick = self.clock.tick
        self.ledger.tick = tick
        self._identity_changes = []
        self._map_changed = False

        # 0. What model minds have made up their minds about since the last tick.
        minds.collect(self)

        # 1. Environment.
        # A tick straddling 06:00 still belongs to yesterday. Plan on the first
        # tick starting at or after 06:00, even when the tick size does not divide a day.
        since_dawn = (self.clock.minute_of_day - 6 * 60) % (24 * 60)
        if since_dawn < self.clock.tick_minutes and self.state.last_planning_day != self.clock.day:
            self._start_day()
            minds.settle(self)
            morning.daily(self)  # once the day's bigger decisions are made
            minds.settle(self)

        # 2. Needs.
        rough = housing_on(self)
        carrying = mothers_to_be(self)  # looked up in only
        for c in self.alive:
            outside = rough and sleeps_rough(self, c) and sentence_of(self, c) is None
            update_needs(c, self.cfg, sleeping_rough=outside, carrying=c.id in carrying)
            self._check_wellbeing(c)
        jail.run(self)

        # 3. Observations.
        self.look_around()
        illness.run_course(self)
        for c in self.alive:
            observe(self, c)

        # 4. Proposals.
        actions = self._propose()

        # 5-7. Resolve, validate, apply.
        order = [c.id for c in self.alive]
        self.rng.resolution.shuffle(order)
        self.priority = {cid: i for i, cid in enumerate(order)}
        valid: list[Action] = []
        for cid in order:
            action = actions.get(cid)
            if action is None:
                continue
            reason = self._validate(self.citizens[cid], action)
            if reason is not None:
                self._reject(self.citizens[cid], action, reason)
            else:
                valid.append(action)
        self._apply(valid)
        minds.settle(self)

        # 8. Events are recorded as they happen (see emit).
        # 9. Memories and relationships are updated by the social and economy modules.

        # 10. Metrics (hourly; aggregate statistics change slowly).
        if tick % max(1, self.clock.ticks_for_minutes(60)) == 0 or not self.metrics:
            self.metrics = compute_metrics(self)
            self.state.metrics_history.append(self.metrics)
            if len(self.state.metrics_history) > 24 * 90:
                del self.state.metrics_history[:24]
        interval = self.cfg.invariant_check_interval
        if interval and tick % interval == 0:
            self.invariant_violations.extend(f"tick {tick}: {p}" for p in check_invariants(self))

        # 11. Broadcast.
        result = TickResult(
            tick=tick,
            time=self.clock.now.isoformat(),
            day=self.clock.day,
            events=self.log.take_pending(),
            metrics=self.metrics,
            identity_changes=list(self._identity_changes),
            map_changed=self._map_changed,
        )
        self.clock.tick += 1
        for listener in self._listeners:
            listener(result)
        return result

    def run(self, ticks: int) -> None:
        for _ in range(ticks):
            self.step()

    # -- phase 1 ----------------------------------------------------------------
    def _start_day(self) -> None:
        self.state.last_planning_day = self.clock.day
        tick = self.clock.tick
        if tick > 0:
            for d in self.state.deposits:
                d.amount = min(d.capacity, d.amount + d.regrowth_per_day)
        self.ledger.reset_daily()
        self.cognition.reset_daily()
        minds.new_day(self)
        for c in self.alive:
            if tick > 0:
                c.income_yesterday = c.income_today
                if c.employer_id is None and guard_post(self, c) is None:
                    c.days_unemployed += 1
                else:
                    c.days_employed += 1
            c.income_today = 0
            c.spent_today = 0
            c.cognition_calls_today = 0
            c.mind_calls_today = {}
            daily_forgetting(c, tick, self.cfg.memory)
        market.daily_planning(self)
        daily_demographics(self)
        daily_housing(self)
        civics.daily(self)
        if self.cfg.crime.enabled:
            justice.daily(self)
        enterprise.daily_ventures(self)
        agreements.daily(self)
        self._update_reputation()
        advice.daily(self)
        reflection.daily(self)
        goals.daily(self)
        self.emit(
            EventType.DAY_STARTED,
            f"Day {self.clock.day + 1} begins ({self.clock.now:%A %d %B %Y}).",
            data={"day": self.clock.day + 1, "population": len(self.alive)},
            importance=0.6,
        )

    def _update_reputation(self) -> None:
        sums: dict[str, list[float]] = {}
        trusts: dict[str, list[float]] = {}
        for c in self.state.citizens:
            for rel in c.relationships.values():
                if rel.familiarity > 0.05:
                    sums.setdefault(rel.target_id, []).append(rel.affinity)
                    trusts.setdefault(rel.target_id, []).append(rel.trust)
        for c in self.state.citizens:
            vals = sums.get(c.id, [])
            c.reputation = round(sum(vals) / len(vals), 4) if vals else 0.0
            tvals = trusts.get(c.id, [])
            c.trustworthiness = round(sum(tvals) / len(tvals), 4) if tvals else 0.0

    # -- phase 2 ----------------------------------------------------------------
    def _check_wellbeing(self, c: Citizen) -> None:
        n = c.needs
        if n.hunger >= self.cfg.needs.starving_threshold and not c.starving_reported:
            c.starving_reported = True
            ev = self.emit(
                EventType.STARVING,
                f"{c.name} is starving.",
                [c.id],
                c.location_id,
                data={"food": c.food, "balance": c.balance},
                importance=0.8,
            )
            remember(
                c,
                self.clock.tick,
                MemoryKind.LIFE_EVENT,
                "I went hungry for so long that I started to starve.",
                0.9,
                -0.9,
                KnowledgeSource.EXPERIENCE,
                event_seq=ev.seq,
                tags=["food", "hunger"],
                capacity=self.cfg.memory.capacity,
            )
        elif n.hunger < 60:
            c.starving_reported = False
        if n.health <= 0:
            tired_out = "illness" if c.illness is not None else "exhaustion"
            self.die(c, "starvation" if n.hunger >= 85 else tired_out)

    def die(self, c: Citizen, cause: str, message: str | None = None) -> None:
        """End a life. `message` is for the event log, where "X died of..." won't do."""
        c.alive = False
        c.died_tick = self.clock.tick
        c.activity = Activity.DEAD
        c.intention = None
        c.travel = None
        if c.employer_id is not None:
            biz = self.businesses[c.employer_id]
            market.separate(self, c, biz, EventType.LAID_OFF, "deceased")
        c.venture = None
        civics.on_death(self, c)
        guards.dismiss(self, c, "died")
        jail.leave(self, c)
        illness.on_death(self, c)
        self.emit(
            EventType.DIED,
            message or f"{c.name} died of {cause}.",
            [c.id],
            c.location_id,
            data={"cause": cause, "age": c.age, "balance": c.balance, "food": c.food},
            importance=1.0,
        )
        lose_on_mother_death(self, c)
        if self.cfg.businesses.enabled:
            # Before the estate passes, so a wind-down's proceeds go with it.
            enterprise.owner_died(self, c)
        stats = self.state.demography
        stats.deaths_by_cause[cause] = stats.deaths_by_cause.get(cause, 0) + 1
        if housing_on(self):
            demo = self.cfg.demographics
            on_death(self, c, estate_heirs(self, c) if demo.enabled and demo.inheritance else [])
        if self.cfg.demographics.enabled:
            if self.cfg.demographics.inheritance:
                pass_on_estate(self, c)
            if c.partner_id is not None:
                partner = self.citizens[c.partner_id]
                end_partnership(self, c, partner, "death")
                remember(
                    partner,
                    self.clock.tick,
                    MemoryKind.LIFE_EVENT,
                    f"My partner {c.name} died.",
                    1.0,
                    -0.95,
                    KnowledgeSource.EXPERIENCE,
                    others=[c.id],
                    tags=["death", "partnership", c.id],
                    capacity=self.cfg.memory.capacity,
                )
        for other in self.state.citizens:
            rel = other.relationships.get(c.id)
            if other.alive and rel is not None and rel.familiarity > 0.2:
                remember(
                    other,
                    self.clock.tick,
                    MemoryKind.LIFE_EVENT,
                    f"{c.name} {'was executed' if cause == jail.EXECUTION else 'died'}.",
                    0.9,
                    -0.8 * max(0.2, rel.affinity),
                    KnowledgeSource.HEARSAY,
                    others=[c.id],
                    tags=["death", c.id],
                    capacity=self.cfg.memory.capacity,
                )

    # -- phase 3 ----------------------------------------------------------------
    def look_around(self) -> None:
        self.occupants = {}
        self.cells = {}
        radius = self.cfg.social.perception_radius
        for c in self.alive:
            if c.location_id is not None:
                self.occupants.setdefault(c.location_id, []).append(c.id)
            if not self._inside(c):
                key = (c.position[0] // radius, c.position[1] // radius)
                self.cells.setdefault(key, []).append(c.id)

    # -- phase 4 ----------------------------------------------------------------
    def _routine(self, c: Citizen) -> None:
        change = pre_decision(routine_observation(self, c))
        if change is None:
            return
        experience.look_back(self, c)
        c.intention = change.intention
        if change.stop_travel:
            c.travel = None
        if change.event == EventType.WOKE_UP:
            c.activity = Activity.IDLE
            c.collapsed = False
            self.emit(
                EventType.WOKE_UP, f"{c.name} woke up.", [c.id], c.location_id, importance=0.05
            )
        elif change.event == EventType.COLLAPSED:
            c.collapsed = True
            self.emit(
                EventType.COLLAPSED,
                f"{c.name} collapsed from exhaustion.",
                [c.id],
                c.location_id,
                importance=0.6,
            )

    def decide(
        self,
        c: Citizen,
        view: CitizenObservation,
        scored: list[Scored],
        trigger: str = "replan",
        pick: Scored | None = None,
        rationale: str | None = None,
        by_rules: bool = False,  # the pick was drawn from the scores already
    ) -> None:
        if not scored:
            return
        rolled: float | None = None
        if pick is None or by_rules:
            roll = 0.0 if by_rules else self.rng.decisions.random()
            drawn, probs = choose(view.personality, scored, roll)
            rolled = roll if pick is None else None
            pick = pick or drawn
            source = IntentionSource.UTILITY
            tier = 2
        else:
            probs = [1.0 if option is pick else 0.0 for option in scored]
            source = IntentionSource.COGNITION
            tier = 3
        tracking.chose(self, c, view.personality, scored, pick, rolled)
        c.recent_decisions.append(
            decision_record(self.clock.tick, pick, scored, probs, tier, trigger, rationale)
        )
        keep = self.cfg.memory.decisions_kept
        if len(c.recent_decisions) > keep:
            del c.recent_decisions[: len(c.recent_decisions) - keep]
        c.intention = to_intention(self.clock.tick, self.clock.ticks_for_minutes(90), pick, source)
        experience.set_out(self, c)

    def _propose(self) -> dict[str, Action]:
        actions: dict[str, Action] = {}
        pending: list[tuple[Citizen, str, CognitionRequest, dict[str, Scored]]] = []
        scored_for: dict[str, tuple[CitizenObservation, list[Scored]]] = {}
        crises: list[crisis.Crisis] = []
        only_minds = in_use(self)
        for c in self.alive:
            injected = self._injected.pop(c.id, None)
            if injected is not None:
                actions[c.id] = injected
                continue
            self._routine(c)
            if c.activity == Activity.SLEEPING:
                actions[c.id] = Action(citizen_id=c.id, kind=ActionKind.SLEEP)  # stay asleep
                continue
            if sentence_of(self, c) is not None:
                actions[c.id] = jail.action(self, c)  # nothing to decide for them
                continue
            if c.intention is not None:
                continue
            experience.look_back(self, c)
            goals.take_stock(self, c)
            view = plans.look_ahead(self, c, decision_observation(self, c))
            scored = score_candidates(view)
            if self.cfg.crime.enabled and uses_model(self, c):
                scored = crime_minds.set_aside(self, c, view, scored)
                if c.intention is not None:
                    continue  # settled on the spot, and they are off
            # Only adults escalate to Tier 3.
            trigger = check_trigger(view)
            if trigger is not None and scored and uses_model(self, c):
                c.last_trigger_day[trigger] = self.clock.day
                crises.append((c, trigger, view, scored))
                continue
            if trigger is not None and scored and not only_minds:
                if self.cognition.has_global_budget(pending=len(pending)):
                    context = citizen_context(self, c, tags=[trigger])
                    tracking.in_context(self, c, trigger, context)
                    request, by_id = build_request(view, context, trigger, scored)
                    pending.append((c, trigger, request, by_id))
                    scored_for[c.id] = view, scored
                    continue
                self.state.cognition.stats.budget_denials += 1
            self.decide(c, view, scored)

        if pending:
            outcomes = self.cognition.decide_batch([p[2] for p in pending])
            for (c, trigger, _req, by_id), outcome in zip(pending, outcomes, strict=True):
                c.model_fallbacks += outcome.response is None  # True counts as 1
                if not outcome.denied:
                    c.model_calls += 1
                    c.cognition_calls_today += 1
                    c.last_trigger_day[trigger] = self.clock.day
                view, typed = scored_for[c.id]
                pick = by_id.get(outcome.response.action_id) if outcome.response else None
                if pick is not None and outcome.response is not None:
                    rationale = sanitize(outcome.response.rationale)
                    self.decide(c, view, typed, trigger, pick, rationale)
                    self.emit(
                        EventType.COGNITION_DECISION,
                        f"{c.name} thought hard ({trigger.replace('_', ' ')}) and decided: "
                        f"{describe(pick, view).lower()}.",
                        [c.id],
                        c.location_id,
                        data={
                            "trigger": trigger,
                            "choice": pick.kind.value,
                            "provider": self.cognition.provider.name,
                            "rationale": rationale,
                        },
                        importance=0.55,
                    )
                else:
                    self.emit(
                        EventType.COGNITION_FALLBACK,
                        f"{c.name} could not make up their mind and fell back on habit.",
                        [c.id],
                        c.location_id,
                        data={"trigger": trigger, "error": (outcome.error or "")[:200]},
                        importance=0.3,
                    )
                    self.decide(c, view, typed, trigger=f"fallback:{trigger}")
        if crises:
            crisis.think_hard(self, crises)

        for c in self.alive:
            if c.id not in actions:
                actions[c.id] = self._derive_action(c)
        return actions

    def _derive_action(self, c: Citizen) -> Action:
        it = c.intention
        if it is None:
            return Action(citizen_id=c.id, kind=ActionKind.IDLE)
        origin = it.source.value
        if it.kind == IntentionKind.SLEEP and it.location_id is None:
            return Action(citizen_id=c.id, kind=ActionKind.SLEEP, origin=origin)
        if it.location_id is not None and c.location_id != it.location_id:
            return Action(
                citizen_id=c.id, kind=ActionKind.MOVE, location_id=it.location_id, origin=origin
            )
        simple = {
            IntentionKind.SLEEP: ActionKind.SLEEP,
            IntentionKind.REST: ActionKind.REST,
            IntentionKind.EAT: ActionKind.EAT,
            IntentionKind.WORK: ActionKind.WORK,
            IntentionKind.BUY_FOOD: ActionKind.BUY,
            IntentionKind.SEEK_JOB: ActionKind.APPLY,
            IntentionKind.READ_BOARD: ActionKind.READ_BOARD,
            IntentionKind.FORAGE: ActionKind.FORAGE,
            IntentionKind.QUIT_JOB: ActionKind.QUIT,
            IntentionKind.WANDER: ActionKind.IDLE,
            IntentionKind.FOUND_BUSINESS: ActionKind.FOUND_BUSINESS,
            IntentionKind.FOUND_INSTITUTION: ActionKind.FOUND,
            IntentionKind.JOIN_INSTITUTION: ActionKind.JOIN,
            IntentionKind.ATTEND_MEETING: ActionKind.ATTEND,
            IntentionKind.PATROL: ActionKind.PATROL,
        }
        minute = self.clock.minute_of_day
        if it.kind in (IntentionKind.WORK, IntentionKind.BUY_FOOD) and it.business_id:
            biz = self.businesses[it.business_id]
            early = minute < biz.shift_start_minute
            soon = 0 < biz.shift_start_minute - minute <= 90
            if (it.kind == IntentionKind.BUY_FOOD and early) or soon:
                return Action(citizen_id=c.id, kind=ActionKind.IDLE, origin=origin)  # wait
        if it.kind in simple:
            return Action(
                citizen_id=c.id,
                kind=simple[it.kind],
                location_id=it.location_id,
                business_id=it.business_id,
                quantity=it.quantity,
                institution_id=it.institution_id,
                origin=origin,
            )
        if it.kind == IntentionKind.STEAL:
            return Action(
                citizen_id=c.id,
                kind=ActionKind.STEAL,
                location_id=it.location_id,
                target_citizen_id=it.target_citizen_id,
                business_id=it.business_id,
                resource=it.resource,
                origin=origin,
            )
        if it.kind == IntentionKind.VISIT and it.target_citizen_id:
            target = self.citizens.get(it.target_citizen_id)
            if target is not None and target.alive and self.can_talk(c, target):
                return Action(
                    citizen_id=c.id,
                    kind=ActionKind.TALK,
                    target_citizen_id=target.id,
                    origin=origin,
                )
            # They are not here: forget the stale whereabouts and reconsider.
            c.beliefs.pop(f"whereabouts:{it.target_citizen_id}", None)
            experience.tried(c, IntentionKind.VISIT, worked=False)
            c.intention = None
            return Action(citizen_id=c.id, kind=ActionKind.IDLE, origin=origin)
        if it.kind == IntentionKind.APPOINTMENT:
            # At the agreed place: talk to the other party if they are here,
            # otherwise wait for them.
            plans.did(self, c, IntentionKind.APPOINTMENT, it.term_id)
            other = self.citizens.get(it.target_citizen_id or "")
            if (
                other is not None
                and other.alive
                and other.activity != Activity.SLEEPING
                and other.talked_tick != self.clock.tick
                and self.can_talk(c, other)
            ):
                return Action(
                    citizen_id=c.id, kind=ActionKind.TALK, target_citizen_id=other.id, origin=origin
                )
            return Action(citizen_id=c.id, kind=ActionKind.IDLE, origin=origin)
        if it.kind == IntentionKind.SOCIALIZE:
            partner = self._pick_partner(c)
            if partner is not None:
                return Action(
                    citizen_id=c.id,
                    kind=ActionKind.TALK,
                    target_citizen_id=partner.id,
                    origin=origin,
                )
            experience.tried(c, IntentionKind.SOCIALIZE, worked=False)  # nobody around
            return Action(citizen_id=c.id, kind=ActionKind.IDLE, origin=origin)
        return Action(citizen_id=c.id, kind=ActionKind.IDLE, origin=origin)

    def _pick_partner(self, c: Citizen) -> Citizen | None:
        options = [
            o
            for o in self.nearby(c)
            if o.alive and o.activity != Activity.SLEEPING and self.can_talk(c, o)
        ]
        if not options:
            return None
        weights = []
        for o in options:
            rel = c.relationships.get(o.id)
            fam = rel.familiarity if rel else 0.0
            aff = rel.affinity if rel else 0.0
            novelty = 0.4 * c.personality.openness if rel is None else 0.0
            weights.append(max(0.05, 0.3 + fam + aff + novelty))
        return weighted_choice(self.rng.social, options, weights)

    # -- phase 6 ----------------------------------------------------------------
    def _validate(self, c: Citizen, a: Action) -> str | None:
        k = a.kind
        if sentence_of(self, c) is not None:
            held = jail.validate(self, c, a)
            if held is not None or k in (ActionKind.SLEEP, ActionKind.REST):
                return held
        if not c.is_adult and k in (
            ActionKind.WORK,
            ActionKind.APPLY,
            ActionKind.BUY,
            ActionKind.QUIT,
            ActionKind.FOUND_BUSINESS,
            ActionKind.STEAL,
        ):
            return "too young"
        if k == ActionKind.MOVE:
            if a.location_id is None or a.location_id not in self.locations:
                return "unknown destination"
            return None
        if k == ActionKind.SLEEP:
            if c.collapsed or c.location_id == c.home_id or c.activity == Activity.SLEEPING:
                return None
            return "can only sleep at home"
        if k == ActionKind.REST:
            return None if c.location_id == c.home_id else "can only rest at home"
        if k == ActionKind.EAT:
            return None if c.food > 0 else "has no food"
        if k == ActionKind.WORK:
            biz = self.businesses.get(a.business_id or "")
            if biz is None or c.employer_id != biz.id:
                return "not employed there"
            if c.location_id != biz.location_id:
                return "not at the workplace"
            if not (biz.shift_start_minute <= self.clock.minute_of_day < biz.shift_end_minute):
                return "outside shift hours"
            return None
        if k == ActionKind.BUY:
            biz = self.businesses.get(a.business_id or "")
            if biz is None or biz.business_kind != BusinessKind.GROCERY:
                return "no such shop"
            if not biz.is_open:
                return "the shop has closed down"
            if c.location_id != biz.location_id:
                return "not at the shop"
            if a.quantity <= 0:
                return "must buy a positive quantity"
            return None
        if k == ActionKind.APPLY:
            biz = self.businesses.get(a.business_id or "")
            if biz is None:
                return "no such business"
            if not biz.is_open:
                return "the business has closed down"
            if c.employer_id is not None:
                return "already employed"
            if c.location_id != biz.location_id:
                return "not at the business"
            return None
        if k == ActionKind.QUIT:
            return None if c.employer_id is not None else "not employed"
        if k == ActionKind.TALK:
            other = self.citizens.get(a.target_citizen_id or "")
            if other is None or other.id == c.id or not other.alive:
                return "no such person"
            if other.activity == Activity.SLEEPING:
                return "they are asleep"
            if not self.can_talk(c, other):
                return "too far away"
            return None
        if k == ActionKind.FORAGE:
            wilds = self.first_location(LocationKind.WILDS)
            return None if c.location_id == wilds.id else "not in the wilds"
        if k == ActionKind.READ_BOARD:
            square = self.first_location(LocationKind.SQUARE)
            return None if c.location_id == square.id else "not at the square"
        if k == ActionKind.FOUND_BUSINESS:
            return enterprise.validate_founding(self, c, a.location_id)
        if k == ActionKind.IDLE:
            return None
        if k in civics.ACTIONS:
            return civics.validate(self, c, a)
        if k == ActionKind.STEAL:
            return stealing.validate(self, c, a)
        if k == ActionKind.PATROL:
            return guards.validate_patrol(self, c)
        return "unknown action"

    def _reject(self, c: Citizen, a: Action, reason: str) -> None:
        self.emit(
            EventType.ACTION_REJECTED,
            f"{c.name} could not {a.kind.value.replace('_', ' ')}: {reason}.",
            [c.id],
            c.location_id,
            data={"action": a.kind.value, "reason": reason, "origin": a.origin},
            importance=0.15,
        )
        self._history(c, a.kind.value, "rejected", reason)
        if (
            a.kind == ActionKind.FOUND_BUSINESS
            and c.venture is not None
            and c.venture.site_id == c.location_id
            and c.location_id in self.business_at
        ):
            c.venture = None
        c.intention = None
        c.travel = None
        if c.activity not in (Activity.SLEEPING,):
            c.activity = Activity.IDLE

    # -- phase 7 ----------------------------------------------------------------
    def _apply(self, actions: list[Action]) -> None:
        by_kind: dict[ActionKind, list[Action]] = {}
        for a in actions:
            by_kind.setdefault(a.kind, []).append(a)

        for a in by_kind.get(ActionKind.MOVE, []):
            self._move(self.citizens[a.citizen_id], a.location_id or "")
        for kind in (ActionKind.SLEEP, ActionKind.REST, ActionKind.IDLE):
            for a in by_kind.get(kind, []):
                self._simple(self.citizens[a.citizen_id], kind)
        for a in by_kind.get(ActionKind.EAT, []):
            self._eat(self.citizens[a.citizen_id])
        for a in by_kind.get(ActionKind.QUIT, []):
            c = self.citizens[a.citizen_id]
            if c.employer_id is not None:
                market.separate(
                    self, c, self.businesses[c.employer_id], EventType.QUIT_JOB, "chose_to"
                )
            c.intention = None
            c.activity = Activity.IDLE
            self._history(c, "quit", "ok")
        # Founding claims a site: contested, so in this tick's priority order.
        for a in by_kind.get(ActionKind.FOUND_BUSINESS, []):
            c = self.citizens[a.citizen_id]
            biz = enterprise.found(self, c, a.location_id or "")
            if biz is None and c.location_id in self.business_at:
                # A higher-priority claim won this site in the same tick.
                c.venture = None
            elif biz is not None:
                plans.did(self, c, IntentionKind.FOUND_BUSINESS, a.location_id)
            c.intention = None
            self._history(c, "found", "ok" if biz else "site taken", biz.name if biz else None)
        for a in by_kind.get(ActionKind.READ_BOARD, []):
            c = self.citizens[a.citizen_id]
            changed = read_notice_board(self, c)
            c.last_board_tick = self.clock.tick
            plans.did(self, c, IntentionKind.READ_BOARD)
            experience.tried(c, IntentionKind.READ_BOARD, worked=changed > 0)
            c.activity = Activity.READING_BOARD
            c.intention = None
            self._history(c, "read_board", "ok", f"{changed} new facts")
        if self.cfg.institutions.enabled:
            civics.apply_actions(self, by_kind)
            for a in by_kind.get(ActionKind.ATTEND, []):
                c = self.citizens[a.citizen_id]
                plans.did(self, c, IntentionKind.ATTEND_MEETING, a.institution_id)
        # Contested resources, in this tick's priority order.
        for a in by_kind.get(ActionKind.WORK, []):
            c = self.citizens[a.citizen_id]
            biz = self.businesses[a.business_id or ""]
            market.work_tick(self, c, biz)
            plans.did(self, c, IntentionKind.WORK, biz.id)
        for a in by_kind.get(ActionKind.FORAGE, []):
            self._forage(self.citizens[a.citizen_id])
        for a in by_kind.get(ActionKind.BUY, []):
            c = self.citizens[a.citizen_id]
            outcome = market.purchase(self, c, self.businesses[a.business_id or ""], a.quantity)
            self._history(c, "buy", outcome, f"wanted {a.quantity}")
            if outcome == "ok":  # an empty shop does not tick it off
                plans.did(self, c, IntentionKind.BUY_FOOD, a.business_id)
            if outcome != "cannot_afford":  # that is no fault of the shop
                experience.tried(c, IntentionKind.BUY_FOOD, worked=outcome == "ok")
            c.intention = None
            if c.activity != Activity.SHOPPING:
                c.activity = Activity.IDLE
        for a in by_kind.get(ActionKind.PATROL, []):
            guards.patrol(self, self.citizens[a.citizen_id])
        for a in by_kind.get(ActionKind.STEAL, []):
            c = self.citizens[a.citizen_id]
            theft = stealing.steal(self, c, a)
            c.intention = None
            c.activity = Activity.IDLE
            self._history(c, "steal", "ok" if theft else "too late")
        applicants: dict[str, list[Citizen]] = {}
        for a in by_kind.get(ActionKind.APPLY, []):
            applicants.setdefault(a.business_id or "", []).append(self.citizens[a.citizen_id])
        for biz_id, people in applicants.items():
            market.process_applications(self, self.businesses[biz_id], people)
            for c in people:
                c.intention = None
                c.activity = Activity.SEEKING_WORK
                self._history(c, "apply", "hired" if c.employer_id == biz_id else "rejected")
                plans.did(self, c, IntentionKind.SEEK_JOB, biz_id)
                experience.tried(c, IntentionKind.SEEK_JOB, worked=c.employer_id == biz_id)
        for a in by_kind.get(ActionKind.TALK, []):
            self._talk(self.citizens[a.citizen_id], self.citizens[a.target_citizen_id or ""])
        self._workplace_chats(by_kind.get(ActionKind.WORK, []))
        if self.cfg.demographics.enabled:
            self._home_chats()
        convos, self._conversations = self._conversations, []
        conversation.run_all(self, convos)
        if self.cfg.demographics.enabled:
            after_conversations(self, convos)
            feed_children(self)
        # Promises and deals: handovers, attendance and deadlines.
        agreements.tick(self)
        civics.after_actions(self)
        if self.cfg.crime.enabled:
            witnesses.discover(self)

    def _simple(self, c: Citizen, kind: ActionKind) -> None:
        if kind == ActionKind.SLEEP:
            if c.activity != Activity.SLEEPING:
                c.activity = Activity.SLEEPING
                self.emit(
                    EventType.FELL_ASLEEP,
                    f"{c.name} fell asleep.",
                    [c.id],
                    c.location_id,
                    importance=0.05,
                )
                self._history(c, "sleep", "ok")
                if not c.collapsed:
                    reflection.quiet_moment(self, c)
        elif kind == ActionKind.REST:
            c.activity = Activity.RESTING
            reflection.quiet_moment(self, c)
        else:
            c.activity = Activity.IDLE

    def _eat(self, c: Citizen) -> None:
        self.ledger.consume(c.id, FOOD, 1, "meal")
        c.needs.hunger = max(0.0, c.needs.hunger - self.cfg.needs.meal_hunger_relief)
        c.last_meal_tick = self.clock.tick
        c.activity = Activity.EATING
        c.intention = None
        self.emit(
            EventType.FOOD_EATEN,
            f"{c.name} ate a meal.",
            [c.id],
            c.location_id,
            data={"food_left": c.food},
            importance=0.05,
        )
        self._history(c, "eat", "ok")

    def _forage(self, c: Citizen) -> None:
        deposit = self.deposit("wild_food")
        rate = self.cfg.scale(self.cfg.economy.forage_food_per_tick)
        gathered = min(rate, deposit.amount)
        c.activity = Activity.FORAGING
        experience.tried(c, IntentionKind.FORAGE, gathered > 0, max(0.0, gathered))
        if gathered <= 0.0:
            believe(
                c,
                f"wild_food:{deposit.location_id}",
                0,
                KnowledgeSource.OBSERVATION,
                self.clock.tick,
            )
            c.intention = None
            self._history(c, "forage", "nothing left")
            return
        deposit.amount -= gathered
        plans.did(self, c, IntentionKind.FORAGE)
        c.forage_progress += gathered
        units = int(c.forage_progress)
        if units > 0:
            c.forage_progress -= units
            self.ledger.produce(c.id, FOOD, units, "foraging")
            self.emit(
                EventType.FORAGED,
                f"{c.name} foraged {units} unit{'s' if units != 1 else ''} of wild food.",
                [c.id],
                deposit.location_id,
                data={"quantity": units, "deposit_left": round(deposit.amount, 2)},
                importance=0.3,
            )
            self._history(c, "forage", "ok", f"+{units} food")

    def _talk(self, a: Citizen, b: Citizen) -> None:
        tick = self.clock.tick
        if a.talked_tick == tick or b.talked_tick == tick:
            return  # one of them is already in a conversation this tick
        if not self.can_talk(a, b) or b.activity == Activity.SLEEPING:
            return
        if self.rng.social.random() >= acceptance_probability(b, a):
            rel = a.relationship(b.id)
            rel.affinity = max(-1.0, rel.affinity - 0.02)
            a.talked_tick = tick
            self._history(a, "talk", "declined", b.name)
            experience.company(a, [b.id], tone=None)
            return
        self._open_conversation(a, b, at_work=False)
        self._history(a, "talk", "ok", b.name)
        self._history(b, "talk", "ok", a.name)
        for person in (a, b):
            if person.intention is not None:  # company they went looking for
                plans.did(self, person, person.intention.kind, person.location_id)
        if a.intention is not None and a.intention.kind == IntentionKind.VISIT:
            a.intention = None

    def _workplace_chats(self, work_actions: list[Action]) -> None:
        tick = self.clock.tick
        at: dict[str, list[Citizen]] = {}
        for act in work_actions:
            c = self.citizens[act.citizen_id]
            at.setdefault(c.location_id or "", []).append(c)
        for people in at.values():
            if len(people) < 2:
                continue
            for c in people:
                if c.talked_tick == tick:
                    continue
                if self.rng.social.random() >= 0.04 * (0.5 + c.personality.extraversion):
                    continue
                others = [
                    o
                    for o in people
                    if o.id != c.id and o.talked_tick != tick and o.language == c.language
                ]
                if not others:
                    continue
                other = others[self.rng.social.randrange(len(others))]
                if self.rng.social.random() < acceptance_probability(other, c):
                    self._open_conversation(c, other, at_work=True)

    def _open_conversation(self, a: Citizen, b: Citizen, at_work: bool) -> None:
        tick = self.clock.tick
        a.talked_tick = tick
        b.talked_tick = tick
        self._conversations.append(
            conversation.Conversation(
                id=f"conv-{tick}-{len(self._conversations)}",
                location_id=a.location_id,
                participants=[a.id, b.id],
                at_work=at_work,
            )
        )

    def _home_chats(self) -> None:
        """Housemates who are at home and awake sometimes talk."""
        tick = self.clock.tick
        chance = self.cfg.demographics.home_chat_chance
        at_home: dict[str, list[Citizen]] = {}
        for c in self.alive:
            if (
                c.location_id is not None
                and c.location_id == c.home_id
                and c.activity in (Activity.IDLE, Activity.RESTING, Activity.EATING)
                and c.life_stage != LifeStage.INFANT
            ):
                at_home.setdefault(c.location_id, []).append(c)
        for people in at_home.values():
            if len(people) < 2:
                continue
            for c in people:
                if c.talked_tick == tick:
                    continue
                if self.rng.social.random() >= chance * (0.5 + c.personality.extraversion):
                    continue
                others = [
                    o
                    for o in people
                    if o.id != c.id and o.talked_tick != tick and o.language == c.language
                ]
                if not others:
                    continue
                other = others[self.rng.social.randrange(len(others))]
                if self.rng.social.random() < acceptance_probability(other, c):
                    self._open_conversation(c, other, at_work=False)

    def _move(self, c: Citizen, location_id: str) -> None:
        loc = self.locations[location_id]
        if c.travel is None or c.travel.destination_id != location_id:
            dest = self._destination_tile(loc)
            path = self.pathfinder.path(c.position, dest)
            if path is None:
                self.emit(
                    EventType.TRAVEL_FAILED,
                    f"{c.name} could not find a way to {loc.name}.",
                    [c.id],
                    c.location_id,
                    data={"destination": location_id},
                    importance=0.4,
                )
                self._history(c, "move", "unreachable", loc.name)
                c.intention = None
                c.travel = None
                c.activity = Activity.IDLE
                return
            c.travel = TravelState(destination_id=location_id, path=list(path))
            c.location_id = None
            self._history(c, "move", "started", loc.name)
        travel = c.travel
        points = self.movement_points() + travel.carry
        grid = self.state.town.grid
        while travel.path:
            nx, ny = travel.path[0]
            cost = grid.cost(nx, ny) or 1
            if cost > points:
                break
            points -= cost
            c.position = travel.path.pop(0)
        travel.carry = min(points, 3)
        c.activity = Activity.TRAVELING
        if not travel.path:
            c.location_id = location_id
            c.travel = None
            c.activity = Activity.IDLE

    def _destination_tile(self, loc: Location) -> Tile:
        if loc.is_building or loc.kind in (LocationKind.LOT, LocationKind.VACANT):
            return loc.entrance
        grid = self.state.town.grid
        rng = self.rng.decisions
        for _ in range(8):
            x = loc.x + rng.randrange(loc.width)
            y = loc.y + rng.randrange(loc.height)
            if grid.passable(x, y):
                return (x, y)
        return loc.entrance

    def _history(self, c: Citizen, action: str, outcome: str, detail: str | None = None) -> None:
        c.action_history.append(
            ActionRecord(tick=self.clock.tick, action=action, outcome=outcome, detail=detail)
        )
        keep = self.cfg.memory.actions_kept
        if len(c.action_history) > keep:
            del c.action_history[: len(c.action_history) - keep]

    # -- snapshots ---------------------------------------------------------------
    def sync_state(self) -> WorldState:
        """Copy engine-side bookkeeping into the state object and return it."""
        s = self.state
        s.ledger = self.ledger.totals
        s.recent_transactions = list(self.ledger.recent)[-200:]
        s.events = EventLogState(
            next_seq=self.log.next_seq,
            digest=self.log.digest,
            counts=dict(self.log.counts),
            recent=list(self.log.recent)[-300:],
        )
        s.rng = self.rng.to_state()
        return s

    def snapshot_json(self) -> str:
        return self.sync_state().model_dump_json()

    @classmethod
    def from_snapshot_json(cls, text: str, provider: CognitionProvider | None = None) -> Simulation:
        state = WorldState.model_validate_json(text)
        return cls(state, provider or _provider_for_saved_run(state))

    @property
    def digest(self) -> str:
        return f"{self.log.digest}:{self.ledger.totals.digest}"


__all__ = ["Simulation", "TickResult"]
