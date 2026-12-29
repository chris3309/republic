"""Agreements: promises, deals and appointments between citizens.

An `Agreement` is a set of `Term`s. Each term is one thing one citizen owes:

- **deliver**: give `quantity` credits or food to another citizen, either at
  once (when the deal is struck) or in a handover window at a place;
- **attend**: be at a place during a window (a meeting).

The engine tracks every open term, moves goods only through the ledger, and
decides at the end of each window whether the term was kept, broken or lapsed
(the debtor came with the goods but the other side never showed up). Words in
a conversation only *propose* terms; nothing happens until the engine forms
the agreement and, later, sees the term carried out.

Other systems can build on this: a lease is a repeating `deliver` of credits
(`period_ticks`, `periods`), a job offer a repeating `deliver` of wages
against a repeating `attend` at the workplace. See `keeping.make_agreement`.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

CREDITS = "credits"


class TermKind(StrEnum):
    DELIVER = "deliver"
    ATTEND = "attend"


class TermStatus(StrEnum):
    OPEN = "open"
    KEPT = "kept"
    BROKEN = "broken"
    # The debtor came to the handover with the goods; the other side did not.
    LAPSED = "lapsed"
    # A party died before the term was due.
    VOID = "void"


class AgreementKind(StrEnum):
    TRADE = "trade"  # food for credits, both at once
    CREDIT = "credit"  # food now, payment later
    SERVICE = "service"  # payment now, food brought later
    PROMISE = "promise"  # food brought later, nothing in return
    MEETING = "meeting"  # both meet at a place and time
    OTHER = "other"  # made by another system (lease, job offer...)


class Term(BaseModel):
    id: str
    kind: TermKind
    from_id: str  # who owes it
    to_id: str  # who it is owed to (for attend: the person they meet)
    resource: str | None = None  # "credits" or a ledger resource such as "food"
    quantity: int = 0
    location_id: str | None = None  # handover or meeting place; None = anywhere
    window_start: int = 0
    window_end: int = 0  # the deadline (exclusive)
    # Repeating terms (rent, wages): the window moves on by `period_ticks`
    # after each period, `periods` times in all. 0 means a one-off term.
    period_ticks: int = 0
    periods: int = 1
    periods_done: int = 0
    # Whether the debtor meant it when they agreed. Private to the engine: the
    # other side only ever sees what the debtor does.
    sincere: bool = True
    status: TermStatus = TermStatus.OPEN
    # Seen at the place during the current window.
    debtor_attended: bool = False
    creditor_attended: bool = False
    # Next tick the debtor may decide again whether to hand over (once an hour).
    next_decision_tick: int = 0
    # A model mind made up its mind to hand this over when the other had left
    # already: it does so when they next meet.
    will_keep: bool = False
    settled_tick: int | None = None
    transaction_seqs: list[int] = []

    @property
    def immediate(self) -> bool:
        return self.window_end <= self.window_start


class Agreement(BaseModel):
    id: str
    kind: AgreementKind
    proposer_id: str
    parties: list[str]
    made_tick: int
    description: str  # written by the engine, never by a model
    terms: list[Term]
    conversation_id: str | None = None
    location_id: str | None = None
    closed_tick: int | None = None

    @property
    def open(self) -> bool:
        return any(t.status == TermStatus.OPEN for t in self.terms)

    @property
    def outcome(self) -> str:
        if self.open:
            return "open"
        statuses = [t.status for t in self.terms]
        if TermStatus.BROKEN in statuses:
            return "broken"
        if all(s == TermStatus.KEPT for s in statuses):
            return "kept"
        if TermStatus.VOID in statuses:
            return "void"
        return "lapsed"


class AgreementStats(BaseModel):
    made: int = 0
    declined: int = 0
    failed: int = 0  # accepted, but a party could not hand over at once
    by_kind: dict[str, int] = {}
    terms_kept: int = 0
    terms_broken: int = 0
    terms_lapsed: int = 0
    terms_void: int = 0
    # Broken terms whose debtor was reputation-immune (the Ring of Gyges).
    broken_unseen: int = 0
    word_passed: int = 0  # gossip about someone's word that changed a listener's mind


class AgreementsState(BaseModel):
    next_id: int = 0
    agreements: list[Agreement] = []  # open ones, and closed ones for `history_days`
    stats: AgreementStats = AgreementStats()
