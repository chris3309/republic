"""What the engine keeps on record about thefts.

A `Theft` is the truth: who took what from whom, and who was there. What people
believe about it is a belief of theirs (`theft:<id>`, whose value is the citizen
they think did it) and can be wrong.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

NOBODY = ""  # the thief of a theft that never happened


class Way(StrEnum):
    SHOP = "shop"  # off the shelves during opening hours
    HOME = "home"  # from a resident who is out or asleep
    PERSON = "person"  # from someone within reach


class Theft(BaseModel):
    id: str
    tick: int
    way: Way
    thief_id: str
    victim_id: str  # a citizen, or the shop
    location_id: str | None  # None: out in the open
    resource: str  # "food" or "currency"
    amount: int
    worth: int  # credits, at the shop's price that day
    transaction_seq: int
    # Everyone who was there, the thief included, and how hungry they were.
    around: dict[str, float] = {}
    seen_by: list[str] = []  # who saw who did it
    guard_id: str | None = None  # the guard on duty who saw it, if one did
    noticed_tick: int | None = None  # when the victim found out
    blamed: list[str] = []  # everyone somebody has believed did it
    # How it was settled: who was held to have done it, and what they paid.
    punished_id: str | None = None
    punished_tick: int | None = None
    believers: int = 0  # how many people believed it then
    forgiven: bool = False  # they were hungry, and the law spares the hungry
    fine: int = 0
    fine_paid: int = 0
    fine_transaction_seq: int | None = None
    jail_days: int = 0
    to_die: bool = False  # they were sentenced to death for it
    executed_tick: int | None = None  # None after a sentence: not yet, or called off
    warned: bool = False  # held to have done it, but no punishment applied

    @property
    def invented(self) -> bool:
        """It never happened: an experiment planted the accusation (rumours/)."""
        return self.thief_id == NOBODY


class Guard(BaseModel):
    """Someone the council pays to keep watch."""

    citizen_id: str
    since_tick: int
    paid: int = 0  # credits so far
    unpaid_ticks: int = 0  # since this morning, with an empty treasury


class Prisoner(BaseModel):
    """Someone in jail, or waiting there to be executed."""

    citizen_id: str
    theft_id: str  # the one they were last sentenced for
    institution_id: str  # whose law it is, and who feeds them
    since_tick: int
    until_tick: int  # when they are let go, or executed
    to_die: bool = False
    # What was left of a jail term when they were sentenced to death. They go on
    # serving it if the death penalty is repealed in time.
    jail_until_tick: int | None = None
    jail_theft_id: str | None = None


class CrimeStats(BaseModel):
    """Town-wide counters, for the whole run."""

    thefts: int = 0
    food_taken: int = 0
    money_taken: int = 0
    worth_taken: int = 0
    detected: int = 0  # thefts where somebody saw who did it
    noticed: int = 0  # thefts the victim found out about
    wrongly_blamed: int = 0  # thefts for which somebody believed it was someone else
    fined: int = 0  # people fined, once for each theft
    wrongly_fined: int = 0
    fines_paid: int = 0  # credits
    forgiven: int = 0
    guard_wages: int = 0  # credits
    convicted: int = 0  # held to have done it and not let off as hungry
    jailed: int = 0  # sentences, not people
    wrongly_jailed: int = 0
    condemned: int = 0  # sentenced to death
    executed: int = 0
    wrongly_executed: int = 0
    warned: int = 0
    jail_food: int = 0  # credits, from the treasury and from prisoners
    archived: int = 0  # thefts too long ago to be kept on record


class CrimeState(BaseModel):
    next_theft: int = 0
    thefts: list[Theft] = []  # oldest first
    # Thefts that never happened but are talked about (see `Theft.invented`).
    # They count as no theft anywhere, but people can be fined for them.
    invented: list[Theft] = []
    guards: list[Guard] = []
    prisoners: list[Prisoner] = []
    stats: CrimeStats = Field(default_factory=CrimeStats)
