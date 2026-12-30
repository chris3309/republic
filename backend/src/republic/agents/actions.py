"""Atomic per-tick actions proposed by citizens and checked by the engine."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

from republic.agents.citizen import IntentionKind


class ActionKind(StrEnum):
    MOVE = "move"
    SLEEP = "sleep"
    REST = "rest"
    EAT = "eat"
    WORK = "work"
    BUY = "buy"
    APPLY = "apply"
    QUIT = "quit"
    TALK = "talk"
    FORAGE = "forage"
    READ_BOARD = "read_board"
    IDLE = "idle"
    FOUND_BUSINESS = "found_business"  # found a business at the site the citizen stands on
    STEAL = "steal"  # take food or money from a shop, a home or a person
    PATROL = "patrol"  # keep watch as a town guard
    # Civic actions (institutions/civics.py).
    FOUND = "found"  # start a founding drive
    JOIN = "join"  # sign a drive or join an institution
    ATTEND = "attend"  # be at a meeting


class Action(BaseModel):
    citizen_id: str
    kind: ActionKind
    location_id: str | None = None
    target_citizen_id: str | None = None
    business_id: str | None = None
    quantity: int = 0
    institution_id: str | None = None
    resource: str | None = None  # STEAL: food or money
    # Free-form origin label ("routine", "utility", "cognition", "test").
    origin: str = "routine"


class Scored(BaseModel):
    kind: IntentionKind
    location_id: str | None = None
    target_citizen_id: str | None = None
    business_id: str | None = None
    quantity: int = 0
    term_id: str | None = None  # APPOINTMENT: the agreement term it serves
    institution_id: str | None = None
    resource: str | None = None  # STEAL: food or money
    utility: float = 0.0
    factors: dict[str, float] = {}
    duration_ticks: int = 4

    @property
    def target(self) -> str | None:
        return self.target_citizen_id or self.business_id or self.institution_id or self.location_id
