"""Deals a citizen can propose in conversation, and how the other side weighs them.

The engine lists the offers a speaker may make (with fixed terms: who gives
what, when and where), and a speaker, rule-based or model-voiced, may pick
one as a `propose` move. The person addressed answers on their next line
with `accept` or `decline`. Only an accepted offer becomes an agreement, and
only if the immediate parts can be handed over then.

Offers (all between adults, one per pair per conversation):

- **trade**: buy one portion of food now for credits now;
- **credit**: take one portion of food now, pay for it at the handover;
- **service**: be paid now, bring portions of food to the handover;
- **promise**: someone asked for food the speaker cannot spare now: bring a
  portion to the handover;
- **meeting**: meet a friend at the park in the handover window.

Prices come from the speaker's own belief about the grocery price.
Formulas are in docs/SIMULATION_RULES.md §12.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.agents.insight_choices import advice_on, leanings, word_weight
from republic.agents.knowledge import believed_food_price, expected_wage, money_need
from republic.agents.perception import visibly_starving
from republic.agents.social import willingness
from republic.agreements.keeping import (
    handover_window,
    is_immune,
    when_text,
)
from republic.agreements.models import CREDITS, AgreementKind, Term, TermKind
from republic.economy.ledger import FOOD
from republic.world.grid import LocationKind

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation


@dataclass
class Offer:
    id: str
    kind: AgreementKind
    proposer_id: str
    responder_id: str
    terms: list[Term]
    # Written by the engine: the deal from the proposer's side and the responder's.
    pitch: str
    summary: str
    line: str = ""  # what the rule-based speaker says when proposing it
    weight: float = 0.0  # how strongly the rule-based speaker is drawn to propose it
    tags: list[str] = field(default_factory=list)


def _term(
    kind: TermKind,
    from_id: str,
    to_id: str,
    *,
    resource: str | None = None,
    quantity: int = 0,
    location_id: str | None = None,
    window: tuple[int, int] | None = None,
    now: int = 0,
) -> Term:
    start, end = window if window is not None else (now, now)
    return Term(
        id="",
        kind=kind,
        from_id=from_id,
        to_id=to_id,
        resource=resource,
        quantity=quantity,
        location_id=location_id,
        window_start=start,
        window_end=end,
    )


def _portions(n: int) -> str:
    return f"{n} {'portion' if n == 1 else 'portions'} of food"


def offers_for(
    sim: Simulation,
    c: Citizen,
    present: list[str],
    food: int,
    money: int,
    asked_by: dict[str, str],
    excluded: list[str],
    next_id: int,
) -> list[Offer]:
    """Offers `c` may propose now to someone present (not in `excluded`).

    Food and money are the speaker's running holdings in this conversation.
    `asked_by` maps requester to the person they asked."""

    if not sim.cfg.agreements.enabled or not c.is_adult:
        return []
    cfg = sim.cfg.agreements
    p = c.personality
    tick = sim.clock.tick
    price = believed_food_price(sim, c)
    window = handover_window(sim)
    when = when_text(sim, window[0])
    square = sim.first_location_id(LocationKind.SQUARE.value)
    park = sim.first_location_id(LocationKind.PARK.value)
    hunger = c.needs.hunger
    # Only someone short of food tries to buy or borrow it.
    urgency = max(0.0, (hunger - 40.0) / 60.0) + (0.5 if food == 0 else 0.0) if food <= 1 else 0.0
    mneed = money_need(sim, c)
    out: list[Offer] = []

    def add(
        kind: AgreementKind,
        other: Citizen,
        terms: list[Term],
        pitch: str,
        summary: str,
        line: str,
        w: float,
    ) -> None:
        if w <= 0.0:
            return
        out.append(
            Offer(
                id=f"o{next_id + len(out)}",
                kind=kind,
                proposer_id=c.id,
                responder_id=other.id,
                terms=terms,
                pitch=pitch,
                summary=summary,
                line=line,
                weight=w,
            )
        )

    # One open agreement of a kind per pair: no second deal on top of the first.
    open_kinds: dict[str, list[AgreementKind]] = {}
    for ag in sim.state.agreements.agreements:
        if ag.open and c.id in ag.parties:
            for pid in ag.parties:
                if pid != c.id:
                    open_kinds.setdefault(pid, []).append(ag.kind)
    for oid in present:
        if oid == c.id or oid in excluded:
            continue
        o = sim.citizens[oid]
        if not o.is_adult:
            continue
        busy = open_kinds.get(oid, [])
        rel = c.relationships.get(oid)
        name = o.first_name
        # Buying or borrowing food when hungry.
        spot = max(1, round(price * cfg.spot_price_factor))
        if urgency > 0.0 and money >= spot:
            add(
                AgreementKind.TRADE,
                o,
                [
                    _term(TermKind.DELIVER, oid, c.id, resource=FOOD, quantity=1, now=tick),
                    _term(TermKind.DELIVER, c.id, oid, resource=CREDITS, quantity=spot, now=tick),
                ],
                f"Offer to buy one portion of food from {name} for {spot} credits, now",
                f"{c.first_name} buys one portion of food from {name} for {spot} credits",
                f"{name}, would you sell me a portion of food for {spot} credits?",
                2.5 * urgency,
            )
        elif urgency > 0.0 and AgreementKind.CREDIT not in busy:
            owe = max(1, round(price * cfg.credit_price_factor))
            # An honest citizen hesitates to borrow what they cannot expect to
            # repay (savings plus a day's wages, if they have a job).
            employer = sim.businesses.get(c.employer_id) if c.employer_id else None
            wages = (
                expected_wage(sim, c, employer.id)
                * (employer.shift_end_minute - employer.shift_start_minute)
                // sim.clock.tick_minutes
                if employer is not None
                else 0
            )
            ability = min(1.0, (money + wages) / owe)
            add(
                AgreementKind.CREDIT,
                o,
                [
                    _term(TermKind.DELIVER, oid, c.id, resource=FOOD, quantity=1, now=tick),
                    _term(
                        TermKind.DELIVER,
                        c.id,
                        oid,
                        resource=CREDITS,
                        quantity=owe,
                        location_id=square,
                        window=window,
                    ),
                ],
                f"Ask {name} for one portion of food now and promise to pay {owe} credits "
                f"at the square {when}",
                f"{name} gives {c.first_name} one portion of food now; {c.first_name} pays "
                f"{owe} credits at the square {when}",
                f"{name}, could you spare a portion of food? I'll pay you {owe} credits "
                f"at the square {when}.",
                1.8
                * urgency
                * (0.6 + 0.4 * p.risk_tolerance)
                * (1.0 - 0.7 * p.honesty * (1.0 - ability)),
            )
        # A promise instead of food the speaker cannot spare now.
        if asked_by.get(oid) == c.id and food < 1 and AgreementKind.PROMISE not in busy:
            add(
                AgreementKind.PROMISE,
                o,
                [
                    _term(
                        TermKind.DELIVER,
                        c.id,
                        oid,
                        resource=FOOD,
                        quantity=1,
                        location_id=square,
                        window=window,
                    )
                ],
                f"Promise {name} one portion of food at the square {when}",
                f"{c.first_name} brings {name} one portion of food at the square {when}",
                f"I can't spare any now, {name}, but I'll bring you a portion at the square "
                f"{when}.",
                1.5 * max(0.0, willingness(c, oid)) + 0.6 * (1.0 - p.honesty) * p.agreeableness,
            )
        # Selling a service: paid now, food brought later.
        qty = cfg.service_food_quantity
        fee = max(1, round(price * cfg.service_price_factor * qty))
        if (
            mneed >= 0.3
            and food < qty  # they would have to go and get it
            and rel is not None
            and rel.familiarity > 0.0
            and AgreementKind.SERVICE not in busy
        ):
            # Greedy, dishonest citizens are drawn to taking money up front, and
            # more so when broken promises cannot hurt their standing.
            con = 0.6 * (1.0 - p.honesty) * p.greed + (
                0.3 * p.greed if is_immune(sim, c.id) else 0.0
            )
            add(
                AgreementKind.SERVICE,
                o,
                [
                    _term(TermKind.DELIVER, oid, c.id, resource=CREDITS, quantity=fee, now=tick),
                    _term(
                        TermKind.DELIVER,
                        c.id,
                        oid,
                        resource=FOOD,
                        quantity=qty,
                        location_id=square,
                        window=window,
                    ),
                ],
                f"Offer {name} to bring them {_portions(qty)} at the square {when} if they "
                f"pay you {fee} credits now",
                f"{name} pays {c.first_name} {fee} credits now; {c.first_name} brings "
                f"{_portions(qty)} at the square {when}",
                f"{name}, pay me {fee} credits now and I'll bring you {_portions(qty)} at the "
                f"square {when}.",
                0.5 * mneed * (0.5 + p.ambition) * (0.7 + con),
            )
        # Meeting a friend.
        if (
            rel is not None
            and rel.affinity >= 0.25
            and rel.familiarity >= 0.15
            and AgreementKind.MEETING not in busy
        ):
            add(
                AgreementKind.MEETING,
                o,
                [
                    _term(TermKind.ATTEND, c.id, oid, location_id=park, window=window),
                    _term(TermKind.ATTEND, oid, c.id, location_id=park, window=window),
                ],
                f"Suggest meeting {name} at the park {when}",
                f"{c.first_name} and {name} meet at the park {when}",
                f"{name}, let's meet at the park {when}.",
                0.15 * rel.affinity * (0.5 + p.extraversion),
            )
    out.sort(key=lambda o: (-o.weight, o.id))
    return out[:3]


# -- the other side ---------------------------------------------------------------


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-z))


def accept_probability(sim: Simulation, r: Citizen, offer: Offer, food: int, money: int) -> float:
    """How likely the responder is to accept, from their own point of view:
    what they gain and give up (deferred gains discounted by their trust in
    the proposer), how they feel about the proposer, and kindness when the
    proposer is hungry."""

    p = r.personality
    rel = r.relationships.get(offer.proposer_id)
    affinity = rel.affinity if rel is not None else 0.0
    trust = rel.trust if rel is not None else 0.5
    if offer.kind == AgreementKind.MEETING:
        z = 1.2 * affinity + 0.5 * p.extraversion + 0.6 * r.needs.social / 100.0 - 0.5
        return max(0.02, min(0.98, _sigmoid(z)))
    price = believed_food_price(sim, r)
    h = r.needs.hunger / 100.0
    mneed = money_need(sim, r)
    held = food
    gain = 0.0
    cost = 0.0
    # What they learned about people's word (agents/advice.py; 1 without it).
    counts_on = 1.0
    if advice_on(sim.cfg.advice, sim.cfg.reflection) and sim.cfg.advice.word:
        known = leanings(r.insights, sim.cfg.reflection)
        counts_on = word_weight(known, sim.cfg.reflection, offer.proposer_id)
    for t in offer.terms:
        if t.to_id == r.id:
            if t.resource == CREDITS:
                v = float(t.quantity)
            else:
                v = t.quantity * price * (0.6 + 0.8 * h) * (1.4 if held == 0 else 1.0)
            if not t.immediate:
                v *= trust * (0.7 + 0.3 * p.risk_tolerance) * counts_on
            gain += v
        elif t.from_id == r.id:
            if t.immediate:
                have = money if t.resource == CREDITS else held
                if have < t.quantity:
                    return 0.0  # they cannot hand it over
            if t.resource == CREDITS:
                v = t.quantity * (1.0 + 0.6 * mneed)
            else:
                left = held - t.quantity
                scarcity = 1.6 if left < 2 else 1.0 if left < 5 else 0.8
                v = t.quantity * price * (0.6 + 0.8 * h) * scarcity
            if not t.immediate:
                # Their own promise: a dishonest citizen counts it as cheap.
                v *= 0.3 + 0.7 * p.honesty
            cost += v
    x = (gain - cost) / price
    helps_hungry = offer.kind in (AgreementKind.TRADE, AgreementKind.CREDIT)
    kindness = (
        0.5 * p.empathy
        if helps_hungry and visibly_starving(sim.citizens[offer.proposer_id])
        else 0.0
    )
    z = 2.5 * x + 0.4 * affinity + kindness - 0.2
    return max(0.02, min(0.98, _sigmoid(z)))
