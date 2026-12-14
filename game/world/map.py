"""The dungeon map: terrain, visibility memory, hazards, and rooms."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Iterator

from game.core.geom import DIRS4, Point, Rect
from game.core.rng import Rng
from game.world.tile import (
    TILE_DEFS,
    TileDef,
    TileType,
    tdef,
)


@dataclass
class Room:
    id: int
    x: int
    y: int
    w: int
    h: int
    kind: str = "normal"
    lit: bool = False
    name: str = ""
    data: dict = field(default_factory=dict)

    @property
    def rect(self) -> Rect:
        return Rect(self.x, self.y, self.w, self.h)

    @property
    def center(self) -> Point:
        return Point(self.x + self.w // 2, self.y + self.h // 2)

    def __contains__(self, pos) -> bool:
        return self.rect.__contains__(pos)


@dataclass
class Hazard:
    kind: str                  # fire | smoke | gas | electricity | acid | frost
    ttl: int
    potency: int = 1
    element: str = ""
    bright: int = 0

    def copy(self) -> "Hazard":
        return Hazard(self.kind, self.ttl, self.potency, self.element, self.bright)


class GameMap:
    """A square-ish tile grid with FOV memory and transient hazards."""

    def __init__(self, width: int = 80, height: int = 34, fill: int = TileType.WALL):
        self.width = width
        self.height = height
        n = width * height
        self.tiles: list[int] = [int(fill)] * n
        self.visible = bytearray(n)
        self.seen = bytearray(n)
        self.light = bytearray(n)
        self.memory: list[int] = [int(TileType.VOID)] * n
        self.memory_light = bytearray(n)
        self.rooms: list[Room] = []
        self.hazards: dict[tuple[int, int], Hazard] = {}
        self.biome_id = "crypt"
        self.depth = 1
        self.ambient_light = 38
        self.theme: dict = {}
        self.up_pos: Point | None = None
        self.down_pos: Point | None = None
        self.player_start: Point | None = None
        self.special: dict = {}

    # ------------------------------------------------------------- indexing
    def idx(self, x: int, y: int) -> int:
        return y * self.width + x

    def in_bounds(self, pos) -> bool:
        x, y = int(pos[0]), int(pos[1])
        return 0 <= x < self.width and 0 <= y < self.height

    def tile_at(self, pos) -> int:
        x, y = int(pos[0]), int(pos[1])
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.tiles[y * self.width + x]
        return int(TileType.VOID)

    def tile_def(self, pos) -> TileDef:
        return tdef(self.tile_at(pos))

    def set_tile(self, pos, tile: int) -> None:
        x, y = int(pos[0]), int(pos[1])
        if 0 <= x < self.width and 0 <= y < self.height:
            self.tiles[y * self.width + x] = int(tile)

    def at(self, pos) -> int:
        return self.tile_at(pos)

    def __getitem__(self, pos) -> int:
        return self.tile_at(pos)

    def __setitem__(self, pos, tile: int) -> None:
        self.set_tile(pos, tile)

    # ------------------------------------------------------------- physical
    def is_walkable(self, pos) -> bool:
        if not self.in_bounds(pos):
            return False
        return tdef(self.tiles[int(pos[1]) * self.width + int(pos[0])]).walkable

    def is_transparent(self, pos) -> bool:
        if not self.in_bounds(pos):
            return False
        return tdef(self.tiles[int(pos[1]) * self.width + int(pos[0])]).transparent

    def is_liquid(self, pos) -> str:
        if not self.in_bounds(pos):
            return ""
        return tdef(self.tiles[int(pos[1]) * self.width + int(pos[0])]).liquid

    def is_flammable(self, pos) -> bool:
        if not self.in_bounds(pos):
            return False
        return tdef(self.tiles[int(pos[1]) * self.width + int(pos[0])]).flammable

    def is_visible(self, pos) -> bool:
        if not self.in_bounds(pos):
            return False
        return bool(self.visible[int(pos[1]) * self.width + int(pos[0])])

    def is_seen(self, pos) -> bool:
        if not self.in_bounds(pos):
            return False
        return bool(self.seen[int(pos[1]) * self.width + int(pos[0])])

    def light_at(self, pos) -> int:
        if not self.in_bounds(pos):
            return 0
        return self.light[int(pos[1]) * self.width + int(pos[0])]

    def set_visible(self, pos, value: bool = True) -> None:
        if self.in_bounds(pos):
            self.visible[int(pos[1]) * self.width + int(pos[0])] = 1 if value else 0

    def clear_visibility(self) -> None:
        self.visible = bytearray(self.width * self.height)

    def remember_visible(self) -> None:
        """Copy currently visible tiles into long-term memory."""
        for i, vis in enumerate(self.visible):
            if vis:
                self.seen[i] = 1
                self.memory[i] = self.tiles[i]
                self.memory_light[i] = self.light[i]

    # ---------------------------------------------------------------- doors
    def is_door(self, pos) -> bool:
        return bool(tdef(self.tile_at(pos)).door)

    def door_state(self, pos) -> str:
        return tdef(self.tile_at(pos)).door

    def open_door(self, pos) -> bool:
        if self.door_state(pos) in ("closed", "locked"):
            self.set_tile(pos, TileType.DOOR_OPEN)
            return True
        return False

    def close_door(self, pos) -> bool:
        if self.door_state(pos) == "open":
            self.set_tile(pos, TileType.DOOR_CLOSED)
            return True
        return False

    # ---------------------------------------------------------------- rooms
    def room_at(self, pos) -> Room | None:
        px, py = int(pos[0]), int(pos[1])
        for room in self.rooms:
            if room.x <= px < room.x + room.w and room.y <= py < room.y + room.h:
                return room
        return None

    def add_room(self, room: Room) -> Room:
        room.id = len(self.rooms)
        self.rooms.append(room)
        return room

    def room_is_lit(self, pos) -> bool:
        room = self.room_at(pos)
        return bool(room and room.lit)

    # -------------------------------------------------------------- hazards
    def hazard_at(self, pos) -> Hazard | None:
        return self.hazards.get((int(pos[0]), int(pos[1])))

    def add_hazard(self, pos, hazard: Hazard) -> None:
        if self.in_bounds(pos):
            self.hazards[(int(pos[0]), int(pos[1]))] = hazard

    def remove_hazard(self, pos) -> None:
        self.hazards.pop((int(pos[0]), int(pos[1])), None)

    def static_lights(self) -> list[tuple[Point, int, str]]:
        lights: list[tuple[Point, int, str]] = []
        for y in range(self.height):
            row = y * self.width
            for x in range(self.width):
                d = TILE_DEFS.get(self.tiles[row + x])
                if d is not None and d.light:
                    lights.append((Point(x, y), d.light, d.color))
        for (x, y), hz in self.hazards.items():
            if hz.bright:
                lights.append((Point(x, y), hz.bright, "#ff8c42"))
        return lights

    # ------------------------------------------------------------- geometry
    def iter_points(self) -> Iterator[Point]:
        for y in range(self.height):
            for x in range(self.width):
                yield Point(x, y)

    def walkable_points(self) -> list[Point]:
        return [Point(i % self.width, i // self.width)
                for i, t in enumerate(self.tiles) if tdef(t).walkable]

    def floor_points(self) -> list[Point]:
        out: list[Point] = []
        for i, t in enumerate(self.tiles):
            d = tdef(t)
            if d.walkable and not d.door and t not in (
                TileType.STAIRS_DOWN, TileType.STAIRS_UP
            ):
                out.append(Point(i % self.width, i // self.width))
        return out

    def random_point(self, rng: Rng, predicate: Callable[[Point], bool]) -> Point | None:
        points = [p for p in self.iter_points() if predicate(p)]
        if not points:
            return None
        return rng.choice(points)

    def free_adjacent(self, pos) -> Point | None:
        p = Point(int(pos[0]), int(pos[1]))
        for dx, dy in DIRS4:
            q = Point(p.x + dx, p.y + dy)
            if self.is_walkable(q):
                return q
        return None

    def bounds(self) -> Rect:
        return Rect(0, 0, self.width, self.height)

    def occupancy_snapshot(self) -> bytearray:
        """Bitmask of seen+visible cells, useful for minimap caching."""
        snap = bytearray(self.width * self.height)
        for i in range(len(snap)):
            snap[i] = (self.seen[i] << 1) | self.visible[i]
        return snap

    def describe(self, pos) -> str:
        d = self.tile_def(pos)
        bits = [d.description or d.name]
        hz = self.hazard_at(pos)
        if hz:
            bits.append(f"{hz.kind} swirls here")
        return " ".join(bits)
