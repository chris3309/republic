"""How what citizens have learned weighs on their choices.

An insight (agents/reflection.py) adds one named factor, `experience`, to the
option it is about: this shop, that employer, the park. Where someone has no
experience of their own with a place, a general insight ("asking for work gets
me nowhere") carries over in part. Insights never add or remove an option.

This module only sees detached values. Weights are documented in
docs/DECISION_ENGINE.md; keep the two in sync.
"""

from __future__ import annotations

from collections.abc import Mapping

from republic.agents.actions import Scored
from republic.agents.citizen import GoalKind, Insight, Intention, IntentionKind
from republic.agents.observation import CitizenObservation
from republic.simulation.config import AdviceConfig, ReflectionConfig

GOAL = "goal"  # the topic for goals reached and given up; other topics are intentions
# Topics that only exist when advice is on (agents/advice.py): whether people
# keep their word, and whether the council looks after them.
WORD = "word"
COUNCIL = "council"

CLEAR = 0.25  # an insight nearer to 0 than this says neither yes nor no
WEIGHT = 0.4  # of an insight held without any doubt
GOAL_WEIGHT = 0.3  # the same, when deciding whether to take a goal on


def about(option: Intention | Scored) -> str | None:
    """What the result depends on: which business, place or person. There is
    only one notice board, and one stretch of wilds."""
    if option.kind in (IntentionKind.BUY_FOOD, IntentionKind.SEEK_JOB):
        return option.business_id
    if option.kind == IntentionKind.SOCIALIZE:
        return option.location_id
    if option.kind == IntentionKind.VISIT:
        return option.target_citizen_id
    return None


def key(topic: str, subject: str | None) -> str:
    return topic if subject is None else f"{topic}:{subject}"


def confidence(insight: Insight, cfg: ReflectionConfig) -> float:
    """0..1: how sure they are. One experience is not much to go on."""
    return insight.evidence / (insight.evidence + cfg.doubt)


def verdict(insight: Insight) -> int:
    """-1: tends to go badly, 0: could go either way, 1: tends to go well."""
    if abs(insight.value) < CLEAR:
        return 0
    return 1 if insight.value > 0 else -1


def clearest(insights: Mapping[str, Insight], cfg: ReflectionConfig, most: int) -> list[str]:
    """What they are surest they have learned, in their own words."""
    clear = [i for i in insights.values() if verdict(i) != 0]
    clear.sort(key=lambda i: (-abs(i.value) * confidence(i, cfg), key(i.topic, i.about)))
    return [i.text for i in clear[:most]]


def leanings(insights: Mapping[str, Insight], cfg: ReflectionConfig) -> dict[str, float]:
    """-1..1 for each insight: what they think of it, scaled by how sure they
    are. General ones only count for as much as they carry over."""
    return {
        k: i.value * confidence(i, cfg) * (cfg.carry_over if i.general else 1.0)
        for k, i in insights.items()
    }


def leaning(known: Mapping[str, float], topic: str, subject: str | None) -> float:
    """What they expect of this, from experience with it or with others like it."""
    own = known.get(key(topic, subject))
    return known.get(topic, 0.0) if own is None else own


def experience_factor(c: CitizenObservation, option: Scored) -> dict[str, float]:
    """The factor experience adds to an option, if it taught them anything."""
    learned = WEIGHT * leaning(c.leanings, option.kind.value, about(option))
    return {"experience": learned} if learned else {}


def goal_experience_factor(known: Mapping[str, float], kind: GoalKind) -> dict[str, float]:
    """The same, for taking a goal on."""
    learned = GOAL_WEIGHT * leaning(known, GOAL, kind.value)
    return {"experience": learned} if learned else {}


def word_weight(known: Mapping[str, float], cfg: ReflectionConfig, person_id: str) -> float:
    """How much more (above 1) or less (below 1) they count on what someone
    promises to hand over later, from what they learned about people's word."""
    return max(0.0, 1.0 + cfg.influence * WEIGHT * leaning(known, WORD, person_id))


def council_factor(known: Mapping[str, float], cfg: ReflectionConfig) -> dict[str, float]:
    """The factor experience adds to the daily view on having a council."""
    learned = cfg.influence * WEIGHT * leaning(known, COUNCIL, None)
    return {"experience": round(learned, 4)} if learned else {}


def advice_on(advice: AdviceConfig, reflection: ReflectionConfig) -> bool:
    return advice.enabled and reflection.enabled
