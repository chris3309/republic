"""Where someone's money came from and where it went, from the ledger.

Every credit moves through `economy/ledger.py`, so the trail adds up exactly:
what came in minus what went out is what they have now.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from republic.economy.ledger import GENESIS
from republic.persistence.repository import DaySum
from republic.story.facts import StoryFacts
from republic.story.models import DayBalance, MoneyFlow, MoneyParty, MoneyTrail

MAX_PARTIES = 3
MAX_POINTS = 200  # of the savings curve

# The ledger's reasons in plain words. A reason not listed here is shown as it is.
CAME_FROM = {
    "initial_endowment": "Savings they arrived with",
    "brought_to_town": "Money they brought to town",
    "wage": "Wages",
    "wage_arrears": "Wages paid late",
    "owner_draw": "Profit from their business",
    "liquidation": "What was left of a closed business",
    "rent": "Rent from tenants",
    "house_purchase": "Selling a house",
    "inheritance": "Inheritance",
    "poor_relief": "Poor relief",
    "deal": "Deals with others",
    "redistribution": "A redistribution of money",
    "theft": "Stolen from others",
    "theft_fine": "Fines from people held to have robbed them",
    "guard_wage": "Pay as a town guard",
}
WENT_TO = {
    "retail": "Food from shops",
    "rent": "Rent",
    "house_purchase": "Buying a house",
    "income_tax": "Income tax",
    "founding_capital": "Starting a business",
    "owner_investment": "Put into their business",
    "construction": "Building their premises",
    "inheritance": "Left to their heirs",
    "deal": "Deals with others",
    "redistribution": "A redistribution of money",
    "theft": "Stolen from them",
    "theft_fine": "Fines for theft",
    "jail_food": "Meals in jail",
}


def money_trail(
    facts: StoryFacts, sums: Iterable[DaySum], name_of: Callable[[str], str]
) -> MoneyTrail:
    flows: dict[tuple[bool, str], list[DaySum]] = {}
    by_day: dict[int, int] = {}
    for s in sums:
        flows.setdefault((s.incoming, s.reason), []).append(s)
        by_day[s.day] = by_day.get(s.day, 0) + (s.amount if s.incoming else -s.amount)
    came = [_flow(rows, CAME_FROM, name_of) for (incoming, _), rows in flows.items() if incoming]
    went = [_flow(rows, WENT_TO, name_of) for (incoming, _), rows in flows.items() if not incoming]
    for side in (came, went):
        side.sort(key=lambda f: (-f.amount, f.reason))
    total_in, total_out = sum(f.amount for f in came), sum(f.amount for f in went)
    before = facts.balance - (total_in - total_out)
    return MoneyTrail(
        balance=facts.balance,
        total_in=total_in,
        total_out=total_out,
        before=before,
        came_from=came,
        went_to=went,
        savings=_savings(facts, by_day, before),
    )


def _flow(rows: list[DaySum], labels: dict[str, str], name_of: Callable[[str], str]) -> MoneyFlow:
    reason = rows[0].reason
    parties: dict[str, int] = {}
    for r in rows:
        if r.other_id != GENESIS:
            parties[r.other_id] = parties.get(r.other_id, 0) + r.amount
    most = sorted(parties.items(), key=lambda p: (-p[1], p[0]))[:MAX_PARTIES]
    return MoneyFlow(
        reason=reason,
        label=labels.get(reason, reason.replace("_", " ").capitalize()),
        amount=sum(r.amount for r in rows),
        times=sum(r.times for r in rows),
        first_day=min(r.day for r in rows) + 1,
        last_day=max(r.day for r in rows) + 1,
        parties=[MoneyParty(id=i, name=name_of(i), amount=n) for i, n in most],
    )


def _savings(facts: StoryFacts, by_day: dict[int, int], before: int) -> list[DayBalance]:
    """What they had at the end of each day, thinned out for a long life. It ends
    with their death, or when their estate has been settled."""
    if not by_day:
        return []
    end = facts.as_of_tick - 1 if facts.died_tick is None else facts.died_tick
    last = max(max(by_day), max(0, end) // facts.ticks_per_day)
    balance, points = before, []
    for day in range(min(by_day), last + 1):
        balance += by_day.get(day, 0)
        points.append(DayBalance(day=day + 1, balance=balance))
    step = -(-len(points) // MAX_POINTS)  # rounds up
    # Counted from the end, so that the latest day is always there.
    return points[::-1][::step][::-1]


def between_people(sums: Iterable[DaySum]) -> dict[str, tuple[int, int]]:
    """Per other party: what they gave this citizen, and what they got."""
    found: dict[str, tuple[int, int]] = {}
    for s in sums:
        got, gave = found.get(s.other_id, (0, 0))
        found[s.other_id] = (got + s.amount, gave) if s.incoming else (got, gave + s.amount)
    return found
