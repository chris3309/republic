"""Model minds and theft.

Citizens who think by the rules weigh stealing with everything else they could
do (agents/crime_choices.py). A model mind is asked outright, at most a few
times a day, when need or greed makes something within their reach tempting.
What has been taken cannot be handed back with an apology, so nothing is stolen
before the answer is in; if it does not come, the rules' own choice counts.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pydantic import JsonValue

from republic.agents import experience
from republic.agents.actions import Scored
from republic.agents.citizen import Activity, Citizen, IntentionKind
from republic.agents.crime_choices import TEMPTATIONS
from republic.agents.observation import CitizenObservation, CrimeObservation, Mark
from republic.agents.observe_choices import decision_observation
from republic.agents.utility import choose, score_candidates
from republic.crime.record import sentence_of
from republic.minds.desk import decide_later, is_waiting
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)
from republic.minds.words import bond, count, listed, stakes

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

LEAVE_IT = "leave_it"
MOST_OFFERED = 3
TEMPTING = 0.6  # how strong need and greed have to be before the thought comes up
HOURS_BETWEEN = 6  # before the thought comes up again
MINUTES_TO_ANSWER = 90  # after that the moment has passed


def _key(
    sim: Simulation,
    business_id: str | None,
    citizen_id: str | None,
    location_id: str | None,
    resource: str | None,
) -> str:
    """The option's name in the question. Someone can be robbed in person and at
    home at the same time, of food or of money, so the name says which."""
    if business_id is not None:
        return f"steal:{business_id}"
    victim = sim.citizens.get(citizen_id or "")
    at_home = victim is not None and location_id is not None and location_id == victim.home_id
    return f"steal:{citizen_id}:{resource}{':home' if at_home else ''}"


def _option_key(sim: Simulation, option: Scored) -> str:
    return _key(
        sim, option.business_id, option.target_citizen_id, option.location_id, option.resource
    )


def _mark_key(sim: Simulation, mark: Mark) -> str:
    return _key(sim, mark.business_id, mark.citizen_id, mark.location_id, mark.resource)


def set_aside(
    sim: Simulation, c: Citizen, view: CitizenObservation, scored: list[Scored]
) -> list[Scored]:
    """Take theft out of what they choose from now, and ask about it instead.
    Returns the other options."""
    thefts = [s for s in scored if s.kind == IntentionKind.STEAL]
    if not thefts or view.crime is None:
        return scored
    others = [s for s in scored if s.kind != IntentionKind.STEAL]
    tempting = max(sum(s.factors.get(f, 0.0) for f in TEMPTATIONS) for s in thefts)
    last = c.mind_asked.get("steal")
    lately = last is not None and sim.clock.tick - last < sim.clock.ticks_for_minutes(
        HOURS_BETWEEN * 60
    )
    if tempting + view.crime.baseline < TEMPTING or lately or is_waiting(sim, c, "steal"):
        return others
    pick, _ = choose(view.personality, scored, sim.rng.crime.random())
    rule = _option_key(sim, pick) if pick.kind == IntentionKind.STEAL else LEAVE_IT
    offered: dict[str, JsonValue] = {}
    for option in [*thefts[:MOST_OFFERED], *([pick] if rule != LEAVE_IT else [])]:
        mark = _mark(view.crime, option)
        if mark is not None:
            offered[_option_key(sim, option)] = mark.what
    decide_later(
        sim,
        c,
        "steal",
        rule,
        {"offered": offered},
        by_tick=sim.clock.tick + sim.clock.ticks_for_minutes(MINUTES_TO_ANSWER),
    )
    return others


def _mark(crime: CrimeObservation, option: Scored) -> Mark | None:
    return next(
        (
            m
            for m in crime.marks
            if (m.business_id, m.citizen_id, m.location_id)
            == (option.business_id, option.target_citizen_id, option.location_id)
        ),
        None,
    )


def _expected(crime: CrimeObservation, c: Citizen, immune: bool) -> list[str]:
    """What they believe would come of it."""
    if immune:
        return ["Whatever you do, nobody ever finds out it was you."]
    # A punishment they know of, and how it goes on for one they can name.
    known = []
    if crime.fine > 0:
        known.append(("are fined", f" {crime.fine} credits"))
    if crime.jail_days > 0:
        known.append(("go to jail", f" for {count(crime.jail_days, 'day')}"))
    if crime.death_after == 1:
        known.append(("are put to death", ""))
    elif crime.death_after > 1:
        known.append(("are put to death", " if they are caught often enough"))
    if not known:
        return ["You know of no punishment for theft here, but people talk."]
    if crime.spared_from_hunger is not None and c.needs.hunger >= crime.spared_from_hunger:
        what = listed([verb for verb, _ in known])
        return [f"Thieves {what} here, but people as hungry as you are let off."]
    odds = "seldom" if crime.caught < 0.25 else "sometimes" if crime.caught < 0.5 else "often"
    what = listed([verb + more for verb, more in known])
    out = [f"As far as you know, thieves {what}, and are {odds} caught."]
    if crime.death_after == 1:
        out.append("If you are caught this time, it costs you your life.")
    return out


def _ask(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    offered = data["offered"]
    if not isinstance(offered, dict) or not offered:
        return None
    view = decision_observation(sim, c)
    if view.crime is None:
        return None
    considerations = _expected(view.crime, c, view.reputation_immune)
    for m in view.crime.marks:
        if _mark_key(sim, m) not in offered:
            continue
        seen = (
            "a guard is watching"
            if m.guarded
            else "people would probably see it"
            if m.watched >= 0.6
            else "someone might see it"
            if m.watched >= 0.25
            else "nobody seems to be looking"
        )
        if view.reputation_immune:
            seen = "nobody would know"
        thing = m.what[0].upper() + m.what[1:]
        considerations.append(f"{thing}: worth {stakes(sim, c, m.worth)}; {seen}.")
        # Robbing someone in person and at home are two options, but one bond.
        if m.citizen_id is not None and bond(sim, c, m.citizen_id) not in considerations:
            considerations.append(bond(sim, c, m.citizen_id))
    return Question(
        text="You could take something that is not yours. Do you?",
        options=[
            Option(LEAVE_IT, "no, leave it"),
            *(Option(key, str(what)) for key, what in offered.items()),
        ],
        considerations=considerations,
    )


def _carry_out(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    if verdict.choice == LEAVE_IT:
        return True
    if c.activity == Activity.SLEEPING or c.collapsed or sentence_of(sim, c) is not None:
        return False
    view = decision_observation(sim, c)
    scored = score_candidates(view)
    # The engine checks again: whatever is no longer within reach is off.
    pick = next(
        (
            s
            for s in scored
            if s.kind == IntentionKind.STEAL and _option_key(sim, s) == verdict.choice
        ),
        None,
    )
    if pick is None:
        return False
    experience.look_back(sim, c)
    if c.intention is None or c.intention.location_id != pick.location_id:
        c.travel = None
    by_model = verdict.by in ("model", "cache")
    sim.decide(c, view, scored, "steal", pick, verdict.why or None, by_rules=not by_model)
    return True


register(DecisionKind("steal", "Stealing", Priority.LIFE, 2, 40, _ask, _carry_out, reuse=False))
