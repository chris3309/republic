"""When to escalate a decision to Tier 3, and what the provider may see.

Triggers are significant, unusual situations. Each fires at most once per
citizen per simulated day and only within the per-agent and global budgets.
"""

from __future__ import annotations

import re

from republic.agents.actions import Scored
from republic.agents.citizen import IntentionKind
from republic.agents.observation import CitizenObservation
from republic.cognition.provider import AllowedAction, CitizenContext, CognitionRequest

MAX_ALLOWED_ACTIONS = 8
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


def check_trigger(c: CitizenObservation) -> str | None:
    if not c.may_escalate:
        return None
    day = c.clock.day
    price = c.food_price
    minute = c.clock.minute_of_day
    trigger: str | None = None
    if c.food == 0 and c.balance < price and c.needs.hunger >= 55:
        trigger = "destitute"
    elif c.employer is None and c.days_unemployed >= 2 and 7 * 60 <= minute < 12 * 60:
        trigger = "long_unemployed"
    elif c.employer is not None and c.unpaid_wage_ticks >= 8:
        trigger = "unpaid_wages"
    if trigger is None or c.last_trigger_day.get(trigger) == day:
        return None
    return trigger


SITUATIONS = {
    "destitute": "You are hungry, have no food and cannot afford to buy any.",
    "long_unemployed": "You have been without work for several days.",
    "unpaid_wages": "Your employer has not been paying your wages.",
}


def describe(sc: Scored, c: CitizenObservation) -> str:
    where = c.place_names.get(sc.location_id or "", "where you are")
    if sc.kind.value == "visit" and sc.target_citizen_id:
        name = next(f.name for f in c.friends if f.id == sc.target_citizen_id)
        return f"Go and talk to {name} at {where}"
    if sc.kind.value == "seek_job" and sc.business_id:
        name = next(j.name for j in c.vacancies if j.id == sc.business_id)
        return f"Apply for a job at {name}"
    if sc.kind.value == "buy_food" and sc.business_id:
        where = next(shop.name for shop in c.shops if shop.id == sc.business_id)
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
        "patrol": f"Do your round as a town guard at {where}",
    }
    if sc.kind == IntentionKind.STEAL and c.crime is not None:
        for m in c.crime.marks:
            same = (m.business_id, m.citizen_id) == (sc.business_id, sc.target_citizen_id)
            if same and m.location_id == sc.location_id:
                return m.what[0].upper() + m.what[1:]
    return labels.get(sc.kind.value, sc.kind.value)


def build_request(
    c: CitizenObservation, context: CitizenContext, trigger: str, scored: list[Scored]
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
                description=describe(sc, c),
                location_id=sc.location_id,
                target_citizen_id=sc.target_citizen_id,
                business_id=sc.business_id,
            )
        )
    request = CognitionRequest(
        citizen_id=c.id,
        tick=c.clock.tick,
        trigger=trigger,
        situation=SITUATIONS[trigger],
        context=context,
        allowed_actions=allowed,
    )
    return request, by_id


def sanitize(text: str, limit: int = 300) -> str:
    """Agent text is untrusted: strip control characters and truncate."""
    return _CONTROL.sub(" ", text).strip()[:limit]
