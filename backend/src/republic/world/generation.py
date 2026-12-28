"""Procedural town generation.

Layout (west to east): woodland (the wilds), the town core (a grid of road
blocks), farm fields with a barn. The town square sits in the central block,
with the grocery and the park beside it. Remaining blocks hold houses (four
3x3 lots per block) or stay as empty land for future construction.

Everything is drawn from the `world` RNG stream, so the same seed yields the
same town.
"""

from __future__ import annotations

import math
import random
from collections import deque

from republic.world.grid import Location, LocationKind, MutableGrid, TileType
from republic.world.town import Town

BLOCK_W = 7  # interior width of a road block
BLOCK_H = 6  # interior height
WILDS_W = 9
FARM_W = 10

STREETS = [
    "Elm Row",
    "Mill Lane",
    "Ash Street",
    "Copper Way",
    "Linden Road",
    "Quarry Street",
    "Harrow Lane",
    "Bramble Road",
    "Fenwick Street",
    "Juniper Way",
    "Thistle Row",
    "Marlow Street",
]


def _grid_shape(blocks_needed: int) -> tuple[int, int]:
    cols = max(3, math.ceil(math.sqrt(blocks_needed)))
    rows = max(2, math.ceil(blocks_needed / cols))
    if cols * rows < blocks_needed + 1:
        rows += 1
    return cols, rows


def generate_town(
    population: int, house_capacity: int, rng: random.Random, extra_houses: int = 0
) -> Town:
    """`extra_houses` adds empty houses beyond what the founders need (housing
    market); they are placed after the occupied ones, further from the centre."""
    houses_needed = math.ceil(population / house_capacity) + extra_houses
    blocks_needed = 4 + math.ceil(houses_needed / 4)
    cols, rows = _grid_shape(blocks_needed)

    core_w = cols * (BLOCK_W + 1) + 1
    core_h = rows * (BLOCK_H + 1) + 1
    x0 = 1 + WILDS_W + 1
    y0 = 2
    width = x0 + core_w + FARM_W + 2
    height = y0 + core_h + 2

    for _attempt in range(20):
        town = _build(population, houses_needed, cols, rows, x0, y0, width, height, rng)
        if _all_reachable(town):
            return town
    raise RuntimeError("could not generate a connected town")


def _build(
    population: int,
    houses_needed: int,
    cols: int,
    rows: int,
    x0: int,
    y0: int,
    width: int,
    height: int,
    rng: random.Random,
) -> Town:
    g = MutableGrid(width, height)
    core_w = cols * (BLOCK_W + 1) + 1
    core_h = rows * (BLOCK_H + 1) + 1
    east_road = x0 + core_w - 1

    # Roads.
    for i in range(cols + 1):
        g.fill_rect(x0 + i * (BLOCK_W + 1), y0, 1, core_h, TileType.ROAD)
    for j in range(rows + 1):
        g.fill_rect(x0, y0 + j * (BLOCK_H + 1), core_w, 1, TileType.ROAD)

    locations: list[Location] = []

    # The wilds (woodland) west of town, with sparse trees and a pond.
    wx, wy, ww, wh = 1, y0, WILDS_W, core_h
    g.fill_rect(wx, wy, ww, wh, TileType.WOODLAND)
    wild_anchor = (wx + ww // 2, wy + wh // 2)
    for y in range(wy, wy + wh):
        for x in range(wx, wx + ww):
            if (x, y) != wild_anchor and rng.random() < 0.2:
                g.set(x, y, TileType.TREE)
    px, py = wx + 1 + rng.randrange(max(1, ww - 4)), wy + 1 + rng.randrange(max(1, wh // 3))
    g.fill_rect(px, py, 2, 2, TileType.WATER)
    g.set(*wild_anchor, TileType.WOODLAND)
    locations.append(
        Location(
            id="loc-wilds",
            kind=LocationKind.WILDS,
            name="The Old Wood",
            x=wx,
            y=wy,
            width=ww,
            height=wh,
            entrance=wild_anchor,
            is_building=False,
            capacity=population,
        )
    )

    # Farm fields east of town, with a barn on the east road.
    fx = east_road + 1
    g.fill_rect(fx, y0, FARM_W, core_h, TileType.FIELD)
    barn_y = y0 + core_h // 2 - 1
    g.fill_rect(fx, barn_y, 4, 3, TileType.BUILDING)
    barn_entrance = (fx, barn_y + 1)
    g.set(*barn_entrance, TileType.ENTRANCE)
    locations.append(
        Location(
            id="loc-farm",
            kind=LocationKind.FARM,
            name="Greenacre Farm",
            x=fx,
            y=barn_y,
            width=4,
            height=3,
            entrance=barn_entrance,
            is_building=True,
            capacity=population,
        )
    )

    # Assign special blocks.
    center = (cols // 2, rows // 2)
    grocery_block = (
        (center[0] + 1, center[1]) if center[0] + 1 < cols else (center[0] - 1, center[1])
    )
    park_block = (center[0], center[1] - 1) if center[1] - 1 >= 0 else (center[0], center[1] + 1)
    workshop_block = (0, center[1])
    special = [center, grocery_block, park_block, workshop_block]

    def block_origin(i: int, j: int) -> tuple[int, int]:
        return x0 + i * (BLOCK_W + 1) + 1, y0 + j * (BLOCK_H + 1) + 1

    # Town square: paved block.
    sx, sy = block_origin(*center)
    g.fill_rect(sx, sy, BLOCK_W, BLOCK_H, TileType.PAVING)
    locations.append(
        Location(
            id="loc-square",
            kind=LocationKind.SQUARE,
            name="Town Square",
            x=sx,
            y=sy,
            width=BLOCK_W,
            height=BLOCK_H,
            entrance=(sx + BLOCK_W // 2, sy + BLOCK_H // 2),
            is_building=False,
            capacity=population,
        )
    )

    # Park: lawn with a few trees and a small pond, centre kept clear.
    kx, ky = block_origin(*park_block)
    g.fill_rect(kx, ky, BLOCK_W, BLOCK_H, TileType.PARK)
    park_anchor = (kx + BLOCK_W // 2, ky + BLOCK_H // 2)
    for y in range(ky, ky + BLOCK_H):
        for x in range(kx, kx + BLOCK_W):
            edge = x in (kx, kx + BLOCK_W - 1) or y in (ky, ky + BLOCK_H - 1)
            if edge and rng.random() < 0.3:
                g.set(x, y, TileType.TREE)
    g.fill_rect(kx + 1, ky + 1, 2, 1, TileType.WATER)
    g.set(*park_anchor, TileType.PARK)
    locations.append(
        Location(
            id="loc-park",
            kind=LocationKind.PARK,
            name="Willow Park",
            x=kx,
            y=ky,
            width=BLOCK_W,
            height=BLOCK_H,
            entrance=park_anchor,
            is_building=False,
            capacity=population,
        )
    )

    # Grocery and workshop: 5x4 buildings with a door on the top edge.
    for block, loc_id, kind, name in (
        (grocery_block, "loc-grocery", LocationKind.GROCERY, "Corner Grocery"),
        (workshop_block, "loc-workshop", LocationKind.WORKSHOP, "Timberworks"),
    ):
        bx, by = block_origin(*block)
        g.fill_rect(bx + 1, by, 5, 4, TileType.BUILDING)
        door = (bx + 3, by)
        g.set(*door, TileType.ENTRANCE)
        locations.append(
            Location(
                id=loc_id,
                kind=kind,
                name=name,
                x=bx + 1,
                y=by,
                width=5,
                height=4,
                entrance=door,
                is_building=True,
                capacity=population,
            )
        )

    # Houses: fill blocks nearest the centre first (ties broken randomly).
    candidates = [(i, j) for j in range(rows) for i in range(cols) if (i, j) not in special]
    jitter = {c: rng.random() for c in candidates}
    candidates.sort(key=lambda c: (abs(c[0] - center[0]) + abs(c[1] - center[1]), jitter[c]))
    house_no = 0
    lot_no = 0
    street_numbers: dict[int, int] = {}
    for block in candidates:
        bx, by = block_origin(*block)
        lots = [(bx, by, True), (bx + 4, by, True), (bx, by + 3, False), (bx + 4, by + 3, False)]
        for lx, ly, faces_up in lots:
            door = (lx + 1, ly) if faces_up else (lx + 1, ly + 2)
            road_row = block[1] if faces_up else block[1] + 1
            street = STREETS[road_row % len(STREETS)]
            street_numbers[road_row] = street_numbers.get(road_row, 0) + 1
            number = street_numbers[road_row] * 2 + 1
            if house_no >= houses_needed:
                # Lots left over stay as empty land where citizens can build a
                # business (economy/enterprise.py). No random draws here, so
                # the rest of the town is the same as without them.
                lot_no += 1
                locations.append(
                    Location(
                        id=f"loc-lot-{lot_no:03d}",
                        kind=LocationKind.LOT,
                        name=f"Empty lot, {number} {street}",
                        address=f"{number} {street}",
                        x=lx,
                        y=ly,
                        width=3,
                        height=3,
                        entrance=door,
                        is_building=False,
                        capacity=0,
                    )
                )
                continue
            g.fill_rect(lx, ly, 3, 3, TileType.BUILDING)
            g.set(*door, TileType.ENTRANCE)
            house_no += 1
            locations.append(
                Location(
                    id=f"loc-house-{house_no:03d}",
                    kind=LocationKind.HOUSE,
                    name=f"{number} {street}",
                    x=lx,
                    y=ly,
                    width=3,
                    height=3,
                    entrance=door,
                    is_building=True,
                    capacity=0,  # set when residents are assigned
                )
            )

    if house_no < houses_needed:
        raise RuntimeError("town grid too small for the population")

    return Town(grid=g.freeze(), locations=locations)


def _all_reachable(town: Town) -> bool:
    grid = town.grid
    start = town.first(LocationKind.SQUARE).entrance
    seen = {start[1] * grid.width + start[0]}
    queue: deque[tuple[int, int]] = deque([start])
    while queue:
        x, y = queue.popleft()
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            nx, ny = x + dx, y + dy
            if grid.passable(nx, ny) and (ny * grid.width + nx) not in seen:
                seen.add(ny * grid.width + nx)
                queue.append((nx, ny))
    return all((loc.entrance[1] * grid.width + loc.entrance[0]) in seen for loc in town.locations)
