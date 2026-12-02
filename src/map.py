"""Floor maps.

A map is a grid of characters:
  '#' wall    '.' floor    'S' start    'D' stairs down    'B' boss
  'C' chest   'H' healing spring (paid full HP/MP restore)
  'E' exit/goal marker (floor 3, behind the boss)

Maps are data-driven: assets/maps/floor1.json etc. override the
builtins below.  A JSON map is {"name": ..., "grid": ["####...", ...],
"chests": [{"x":..,"y":..,"item":"Medicine"}], "boss": {"x":..,"y":..}}.
If a JSON map is missing/invalid the builtin is used and a warning
is logged by the asset loader.
"""
from __future__ import annotations

FLOOR1 = [
    "##############",
    "#S..H#......##",
    "#....#..C...##",
    "#.##...##...##",
    "#.#....#....##",
    "#.#.##.#.##.##",
    "#...#..#....##",
    "##..#..###..##",
    "#...#......C##",
    "#.#####.##..##",
    "#.....#...#.##",
    "#.C...#...#.##",
    "#.....#..D..##",
    "##############",
]
FLOOR2 = [
    "##############",
    "#S..#....#...#",
    "#...#..#.#.C.#",
    "#.###..#.#...#",
    "#.....#...#..#",
    "#.##..#.###..#",
    "#.#...#.#....#",
    "#.#.###.#.##.#",
    "#...#...#....#",
    "###.#.###.##.#",
    "#C..#.....#..#",
    "#.###.##..#..#",
    "#....#...#D..#",
    "##############",
]
FLOOR3 = [
    "##############",
    "#S...#......##",
    "#.##.#..##..##",
    "#....#..#..C##",
    "##.###..#...##",
    "#....#..##..##",
    "#.##...#...###",
    "#.#.##.#.#..##",
    "#.#....#.#..##",
    "#.######.#.###",
    "#C....#..#..##",
    "#.##..#..#B.##",
    "#....#...#..##",
    "##############",
]
BUILTIN_MAPS = [FLOOR1, FLOOR2, FLOOR3]

# (x, y) chest contents per floor, matching the 'C' tiles above.
BUILTIN_CHESTS = [
    [{"x": 8, "y": 2, "item": "Medicine"}, {"x": 11, "y": 8, "item": "Life Stone"}, {"x": 2, "y": 11, "item": "Macca x80"}],
    [{"x": 11, "y": 2, "item": "Chakra Drop"}, {"x": 1, "y": 10, "item": "Bead"}],
    [{"x": 11, "y": 3, "item": "Bead"}, {"x": 1, "y": 10, "item": "Life Stone"}],
]


class FloorMap:
    def __init__(self, grid, floor_index=0, chests=None, name=""):
        # Normalise ragged grids: pad short rows with '#' (wall) to the
        # widest row. Without this, tile_at/is_wall index a short row
        # past its end and the automap crashes with IndexError.
        width = max((len(row) for row in grid), default=0)
        self.grid = [list(row) + ["#"] * (width - len(row)) for row in grid]
        self.h = len(self.grid)
        self.w = width
        self.floor_index = floor_index
        self.name = name or f"Floor {floor_index + 1}"
        self.chests = list(chests or [])
        self.opened_chests = set()
        # Tiles the player has stepped on (fog of war for the automap).
        self.visited = set()
        self.start = self._find("S") or (1, 1)
        self.stairs = self._find("D")
        self.boss_pos = self._find("B")
        # Healing-spring tiles ('H'): stepping on one opens the paid
        # full-restore menu (see Game). A list, so custom maps may
        # place more than one.
        self.heal_tiles = self._find_all("H")

    def _find(self, ch):
        for y, row in enumerate(self.grid):
            for x, c in enumerate(row):
                if c == ch:
                    return (x, y)
        return None

    def _find_all(self, ch):
        return [(x, y) for y, row in enumerate(self.grid)
                for x, c in enumerate(row) if c == ch]

    def is_wall(self, x, y):
        if x < 0 or y < 0 or x >= self.w or y >= self.h:
            return True
        if x >= len(self.grid[y]):
            return True
        return self.grid[y][x] == "#"

    def is_walkable(self, x, y):
        return not self.is_wall(x, y)

    def tile_at(self, x, y):
        if x < 0 or y < 0 or x >= self.w or y >= self.h:
            return "#"
        if x >= len(self.grid[y]):
            return "#"
        return self.grid[y][x]

    def chest_at(self, x, y):
        for i, c in enumerate(self.chests):
            if c["x"] == x and c["y"] == y and i not in self.opened_chests:
                return i, c
        return None, None

    def mark_visited(self, x, y):
        """Record that the player stepped on tile (x, y)."""
        self.visited.add((x, y))

    def is_revealed(self, x, y):
        """Fog of war: a tile shows on the automap if the player has
        stepped on it or on any of its four orthogonal neighbours, so
        corridor walls appear as you walk past them."""
        if (x, y) in self.visited:
            return True
        return any((x + dx, y + dy) in self.visited
                   for dx, dy in ((0, -1), (1, 0), (0, 1), (-1, 0)))

    @classmethod
    def builtin(cls, floor_index):
        idx = max(0, min(floor_index, len(BUILTIN_MAPS) - 1))
        chests = BUILTIN_CHESTS[idx] if idx < len(BUILTIN_CHESTS) else []
        return cls(BUILTIN_MAPS[idx], floor_index=idx, chests=chests)

    @classmethod
    def from_json(cls, data, floor_index=0):
        grid = data.get("grid")
        if not grid:
            raise ValueError("map JSON has no 'grid'")
        chests = data.get("chests", [])
        return cls(grid, floor_index=floor_index, chests=chests,
                   name=data.get("name", f"Floor {floor_index + 1}"))
