"""Crypt generator (tight stone crypts, graves, bones, webs).

Sepulchral biome with narrow corridors, grave rooms, and undead themes.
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


@register_generator("crypt")
def generate_crypt(rng: Rng, biome: dict, depth: int, width: int = 80, height: int = 34) -> Generation:
    """Generate tight crypt corridors and sepulchral chambers."""
    map_ = GameMap(width, height, fill=TileType.WALL)
    params = biome.get("params", {})
    room_density = params.get("room_density", 0.55)
    lit_chance = params.get("lit_rooms", 0.18)

    # RNG streams
    crypt_rng = rng.derive("crypt")
    corridor_rng = rng.derive("corridors")
    decor_rng = rng.derive("decor")
    spawn_rng = rng.derive("spawns")
    special_rng = rng.derive("special")
    stair_rng = rng.derive("stairs")

    # ---------------------------------------------------------------- crypt rooms (smaller, tighter)
    rooms: list[Room] = []
    min_w, min_h = 3, 3
    max_w, max_h = 10, 8
    target_rooms = int((width * height * room_density) / (max_w * max_h * 0.5))
    target_rooms = max(8, min(target_rooms, 25))

    for i in range(target_rooms):
        attempts = 0
        while attempts < 100:
            attempts += 1
            w = crypt_rng.randint(min_w, max_w)
            h = crypt_rng.randint(min_h, max_h)
            x = crypt_rng.randint(1, width - w - 1)
            y = crypt_rng.randint(1, height - h - 1)
            rect = Rect(x, y, w, h)

            overlaps = False
            for r in rooms:
                if rect.intersects(r.rect, pad=1):
                    overlaps = True
                    break
            if overlaps:
                continue

            # Carve with crypt floor
            carve_rect(map_, rect, TileType.CRYPT_FLOOR)
            room = Room(id=len(rooms), x=x, y=y, w=w, h=h, kind="crypt")
            if crypt_rng.chance(lit_chance):
                room.lit = True
            rooms.append(room)
            map_.add_room(room)
            break

    if not rooms:
        carve_rect(map_, Rect(2, 2, width - 4, height - 4), TileType.CRYPT_FLOOR)
        rooms.append(Room(id=0, x=2, y=2, w=width-4, h=height-4, kind="crypt"))
        map_.add_room(rooms[0])

    # ---------------------------------------------------------------- corridors (narrow, winding)
    centers = [r.center for r in rooms]
    # MST connection
    connected = {0}
    for _ in range(len(rooms) - 1):
        best_dist = float("inf")
        best_pair = None
        for ci in connected:
            for cj in range(len(rooms)):
                if cj in connected:
                    continue
                d = centers[ci].manhattan(centers[cj])
                if d < best_dist:
                    best_dist = d
                    best_pair = (ci, cj)
        if best_pair:
            ci, cj = best_pair
            connected.add(cj)
            carve_crypt_corridor(map_, centers[ci], centers[cj], corridor_rng)

    # Additional cross-connections for loops
    for _ in range(crypt_rng.randint(1, 3)):
        if len(rooms) >= 2:
            a, b = crypt_rng.sample(centers, 2)
            carve_crypt_corridor(map_, a, b, corridor_rng)

    # ---------------------------------------------------------------- doors (iron/locked)
    for room in rooms:
        for y in range(room.y, room.y + room.h):
            for x in (room.x - 1, room.x + room.w):
                if map_.in_bounds((x, y)) and map_.tile_at((x, y)) == TileType.CRYPT_FLOOR:
                    # Check adjacent
                    adj_x = x + (1 if x < room.x else -1)
                    if map_.in_bounds((adj_x, y)) and map_.tile_at((adj_x, y)) == TileType.CRYPT_FLOOR:
                        if corridor_rng.chance(0.8):
                            place_door(map_, Point(x, y), locked=corridor_rng.chance(0.15))
        for x in range(room.x, room.x + room.w):
            for y in (room.y - 1, room.y + room.h):
                if map_.in_bounds((x, y)) and map_.tile_at((x, y)) == TileType.CRYPT_FLOOR:
                    adj_y = y + (1 if y < room.y else -1)
                    if map_.in_bounds((x, adj_y)) and map_.tile_at((x, adj_y)) == TileType.CRYPT_FLOOR:
                        if corridor_rng.chance(0.8):
                            place_door(map_, Point(x, y), locked=corridor_rng.chance(0.15))

    # ---------------------------------------------------------------- crypt decor
    # Graves, bones, webs, rubble
    for room in rooms:
        # Graves (blocking)
        grave_count = decor_rng.randint(0, max(1, (room.w * room.h) // 12))
        for _ in range(grave_count):
            gx = decor_rng.randint(room.x, room.x + room.w - 1)
            gy = decor_rng.randint(room.y, room.y + room.h - 1)
            if map_.tile_at((gx, gy)) == TileType.CRYPT_FLOOR and decor_rng.chance(0.7):
                map_.set_tile((gx, gy), TileType.GRAVE)

        # Bone piles
        bone_count = decor_rng.randint(1, max(1, (room.w * room.h) // 8))
        for _ in range(bone_count):
            bx = decor_rng.randint(room.x, room.x + room.w - 1)
            by = decor_rng.randint(room.y, room.y + room.h - 1)
            if map_.tile_at((bx, by)) == TileType.CRYPT_FLOOR:
                map_.set_tile((bx, by), TileType.BONE)

        # Webs
        web_count = decor_rng.randint(0, max(1, (room.w * room.h) // 15))
        for _ in range(web_count):
            wx = decor_rng.randint(room.x, room.x + room.w - 1)
            wy = decor_rng.randint(room.y, room.y + room.h - 1)
            if map_.tile_at((wx, wy)) == TileType.CRYPT_FLOOR and decor_rng.chance(0.5):
                map_.set_tile((wx, wy), TileType.WEB)

        # Rubble
        rubble_count = decor_rng.randint(0, max(1, (room.w * room.h) // 20))
        for _ in range(rubble_count):
            rx = decor_rng.randint(room.x, room.x + room.w - 1)
            ry = decor_rng.randint(room.y, room.y + room.h - 1)
            if map_.tile_at((rx, ry)) == TileType.CRYPT_FLOOR and decor_rng.chance(0.3):
                map_.set_tile((rx, ry), TileType.RUBBLE)

    # Corridor decor
    corridor_tiles = [Point(x, y) for y in range(height) for x in range(width)
                      if map_.tile_at((x, y)) == TileType.CRYPT_FLOOR
                      and not any(r.x <= x < r.x + r.w and r.y <= y < r.y + r.h for r in rooms)]
    for p in corridor_tiles:
        if decor_rng.chance(0.1):
            map_.set_tile(p, decor_rng.choice([TileType.BONE, TileType.RUBBLE, TileType.WEB]))

    # Braziers (some lit, some unlit)
    for room in rooms:
        for _ in range(decor_rng.randint(0, 2)):
            bx = decor_rng.randint(room.x + 1, room.x + room.w - 2)
            by = decor_rng.randint(room.y + 1, room.y + room.h - 2)
            if map_.tile_at((bx, by)) == TileType.CRYPT_FLOOR:
                map_.set_tile((bx, by), decor_rng.choice([TileType.BRAZIER, TileType.BRAZIER_OUT]))

    # ---------------------------------------------------------------- stairs & player start
    start_room = rooms[0]
    walkable_spots = [Point(x, y) for y in range(start_room.y, start_room.y + start_room.h)
                      for x in range(start_room.x, start_room.x + start_room.w)
                      if is_walkable_crypt(map_.tile_at((x, y)))]
    if not walkable_spots:
        p = start_room.center
        map_.set_tile(p, TileType.CRYPT_FLOOR)
        walkable_spots = [p]
    player_start = stair_rng.choice(walkable_spots)

    farthest_room = max(rooms, key=lambda r: player_start.manhattan(r.center))
    walkable_spots = [Point(x, y) for y in range(farthest_room.y, farthest_room.y + farthest_room.h)
                      for x in range(farthest_room.x, farthest_room.x + farthest_room.w)
                      if is_walkable_crypt(map_.tile_at((x, y)))]
    if not walkable_spots:
        p = farthest_room.center
        map_.set_tile(p, TileType.CRYPT_FLOOR)
        walkable_spots = [p]
    down_pos = stair_rng.choice(walkable_spots)

    up_pos = None
    if depth > 1:
        other_rooms = [r for r in rooms if r != start_room]
        if other_rooms:
            up_room = min(other_rooms, key=lambda r: player_start.manhattan(r.center))
            walkable_spots = [Point(x, y) for y in range(up_room.y, up_room.y + up_room.h)
                              for x in range(up_room.x, up_room.x + up_room.w)
                              if is_walkable_crypt(map_.tile_at((x, y)))]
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

    # Ossuary vault (bone-covered, locked)
    if len(rooms) >= 3 and special_rng.chance(0.6):
        vault_room = special_rng.choice([r for r in rooms if r != start_room and r != farthest_room])
        # Heavy bones
        for y in range(vault_room.y, vault_room.y + vault_room.h):
            for x in range(vault_room.x, vault_room.x + vault_room.w):
                if map_.tile_at((x, y)) == TileType.CRYPT_FLOOR and special_rng.chance(0.6):
                    map_.set_tile((x, y), TileType.BONE)
        # Locked iron door
        for dx, dy in DIRS4:
            nx, ny = vault_room.center.x + dx, vault_room.center.y + dy
            if map_.in_bounds((nx, ny)) and is_walkable_crypt(map_.tile_at((nx, ny))):
                place_door(map_, Point(nx, ny), locked=True)
                break
        vr = Room(id=len(map_.rooms), x=vault_room.x, y=vault_room.y, w=vault_room.w, h=vault_room.h, kind="vault")
        vr.name = "Ossuary Vault"
        map_.add_room(vr)
        special_rooms.append(vr)

    # Bone trader (shop)
    if len(rooms) >= 2 and special_rng.chance(0.35):
        shop_room = special_rng.choice([r for r in rooms if r != start_room])
        shop_pos = random_pos_in_room(map_, shop_room, special_rng, margin=1)
        if shop_pos and is_walkable_crypt(map_.tile_at(shop_pos)):
            map_.set_tile(shop_pos, TileType.SHOP_RUG)
            sr = Room(id=len(map_.rooms), x=shop_pos.x-1, y=shop_pos.y-1, w=3, h=3, kind="shop")
            sr.name = "Bone Trader"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Prayer shrine
    if special_rng.chance(0.3):
        shrine_room = special_rng.choice(rooms)
        shrine_pos = random_pos_in_room(map_, shrine_room, special_rng, margin=1)
        if shrine_pos and is_walkable_crypt(map_.tile_at(shrine_pos)):
            map_.set_tile(shrine_pos, TileType.ALTAR)
            sr = Room(id=len(map_.rooms), x=shrine_pos.x-1, y=shrine_pos.y-1, w=3, h=3, kind="shrine")
            sr.name = "Prayer Shrine"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Secret sepulcher
    if len(rooms) >= 2 and special_rng.chance(0.25):
        secret_room = special_rng.choice([r for r in rooms if r != start_room])
        sx = special_rng.randint(secret_room.x + 1, secret_room.x + secret_room.w - 2)
        sy = special_rng.randint(secret_room.y + 1, secret_room.y + secret_room.h - 2)
        secret_rect = Rect(sx - 1, sy - 1, 3, 3)
        carve_rect(map_, secret_rect, TileType.CRYPT_FLOOR)
        for dx, dy in DIRS4:
            nx, ny = sx + dx, sy + dy
            if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.WALL:
                map_.set_tile((nx, ny), TileType.SECRET_DOOR)
                break
        sr = Room(id=len(map_.rooms), x=secret_rect.x, y=secret_rect.y, w=3, h=3, kind="secret")
        sr.name = "Secret Sepulcher"
        map_.add_room(sr)
        special_rooms.append(sr)

    # Trapped corridor (spike/pressure plate)
    if special_rng.chance(0.2):
        if corridor_tiles:
            trap_pos = special_rng.choice(corridor_tiles)
            map_.set_tile(trap_pos, TileType.PRESSURE_PLATE)
            # Spikes around
            for dx, dy in DIRS4:
                nx, ny = trap_pos.x + dx, trap_pos.y + dy
                if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.CRYPT_FLOOR:
                    if special_rng.chance(0.5):
                        map_.set_tile((nx, ny), TileType.SPIKE_FLOOR)
            sr = Room(id=len(map_.rooms), x=trap_pos.x-1, y=trap_pos.y-1, w=3, h=3, kind="trap_corridor")
            sr.name = "Trapped Corridor"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Lever puzzle room (opens secret passage)
    if len(rooms) >= 2 and special_rng.chance(0.15):
        lever_room = special_rng.choice([r for r in rooms if r != start_room])
        lever_pos = random_pos_in_room(map_, lever_room, special_rng, margin=1)
        if lever_pos:
            sr = Room(id=len(map_.rooms), x=lever_pos.x-1, y=lever_pos.y-1, w=3, h=3, kind="puzzle")
            sr.name = "Lever Puzzle"
            map_.add_room(sr)
            special_rooms.append(sr)

    # ---------------------------------------------------------------- spawns
    monster_spawns: list[MonsterSpawn] = []
    item_spawns: list[ItemSpawn] = []
    trap_spawns: list[TrapSpawn] = []
    feature_spawns: list[FeatureSpawn] = []

    biome_id = biome["id"]

    # Monster spawns (undead-heavy)
    for room in rooms:
        if room.kind in ("vault", "shop", "shrine", "secret", "trap_corridor", "puzzle"):
            continue
        walkable_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                          for x in range(room.x, room.x + room.w)
                          if is_walkable_crypt(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
        if not walkable_spots:
            continue
        count = min(spawn_rng.randint(1, 3), len(walkable_spots))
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
        if room.kind in ("shop", "shrine", "secret", "trap_corridor", "puzzle"):
            continue
        walkable_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                          for x in range(room.x, room.x + room.w)
                          if is_walkable_crypt(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
        if not walkable_spots:
            continue
        count = min(spawn_rng.randint(0, 2), len(walkable_spots))
        spawn_rng.shuffle(walkable_spots)
        for i in range(count):
            pos = walkable_spots[i]
            item_spawns.append(ItemSpawn(pos=pos,
                base_id=pick_items_for_floor(spawn_rng, depth, biome_id, 1)[0]))
            exclude_spawns.add(pos)

    # Vault key and loot
    for sroom in special_rooms:
        if sroom.kind == "vault":
            other_rooms = [r for r in rooms if r != sroom and r != start_room]
            if other_rooms:
                key_room = special_rng.choice(other_rooms)
                walkable_spots = [Point(x, y) for y in range(key_room.y, key_room.y + key_room.h)
                                  for x in range(key_room.x, key_room.x + key_room.w)
                                  if is_walkable_crypt(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
                if walkable_spots:
                    key_pos = special_rng.choice(walkable_spots)
                    item_spawns.append(ItemSpawn(pos=key_pos, base_id="key_iron"))
                    exclude_spawns.add(key_pos)
            walkable_spots = [Point(x, y) for y in range(sroom.y, sroom.y + sroom.h)
                              for x in range(sroom.x, sroom.x + sroom.w)
                              if is_walkable_crypt(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
            for _ in range(special_rng.randint(2, 4)):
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

    # Secret room chest
    for sroom in special_rooms:
        if sroom.kind == "secret":
            feature_spawns.append(FeatureSpawn(kind="chest", pos=sroom.center,
                                               meta={"loot": pick_items_for_floor(spawn_rng, depth, biome_id, 2)}))
            exclude_spawns.add(sroom.center)

    # Puzzle room lever
    for sroom in special_rooms:
        if sroom.kind == "puzzle":
            feature_spawns.append(FeatureSpawn(kind="lever", pos=sroom.center,
                                               meta={"puzzle": True, "opens": "secret"}))
            exclude_spawns.add(sroom.center)

    # Traps (spike, pit, gas, teleport)
    trap_kinds = ["spike", "pit", "gas", "teleport", "alarm", "acid"]
    for _ in range(spawn_rng.randint(2, 6)):
        all_walkable = [Point(x, y) for y in range(height) for x in range(width)
                        if is_walkable_crypt(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
        if all_walkable:
            pos = spawn_rng.choice(all_walkable)
            trap_spawns.append(TrapSpawn(kind=spawn_rng.choice(trap_kinds), pos=pos))
            exclude_spawns.add(pos)

    # Boss floor
    boss_arena = None
    if depth in (5, 10, 15, 20, 25, 27):
        boss_data = CONTENT.boss_for_floor(depth)
        if boss_data:
            boss_id = boss_data["id"]
            arena_room = farthest_room
            walkable_spots = [Point(x, y) for y in range(arena_room.y, arena_room.y + arena_room.h)
                              for x in range(arena_room.x, arena_room.x + arena_room.w)
                              if is_walkable_crypt(map_.tile_at((x, y)))]
            if walkable_spots:
                boss_pos = spawn_rng.choice(walkable_spots)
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
        notes={"generator": "crypt"},
    )


def is_walkable_crypt(tile: int) -> bool:
    from game.world.tile import TileType, is_walkable
    return is_walkable(tile) and tile not in (TileType.CHASM, TileType.VOID, TileType.LAVA, TileType.DEEP_WATER, TileType.GRAVE)


def carve_crypt_corridor(map_: GameMap, a: Point, b: Point, rng: Rng) -> None:
    """Carve narrow winding crypt corridor from room a to room b."""
    # Find the rooms these centers belong to
    room_a = None
    room_b = None
    for room in map_.rooms:
        if room.center == a:
            room_a = room
        if room.center == b:
            room_b = room
    
    # Start from room edge, not center
    x, y = a.x, a.y
    tx, ty = b.x, b.y
    
    # Determine which edge of room_a to start from
    if room_a:
        if tx > x:
            x = room_a.x + room_a.w - 1  # Right edge
        elif tx < x:
            x = room_a.x  # Left edge
        elif ty > y:
            y = room_a.y + room_a.h - 1  # Bottom edge
        elif ty < y:
            y = room_a.y  # Top edge
    
    # Determine which edge of room_b to end at
    if room_b:
        if tx > x:
            tx = room_b.x  # Left edge
        elif tx < x:
            tx = room_b.x + room_b.w - 1  # Right edge
        elif ty > y:
            ty = room_b.y  # Top edge
        elif ty < y:
            ty = room_b.y + room_b.h - 1  # Bottom edge

    # Randomize path: sometimes horizontal first, sometimes vertical
    if rng.chance(0.5):
        # Horizontal then vertical
        step_x = 1 if tx > x else -1
        for xx in range(x, tx + step_x, step_x):
            if map_.in_bounds((xx, y)):
                map_.set_tile((xx, y), TileType.CRYPT_FLOOR)
        step_y = 1 if ty > y else -1
        for yy in range(y, ty + step_y, step_y):
            if map_.in_bounds((tx, yy)):
                map_.set_tile((tx, yy), TileType.CRYPT_FLOOR)
    else:
        # Vertical then horizontal
        step_y = 1 if ty > y else -1
        for yy in range(y, ty + step_y, step_y):
            if map_.in_bounds((x, yy)):
                map_.set_tile((x, yy), TileType.CRYPT_FLOOR)
        step_x = 1 if tx > x else -1
        for xx in range(x, tx + step_x, step_x):
            if map_.in_bounds((xx, ty)):
                map_.set_tile((xx, ty), TileType.CRYPT_FLOOR)

    # Occasionally add a bend
    if rng.chance(0.3):
        bx = rng.randint(min(x, tx), max(x, tx))
        by = rng.randint(min(y, ty), max(y, ty))
        if map_.in_bounds((bx, by)):
            map_.set_tile((bx, by), TileType.CRYPT_FLOOR)