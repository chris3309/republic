"""Businesses: organizations that employ citizens, produce and sell goods."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from republic.institutions.organization import Organization
from republic.minds.models import DecidedBy


class BusinessKind(StrEnum):
    GROCERY = "grocery"  # buys food wholesale from the farm, sells retail
    FARM = "farm"  # turns labour (+ raw materials) into food
    WORKSHOP = "workshop"  # turns labour + timber from the wilds into raw materials


# Standard public hours, also used to set the shifts at founding.
SHIFT = {
    BusinessKind.GROCERY: (10 * 60, 18 * 60),
    BusinessKind.FARM: (7 * 60, 15 * 60),
    BusinessKind.WORKSHOP: (7 * 60, 15 * 60),
}


class BusinessStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"  # wound down (bankrupt, or no owner left); kept for history


class PricingChoice(BaseModel):
    """An owner's latest daily pricing decision, with the factors behind it."""

    day: int
    choice: str  # "hold" | "raise" | "cut" | "undercut"
    old_price: int
    new_price: int
    options: dict[str, float] = {}  # option -> utility
    factors: dict[str, float] = {}  # factors of the chosen option
    decided_by: DecidedBy = "rules"


class DailyStats(BaseModel):
    revenue: int = 0
    wages_paid: int = 0
    purchases: int = 0
    units_sold: int = 0
    units_produced: int = 0
    worker_ticks: int = 0
    unpaid_worker_ticks: int = 0

    @property
    def profit(self) -> int:
        """Revenue minus wages and purchases (a hook for a future profit tax)."""
        return self.revenue - self.wages_paid - self.purchases


class Business(Organization):
    business_kind: BusinessKind
    location_id: str
    product: str  # resource it sells
    price: int  # unit price of its product
    wage_per_tick: int
    max_employees: int
    open_positions: int = 0
    shift_start_minute: int
    shift_end_minute: int
    production_progress: float = 0.0
    raw_progress: float = 0.0
    demand_ema: float = 0.0  # units sold per day, smoothed
    profit_ema: float = 0.0  # revenue minus wages and purchases per day, smoothed
    today: DailyStats = Field(default_factory=DailyStats)
    yesterday: DailyStats = Field(default_factory=DailyStats)
    unpaid_reported_day: int = -1
    # Ownership (citizen-founded businesses; see economy/enterprise.py). The
    # town's founding businesses have no owner.
    owner_id: str | None = None
    founder_id: str | None = None
    status: BusinessStatus = BusinessStatus.OPEN
    founded_tick: int | None = None
    closed_tick: int | None = None
    closure_reason: str | None = None
    # Wages owed to staff of an owned business (citizen id -> credits), paid
    # back before the owner draws anything, and first in a wind-down.
    arrears: dict[str, int] = {}
    insolvent_days: int = 0
    capital_invested: int = 0  # founding capital plus owner injections
    owner_drawn: int = 0  # everything the owner has taken out
    pricing: PricingChoice | None = None

    @property
    def is_open(self) -> bool:
        return self.status == BusinessStatus.OPEN

    @property
    def is_owned(self) -> bool:
        return self.founder_id is not None

    @property
    def employee_ids(self) -> list[str]:
        return self.member_ids

    def shift_ticks(self, tick_minutes: int) -> int:
        return max(1, (self.shift_end_minute - self.shift_start_minute) // tick_minutes)

    @property
    def staff_ids(self) -> list[str]:
        """Employees other than the owner (who may also work here)."""
        return [cid for cid in self.member_ids if cid != self.owner_id]

    def daily_payroll(self, tick_minutes: int, extra_employees: int = 0) -> int:
        workers = len(self.member_ids) + extra_employees
        return self.wage_per_tick * self.shift_ticks(tick_minutes) * workers

    def runway_days(self, tick_minutes: int, extra_employees: int = 0) -> float:
        payroll = self.daily_payroll(tick_minutes, extra_employees)
        if payroll <= 0:
            return float("inf")
        return self.balance / payroll
