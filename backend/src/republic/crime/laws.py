"""Laws against theft that a council can pass (see institutions/rules.py for
how laws work): fines, jail, death, town guards, leniency for the hungry,
and whether old convictions count towards the death penalty.

They are only on the table in towns where people can steal
(`crime.enabled`), and jail and the death penalty only where the town allows
them (`crime.jail`, `crime.executions`). What the engine does with them is in
crime/justice.py, crime/sentences.py and crime/guards.py.
Support comes from what a citizen lost and heard of (`Outlook.worry`), and
thieves think twice about it.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.knowledge import MEALS_PER_DAY
from republic.crime import guards, lawbook
from republic.institutions.models import Institution, Law
from republic.institutions.rules import (
    Factors,
    Outlook,
    Params,
    RuleType,
    compassion,
    funding,
    register_rule,
    tax_payer,
)

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

# In the order they are considered. A town without jail and executions must
# not notice that they exist, so they come last.
CRIME_LAWS = (
    lawbook.FINE_LAW,
    lawbook.GUARD_LAW,
    lawbook.MERCY_LAW,
    lawbook.JAIL_LAW,
    lawbook.DEATH_LAW,
    lawbook.RECORD_LAW,
)


def crime_laws(sim: Simulation) -> list[str]:
    """What a council in this town can pass against theft."""
    return [kind for kind in CRIME_LAWS if lawbook.allowed(sim, kind)]


class TheftFine(RuleType):
    """People held to have stolen pay a fine, to the victim or the treasury."""

    name = "theft_fine"
    label = "Fine for theft"
    main_param = "amount"

    def title(self, params: Params) -> str:
        to = "the victim" if params.get("to_victim", 0) else "the treasury"
        return f"Fine of {params['amount']} credits for theft, paid to {to}"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return "theft is no longer fined"
        return f"thieves are fined {value} credits"

    def options(self, view: Outlook) -> list[Params]:
        day = MEALS_PER_DAY * view.food_price
        return [{"amount": day * k, "to_victim": to} for k in (2, 5) for to in (1, 0)]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        p = view.personality
        # 0..1: how hard the fine would hit an ordinary person.
        harsh = min(1.0, params["amount"] / (8 * MEALS_PER_DAY * view.food_price))
        return {
            "safety": 0.8 * view.worry * (0.5 + 0.5 * harsh),
            "order": 0.1 * p.conscientiousness - 0.12,
            "severity": 0.3 * harsh * (p.aggressiveness - p.empathy),
            "own_thefts": -0.35 * min(3, view.own_thefts) * (0.5 + harsh),
            "redress": 0.1 * min(2, view.robbed) if params.get("to_victim", 0) else 0.0,
            "treasury": 0.0 if params.get("to_victim", 0) else 0.05 * view.believes_spending,
        }


class Jail(RuleType):
    """People held to have stolen go to jail."""

    name = "theft_jail"
    label = "Jail for theft"
    main_param = "days"

    def title(self, params: Params) -> str:
        return f"Jail sentence of {params['days']} days for theft"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return "thieves no longer go to jail"
        return f"thieves go to jail for {value} days"

    def options(self, view: Outlook) -> list[Params]:
        return [{"days": days} for days in (2, 5)]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        p = view.personality
        harsh = min(1.0, params["days"] / 7)  # 0..1
        return {
            "safety": 0.7 * view.worry * (0.5 + 0.5 * harsh),
            "order": 0.1 * p.conscientiousness - 0.15,
            "severity": harsh * (0.4 * p.aggressiveness - 0.6 * p.empathy - 0.1),
            "own_thefts": -0.4 * min(3, view.own_thefts) * (0.5 + harsh),
            "own_people": -0.6 * view.dear_ones_jailed,
            "funding": 0.5 * funding(view, MEALS_PER_DAY * view.food_price),
        }


class DeathPenalty(RuleType):
    """People held to have stolen that many times are executed."""

    name = "theft_death"
    label = "Death penalty for theft"
    main_param = "after"

    def title(self, params: Params) -> str:
        n = params["after"]
        return f"Death penalty for {'theft' if n == 1 else f'a {lawbook.ordinal(n)} theft'}"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return "thieves are no longer put to death"
        if value == 1:
            return "thieves are put to death"
        return f"thieves are put to death the {lawbook.ordinal(value)} time"

    def options(self, view: Outlook) -> list[Params]:
        return [{"after": n} for n in (3, 1)]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        p = view.personality
        # Putting only repeated thieves to death (1/3) deters less than doing it
        # the first time (1), but is a good deal easier to agree to.
        first = 1 / params["after"]
        harsh = 0.4 + 0.6 * first
        return {
            "safety": view.worry * (0.5 + 0.5 * first),
            "severity": 0.5 * harsh * p.aggressiveness,
            "mercy": -harsh * (0.3 + 1.1 * p.empathy + 0.3 * p.agreeableness),
            "own_thefts": -0.6 * min(3, view.own_thefts) * harsh,
            "own_people": -1.2 * view.dear_ones_executed,
        }


class OldConvictions(RuleType):
    """Thefts from before the death penalty count towards it."""

    name = "old_convictions"
    label = "Counting of old convictions"
    main_param = "count"

    def title(self, params: Params) -> str:
        return "Convictions from before the death penalty count towards it"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return "old convictions no longer count towards the death penalty"
        return "old convictions count towards the death penalty"

    def options(self, view: Outlook) -> list[Params]:
        # Only where it takes more than one theft is there anything to count.
        return [{"count": 1}] if view.believed_laws.get(lawbook.DEATH_LAW, 0) > 1 else []

    def appraise(self, view: Outlook, params: Params) -> Factors:
        p = view.personality
        return {
            "safety": 0.5 * view.worry,
            "order": 0.1 * p.conscientiousness - 0.15,
            "severity": 0.3 * p.aggressiveness - 0.4 * p.empathy,
            "own_thefts": -0.4 * min(3, view.own_thefts),
        }


class Guards(RuleType):
    """The council pays people out of work to keep watch over the town."""

    name = "guards"
    label = "Town guards"
    main_param = "count"

    def title(self, params: Params) -> str:
        n = params["count"]
        return (
            f"{n} town guard{'' if n == 1 else 's'} at {params['wage_per_tick']} credits per tick"
        )

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return "the council no longer pays town guards"
        return f"the council pays for {value} town guard{'' if value == 1 else 's'}"

    def options(self, view: Outlook) -> list[Params]:
        wage = max(1, view.best_known_wage)
        most = 1 + view.population // 25
        return [{"count": n, "wage_per_tick": wage} for n in dict.fromkeys((1, most))]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        p = view.personality
        count = params["count"]
        cost = count * params.get("wage_per_tick", view.best_known_wage) * view.shift_ticks
        wants_job = not view.employed and view.money_need > 0.5
        return {
            "safety": 0.7 * view.worry * (0.8 + 0.2 * min(2, count)),
            "order": 0.15 * p.conscientiousness - 0.2 * count,
            "own_thefts": -0.3 * min(3, view.own_thefts),
            "own_job": 0.2 if wants_job else 0.0,
            "funding": funding(view, cost),
            "tax_payer": tax_payer(view),
        }

    def daily(self, sim: Simulation, inst: Institution, law: Law) -> None:
        guards.keep_guards(sim, inst, law)


class Leniency(RuleType):
    """People who stole when they were very hungry are not punished."""

    name = "leniency"
    label = "Leniency for the hungry"
    main_param = "hunger"

    def title(self, params: Params) -> str:
        what = "punishment" if params.get("any", 0) else "fine"
        return f"No {what} for theft by people with hunger of {params['hunger']} or more"

    def belief_text(self, value: int) -> str:
        if value <= 0:
            return "the hungry are fined for theft like anyone else"
        return "people who steal because they are starving are let off"

    def options(self, view: Outlook) -> list[Params]:
        # There is nothing to be let off from without a punishment.
        if not any(kind in view.believed_laws for kind in lawbook.PUNISHMENTS):
            return []
        # Where there is more than fines, the law says so. It means the same.
        more = {"any": 1} if view.harsher_laws else {}
        return [{"hunger": h, **more} for h in (60, 80)]

    def appraise(self, view: Outlook, params: Params) -> Factors:
        width = (100 - params["hunger"]) / 40  # how many it would cover
        in_need = view.lacks_food and view.money_need > 0.6
        return {
            "compassion": 1.2 * compassion(view) + 0.05,
            "own_hunger": 0.4 if in_need else 0.0,
            "own_thefts": 0.15 * min(3, view.own_thefts) * (1.0 if in_need else 0.3),
            "victims": -0.35 * width * view.worry,
        }


for _rule in (TheftFine(), Jail(), DeathPenalty(), OldConvictions(), Guards(), Leniency()):
    register_rule(_rule)
