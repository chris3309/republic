"""Thinking things over: how experiences turn into insights.

- A citizen reflects at a quiet moment (going to bed, or resting at home) once
  enough has happened that they did not expect. Open, conscientious people need
  less of a push. What they have not thought about after a few days slips away.
- Reflecting sorts what is on their mind by what it was about, and revises one
  `Insight` for each: how well it tends to go, and how much that rests on.
- Insights about two or more places, employers, people or goals add up to a
  general one, which carries over in part to those they have not tried.
- Insights fade day by day without new experience, so nobody is put off
  forever: sooner or later they give it another try.

A reflection never makes a choice. How insights weigh on choices is in
agents/insight_choices.py, and where experiences come from in
agents/experience.py. Rules and numbers: docs/SIMULATION_RULES.md §15.
Nothing here is random.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from republic.agents.citizen import (
    Citizen,
    Experience,
    GoalKind,
    Insight,
    IntentionKind,
    Reflection,
)
from republic.agents.insight_choices import (
    COUNCIL,
    GOAL,
    WORD,
    clearest,
    key,
    leaning,
    leanings,
    verdict,
)
from republic.events.models import EventType
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.minds.assignment import uses_model
from republic.minds.desk import decide_later, is_waiting
from republic.minds.models import DecidedBy

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

FORGOTTEN = 0.3  # evidence below which an insight is gone


@dataclass(frozen=True, slots=True)
class Lesson:
    """What a model mind says an experience taught it (minds/lessons.py)."""

    subject: str  # as in `by_subject`
    good: bool
    text: str  # untrusted


REASONS_KEPT = 3  # the latest experiences an insight remembers it rests on

# What they conclude when it tends to go badly, varies, or tends to go well:
# about one shop, employer, place, person or goal ("{}" is its name)...
ABOUT_ONE: dict[str, tuple[str, str, str]] = {
    IntentionKind.BUY_FOOD.value: (
        "I cannot count on {} to have food.",
        "{} has food most days.",
        "{} always has food.",
    ),
    IntentionKind.SEEK_JOB.value: (
        "Asking for work at {} gets me nowhere.",
        "{} may or may not have work for me.",
        "{} gives me a chance when I ask for work.",
    ),
    IntentionKind.READ_BOARD.value: (
        "The notice board rarely tells me anything new.",
        "The notice board has news some days.",
        "The notice board is worth reading.",
    ),
    IntentionKind.SOCIALIZE.value: (
        "{} is not the place to find good company.",
        "{} is as good a place for company as any.",
        "{} is where I find good company.",
    ),
    IntentionKind.VISIT.value: (
        "Going to see {} is a wasted trip.",
        "Going to see {} is all right.",
        "{} is good company when I visit.",
    ),
    IntentionKind.FORAGE.value: (
        "There is little to find in the wilds.",
        "The wilds give me about what I need.",
        "The wilds are well worth the trip.",
    ),
    GOAL: (
        "I am not getting anywhere when I try to {}.",
        "Sometimes I manage to {}, sometimes not.",
        "I can {} when I set my mind to it.",
    ),
    # Only with advice on (agents/advice.py).
    WORD: (
        "I cannot count on {} to keep their word.",
        "{} keeps their word some of the time.",
        "{} keeps their word.",
    ),
    COUNCIL: (
        "The council takes more than it gives.",
        "The council gives and takes.",
        "The council looks after people like me.",
    ),
}
# ...and about all of them. There is only one notice board and one wilds.
ABOUT_ALL: dict[str, tuple[str, str, str]] = {
    IntentionKind.BUY_FOOD.value: (
        "The shops here cannot be counted on.",
        "The shops here have food most days.",
        "The shops here always have food.",
    ),
    IntentionKind.SEEK_JOB.value: (
        "Asking for work gets me nowhere.",
        "Asking for work is hit and miss.",
        "Asking for work pays off.",
    ),
    IntentionKind.SOCIALIZE.value: (
        "It is hard to find good company in this town.",
        "The company in this town is all right.",
        "There is good company to be found in this town.",
    ),
    IntentionKind.VISIT.value: (
        "Going to see people is a waste of time.",
        "Going to see people is hit and miss.",
        "Going to see people is well worth it.",
    ),
    GOAL: (
        "The things I set out to do come to nothing.",
        "Some of what I set out to do works out.",
        "I can do what I set my mind to.",
    ),
    WORD: (
        "People here do not keep their word.",
        "Some people here keep their word, some do not.",
        "People here keep their word.",
    ),
}
AIMS = {
    GoalKind.FIND_WORK.value: "find work",
    GoalKind.SECURE_FOOD.value: "keep food in the house",
    GoalKind.MAKE_FRIENDS.value: "make friends",
    GoalKind.BUILD_SAVINGS.value: "save money",
    GoalKind.OWN_HOME.value: "get a home of my own",
    GoalKind.START_BUSINESS.value: "start a business",
}


# -- the engine's entry points -------------------------------------------------


def quiet_moment(sim: Simulation, c: Citizen) -> None:
    """At home with nothing to do: is there enough on their mind to think over?"""
    cfg = sim.cfg.reflection
    if not cfg.enabled or not c.experiences:
        return
    p = c.personality
    push = cfg.threshold * (1.5 - (p.openness + p.conscientiousness) / 2)
    if on_their_mind(sim, c) < push:
        return
    if not uses_model(sim, c):
        reflect(sim, c)
    elif not is_waiting(sim, c, "lessons"):  # minds/lessons.py carries on from here
        decide_later(sim, c, "lessons", None, {"until": sim.clock.tick})


def daily(sim: Simulation) -> None:
    """Morning: insights fade a little, and old experiences slip away."""
    cfg = sim.cfg.reflection
    if not cfg.enabled:
        return
    oldest = sim.clock.tick - cfg.keep_days * sim.clock.ticks_per_day
    for c in sim.alive:
        c.experiences = [e for e in c.experiences if e.tick >= oldest]
        for insight in c.insights.values():
            insight.evidence = round(insight.evidence * (1.0 - cfg.daily_fading), 4)
            insight.heard = round(insight.heard * (1.0 - cfg.daily_fading), 4)
            if insight.heard < FORGOTTEN:
                insight.sources = []  # nothing to speak of is left of their word
        for k in [k for k, i in c.insights.items() if i.evidence < FORGOTTEN]:
            _forget(sim, c, k)
        # A general insight needs at least two others to rest on, or what
        # someone told them (agents/advice.py), which is then all that is left.
        for k in [k for k, i in c.insights.items() if i.general and len(_alike(c, k)) < 2]:
            insight = c.insights[k]
            if insight.heard >= FORGOTTEN:
                insight.evidence = insight.heard
            else:
                _forget(sim, c, k)


def on_their_mind(sim: Simulation, c: Citizen) -> float:
    """How much of what happened to them lately was not what they expected."""
    known = leanings(c.insights, sim.cfg.reflection)
    return sum(abs(e.outcome - leaning(known, e.topic, e.about)) for e in c.experiences)


def lessons(sim: Simulation, c: Citizen, most: int = 4) -> list[str]:
    """What they are surest they have learned, in their own words (Tier 3 context)."""
    cfg = sim.cfg.reflection
    if not cfg.enabled:
        return []
    return clearest(c.insights, cfg, most)


# -- reflecting ----------------------------------------------------------------


def reflect(sim: Simulation, c: Citizen, by: DecidedBy = "rules") -> None:
    """Go over everything on their mind and draw conclusions from it."""
    on_mind, c.experiences = c.experiences, []
    groups = by_subject(on_mind)
    realised = [_revise(sim, c, k, group) for k, group in groups.items()]
    _conclude(sim, c, on_mind, realised, by)


def by_subject(on_mind: list[Experience]) -> dict[str, list[Experience]]:
    """What is on their mind, sorted by the shop, person, place... it was about."""
    groups: dict[str, list[Experience]] = {}
    for e in on_mind:
        groups.setdefault(key(e.topic, e.about), []).append(e)
    return groups


def draw_lessons(
    sim: Simulation, c: Citizen, until: int, lessons: list[Lesson], by: DecidedBy
) -> bool:
    """A model mind draws its own lessons from what happened up to a tick.

    They learn from all of it, like anyone else: how well a thing tends to go,
    and how sure they are of it, comes from what happened. The model chooses
    which subjects matter most to them and finds the words for those, which are
    kept only if they agree with what happened.
    """
    on_mind = [e for e in c.experiences if e.tick <= until]
    groups = by_subject(on_mind)
    chosen = {lesson.subject: lesson for lesson in lessons if lesson.subject in groups}
    if not chosen:
        return False
    c.experiences = [e for e in c.experiences if e.tick > until]
    realised: list[Insight | None] = []
    for subject in [*chosen, *(k for k in groups if k not in chosen)]:
        news = _revise(sim, c, subject, groups[subject])
        lesson = chosen.get(subject)
        insight = c.insights[subject]
        if lesson and lesson.text and verdict(insight) == (1 if lesson.good else -1):
            insight.text, insight.own_words = lesson.text, True
            news = insight
        realised.append(news)
    _conclude(sim, c, on_mind, realised, by)
    return True


def _conclude(
    sim: Simulation,
    c: Citizen,
    considered: list[Experience],
    realised: list[Insight | None],
    by: DecidedBy,
) -> None:
    """See what holds in general, and remember what is new to them."""
    for topic in dict.fromkeys(e.topic for e in considered):  # each once, in order
        group = [e for e in considered if e.topic == topic]
        realised.append(_generalise(sim, c, topic, group))
    news = [i for i in realised if i is not None]
    c.reflections.append(
        Reflection(
            tick=sim.clock.tick,
            considered=len(considered),
            conclusions=[i.text for i in news],
            decided_by=by,
        )
    )
    del c.reflections[: -sim.cfg.reflection.history_kept]
    sim.state.reflection_stats.reflections += 1
    if not news:
        return
    ev = sim.emit(
        EventType.REFLECTED,
        f"{c.name} thought things over: “{' '.join(i.text for i in news)}”",
        [c.id],
        c.location_id,
        data={"considered": len(considered), "conclusions": len(news)},
        importance=0.2,
    )
    for i in news:
        remember(
            c,
            sim.clock.tick,
            MemoryKind.SEMANTIC,
            i.text,
            0.4,
            0.3 * i.value,
            KnowledgeSource.EXPERIENCE,
            event_seq=ev.seq,
            tags=["insight", i.topic],
            capacity=sim.cfg.memory.capacity,
        )


def _revise(sim: Simulation, c: Citizen, k: str, group: list[Experience]) -> Insight | None:
    """Weigh new experiences against what they thought. Returns the insight if
    it now says something it did not say before."""
    total = sum(e.outcome for e in group)
    old = c.insights.get(k)
    if old is None:
        return _hold(sim, c, group, total / len(group), float(len(group)), len(group))
    evidence = old.evidence + len(group)
    value = (old.value * old.evidence + total) / evidence
    return _hold(sim, c, group, value, evidence, old.times + len(group))


def _generalise(sim: Simulation, c: Citizen, topic: str, group: list[Experience]) -> Insight | None:
    """Is it always like that? Takes experience with two or more of them."""
    alike = _alike(c, topic)
    if len(alike) < 2:
        return None
    evidence = sum(i.evidence for i in alike)
    value = sum(i.value * i.evidence for i in alike)
    # What they were told about all of them still counts (agents/advice.py).
    told = c.insights.get(topic)
    if told is not None and told.heard > 0:
        evidence += told.heard
        value += told.value * told.heard
    times = sum(i.times for i in alike)
    return _hold(sim, c, group, value / evidence, evidence, times, general=True)


def _hold(
    sim: Simulation,
    c: Citizen,
    group: list[Experience],
    value: float,
    evidence: float,
    times: int,
    general: bool = False,
) -> Insight | None:
    topic = group[0].topic
    subject = None if general else group[0].about
    k = key(topic, subject)
    old = c.insights.get(k)
    reasons = [e.text for e in group]
    if old is not None and not general:
        reasons = [*old.because, *reasons]
    evidence = min(evidence, sim.cfg.reflection.most_evidence)
    insight = Insight(
        topic=topic,
        about=subject,
        general=general,
        text="",
        value=round(max(-1.0, min(1.0, value)), 4),
        evidence=round(evidence, 4),
        times=times,
        formed_tick=sim.clock.tick if old is None else old.formed_tick,
        revised_tick=sim.clock.tick,
        because=reasons[-REASONS_KEPT:],
        # What others told them stays part of it (agents/advice.py).
        heard=round(min(old.heard, evidence), 4) if old is not None else 0.0,
        advisers=dict(old.advisers) if old is not None else {},
        sources=list(old.sources) if old is not None else [],
    )
    insight.text = _in_words(sim, insight)
    if old is not None and old.own_words and verdict(old) == verdict(insight):
        insight.text, insight.own_words = old.text, True  # they still see it that way
    c.insights[k] = insight
    stats = sim.state.reflection_stats
    if old is None:
        stats.formed += 1
        return insight if verdict(insight) != 0 else None
    if verdict(insight) == verdict(old):
        return None
    if verdict(old) != 0:
        stats.changed += 1
    return insight


def _forget(sim: Simulation, c: Citizen, k: str) -> None:
    del c.insights[k]
    sim.state.reflection_stats.faded += 1


def _alike(c: Citizen, topic: str) -> list[Insight]:
    """Their insights about particular places, people or goals of this kind."""
    return [i for i in c.insights.values() if i.topic == topic and i.about is not None]


def in_words(sim: Simulation, insight: Insight) -> str:
    """How the engine puts an insight (also used for one taken from advice)."""
    return _in_words(sim, insight)


def _in_words(sim: Simulation, insight: Insight) -> str:
    words = ABOUT_ALL if insight.general else ABOUT_ONE
    text = words[insight.topic][verdict(insight) + 1]
    if insight.about is None:
        return text
    name = AIMS[insight.about] if insight.topic == GOAL else sim.name_of(insight.about)
    return text.format(name)
