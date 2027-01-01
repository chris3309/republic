"""Aggregate metrics, computed from the authoritative world state."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, Sex
from republic.crime.record import guard_post
from republic.economy.ledger import FOOD, RAW
from republic.housing.models import Tenure
from republic.housing.registry import housing_on, is_vacant, owner_lives_in, shelter_id, tenure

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
    on_guard = sum(guard_post(sim, c) is not None for c in alive)
    at_work = len(employed) + on_guard
    wages = [sim.businesses[c.employer_id].wage_per_tick for c in employed if c.employer_id]
    citizen_money = sum(c.balance for c in state.citizens)
    business_money = sum(b.balance for b in state.businesses)
    treasury = sum(i.balance for i in state.institutions)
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
    civic = state.civic_stats
    adults = [c for c in alive if c.is_adult]
    minors = pop - len(adults)
    partnered = sum(1 for c in alive if c.partner_id is not None)
    homes = {c.home_id for c in alive}  # only counted, never iterated
    housing = housing_metrics(sim, alive, adults) if housing_on(sim) else {}
    if housing:
        # Each person sleeping rough is their own household.
        rough = int(housing["homeless"])
        homes.discard(shelter_id(sim))
        n_households = len(homes) + rough
    else:
        n_households = len(homes)

    deals = state.agreements
    open_agreements = sum(1 for a in deals.agreements if a.open)
    resolved = deals.stats.terms_kept + deals.stats.terms_broken
    trusts = [
        rel.trust for c in alive for rel in c.relationships.values() if rel.familiarity > 0.05
    ]

    crime = state.crime.stats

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
        "households": float(n_households),
        "mean_household_size": round(pop / n_households, 3) if n_households else 0.0,
        "money_supply": float(citizen_money + business_money + treasury),
        "citizen_money": float(citizen_money),
        "business_money": float(business_money),
        "mean_balance": mean([float(b) for b in balances]),
        "median_balance": float(sorted(balances)[pop // 2]) if pop else 0.0,
        "gini": round(gini(balances), 4),
        "employed": float(at_work),
        # Unemployment counts adults only: children are not in the labour force.
        "unemployment_rate": round(1.0 - at_work / len(adults), 4) if adults else 0.0,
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
        "mean_trust": round(mean(trusts), 4),
        # Theft and justice (crime/); all zero in a town without theft.
        "thefts": float(crime.thefts),
        "theft_worth": float(crime.worth_taken),
        "thefts_detected": float(crime.detected),
        "thefts_noticed": float(crime.noticed),
        "wrongly_blamed": float(crime.wrongly_blamed),
        "theft_fines": float(crime.fined),
        "wrong_fines": float(crime.wrongly_fined),
        "theft_fines_paid": float(crime.fines_paid),
        "theft_forgiven": float(crime.forgiven),
        "in_jail": float(len(state.crime.prisoners)),
        "jail_terms": float(crime.jailed),
        "wrong_jail_terms": float(crime.wrongly_jailed),
        "executions": float(crime.executed),
        "wrong_executions": float(crime.wrongly_executed),
        "guards": float(on_guard),
        "agreements_made": float(deals.stats.made),
        "agreements_open": float(open_agreements),
        "deals_declined": float(deals.stats.declined),
        "promises_kept": float(deals.stats.terms_kept),
        "promises_broken": float(deals.stats.terms_broken),
        "promise_keep_rate": round(deals.stats.terms_kept / resolved, 4) if resolved else 0.0,
        # Goals citizens hold, and running totals of how they went (agents/goals.py).
        "goals_active": float(sum(len(c.goals) for c in alive)),
        "goals_set": float(sum(state.goal_stats.adopted.values())),
        "goals_achieved": float(sum(state.goal_stats.achieved.values())),
        "goals_abandoned": float(sum(state.goal_stats.abandoned.values())),
        # Plans being followed, and running totals of how they went (agents/plans.py).
        "plans_active": float(sum(1 for c in alive for g in c.goals if g.plan is not None)),
        "plans_made": float(sum(state.plan_stats.made.values())),
        "plans_worked": float(state.plan_stats.ended.get("worked", 0)),
        "plans_no_headway": float(state.plan_stats.ended.get("no_headway", 0)),
        "plan_steps_done": float(state.plan_stats.steps_done),
        "plan_steps_missed": float(state.plan_stats.steps_missed),
        # Insights citizens hold, and running totals (agents/reflection.py).
        "insights_held": float(sum(len(c.insights) for c in alive)),
        "insights_formed": float(state.reflection_stats.formed),
        "minds_changed": float(state.reflection_stats.changed),
        "reflections": float(state.reflection_stats.reflections),
        # Values that spread (agents/advice.py): running totals, and insights
        # held that rest at least in part on what others told them.
        "advice_given": float(state.advice_stats.given),
        "advice_taken": float(state.advice_stats.taken),
        "advice_taught": float(state.advice_stats.taught),
        "minds_changed_by_advice": float(state.advice_stats.changed),
        "insights_heard": float(sum(1 for c in alive for i in c.insights.values() if i.heard > 0)),
        # Civic life (institutions/).
        "councils": float(len(state.institutions)),
        "council_members": float(sum(len(i.member_ids) for i in state.institutions)),
        "laws_in_force": float(sum(len(i.laws) for i in state.institutions)),
        "treasury": float(treasury),
        "founding_drives": float(len(state.drives)),
        "civic_support": round(
            mean([c.civic.probability for c in adults if c.civic is not None]), 4
        ),
        "votes_held": float(civic.votes_held),
        "laws_enacted": float(civic.laws_enacted),
        "taxes_collected_today": float(civic.taxes_today),
        "aid_paid_today": float(civic.aid_today),
        "taxes_collected_total": float(civic.taxes_collected),
        "aid_paid_total": float(civic.aid_paid),
        # Model minds (minds/); the split by mind is in analytics/minds.py.
        "model_minds": float(sum(1 for c in alive if c.mind == "model")),
        "mind_questions": float(sum(k.asked for k in state.minds.kinds.values())),
        "mind_calls": float(sum(k.calls for k in state.minds.kinds.values())),
        "mind_answers": float(sum(k.model + k.cache for k in state.minds.kinds.values())),
        "mind_fallbacks": float(
            sum(n for k in state.minds.kinds.values() for n in k.fallback.values())
        ),
        "minds_waiting": float(len(state.minds.waiting)),
        "cognition_calls": float(state.cognition.stats.calls),
        "cognition_tokens": float(
            state.cognition.stats.tokens_in + state.cognition.stats.tokens_out
        ),
        "cognition_cost_micro_usd": float(state.cognition.stats.cost_micro_usd),
        **sex_metrics(sim, alive),
        **housing,
    }


def sex_metrics(sim: Simulation, alive: list[Citizen]) -> dict[str, float]:
    """Population, births, deaths, ages, money and work, for women and men apart."""
    out: dict[str, float] = {}
    born = sim.state.demography.births_by_sex
    for sex, prefix, child in ((Sex.FEMALE, "female", "girls"), (Sex.MALE, "male", "boys")):
        people = [c for c in alive if c.sex is sex]
        adults = [c for c in people if c.is_adult]
        working = sum(
            1 for c in adults if c.employer_id is not None or guard_post(sim, c) is not None
        )
        n = len(people)
        out[prefix] = float(n)
        out[f"{prefix}_adults"] = float(len(adults))
        out[f"{prefix}_deaths"] = float(
            sum(1 for c in sim.state.citizens if not c.alive and c.sex is sex)
        )
        out[f"{child}_born"] = float(born.get(sex.value, 0))
        out[f"{prefix}_mean_age"] = round(sum(c.age for c in people) / n, 2) if n else 0.0
        out[f"{prefix}_mean_balance"] = round(sum(c.balance for c in people) / n, 1) if n else 0.0
        out[f"{prefix}_unemployment_rate"] = (
            round(1.0 - working / len(adults), 4) if adults else 0.0
        )
    return out


def housing_metrics(
    sim: Simulation, alive: list[Citizen], adults: list[Citizen]
) -> dict[str, float]:
    hs = sim.state.housing
    props = hs.properties
    counts = dict.fromkeys(Tenure, 0)
    for c in adults:
        counts[tenure(sim, c)] += 1
    homeless_people = sum(1 for c in alive if tenure(sim, c) == Tenure.HOMELESS)
    leases = [p.lease for p in props if p.lease is not None]
    vacant = [p for p in props if is_vacant(sim, p)]
    landlords = {
        p.owner_id for p in props if not owner_lives_in(sim, p) and sim.citizens[p.owner_id].alive
    }  # only counted
    value_of: dict[str, int] = {}
    for p in props:
        value_of[p.owner_id] = value_of.get(p.owner_id, 0) + p.value
    net_worth = [c.balance + value_of.get(c.id, 0) for c in alive]

    def mean(xs: list[int]) -> float:
        return round(sum(xs) / len(xs), 2) if xs else 0.0

    return {
        "houses": float(len(props)),
        "vacant_houses": float(len(vacant)),
        "rented_houses": float(len(leases)),
        "houses_for_sale": float(sum(1 for p in props if p.for_sale)),
        "homeowners": float(counts[Tenure.OWNER]),
        "tenants": float(counts[Tenure.TENANT]),
        "household_members": float(counts[Tenure.HOUSEHOLD]),
        "homeless": float(homeless_people),
        "home_ownership_rate": round(counts[Tenure.OWNER] / len(adults), 4) if adults else 0.0,
        "landlords": float(len(landlords)),
        "mean_rent": mean([lease.rent_per_day for lease in leases]),
        "mean_asking_rent": mean([p.rent_per_day for p in vacant]),
        "mean_house_value": mean([p.value for p in props]),
        "rent_arrears": float(sum(lease.arrears for lease in leases)),
        "rent_paid_today": float(hs.stats.rent_paid_today),
        "rent_paid_total": float(hs.stats.rent_paid),
        "evictions": float(hs.stats.evictions),
        "house_sales": float(hs.stats.sales),
        "gini_net_worth": round(gini(net_worth), 4),
    }
