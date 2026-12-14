"""Arena generator (boss fight arenas).

Used for dedicated boss floors or special encounters. Open, structured arena
with pillars, hazards, and tactical terrain.
"""
from __future__ import annotations

from game.core.geom import Point, Rect, DIRS4, DIRS8
from game.core.rng import Rng
from game.world.map import GameMap, Room
from game.world.tile import TileType
from game.world.worldgen import Generation, MonsterSpawn, ItemSpawn, TrapSpawn, FeatureSpawn
from game.world.worldgen.base import (
    carve_rect, find_walkable_area, validate_spawns,
    create_generation_result, pick_monsters_for_floor, pick_items_for_floor,
    CONTENT,
)
from game.world.worldgen import register_generator


@register_generator("arena")
def generate_arena(rng: Rng, biome: dict, depth: int, width: int = 80, height: int = 34) -> Generation:
    """Generate a boss arena."""
    map_ = GameMap(width, height, fill=TileType.WALL)
    arena_rng = rng.derive("arena")
    spawn_rng = rng.derive("spawns")
    stair_rng = rng.derive("stairs")

    # ---------------------------------------------------------------- arena floor
    # Large central chamber
    arena_w = min(60, width - 10)
    arena_h = min(24, height - 6)
    arena_x = (width - arena_w) // 2
    arena_y = (height - arena_h) // 2

    arena_rect = Rect(arena_x, arena_y, arena_w, arena_h)
    carve_rect(map_, arena_rect, TileType.FLOOR)

    arena_room = Room(id=0, x=arena_x, y=arena_y, w=arena_w, h=arena_h, kind="arena")
    map_.add_room(arena_room)

    # ---------------------------------------------------------------- arena features
    # Pillars for cover
    pillar_count = arena_rng.randint(4, 8)
    for _ in range(pillar_count):
        px = arena_rng.randint(arena_x + 2, arena_x + arena_w - 3)
        py = arena_rng.randint(arena_y + 2, arena_y + arena_h - 3)
        if map_.tile_at((px, py)) == TileType.FLOOR:
            map_.set_tile((px, py), TileType.PILLAR)

    # Hazard zones (lava, chasm, etc. based on biome)
    biome_id = biome.get("id", "crypt")
    hazard_tile = TileType.SPIKE_FLOOR
    if "lava" in biome_id:
        hazard_tile = TileType.LAVA
    elif "flooded" in biome_id:
        hazard_tile = TileType.DEEP_WATER
    elif "ice" in biome_id:
        hazard_tile = TileType.ICE
    elif "void" in biome_id:
        hazard_tile = TileType.CHASM

    # Hazard patches near edges
    for _ in range(arena_rng.randint(2, 4)):
        hx = arena_rng.randint(arena_x + 1, arena_x + arena_w - 2)
        hy = arena_rng.randint(arena_y + 1, arena_y + arena_h - 2)
        if map_.tile_at((hx, hy)) == TileType.FLOOR:
            # Small hazard patch
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    nx, ny = hx + dx, hy + dy
                    if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.FLOOR:
                        if arena_rng.chance(0.4):
                            map_.set_tile((nx, ny), hazard_tile)

    # ---------------------------------------------------------------- stairs
    # Player starts at bottom center
    player_start = Point(arena_x + arena_w // 2, arena_y + arena_h - 3)
    map_.set_tile(player_start, TileType.FLOOR)

    # Down stairs at top center (boss area)
    down_pos = Point(arena_x + arena_w // 2, arena_y + 2)
    map_.set_tile(down_pos, TileType.FLOOR)  # Boss will be here

    # Up stairs
    up_pos = None
    if depth > 1:
        up_pos = Point(arena_x + arena_w // 2, arena_y + arena_h - 2)

    if depth == 27:
        down_pos = None

    # ---------------------------------------------------------------- spawns
    monster_spawns: list[MonsterSpawn] = []
    item_spawns: list[ItemSpawn] = []
    trap_spawns: list[TrapSpawn] = []
    feature_spawns: list[FeatureSpawn] = []

    # Minions around arena edges
    minion_positions = [
        Point(arena_x + 3, arena_y + 3),
        Point(arena_x + arena_w - 4, arena_y + 3),
        Point(arena_x + 3, arena_y + arena_h - 4),
        Point(arena_x + arena_w - 4, arena_y + arena_h - 4),
    ]
    for pos in minion_positions:
        if map_.in_bounds(pos) and map_.tile_at(pos) == TileType.FLOOR:
            monster_spawns.append(MonsterSpawn(
                def_id=pick_monsters_for_floor(spawn_rng, depth, biome_id, 1)[0],
                pos=pos
            ))

    # Boss at down_pos
    boss_arena = None
    if depth in (5, 10, 15, 20, 25, 27):
        boss_data = CONTENT.boss_for_floor(depth)
        if boss_data:
            boss_id = boss_data["id"]
            monster_spawns.append(MonsterSpawn(def_id=boss_id, pos=down_pos, boss=True))
            boss_arena = {"room": {"x": arena_x, "y": arena_y, "w": arena_w, "h": arena_h},
                          "boss_id": boss_id}

    # Few items near player start
    for _ in range(spawn_rng.randint(1, 2)):
        ix = spawn_rng.randint(arena_x + arena_w // 2 - 3, arena_x + arena_w // 2 + 3)
        iy = spawn_rng.randint(arena_y + arena_h - 5, arena_y + arena_h - 2)
        if map_.in_bounds((ix, iy)) and map_.tile_at((ix, iy)) == TileType.FLOOR:
            item_spawns.append(ItemSpawn(pos=Point(ix, iy),
                base_id=pick_items_for_floor(spawn_rng, depth, biome_id, 1)[0]))

    return create_generation_result(
        map_=map_,
        rng=rng,
        biome=biome,
        depth=depth,
        player_start=player_start,
        up_pos=up_pos,
        down_pos=down_pos,
        monster_spawns=monster_spawns,
        item_spawns=item_spawns,
        trap_spawns=trap_spawns,
        feature_spawns=feature_spawns,
        special_rooms=[arena_room],
        boss_arena=boss_arena,
        notes={"generator": "arena"},
    )