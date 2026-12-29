"""Housing records: who owns each house, who rents it, and the market rules.

Houses are not ledger resources (they are never created or destroyed during
a run), so ownership is kept here as a title record per house with its full
history. Every credit that changes hands for a house (rent, a sale) still
moves through the ledger.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from republic.minds.models import DecidedBy


class Tenure(StrEnum):
    """How a citizen holds the place they live in (derived, never stored)."""

    OWNER = "owner"  # lives in a house they own
    TENANT = "tenant"  # adult in a rented house: shares the rent
    HOUSEHOLD = "household"  # lives rent-free in a house a family member or partner owns
    HOMELESS = "homeless"  # no house: sleeps rough


class TitleRecord(BaseModel):
    """One change of ownership."""

    tick: int
    from_id: str | None
    to_id: str
    price: int  # credits paid, 0 for founding grants and inheritance
    reason: str  # "founding" | "sale" | "inheritance" | "possession" | "claimed"


class Lease(BaseModel):
    """The rental agreement on one house.

    The tenants are the adults living in the house (they pay together); the
    landlord is the house's owner, so a lease passes with the house when it
    is sold or inherited. `origin` says how it began ("founding", "market",
    "owner_moved_out", "sale", "inheritance"; agreements made in conversation
    can add their own).
    """

    rent_per_day: int
    start_tick: int
    next_due_tick: int
    origin: str = "market"
    arrears: int = 0
    missed_payments: int = 0
    paid_total: int = 0


class Property(BaseModel):
    house_id: str
    owner_id: str
    # Asking rent for a new lease; the lease keeps its own agreed rent.
    rent_per_day: int
    value: int  # last sale price, or the starting price
    lease: Lease | None = None
    for_sale: bool = False
    asking_price: int = 0
    listed_tick: int | None = None
    vacant_since_tick: int | None = None
    history: list[TitleRecord] = []


class HousingRules(BaseModel):
    """Rules institutions may change during a run (a council's rent cap, a
    ban on evictions). The engine reads them every time it applies them."""

    rent_cap_per_day: int | None = None
    evictions: bool = True


class HousingStats(BaseModel):
    leases_signed: int = 0
    sales: int = 0
    evictions: int = 0
    moves: int = 0
    rent_paid: int = 0
    rent_paid_today: int = 0
    rent_missed: int = 0
    became_homeless: int = 0
    # People who looked for a place yesterday and found none they could take.
    unmet_seekers: int = 0


class HousingState(BaseModel):
    initialised: bool = False
    properties: list[Property] = []
    rules: HousingRules = Field(default_factory=HousingRules)
    stats: HousingStats = Field(default_factory=HousingStats)


class HousingPlan(BaseModel):
    """A citizen's latest daily housing decision, with its recorded factors."""

    day: int
    tenure: Tenure
    wants_move: bool = False
    move_probability: float = 0.0
    move_factors: dict[str, float] = {}
    # The options they knew of and how they scored them ("rent:<house>",
    # "buy:<house>", "family:<house>"), and what happened.
    options: dict[str, float] = {}
    choice: str | None = None
    outcome: str | None = None
    decided_by: DecidedBy = "rules"
    wants_investment: bool = False
    invest_probability: float = 0.0
    invest_factors: dict[str, float] = {}
