"""A* pathfinding on the tile grid.

The grid is static during a run, so paths are cached by (start, goal).
Neighbour order is fixed, which makes the chosen path deterministic when
several paths have equal cost.
"""

from __future__ import annotations

import heapq

from republic.world.grid import Grid, Tile

_NEIGHBOURS: tuple[tuple[int, int], ...] = ((1, 0), (-1, 0), (0, 1), (0, -1))


class Pathfinder:
    def __init__(self, grid: Grid, cache_size: int = 50_000) -> None:
        self.grid = grid
        self._cache: dict[tuple[Tile, Tile], tuple[Tile, ...] | None] = {}
        self._cache_size = cache_size
        w, h = grid.width, grid.height
        # Flat cost array: -1 = impassable. Faster than looking up characters.
        self._costs: list[int] = []
        for y in range(h):
            for x in range(w):
                c = grid.cost(x, y)
                self._costs.append(-1 if c is None else c)

    def path(self, start: Tile, goal: Tile) -> tuple[Tile, ...] | None:
        """Tiles to walk from `start` (excluded) to `goal` (included).

        Returns an empty tuple if already there and None if unreachable.
        The start tile may be impassable (a citizen inside a building); the
        goal must be passable.
        """
        if start == goal:
            return ()
        key = (start, goal)
        if key in self._cache:
            return self._cache[key]
        result = self._search(start, goal)
        if len(self._cache) >= self._cache_size:
            self._cache.clear()
        self._cache[key] = result
        return result

    def path_cost(self, path: tuple[Tile, ...]) -> int:
        w = self.grid.width
        return sum(self._costs[y * w + x] for x, y in path)

    def _search(self, start: Tile, goal: Tile) -> tuple[Tile, ...] | None:
        w, h = self.grid.width, self.grid.height
        gx, gy = goal
        if not (0 <= gx < w and 0 <= gy < h) or self._costs[gy * w + gx] < 0:
            return None
        sx, sy = start
        if not (0 <= sx < w and 0 <= sy < h):
            return None
        start_i = sy * w + sx
        goal_i = gy * w + gx
        g_score: dict[int, int] = {start_i: 0}
        came_from: dict[int, int] = {}
        counter = 0
        open_heap: list[tuple[int, int, int]] = [(0, counter, start_i)]
        closed: set[int] = set()  # ints only: iteration order is never used
        while open_heap:
            _, _, current = heapq.heappop(open_heap)
            if current == goal_i:
                return self._reconstruct(came_from, current, start_i)
            if current in closed:
                continue
            closed.add(current)
            cx, cy = current % w, current // w
            for dx, dy in _NEIGHBOURS:
                nx, ny = cx + dx, cy + dy
                if not (0 <= nx < w and 0 <= ny < h):
                    continue
                ni = ny * w + nx
                cost = self._costs[ni]
                if cost < 0 or ni in closed:
                    continue
                tentative = g_score[current] + cost
                if tentative < g_score.get(ni, 1 << 60):
                    g_score[ni] = tentative
                    came_from[ni] = current
                    counter += 1
                    heuristic = abs(nx - gx) + abs(ny - gy)  # admissible: min cost is 1
                    heapq.heappush(open_heap, (tentative + heuristic, counter, ni))
        return None

    def _reconstruct(self, came_from: dict[int, int], current: int, start: int) -> tuple[Tile, ...]:
        w = self.grid.width
        out: list[Tile] = []
        while current != start:
            out.append((current % w, current // w))
            current = came_from[current]
        out.reverse()
        return tuple(out)
