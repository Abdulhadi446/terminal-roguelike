"""Room-grid generator (default)."""
from __future__ import annotations

import random

from game.core.geom import Point, Rect
from game.world.tile import TileType
from game.world.worldgen.base import (
    Generation,
    carve_corridor,
    carve_rect,
    create_generation_result,
    pick_items_for_floor,
    pick_monsters_for_floor,
    place_stairs,
    random_pos_in_room,
    random_walkable_pos,
    validate_spawns,
)


def generate(rng, biome, depth: int, width: int, height: int) -> Generation:
    from game.world.map import GameMap, Room

    game_map = GameMap(width, height, fill=TileType.WALL)
    params = biome.get("params", {}) or {}
    room_density = float(params.get("room_density", 0.5))
    lit_rooms_chance = float(params.get("lit_rooms", 0.2))

    rooms: list[Room] = []
    attempts = max(10, int(20 * room_density) + 8)
    for _ in range(attempts):
        rw = rng.randint(4, max(4, min(11, width // 7)))
        rh = rng.randint(4, max(4, min(9, height // 6)))
        rx = rng.randint(1, max(1, width - rw - 2))
        ry = rng.randint(1, max(1, height - rh - 2))
        rect = Rect(rx, ry, rw, rh)
        if any(rect.intersects(r.rect, pad=1) for r in rooms):
            continue
        room = Room(id=len(rooms), x=rx, y=ry, w=rw, h=rh, kind="normal",
                    lit=rng.chance(lit_rooms_chance), name=f"room{len(rooms)}")
        carve_rect(game_map, rect, TileType.FLOOR)
        game_map.add_room(room)
        rooms.append(room)

    if not rooms:
        # Fallback: carve a single central room
        rect = Rect(width // 2 - 6, height // 2 - 4, 12, 8)
        room = Room(id=0, x=rect.x, y=rect.y, w=rect.w, h=rect.h, lit=True, name="chamber")
        carve_rect(game_map, rect, TileType.FLOOR)
        game_map.add_room(room)
        rooms = [room]

    # Connect rooms by corridors
    for i in range(1, len(rooms)):
        a = rooms[i - 1].center
        b = rooms[i].center
        carve_corridor(game_map, a, b)

    up_pos, down_pos = place_stairs(game_map, rng, None, None)
    player_start = rooms[0].center if rooms else Point(width // 2, height // 2)

    from game.world.worldgen.base import MonsterSpawn, ItemSpawn, TrapSpawn, FeatureSpawn

    monster_spawns = []
    item_spawns = []
    trap_spawns = []
    feature_spawns = []
    used: set[Point] = {player_start}
    if up_pos:
        used.add(up_pos)
    if down_pos:
        used.add(down_pos)

    count_m = max(4, int(len(rooms) * 1.5) + depth // 2)
    for _ in range(count_m):
        room = rng.choice(rooms)
        pos = random_pos_in_room(game_map, room, rng, exclude=used)
        if pos is None:
            continue
        for m in pick_monsters_for_floor(rng, depth, biome.get("id", "crypt"), 1):
            monster_spawns.append(MonsterSpawn(def_id=m, pos=pos))
            used.add(pos)
            break

    count_i = max(2, len(rooms) // 2 + 1)
    for _ in range(count_i):
        room = rng.choice(rooms)
        pos = random_pos_in_room(game_map, room, rng, exclude=used)
        if pos is None:
            continue
        bases = pick_items_for_floor(rng, depth, biome.get("id", "crypt"), 1)
        if bases:
            item_spawns.append(ItemSpawn(pos=pos, base_id=bases[0]))
        else:
            item_spawns.append(ItemSpawn(pos=pos, category="potion"))
        used.add(pos)

    trap_count = max(0, depth // 4)
    for _ in range(trap_count):
        room = rng.choice(rooms)
        pos = random_pos_in_room(game_map, room, rng, exclude=used)
        if pos and game_map.tile_at(pos) == TileType.FLOOR:
            trap_spawns.append(TrapSpawn(kind=rng.choice(["spike", "gas", "acid", "arrow"]),
                                         pos=pos, potency=max(1, depth // 6), hidden=rng.chance(0.7)))
            used.add(pos)

    if rng.chance(0.35):
        room = rng.choice(rooms[1:] or rooms)
        pos = random_pos_in_room(game_map, room, rng, exclude=used)
        if pos:
            feature_spawns.append(FeatureSpawn(kind="shrine", pos=pos))
            used.add(pos)
    if rng.chance(0.45):
        room = rng.choice(rooms[1:] or rooms)
        pos = random_pos_in_room(game_map, room, rng, exclude=used)
        if pos:
            feature_spawns.append(FeatureSpawn(kind="chest", pos=pos,
                                               meta={"locked": rng.chance(0.35), "trapped": rng.chance(0.25), "gold": rng.randint(5, 30)}))
            used.add(pos)
    if rng.chance(0.25):
        room = rng.choice(rooms)
        pos = random_pos_in_room(game_map, room, rng, exclude=used)
        if pos:
            feature_spawns.append(FeatureSpawn(kind="campfire", pos=pos))
            used.add(pos)

    return create_generation_result(
        game_map, rng, biome, depth, player_start, up_pos, down_pos,
        monster_spawns, item_spawns, trap_spawns, feature_spawns, rooms, None, {}
    )