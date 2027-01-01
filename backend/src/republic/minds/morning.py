"""A model mind's plan for the day: up to four things to do, each around an hour.

Once a day, at 06:00, the model picks from what the engine lists: a shift, a
shop, an employer who is hiring, someone to see, the square... The plan makes
no choices. When the hour of an item comes, the matching option gets a factor
(`mind_plan`, agents/goal_choices.py) next to needs, goals and habits, and
hunger and exhaustion crowd it out. Without a plan the day goes as usual.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen, DayItem, DayPlan, IntentionKind
from republic.agents.observation import CitizenObservation
from republic.agents.observe_choices import decision_observation
from republic.agents.utility import acceptable_wage
from republic.cognition.mind import AnswerForm
from republic.crime.record import sentence_of
from republic.memory.models import KnowledgeSource, MemoryKind
from republic.memory.store import remember
from republic.minds.assignment import uses_model
from republic.minds.desk import decide_later
from republic.minds.registry import (
    Data,
    DecisionKind,
    Option,
    Priority,
    Question,
    Verdict,
    register,
)
from republic.minds.words import count, listed

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

MOST = 4  # things in a plan
MOST_OF_A_KIND = 3  # shops, employers or people offered
AROUND = 120  # minutes after its hour that an item still counts
WORK, ATTEND, KEEP = IntentionKind.WORK, IntentionKind.ATTEND_MEETING, IntentionKind.APPOINTMENT


def daily(sim: Simulation) -> None:
    for c in sim.alive:
        c.day_plan = None
        if uses_model(sim, c) and sentence_of(sim, c) is None:  # prisoners have no plans
            decide_later(sim, c, "morning", None)


def _clock(minute: int) -> str:
    return f"{minute // 60:02}:{minute % 60:02}"


def _people(sim: Simulation, c: Citizen) -> list[str]:
    liked = [r for r in c.relationships.values() if r.affinity > 0.2 and r.familiarity > 0.1]
    liked.sort(key=lambda r: (-r.affinity, r.target_id))
    return [r.target_id for r in liked if sim.citizens[r.target_id].alive][:MOST_OF_A_KIND]


def choices(sim: Simulation, c: Citizen, view: CitizenObservation) -> list[Option]:
    """What they could do today, going by what they know this morning. A key is
    an intention and what it is about ("buy_food:biz-1")."""
    out: list[Option] = []

    def offer(kind: IntentionKind, target: str | None, text: str) -> None:
        out.append(Option(f"{kind.value}:{target or ''}", text))

    if view.employer is not None:
        shift = view.employer
        hours = f"{_clock(shift.start)} to {_clock(shift.end)}"
        offer(WORK, shift.id, f"work at {sim.name_of(shift.id)} ({hours})")
    for shop in sorted(view.shops, key=lambda s: s.price)[:MOST_OF_A_KIND]:
        empty = ", had no food last time" if shop.empty_confidence > 0.3 else ""
        offer(
            IntentionKind.BUY_FOOD,
            shop.id,
            f"buy food at {shop.name} ({count(shop.price, 'credit')}{empty})",
        )
    good_jobs = [j for j in view.vacancies if j.wage >= acceptable_wage(view)]
    for job in good_jobs[:MOST_OF_A_KIND]:
        offer(IntentionKind.SEEK_JOB, job.id, f"ask for work at {job.name}")
    now, day = sim.clock.tick, sim.clock.ticks_per_day
    for term in view.appointments:
        if term.window_start < now + day and term.window_end > now:
            at = f"{sim.clock.time_at(term.window_start):%H:%M}"
            what = (
                "meet" if term.meeting else "hand over what you owe" if term.owe else "collect from"
            )
            offer(KEEP, term.id, f"{what} {sim.name_of(term.other_id)} as agreed at {at}")
    if view.venture_site is not None:
        site = sim.locations[view.venture_site].name
        offer(IntentionKind.FOUND_BUSINESS, view.venture_site, f"open your business at {site}")
    if view.civic is not None and view.civic.can_attend:
        at = _clock(view.civic.meeting_minute)
        offer(ATTEND, view.civic.council_id, f"go to the council meeting at {at}")
    for person in _people(sim, c):
        offer(IntentionKind.VISIT, person, f"visit {sim.name_of(person)}")
    offer(IntentionKind.SOCIALIZE, view.square_id, "look for company in the town square")
    offer(IntentionKind.SOCIALIZE, view.park_id, "look for company in the park")
    offer(IntentionKind.READ_BOARD, None, "read the notice board in the square")
    offer(IntentionKind.FORAGE, None, "gather wild food in the woods")
    offer(IntentionKind.REST, view.home_id, "rest at home")
    return out


def _ask(sim: Simulation, c: Citizen, data: Data) -> Question | None:
    view = decision_observation(sim, c)
    trying = listed([g.description[0].lower() + g.description[1:] for g in c.goals])
    return Question(
        text="It is morning. What do you want to do today, and when?",
        options=choices(sim, c, view),
        considerations=[f"You are trying to {trying}."] if trying else [],
    )


def _window(sim: Simulation, view: CitizenObservation, key: str, hour: int) -> tuple[int, int]:
    """From when to when an item counts. Shifts and meetings have their own hours."""
    kind, _, target = key.partition(":")
    midnight = sim.clock.tick - sim.clock.minute_of_day // sim.clock.tick_minutes
    minutes = (hour * 60, hour * 60 + AROUND)
    if kind == WORK and view.employer is not None:
        minutes = (view.employer.start - 60, view.employer.end)
    elif kind == ATTEND and view.civic is not None:
        meeting = view.civic.meeting_minute
        minutes = (meeting - view.civic.meeting_call_minutes, meeting)
    elif kind == KEEP:
        term = next((t for t in view.appointments if t.id == target), None)
        if term is not None:
            return term.window_start - sim.clock.ticks_for_minutes(90), term.window_end
    tm = sim.clock.tick_minutes
    return midnight + minutes[0] // tm, midnight + -(-minutes[1] // tm)


def _set_plan(sim: Simulation, c: Citizen, verdict: Verdict, data: Data) -> bool:
    if verdict.by not in ("model", "cache"):
        return True  # no plan: the day goes as usual
    view = decision_observation(sim, c)
    still_open = {o.key: o.text for o in choices(sim, c, view)}
    items = []
    for pick in verdict.picks:
        if pick.key not in still_open or pick.hour is None:
            continue
        start, end = _window(sim, view, pick.key, pick.hour)
        if end <= sim.clock.tick:
            continue  # the answer came too late for this one
        kind, _, target = pick.key.partition(":")
        items.append(
            DayItem(
                kind=IntentionKind(kind),
                target=target or None,
                what=still_open[pick.key],
                from_tick=start,
                to_tick=end,
            )
        )
    if not items:
        return False
    items.sort(key=lambda i: i.from_tick)
    c.day_plan = DayPlan(day=sim.clock.day, made_tick=sim.clock.tick, items=items, why=verdict.why)
    remember(
        c,
        sim.clock.tick,
        MemoryKind.EPISODIC,
        f"This morning I planned my day: {listed([i.what for i in items])}.",
        0.3,
        0.1,
        KnowledgeSource.EXPERIENCE,
        tags=["plan", "day"],
        capacity=sim.cfg.memory.capacity,
    )
    return True


register(
    DecisionKind(
        "morning",
        "Planning the day",
        Priority.PLAN,
        1,
        60,
        _ask,
        _set_plan,
        form=AnswerForm.DAY,
        most=MOST,
    )
)
