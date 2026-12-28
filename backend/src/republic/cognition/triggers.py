"""When to escalate a decision to Tier 3, and what the provider may see.

Triggers are significant, unusual situations. Each fires at most once per
citizen per simulated day and only within the per-agent and global budgets.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING

from republic.agents.citizen import Citizen
from republic.agents.utility import Scored, believed_food_price
from republic.cognition.provider import (
    AllowedAction,
    CitizenContext,
    CognitionRequest,
    KnownPerson,
)
from republic.memory.store import retrieve

if TYPE_CHECKING:
    from republic.simulation.engine import Simulation

MAX_ALLOWED_ACTIONS = 8
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def check_trigger(sim: Simulation, c: Citizen) -> str | None:
    cfg = sim.cfg.cognition
    if not cfg.enabled or c.cognition_calls_today >= cfg.per_agent_daily_budget:
        return None
    day = sim.clock.day
    price = believed_food_price(sim, c)
    minute = sim.clock.minute_of_day
    trigger: str | None = None
    if c.food == 0 and c.balance < price and c.needs.hunger >= 55:
        trigger = "destitute"
    elif c.employer_id is None and c.days_unemployed >= 2 and 7 * 60 <= minute < 12 * 60:
        trigger = "long_unemployed"
    elif c.employer_id is not None and c.unpaid_wage_ticks >= 8:
        trigger = "unpaid_wages"
    if trigger is None or c.last_trigger_day.get(trigger) == day:
        return None
    return trigger


SITUATIONS = {
    "destitute": "You are hungry, have no food and cannot afford to buy any.",
    "long_unemployed": "You have been without work for several days.",
    "unpaid_wages": "Your employer has not been paying your wages.",
}


def describe(sc: Scored, sim: Simulation) -> str:
    where = sim.locations[sc.location_id].name if sc.location_id else "where you are"
    if sc.kind.value == "visit" and sc.target_citizen_id:
        return f"Go and talk to {sim.name_of(sc.target_citizen_id)} at {where}"
    if sc.kind.value == "seek_job" and sc.business_id:
        return f"Apply for a job at {sim.businesses[sc.business_id].name}"
    labels = {
        "sleep": "Go home and sleep",
        "rest": "Go home and rest",
        "eat": "Eat some of your food",
        "buy_food": f"Buy food at {where}",
        "work": f"Work your shift at {where}",
        "read_board": "Read the notice board in the town square",
        "socialize": f"Look for company at {where}",
        "forage": "Forage for wild food in the woods",
        "quit_job": "Quit your job",
        "wander": f"Take a walk to {where}",
        "found_business": f"Go to {where} and start your own business there",
        "found_institution": "Gather signatures in the town square to found a town council",
        "join_institution": f"Sign up for the town council at {where}",
        "attend_meeting": f"Attend the town council meeting at {where}",
    }
    return labels.get(sc.kind.value, sc.kind.value)


def build_request(
    sim: Simulation, c: Citizen, trigger: str, scored: list[Scored]
) -> tuple[CognitionRequest, dict[str, Scored]]:
    options = scored[:MAX_ALLOWED_ACTIONS]
    allowed: list[AllowedAction] = []
    by_id: dict[str, Scored] = {}
    for i, sc in enumerate(options):
        aid = f"a{i + 1}"
        by_id[aid] = sc
        allowed.append(
            AllowedAction(
                id=aid,
                kind=sc.kind.value,
                description=describe(sc, sim),
                location_id=sc.location_id,
                target_citizen_id=sc.target_citizen_id,
                business_id=sc.business_id,
            )
        )
    context = citizen_context(sim, c, tags=[trigger])
    request = CognitionRequest(
        citizen_id=c.id,
        tick=sim.clock.tick,
        trigger=trigger,
        situation=SITUATIONS[trigger],
        context=context,
        allowed_actions=allowed,
    )
    return request, by_id


def citizen_context(sim: Simulation, c: Citizen, tags: list[str]) -> CitizenContext:
    """What citizen `c` knows about themselves and their world. Nothing global."""
    tick = sim.clock.tick
    beliefs = []
    for b in sorted(c.beliefs.values(), key=lambda b: (-b.learned_tick, b.key))[:10]:
        age_h = (tick - b.learned_tick) * sim.clock.tick_minutes // 60
        beliefs.append(f"{b.key} = {b.value} (learned {age_h}h ago via {b.source.value})")
    people = sorted(c.relationships.values(), key=lambda r: (-r.familiarity, r.target_id))[:6]
    employer = sim.businesses.get(c.employer_id) if c.employer_id else None
    return CitizenContext(
        name=c.name,
        age=c.age,
        occupation=(
            f"owner of {employer.name}"
            if employer is not None and employer.owner_id == c.id
            else employer.name
            if employer
            else "unemployed"
        ),
        personality=c.personality.model_dump(),
        needs={k: round(v, 1) for k, v in c.needs.model_dump().items()},
        emotion={k: round(v, 2) for k, v in c.emotion.model_dump().items()},
        balance=c.balance,
        food=c.food,
        location=sim.locations[c.location_id].name if c.location_id else None,
        time_of_day=sim.clock.now.strftime("%H:%M"),
        beliefs=beliefs,
        memories=[m.description for m in retrieve(c, tick, k=5, tags=tags)],
        known_people=[
            KnownPerson(
                id=r.target_id,
                name=sim.name_of(r.target_id),
                relationship=r.label,
                affinity=round(r.affinity, 2),
                trust=round(r.trust, 2),
            )
            for r in people
        ],
        goals=[g.description for g in c.goals],
    )


def sanitize(text: str, limit: int = 300) -> str:
    """Agent text is untrusted: strip control characters and truncate."""
    return _CONTROL.sub(" ", text).strip()[:limit]
