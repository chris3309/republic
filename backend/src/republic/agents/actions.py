"""Atomic per-tick actions proposed by citizens and checked by the engine."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel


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
    FOUND = "found"  # found a business at the site the citizen stands on


class Action(BaseModel):
    citizen_id: str
    kind: ActionKind
    location_id: str | None = None
    target_citizen_id: str | None = None
    business_id: str | None = None
    quantity: int = 0
    # Free-form origin label ("routine", "utility", "cognition", "test").
    origin: str = "routine"
