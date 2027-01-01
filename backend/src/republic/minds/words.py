"""Plain sentences about a citizen, for the questions put to a model mind.

The engine's decisions rest on named factors with numbers. A small model does
better with "money is tight" than with `money_need: 0.83`, so each decision
kind has a table from its factors to sentences, one for a factor that speaks
for the decision and one for a factor that speaks against it. Factor names
never reach a prompt.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, Personality
from republic.agents.insight_choices import clearest
from republic.agents.knowledge import expected_daily_food_cost
from republic.crime.record import guard_post, sentence_of
from republic.demographics.care import dependants
from republic.housing.registry import housing_on, sleeps_rough

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

# A factor's sentence when it speaks for the decision, and when it speaks against.
Words = Mapping[str, tuple[str, str]]

# Factors any decision can have.
COMMON: Words = {
    "goal_build_savings": (
        "It would help you to build up savings.",
        "You are trying to save, and this costs money.",
    ),
    "goal_own_home": (
        "It would bring you closer to a home of your own.",
        "You are saving for a home of your own, and this would set you back.",
    ),
    "goal_start_business": (
        "It would bring you closer to a business of your own.",
        "You are saving for a business of your own, and this would set you back.",
    ),
}
SMALL = 0.05  # a factor weaker than this is not worth a sentence

_TRAITS: dict[str, tuple[str, str]] = {
    "openness": ("open to new things", "set in your ways"),
    "conscientiousness": ("careful and organised", "careless"),
    "extraversion": ("outgoing", "reserved"),
    "agreeableness": ("easygoing", "stubborn"),
    "neuroticism": ("quick to worry", "calm"),
    "ambition": ("ambitious", "without much ambition"),
    "risk_tolerance": ("a risk taker", "cautious"),
    "honesty": ("honest", "not very honest"),
    "empathy": ("caring", "not very caring"),
    "patience": ("patient", "impatient"),
    "greed": ("greedy", "generous"),
    "curiosity": ("curious", "not very curious"),
    "loyalty": ("loyal", "not very loyal"),
    "aggressiveness": ("hot-tempered", "gentle"),
    "status_desire": ("keen on what others think of you", "indifferent to what others think"),
}


def listed(items: list[str]) -> str:
    """ "a", "a and b", "a, b and c"."""
    if len(items) < 2:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def count(n: int, thing: str) -> str:
    return f"{n} {thing}{'' if n == 1 else 's'}"


def temperament(p: Personality, most: int = 4) -> str:
    """Their most marked traits, e.g. "ambitious, outgoing and impatient"."""
    traits = sorted(_TRAITS, key=lambda t: (-abs(getattr(p, t) - 0.5), t))[:most]
    marked = [t for t in traits if abs(getattr(p, t) - 0.5) >= 0.12]
    if not marked:
        return "even-tempered"
    return listed([_TRAITS[t][0 if getattr(p, t) > 0.5 else 1] for t in marked])


def food_days(sim: Simulation, c: Citizen) -> float:
    """How many days of food their money buys, at prices they know of."""
    return c.balance / expected_daily_food_cost(sim, c)


def occupation(sim: Simulation, c: Citizen) -> str:
    employer = sim.businesses.get(c.employer_id) if c.employer_id else None
    if employer is None:
        return "a town guard" if guard_post(sim, c) is not None else "out of work"
    return ("the owner of " if employer.owner_id == c.id else "working at ") + employer.name


def _when(sim: Simulation, tick: int) -> str:
    return f"{sim.clock.time_at(tick):%H:%M} on day {tick // sim.clock.ticks_per_day + 1}"


def about(sim: Simulation, c: Citizen) -> list[str]:
    """Who they are and how they are doing. The same for every kind of question."""
    kids = len(dependants(sim, c))
    family = []
    if c.partner_id is not None:
        family.append(f"You live with your partner, {sim.name_of(c.partner_id)}.")
    if kids:
        family.append(
            f"You have {count(kids, 'child') if kids == 1 else f'{kids} children'} to feed."
        )
    expecting = _expecting(sim, c)
    if expecting is not None:
        family.append(expecting)
    days = food_days(sim, c)
    enough = "less than a day" if days < 1 else f"about {count(round(days), 'day')}"
    portions = count(c.food, "portion")
    who = f"a {c.age}-year-old {c.sex.noun(c.is_adult)}"
    lines = [
        f"You are {c.name}, {who}, {occupation(sim, c)}. You are {temperament(c.personality)}.",
        f"It is {sim.clock.now:%H:%M} on day {sim.clock.day + 1}. "
        f"You have {count(c.balance, 'credit')} ({enough} of food) and {portions} of food.",
        " ".join([f"You are {feeling(c)}.", *family]),
    ]
    held = sentence_of(sim, c)
    if held is not None and held.to_die:
        lines.append(f"You are in jail, to be executed at {_when(sim, held.until_tick)}.")
    elif held is not None:
        lines.append(f"You are in jail until {_when(sim, held.until_tick)}.")
    if c.illness is not None:
        days = (sim.clock.tick - c.illness.since_tick) / sim.clock.ticks_per_day
        since = "since today" if days < 1 else f"for {count(round(days), 'day')}"
        lines.append(
            f"You have been ill {since}. Rest makes it milder, and people near you can catch it."
        )
    learned = clearest(c.insights, sim.cfg.reflection, most=2)
    if learned:
        lines.append("Life has taught you: " + " ".join(learned))
    return lines


def _expecting(sim: Simulation, c: Citizen) -> str | None:
    """Whether they or their partner are expecting a child, in their words."""
    from republic.demographics.births import mother_of  # avoid an import cycle

    for preg in sim.state.pregnancies:
        if c.id not in preg.parent_ids:
            continue
        if mother_of(sim, preg).id == c.id:
            return "You are expecting a child."
        return "Your partner is expecting your child."
    return None


def feeling(c: Citizen) -> str:
    n = c.needs
    parts = []
    if c.illness is not None:
        parts.append("ill")
    if n.hunger >= 80:
        parts.append("starving")
    elif n.hunger >= 55:
        parts.append("hungry")
    if n.energy < 35:
        parts.append("tired")
    if n.health < 50 and c.illness is None:
        parts.append("unwell")
    if n.social >= 65:
        parts.append("lonely")
    mood = c.emotion.valence
    if mood <= -0.35:
        parts.append("unhappy")
    elif mood >= 0.35 or not parts:
        parts.append("in good spirits" if mood >= 0.35 else "doing all right")
    return listed(parts)


def coarse(sim: Simulation, c: Citizen) -> list[str]:
    """Their situation in broad strokes. Two moments that look the same here are
    the same situation as far as reusing an answer goes."""
    days = food_days(sim, c)
    money = next((i for i, limit in enumerate((1, 3, 7, 14, 30)) if days < limit), 5)
    return [
        temperament(c.personality),
        f"money:{money}",
        f"food:{min(c.food, 4) // 2}",
        f"work:{c.employer_id is not None}",
        f"children:{min(len(dependants(sim, c)), 3)}",
        f"partner:{c.partner_id is not None}",
        f"home:{'rough' if housing_on(sim) and sleeps_rough(sim, c) else 'yes'}",
        feeling(c),
    ]


def considerations(factors: Mapping[str, float], words: Words, most: int = 5) -> list[str]:
    """The weightiest factors as sentences, strongest first. A factor without
    words is left out: its name means nothing to anyone outside the engine."""
    ranked = sorted(factors.items(), key=lambda kv: (-abs(kv[1]), kv[0]))
    out: list[str] = []
    for name, value in ranked:
        pair = words.get(name) or COMMON.get(name)
        if pair is None or abs(value) < SMALL:
            continue
        sentence = pair[0 if value > 0 else 1]
        if sentence and sentence not in out:
            out.append(sentence)
        if len(out) == most:
            break
    return out


def stakes(sim: Simulation, c: Citizen, credits: float) -> str:
    """What an amount means to them, next to what they spend on food."""
    days = credits / expected_daily_food_cost(sim, c)
    if days < 1:
        return "less than a day's food"
    for limit, much in ((3, "a few days' food"), (7, "most of a week's food")):
        if days < limit:
            return much
    return "more than a week's food" if days < 21 else "a small fortune"


def bond(sim: Simulation, c: Citizen, other_id: str) -> str:
    """How they see someone: "Ana Reyes is a close friend, and you trust her."."""
    name = sim.name_of(other_id)
    other = sim.citizens.get(other_id)
    them = other.sex.them if other is not None else "them"
    rel = c.relationships.get(other_id)
    if rel is None or rel.familiarity <= 0.0:
        return f"You do not know {name}."
    kind = {
        "partner": "your partner",
        "family": "family",
        "friend": "a close friend" if rel.affinity >= 0.6 else "a friend",
        "rival": "someone you dislike",
    }.get(rel.label, "someone you know")
    if rel.trust >= 0.65:
        trust = f"and you trust {them}"
    elif rel.trust <= 0.35:
        trust = f"{'but' if rel.affinity > 0 else 'and'} you do not trust {them}"
    else:
        trust = f"and you are not sure how far to trust {them}"
    return f"{name} is {kind}, {trust}."
