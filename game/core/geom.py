"""Geometry: points, rectangles, lines, and A* pathfinding.

Coordinates are integer tile coordinates.  x grows right, y grows down.
Everything here is dependency-free so every subsystem can share it.
"""
from __future__ import annotations

import heapq
import math
from typing import Callable, Iterable, Iterator, NamedTuple, Sequence


class Point(NamedTuple):
    x: int
    y: int

    def __add__(self, other):  # type: ignore[override]
        ox, oy = _pair(other)
        return Point(self.x + ox, self.y + oy)

    def __sub__(self, other):  # type: ignore[override]
        ox, oy = _pair(other)
        return Point(self.x - ox, self.y - oy)

    def scaled(self, k: int) -> "Point":
        return Point(self.x * k, self.y * k)

    def chebyshev(self, other: "PointLike") -> int:
        ox, oy = _pair(other)
        return max(abs(self.x - ox), abs(self.y - oy))

    def manhattan(self, other: "PointLike") -> int:
        ox, oy = _pair(other)
        return abs(self.x - ox) + abs(self.y - oy)

    def distance(self, other: "PointLike") -> float:
        ox, oy = _pair(other)
        return math.hypot(self.x - ox, self.y - oy)

    def neighbors(self, diagonal: bool = True) -> Iterator["Point"]:
        dirs = DIRS8 if diagonal else DIRS4
        for dx, dy in dirs:
            yield Point(self.x + dx, self.y + dy)

    def to_tuple(self) -> tuple[int, int]:
        return (self.x, self.y)


PointLike = Point | tuple[int, int]


def _pair(p: PointLike) -> tuple[int, int]:
    if isinstance(p, Point):
        return p.x, p.y
    return int(p[0]), int(p[1])


def p(x: int, y: int) -> Point:
    return Point(x, y)


DIRS8: tuple[tuple[int, int], ...] = (
    (0, -1), (1, -1), (1, 0), (1, 1),
    (0, 1), (-1, 1), (-1, 0), (-1, -1),
)
DIRS4: tuple[tuple[int, int], ...] = ((0, -1), (1, 0), (0, 1), (-1, 0))

DIR_NAMES: dict[tuple[int, int], str] = {
    (0, -1): "north", (1, -1): "northeast", (1, 0): "east", (1, 1): "southeast",
    (0, 1): "south", (-1, 1): "southwest", (-1, 0): "west", (-1, -1): "northwest",
}

# Classic vi-style movement keys.
KEY_DIRS: dict[str, tuple[int, int]] = {
    "h": (-1, 0), "j": (0, 1), "k": (0, -1), "l": (1, 0),
    "y": (-1, -1), "u": (1, -1), "b": (-1, 1), "n": (1, 1),
}


class Rect:
    """A rectangular room / region of tiles (inclusive bounds)."""
    __slots__ = ("x", "y", "w", "h")

    def __init__(self, x: int, y: int, w: int, h: int):
        self.x, self.y, self.w, self.h = x, y, w, h

    @property
    def x2(self) -> int:
        return self.x + self.w - 1

    @property
    def y2(self) -> int:
        return self.y + self.h - 1

    def __contains__(self, pt: PointLike) -> bool:
        px, py = _pair(pt)
        return self.x <= px <= self.x2 and self.y <= py <= self.y2

    def __iter__(self) -> Iterator[Point]:
        for yy in range(self.y, self.y + self.h):
            for xx in range(self.x, self.x + self.w):
                yield Point(xx, yy)

    def __repr__(self) -> str:
        return f"Rect({self.x},{self.y},{self.w}x{self.h})"

    @property
    def center(self) -> Point:
        return Point(self.x + self.w // 2, self.y + self.h // 2)

    @property
    def area(self) -> int:
        return self.w * self.h

    def intersects(self, other: "Rect", pad: int = 0) -> bool:
        return not (
            self.x - pad > other.x2 or other.x - pad > self.x2
            or self.y - pad > other.y2 or other.y - pad > self.y2
        )

    def inner(self, margin: int = 1) -> "Rect":
        return Rect(self.x + margin, self.y + margin,
                    max(0, self.w - margin * 2), max(0, self.h - margin * 2))

    def points(self) -> list[Point]:
        return list(self)

    def clamp(self, pt: PointLike) -> Point:
        px, py = _pair(pt)
        return Point(min(max(px, self.x), self.x2), min(max(py, self.y), self.y2))

    def expanded(self, n: int) -> "Rect":
        return Rect(self.x - n, self.y - n, self.w + n * 2, self.h + n * 2)


def chebyshev(a: PointLike, b: PointLike) -> int:
    ax, ay = _pair(a)
    bx, by = _pair(b)
    return max(abs(ax - bx), abs(ay - by))


def manhattan(a: PointLike, b: PointLike) -> int:
    ax, ay = _pair(a)
    bx, by = _pair(b)
    return abs(ax - bx) + abs(ay - by)


def bresenham(a: PointLike, b: PointLike) -> list[Point]:
    """All cells on the line from a to b, inclusive, 8-connected."""
    x0, y0 = _pair(a)
    x1, y1 = _pair(b)
    pts: list[Point] = []
    dx = abs(x1 - x0)
    dy = -abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx + dy
    while True:
        pts.append(Point(x0, y0))
        if x0 == x1 and y0 == y1:
            break
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy
    return pts


def line_of_sight(
    a: PointLike, b: PointLike, transparent: Callable[[Point], bool]
) -> bool:
    """True when every cell between a and b (exclusive endpoints) is transparent."""
    pts = bresenham(a, b)
    for cell in pts[1:-1]:
        if not transparent(cell):
            return False
    return True


def astar(
    start: PointLike,
    goal: PointLike,
    passable: Callable[[Point], bool],
    cost: Callable[[Point], float] | None = None,
    max_nodes: int = 20000,
    diagonal: bool = True,
) -> list[Point] | None:
    """A* over integer tiles.  Returns the path *excluding* start, or None.

    ``passable`` must accept the goal as well.  Diagonals do not cut corners.
    """
    s, g = Point(*_pair(start)), Point(*_pair(goal))
    if s == g:
        return []
    if not passable(g):
        return None
    dirs = DIRS8 if diagonal else DIRS4
    open_heap: list[tuple[float, int, Point]] = []
    counter = 0
    heapq.heappush(open_heap, (0.0, counter, s))
    came: dict[Point, Point] = {}
    gscore: dict[Point, float] = {s: 0.0}
    closed: set[Point] = set()
    nodes = 0

    def heuristic(a: Point, b: Point) -> float:
        dx, dy = abs(a.x - b.x), abs(a.y - b.y)
        if diagonal:
            return max(dx, dy) + (math.sqrt(2) - 1) * min(dx, dy)
        return dx + dy

    while open_heap:
        _, _, cur = heapq.heappop(open_heap)
        if cur in closed:
            continue
        closed.add(cur)
        if cur == g:
            path: list[Point] = []
            while cur != s:
                path.append(cur)
                cur = came[cur]
            path.reverse()
            return path
        nodes += 1
        if nodes > max_nodes:
            return None
        base = gscore[cur]
        for dx, dy in dirs:
            nb = Point(cur.x + dx, cur.y + dy)
            if nb in closed or not passable(nb):
                continue
            if dx and dy:
                # no corner cutting through impassable orthogonal tiles
                if not passable(Point(cur.x + dx, cur.y)) or not passable(Point(cur.x, cur.y + dy)):
                    continue
            step = (math.sqrt(2) if (dx and dy) else 1.0)
            if cost is not None:
                step *= max(0.1, cost(nb))
            ng = base + step
            if ng < gscore.get(nb, float("inf")):
                gscore[nb] = ng
                came[nb] = cur
                counter += 1
                heapq.heappush(open_heap, (ng + heuristic(nb, g), counter, nb))
    return None


def flood_fill(
    start: PointLike, passable: Callable[[Point], bool], max_cells: int = 25000
) -> set[Point]:
    """4-connected flood fill; returns reachable cells including start."""
    s = Point(*_pair(start))
    if not passable(s):
        return set()
    seen = {s}
    stack = [s]
    while stack and len(seen) < max_cells:
        cur = stack.pop()
        for dx, dy in DIRS4:
            nb = Point(cur.x + dx, cur.y + dy)
            if nb not in seen and passable(nb):
                seen.add(nb)
                stack.append(nb)
    return seen


def spiral(origin: PointLike, radius: int) -> Iterator[Point]:
    """Yield cells in expanding Chebyshev rings around origin."""
    ox, oy = _pair(origin)
    yield Point(ox, oy)
    for r in range(1, radius + 1):
        for x in range(ox - r, ox + r + 1):
            yield Point(x, oy - r)
            yield Point(x, oy + r)
        for y in range(oy - r + 1, oy + r):
            yield Point(ox - r, y)
            yield Point(ox + r, y)


def weighted_center(points: Sequence[Point]) -> Point:
    if not points:
        return Point(0, 0)
    return Point(int(sum(q.x for q in points) / len(points)),
                 int(sum(q.y for q in points) / len(points)))
