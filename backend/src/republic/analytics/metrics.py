"""Aggregate metrics, computed from the authoritative world state."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.economy.ledger import FOOD, RAW

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


def gini(values: list[int] | list[float]) -> float:
    """Gini coefficient of non-negative values (0 = equal, ~1 = concentrated)."""
    xs = sorted(float(v) for v in values)
    n = len(xs)
    total = sum(xs)
    if n == 0 or total <= 0:
        return 0.0
    weighted = sum((i + 1) * x for i, x in enumerate(xs))
    return (2.0 * weighted) / (n * total) - (n + 1.0) / n


def compute_metrics(sim: Simulation) -> dict[str, float]:
    state = sim.state
    alive = [c for c in state.citizens if c.alive]
    pop = len(alive)
    balances = [c.balance for c in alive]
    employed = [c for c in alive if c.employer_id is not None]
    wages = [sim.businesses[c.employer_id].wage_per_tick for c in employed if c.employer_id]
    citizen_money = sum(c.balance for c in state.citizens)
    business_money = sum(b.balance for b in state.businesses)
    citizen_food = sum(c.food for c in state.citizens)
    business_food = sum(b.inventory.get(FOOD, 0) for b in state.businesses)
    totals = sim.ledger.totals
    shift_ticks = 32 * 15 // sim.clock.tick_minutes

    def mean(xs: list[float]) -> float:
        return sum(xs) / len(xs) if xs else 0.0

    friendships = 0
    for c in alive:
        for rel in c.relationships.values():
            if rel.label == "friend":
                friendships += 1

    open_biz = sim.open_businesses
    owned = [b for b in open_biz if b.owner_id is not None]
    owner_ids = {b.owner_id for b in owned}  # only used for membership tests
    owners = [c for c in alive if c.id in owner_ids]
    others = [c for c in alive if c.is_adult and c.id not in owner_ids]
    shop_prices = [b.price for b in open_biz if b.business_kind.value == "grocery"]
    ent = state.enterprise

    demo = state.demography
    adults = [c for c in alive if c.is_adult]
    minors = pop - len(adults)
    partnered = sum(1 for c in alive if c.partner_id is not None)
    homes = {c.home_id for c in alive}  # only counted, never iterated

    return {
        "tick": float(sim.clock.tick),
        "day": float(sim.clock.day),
        "population": float(pop),
        "deaths": float(len(state.citizens) - pop),
        "births": float(demo.births),
        "deaths_old_age": float(
            demo.deaths_by_cause.get("old age", 0) + demo.deaths_by_cause.get("natural causes", 0)
        ),
        "deaths_starvation": float(demo.deaths_by_cause.get("starvation", 0)),
        "adults": float(len(adults)),
        "children": float(minors),
        "partnerships": float(partnered // 2),
        "pregnancies": float(len(state.pregnancies)),
        "mean_age": round(mean([float(c.age) for c in alive]), 2),
        "households": float(len(homes)),
        "mean_household_size": round(pop / len(homes), 3) if homes else 0.0,
        "money_supply": float(citizen_money + business_money),
        "citizen_money": float(citizen_money),
        "business_money": float(business_money),
        "mean_balance": mean([float(b) for b in balances]),
        "median_balance": float(sorted(balances)[pop // 2]) if pop else 0.0,
        "gini": round(gini(balances), 4),
        "employed": float(len(employed)),
        # Unemployment counts adults only: children are not in the labour force.
        "unemployment_rate": round(1.0 - len(employed) / len(adults), 4) if adults else 0.0,
        "average_wage_per_tick": round(mean([float(w) for w in wages]), 3),
        "average_daily_wage": round(mean([float(w) for w in wages]) * shift_ticks, 2),
        "food_price": float(sim.first_business_kind("grocery").price),
        "food_price_min": float(min(shop_prices)) if shop_prices else 0.0,
        "businesses": float(len(open_biz)),
        "owned_businesses": float(len(owned)),
        "groceries": float(len(shop_prices)),
        "businesses_founded": float(ent.founded),
        "bankruptcies": float(ent.closed_by_reason.get("bankruptcy", 0)),
        "business_closures": float(sum(ent.closed_by_reason.values())),
        "owners": float(len(owners)),
        "owner_mean_balance": round(mean([float(c.balance) for c in owners]), 1),
        "nonowner_mean_balance": round(mean([float(c.balance) for c in others]), 1),
        "owned_business_money": float(sum(b.balance for b in owned)),
        "food_citizens": float(citizen_food),
        "food_businesses": float(business_food),
        "food_per_capita": round((citizen_food + business_food) / pop, 3) if pop else 0.0,
        "raw_materials": float(sum(b.inventory.get(RAW, 0) for b in state.businesses)),
        "wild_food": round(sim.deposit("wild_food").amount, 2),
        "food_produced_today": float(totals.produced_today.get(FOOD, 0)),
        "food_consumed_today": float(totals.consumed_today.get(FOOD, 0)),
        "food_produced_total": float(totals.produced.get(FOOD, 0)),
        "food_consumed_total": float(totals.consumed.get(FOOD, 0)),
        "transactions_today": float(totals.tx_count_today),
        "money_volume_today": float(totals.money_volume_today),
        "avg_hunger": round(mean([c.needs.hunger for c in alive]), 2),
        "avg_energy": round(mean([c.needs.energy for c in alive]), 2),
        "avg_social": round(mean([c.needs.social for c in alive]), 2),
        "avg_health": round(mean([c.needs.health for c in alive]), 2),
        "avg_valence": round(mean([c.emotion.valence for c in alive]), 3),
        "starving": float(sum(1 for c in alive if c.needs.hunger >= 85)),
        "friendships": float(friendships),
        "cognition_calls": float(state.cognition.stats.calls),
        "cognition_tokens": float(
            state.cognition.stats.tokens_in + state.cognition.stats.tokens_out
        ),
        "cognition_cost_micro_usd": float(state.cognition.stats.cost_micro_usd),
    }
