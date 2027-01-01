"""Model minds on what life has taught them.

When there is enough on a citizen's mind (agents/reflection.py), a model mind
picks up to two of the things it was about and puts a lesson from each into
words. It cannot invent an experience: the engine lists the subjects, and what
an insight is worth still comes from what happened. What it did not pick is
thought over as the rules would, so nothing that happened to them is lost.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents import reflection
from republic.agents.citizen import Citizen, Experience, IntentionKind
from republic.agents.insight_choices import COUNCIL, GOAL, WORD
from republic.agents.reflection import Lesson
from republic.cognition.mind import AnswerForm
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)
from republic.minds.words import count

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

MOST = 2  # lessons from one reflection
SUBJECTS = 6  # offered

# Every topic an experience can have, except goals (see `_subject`).
ABOUT = {
    IntentionKind.BUY_FOOD.value: "buying food at {}",
    IntentionKind.SEEK_JOB.value: "asking for work at {}",
    IntentionKind.READ_BOARD.value: "the notice board",
    IntentionKind.SOCIALIZE.value: "looking for company at {}",
    IntentionKind.VISIT.value: "visiting {}",
    IntentionKind.FORAGE.value: "gathering food in the woods",
    # Only with advice on (agents/advice.py).
    WORD: "whether {} keeps their word",
    COUNCIL: "how the council treats you",
}


def _subject(sim: Simulation, group: list[Experience]) -> str:
    first = group[0]
    if first.topic == GOAL:
        what = f"trying to {reflection.AIMS[first.about or '']}"
    else:
        what = ABOUT[first.topic].format(sim.name_of(first.about) if first.about else "")
    went = [
        count(n, word)
        for n, word in (
            (sum(1 for e in group if e.outcome > 0.25), "good time"),
            (sum(1 for e in group if e.outcome < -0.25), "bad time"),
        )
        if n
    ]
    return f"{what} ({', '.join(went) or 'nothing special'}; last: {group[-1].text})"


def _ask(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    groups = reflection.by_subject(c.experiences)
    # What left the strongest impression comes first.
    ranked = sorted(groups, key=lambda k: (-sum(abs(e.outcome) for e in groups[k]), k))
    return Question(
        text="Think back over the last days. What have they taught you?",
        options=[Option(k, _subject(sim, groups[k])) for k in ranked[:SUBJECTS]],
    )


def _learn(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    if verdict.by not in ("model", "cache"):
        reflection.reflect(sim, c, verdict.by)
        return True
    lessons = [Lesson(p.key, p.good is True, p.text) for p in verdict.picks]
    return reflection.draw_lessons(sim, c, int(str(data["until"])), lessons, verdict.by)


register(
    DecisionKind(
        "lessons",
        "Thinking things over",
        Priority.REFLECTION,
        2,
        40,
        _ask,
        _learn,
        form=AnswerForm.LESSONS,
        most=MOST,
        reuse=False,  # what happened to someone is their own
    )
)
