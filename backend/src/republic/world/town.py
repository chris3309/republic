"""The town: grid plus locations, with lookup helpers."""

from __future__ import annotations

from pydantic import BaseModel

from republic.world.grid import Grid, Location, LocationKind


class Town(BaseModel):
    grid: Grid
    locations: list[Location]

    def location(self, location_id: str) -> Location:
        for loc in self.locations:
            if loc.id == location_id:
                return loc
        raise KeyError(location_id)

    def by_kind(self, kind: LocationKind) -> list[Location]:
        return [loc for loc in self.locations if loc.kind == kind]

    def first(self, kind: LocationKind) -> Location:
        found = self.by_kind(kind)
        if not found:
            raise KeyError(kind)
        return found[0]
