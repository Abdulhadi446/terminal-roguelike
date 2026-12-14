"""Flooded ruins generator (water channels, bridges, islands).

Shallow/deep water channels through ruined structures, with bridges
and islands as safe paths.
"""
from __future__ import annotations

from game.core.geom import Point, Rect, DIRS4, DIRS8, flood_fill, astar
from game.core.rng import Rng
from game.world.map import GameMap, Room
from game.world.tile import TileType
from game.world.worldgen import Generation, MonsterSpawn, ItemSpawn, TrapSpawn, FeatureSpawn
from game.world.worldgen.base import (
    carve_rect, carve_corridor, place_door, find_walkable_area,
    random_walkable_pos, random_pos_in_room, scatter_items_in_room,
    scatter_monsters_in_room, scatter_traps_in_room, scatter_features_in_room,
    pick_monsters_for_floor, pick_items_for_floor, validate_spawns,
    create_generation_result, ensure_connected, add_special_room,
    CONTENT,
)
from game.world.worldgen import register_generator


@register_generator("flooded")
def generate_flooded(rng: Rng, biome: dict, depth: int, width: int = 80, height: int = 34) -> Generation:
    """Generate flooded ruins with water channels and islands."""
    map_ = GameMap(width, height, fill=TileType.WALL)
    params = biome.get("params", {})
    water_ratio = params.get("water", 0.34)
    target_rooms = params.get("rooms", 12)

    # RNG streams
    ruin_rng = rng.derive("ruins")
    water_rng = rng.derive("water")
    bridge_rng = rng.derive("bridges")
    spawn_rng = rng.derive("spawns")
    special_rng = rng.derive("special")
    stair_rng = rng.derive("stairs")

    # ---------------------------------------------------------------- base ruin structure (rooms)
    rooms: list[Room] = []
    min_w, min_h = 4, 3
    max_w, max_h = 10, 8

    for i in range(target_rooms):
        attempts = 0
        while attempts < 50:
            attempts += 1
            w = ruin_rng.randint(min_w, max_w)
            h = ruin_rng.randint(min_h, max_h)
            x = ruin_rng.randint(1, width - w - 1)
            y = ruin_rng.randint(1, height - h - 1)
            rect = Rect(x, y, w, h)

            overlaps = False
            for r in rooms:
                if rect.intersects(r.rect, pad=2):
                    overlaps = True
                    break
            if overlaps:
                continue

            carve_rect(map_, rect, TileType.FLOOR)
            room = Room(id=len(rooms), x=x, y=y, w=w, h=h, kind="ruin")
            rooms.append(room)
            map_.add_room(room)
            break

    if not rooms:
        carve_rect(map_, Rect(2, 2, width - 4, height - 4), TileType.FLOOR)
        rooms.append(Room(id=0, x=2, y=2, w=width-4, h=height-4, kind="ruin"))
        map_.add_room(rooms[0])

    # Connect ruins with corridors
    centers = [r.center for r in rooms]
    for i in range(1, len(rooms)):
        a = centers[i - 1]
        b = centers[i]
        carve_corridor(map_, a, b, TileType.FLOOR)

    # ---------------------------------------------------------------- water channels
    # Carve main water channels (rivers) across the map
    num_channels = water_rng.randint(2, 4)
    channel_paths: list[list[Point]] = []

    for _ in range(num_channels):
        # Start from random edge
        edge = water_rng.choice(["top", "bottom", "left", "right"])
        if edge == "top":
            start = Point(water_rng.randint(5, width - 6), 0)
            end = Point(water_rng.randint(5, width - 6), height - 1)
        elif edge == "bottom":
            start = Point(water_rng.randint(5, width - 6), height - 1)
            end = Point(water_rng.randint(5, width - 6), 0)
        elif edge == "left":
            start = Point(0, water_rng.randint(3, height - 4))
            end = Point(width - 1, water_rng.randint(3, height - 4))
        else:  # right
            start = Point(width - 1, water_rng.randint(3, height - 4))
            end = Point(0, water_rng.randint(3, height - 4))

        # Carve winding water channel
        path = carve_water_channel(map_, start, end, water_rng, width=water_rng.randint(2, 4))
        channel_paths.append(path)

    # Fill water in channels
    for path in channel_paths:
        for p in path:
            if map_.in_bounds(p):
                # Channel center = deep water, edges = shallow
                tile = water_rng.choice([TileType.WATER, TileType.DEEP_WATER, TileType.WATER, TileType.WATER])
                map_.set_tile(p, tile)
                # Add some variance around channel
                for dx, dy in DIRS8:
                    nx, ny = p.x + dx, p.y + dy
                    if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.FLOOR:
                        if water_rng.chance(0.3):
                            map_.set_tile((nx, ny), TileType.WATER)

    # Flood some ruin rooms partially
    for room in rooms:
        if water_rng.chance(0.4):
            # Flood 30-70% of room
            for y in range(room.y, room.y + room.h):
                for x in range(room.x, room.x + room.w):
                    if map_.tile_at((x, y)) == TileType.FLOOR and water_rng.chance(0.5):
                        map_.set_tile((x, y), water_rng.choice([TileType.WATER, TileType.DEEP_WATER]))

    # ---------------------------------------------------------------- bridges and stepping stones
    # Find water tiles that separate walkable areas and bridge them
    water_tiles = [Point(x, y) for y in range(height) for x in range(width)
                   if map_.tile_at((x, y)) in (TileType.WATER, TileType.DEEP_WATER)]

    # Build bridges across narrow water sections
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            if map_.tile_at((x, y)) in (TileType.WATER, TileType.DEEP_WATER):
                # Check if water separates two floor areas horizontally
                left_floor = map_.in_bounds((x - 1, y)) and map_.tile_at((x - 1, y)) == TileType.FLOOR
                right_floor = map_.in_bounds((x + 1, y)) and map_.tile_at((x + 1, y)) == TileType.FLOOR
                if left_floor and right_floor and bridge_rng.chance(0.6):
                    map_.set_tile((x, y), TileType.FLOOR)
                    # Bridge supports
                    if bridge_rng.chance(0.3):
                        map_.set_tile((x, y), TileType.PILLAR)

                # Vertical bridges
                up_floor = map_.in_bounds((x, y - 1)) and map_.tile_at((x, y - 1)) == TileType.FLOOR
                down_floor = map_.in_bounds((x, y + 1)) and map_.tile_at((x, y + 1)) == TileType.FLOOR
                if up_floor and down_floor and bridge_rng.chance(0.6):
                    map_.set_tile((x, y), TileType.FLOOR)
                    if bridge_rng.chance(0.3):
                        map_.set_tile((x, y), TileType.PILLAR)

    # Stepping stones in wide water
    for p in water_tiles:
        if map_.tile_at(p) in (TileType.WATER, TileType.DEEP_WATER):
            # Count adjacent water
            water_neighbors = sum(1 for dx, dy in DIRS8
                                  if map_.in_bounds((p.x + dx, p.y + dy))
                                  and map_.tile_at((p.x + dx, p.y + dy)) in (TileType.WATER, TileType.DEEP_WATER))
            if water_neighbors >= 6 and bridge_rng.chance(0.15):
                map_.set_tile(p, TileType.FLOOR)

    # ---------------------------------------------------------------- ruin details
    # Collapsed walls (rubble), moss, fungus
    for room in rooms:
        for y in range(room.y, room.y + room.h):
            for x in range(room.x, room.x + room.w):
                if map_.tile_at((x, y)) == TileType.FLOOR:
                    if ruin_rng.chance(0.08):
                        map_.set_tile((x, y), TileType.RUBBLE)
                    elif ruin_rng.chance(0.05):
                        map_.set_tile((x, y), TileType.MOSS)
                    elif ruin_rng.chance(0.03):
                        map_.set_tile((x, y), TileType.FUNGUS)

    # Waterlogged furniture (chests, altars as features)
    # Handled in spawns

    # ---------------------------------------------------------------- stairs & player start
    # Player start on dry land in first room
    start_room = rooms[0]
    dry_spots = [Point(x, y) for y in range(start_room.y, start_room.y + start_room.h)
                 for x in range(start_room.x, start_room.x + start_room.w)
                 if map_.tile_at((x, y)) == TileType.FLOOR]
    if not dry_spots:
        # Emergency: clear a spot
        p = start_room.center
        map_.set_tile(p, TileType.FLOOR)
        dry_spots = [p]
    player_start = stair_rng.choice(dry_spots)

    # Down stairs in farthest room with dry land
    farthest_room = max(rooms, key=lambda r: player_start.manhattan(r.center))
    dry_spots = [Point(x, y) for y in range(farthest_room.y, farthest_room.y + farthest_room.h)
                 for x in range(farthest_room.x, farthest_room.x + farthest_room.w)
                 if map_.tile_at((x, y)) == TileType.FLOOR]
    if not dry_spots:
        p = farthest_room.center
        map_.set_tile(p, TileType.FLOOR)
        dry_spots = [p]
    down_pos = stair_rng.choice(dry_spots)

    # Up stairs
    up_pos = None
    if depth > 1:
        other_rooms = [r for r in rooms if r != start_room]
        if other_rooms:
            up_room = min(other_rooms, key=lambda r: player_start.manhattan(r.center))
            dry_spots = [Point(x, y) for y in range(up_room.y, up_room.y + up_room.h)
                         for x in range(up_room.x, up_room.x + up_room.w)
                         if map_.tile_at((x, y)) == TileType.FLOOR]
            if dry_spots:
                up_pos = stair_rng.choice(dry_spots)

    if depth == 27:
        down_pos = None

    # ---------------------------------------------------------------- special rooms
    special_rooms: list[Room] = []
    exclude_spawns: set[Point] = {player_start}
    if up_pos:
        exclude_spawns.add(up_pos)
    if down_pos:
        exclude_spawns.add(down_pos)

    # Sunken vault (underwater, locked)
    if len(rooms) >= 3 and special_rng.chance(0.5):
        vault_room = special_rng.choice([r for r in rooms if r != start_room and r != farthest_room])
        # Partially flood it
        vault_center = vault_room.center
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                nx, ny = vault_center.x + dx, vault_center.y + dy
                if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.FLOOR:
                    if special_rng.chance(0.5):
                        map_.set_tile((nx, ny), TileType.DEEP_WATER)
        # Vault floor at center
        map_.set_tile(vault_center, TileType.VAULT_FLOOR)
        # Locked door at entrance
        for dx, dy in DIRS4:
            nx, ny = vault_center.x + dx, vault_center.y + dy
            if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.FLOOR:
                place_door(map_, Point(nx, ny), locked=True)
                break
        vr = Room(id=len(map_.rooms), x=vault_room.x, y=vault_room.y, w=vault_room.w, h=vault_room.h, kind="vault")
        vr.name = "Sunken Vault"
        map_.add_room(vr)
        special_rooms.append(vr)

    # Merchant's raft (shop on water)
    if len(rooms) >= 2 and special_rng.chance(0.4):
        shop_room = special_rng.choice([r for r in rooms if r != start_room])
        # Find water-adjacent spot
        water_adjacent = []
        for y in range(shop_room.y, shop_room.y + shop_room.h):
            for x in range(shop_room.x, shop_room.x + shop_room.w):
                if map_.tile_at((x, y)) == TileType.FLOOR:
                    for dx, dy in DIRS4:
                        nx, ny = x + dx, y + dy
                        if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) in (TileType.WATER, TileType.DEEP_WATER):
                            water_adjacent.append(Point(x, y))
                            break
        if water_adjacent:
            shop_pos = special_rng.choice(water_adjacent)
            map_.set_tile(shop_pos, TileType.SHOP_RUG)
            sr = Room(id=len(map_.rooms), x=shop_pos.x-1, y=shop_pos.y-1, w=3, h=3, kind="shop")
            sr.name = "Merchant's Raft"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Tide shrine
    if special_rng.chance(0.3):
        shrine_room = special_rng.choice(rooms)
        shrine_pos = random_pos_in_room(map_, shrine_room, special_rng, margin=1)
        if shrine_pos and map_.tile_at(shrine_pos) == TileType.FLOOR:
            map_.set_tile(shrine_pos, TileType.ALTAR)
            sr = Room(id=len(map_.rooms), x=shrine_pos.x-1, y=shrine_pos.y-1, w=3, h=3, kind="shrine")
            sr.name = "Tide Shrine"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Air pocket (secret room in water)
    if special_rng.chance(0.25):
        # Find a water area surrounded by walls
        water_clusters = []
        visited = set()
        for p in water_tiles:
            if p in visited:
                continue
            cluster = flood_fill(p, lambda q: map_.in_bounds(q) and map_.tile_at(q) in (TileType.WATER, TileType.DEEP_WATER))
            if len(cluster) >= 9:
                water_clusters.append(cluster)
            visited.update(cluster)

        if water_clusters:
            cluster = special_rng.choice(water_clusters)
            center = special_rng.choice(list(cluster))
            # Carve air pocket
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    nx, ny = center.x + dx, center.y + dy
                    if map_.in_bounds((nx, ny)):
                        map_.set_tile((nx, ny), TileType.FLOOR)
            # Secret entrance
            for dx, dy in DIRS4:
                nx, ny = center.x + dx*2, center.y + dy*2
                if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.WALL:
                    map_.set_tile((nx, ny), TileType.SECRET_DOOR)
                    break
            sr = Room(id=len(map_.rooms), x=center.x-1, y=center.y-1, w=3, h=3, kind="air_pocket")
            sr.name = "Air Pocket"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Flooded corridor trap (pressure plate raises water)
    if special_rng.chance(0.2):
        corridor_tiles = [Point(x, y) for y in range(height) for x in range(width)
                          if map_.tile_at((x, y)) == TileType.FLOOR
                          and not any(r.x <= x < r.x + r.w and r.y <= y < r.y + r.h for r in rooms)]
        if corridor_tiles:
            trap_pos = special_rng.choice(corridor_tiles)
            map_.set_tile(trap_pos, TileType.PRESSURE_PLATE)
            # Mark as trapped corridor
            sr = Room(id=len(map_.rooms), x=trap_pos.x-1, y=trap_pos.y-1, w=3, h=3, kind="trap_corridor")
            sr.name = "Flood Trap"
            map_.add_room(sr)
            special_rooms.append(sr)

    # ---------------------------------------------------------------- spawns
    monster_spawns: list[MonsterSpawn] = []
    item_spawns: list[ItemSpawn] = []
    trap_spawns: list[TrapSpawn] = []
    feature_spawns: list[FeatureSpawn] = []

    biome_id = biome["id"]

    # Monster spawns in rooms (prefer dry land)
    for room in rooms:
        if room.kind in ("vault", "shop", "shrine", "air_pocket", "trap_corridor"):
            continue
        dry_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                     for x in range(room.x, room.x + room.w)
                     if map_.tile_at((x, y)) == TileType.FLOOR and Point(x, y) not in exclude_spawns]
        if not dry_spots:
            continue
        count = min(spawn_rng.randint(1, 3), len(dry_spots))
        spawn_rng.shuffle(dry_spots)
        for i in range(count):
            pos = dry_spots[i]
            monster_spawns.append(MonsterSpawn(
                def_id=pick_monsters_for_floor(spawn_rng, depth, biome_id, 1)[0],
                pos=pos
            ))
            exclude_spawns.add(pos)

    # Aquatic monsters in water
    water_spots = [p for p in water_tiles if p not in exclude_spawns]
    for _ in range(spawn_rng.randint(2, 5)):
        if water_spots:
            pos = spawn_rng.choice(water_spots)
            water_spots.remove(pos)
            monster_spawns.append(MonsterSpawn(
                def_id=pick_monsters_for_floor(spawn_rng, depth, biome_id, 1)[0],
                pos=pos
            ))
            exclude_spawns.add(pos)

    # Item spawns on dry land
    for room in rooms:
        if room.kind in ("shop", "shrine", "air_pocket", "trap_corridor"):
            continue
        dry_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                     for x in range(room.x, room.x + room.w)
                     if map_.tile_at((x, y)) == TileType.FLOOR and Point(x, y) not in exclude_spawns]
        if not dry_spots:
            continue
        count = min(spawn_rng.randint(0, 2), len(dry_spots))
        spawn_rng.shuffle(dry_spots)
        for i in range(count):
            pos = dry_spots[i]
            item_spawns.append(ItemSpawn(pos=pos,
                base_id=pick_items_for_floor(spawn_rng, depth, biome_id, 1)[0]))
            exclude_spawns.add(pos)

    # Vault gets key and loot
    for sroom in special_rooms:
        if sroom.kind == "vault":
            # Key in a different room
            other_rooms = [r for r in rooms if r != sroom and r != start_room]
            if other_rooms:
                key_room = special_rng.choice(other_rooms)
                dry_spots = [Point(x, y) for y in range(key_room.y, key_room.y + key_room.h)
                             for x in range(key_room.x, key_room.x + key_room.w)
                             if map_.tile_at((x, y)) == TileType.FLOOR and Point(x, y) not in exclude_spawns]
                if dry_spots:
                    key_pos = special_rng.choice(dry_spots)
                    item_spawns.append(ItemSpawn(pos=key_pos, base_id="key_iron"))
                    exclude_spawns.add(key_pos)
            # Vault loot
            dry_spots = [Point(x, y) for y in range(sroom.y, sroom.y + sroom.h)
                         for x in range(sroom.x, sroom.x + sroom.w)
                         if map_.tile_at((x, y)) == TileType.FLOOR and Point(x, y) not in exclude_spawns]
            for _ in range(special_rng.randint(2, 4)):
                if dry_spots:
                    pos = special_rng.choice(dry_spots)
                    dry_spots.remove(pos)
                    item_spawns.append(ItemSpawn(pos=pos,
                        base_id=pick_items_for_floor(special_rng, depth, biome_id, 1)[0]))
                    exclude_spawns.add(pos)

    # Shop feature
    for sroom in special_rooms:
        if sroom.kind == "shop":
            feature_spawns.append(FeatureSpawn(kind="shop", pos=sroom.center))
            exclude_spawns.add(sroom.center)

    # Shrine feature
    for sroom in special_rooms:
        if sroom.kind == "shrine":
            feature_spawns.append(FeatureSpawn(kind="shrine", pos=sroom.center))
            exclude_spawns.add(sroom.center)

    # Air pocket gets chest
    for sroom in special_rooms:
        if sroom.kind == "air_pocket":
            feature_spawns.append(FeatureSpawn(kind="chest", pos=sroom.center,
                                               meta={"loot": pick_items_for_floor(spawn_rng, depth, biome_id, 2)}))
            exclude_spawns.add(sroom.center)

    # Traps (electric, pit)
    trap_kinds = ["pit", "teleport", "alarm", "spike"]
    for _ in range(spawn_rng.randint(2, 5)):
        # Dry land traps
        all_dry = [Point(x, y) for y in range(height) for x in range(width)
                   if map_.tile_at((x, y)) == TileType.FLOOR and Point(x, y) not in exclude_spawns]
        if all_dry:
            pos = spawn_rng.choice(all_dry)
            trap_spawns.append(TrapSpawn(kind=spawn_rng.choice(trap_kinds), pos=pos))
            exclude_spawns.add(pos)

    # Boss floor
    boss_arena = None
    if depth in (5, 10, 15, 20, 25, 27):
        boss_data = CONTENT.boss_for_floor(depth)
        if boss_data:
            boss_id = boss_data["id"]
            # Arena in farthest room
            arena_room = farthest_room
            dry_spots = [Point(x, y) for y in range(arena_room.y, arena_room.y + arena_room.h)
                         for x in range(arena_room.x, arena_room.x + arena_room.w)
                         if map_.tile_at((x, y)) == TileType.FLOOR]
            if dry_spots:
                boss_pos = spawn_rng.choice(dry_spots)
                monster_spawns.append(MonsterSpawn(def_id=boss_id, pos=boss_pos, boss=True))
                exclude_spawns.add(boss_pos)
                boss_arena = {"room": {"x": arena_room.x, "y": arena_room.y,
                                        "w": arena_room.w, "h": arena_room.h},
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
        notes={"generator": "flooded"},
    )


def carve_water_channel(map_: GameMap, start: Point, end: Point, rng: Rng, width: int = 3) -> list[Point]:
    """Carve a winding water channel, return centerline path."""
    path = []
    x, y = start.x, start.y
    tx, ty = end.x, end.y
    steps = 0
    max_steps = abs(tx - x) + abs(ty - y) + 30

    while (x != tx or y != ty) and steps < max_steps:
        if 0 <= x < map_.width and 0 <= y < map_.height:
            path.append(Point(x, y))

        # Bias toward target with meandering
        dx = 0 if x == tx else (1 if tx > x else -1)
        dy = 0 if y == ty else (1 if ty > y else -1)

        if rng.chance(0.35):
            dx = rng.choice([-1, 0, 1])
        if rng.chance(0.35):
            dy = rng.choice([-1, 0, 1])

        nx, ny = x + dx, y + dy
        if 1 <= nx < map_.width - 1 and 1 <= ny < map_.height - 1:
            x, y = nx, ny
        steps += 1

    if 0 <= tx < map_.width and 0 <= ty < map_.height:
        path.append(Point(tx, ty))

    return path