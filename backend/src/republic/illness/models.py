"""An illness: who has it, and the tally for the town."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Illness(BaseModel):
    """What someone is going through right now."""

    since_tick: int
    until_tick: int
    # How hard it hits them: 1 is an average case.
    severity: float = Field(gt=0.0)
    caught_from: str | None = None  # None: it came from outside the town


class IllnessStats(BaseModel):
    cases: int = 0
    caught_from_others: int = 0
    recovered: int = 0
    died: int = 0  # while ill, of whatever cause
