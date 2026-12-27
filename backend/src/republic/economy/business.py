"""Businesses: organizations that employ citizens, produce and sell goods."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field

from republic.institutions.organization import Organization


class BusinessKind(StrEnum):
    GROCERY = "grocery"  # buys food wholesale from the farm, sells retail
    FARM = "farm"  # turns labour (+ raw materials) into food
    WORKSHOP = "workshop"  # turns labour + timber from the wilds into raw materials


class DailyStats(BaseModel):
    revenue: int = 0
    wages_paid: int = 0
    purchases: int = 0
    units_sold: int = 0
    units_produced: int = 0
    worker_ticks: int = 0
    unpaid_worker_ticks: int = 0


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
    today: DailyStats = Field(default_factory=DailyStats)
    yesterday: DailyStats = Field(default_factory=DailyStats)
    unpaid_reported_day: int = -1

    @property
    def employee_ids(self) -> list[str]:
        return self.member_ids

    def shift_ticks(self, tick_minutes: int) -> int:
        return max(1, (self.shift_end_minute - self.shift_start_minute) // tick_minutes)

    def daily_payroll(self, tick_minutes: int, extra_employees: int = 0) -> int:
        workers = len(self.member_ids) + extra_employees
        return self.wage_per_tick * self.shift_ticks(tick_minutes) * workers

    def runway_days(self, tick_minutes: int, extra_employees: int = 0) -> float:
        payroll = self.daily_payroll(tick_minutes, extra_employees)
        if payroll <= 0:
            return float("inf")
        return self.balance / payroll
