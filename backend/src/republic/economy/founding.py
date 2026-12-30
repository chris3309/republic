"""Founding a business: the daily venture decision, sites, capital and
construction. See economy/enterprise.py for the overview."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, GoalKind, VentureDecision, VenturePlan
from republic.agents.goal_choices import daily_goal_factor
from republic.agents.knowledge import expected_daily_food_cost, known_groceries
from republic.demographics.care import dependants
from republic.economy import market
from republic.economy.business import (
    SHIFT,
    Business,
    BusinessKind,
)
from republic.economy.ledger import FOOD, RAW
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import belief_int, believe, remember
from republic.minds.assignment import uses_model
from republic.minds.desk import decide_later
from republic.minds.models import DecidedBy
from republic.rumours import tracking
from republic.world.grid import Location, LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

OBS = KnowledgeSource.OBSERVATION

# What each kind of business sells, and how
# citizen-founded ones are named.
PRODUCT = {BusinessKind.GROCERY: FOOD, BusinessKind.FARM: FOOD, BusinessKind.WORKSHOP: RAW}
NAME_SUFFIX = {
    BusinessKind.GROCERY: "Grocer",
    BusinessKind.FARM: "Market Garden",
    BusinessKind.WORKSHOP: "Joinery",
}
KINDS: tuple[BusinessKind, ...] = (BusinessKind.GROCERY, BusinessKind.FARM, BusinessKind.WORKSHOP)
SITE_KINDS = (LocationKind.LOT, LocationKind.VACANT)
NO_VENTURE = "no"  # what a model mind can answer besides a kind and a site


def _sigmoid(x: float) -> float:
    if x < -60:
        return 0.0
    return 1.0 / (1.0 + math.exp(-x))


# -- lookups -----------------------------------------------------------------


def capital_for(sim: Simulation, kind: BusinessKind) -> int:
    cfg = sim.cfg.businesses
    return {
        BusinessKind.GROCERY: cfg.capital_grocery,
        BusinessKind.FARM: cfg.capital_farm,
        BusinessKind.WORKSHOP: cfg.capital_workshop,
    }[kind]


def owned_by(sim: Simulation, c: Citizen) -> list[Business]:
    return [b for b in sim.open_businesses if b.owner_id == c.id]


def free_sites(sim: Simulation) -> list[Location]:
    """Empty lots and vacant premises, in town order."""
    return [
        loc
        for loc in sim.state.town.locations
        if loc.kind in SITE_KINDS and loc.business_id is None
    ]


def construction_quote(sim: Simulation, site: Location) -> tuple[Business | None, int]:
    """Who would supply building materials for this site, and the total cost.

    Vacant premises need no building. For an empty lot the founder buys the
    raw materials from the cheapest workshop that has enough in stock; with
    none, the lot cannot be built on today.
    """
    qty = sim.cfg.businesses.construction_raw_materials
    if site.kind == LocationKind.VACANT or qty <= 0:
        return None, 0
    for seller in sorted(
        (b for b in sim.open_businesses if b.business_kind == BusinessKind.WORKSHOP),
        key=lambda b: b.price,
    ):
        if seller.inventory.get(RAW, 0) >= qty:
            return seller, qty * seller.price
    return None, -1  # no supplier: cannot build


def daily_food_cost(sim: Simulation, c: Citizen) -> int:

    return expected_daily_food_cost(sim, c)


def funds_needed(sim: Simulation, c: Citizen, kind: BusinessKind, site: Location) -> int | None:
    """Capital + building cost + the founder's own reserve, or None if the
    site cannot be built on now."""
    _, build = construction_quote(sim, site)
    if build < 0:
        return None
    reserve = math.ceil(sim.cfg.businesses.founder_reserve_days * daily_food_cost(sim, c))
    return capital_for(sim, kind) + build + reserve


# -- opportunity, from the citizen's own beliefs -------------------------------


def opportunity(sim: Simulation, c: Citizen, kind: BusinessKind) -> float:
    """How promising this kind of business looks to this citizen (0..1).

    Read from what the citizen believes, never from the true world: shops
    they found empty or closed, how many shops they know of, how much wild
    food they think is left, and (for workers) whether their farm is short of
    raw materials.
    """
    shops = [b for b in known_groceries(sim, c) if f"price:food:{b.id}" in c.beliefs]
    short = 0
    for b in shops:
        stock = c.beliefs.get(f"stock:food:{b.id}")
        open_ = c.beliefs.get(f"open:{b.id}")
        if (stock is not None and stock.value in (0, False)) or (
            open_ is not None and open_.value is False
        ):
            short += 1
    scarcity = short / len(shops) if shops else 1.0
    # Rival producers are landmarks everyone can see; rival shops count only
    # if the citizen knows of them.
    rivals = sum(1 for b in sim.open_businesses if b.business_kind == kind)
    if kind == BusinessKind.GROCERY:
        return min(1.0, 0.6 * scarcity + 0.4 / max(1, len(shops)))
    if kind == BusinessKind.FARM:
        wild = belief_int(c, f"wild_food:{sim.first_location_id('wilds')}", 5)
        base = 0.1 + 0.5 * scarcity + (0.3 if wild <= 1 else 0.0)
        return min(1.0, base / max(1, rivals))
    employer = sim.businesses.get(c.employer_id) if c.employer_id else None
    starved_of_raw = (
        employer is not None
        and employer.business_kind == BusinessKind.FARM
        and belief_int(c, f"raw_shortage:{employer.id}") == 1
    )
    return (0.15 + (0.35 if starved_of_raw else 0.0)) / max(1, rivals)


def _skill(c: Citizen, kind: BusinessKind) -> float:
    return c.skills.get(market.SKILL_FOR[kind], 0.3)


# -- the daily venture decision ------------------------------------------------


def daily_ventures(sim: Simulation) -> None:
    """Each adult who could afford a business decides whether to start one."""
    cfg = sim.cfg.businesses
    if not cfg.enabled:
        return
    day = sim.clock.day
    sites = free_sites(sim)
    limit_reached = cfg.max_owned_businesses > 0 and (
        sum(1 for b in sim.open_businesses if b.is_owned) >= cfg.max_owned_businesses
    )
    for c in sim.alive:
        if c.venture is not None and c.venture.day != day:
            c.venture = None  # yesterday's plan lapsed
        if not c.is_adult or c.venture is not None or limit_reached or not sites:
            continue
        if owned_by(sim, c):
            continue
        _decide_venture(sim, c, sites)


def _pick_site(sim: Simulation, c: Citizen, sites: list[Location]) -> Location | None:
    """The nearest site from where the citizen is; vacant premises (no
    building needed) count as a little nearer."""
    best: Location | None = None
    best_cost = math.inf
    for site in sites:
        t = sim.travel_ticks(c, site.id)
        if t is None:
            continue
        cost = t - (4.0 if site.kind == LocationKind.VACANT else 0.0)
        if cost < best_cost:
            best, best_cost = site, cost
    return best


def _decide_venture(sim: Simulation, c: Citizen, sites: list[Location]) -> None:
    site = _pick_site(sim, c, sites)
    if site is None:
        return
    options = affordable(sim, c, site)
    if not options:
        return  # cannot afford any business here: no decision to make
    # The most appealing kind (ties: the order of KINDS).
    _, kind, need = max(options, key=lambda o: o[0])
    factors = venture_factors(sim, c, kind, need)
    prob = _sigmoid(sum(factors.values()) / sim.cfg.businesses.venture_temperature)
    wants = sim.rng.business.random() < prob
    tracking.weighed(sim, c, "venture", factors, lambda: venture_factors(sim, c, kind, need))
    c.venture_decision = VentureDecision(
        day=sim.clock.day,
        wants_venture=wants,
        probability=round(prob, 4),
        business_kind=kind.value,
        site_id=site.id,
        funds_needed=need,
        factors={k: round(v, 4) for k, v in factors.items()},
    )
    if uses_model(sim, c):  # minds/business.py carries on from here
        decide_later(sim, c, "venture", f"{kind.value}:{site.id}" if wants else NO_VENTURE)
    elif wants:
        plan_venture(sim, c, kind, site)


def affordable(
    sim: Simulation, c: Citizen, site: Location
) -> list[tuple[float, BusinessKind, int]]:
    """(appeal, kind, funds needed) of each business they could pay for here."""
    options = []
    for kind in KINDS:
        need = funds_needed(sim, c, kind, site)
        if need is None or c.balance < need:
            continue
        options.append((_skill(c, kind) + opportunity(sim, c, kind), kind, need))
    return options


def nearest_sites(sim: Simulation, c: Citizen, most: int) -> list[Location]:
    """Free sites, the ones they would rather have first."""
    left = free_sites(sim)
    found: list[Location] = []
    while left and len(found) < most:
        site = _pick_site(sim, c, left)
        if site is None:
            break
        found.append(site)
        left.remove(site)
    return found


def venture_factors(sim: Simulation, c: Citizen, kind: BusinessKind, need: int) -> dict[str, float]:
    cfg = sim.cfg.businesses
    p = c.personality
    h = c.needs.hunger / 100
    unemployed = c.employer_id is None
    return {
        "baseline": cfg.venture_baseline,
        "ambition": 1.1 * p.ambition,
        "risk": 0.7 * (p.risk_tolerance - 0.5),
        "status": 0.3 * p.status_desire,
        "greed": 0.25 * p.greed,
        "savings": 0.3 * min(1.0, c.balance / need - 1.0),
        "unemployed": (0.4 if c.days_unemployed >= 1 else 0.0)
        + (0.2 if c.days_unemployed >= 4 else 0.0)
        if unemployed
        else 0.0,
        "secure_job": -0.3 if not unemployed and c.unpaid_wage_ticks == 0 else 0.0,
        "opportunity": 0.8 * opportunity(sim, c, kind),
        "skill": 0.4 * (_skill(c, kind) - 0.5),
        "past_failures": -0.5 * c.ventures_failed,
        "children": -0.12 * len(dependants(sim, c)),
        "hunger": -1.0 * max(0.0, h - 0.5),
        "health": -0.6 * (1 - c.needs.health / 100),
        **daily_goal_factor(c.goals, GoalKind.START_BUSINESS, 0.35, sim.cfg.goals.influence),
    }


def made_up_mind(sim: Simulation, c: Citizen, choice: str, by: DecidedBy) -> bool:
    """A model mind starts a business of this kind here, or none today. Returns
    False if it no longer can."""
    decision = c.venture_decision
    if decision is None or c.venture is not None:
        return False
    update: dict[str, object] = {"wants_venture": choice != NO_VENTURE, "decided_by": by}
    if choice == NO_VENTURE:
        c.venture_decision = decision.model_copy(update=update)
        return True
    kind_name, _, site_id = choice.partition(":")
    kind, site = BusinessKind(kind_name), sim.locations[site_id]
    need = funds_needed(sim, c, kind, site)
    taken = site.kind not in SITE_KINDS or site.business_id is not None
    if taken or need is None or c.balance < need or owned_by(sim, c):
        return False
    factors = venture_factors(sim, c, kind, need)
    update |= {
        "business_kind": kind.value,
        "site_id": site.id,
        "funds_needed": need,
        "factors": {k: round(v, 4) for k, v in factors.items()},
    }
    c.venture_decision = decision.model_copy(update=update)
    plan_venture(sim, c, kind, site)
    return True


def plan_venture(sim: Simulation, c: Citizen, kind: BusinessKind, site: Location) -> None:
    prob = c.venture_decision.probability if c.venture_decision is not None else 0.0
    c.venture = VenturePlan(day=sim.clock.day, business_kind=kind.value, site_id=site.id)
    sim.emit(
        EventType.VENTURE_PLANNED,
        f"{c.name} decided to open a {NAME_SUFFIX[kind].lower()} at {site.name}.",
        [c.id],
        c.location_id,
        data={"kind": kind.value, "site": site.id, "probability": prob},
        importance=0.45,
    )


# -- founding ------------------------------------------------------------------


def validate_founding(sim: Simulation, c: Citizen, site_id: str | None) -> str | None:
    """Why this citizen cannot found a business here right now, or None."""
    if not sim.cfg.businesses.enabled:
        return "founding businesses is switched off"
    plan = c.venture
    if plan is None or plan.site_id != site_id:
        return "has no plan for this site"
    site = sim.locations.get(site_id or "")
    if site is None or site.kind not in SITE_KINDS or site.business_id is not None:
        return "the site is taken"
    if c.location_id != site.id:
        return "not at the site"
    if owned_by(sim, c):
        return "already owns a business"
    kind = BusinessKind(plan.business_kind)
    supplier, build = construction_quote(sim, site)
    if build < 0:
        return "no building materials for sale"
    if c.balance < capital_for(sim, kind) + build:
        return "cannot afford it"
    del supplier
    return None


def _unique_name(sim: Simulation, base: str) -> str:
    taken = {b.name for b in sim.state.businesses}  # membership tests only
    if base not in taken:
        return base
    n = 2
    while f"{base} ({n})" in taken:
        n += 1
    return f"{base} ({n})"


def _believed_wage(c: Citizen, default: int) -> int:
    wages = [
        int(b.value)
        for key, b in c.beliefs.items()
        if key.startswith("wage:") and isinstance(b.value, int | float) and b.value > 0
    ]
    return round(sum(wages) / len(wages)) if wages else default


def found(sim: Simulation, c: Citizen, site_id: str) -> Business | None:
    """Apply a validated founding (re-checked: an earlier claim this tick may
    have taken the site)."""
    if validate_founding(sim, c, site_id) is not None or c.venture is None:
        return None
    cfg = sim.cfg.businesses
    eco = sim.cfg.economy
    tick = sim.clock.tick
    site = sim.locations[site_id]
    kind = BusinessKind(c.venture.business_kind)
    supplier, build = construction_quote(sim, site)
    capital = capital_for(sim, kind)
    built_new = site.kind == LocationKind.LOT
    address = site.address or site.name

    if c.employer_id is not None:
        old = sim.businesses[c.employer_id]
        market.separate(sim, c, old, EventType.QUIT_JOB, "founded_business")

    sim.state.next_business_no += 1
    biz_id = f"biz-{kind.value}-{sim.state.next_business_no:03d}"
    p = c.personality
    shift = SHIFT[kind]
    wholesale_food = market.reference_price(sim, BusinessKind.FARM)
    if kind == BusinessKind.GROCERY:
        markup = eco.retail_markup * (0.75 + cfg.owner_markup_greed * p.greed)
        price = max(math.ceil(wholesale_food * 1.1), round(wholesale_food * (1 + markup)))
    else:
        price = market.reference_price(sim, kind)
    wage = max(1, round(_believed_wage(c, eco.initial_wage_per_tick) * (1.15 - 0.3 * p.greed)))
    biz = Business(
        id=biz_id,
        name=_unique_name(sim, f"{c.last_name}'s {NAME_SUFFIX[kind]}"),
        kind="business",
        business_kind=kind,
        location_id=site.id,
        product=PRODUCT[kind],
        price=1,
        wage_per_tick=wage,
        max_employees=cfg.max_employees,
        shift_start_minute=shift[0],
        shift_end_minute=shift[1],
        objectives=["make a living for its owner", "sell its product"],
        rules={"price": "set by the owner", "wage": "follows cash runway"},
        leader_id=c.id,
        owner_id=c.id,
        founder_id=c.id,
        founded_tick=tick,
    )
    biz.price = market.clamp_price(sim, biz, price)
    biz.wage_per_tick = max(wage, market.wage_floor(sim, biz))
    sim.register_business(biz)
    sim.ledger.transfer(c.id, biz.id, capital, "founding_capital")
    biz.capital_invested = capital
    if built_new and supplier is not None and build > 0:
        qty = cfg.construction_raw_materials
        cost = sim.ledger.trade(c.id, supplier.id, RAW, qty, supplier.price, "construction")
        sim.ledger.consume(c.id, RAW, qty, "construction")
        supplier.today.revenue += cost
        supplier.today.units_sold += qty
        sim.build_premises(site)
    site.kind = LocationKind(kind.value)
    site.name = biz.name
    site.is_building = True
    site.business_id = biz.id
    sim.map_changed()

    # The owner is the first to work there.
    biz.member_ids.append(c.id)
    c.employer_id = biz.id
    c.worked_this_shift = True
    c.missed_shifts = 0
    c.unpaid_wage_ticks = 0
    c.days_unemployed = 0
    c.venture = None
    believe(c, f"wage:{biz.id}", biz.wage_per_tick, OBS, tick)
    believe(c, f"opening:{biz.id}", 0, OBS, tick)
    if kind == BusinessKind.GROCERY:
        believe(c, f"price:food:{biz.id}", biz.price, OBS, tick)
        believe(c, f"stock:food:{biz.id}", 0, OBS, tick)
    sim.state.enterprise.founded += 1
    c.ventures_founded += 1
    ev = sim.emit(
        EventType.BUSINESS_FOUNDED,
        f"{c.name} founded {biz.name} with {capital} credits"
        + (f", building on the empty lot at {address}." if built_new else f", at {address}."),
        [c.id],
        site.id,
        data={
            "business_id": biz.id,
            "kind": kind.value,
            "capital": capital,
            "construction_cost": build if built_new else 0,
            "price": biz.price,
            "wage": biz.wage_per_tick,
            "new_building": built_new,
        },
        importance=0.9,
    )
    biz.record(tick, f"Founded by {c.name}")
    remember(
        c,
        tick,
        MemoryKind.LIFE_EVENT,
        f"I founded {biz.name}.",
        1.0,
        0.8,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["work", "business", biz.id],
        capacity=sim.cfg.memory.capacity,
    )
    c.needs.purpose = min(100.0, c.needs.purpose + 20.0)
    return biz
