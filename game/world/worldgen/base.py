"""Shared utilities and base classes for biome generators."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Callable

from game.core.data import CONTENT
from game.core.geom import Point, Rect, DIRS4, DIRS8, flood_fill, astar, manhattan
from game.core.rng import Rng
from game.world.map import GameMap, Room
from game.world.tile import TileType, TILE_DEFS, is_walkable, is_liquid
from game.world.worldgen import (
    Generation, MonsterSpawn, ItemSpawn, TrapSpawn, FeatureSpawn,
    register_generator,
)


# --------------------------------------------------------------------------- constants
# Trap kinds from components.py Trap component
VALID_TRAP_KINDS = {"spike", "gas", "pit", "teleport", "alarm", "acid", "arrow"}

# Feature kinds from components.py Feature component and factory
VALID_FEATURE_KINDS = {
    "shop", "shrine", "alchemy", "chest", "lever", "portal",
    "vault", "puzzle", "fountain", "campfire", "brazier", "altar", "mirror", "throne",
}

# Monster categories for spawning
MONSTER_CATEGORIES = {
    "common": ["potion", "scroll", "wand", "food", "ingredient"],
    "equipment": ["weapon", "armor", "helm", "gloves", "boots", "shield", "ring", "amulet"],
    "consumable": ["potion", "scroll", "wand", "food"],
}


# --------------------------------------------------------------------------- helpers
def carve_rect(map_: GameMap, rect: Rect, tile: int = TileType.FLOOR) -> None:
    """Fill a rectangle with a tile type."""
    for y in range(rect.y, rect.y + rect.h):
        for x in range(rect.x, rect.x + rect.w):
            if map_.in_bounds((x, y)):
                map_.set_tile((x, y), tile)


def carve_corridor(map_: GameMap, a: Point, b: Point, tile: int = TileType.FLOOR) -> None:
    """Carve an L-shaped corridor between two points."""
    x, y = a.x, a.y
    # Horizontal first
    step = 1 if b.x > x else -1
    for xx in range(x, b.x + step, step):
        if map_.in_bounds((xx, y)):
            map_.set_tile((xx, y), tile)
    # Then vertical
    step = 1 if b.y > y else -1
    for yy in range(y, b.y + step, step):
        if map_.in_bounds((b.x, yy)):
            map_.set_tile((b.x, yy), tile)


def carve_corridor_diagonal(map_: GameMap, a: Point, b: Point, tile: int = TileType.FLOOR) -> None:
    """Carve a corridor using Bresenham line."""
    from game.core.geom import bresenham
    for p in bresenham(a, b):
        if map_.in_bounds(p):
            map_.set_tile(p, tile)


def place_door(map_: GameMap, pos: Point, locked: bool = False, secret: bool = False) -> bool:
    """Place a door at pos if it's a wall or floor between two walkable areas."""
    if not map_.in_bounds(pos):
        return False
    # Check if it connects two walkable areas (horizontal or vertical)
    h_walkable = (
        map_.in_bounds((pos.x - 1, pos.y)) and is_walkable(map_.tile_at((pos.x - 1, pos.y))) and
        map_.in_bounds((pos.x + 1, pos.y)) and is_walkable(map_.tile_at((pos.x + 1, pos.y)))
    )
    v_walkable = (
        map_.in_bounds((pos.x, pos.y - 1)) and is_walkable(map_.tile_at((pos.x, pos.y - 1))) and
        map_.in_bounds((pos.x, pos.y + 1)) and is_walkable(map_.tile_at((pos.x, pos.y + 1)))
    )
    if not (h_walkable or v_walkable):
        return False
    if secret:
        map_.set_tile(pos, TileType.SECRET_DOOR)
    elif locked:
        map_.set_tile(pos, TileType.DOOR_LOCKED)
    else:
        map_.set_tile(pos, TileType.DOOR_CLOSED)
    return True


def find_walkable_area(map_: GameMap, start: Point) -> set[Point]:
    """Return all walkable tiles reachable from start (4-connected)."""
    def passable(p: Point) -> bool:
        return map_.in_bounds(p) and is_walkable(map_.tile_at(p))
    return flood_fill(start, passable, max_cells=map_.width * map_.height)


def ensure_connected(map_: GameMap, start: Point, targets: list[Point]) -> None:
    """Carve corridors to ensure all targets are reachable from start."""
    for target in targets:
        path = astar(start, target, lambda p: map_.in_bounds(p) and is_walkable(map_.tile_at(p)))
        if path is None:
            # Force carve a direct corridor
            carve_corridor(map_, start, target)


def random_walkable_pos(map_: GameMap, rng: Rng, exclude: set[Point] | None = None) -> Point | None:
    """Pick a random walkable position not in exclude."""
    exclude = exclude or set()
    candidates = [
        Point(x, y) for y in range(map_.height) for x in range(map_.width)
        if is_walkable(map_.tile_at((x, y))) and Point(x, y) not in exclude
    ]
    if not candidates:
        return None
    return rng.choice(candidates)


def random_pos_in_room(map_: GameMap, room: Room, rng: Rng, margin: int = 1,
                       exclude: set[Point] | None = None) -> Point | None:
    """Pick a random walkable position inside a room's inner area."""
    exclude = exclude or set()
    inner = room.rect.inner(margin)
    candidates = [
        p for p in inner
        if map_.in_bounds(p) and is_walkable(map_.tile_at(p)) and p not in exclude
    ]
    if not candidates:
        return None
    return rng.choice(candidates)


def distance_to_nearest_wall(map_: GameMap, pos: Point, max_dist: int = 10) -> int:
    """Distance from pos to nearest non-walkable tile (4-connected)."""
    from collections import deque
    q = deque([(pos, 0)])
    seen = {pos}
    while q:
        p, d = q.popleft()
        if d >= max_dist:
            continue
        if not is_walkable(map_.tile_at(p)):
            return d
        for dx, dy in DIRS4:
            nb = Point(p.x + dx, p.y + dy)
            if map_.in_bounds(nb) and nb not in seen:
                seen.add(nb)
                q.append((nb, d + 1))
    return max_dist


def place_stairs(map_: GameMap, rng: Rng, up_pos: Point | None, down_pos: Point | None) -> tuple[Point | None, Point | None]:
    """Place up/down stairs, return actual positions."""
    floor_pts = [p for p in map_.floor_points() if map_.tile_at(p) == TileType.FLOOR]
    if up_pos is None and floor_pts:
        up_pos = rng.choice(floor_pts)
    if down_pos is None and floor_pts:
        # pick different from up
        candidates = [p for p in floor_pts if p != up_pos]
        if candidates:
            down_pos = rng.choice(candidates)
        elif floor_pts:
            down_pos = floor_pts[0]
    if up_pos is not None and map_.in_bounds(up_pos):
        map_.set_tile(up_pos, TileType.STAIRS_UP)
        map_.up_pos = up_pos
    else:
        map_.up_pos = None
    if down_pos is not None and map_.in_bounds(down_pos):
        map_.set_tile(down_pos, TileType.STAIRS_DOWN)
        map_.down_pos = down_pos
    else:
        map_.down_pos = None
    return map_.up_pos, map_.down_pos


def pick_monsters_for_floor(rng: Rng, depth: int, biome_id: str, count: int) -> list[str]:
    """Pick monster def_ids appropriate for depth and biome."""
    candidates = CONTENT.monsters_for(depth, biome_id, include_boss=False)
    if not candidates:
        # Fallback: any non-boss monster at this depth
        candidates = CONTENT.monsters_for(depth, None, include_boss=False)
    if not candidates:
        return []
    # Weight by depth appropriateness (prefer monsters whose range centers near depth)
    weighted = []
    for m in candidates:
        lo, hi = (m.get("depth") or [1, 27])[:2]
        center = (lo + hi) / 2
        weight = 1.0 / (1.0 + abs(center - depth) * 0.3)
        weighted.append((m["id"], weight))
    return [rng.weighted(weighted) for _ in range(count)]


def pick_items_for_floor(rng: Rng, depth: int, biome_id: str, count: int, category: str | None = None) -> list[str]:
    """Pick item base_ids appropriate for depth and biome."""
    candidates = CONTENT.items_for(depth, category, biome_id)
    if not candidates:
        return []
    return [rng.choice(candidates)["id"] for _ in range(count)]


def add_special_room(map_: GameMap, rng: Rng, kind: str, pos: Point, size: tuple[int, int] = (5, 5),
                     tile: int = TileType.FLOOR, door_pos: Point | None = None,
                     locked: bool = False, secret: bool = False) -> Room:
    """Carve a special room and optionally place a door."""
    w, h = size
    x, y = pos.x - w // 2, pos.y - h // 2
    rect = Rect(max(1, x), max(1, y), w, h)
    # Clamp to map bounds
    if rect.x + rect.w >= map_.width - 1:
        rect.x = map_.width - 1 - rect.w
    if rect.y + rect.h >= map_.height - 1:
        rect.y = map_.height - 1 - rect.h
    carve_rect(map_, rect, tile)
    room = Room(id=len(map_.rooms), x=rect.x, y=rect.y, w=rect.w, h=rect.h, kind=kind)
    map_.add_room(room)
    if door_pos:
        place_door(map_, door_pos, locked=locked, secret=secret)
    return room


def scatter_items_in_room(map_: GameMap, room: Room, rng: Rng, depth: int, biome_id: str,
                          count: int, exclude: set[Point], spawns: list[ItemSpawn],
                          category: str | None = None) -> None:
    """Place item spawns randomly in a room."""
    inner = room.rect.inner(1)
    candidates = [p for p in inner if is_walkable(map_.tile_at(p)) and p not in exclude]
    if not candidates:
        return
    rng.shuffle(candidates)
    item_ids = pick_items_for_floor(rng, depth, biome_id, min(count, len(candidates)), category)
    for i, item_id in enumerate(item_ids):
        if i >= len(candidates):
            break
        spawns.append(ItemSpawn(pos=candidates[i], base_id=item_id))
        exclude.add(candidates[i])


def scatter_monsters_in_room(map_: GameMap, room: Room, rng: Rng, depth: int, biome_id: str,
                             count: int, exclude: set[Point], spawns: list[MonsterSpawn],
                             boss: bool = False, boss_id: str | None = None) -> None:
    """Place monster spawns randomly in a room."""
    inner = room.rect.inner(1)
    candidates = [p for p in inner if is_walkable(map_.tile_at(p)) and p not in exclude]
    if not candidates:
        return
    rng.shuffle(candidates)
    if boss and boss_id:
        spawns.append(MonsterSpawn(def_id=boss_id, pos=candidates[0], boss=True))
        exclude.add(candidates[0])
        candidates = candidates[1:]
    monster_ids = pick_monsters_for_floor(rng, depth, biome_id, min(count, len(candidates)))
    for i, monster_id in enumerate(monster_ids):
        if i >= len(candidates):
            break
        spawns.append(MonsterSpawn(def_id=monster_id, pos=candidates[i]))
        exclude.add(candidates[i])


def scatter_traps_in_room(map_: GameMap, room: Room, rng: Rng, count: int,
                          exclude: set[Point], spawns: list[TrapSpawn],
                          trap_kinds: list[str] | None = None) -> None:
    """Place trap spawns randomly in a room."""
    inner = room.rect.inner(1)
    candidates = [p for p in inner if is_walkable(map_.tile_at(p)) and p not in exclude]
    if not candidates:
        return
    rng.shuffle(candidates)
    kinds = trap_kinds or list(VALID_TRAP_KINDS)
    for i in range(min(count, len(candidates))):
        spawns.append(TrapSpawn(kind=rng.choice(kinds), pos=candidates[i]))
        exclude.add(candidates[i])


def scatter_features_in_room(map_: GameMap, room: Room, rng: Rng, count: int,
                             exclude: set[Point], spawns: list[FeatureSpawn],
                             feature_kinds: list[str] | None = None) -> None:
    """Place feature spawns randomly in a room."""
    inner = room.rect.inner(1)
    candidates = [p for p in inner if is_walkable(map_.tile_at(p)) and p not in exclude]
    if not candidates:
        return
    rng.shuffle(candidates)
    kinds = feature_kinds or list(VALID_FEATURE_KINDS)
    for i in range(min(count, len(candidates))):
        spawns.append(FeatureSpawn(kind=rng.choice(kinds), pos=candidates[i]))
        exclude.add(candidates[i])


def validate_spawns(map_: GameMap, monster_spawns: list[MonsterSpawn],
                    item_spawns: list[ItemSpawn], trap_spawns: list[TrapSpawn],
                    feature_spawns: list[FeatureSpawn]) -> None:
    """Ensure no spawns overlap or are on invalid tiles."""
    occupied = set()
    for s in monster_spawns:
        if not map_.in_bounds(s.pos) or not is_walkable(map_.tile_at(s.pos)):
            raise ValueError(f"Monster spawn at {s.pos} on non-walkable tile")
        if s.pos in occupied:
            raise ValueError(f"Duplicate spawn at {s.pos}")
        occupied.add(s.pos)
    for s in item_spawns:
        if not map_.in_bounds(s.pos) or not is_walkable(map_.tile_at(s.pos)):
            raise ValueError(f"Item spawn at {s.pos} on non-walkable tile")
        if s.pos in occupied:
            raise ValueError(f"Duplicate spawn at {s.pos}")
        occupied.add(s.pos)
    for s in trap_spawns:
        if not map_.in_bounds(s.pos) or not is_walkable(map_.tile_at(s.pos)):
            raise ValueError(f"Trap spawn at {s.pos} on non-walkable tile")
        if s.pos in occupied:
            raise ValueError(f"Duplicate spawn at {s.pos}")
        occupied.add(s.pos)
    for s in feature_spawns:
        if not map_.in_bounds(s.pos) or not is_walkable(map_.tile_at(s.pos)):
            raise ValueError(f"Feature spawn at {s.pos} on non-walkable tile")
        if s.pos in occupied:
            raise ValueError(f"Duplicate spawn at {s.pos}")
        occupied.add(s.pos)


def create_generation_result(map_: GameMap, rng: Rng, biome: dict, depth: int,
                             player_start: Point, up_pos: Point | None, down_pos: Point | None,
                             monster_spawns: list[MonsterSpawn], item_spawns: list[ItemSpawn],
                             trap_spawns: list[TrapSpawn], feature_spawns: list[FeatureSpawn],
                             special_rooms: list[Room], boss_arena: dict | None = None,
                             notes: dict | None = None) -> Generation:
    """Finalize and validate the generation result."""
    # Set map metadata
    map_.depth = depth
    map_.biome_id = biome["id"]
    map_.ambient_light = biome.get("ambient", 38)
    map_.theme = biome.get("palette", {})
    map_.player_start = player_start
    map_.up_pos = up_pos
    map_.down_pos = down_pos
    map_.special = notes or {}

    # Validate all spawns
    validate_spawns(map_, monster_spawns, item_spawns, trap_spawns, feature_spawns)

    # Prove connectivity from player_start
    reachable = find_walkable_area(map_, player_start)
    walkable = set(map_.walkable_points())
    unreachable = walkable - reachable
    if unreachable:
        # Force-connect any unreachable areas (should not happen in correct generators)
        for p in unreachable:
            path = astar(player_start, p, lambda q: map_.in_bounds(q) and is_walkable(map_.tile_at(q)))
            if path:
                for step in path:
                    map_.set_tile(step, TileType.FLOOR)

    # Ensure stairs are reachable
    if up_pos and up_pos not in reachable:
        path = astar(player_start, up_pos, lambda q: map_.in_bounds(q) and is_walkable(map_.tile_at(q)))
        if path:
            for step in path:
                map_.set_tile(step, TileType.FLOOR)
    if down_pos and down_pos not in reachable:
        path = astar(player_start, down_pos, lambda q: map_.in_bounds(q) and is_walkable(map_.tile_at(q)))
        if path:
            for step in path:
                map_.set_tile(step, TileType.FLOOR)

    return Generation(
        map=map_,
        rooms=map_.rooms,
        player_start=player_start,
        up_pos=up_pos,
        down_pos=down_pos,
        monster_spawns=monster_spawns,
        item_spawns=item_spawns,
        trap_spawns=trap_spawns,
        feature_spawns=feature_spawns,
        special_rooms=special_rooms,
        boss_arena=boss_arena,
        notes=notes or {},
    )