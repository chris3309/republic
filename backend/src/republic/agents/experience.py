"""What comes of the things citizens do.

When a citizen settles on something whose result is not certain (buying food,
asking for work, looking for company, a visit, a trip to the wilds, reading
the notice board), the engine keeps an `Attempt`. As it is carried out the
engine notes how often they got to do it and what they gained. Once it is over
they look back: how did that go, compared with what anyone would expect? The
answer is an `Experience`, which stays on their mind until they reflect on it
(agents/reflection.py).

Giving up halfway teaches nothing, and neither does being too poor to buy:
that says nothing about the shop. Only the citizen's own results count here.
Numbers: docs/SIMULATION_RULES.md §15. Nothing here is random.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Attempt, Citizen, Experience, Goal, IntentionKind
from republic.agents.goal_choices import in_a_sentence
from republic.agents.insight_choices import GOAL, about
from republic.agents.planning import FORAGE_TRIP

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

UNCERTAIN = (
    IntentionKind.BUY_FOOD,
    IntentionKind.SEEK_JOB,
    IntentionKind.READ_BOARD,
    IntentionKind.SOCIALIZE,
    IntentionKind.VISIT,
    IntentionKind.FORAGE,
)
# The tone of a conversation runs from -1 (hostile) to 1 (warm).
USUAL_TONE = 0.2  # of an ordinary conversation in town
TONE_RANGE = 0.3  # from ordinary to as good, or as bad, as it gets


# -- the engine's entry points -------------------------------------------------


def set_out(sim: Simulation, c: Citizen) -> None:
    """They have just decided what to do."""
    it = c.intention
    c.attempt = None
    if sim.cfg.reflection.enabled and it is not None and it.kind in UNCERTAIN:
        c.attempt = Attempt(kind=it.kind, about=about(it), started_tick=sim.clock.tick)


def tried(c: Citizen, kind: IntentionKind, worked: bool, gained: float = 0.0) -> None:
    """They got to do it. Did anything come of it, and what?"""
    if c.attempt is not None and c.attempt.kind == kind:
        c.attempt.tries += 1
        c.attempt.worked += worked  # True counts as 1
        c.attempt.gained += gained


def company(c: Citizen, others: list[str], tone: float | None) -> None:
    """They talked with these people, in this tone, or were turned away (None).
    It counts if this is the company they went looking for: the person they
    came to see, or anyone at the place they went to."""
    it = c.attempt
    if it is None:
        return
    if (it.kind == IntentionKind.VISIT and it.about in others) or (
        it.kind == IntentionKind.SOCIALIZE and it.about == c.location_id
    ):
        tried(c, it.kind, tone is not None, tone or 0.0)


def look_back(sim: Simulation, c: Citizen) -> None:
    """Whatever they were doing is over. If anything came of it, good or bad,
    it stays on their mind."""
    it, c.attempt = c.attempt, None
    if it is None or it.tries == 0:
        return
    name = sim.name_of(it.about) if it.about else ""
    _keep(sim, c, it.kind.value, it.about, outcome(it), _in_words(it, name))


def goal_ended(sim: Simulation, c: Citizen, goal: Goal, achieved: bool) -> None:
    """Reaching a goal or giving it up is an experience as well."""
    if not sim.cfg.reflection.enabled:
        return
    aim = in_a_sentence(goal.description)
    text = f"I managed to {aim}." if achieved else f"I gave up trying to {aim}."
    _keep(sim, c, GOAL, goal.kind.value, 1.0 if achieved else -1.0, text)


# -- judging -------------------------------------------------------------------


def outcome(it: Attempt) -> float:
    """-1 (a waste of time) .. 1 (as good as it gets). 0 is what anyone would
    expect, such as finding food in a shop or having an ordinary chat."""
    if it.kind == IntentionKind.BUY_FOOD:
        return 0.0 if it.worked else -1.0
    if it.kind == IntentionKind.SEEK_JOB:
        return 1.0 if it.worked else -1.0
    if it.kind == IntentionKind.READ_BOARD:
        return 0.5 if it.worked else -0.5
    if it.kind == IntentionKind.FORAGE:
        return max(-1.0, min(1.0, it.gained / FORAGE_TRIP - 1.0))
    if not it.worked:  # nobody to talk to
        return -1.0
    return max(-1.0, min(1.0, (it.gained / it.worked - USUAL_TONE) / TONE_RANGE))


def _in_words(it: Attempt, name: str) -> str:
    if it.kind == IntentionKind.BUY_FOOD:
        return f"I got food at {name}." if it.worked else f"I left {name} with nothing."
    if it.kind == IntentionKind.SEEK_JOB:
        return f"{name} took me on." if it.worked else f"{name} turned me down."
    if it.kind == IntentionKind.READ_BOARD:
        news = "had news" if it.worked else "had nothing new"
        return f"The notice board {news}."
    if it.kind == IntentionKind.FORAGE:
        if not it.worked:
            return "The wilds were bare."
        return f"I gathered {round(it.gained, 1):g} portions in the wilds."
    if it.kind == IntentionKind.VISIT:
        if not it.worked:
            return f"I went to see {name} in vain."
        return f"I went to see {name} and we had {_talk(it)}."
    if not it.worked:
        return f"I found nobody to talk to at {name}."
    return f"I had {_talk(it)} at {name}."


def _talk(it: Attempt) -> str:
    good = outcome(it)
    return "a good talk" if good > 0.25 else "an ordinary chat" if good > -0.25 else "a cool talk"


def _keep(
    sim: Simulation, c: Citizen, topic: str, subject: str | None, result: float, text: str
) -> None:
    c.experiences.append(
        Experience(
            topic=topic,
            about=subject,
            tick=sim.clock.tick,
            outcome=round(result, 4),
            text=text,
        )
    )
