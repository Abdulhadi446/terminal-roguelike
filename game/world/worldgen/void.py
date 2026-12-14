"""Void generator (alien open vault, void/chasm, crystal/obsidian structures).

Final biome: sparse safe paths over chasms, strange geometry, crystal formations.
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


@register_generator("void")
def generate_void(rng: Rng, biome: dict, depth: int, width: int = 80, height: int = 34) -> Generation:
    """Generate the Hollow Throne - alien void with chasms and crystal islands."""
    map_ = GameMap(width, height, fill=TileType.CHASM)  # Start as void
    params = biome.get("params", {})
    num_islands = params.get("rooms", 1)  # Void has 1 main island + satellites

    # RNG streams
    island_rng = rng.derive("islands")
    struct_rng = rng.derive("structures")
    spawn_rng = rng.derive("spawns")
    special_rng = rng.derive("special")
    stair_rng = rng.derive("stairs")

    # ---------------------------------------------------------------- main island (large central platform)
    main_w = island_rng.randint(20, 30)
    main_h = island_rng.randint(12, 18)
    main_x = (width - main_w) // 2 + island_rng.randint(-5, 5)
    main_y = (height - main_h) // 2 + island_rng.randint(-3, 3)
    main_x = max(2, min(main_x, width - main_w - 2))
    main_y = max(2, min(main_y, height - main_h - 2))

    main_rect = Rect(main_x, main_y, main_w, main_h)
    carve_rect(map_, main_rect, TileType.OBSIDIAN)

    main_room = Room(id=0, x=main_x, y=main_y, w=main_w, h=main_h, kind="main_island")
    map_.add_room(main_room)
    rooms = [main_room]

    # ---------------------------------------------------------------- satellite islands
    num_satellites = island_rng.randint(3, 6)
    for i in range(num_satellites):
        attempts = 0
        while attempts < 50:
            attempts += 1
            w = island_rng.randint(5, 12)
            h = island_rng.randint(4, 10)
            x = island_rng.randint(2, width - w - 2)
            y = island_rng.randint(2, height - h - 2)
            rect = Rect(x, y, w, h)

            # Don't overlap main island
            if rect.intersects(main_rect, pad=2):
                continue

            # Don't overlap other satellites
            overlaps = False
            for r in rooms[1:]:
                if rect.intersects(r.rect, pad=2):
                    overlaps = True
                    break
            if overlaps:
                continue

            # Carve satellite island (crystal or obsidian)
            tile = island_rng.choice([TileType.OBSIDIAN, TileType.CRYSTAL, TileType.OBSIDIAN])
            carve_rect(map_, rect, tile)
            room = Room(id=len(rooms), x=x, y=y, w=w, h=h, kind="satellite")
            rooms.append(room)
            map_.add_room(room)
            break

    # ---------------------------------------------------------------- bridges between islands
    # Connect all satellites to main island
    centers = [r.center for r in rooms]
    main_center = centers[0]

    for center in centers[1:]:
        carve_void_bridge(map_, main_center, center, struct_rng)

    # Some cross-connections
    for _ in range(struct_rng.randint(1, 2)):
        if len(centers) >= 3:
            a, b = struct_rng.sample(centers[1:], 2)
            carve_void_bridge(map_, a, b, struct_rng)

    # ---------------------------------------------------------------- crystal/obsidian structures on islands
    for room in rooms:
        if room.kind == "main_island":
            # Throne room at center
            throne_pos = room.center
            map_.set_tile(throne_pos, TileType.THRONE)
            # Crystal formations around throne
            for dx in (-2, -1, 0, 1, 2):
                for dy in (-2, -1, 0, 1, 2):
                    if dx == 0 and dy == 0:
                        continue
                    nx, ny = throne_pos.x + dx, throne_pos.y + dy
                    if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) in (TileType.OBSIDIAN, TileType.CRYSTAL):
                        if struct_rng.chance(0.3):
                            map_.set_tile((nx, ny), TileType.CRYSTAL)

        # Crystal clusters
        cluster_count = struct_rng.randint(1, max(1, (room.w * room.h) // 30))
        for _ in range(cluster_count):
            cx = struct_rng.randint(room.x + 1, room.x + room.w - 2)
            cy = struct_rng.randint(room.y + 1, room.y + room.h - 2)
            if map_.tile_at((cx, cy)) in (TileType.OBSIDIAN, TileType.CRYSTAL):
                # Small cluster
                for dx in (-1, 0, 1):
                    for dy in (-1, 0, 1):
                        nx, ny = cx + dx, cy + dy
                        if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) in (TileType.OBSIDIAN, TileType.CRYSTAL):
                            if struct_rng.chance(0.5):
                                map_.set_tile((nx, ny), TileType.CRYSTAL)

        # Obsidian pillars
        pillar_count = struct_rng.randint(0, max(1, (room.w * room.h) // 50))
        for _ in range(pillar_count):
            px = struct_rng.randint(room.x + 1, room.x + room.w - 2)
            py = struct_rng.randint(room.y + 1, room.y + room.h - 2)
            if map_.tile_at((px, py)) in (TileType.OBSIDIAN, TileType.CRYSTAL):
                map_.set_tile((px, py), TileType.PILLAR)

        # Runes
        rune_count = struct_rng.randint(0, max(1, (room.w * room.h) // 80))
        for _ in range(rune_count):
            rx = struct_rng.randint(room.x + 1, room.x + room.w - 2)
            ry = struct_rng.randint(room.y + 1, room.y + room.h - 2)
            if map_.tile_at((rx, ry)) in (TileType.OBSIDIAN, TileType.CRYSTAL):
                map_.set_tile((rx, ry), TileType.RUNE)

    # ---------------------------------------------------------------- stairs & player start
    # Player starts on main island, away from throne
    walkable_spots = [Point(x, y) for y in range(main_room.y, main_room.y + main_room.h)
                      for x in range(main_room.x, main_room.x + main_room.w)
                      if is_walkable_void(map_.tile_at((x, y))) and Point(x, y) != main_room.center]
    if not walkable_spots:
        walkable_spots = [main_room.center]
    # Start near edge of main island
    edge_spots = [p for p in walkable_spots
                  if p.x <= main_room.x + 2 or p.x >= main_room.x + main_room.w - 3
                  or p.y <= main_room.y + 2 or p.y >= main_room.y + main_room.h - 3]
    if edge_spots:
        player_start = stair_rng.choice(edge_spots)
    else:
        player_start = stair_rng.choice(walkable_spots)

    # Down stairs at throne (final boss)
    down_pos = main_room.center
    map_.set_tile(down_pos, TileType.STAIRS_DOWN)

    # Up stairs on a satellite island
    up_pos = None
    if depth > 1 and len(rooms) > 1:
        up_room = stair_rng.choice(rooms[1:])
        walkable_spots = [Point(x, y) for y in range(up_room.y, up_room.y + up_room.h)
                          for x in range(up_room.x, up_room.x + up_room.w)
                          if is_walkable_void(map_.tile_at((x, y)))]
        if walkable_spots:
            up_pos = stair_rng.choice(walkable_spots)

    if depth == 27:
        down_pos = None

    # ---------------------------------------------------------------- special rooms
    special_rooms: list[Room] = []
    exclude_spawns: set[Point] = {player_start}
    if up_pos:
        exclude_spawns.add(up_pos)
    if down_pos:
        exclude_spawns.add(down_pos)

    # Throne room is special
    tr = Room(id=len(map_.rooms), x=main_room.center.x-2, y=main_room.center.y-2, w=5, h=5, kind="throne")
    tr.name = "The Hollow Throne"
    map_.add_room(tr)
    special_rooms.append(tr)

    # Void vault (on a satellite, locked)
    if len(rooms) >= 2 and special_rng.chance(0.5):
        vault_room = special_rng.choice(rooms[1:])
        # Locked entrance
        for dx, dy in DIRS4:
            nx, ny = vault_room.center.x + dx, vault_room.center.y + dy
            if map_.in_bounds((nx, ny)) and is_walkable_void(map_.tile_at((nx, ny))):
                place_door(map_, Point(nx, ny), locked=True)
                break
        vr = Room(id=len(map_.rooms), x=vault_room.x, y=vault_room.y, w=vault_room.w, h=vault_room.h, kind="vault")
        vr.name = "Void Vault"
        map_.add_room(vr)
        special_rooms.append(vr)

    # Void merchant (on satellite)
    if len(rooms) >= 2 and special_rng.chance(0.3):
        shop_room = special_rng.choice(rooms[1:])
        shop_pos = random_pos_in_room(map_, shop_room, special_rng, margin=1)
        if shop_pos and is_walkable_void(map_.tile_at(shop_pos)):
            map_.set_tile(shop_pos, TileType.SHOP_RUG)
            sr = Room(id=len(map_.rooms), x=shop_pos.x-1, y=shop_pos.y-1, w=3, h=3, kind="shop")
            sr.name = "Void Merchant"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Void shrine (on satellite)
    if len(rooms) >= 2 and special_rng.chance(0.3):
        shrine_room = special_rng.choice([r for r in rooms[1:] if r.kind != "vault"])
        shrine_pos = random_pos_in_room(map_, shrine_room, special_rng, margin=1)
        if shrine_pos and is_walkable_void(map_.tile_at(shrine_pos)):
            map_.set_tile(shrine_pos, TileType.ALTAR)
            sr = Room(id=len(map_.rooms), x=shrine_pos.x-1, y=shrine_pos.y-1, w=3, h=3, kind="shrine")
            sr.name = "Void Shrine"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Hidden cache (behind secret door on main island)
    if special_rng.chance(0.25):
        # Find a wall on main island
        wall_candidates = []
        for y in range(main_room.y, main_room.y + main_room.h):
            for x in (main_room.x, main_room.x + main_room.w - 1):
                if map_.in_bounds((x, y)) and map_.tile_at((x, y)) in (TileType.OBSIDIAN, TileType.CRYSTAL):
                    wall_candidates.append(Point(x, y))
        for x in range(main_room.x, main_room.x + main_room.w):
            for y in (main_room.y, main_room.y + main_room.h - 1):
                if map_.in_bounds((x, y)) and map_.tile_at((x, y)) in (TileType.OBSIDIAN, TileType.CRYSTAL):
                    wall_candidates.append(Point(x, y))

        if wall_candidates:
            secret_wall = special_rng.choice(wall_candidates)
            map_.set_tile(secret_wall, TileType.SECRET_DOOR)
            # Small cache behind
            cache_rect = Rect(secret_wall.x - 1, secret_wall.y - 1, 3, 3)
            carve_rect(map_, cache_rect, TileType.OBSIDIAN)
            sr = Room(id=len(map_.rooms), x=cache_rect.x, y=cache_rect.y, w=3, h=3, kind="secret")
            sr.name = "Hidden Cache"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Gravity well trap (on bridge)
    if special_rng.chance(0.2):
        bridge_tiles = [Point(x, y) for y in range(height) for x in range(width)
                        if is_walkable_void(map_.tile_at((x, y)))
                        and not any(r.x <= x < r.x + r.w and r.y <= y < r.y + r.h for r in rooms)]
        if bridge_tiles:
            trap_pos = special_rng.choice(bridge_tiles)
            map_.set_tile(trap_pos, TileType.PRESSURE_PLATE)
            sr = Room(id=len(map_.rooms), x=trap_pos.x-1, y=trap_pos.y-1, w=3, h=3, kind="trap_bridge")
            sr.name = "Gravity Well"
            map_.add_room(sr)
            special_rooms.append(sr)

    # ---------------------------------------------------------------- spawns
    monster_spawns: list[MonsterSpawn] = []
    item_spawns: list[ItemSpawn] = []
    trap_spawns: list[TrapSpawn] = []
    feature_spawns: list[FeatureSpawn] = []

    biome_id = biome["id"]

    # Monster spawns on islands (void monsters)
    for room in rooms:
        if room.kind in ("vault", "shop", "shrine", "secret", "throne", "trap_bridge"):
            continue
        walkable_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                          for x in range(room.x, room.x + room.w)
                          if is_walkable_void(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
        if not walkable_spots:
            continue
        count = min(spawn_rng.randint(1, 2), len(walkable_spots))
        spawn_rng.shuffle(walkable_spots)
        for i in range(count):
            pos = walkable_spots[i]
            monster_spawns.append(MonsterSpawn(
                def_id=pick_monsters_for_floor(spawn_rng, depth, biome_id, 1)[0],
                pos=pos
            ))
            exclude_spawns.add(pos)

    # Item spawns
    for room in rooms:
        if room.kind in ("shop", "shrine", "secret", "throne", "trap_bridge"):
            continue
        walkable_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                          for x in range(room.x, room.x + room.w)
                          if is_walkable_void(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
        if not walkable_spots:
            continue
        count = min(spawn_rng.randint(0, 1), len(walkable_spots))
        spawn_rng.shuffle(walkable_spots)
        for i in range(count):
            pos = walkable_spots[i]
            item_spawns.append(ItemSpawn(pos=pos,
                base_id=pick_items_for_floor(spawn_rng, depth, biome_id, 1)[0]))
            exclude_spawns.add(pos)

    # Vault key and loot
    for sroom in special_rooms:
        if sroom.kind == "vault":
            other_rooms = [r for r in rooms if r != sroom and r != main_room]
            if other_rooms:
                key_room = special_rng.choice(other_rooms)
                walkable_spots = [Point(x, y) for y in range(key_room.y, key_room.y + key_room.h)
                                  for x in range(key_room.x, key_room.x + key_room.w)
                                  if is_walkable_void(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
                if walkable_spots:
                    key_pos = special_rng.choice(walkable_spots)
                    item_spawns.append(ItemSpawn(pos=key_pos, base_id="key_bone"))  # Bone key for void
                    exclude_spawns.add(key_pos)
            walkable_spots = [Point(x, y) for y in range(sroom.y, sroom.y + sroom.h)
                              for x in range(sroom.x, sroom.x + sroom.w)
                              if is_walkable_void(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
            for _ in range(special_rng.randint(2, 3)):
                if walkable_spots:
                    pos = special_rng.choice(walkable_spots)
                    walkable_spots.remove(pos)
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

    # Secret cache chest
    for sroom in special_rooms:
        if sroom.kind == "secret":
            feature_spawns.append(FeatureSpawn(kind="chest", pos=sroom.center,
                                               meta={"loot": pick_items_for_floor(spawn_rng, depth, biome_id, 2)}))
            exclude_spawns.add(sroom.center)

    # Throne feature
    for sroom in special_rooms:
        if sroom.kind == "throne":
            feature_spawns.append(FeatureSpawn(kind="throne", pos=down_pos,
                                               meta={"boss_arena": True}))
            exclude_spawns.add(down_pos)

    # Traps (teleport, gravity, alarm)
    trap_kinds = ["teleport", "pit", "alarm", "gas"]
    for _ in range(spawn_rng.randint(1, 3)):
        all_walkable = [Point(x, y) for y in range(height) for x in range(width)
                        if is_walkable_void(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
        if all_walkable:
            pos = spawn_rng.choice(all_walkable)
            trap_spawns.append(TrapSpawn(kind=spawn_rng.choice(trap_kinds), pos=pos))
            exclude_spawns.add(pos)

    # Boss floor (always floor 27 for void)
    boss_arena = None
    if depth in (5, 10, 15, 20, 25, 27):
        boss_data = CONTENT.boss_for_floor(depth)
        if boss_data:
            boss_id = boss_data["id"]
            # Boss at throne
            monster_spawns.append(MonsterSpawn(def_id=boss_id, pos=down_pos, boss=True))
            exclude_spawns.add(down_pos)
            boss_arena = {"room": {"x": main_room.x, "y": main_room.y,
                                    "w": main_room.w, "h": main_room.h},
                          "boss_id": boss_id,
                          "throne_pos": {"x": down_pos.x, "y": down_pos.y}}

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
        notes={"generator": "void"},
    )


def is_walkable_void(tile: int) -> bool:
    from game.world.tile import TileType, is_walkable
    return is_walkable(tile) and tile not in (TileType.CHASM, TileType.VOID, TileType.LAVA, TileType.DEEP_WATER)


def carve_void_bridge(map_: GameMap, a: Point, b: Point, rng: Rng) -> None:
    """Carve a narrow obsidian/crystal bridge over chasm."""
    x, y = a.x, a.y
    tx, ty = b.x, b.y

    # Straight line with slight meander
    steps = max(abs(tx - x), abs(ty - y))
    if steps == 0:
        return

    for i in range(steps + 1):
        t = i / steps
        bx = int(x + (tx - x) * t)
        by = int(y + (ty - y) * t)

        # Add slight perpendicular offset for organic feel
        if rng.chance(0.2) and steps > 5:
            offset = rng.choice([-1, 1])
            if abs(tx - x) > abs(ty - y):
                by += offset
            else:
                bx += offset

        if map_.in_bounds((bx, by)):
            # Bridge is obsidian or crystal
            tile = rng.choice([TileType.OBSIDIAN, TileType.CRYSTAL, TileType.OBSIDIAN])
            map_.set_tile((bx, by), tile)

            # Occasional support pillar down into chasm (visual only, not walkable)
            # Not implemented as it would require 3D

    # Ensure endpoints connect
    if map_.in_bounds((x, y)):
        map_.set_tile((x, y), rng.choice([TileType.OBSIDIAN, TileType.CRYSTAL]))
    if map_.in_bounds((tx, ty)):
        map_.set_tile((tx, ty), rng.choice([TileType.OBSIDIAN, TileType.CRYSTAL]))