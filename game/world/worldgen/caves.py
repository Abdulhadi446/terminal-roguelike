"""Cellular automata cave generator (organic caverns).

Produces natural-looking cave systems with guaranteed connectivity.
"""
from __future__ import annotations

from game.core.geom import Point, Rect, DIRS4, DIRS8, flood_fill, astar
from game.core.rng import Rng
from game.world.map import GameMap, Room
from game.world.tile import TileType
from game.world.worldgen import Generation, MonsterSpawn, ItemSpawn, TrapSpawn, FeatureSpawn
from game.world.worldgen.base import (
    carve_rect, find_walkable_area, random_walkable_pos, random_pos_in_room,
    scatter_items_in_room, scatter_monsters_in_room, scatter_traps_in_room,
    scatter_features_in_room, pick_monsters_for_floor, pick_items_for_floor,
    validate_spawns, create_generation_result, ensure_connected,
    CONTENT,
)
from game.world.worldgen import register_generator


@register_generator("caves")
def generate_caves(rng: Rng, biome: dict, depth: int, width: int = 80, height: int = 34) -> Generation:
    """Generate organic caves using cellular automata."""
    map_ = GameMap(width, height, fill=TileType.WALL)
    params = biome.get("params", {})
    fill_prob = params.get("fill", 0.46)
    smooth_iterations = params.get("smooth", 4)

    # Derive RNG streams
    ca_rng = rng.derive("ca")
    smooth_rng = rng.derive("smooth")
    region_rng = rng.derive("regions")
    spawn_rng = rng.derive("spawns")
    special_rng = rng.derive("special")
    stair_rng = rng.derive("stairs")

    # ---------------------------------------------------------------- cellular automata
    # Initial random fill
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            if ca_rng.random() < fill_prob:
                map_.set_tile((x, y), TileType.FLOOR)
            else:
                map_.set_tile((x, y), TileType.WALL)

    # Smoothing iterations
    for _ in range(smooth_iterations):
        new_tiles = [row[:] for row in [map_.tiles[i:i+width] for i in range(0, len(map_.tiles), width)]]
        for y in range(1, height - 1):
            for x in range(1, width - 1):
                wall_count = 0
                for dy in (-1, 0, 1):
                    for dx in (-1, 0, 1):
                        if dx == 0 and dy == 0:
                            continue
                        nx, ny = x + dx, y + dy
                        if map_.tile_at((nx, ny)) == TileType.WALL:
                            wall_count += 1
                # Standard CA rule: become wall if 5+ walls, floor if 3 or fewer
                # Slightly biased to preserve floors
                if wall_count >= 5:
                    new_tiles[y][x] = TileType.WALL
                elif wall_count <= 3:
                    new_tiles[y][x] = TileType.FLOOR
                # else keep current
        # Flatten back
        for y in range(height):
            for x in range(width):
                map_.set_tile((x, y), new_tiles[y][x])

    # ---------------------------------------------------------------- ensure connectivity
    # Find all floor regions
    visited = set()
    regions: list[set[Point]] = []
    for y in range(height):
        for x in range(width):
            p = Point(x, y)
            if p in visited or map_.tile_at(p) != TileType.FLOOR:
                continue
            region = flood_fill(p, lambda q: map_.in_bounds(q) and map_.tile_at(q) == TileType.FLOOR)
            regions.append(region)
            visited.update(region)

    if not regions:
        # Fallback: carve a simple room
        carve_rect(map_, Rect(2, 2, width - 4, height - 4), TileType.FLOOR)
        regions = [set(map_.walkable_points())]

    # Sort regions by size, keep largest
    regions.sort(key=len, reverse=True)
    main_region = regions[0]

    # Connect other regions to main via corridors
    for region in regions[1:]:
        if len(region) < 10:
            # Too small, fill with walls
            for p in region:
                map_.set_tile(p, TileType.WALL)
            continue
        # Find closest points between regions
        best_dist = float("inf")
        best_pair = None
        for p1 in main_region:
            for p2 in region:
                d = p1.manhattan(p2)
                if d < best_dist:
                    best_dist = d
                    best_pair = (p1, p2)
        if best_pair:
            a, b = best_pair
            # Carve winding corridor
            carve_winding_corridor(map_, a, b, smooth_rng)

    # Re-find main region after connections
    main_region = max(
        (flood_fill(p, lambda q: map_.in_bounds(q) and map_.tile_at(q) == TileType.FLOOR)
         for p in main_region),
        key=len
    )

    # ---------------------------------------------------------------- identify cave "rooms" (chambers)
    # Find large open areas as chambers
    chambers: list[Room] = []
    chamber_visited = set()
    for p in main_region:
        if p in chamber_visited:
            continue
        # Flood fill to find contiguous open area
        area = flood_fill(p, lambda q: q in main_region)
        chamber_visited.update(area)
        if len(area) >= 30:
            # Bounding box
            min_x = min(q.x for q in area)
            max_x = max(q.x for q in area)
            min_y = min(q.y for q in area)
            max_y = max(q.y for q in area)
            chamber = Room(
                id=len(chambers),
                x=min_x, y=min_y,
                w=max_x - min_x + 1,
                h=max_y - min_y + 1,
                kind="chamber"
            )
            chambers.append(chamber)
            map_.add_room(chamber)

    if not chambers:
        # Fallback: whole map as one chamber
        chamber = Room(id=0, x=1, y=1, w=width-2, h=height-2, kind="chamber")
        chambers.append(chamber)
        map_.add_room(chamber)

    # ---------------------------------------------------------------- add cave features
    # Stalactites/stalagmites (pillars)
    for chamber in chambers:
        pillar_count = max(1, (chamber.w * chamber.h) // 80)
        for _ in range(pillar_count):
            px = region_rng.randint(chamber.x + 1, chamber.x + chamber.w - 2)
            py = region_rng.randint(chamber.y + 1, chamber.y + chamber.h - 2)
            if map_.tile_at((px, py)) == TileType.FLOOR and region_rng.chance(0.3):
                map_.set_tile((px, py), TileType.ROCK)

    # Underground pools (water)
    for chamber in chambers:
        if region_rng.chance(0.15):
            pool_size = region_rng.randint(3, min(6, chamber.w // 2, chamber.h // 2))
            px = region_rng.randint(chamber.x + 1, chamber.x + chamber.w - pool_size - 1)
            py = region_rng.randint(chamber.y + 1, chamber.y + chamber.h - pool_size - 1)
            for dy in range(pool_size):
                for dx in range(pool_size):
                    if map_.in_bounds((px + dx, py + dy)) and map_.tile_at((px + dx, py + dy)) == TileType.FLOOR:
                        if region_rng.chance(0.7):
                            map_.set_tile((px + dx, py + dy), TileType.WATER)

    # Fungus/moss patches
    for chamber in chambers:
        patch_count = max(1, (chamber.w * chamber.h) // 120)
        for _ in range(patch_count):
            px = region_rng.randint(chamber.x + 1, chamber.x + chamber.w - 2)
            py = region_rng.randint(chamber.y + 1, chamber.y + chamber.h - 2)
            if map_.tile_at((px, py)) == TileType.FLOOR and region_rng.chance(0.2):
                map_.set_tile((px, py), region_rng.choice([TileType.FUNGUS, TileType.MOSS]))

    # Rubble
    for chamber in chambers:
        for _ in range(max(1, (chamber.w * chamber.h) // 200)):
            px = region_rng.randint(chamber.x + 1, chamber.x + chamber.w - 2)
            py = region_rng.randint(chamber.y + 1, chamber.y + chamber.h - 2)
            if map_.tile_at((px, py)) == TileType.FLOOR and region_rng.chance(0.15):
                map_.set_tile((px, py), TileType.RUBBLE)

    # ---------------------------------------------------------------- stairs & player start
    # Player start in largest chamber
    start_chamber = max(chambers, key=lambda c: c.w * c.h)
    player_start = random_pos_in_room(map_, start_chamber, stair_rng, margin=2) or start_chamber.center

    # Down stairs in farthest chamber
    farthest_chamber = max(chambers, key=lambda c: player_start.manhattan(c.center))
    down_pos = random_pos_in_room(map_, farthest_chamber, stair_rng, margin=2) or farthest_chamber.center

    # Up stairs
    up_pos = None
    if depth > 1:
        other_chambers = [c for c in chambers if c != start_chamber]
        if other_chambers:
            up_chamber = min(other_chambers, key=lambda c: player_start.manhattan(c.center))
            up_pos = random_pos_in_room(map_, up_chamber, stair_rng, margin=2) or up_chamber.center

    if depth == 27:
        down_pos = None

    # Ensure stairs are on walkable tiles
    for pos in [player_start, up_pos, down_pos]:
        if pos and map_.tile_at(pos) != TileType.FLOOR:
            # Find nearest walkable
            nearest = find_walkable_area(map_, pos)
            if nearest:
                pos = min(nearest, key=lambda p: p.manhattan(pos))

    # ---------------------------------------------------------------- special rooms
    special_rooms: list[Room] = []
    exclude_spawns: set[Point] = {player_start}
    if up_pos:
        exclude_spawns.add(up_pos)
    if down_pos:
        exclude_spawns.add(down_pos)

    # Crystal cavern (special chamber with crystals)
    if len(chambers) >= 2 and special_rng.chance(0.4):
        crystal_chamber = special_rng.choice([c for c in chambers if c != start_chamber])
        # Add crystals around center
        cx, cy = crystal_chamber.center.x, crystal_chamber.center.y
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                nx, ny = cx + dx, cy + dy
                if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.FLOOR:
                    if special_rng.chance(0.5):
                        map_.set_tile((nx, ny), TileType.CRYSTAL)
        crystal_chamber.kind = "crystal_cavern"
        crystal_chamber.name = "Crystal Cavern"
        special_rooms.append(crystal_chamber)

    # Underground lake (large water body)
    if len(chambers) >= 2 and special_rng.chance(0.3):
        lake_chamber = special_rng.choice([c for c in chambers if c != start_chamber and c.kind != "crystal_cavern"])
        lx, ly = lake_chamber.center.x, lake_chamber.center.y
        radius = min(lake_chamber.w, lake_chamber.h) // 3
        for dy in range(-radius, radius + 1):
            for dx in range(-radius, radius + 1):
                if dx*dx + dy*dy <= radius*radius:
                    nx, ny = lx + dx, ly + dy
                    if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) in (TileType.FLOOR, TileType.WATER):
                        map_.set_tile((nx, ny), TileType.WATER if region_rng.chance(0.7) else TileType.DEEP_WATER)
        lake_chamber.kind = "lake"
        lake_chamber.name = "Underground Lake"
        special_rooms.append(lake_chamber)

    # Ancient shrine
    if special_rng.chance(0.25):
        shrine_chamber = special_rng.choice(chambers)
        shrine_pos = random_pos_in_room(map_, shrine_chamber, special_rng, margin=2)
        if shrine_pos:
            map_.set_tile(shrine_pos, TileType.ALTAR)
            sr = Room(id=len(map_.rooms), x=shrine_pos.x-1, y=shrine_pos.y-1, w=3, h=3, kind="shrine")
            sr.name = "Ancient Shrine"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Hidden cache (secret room behind wall)
    if len(chambers) >= 2 and special_rng.chance(0.2):
        cache_chamber = special_rng.choice([c for c in chambers if c != start_chamber])
        # Find a wall adjacent to floor
        wall_candidates = []
        for y in range(cache_chamber.y, cache_chamber.y + cache_chamber.h):
            for x in range(cache_chamber.x, cache_chamber.x + cache_chamber.w):
                if map_.tile_at((x, y)) == TileType.WALL:
                    # Check if adjacent to floor
                    for dx, dy in DIRS4:
                        nx, ny = x + dx, y + dy
                        if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.FLOOR:
                            wall_candidates.append(Point(x, y))
                            break
        if wall_candidates:
            secret_wall = special_rng.choice(wall_candidates)
            map_.set_tile(secret_wall, TileType.SECRET_DOOR)
            # Small cache room behind
            cache_rect = Rect(secret_wall.x - 1, secret_wall.y - 1, 3, 3)
            carve_rect(map_, cache_rect, TileType.FLOOR)
            cr = Room(id=len(map_.rooms), x=cache_rect.x, y=cache_rect.y, w=3, h=3, kind="cache")
            cr.name = "Hidden Cache"
            map_.add_room(cr)
            special_rooms.append(cr)

    # Gas vent hazard room
    if special_rng.chance(0.2):
        vent_chamber = special_rng.choice(chambers)
        vent_pos = random_pos_in_room(map_, vent_chamber, special_rng, margin=2)
        if vent_pos:
            map_.set_tile(vent_pos, TileType.GAS_VENT)
            vr = Room(id=len(map_.rooms), x=vent_pos.x-1, y=vent_pos.y-1, w=3, h=3, kind="vent")
            vr.name = "Gas Vent"
            map_.add_room(vr)
            special_rooms.append(vr)

    # ---------------------------------------------------------------- spawns
    monster_spawns: list[MonsterSpawn] = []
    item_spawns: list[ItemSpawn] = []
    trap_spawns: list[TrapSpawn] = []
    feature_spawns: list[FeatureSpawn] = []

    biome_id = biome["id"]

    # Monster spawns in chambers
    for chamber in chambers:
        if chamber.kind in ("shrine", "cache", "vent"):
            continue
        density = 1.0
        if chamber.kind == "crystal_cavern":
            density = 0.7
        elif chamber.kind == "lake":
            density = 0.5
        count = int((chamber.w * chamber.h * density) // 40)
        count = max(1, min(count, 8))
        scatter_monsters_in_room(map_, chamber, spawn_rng, depth, biome_id, count,
                                 exclude_spawns, monster_spawns)

    # Item spawns
    for chamber in chambers:
        if chamber.kind in ("shrine", "vent"):
            continue
        count = max(0, (chamber.w * chamber.h) // 60)
        scatter_items_in_room(map_, chamber, spawn_rng, depth, biome_id, count,
                              exclude_spawns, item_spawns)

    # Special room features
    for sroom in special_rooms:
        if sroom.kind == "shrine":
            feature_spawns.append(FeatureSpawn(kind="shrine", pos=sroom.center))
            exclude_spawns.add(sroom.center)
        elif sroom.kind == "cache":
            feature_spawns.append(FeatureSpawn(kind="chest", pos=sroom.center,
                                               meta={"loot": pick_items_for_floor(spawn_rng, depth, biome_id, 3)}))
            exclude_spawns.add(sroom.center)
        elif sroom.kind == "vent":
            feature_spawns.append(FeatureSpawn(kind="brazier", pos=sroom.center,
                                               meta={"unlit": True}))
            exclude_spawns.add(sroom.center)
        elif sroom.kind == "crystal_cavern":
            # Crystals already placed as tiles
            pass
        elif sroom.kind == "lake":
            pass

    # Traps (pit traps, gas vents)
    trap_kinds = ["pit", "gas", "teleport", "spike"]
    for chamber in chambers:
        if chamber.kind in ("shrine", "cache"):
            continue
        trap_count = max(0, (chamber.w * chamber.h) // 200)
        for _ in range(trap_count):
            pos = random_pos_in_room(map_, chamber, spawn_rng, margin=1)
            if pos and pos not in exclude_spawns and map_.tile_at(pos) == TileType.FLOOR:
                trap_spawns.append(TrapSpawn(kind=spawn_rng.choice(trap_kinds), pos=pos))
                exclude_spawns.add(pos)

    # Boss floor
    boss_arena = None
    if depth in (5, 10, 15, 20, 25, 27):
        boss_data = CONTENT.boss_for_floor(depth)
        if boss_data:
            boss_id = boss_data["id"]
            arena_chamber = farthest_chamber
            boss_pos = random_pos_in_room(map_, arena_chamber, spawn_rng, margin=3) or arena_chamber.center
            monster_spawns.append(MonsterSpawn(def_id=boss_id, pos=boss_pos, boss=True))
            exclude_spawns.add(boss_pos)
            boss_arena = {"chamber": {"x": arena_chamber.x, "y": arena_chamber.y,
                                       "w": arena_chamber.w, "h": arena_chamber.h},
                          "boss_id": boss_id}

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
        special_rooms=special_rooms,
        boss_arena=boss_arena,
        notes={"generator": "caves"},
    )


def carve_winding_corridor(map_: GameMap, a: Point, b: Point, rng: Rng) -> None:
    """Carve a natural-looking winding corridor between two points."""
    # Use a drunkard's walk with bias toward target
    x, y = a.x, a.y
    tx, ty = b.x, b.y
    steps = 0
    max_steps = abs(tx - x) + abs(ty - y) + 20

    while (x != tx or y != ty) and steps < max_steps:
        if map_.in_bounds((x, y)):
            map_.set_tile((x, y), TileType.FLOOR)
            # Occasionally widen
            if rng.chance(0.15):
                for dx, dy in DIRS8:
                    nx, ny = x + dx, y + dy
                    if map_.in_bounds((nx, ny)) and rng.chance(0.3):
                        map_.set_tile((nx, ny), TileType.FLOOR)

        # Bias toward target
        dx = 0 if x == tx else (1 if tx > x else -1)
        dy = 0 if y == ty else (1 if ty > y else -1)

        # Add randomness
        if rng.chance(0.3):
            dx = rng.choice([-1, 0, 1])
        if rng.chance(0.3):
            dy = rng.choice([-1, 0, 1])

        # Don't go out of bounds
        nx, ny = x + dx, y + dy
        if 1 <= nx < map_.width - 1 and 1 <= ny < map_.height - 1:
            x, y = nx, ny
        steps += 1

    # Ensure connection at end
    if map_.in_bounds((tx, ty)):
        map_.set_tile((tx, ty), TileType.FLOOR)