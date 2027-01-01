"""Law types an institution can enact, and how the engine enforces them.

Each law type is a `RuleType` registered in `REGISTRY`. A rule type knows:

- which variants a citizen might propose (`options`), from that citizen's own
  beliefs (the price they believe food costs, the wages they believe are paid),
- how a citizen judges it (`appraise`): named factors in *support units*, from
  their own situation and personality. Positive means "good for me / right",
- how the engine enforces it: once a day (`daily`, collecting or paying out
  through the ledger), when it is enacted (`on_enact`), and through the
  market hooks `adjust_price` / `adjust_wage` that `economy/market.py` calls.

Support units: a personal gain or loss of credits per day is divided by what
the citizen expects to spend on food per day and weighted by
`SELF_WEIGHT x (0.5 + money need)`, so the same 50 credits matter more to a
poor citizen than to a rich one. Dispositions (empathy, greed...) add
factors of about +-0.3.

Adding a law type (for example, from the housing or business features): write
a subclass, register it with `register_rule`, list its name in
`InstitutionsConfig.rule_types`, and document it in SIMULATION_RULES.md §9.
Every money or food movement must go through the ledger with a named reason.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import TYPE_CHECKING

from republic.agents import advice
from republic.agents.citizen import Citizen
from republic.agents.knowledge import (
    expected_daily_food_cost,
    expected_wage,
    food_price_at,
    known_groceries,
    money_need,
    town_grocery,
)
from republic.agents.observation import Traits
from republic.agreements.keeping import is_immune
from republic.crime.record import (
    EXECUTED_KEY,
    JAILED_KEY,
    accusations,
    dear_ones_punished,
    recent_losses,
    recent_thefts,
)
from republic.economy.business import SHIFT, Business, BusinessKind
from republic.economy.ledger import FOOD
from republic.events.models import EventType
from republic.institutions.models import Institution, Law
from republic.memory.models import KnowledgeSource
from republic.memory.store import belief_int, believe

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

SELF_WEIGHT = 1.5
SPENDING_RULES = ("poor_relief", "food_aid", "guards")
TAX_RULES = ("food_tax", "income_tax")

Params = dict[str, int]
Factors = dict[str, float]


@dataclass(frozen=True, slots=True)
class Outlook:
    """What one citizen knows and needs, as used to judge laws."""

    personality: Traits
    population: int  # latest population announced at a meeting, or the founding count
    food_price: int  # believed retail food price
    food_cost_day: int  # believed daily food spending (self and dependants)
    meals_day: int
    money_need: float
    balance: int
    employed: bool
    own_wage: int  # believed wage per tick at their employer (0 if none)
    wage_income_day: int  # believed wage income per day
    best_known_wage: int  # the highest wage they believe any business pays
    shift_ticks: int
    works_retail: bool
    lacks_food: bool
    seen_shortage: bool  # believes a shop they know of has run out of food
    # Share of the shops they know of that they believe are out of food
    # (seen, heard in conversation or found empty in the last two days).
    shortage_share: float
    hunger: float  # their own hunger, 0..1
    sees_openings: bool  # believes some business is hiring
    believed_laws: Mapping[str, int]  # rule type -> main parameter, as believed
    treasury: int | None  # known only to members who attend meetings
    # Theft (crime/): what they lost, what they heard of and what they did
    # themselves, lately. All zero in a town without it.
    robbed: int = 0
    thefts_known: int = 0
    own_thefts: int = 0
    # How much the people they know were jailed or executed mean to them, 0..1.5.
    dear_ones_jailed: float = 0.0
    dear_ones_executed: float = 0.0
    harsher_laws: bool = False  # the town allows more than fines for theft

    def personal(self, credits_per_day: float) -> float:
        """Credits per day in support units (see the module docstring)."""
        return SELF_WEIGHT * (0.5 + self.money_need) * credits_per_day / max(1, self.food_cost_day)

    @property
    def worry(self) -> float:
        """0..1: how much theft troubles them, from what they lost and heard."""
        return min(1.0, 0.4 * self.robbed + 0.2 * self.thefts_known)

    @property
    def believes_spending(self) -> bool:
        return any(r in self.believed_laws for r in SPENDING_RULES)

    @property
    def believes_tax(self) -> bool:
        return any(r in self.believed_laws for r in TAX_RULES)


def outlook(sim: Simulation, c: Citizen, inst: Institution | None = None) -> Outlook:
    grocery = town_grocery(sim)
    price = food_price_at(sim, c, grocery.id)
    cost = expected_daily_food_cost(sim, c)
    employer = sim.businesses.get(c.employer_id) if c.employer_id else None
    if employer:
        shift = employer.shift_ticks(sim.clock.tick_minutes)
    else:
        start, end = SHIFT[BusinessKind.GROCERY]
        shift = sim.clock.ticks_for_minutes(end - start)
    own_wage = expected_wage(sim, c, employer.id) if employer else 0
    known = [belief_int(c, f"wage:{b.id}", 0) for b in sim.state.businesses]
    # Empty shelves the citizen knows of, at any shop they know: what they saw
    # themselves, found when they tried to buy, or were told.
    shops = known_groceries(sim, c) or [grocery]
    recent = sim.clock.tick - 2 * sim.clock.ticks_per_day
    empty = 0
    for shop in shops:
        stock = c.beliefs.get(f"stock:food:{shop.id}")
        if stock is not None and stock.value in (0, False) and stock.learned_tick >= recent:
            empty += 1
    laws: dict[str, int] = {}
    for key, b in c.beliefs.items():
        if key.startswith("law:") and isinstance(b.value, int) and not isinstance(b.value, bool):
            rule_type = key.rsplit(":", 1)[-1]
            if b.value > 0:
                laws[rule_type] = b.value
    treasury = None
    if inst is not None and f"treasury:{inst.id}" in c.beliefs:
        treasury = belief_int(c, f"treasury:{inst.id}")
    return Outlook(
        personality=Traits(**c.personality.model_dump()),
        population=belief_int(c, "population", sim.cfg.population),
        food_price=price,
        food_cost_day=cost,
        meals_day=max(1, cost // price),
        money_need=money_need(sim, c),
        balance=c.balance,
        employed=employer is not None,
        own_wage=own_wage,
        wage_income_day=own_wage * shift,
        best_known_wage=max([own_wage, *known]),
        shift_ticks=shift,
        works_retail=employer is not None and employer.business_kind == BusinessKind.GROCERY,
        lacks_food=c.food == 0 or c.needs.hunger >= 60,
        seen_shortage=empty > 0,
        shortage_share=empty / len(shops),
        hunger=c.needs.hunger / 100.0,
        sees_openings=any(belief_int(c, f"opening:{b.id}", 0) > 0 for b in sim.state.businesses),
        believed_laws=MappingProxyType(laws),
        treasury=treasury,
        robbed=recent_losses(sim, c),
        thefts_known=len(accusations(c)),
        # Nobody will ever name them, so a law against theft is no risk to them.
        own_thefts=0 if is_immune(sim, c.id) else recent_thefts(sim, c),
        dear_ones_jailed=dear_ones_punished(sim, c, JAILED_KEY),
        dear_ones_executed=dear_ones_punished(sim, c, EXECUTED_KEY),
        harsher_laws=sim.cfg.crime.jail or sim.cfg.crime.executions,
    )


class RuleType:
    """Base class: a law type. Subclasses override what they need."""

    name: str = ""
    label: str = ""
    main_param: str = ""

    def title(self, params: Params) -> str:
        raise NotImplementedError

    def belief_text(self, value: int) -> str:
        """How a citizen would put what they believe about this law."""
        if value <= 0:
            return f"there is no longer a {self.label.lower()}"
        return f"there is a {self.label.lower()} ({self.main_param.replace('_', ' ')} {value})"

    def options(self, view: Outlook) -> list[Params]:
        raise NotImplementedError

    def appraise(self, view: Outlook, params: Params) -> Factors:
        raise NotImplementedError

    # -- enforcement (default: nothing) --------------------------------------
    def on_enact(self, sim: Simulation, inst: Institution, law: Law) -> None:
        return None

    def daily(self, sim: Simulation, inst: Institution, law: Law) -> None:
        return None

    def adjust_price(self, sim: Simulation, law: Law, biz: Business, price: int) -> int:
        return price

    def adjust_wage(self, sim: Simulation, law: Law, biz: Business, wage: int) -> int:
        return wage


def _solidarity(view: Outlook, scale: float) -> float:
    """How a citizen feels about raising public money, beyond their own bill."""
    p = view.personality
    use = 1.0 if view.believes_spending else 0.4
    return (0.3 * p.empathy + 0.1 * p.agreeableness - 0.3 * p.greed - 0.05) * scale * use


def _expected_aid(view: Outlook) -> float:
    """Credits a day the citizen expects from the aid laws they believe in."""
    aid = 0.0
    if view.money_need > 0.6:
        aid += view.believed_laws.get("poor_relief", 0)
    if view.lacks_food and "food_aid" in view.believed_laws:
        aid += 0.7 * view.food_price
    return aid


def _funds_aid(view: Outlook, rate_pct: int) -> float:
    """Citizens who live on aid want the taxes that pay for it (more so when the
    treasury they know of is empty)."""
    aid = _expected_aid(view)
    if aid <= 0:
        return 0.0
    empty = 1.0 if view.treasury is None or view.treasury < aid else 0.5
    return view.personal(0.4 * aid * min(1.0, rate_pct / 10) * empty)


def compassion(view: Outlook) -> float:
    p = view.personality
    return 0.35 * p.empathy + 0.1 * p.agreeableness - 0.15 * p.greed - 0.08


def funding(view: Outlook, cost_per_day: int) -> float:
    """Conscientious citizens doubt spending that nothing pays for."""
    if view.believes_tax:
        return 0.0
    if view.treasury is not None and view.treasury >= 3 * cost_per_day:
        return 0.0
    return -0.2 * view.personality.conscientiousness


def tax_payer(view: Outlook) -> float:
    """Greedy citizens who are not eligible for aid dislike paying for it."""
    return -0.15 * view.personality.greed if view.believes_tax and view.money_need < 0.5 else 0.0


def _pay(sim: Simulation, payer_id: str, inst: Institution, due: int, reason: str, law: Law) -> int:
    """Collect up to `due` credits into the treasury; returns what was paid."""
    holder = sim.ledger_holder(payer_id)
    amount = min(due, holder.balance)
    if amount <= 0:
        return 0
    sim.ledger.transfer(payer_id, inst.id, amount, reason, ref=law.id)
    advice.council_dealt(sim, payer_id, -amount)
    law.collected += amount
    sim.civic_stats.taxes_collected += amount
    sim.civic_stats.taxes_today += amount
    return amount


class FoodTax(RuleType):
    """A sales tax on retail food: a share of each food shop's revenue."""

    name = "food_tax"
    label = "Food tax"
    main_param = "rate_pct"

    def title(self, params: Params) -> str:
        return f"Food tax of {params['rate_pct']}%"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return super().belief_text(value)
        return f"food sales are taxed at {value}%"

    def options(self, view: Outlook) -> list[Params]:
        return [{"rate_pct": r} for r in (5, 10, 20)]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        rate = params["rate_pct"] / 100
        # Citizens expect about half of the tax to come back in prices.
        return {
            "own_food_bill": view.personal(-0.5 * rate * view.food_cost_day),
            "solidarity": _solidarity(view, params["rate_pct"] / 10),
            "funds_aid": _funds_aid(view, params["rate_pct"]),
        }

    def daily(self, sim: Simulation, inst: Institution, law: Law) -> None:
        rate = law.params["rate_pct"]
        for biz in sim.open_businesses:
            if biz.business_kind != BusinessKind.GROCERY:
                continue
            due = biz.yesterday.revenue * rate // 100
            paid = _pay(sim, biz.id, inst, due, "food_tax", law)
            if paid:
                sim.emit(
                    EventType.TAX_COLLECTED,
                    f"{inst.name} collected {paid} credits of food tax from {biz.name}.",
                    [],
                    biz.location_id,
                    data={
                        "institution_id": inst.id,
                        "law_id": law.id,
                        "amount": paid,
                        "due": due,
                        "payer": biz.id,
                    },
                    importance=0.35,
                )


class IncomeTax(RuleType):
    """A share of every citizen's wage income of the day before."""

    name = "income_tax"
    label = "Income tax"
    main_param = "rate_pct"

    def title(self, params: Params) -> str:
        return f"Income tax of {params['rate_pct']}%"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return super().belief_text(value)
        return f"wages are taxed at {value}%"

    def options(self, view: Outlook) -> list[Params]:
        return [{"rate_pct": r} for r in (5, 10, 20)]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        rate = params["rate_pct"] / 100
        return {
            "own_tax_bill": view.personal(-rate * view.wage_income_day),
            "solidarity": _solidarity(view, params["rate_pct"] / 10),
            "funds_aid": _funds_aid(view, params["rate_pct"]),
        }

    def daily(self, sim: Simulation, inst: Institution, law: Law) -> None:
        rate = law.params["rate_pct"]
        total = 0
        payers = 0
        for c in sim.alive:
            due = c.income_yesterday * rate // 100
            if due <= 0:
                continue
            paid = _pay(sim, c.id, inst, due, "income_tax", law)
            if paid:
                total += paid
                payers += 1
                # Tax payers see the deduction: they now know the tax exists.
                believe(
                    c,
                    f"law:{inst.id}:{law.rule_type}",
                    rate,
                    KnowledgeSource.EXPERIENCE,
                    sim.clock.tick,
                )
        if total:
            sim.emit(
                EventType.TAX_COLLECTED,
                f"{inst.name} collected {total} credits of income tax from {payers} "
                f"citizen{'s' if payers != 1 else ''}.",
                [],
                inst.location_id,
                data={
                    "institution_id": inst.id,
                    "law_id": law.id,
                    "amount": total,
                    "payers": payers,
                },
                importance=0.35,
            )


class PriceCap(RuleType):
    """A maximum retail food price. Shops may not charge more."""

    name = "price_cap"
    label = "Food price cap"
    main_param = "max_price"

    def title(self, params: Params) -> str:
        return f"Food price cap of {params['max_price']} credits"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return super().belief_text(value)
        return f"food may not cost more than {value} credits"

    def options(self, view: Outlook) -> list[Params]:
        caps = sorted({max(1, round(view.food_price * f)) for f in (0.9, 0.8)}, reverse=True)
        return [{"max_price": cap} for cap in caps if cap < view.food_price]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        cap = params["max_price"]
        p = view.personality
        saving = max(0, view.food_price - cap) * view.meals_day
        cut_share = max(0, view.food_price - cap) / view.food_price
        prudence = 0.3 + 0.4 * p.conscientiousness + 0.3 * (1 - p.risk_tolerance)
        # Cheap food is worth less when the shops they know of are empty.
        availability = 1.0 - 0.7 * view.shortage_share
        factors = {
            "cheaper_food": view.personal(saving) * availability,
            # Cautious citizens expect a cap to empty the shelves, all the more
            # once they have found the shop out of food.
            "shortage_risk": -0.8 * prudence * cut_share - (0.5 if view.seen_shortage else 0.0),
            "fairness": 0.1 * p.empathy - 0.05,
        }
        if view.shortage_share > 0.0:
            # Empty shelves under a cap, felt more by the hungry: they blame
            # the cap (and back its repeal), whatever made the shelves empty.
            factors["empty_shelves"] = (
                -1.2 * view.shortage_share * (0.4 + view.hunger) * (0.5 + 0.5 * prudence)
            )
        if view.works_retail:
            # A shop that must sell cheaper may not be able to pay its staff.
            cut = max(0, view.food_price - cap) / view.food_price
            factors["job_risk"] = view.personal(-0.5 * cut * view.wage_income_day)
        return factors

    def _cap(self, sim: Simulation, law: Law, biz: Business, price: int) -> int:
        if biz.business_kind != BusinessKind.GROCERY:
            return price
        return min(price, law.params["max_price"])

    def adjust_price(self, sim: Simulation, law: Law, biz: Business, price: int) -> int:
        return self._cap(sim, law, biz, price)

    def on_enact(self, sim: Simulation, inst: Institution, law: Law) -> None:
        for biz in sim.open_businesses:
            new = self._cap(sim, law, biz, biz.price)
            if new != biz.price:
                old, biz.price = biz.price, new
                sim.emit(
                    EventType.PRICE_CHANGED,
                    f"{biz.name} lowered its price from {old} to {new} under the price cap.",
                    [],
                    biz.location_id,
                    data={
                        "business_id": biz.id,
                        "old": old,
                        "new": new,
                        "law_id": law.id,
                        "stock": biz.inventory.get(biz.product, 0),
                    },
                    importance=0.5,
                )


class MinimumWage(RuleType):
    """No business may pay less than this per tick."""

    name = "minimum_wage"
    label = "Minimum wage"
    main_param = "wage_per_tick"

    def title(self, params: Params) -> str:
        return f"Minimum wage of {params['wage_per_tick']} per tick"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return super().belief_text(value)
        return f"the minimum wage is {value} per tick"

    def options(self, view: Outlook) -> list[Params]:
        base = max(1, view.best_known_wage)
        return [{"wage_per_tick": base + step} for step in (1, 3)]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        floor = params["wage_per_tick"]
        p = view.personality
        if view.employed:
            gain = float(max(0, floor - view.own_wage) * view.shift_ticks)
        elif view.sees_openings:
            # A better wage if hired, though fewer may be hired.
            gain = 0.2 * max(0, floor - view.best_known_wage) * view.shift_ticks
        else:
            gain = 0.0  # no job in sight: a higher wage is no use to them
        # Cautious citizens expect a higher wage floor to cost jobs; those
        # looking for work worry about that most, above all when nobody is hiring.
        raise_share = max(0, floor - view.best_known_wage) / max(1, view.best_known_wage)
        prudence = 0.3 + 0.4 * p.conscientiousness + 0.3 * (1 - p.risk_tolerance)
        worry = 0.8 if view.employed else (1.6 if view.sees_openings else 2.4)
        return {
            "own_wage": view.personal(gain),
            "job_risk": -worry * prudence * raise_share,
            "fairness": 0.15 * p.empathy - 0.12 * p.greed,
        }

    def adjust_wage(self, sim: Simulation, law: Law, biz: Business, wage: int) -> int:
        return max(wage, law.params["wage_per_tick"])

    def on_enact(self, sim: Simulation, inst: Institution, law: Law) -> None:
        for biz in sim.open_businesses:
            new = self.adjust_wage(sim, law, biz, biz.wage_per_tick)
            if new != biz.wage_per_tick:
                old, biz.wage_per_tick = biz.wage_per_tick, new
                sim.emit(
                    EventType.WAGE_CHANGED,
                    f"{biz.name} raised wages from {old} to {new} per tick under the minimum wage.",
                    [],
                    biz.location_id,
                    data={"business_id": biz.id, "old": old, "new": new, "law_id": law.id},
                    importance=0.5,
                )


class PoorRelief(RuleType):
    """A daily payment from the treasury to adults with little money, poorest first."""

    name = "poor_relief"
    label = "Poor relief"
    main_param = "amount"

    def title(self, params: Params) -> str:
        return (
            f"Poor relief of {params['amount']} credits a day "
            f"for adults with under {params['threshold']}"
        )

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return super().belief_text(value)
        return f"the council pays {value} credits a day to the poor"

    def options(self, view: Outlook) -> list[Params]:
        day = 3 * view.food_price
        return [{"amount": day * k, "threshold": 3 * day} for k in (1, 2)]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        amount, threshold = params["amount"], params["threshold"]
        if view.balance < threshold:
            gain = float(amount)
        elif view.balance < 2 * threshold:
            gain = 0.3 * amount
        else:
            gain = 0.0
        return {
            "own_relief": view.personal(gain),
            "compassion": compassion(view),
            "funding": funding(view, amount),
            "tax_payer": tax_payer(view),
        }

    def daily(self, sim: Simulation, inst: Institution, law: Law) -> None:
        amount, threshold = law.params["amount"], law.params["threshold"]
        poor = sorted(
            (c for c in sim.alive if c.is_adult and c.balance < threshold),
            key=lambda c: (c.balance, c.id),
        )
        paid_to = 0
        total = 0
        for c in poor:
            give = min(amount, inst.to_spend)
            if give <= 0:
                break
            sim.ledger.transfer(inst.id, c.id, give, "poor_relief", ref=law.id)
            advice.council_dealt(sim, c.id, give)
            law.paid_out += give
            total += give
            paid_to += 1
        sim.civic_stats.aid_paid += total
        sim.civic_stats.aid_today += total
        short = len(poor) - paid_to
        if poor:
            sim.emit(
                EventType.AID_PAID,
                f"{inst.name} paid {total} credits of poor relief to {paid_to} of "
                f"{len(poor)} eligible citizens." + (" The treasury ran out." if short else ""),
                [],
                inst.location_id,
                data={
                    "institution_id": inst.id,
                    "law_id": law.id,
                    "amount": total,
                    "recipients": paid_to,
                    "eligible": len(poor),
                },
                importance=0.45 if short else 0.35,
            )


class FoodAid(RuleType):
    """The treasury buys food from the farm and hands it to citizens without food."""

    name = "food_aid"
    label = "Food aid"
    main_param = "units"

    def title(self, params: Params) -> str:
        return f"Food aid of up to {params['units']} meals a day"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return super().belief_text(value)
        return f"the council hands out up to {value} meals a day"

    def options(self, view: Outlook) -> list[Params]:
        pop = view.population
        return [{"units": max(1, math.ceil(pop / k))} for k in (6, 3)]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        gain = 0.7 * view.food_price if view.lacks_food or view.money_need > 0.6 else 0.0
        cost = params["units"] * view.food_price // 2
        return {
            "own_meals": view.personal(gain),
            "compassion": compassion(view),
            "funding": funding(view, cost),
            "tax_payer": tax_payer(view),
        }

    def daily(self, sim: Simulation, inst: Institution, law: Law) -> None:
        hungry = sorted(
            (c for c in sim.alive if c.food == 0),
            key=lambda c: (-round(c.needs.hunger, 3), c.id),
        )
        want = min(law.params["units"], len(hungry)) - inst.inventory.get(FOOD, 0)
        spent = 0
        # Buy from the farm at its wholesale price; failing that, from the grocery.
        for seller in (
            sim.first_business(BusinessKind.FARM),
            sim.first_business(BusinessKind.GROCERY),
        ):
            affordable = inst.to_spend // max(1, seller.price)
            qty = min(want, affordable, seller.inventory.get(FOOD, 0))
            if qty <= 0:
                continue
            cost = sim.ledger.trade(
                inst.id, seller.id, FOOD, qty, seller.price, "food_aid_purchase"
            )
            seller.today.revenue += cost
            seller.today.units_sold += qty
            spent += cost
            want -= qty
        law.paid_out += spent
        sim.civic_stats.aid_paid += spent
        sim.civic_stats.aid_today += spent
        given = 0
        for c in hungry:
            if inst.inventory.get(FOOD, 0) <= 0:
                break
            sim.ledger.move_resource(inst.id, c.id, FOOD, 1, "food_aid", ref=law.id)
            advice.fed_by_council(sim, c)
            given += 1
        sim.civic_stats.food_aid_units += given
        if hungry:
            sim.emit(
                EventType.AID_PAID,
                f"{inst.name} handed out {given} meal{'s' if given != 1 else ''} of food aid "
                f"to {len(hungry)} citizens without food.",
                [],
                inst.location_id,
                data={
                    "institution_id": inst.id,
                    "law_id": law.id,
                    "units": given,
                    "eligible": len(hungry),
                    "amount": spent,
                },
                importance=0.4,
            )


REGISTRY: dict[str, RuleType] = {}


def register_rule(rule: RuleType) -> None:
    REGISTRY[rule.name] = rule


for _rule in (FoodTax(), IncomeTax(), PriceCap(), MinimumWage(), PoorRelief(), FoodAid()):
    register_rule(_rule)


# -- market hooks (called by economy/market.py) -----------------------------------


def _active_laws(sim: Simulation) -> list[Law]:
    if not sim.cfg.institutions.enabled:
        return []
    return [law for inst in sim.state.institutions for law in inst.laws]


def adjust_price(sim: Simulation, biz: Business, price: int) -> int:
    """The price a business may charge after the laws in force."""
    for law in _active_laws(sim):
        price = REGISTRY[law.rule_type].adjust_price(sim, law, biz, price)
    return price


def adjust_wage(sim: Simulation, biz: Business, wage: int) -> int:
    """The wage a business must pay at least, after the laws in force."""
    for law in _active_laws(sim):
        wage = REGISTRY[law.rule_type].adjust_wage(sim, law, biz, wage)
    return wage
