"""Values that spread: passing on what experience taught you.

- **Advice in conversation.** A citizen can pass one of the insights they are
  surest of to the people they are talking with (the `advise` move,
  agents/conversation.py). Each listener takes it on as evidence of its own,
  weighed by how much they trust the speaker. What others tell you never counts
  for as much as what you went through yourself (`most_heard`).
- **Upbringing.** Each morning children take on some of the clearest insights
  of the parents they live with.
- **New values.** With this section on, citizens also learn whether people keep
  their word (from promises made to them) and whether the council looks after
  them (from what it paid them and took from them). Both can be passed on.

The engine decides what advice does; a model mind only picks which advice to
give and words the line. Nothing here is random. Rules and numbers:
docs/SIMULATION_RULES.md §22. Off by default (`config.advice`).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, Experience, Insight, LifeStage
from republic.agents.insight_choices import (
    COUNCIL,
    WORD,
    advice_on,
    confidence,
    key,
    verdict,
)
from republic.agents.knowledge import believed_food_price
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

ADVISERS_KEPT = 6  # people an insight remembers having been told it by
REASONS_KEPT = 3  # as in agents/reflection.py
LEAST_TAKEN = 0.05  # evidence below which a piece of advice changes nothing


def on(sim: Simulation) -> bool:
    return advice_on(sim.cfg.advice, sim.cfg.reflection)


# -- what can be passed on -----------------------------------------------------------


def to_give(sim: Simulation, c: Citizen, present: list[str]) -> list[Insight]:
    """Insights an adult is sure enough of to pass on, the weightiest first.

    Not ones about someone who is here: what they think of a person present is
    not advice to give in front of them.
    """
    if not on(sim) or not c.is_adult:
        return []
    cfg = sim.cfg.advice
    found = [
        i
        for i in c.insights.values()
        if verdict(i) != 0
        and confidence(i, sim.cfg.reflection) >= cfg.min_confidence
        and i.about not in present
    ]
    found.sort(
        key=lambda i: (-abs(i.value) * confidence(i, sim.cfg.reflection), key(i.topic, i.about))
    )
    return found[: cfg.moves]


def sure_words(sim: Simulation, i: Insight) -> str:
    """How sure they are, in words (for the model's list of moves)."""
    if i.heard >= i.evidence:
        return "you were told so"
    sure = confidence(i, sim.cfg.reflection)
    return "very sure" if sure >= 0.7 else "quite sure" if sure >= 0.55 else "fairly sure"


def in_a_line(i: Insight, rng_pick: int) -> str:
    """The rule-based speaker's line for a piece of advice."""
    if i.heard >= i.evidence:
        return f"So I've been told: {i.text}"
    return (f"Take it from me: {i.text}", f"Here's what I've learned: {i.text}")[rng_pick % 2]


# -- taking it on ----------------------------------------------------------------------


def take(
    sim: Simulation, speaker: Citizen, listener: Citizen, k: str, *, parent: bool = False
) -> bool:
    """The listener hears the speaker's insight `k`. Returns whether they took
    it on. It is news (an event and a memory) only if it changed what they
    think: an insight that is new, turned, or no longer clear."""
    cfg = sim.cfg.advice
    told = speaker.insights.get(k)
    if told is None or verdict(told) == 0 or not listener.alive:
        return False
    if listener.life_stage == LifeStage.INFANT or told.about == listener.id:
        return False
    if listener.id in told.advisers or listener.id in told.sources:
        return False  # their own advice, coming back to them, if by way of others
    tick = sim.clock.tick
    old = listener.insights.get(k)
    if old is not None:
        last = old.advisers.get(speaker.id)
        if last is not None and tick - last < cfg.retell_days * sim.clock.ticks_per_day:
            return False  # heard it from them not long ago
    rel = listener.relationships.get(speaker.id)
    trust = rel.trust if rel is not None else 0.5
    weight = (cfg.upbringing if parent else cfg.share) * trust * told.evidence
    room = cfg.most_heard - (old.heard if old is not None else 0.0)
    added = round(min(weight, room), 4)
    if added < LEAST_TAKEN:
        return False
    most = sim.cfg.reflection.most_evidence
    reason = (
        f"{speaker.name}, my parent, taught me so." if parent else f"{speaker.name} told me so."
    )
    advisers = dict(old.advisers) if old is not None else {}
    advisers.pop(speaker.id, None)  # so that they move to the end, as the latest
    advisers[speaker.id] = tick
    while len(advisers) > ADVISERS_KEPT:
        del advisers[next(iter(advisers))]  # the earliest one
    passed_on = [*(old.sources if old is not None else []), *told.sources, speaker.id]
    if old is None:
        evidence, value, times, formed = added, told.value, 0, tick
        heard, because, hops = added, [reason], told.hops + 1
    else:
        evidence = old.evidence + added
        value = (old.value * old.evidence + told.value * added) / evidence
        times, formed = old.times, old.formed_tick
        heard, because = old.heard + added, [*old.because, reason][-REASONS_KEPT:]
        hops = 0 if old.times > 0 else min(old.hops, told.hops + 1)
    evidence = min(evidence, most)
    insight = Insight(
        topic=told.topic,
        about=told.about,
        general=told.general,
        text="",
        value=round(max(-1.0, min(1.0, value)), 4),
        evidence=round(evidence, 4),
        times=times,
        formed_tick=formed,
        revised_tick=tick,
        because=because,
        heard=round(min(heard, evidence), 4),
        advisers=advisers,
        sources=list(dict.fromkeys(passed_on)),  # each once, in order
        hops=hops,
    )
    # Imported here: agents/reflection.py is the home of an insight's words.
    from republic.agents.reflection import in_words

    insight.text = in_words(sim, insight)
    if old is not None and old.own_words and verdict(old) == verdict(insight):
        insight.text, insight.own_words = old.text, True
    listener.insights[k] = insight
    stats, learned = sim.state.advice_stats, sim.state.reflection_stats
    if parent:
        stats.taught += 1
    else:
        stats.taken += 1
    if old is None:
        learned.formed += 1
        changed = verdict(insight) != 0
    else:
        changed = verdict(insight) != verdict(old)
        if changed and verdict(old) != 0:
            learned.changed += 1
    if not changed:
        return True
    stats.changed += 1
    how = "taught" if parent else "told"
    ev = sim.emit(
        EventType.ADVICE_TAKEN,
        f"{speaker.name} {how} {listener.name}: “{insight.text}”",
        [speaker.id, listener.id],
        listener.location_id,
        data={
            "key": k,
            "value": insight.value,
            "heard": insight.heard,
            "hops": insight.hops,
            "parent": parent,
        },
        importance=0.3,
    )
    remember(
        listener,
        tick,
        MemoryKind.SEMANTIC,
        f"{speaker.name} {how} me: {insight.text}",
        0.35,
        0.2 * insight.value,
        KnowledgeSource.HEARSAY,
        event_seq=ev.seq,
        others=[speaker.id],
        tags=["insight", "advice", insight.topic],
        source_citizen_id=speaker.id,
        confidence=trust,
        capacity=sim.cfg.memory.capacity,
    )
    return True


def gave(sim: Simulation) -> None:
    """One line of advice was said (counted once, however many heard it)."""
    sim.state.advice_stats.given += 1


# -- the morning -----------------------------------------------------------------------


def daily(sim: Simulation) -> None:
    """06:00, before insights fade: yesterday's dealings with the council become
    an experience, and children learn from their parents."""
    if not on(sim):
        return
    cfg = sim.cfg.advice
    tick = sim.clock.tick
    for c in sim.alive:
        dealt, c.council_dealings = c.council_dealings, 0.0
        if cfg.council and dealt and c.life_stage != LifeStage.INFANT:
            day = 3 * max(1, believed_food_price(sim, c))  # what a day's food costs
            outcome = round(max(-1.0, min(1.0, dealt / day)), 4)
            amount = round(abs(dealt))
            text = (
                f"The council gave me what came to {amount} credits."
                if dealt > 0
                else f"The council took {amount} credits from me."
            )
            c.experiences.append(
                Experience(topic=COUNCIL, about=None, tick=tick, outcome=outcome, text=text)
            )
    if cfg.from_parents_per_day == 0:
        return
    for c in sim.alive:
        if c.life_stage not in (LifeStage.CHILD, LifeStage.ADOLESCENT):
            continue
        for pid in c.parent_ids:
            parent = sim.citizens.get(pid)
            if parent is None or not parent.alive or parent.home_id != c.home_id:
                continue
            taught = 0
            for i in _teachable(sim, parent, c):
                if taught >= cfg.from_parents_per_day:
                    break
                taught += take(sim, parent, c, key(i.topic, i.about), parent=True)


def _teachable(sim: Simulation, parent: Citizen, child: Citizen) -> list[Insight]:
    """A parent's clear insights, the weightiest first."""
    clear = [i for i in parent.insights.values() if verdict(i) != 0 and i.about != child.id]
    clear.sort(
        key=lambda i: (-abs(i.value) * confidence(i, sim.cfg.reflection), key(i.topic, i.about))
    )
    return clear


# -- new values: people's word, and the council ------------------------------------------


def word(sim: Simulation, creditor: Citizen, debtor: Citizen, kept: bool) -> None:
    """A promise to the creditor was kept, or broken where they noticed."""
    if not on(sim) or not sim.cfg.advice.word or not creditor.alive:
        return
    text = f"{debtor.name} kept their word." if kept else f"{debtor.name} broke their word to me."
    creditor.experiences.append(
        Experience(
            topic=WORD,
            about=debtor.id,
            tick=sim.clock.tick,
            outcome=1.0 if kept else -1.0,
            text=text,
        )
    )


def council_dealt(sim: Simulation, holder_id: str, credits: float) -> None:
    """The council paid a citizen (positive) or took from them (negative)."""
    if not on(sim) or not sim.cfg.advice.council:
        return
    c = sim.citizens.get(holder_id)
    if c is not None:
        c.council_dealings = round(c.council_dealings + credits, 4)


def fed_by_council(sim: Simulation, c: Citizen) -> None:
    """Food aid: one portion, worth what they think food costs."""
    if on(sim) and sim.cfg.advice.council:
        council_dealt(sim, c.id, believed_food_price(sim, c))
