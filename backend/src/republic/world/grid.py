"""The tile grid and the locations placed on it.

The grid is stored as a list of strings, one character per tile, which keeps
snapshots and API payloads compact and easy to eyeball.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel

Tile = tuple[int, int]


class TileType(StrEnum):
    GRASS = "g"
    ROAD = "r"
    PAVING = "s"  # town square paving
    BUILDING = "b"  # building footprint (impassable)
    ENTRANCE = "e"  # building door (passable)
    FIELD = "f"  # farm field
    WOODLAND = "w"  # wild land: forage and timber
    PARK = "p"  # park lawn
    TREE = "t"  # impassable tree
    WATER = "a"  # impassable pond


# Movement cost of entering a tile. None = impassable.
TILE_COST: dict[str, int | None] = {
    TileType.GRASS: 2,
    TileType.ROAD: 1,
    TileType.PAVING: 1,
    TileType.BUILDING: None,
    TileType.ENTRANCE: 1,
    TileType.FIELD: 3,
    TileType.WOODLAND: 3,
    TileType.PARK: 2,
    TileType.TREE: None,
    TileType.WATER: None,
}


class LocationKind(StrEnum):
    HOUSE = "house"
    GROCERY = "grocery"
    FARM = "farm"
    WORKSHOP = "workshop"
    PARK = "park"
    SQUARE = "square"
    WILDS = "wilds"
    LOT = "lot"  # empty building land where a citizen can found a business
    VACANT = "vacant"  # premises left empty by a closed business
    JAIL = "jail"  # only in towns whose council may jail or execute thieves (crime/)


class Location(BaseModel):
    """A building or open area that citizens can travel to.

    `entrance` is the tile a citizen must stand on to be "at" the location.
    For open areas it is a central tile inside the area.
    """

    id: str
    kind: LocationKind
    name: str
    x: int
    y: int
    width: int
    height: int
    entrance: Tile
    is_building: bool
    capacity: int
    business_id: str | None = None
    # Street address of a building plot (lots and the premises built on them).
    address: str | None = None

    def contains(self, tile: Tile) -> bool:
        tx, ty = tile
        return self.x <= tx < self.x + self.width and self.y <= ty < self.y + self.height


class Grid(BaseModel):
    width: int
    height: int
    rows: list[str]

    def tile(self, x: int, y: int) -> str:
        return self.rows[y][x]

    def in_bounds(self, x: int, y: int) -> bool:
        return 0 <= x < self.width and 0 <= y < self.height

    def cost(self, x: int, y: int) -> int | None:
        return TILE_COST[self.rows[y][x]]

    def passable(self, x: int, y: int) -> bool:
        return self.in_bounds(x, y) and self.cost(x, y) is not None


class MutableGrid:
    """Builder used only during town generation."""

    def __init__(self, width: int, height: int, fill: TileType = TileType.GRASS) -> None:
        self.width = width
        self.height = height
        self.cells: list[list[str]] = [[fill.value] * width for _ in range(height)]

    def set(self, x: int, y: int, tile: TileType) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            self.cells[y][x] = tile.value

    def get(self, x: int, y: int) -> str:
        return self.cells[y][x]

    def fill_rect(self, x: int, y: int, w: int, h: int, tile: TileType) -> None:
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                self.set(xx, yy, tile)

    def freeze(self) -> Grid:
        return Grid(width=self.width, height=self.height, rows=["".join(row) for row in self.cells])
