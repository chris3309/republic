"""Institutions founded by citizens: councils (and, later, other kinds).

An `Institution` is an `Organization` with a decision procedure. It is never
scripted into the world: citizens found one through a founding drive at the
town square (see republic.institutions.civics), unless an experiment's
config installs a ruler at the start.

Everything here is plain data. The mechanics live in `civics.py` (founding,
membership, meetings, votes) and `rules.py` (the law types and how the engine
enforces them).
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

from republic.institutions.organization import Organization
from republic.minds.models import DecidedBy

VOTES_KEPT = 40
LAWS_HISTORY_KEPT = 40


class InstitutionKind(StrEnum):
    COUNCIL = "council"


class Procedure(StrEnum):
    """How an institution makes decisions."""

    # Members present at a meeting vote; a law passes with a majority of the
    # votes cast, if enough members are there (quorum). Leaders are elected.
    MAJORITY = "majority"
    # One ruler decides alone (an experiment's config-assigned ruler).
    DECREE = "decree"


class Law(BaseModel):
    """A rule in force, enacted by an institution and enforced by the engine."""

    id: str
    rule_type: str
    params: dict[str, int]
    title: str
    enacted_tick: int
    proposer_id: str | None = None
    votes_for: int = 0
    votes_against: int = 0
    # Running totals of what enforcement moved (credits or food units).
    collected: int = 0
    paid_out: int = 0
    repealed_tick: int | None = None


class VoteRecord(BaseModel):
    """One decision of an institution: an election, a law or a repeal."""

    tick: int
    day: int
    kind: str  # "law" | "repeal" | "election"
    title: str
    proposer_id: str | None = None
    rule_type: str | None = None
    params: dict[str, int] = {}
    yes_ids: list[str] = []
    no_ids: list[str] = []
    abstained: int = 0
    attendance: int = 0
    members: int = 0
    passed: bool = False
    # Elections: candidate id -> votes.
    tally: dict[str, int] = {}
    winner_id: str | None = None
    # The proposer's (or ruler's) recorded reasons, factor -> weight.
    factors: dict[str, float] = {}


class FoundingDrive(BaseModel):
    """Someone is gathering signatures to found an institution."""

    id: str
    kind: InstitutionKind
    organizer_id: str
    location_id: str
    signer_ids: list[str] = []
    needed: int
    started_tick: int
    expires_tick: int


class Ballot(BaseModel):
    """A vote that is still open: some members have a model mind and are
    thinking about it (minds/civic.py). The others voted at the meeting."""

    no: int
    action: str  # "law" | "repeal"
    rule_type: str
    params: dict[str, int]
    replaces_id: str | None
    title: str
    proposer_id: str
    factors: dict[str, float]  # the proposer's reasons
    attendance: int
    yes: list[str] = []
    no_votes: list[str] = []
    abstained: int = 0
    waiting: list[str] = []  # members who have not voted yet

    def count(self, voter_id: str, vote: str) -> None:
        if vote == "yes":
            self.yes.append(voter_id)
        elif vote == "no":
            self.no_votes.append(voter_id)
        else:
            self.abstained += 1


class Institution(Organization):
    institution_kind: InstitutionKind
    location_id: str
    procedure: Procedure = Procedure.MAJORITY
    founded_tick: int = 0
    founder_ids: list[str] = []
    leader_since_tick: int | None = None
    next_election_day: int = 0
    laws: list[Law] = []
    repealed: list[Law] = []
    votes: list[VoteRecord] = []
    meetings_held: int = 0
    meetings_failed: int = 0
    last_meeting_day: int = -1
    next_law_seq: int = 0
    ballots: list[Ballot] = []  # votes that are still open
    next_ballot: int = 0
    set_aside: int = 0  # credits in the treasury kept for today's guards (crime/)

    @property
    def to_spend(self) -> int:
        """What is left in the treasury for aid."""
        return max(0, self.balance - self.set_aside)

    def law_of(self, rule_type: str) -> Law | None:
        for law in self.laws:
            if law.rule_type == rule_type:
                return law
        return None

    def add_vote(self, record: VoteRecord) -> None:
        self.votes.append(record)
        if len(self.votes) > VOTES_KEPT:
            del self.votes[: len(self.votes) - VOTES_KEPT]


class CastVote(BaseModel):
    tick: int
    title: str
    vote: str  # "yes" | "no" | "abstain" | candidate id for elections
    support: float
    factors: dict[str, float] = {}


class CivicView(BaseModel):
    """An adult's latest view on having a council (decided daily at 06:00).

    `supports` is drawn from `probability`; the factors are the citizen's own
    reasons, computed from what they know. Members whose probability falls
    below the leave threshold quit the council.
    """

    day: int
    supports: bool
    probability: float
    factors: dict[str, float] = {}
    decided_by: DecidedBy = "rules"
    # Model minds also settle whether to found or join one. None: leave it to
    # the day's scores, as those who think by the rules do.
    joins: bool | None = None
    recent_votes: list[CastVote] = []
    # What a model mind means to table at today's meeting: the key of a proposal,
    # or "nothing". None: decided at the meeting, by the rules.
    proposal: str | None = None
    # Day this citizen last started a founding drive (for the cooldown).
    organised_day: int = -1000


class CivicStats(BaseModel):
    """Town-wide counters for analytics (cumulative unless noted)."""

    drives_started: int = 0
    drives_lapsed: int = 0
    institutions_founded: int = 0
    votes_held: int = 0
    laws_enacted: int = 0
    laws_repealed: int = 0
    taxes_collected: int = 0
    aid_paid: int = 0
    food_aid_units: int = 0
    # Reset each day at 06:00.
    taxes_today: int = 0
    aid_today: int = 0
