"""Simulation time, independent of wall-clock time."""

from __future__ import annotations

from datetime import datetime, timedelta

from pydantic import BaseModel


class SimClock(BaseModel):
    tick: int = 0
    tick_minutes: int = 15
    start_time: datetime

    @property
    def now(self) -> datetime:
        return self.start_time + timedelta(minutes=self.tick * self.tick_minutes)

    def time_at(self, tick: int) -> datetime:
        """The simulated time at the start of `tick`."""
        return self.start_time + timedelta(minutes=tick * self.tick_minutes)

    @property
    def ticks_per_day(self) -> int:
        return (24 * 60) // self.tick_minutes

    @property
    def minute_of_day(self) -> int:
        now = self.now
        return now.hour * 60 + now.minute

    @property
    def day(self) -> int:
        """Whole simulated days elapsed since the start (0-based)."""
        return (self.tick * self.tick_minutes) // (24 * 60)

    def ticks_for_minutes(self, minutes: int) -> int:
        return max(1, minutes // self.tick_minutes)

    def is_minute(self, minute_of_day: int) -> bool:
        """True on the tick whose interval contains `minute_of_day`."""
        start = self.minute_of_day
        return start <= minute_of_day < start + self.tick_minutes

    def in_window(self, start_minute: int, end_minute: int) -> bool:
        m = self.minute_of_day
        if start_minute <= end_minute:
            return start_minute <= m < end_minute
        return m >= start_minute or m < end_minute
