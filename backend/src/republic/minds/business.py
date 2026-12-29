"""Model minds on starting a business and on what to charge."""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.economy import founding, market, ownership
from republic.economy.business import Business, BusinessKind
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)
from republic.minds.words import Words, considerations, count

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

SITES = 2  # places offered

A_BUSINESS = {
    BusinessKind.GROCERY: "a grocery",
    BusinessKind.FARM: "a market garden that grows food",
    BusinessKind.WORKSHOP: "a workshop that makes building materials",
}
VENTURE: Words = {
    "savings": ("You have more money than it takes.", ""),
    "unemployed": ("You have no job.", ""),
    "secure_job": ("", "You would give up a job that pays."),
    "opportunity": ("The town could use another business like this.", ""),
    "skill": ("You are good at this kind of work.", "You know little about this kind of work."),
    "past_failures": ("", "A business of yours has failed before."),
    "children": ("", "You have children who depend on you."),
    "hunger": ("", "You are too hungry to think far ahead."),
    "health": ("", "Your health is poor."),
}


def _ask_venture(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    decision = c.venture_decision
    if decision is None:
        return None
    options = [Option(founding.NO_VENTURE, "no, not today")]
    for site in founding.nearest_sites(sim, c, SITES):
        for _, kind, need in founding.affordable(sim, c, site):
            options.append(
                Option(
                    f"{kind.value}:{site.id}",
                    f"open {A_BUSINESS[kind]} at {site.name} (you need {need} credits)",
                )
            )
    return Question(
        text="Do you start a business of your own today?",
        options=options,
        considerations=considerations(decision.factors, VENTURE),
    )


def _decide_venture(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    return founding.made_up_mind(sim, c, verdict.choice, verdict.by)


register(
    DecisionKind(
        "venture", "Starting a business", Priority.LIFE, 1, 20, _ask_venture, _decide_venture
    )
)


# -- prices ------------------------------------------------------------------------


def _business(sim: Simulation, c: Citizen, data: Data) -> Business | None:
    biz = sim.businesses.get(str(data["business"]))
    if biz is None or biz.owner_id != c.id or biz not in sim.open_businesses:
        return None
    return biz


def _ask_pricing(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    biz = _business(sim, c, data)
    if biz is None:
        return None
    options = ownership.pricing_options(sim, biz, c)
    y = biz.yesterday
    stock = biz.inventory.get(biz.product, 0)
    target = market.target_stock(sim, biz)
    rival = ownership.competitor_price(sim, biz, c)
    ratio = stock / target if target > 0 else 1.0
    thoughts = [
        "You are running out of stock."
        if ratio < 0.5
        else "You have far more stock than you sell."
        if ratio > 1.5
        else "Your stock is about right."
    ]
    if y.units_sold > 1.2 * biz.demand_ema:
        thoughts.append("You sold more than usual yesterday.")
    elif y.units_sold < 0.8 * biz.demand_ema:
        thoughts.append("You sold less than usual yesterday.")
    if y.revenue < y.wages_paid + y.purchases:
        thoughts.append("You lost money yesterday.")
    if rival is not None:
        dearer = (
            "more than" if biz.price > rival else "less than" if biz.price < rival else "as much as"
        )
        thoughts.append(f"You charge {dearer} the cheapest other seller you know of.")
    words = {
        "hold": "keep it",
        "raise": "raise it",
        "cut": "lower it",
        "undercut": "beat the others",
    }
    return Question(
        text=f"What do you do about the price at {biz.name}?",
        options=[
            Option(name, f"{words[name]} ({price} credits)") for name, (price, _) in options.items()
        ],
        facts=[
            f"You charge {count(biz.price, 'credit')}, sold {y.units_sold} yesterday and "
            f"have {stock} in stock."
        ],
        considerations=thoughts,
    )


def _decide_pricing(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    biz = _business(sim, c, data)
    return biz is not None and ownership.set_price(sim, biz, verdict.choice, verdict.by)


register(
    DecisionKind("pricing", "Setting a price", Priority.LIFE, 3, 10, _ask_pricing, _decide_pricing)
)
