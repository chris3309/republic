"""The housing market: founding ownership, landlords' rules, the daily housing
decision, and renting and buying.

Citizens act on what they *believe* is on the market (notices on the board,
hearsay); when they go to take a house that is no longer available, or whose
rent or price has changed, they learn the truth and move on to their next
option. Formulas are documented in SIMULATION_RULES.md §10 and
DECISION_ENGINE.md §3 (housing decisions).
"""

from __future__ import annotations

import math
from functools import partial
from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, GoalKind
from republic.agents.goal_choices import daily_goal_factor
from republic.agents.knowledge import expected_daily_food_cost, money_need
from republic.demographics.care import home_crowding
from republic.events.models import EventType
from republic.housing.models import HousingPlan, Property, Tenure, TitleRecord
from republic.housing.registry import (
    adult_residents,
    capped,
    is_vacant,
    moving_unit,
    owned_by,
    owner_lives_in,
    refresh_house,
    relocate,
    settle_moves,
    tenure,
    transfer_title,
)
from republic.housing.rent import pay_together
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import believe, remember
from republic.minds.assignment import uses_model
from republic.minds.desk import decide_later
from republic.minds.models import DecidedBy
from republic.rumours import tracking
from republic.simulation.rng import weighted_choice
from republic.simulation.state import Notice
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

DECISION_TEMPERATURE = 0.3
MAX_ATTEMPTS = 3
# What a model mind can choose besides a particular place (minds/home.py).
STAY = "stay"
LOOK = "look"  # move, but they know of no place to take


# -- founding ------------------------------------------------------------------


def setup_housing(sim: Simulation) -> None:
    """At genesis: every house gets an owner. Occupied houses are owned by
    their wealthiest adult resident (with chance `owner_occupier_share`) or by
    a landlord among the other founders, drawn by wealth; empty houses go to
    founders drawn by wealth. Rented houses start on a founding lease with
    rent days spread over the first period."""
    hc = sim.cfg.housing
    rng = sim.rng.housing
    founders = list(sim.state.citizens)
    period = hc.rent_period_days
    tpd = sim.clock.ticks_per_day
    for i, house in enumerate(sim.state.town.by_kind(LocationKind.HOUSE)):
        house.capacity = sim.cfg.world.house_capacity
        living = [c for c in founders if c.home_id == house.id]
        if living and rng.random() < hc.owner_occupier_share:
            owner = max(living, key=lambda c: (c.balance, c.id))
        else:
            pool = [c for c in founders if c.home_id != house.id] or founders
            owner = weighted_choice(rng, pool, [max(1, c.balance) for c in pool])
        prop = Property(
            house_id=house.id,
            owner_id=owner.id,
            rent_per_day=hc.initial_rent_per_day,
            value=hc.initial_house_price,
            history=[TitleRecord(tick=0, from_id=None, to_id=owner.id, price=0, reason="founding")],
        )
        sim.state.housing.properties.append(prop)
        sim.properties[house.id] = prop
        refresh_house(sim, house.id, "founding")
        if prop.lease is not None:
            prop.lease.next_due_tick = (i % period + 1) * tpd
    sim.state.housing.initialised = True
    for c in founders:
        for prop in owned_by(sim, c.id):
            believe(c, f"rent:{prop.house_id}", 0, KnowledgeSource.INNATE, 0)


# -- landlords -----------------------------------------------------------------


def landlord_rules(sim: Simulation) -> None:
    """Day start: asking rents and prices move, empty or estate houses are
    put up for sale, and owners short of money sell a house."""
    hc = sim.cfg.housing
    tick = sim.clock.tick
    tpd = sim.clock.ticks_per_day
    stats = sim.state.housing.stats
    props = sim.state.housing.properties
    vacant_to_let = [p for p in props if is_vacant(sim, p) and not owner_lives_in(sim, p)]
    for prop in props:
        owner = sim.citizens.get(prop.owner_id)
        estate = owner is None or not owner.alive
        empty = is_vacant(sim, prop)
        if prop.for_sale and prop.listed_tick is not None and prop.listed_tick < tick:
            prop.asking_price = max(
                hc.min_house_price, math.floor(prop.asking_price * (1 - hc.price_adjust_rate))
            )
        if empty:
            days_empty = (tick - (prop.vacant_since_tick or tick)) // tpd
            old = prop.rent_per_day
            if stats.unmet_seekers > len(vacant_to_let):
                prop.rent_per_day = old + max(1, round(old * hc.rent_adjust_rate))
            elif days_empty >= 2:
                prop.rent_per_day = max(
                    hc.min_rent_per_day, old - max(1, round(old * hc.rent_adjust_rate))
                )
            prop.rent_per_day = max(hc.min_rent_per_day, capped(sim, prop.rent_per_day))
            if prop.rent_per_day != old:
                sim.emit(
                    EventType.RENT_CHANGED,
                    f"The asking rent for {sim.locations[prop.house_id].name} is now "
                    f"{prop.rent_per_day} a day.",
                    [prop.owner_id],
                    prop.house_id,
                    data={"from": old, "to": prop.rent_per_day},
                    importance=0.15,
                )
            if not prop.for_sale and not estate and owner is not None:
                long_empty = days_empty >= hc.vacant_days_before_sale
                if long_empty and (
                    money_need(sim, owner) > 0.3 or days_empty >= 2 * hc.vacant_days_before_sale
                ):
                    list_for_sale(sim, prop, "empty too long")
        else:
            prop.rent_per_day = max(hc.min_rent_per_day, capped(sim, prop.rent_per_day))
        if estate and not prop.for_sale:
            list_for_sale(sim, prop, "estate")
    # Owners short of money sell: first a house they do not live in, then their home.
    for c in sim.alive:
        if not c.is_adult:
            continue
        mine = [p for p in owned_by(sim, c.id) if not p.for_sale]
        if not mine:
            continue
        need = money_need(sim, c)
        others = [p for p in mine if p.house_id != c.home_id]
        if need >= 0.8 and others:
            list_for_sale(sim, prop=others[0], reason="needs money")
        elif need >= 0.95 and c.food == 0 and not others:
            list_for_sale(sim, prop=mine[0], reason="needs money")


def abandoned(sim: Simulation, prop: Property) -> bool:
    """Empty and owned by an estate with no heirs: anyone may claim it."""
    owner = sim.citizens.get(prop.owner_id)
    return (owner is None or not owner.alive) and is_vacant(sim, prop)


def empty_days(sim: Simulation, prop: Property) -> int:
    if prop.vacant_since_tick is None:
        return 0
    return (sim.clock.tick - prop.vacant_since_tick) // sim.clock.ticks_per_day


def list_for_sale(sim: Simulation, prop: Property, reason: str) -> None:
    prop.for_sale = True
    prop.asking_price = max(sim.cfg.housing.min_house_price, prop.value)
    prop.listed_tick = sim.clock.tick
    sim.emit(
        EventType.HOUSE_LISTED,
        f"{sim.name_of(prop.owner_id)} put {sim.locations[prop.house_id].name} up for sale "
        f"at {prop.asking_price}.",
        [prop.owner_id],
        prop.house_id,
        data={"price": prop.asking_price, "reason": reason},
        importance=0.35,
    )


def post_listings(sim: Simulation) -> None:
    """Add the houses to let and for sale to today's notice board."""
    tick = sim.clock.tick
    for prop in sim.state.housing.properties:
        if abandoned(sim, prop):
            sim.state.notices.append(
                Notice(business_id=prop.house_id, kind="free", value=1, posted_tick=tick)
            )
        elif is_vacant(sim, prop) and not owner_lives_in(sim, prop):
            sim.state.notices.append(
                Notice(
                    business_id=prop.house_id,
                    kind="rent",
                    value=prop.rent_per_day,
                    posted_tick=tick,
                )
            )
        if prop.for_sale:
            sim.state.notices.append(
                Notice(
                    business_id=prop.house_id,
                    kind="sale",
                    value=prop.asking_price,
                    posted_tick=tick,
                )
            )


# -- the daily housing decision ---------------------------------------------------


def _unit_money(sim: Simulation, unit: list[Citizen], reserve_days: float) -> int:
    return sum(
        max(0, c.balance - int(expected_daily_food_cost(sim, c) * reserve_days))
        for c in unit
        if c.is_adult
    )


def move_factors(sim: Simulation, c: Citizen, unit: list[Citizen]) -> dict[str, float] | None:
    """Named factors for 'look for another place to live now', or None when
    the question does not arise (owners in their own home, people whose
    partner lives elsewhere: partners move in together instead)."""
    if not c.is_adult:
        return None
    t = tenure(sim, c)
    if t == Tenure.OWNER:
        return None
    if c.partner_id is not None and sim.citizens[c.partner_id].home_id != c.home_id:
        return None
    partner = sim.citizens.get(c.partner_id) if c.partner_id else None
    if partner is not None and tenure(sim, partner) == Tenure.OWNER:
        return None
    p = c.personality
    hc = sim.cfg.housing
    home = c.home_id
    factors: dict[str, float] = {"baseline": -0.8}
    if t == Tenure.HOMELESS:
        factors["homeless"] = 2.5
        return factors | {"money_need": -0.3 * money_need(sim, c)}
    housemates = [o for o in adult_residents(sim, home) if o.id not in [u.id for u in unit]]
    if any(o.id in c.parent_ids for o in housemates):
        factors["independence"] = 0.3 + 0.4 * (p.openness + p.ambition) / 2
    if any(c.relationship(o.id).former_partner for o in housemates):
        factors["former_partner"] = 1.5
    crowded = home_crowding(sim, home)
    if crowded > 0:
        factors["crowding"] = 0.8 * crowded
    if t == Tenure.TENANT:
        prop = sim.properties[home]
        assert prop.lease is not None
        income = sum(max(0, u.income_yesterday) for u in unit if u.is_adult)
        share = prop.lease.rent_per_day * len(unit) / max(1, len(adult_residents(sim, home)))
        burden = share / income if income > 0 else 1.0
        factors["rent_burden"] = round(1.2 * max(0.0, burden - 0.35), 4)
        if prop.lease.missed_payments > 0:
            factors["arrears"] = 0.6
    budget = _unit_money(sim, unit, hc.purchase_reserve_days)
    affordable = [v for k, v in _known(c, "sale") if 0 < v <= budget]
    if affordable:
        factors["own_a_home"] = 0.4 * (p.ambition + p.conscientiousness) / 2 + 0.3 * p.status_desire
        factors.update(daily_goal_factor(c.goals, GoalKind.OWN_HOME, 0.5, sim.cfg.goals.influence))
    factors["settled"] = -0.3 * p.conscientiousness - 0.2 * (1 - p.openness)
    factors["money_need"] = -0.8 * money_need(sim, c)
    return factors


def _known(c: Citizen, kind: str) -> list[tuple[str, int]]:
    """Listings the citizen believes in: (house id, rent or price)."""
    prefix = f"{kind}:"
    out = []
    for key, b in c.beliefs.items():
        if key.startswith(prefix) and isinstance(b.value, int) and not isinstance(b.value, bool):
            out.append((key[len(prefix) :], b.value))
    out.sort()
    return out


def _options(sim: Simulation, c: Citizen, unit: list[Citizen]) -> dict[str, float]:
    """Score the places the citizen knows of that the household could take."""
    hc = sim.cfg.housing
    p = c.personality
    adults = sum(1 for u in unit if u.is_adult)
    rent_budget = _unit_money(sim, unit, hc.rent_food_reserve_days)
    buy_budget = _unit_money(sim, unit, hc.purchase_reserve_days)
    wish = daily_goal_factor(c.goals, GoalKind.OWN_HOME, 0.3, sim.cfg.goals.influence)
    out: dict[str, float] = {}
    for house_id in [h for h, v in _known(c, "free") if v > 0]:
        known = house_id != c.home_id and house_id in sim.properties
        if known and sim.locations[house_id].capacity >= adults:
            out[f"claim:{house_id}"] = 0.9
    for house_id, rent in _known(c, "rent"):
        if house_id == c.home_id or rent <= 0 or house_id not in sim.properties:
            continue
        if sim.locations[house_id].capacity < adults:
            continue
        score = 0.4 - 0.4 * rent / max(1, hc.initial_rent_per_day)
        if rent * hc.rent_period_days > rent_budget:
            score -= 0.3  # they cannot pay upfront: only a landlord tired of waiting says yes
        out[f"rent:{house_id}"] = round(score, 4)
    for house_id, price in _known(c, "sale"):
        if house_id == c.home_id or price <= 0 or house_id not in sim.properties:
            continue
        if sim.locations[house_id].capacity < adults or price > buy_budget:
            continue
        out[f"buy:{house_id}"] = round(
            0.6
            + 0.4 * (p.ambition + p.conscientiousness) / 2
            + 0.2 * p.status_desire
            + sum(wish.values())
            - 0.3 * price / max(1, hc.initial_house_price),
            4,
        )
    return out


def _logistic(utility: float) -> float:
    return 1.0 / (1.0 + math.exp(-utility / DECISION_TEMPERATURE))


def daily_housing_decisions(sim: Simulation) -> None:
    """Every adult who could move decides whether to look; those who look try
    their best known options in a random order of priority, then wealthy
    citizens decide whether to buy a house to let."""
    rng = sim.rng.housing
    order = [c for c in sim.alive if c.is_adult]
    rng.shuffle(order)
    day = sim.clock.day
    unmet = 0
    decided: list[str] = []
    asked: list[tuple[Citizen, str]] = []
    for c in order:
        if c.id in decided or not c.alive:
            continue
        unit = moving_unit(sim, c)
        decided.extend(u.id for u in unit if u.is_adult)
        plan = HousingPlan(day=day, tenure=tenure(sim, c))
        c.housing_plan = plan
        factors = move_factors(sim, c, unit)
        if factors is not None:
            prob = _logistic(sum(factors.values()))
            plan.move_factors = {k: round(v, 4) for k, v in factors.items()}
            plan.move_probability = round(prob, 4)
            plan.wants_move = rng.random() < prob
            # Python note: partial(f, x) is f with x filled in already, to be called later.
            tracking.weighed(sim, c, "home", factors, partial(move_factors, sim, c, unit))
        if factors is not None and uses_model(sim, c):
            plan.options = _options(sim, c, unit)
            best = max(plan.options, key=lambda o: plan.options[o], default=LOOK)
            asked.append((c, best if plan.wants_move else STAY))
        elif plan.wants_move:
            plan.options = _options(sim, c, unit)
            if not _move(sim, c, unit, plan):
                unmet += 1
        else:
            _consider_investing(sim, c, plan)
    sim.state.housing.stats.unmet_seekers = unmet
    for c, rule in asked:  # minds/home.py carries on from here
        decide_later(sim, c, "home", rule)


def _move(sim: Simulation, c: Citizen, unit: list[Citizen], plan: HousingPlan) -> bool:
    """Try the places in the plan. The rest of the household shares the plan."""
    moved = _try_options(sim, c, unit, plan)
    if not moved:
        plan.outcome = plan.outcome or "found nothing"
    for u in unit:
        if u is not c and u.is_adult:
            u.housing_plan = plan.model_copy()
    return moved


def made_up_mind(sim: Simulation, c: Citizen, choice: str, by: DecidedBy) -> bool:
    """A model mind stays, or goes for one place it knows of. Returns False if
    that place is no longer among those it could take."""
    plan = c.housing_plan
    unit = moving_unit(sim, c)
    if plan is None or move_factors(sim, c, unit) is None:
        return False
    options = _options(sim, c, unit)
    if by in ("model", "cache") and choice not in (STAY, LOOK):
        if choice not in options:
            return False
        options = {choice: options[choice]}
    plan = plan.model_copy(
        update={"wants_move": choice != STAY, "options": options, "decided_by": by}
    )
    c.housing_plan = plan
    if not plan.wants_move:
        _consider_investing(sim, c, plan)
    elif not _move(sim, c, unit, plan):
        sim.state.housing.stats.unmet_seekers += 1
    return True


def _try_options(sim: Simulation, c: Citizen, unit: list[Citizen], plan: HousingPlan) -> bool:
    ranked = sorted(plan.options.items(), key=lambda kv: (-kv[1], kv[0]))
    for attempt, (option, _score) in enumerate(ranked):
        if attempt >= MAX_ATTEMPTS:
            break
        kind, _, house_id = option.partition(":")
        if kind == "rent" and _rent(sim, c, unit, sim.properties[house_id]):
            plan.choice, plan.outcome = option, "rented"
            return True
        if kind == "buy" and _buy_home(sim, c, unit, sim.properties[house_id]):
            plan.choice, plan.outcome = option, "bought"
            return True
        if kind == "claim" and _claim(sim, c, unit, sim.properties[house_id]):
            plan.choice, plan.outcome = option, "claimed an abandoned house"
            return True
    if ranked:
        plan.outcome = "options fell through"
    return False


def _rent(sim: Simulation, c: Citizen, unit: list[Citizen], prop: Property) -> bool:
    hc = sim.cfg.housing
    tick = sim.clock.tick
    key = f"rent:{prop.house_id}"
    if not is_vacant(sim, prop) or owner_lives_in(sim, prop):
        believe(c, key, 0, KnowledgeSource.OBSERVATION, tick)
        return False
    rent = capped(sim, prop.rent_per_day)
    believe(c, key, rent, KnowledgeSource.OBSERVATION, tick)
    first = rent * hc.rent_period_days
    payers = [u for u in unit if u.is_adult]
    if prop.owner_id in [u.id for u in unit]:
        return False
    upfront = _unit_money(sim, unit, hc.rent_food_reserve_days) >= first
    if not upfront and empty_days(sim, prop) < hc.upfront_waived_after_days:
        return False
    left = relocate(sim, unit, prop.house_id)
    settle_moves(sim, left, prop.house_id, "market")
    lease = prop.lease
    assert lease is not None
    paid = pay_together(sim, payers, prop.owner_id, first, "rent", prop.house_id) if upfront else 0
    lease.paid_total += paid
    lease.next_due_tick = tick + hc.rent_period_days * sim.clock.ticks_per_day
    stats = sim.state.housing.stats
    stats.rent_paid += paid
    stats.rent_paid_today += paid
    believe(c, key, 0, KnowledgeSource.EXPERIENCE, tick)
    home = sim.locations[prop.house_id].name
    for u in payers:
        remember(
            u,
            tick,
            MemoryKind.LIFE_EVENT,
            f"I moved to {home}, renting from {sim.name_of(prop.owner_id)} for {rent} a day.",
            0.7,
            0.35,
            KnowledgeSource.EXPERIENCE,
            others=[prop.owner_id],
            tags=["home", prop.house_id],
            capacity=sim.cfg.memory.capacity,
        )
    return True


def _claim(sim: Simulation, c: Citizen, unit: list[Citizen], prop: Property) -> bool:
    """Take an abandoned house: it becomes the lead's by possession."""
    key = f"free:{prop.house_id}"
    tick = sim.clock.tick
    if not abandoned(sim, prop):
        believe(c, key, 0, KnowledgeSource.OBSERVATION, tick)
        return False
    estate = prop.owner_id
    left = relocate(sim, unit, prop.house_id)
    transfer_title(sim, prop, c.id, 0, "claimed")
    settle_moves(sim, left, prop.house_id, "market")
    believe(c, key, 0, KnowledgeSource.EXPERIENCE, tick)
    home = sim.locations[prop.house_id].name
    ev = sim.emit(
        EventType.HOUSE_SOLD,
        f"{c.name} moved into {home}, left empty by {sim.name_of(estate)}, and claimed it.",
        [c.id, estate],
        prop.house_id,
        data={"price": 0, "claimed": True},
        importance=0.65,
    )
    remember(
        c,
        tick,
        MemoryKind.ACHIEVEMENT,
        f"I claimed {home}, which nobody owned any more.",
        0.8,
        0.6,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        tags=["home", "property", prop.house_id],
        capacity=sim.cfg.memory.capacity,
    )
    return True


def _price_check(sim: Simulation, c: Citizen, prop: Property) -> int | None:
    """The true asking price if the house is still for sale (beliefs updated)."""
    key = f"sale:{prop.house_id}"
    tick = sim.clock.tick
    if not prop.for_sale:
        believe(c, key, 0, KnowledgeSource.OBSERVATION, tick)
        return None
    believe(c, key, prop.asking_price, KnowledgeSource.OBSERVATION, tick)
    return prop.asking_price


def purchase(sim: Simulation, buyers: list[Citizen], prop: Property, price: int) -> bool:
    """Atomic sale: the buyers' money above their reserve must cover the
    price, then it moves to the owner (or their estate) and the title to the
    first buyer. Sitting residents stay (and rent from the new owner)."""
    hc = sim.cfg.housing
    payers = [b for b in buyers if b.is_adult]
    if prop.owner_id in [b.id for b in payers] or not payers:
        return False
    if _unit_money(sim, payers, hc.purchase_reserve_days) < price:
        return False
    seller_id = prop.owner_id
    tick = sim.clock.tick
    paid = 0
    for b in payers:  # the first buyer pays what they can, then the next
        spare = max(0, b.balance - int(expected_daily_food_cost(sim, b) * hc.purchase_reserve_days))
        give = min(spare, price - paid)
        if give > 0:
            sim.ledger.transfer(b.id, seller_id, give, "house_purchase", prop.house_id)
            b.spent_today += give
            paid += give
    assert paid == price
    seller = sim.citizens.get(seller_id)
    if seller is not None and seller.alive:
        seller.income_today += price
    transfer_title(sim, prop, payers[0].id, price, "sale")
    sim.state.housing.stats.sales += 1
    home = sim.locations[prop.house_id].name
    ev = sim.emit(
        EventType.HOUSE_SOLD,
        f"{payers[0].name} bought {home} from {sim.name_of(seller_id)} for {price}.",
        [payers[0].id, seller_id],
        prop.house_id,
        data={"price": price, "occupied": not is_vacant(sim, prop)},
        importance=0.7,
    )
    for b in sim.state.citizens:
        if f"sale:{prop.house_id}" in b.beliefs and b.alive and b.id in (seller_id, payers[0].id):
            believe(b, f"sale:{prop.house_id}", 0, KnowledgeSource.EXPERIENCE, tick)
    remember(
        payers[0],
        tick,
        MemoryKind.ACHIEVEMENT,
        f"I bought {home} for {price}.",
        0.8,
        0.6,
        KnowledgeSource.EXPERIENCE,
        event_seq=ev.seq,
        others=[seller_id],
        tags=["home", "property", prop.house_id],
        capacity=sim.cfg.memory.capacity,
    )
    if seller is not None and seller.alive:
        remember(
            seller,
            tick,
            MemoryKind.LIFE_EVENT,
            f"I sold {home} to {payers[0].name} for {price}.",
            0.7,
            0.1,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            others=[payers[0].id],
            tags=["home", "property", prop.house_id],
            capacity=sim.cfg.memory.capacity,
        )
    return True


def _buy_home(sim: Simulation, c: Citizen, unit: list[Citizen], prop: Property) -> bool:
    price = _price_check(sim, c, prop)
    if price is None or not is_vacant(sim, prop):
        return False
    adults = [u for u in unit if u.is_adult]
    if not purchase(sim, adults, prop, price):
        return False
    left = relocate(sim, unit, prop.house_id)
    settle_moves(sim, left, prop.house_id, "market")
    return True


def invest_factors(sim: Simulation, c: Citizen, price: int) -> dict[str, float]:
    p = c.personality
    surplus = (c.balance - price) / max(1, price)
    return {
        "baseline": -1.4,
        "greed": 0.7 * p.greed,
        "ambition": 0.5 * p.ambition,
        "risk": 0.2 * p.risk_tolerance,
        "surplus": 0.6 * max(0.0, min(1.0, surplus)),
        "already_owns": -0.35 * len(owned_by(sim, c.id)),
    }


def _consider_investing(sim: Simulation, c: Citizen, plan: HousingPlan) -> None:
    """A citizen with money to spare may buy a house they know is for sale,
    to let it (sitting tenants stay)."""
    hc = sim.cfg.housing
    budget = _unit_money(sim, [c], hc.purchase_reserve_days * 3)
    known = [
        (price, house_id)
        for house_id, price in _known(c, "sale")
        if 0 < price <= budget
        and house_id in sim.properties
        and sim.properties[house_id].owner_id != c.id
    ]
    if not known:
        return
    price, house_id = min(known)
    factors = invest_factors(sim, c, price)
    prob = _logistic(sum(factors.values()))
    plan.invest_factors = {k: round(v, 4) for k, v in factors.items()}
    plan.invest_probability = round(prob, 4)
    plan.wants_investment = sim.rng.housing.random() < prob
    if not plan.wants_investment:
        return
    prop = sim.properties[house_id]
    true_price = _price_check(sim, c, prop)
    if true_price is None or true_price > budget:
        plan.outcome = "investment fell through"
        return
    if purchase(sim, [c], prop, true_price):
        plan.choice, plan.outcome = f"buy:{house_id}", "bought to let"


def describe_listing(kind: str, house_name: str, value: object) -> str:
    if value in (0, False):
        return f"that {house_name} is no longer available"
    if kind == "rent":
        return f"that {house_name} is to let for {value} a day"
    if kind == "free":
        return f"that {house_name} stands empty and nobody owns it any more"
    return f"that {house_name} is for sale for {value}"
