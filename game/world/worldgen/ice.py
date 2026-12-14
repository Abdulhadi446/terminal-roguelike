"""Ice generator (frozen halls, ice/snow/frozen water, crystals).

Cold-themed biome with slippery ice, frozen pools, and crystalline formations.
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


@register_generator("ice")
def generate_ice(rng: Rng, biome: dict, depth: int, width: int = 80, height: int = 34) -> Generation:
    """Generate frozen halls with ice, snow, and crystals."""
    map_ = GameMap(width, height, fill=TileType.WALL)
    params = biome.get("params", {})
    ice_ratio = params.get("ice", 0.2)
    target_rooms = params.get("rooms", 10)

    # RNG streams
    hall_rng = rng.derive("halls")
    ice_rng = rng.derive("ice")
    crystal_rng = rng.derive("crystals")
    spawn_rng = rng.derive("spawns")
    special_rng = rng.derive("special")
    stair_rng = rng.derive("stairs")

    # ---------------------------------------------------------------- frozen halls (rectangular rooms)
    rooms: list[Room] = []
    min_w, min_h = 6, 4
    max_w, max_h = 16, 10

    for i in range(target_rooms):
        attempts = 0
        while attempts < 50:
            attempts += 1
            w = hall_rng.randint(min_w, max_w)
            h = hall_rng.randint(min_h, max_h)
            x = hall_rng.randint(1, width - w - 1)
            y = hall_rng.randint(1, height - h - 1)
            rect = Rect(x, y, w, h)

            overlaps = False
            for r in rooms:
                if rect.intersects(r.rect, pad=2):
                    overlaps = True
                    break
            if overlaps:
                continue

            # Carve hall with snow floor
            carve_rect(map_, rect, TileType.SNOW)
            # Snow walls
            for yy in range(y - 1, y + h + 1):
                for xx in (x - 1, x + w):
                    if map_.in_bounds((xx, yy)) and map_.tile_at((xx, yy)) == TileType.WALL:
                        map_.set_tile((xx, yy), TileType.SNOW_WALL)
            for xx in range(x - 1, x + w + 1):
                for yy in (y - 1, y + h):
                    if map_.in_bounds((xx, yy)) and map_.tile_at((xx, yy)) == TileType.WALL:
                        map_.set_tile((xx, yy), TileType.SNOW_WALL)

            room = Room(id=len(rooms), x=x, y=y, w=w, h=h, kind="hall")
            rooms.append(room)
            map_.add_room(room)
            break

    if not rooms:
        carve_rect(map_, Rect(2, 2, width - 4, height - 4), TileType.SNOW)
        rooms.append(Room(id=0, x=2, y=2, w=width-4, h=height-4, kind="hall"))
        map_.add_room(rooms[0])

    # Connect halls with corridors
    centers = [r.center for r in rooms]
    for i in range(1, len(rooms)):
        a = centers[i - 1]
        b = centers[i]
        carve_ice_corridor(map_, a, b, hall_rng)

    # ---------------------------------------------------------------- ice patches
    # Convert some floor to ice (slippery)
    for room in rooms:
        ice_tiles = int(room.w * room.h * ice_ratio)
        for _ in range(ice_tiles):
            px = ice_rng.randint(room.x, room.x + room.w - 1)
            py = ice_rng.randint(room.y, room.y + room.h - 1)
            if map_.tile_at((px, py)) == TileType.SNOW:
                map_.set_tile((px, py), TileType.ICE)

    # Frozen water pools
    for room in rooms:
        if ice_rng.chance(0.3):
            pool_count = ice_rng.randint(1, 2)
            for _ in range(pool_count):
                px = ice_rng.randint(room.x + 1, room.x + room.w - 2)
                py = ice_rng.randint(room.y + 1, room.y + room.h - 2)
                pool_size = ice_rng.randint(2, 4)
                for dy in range(pool_size):
                    for dx in range(pool_size):
                        nx, ny = px + dx, py + dy
                        if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) in (TileType.SNOW, TileType.ICE):
                            if ice_rng.chance(0.7):
                                map_.set_tile((nx, ny), TileType.FROZEN_WATER)

    # Crystal formations
    for room in rooms:
        crystal_count = crystal_rng.randint(1, max(1, (room.w * room.h) // 40))
        for _ in range(crystal_count):
            px = crystal_rng.randint(room.x + 1, room.x + room.w - 2)
            py = crystal_rng.randint(room.y + 1, room.y + room.h - 2)
            if map_.tile_at((px, py)) in (TileType.SNOW, TileType.ICE, TileType.FROZEN_WATER):
                if crystal_rng.chance(0.3):
                    map_.set_tile((px, py), TileType.CRYSTAL)

    # Ice pillars
    for room in rooms:
        if room.w >= 8 and room.h >= 6 and ice_rng.chance(0.25):
            for _ in range(ice_rng.randint(1, 2)):
                px = ice_rng.randint(room.x + 1, room.x + room.w - 2)
                py = ice_rng.randint(room.y + 1, room.y + room.h - 2)
                if map_.tile_at((px, py)) in (TileType.SNOW, TileType.ICE):
                    map_.set_tile((px, py), TileType.ROCK)  # Ice pillar

    # ---------------------------------------------------------------- stairs & player start
    start_room = rooms[0]
    walkable_spots = [Point(x, y) for y in range(start_room.y, start_room.y + start_room.h)
                      for x in range(start_room.x, start_room.x + start_room.w)
                      if is_walkable_ice(map_.tile_at((x, y)))]
    if not walkable_spots:
        p = start_room.center
        map_.set_tile(p, TileType.SNOW)
        walkable_spots = [p]
    player_start = stair_rng.choice(walkable_spots)

    farthest_room = max(rooms, key=lambda r: player_start.manhattan(r.center))
    walkable_spots = [Point(x, y) for y in range(farthest_room.y, farthest_room.y + farthest_room.h)
                      for x in range(farthest_room.x, farthest_room.x + farthest_room.w)
                      if is_walkable_ice(map_.tile_at((x, y)))]
    if not walkable_spots:
        p = farthest_room.center
        map_.set_tile(p, TileType.SNOW)
        walkable_spots = [p]
    down_pos = stair_rng.choice(walkable_spots)

    up_pos = None
    if depth > 1:
        other_rooms = [r for r in rooms if r != start_room]
        if other_rooms:
            up_room = min(other_rooms, key=lambda r: player_start.manhattan(r.center))
            walkable_spots = [Point(x, y) for y in range(up_room.y, up_room.y + up_room.h)
                              for x in range(up_room.x, up_room.x + up_room.w)
                              if is_walkable_ice(map_.tile_at((x, y)))]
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

    # Crystal vault
    if len(rooms) >= 3 and special_rng.chance(0.5):
        vault_room = special_rng.choice([r for r in rooms if r != start_room and r != farthest_room])
        # Fill with crystals
        for y in range(vault_room.y, vault_room.y + vault_room.h):
            for x in range(vault_room.x, vault_room.x + vault_room.w):
                if map_.tile_at((x, y)) in (TileType.SNOW, TileType.ICE):
                    if special_rng.chance(0.4):
                        map_.set_tile((x, y), TileType.CRYSTAL)
        # Locked door
        for dx, dy in DIRS4:
            nx, ny = vault_room.center.x + dx, vault_room.center.y + dy
            if map_.in_bounds((nx, ny)) and is_walkable_ice(map_.tile_at((nx, ny))):
                place_door(map_, Point(nx, ny), locked=True)
                break
        vr = Room(id=len(map_.rooms), x=vault_room.x, y=vault_room.y, w=vault_room.w, h=vault_room.h, kind="vault")
        vr.name = "Crystal Vault"
        map_.add_room(vr)
        special_rooms.append(vr)

    # Frozen trader (shop)
    if len(rooms) >= 2 and special_rng.chance(0.4):
        shop_room = special_rng.choice([r for r in rooms if r != start_room])
        shop_pos = random_pos_in_room(map_, shop_room, special_rng, margin=1)
        if shop_pos and is_walkable_ice(map_.tile_at(shop_pos)):
            map_.set_tile(shop_pos, TileType.SHOP_RUG)
            sr = Room(id=len(map_.rooms), x=shop_pos.x-1, y=shop_pos.y-1, w=3, h=3, kind="shop")
            sr.name = "Frozen Trader"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Ice shrine
    if special_rng.chance(0.3):
        shrine_room = special_rng.choice(rooms)
        shrine_pos = random_pos_in_room(map_, shrine_room, special_rng, margin=1)
        if shrine_pos and is_walkable_ice(map_.tile_at(shrine_pos)):
            map_.set_tile(shrine_pos, TileType.ALTAR)
            sr = Room(id=len(map_.rooms), x=shrine_pos.x-1, y=shrine_pos.y-1, w=3, h=3, kind="shrine")
            sr.name = "Ice Shrine"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Hidden crevasse (secret room)
    if len(rooms) >= 2 and special_rng.chance(0.25):
        secret_room = special_rng.choice([r for r in rooms if r != start_room])
        sx = special_rng.randint(secret_room.x + 1, secret_room.x + secret_room.w - 2)
        sy = special_rng.randint(secret_room.y + 1, secret_room.y + secret_room.h - 2)
        secret_rect = Rect(sx - 1, sy - 1, 3, 3)
        carve_rect(map_, secret_rect, TileType.SNOW)
        for dx, dy in DIRS4:
            nx, ny = sx + dx, sy + dy
            if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.SNOW_WALL:
                map_.set_tile((nx, ny), TileType.SECRET_DOOR)
                break
        sr = Room(id=len(map_.rooms), x=secret_rect.x, y=secret_rect.y, w=3, h=3, kind="secret")
        sr.name = "Hidden Crevasse"
        map_.add_room(sr)
        special_rooms.append(sr)

    # Avalanche trap corridor
    if special_rng.chance(0.2):
        corridor_tiles = [Point(x, y) for y in range(height) for x in range(width)
                          if is_walkable_ice(map_.tile_at((x, y)))
                          and not any(r.x <= x < r.x + r.w and r.y <= y < r.y + r.h for r in rooms)]
        if corridor_tiles:
            trap_pos = special_rng.choice(corridor_tiles)
            map_.set_tile(trap_pos, TileType.PRESSURE_PLATE)
            sr = Room(id=len(map_.rooms), x=trap_pos.x-1, y=trap_pos.y-1, w=3, h=3, kind="trap_corridor")
            sr.name = "Avalanche Trap"
            map_.add_room(sr)
            special_rooms.append(sr)

    # ---------------------------------------------------------------- spawns
    monster_spawns: list[MonsterSpawn] = []
    item_spawns: list[ItemSpawn] = []
    trap_spawns: list[TrapSpawn] = []
    feature_spawns: list[FeatureSpawn] = []

    biome_id = biome["id"]

    # Monster spawns
    for room in rooms:
        if room.kind in ("vault", "shop", "shrine", "secret", "trap_corridor"):
            continue
        walkable_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                          for x in range(room.x, room.x + room.w)
                          if is_walkable_ice(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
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
        if room.kind in ("shop", "shrine", "secret", "trap_corridor"):
            continue
        walkable_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                          for x in range(room.x, room.x + room.w)
                          if is_walkable_ice(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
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
                                  if is_walkable_ice(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
                if walkable_spots:
                    key_pos = special_rng.choice(walkable_spots)
                    item_spawns.append(ItemSpawn(pos=key_pos, base_id="key_iron"))
                    exclude_spawns.add(key_pos)
            walkable_spots = [Point(x, y) for y in range(sroom.y, sroom.y + sroom.h)
                              for x in range(sroom.x, sroom.x + sroom.w)
                              if is_walkable_ice(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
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

    # Traps (pit, spike, teleport - ice slick handled by tile)
    trap_kinds = ["pit", "spike", "teleport", "alarm", "gas"]
    for _ in range(spawn_rng.randint(2, 5)):
        all_walkable = [Point(x, y) for y in range(height) for x in range(width)
                        if is_walkable_ice(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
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
                              if is_walkable_ice(map_.tile_at((x, y)))]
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
        notes={"generator": "ice"},
    )


def is_walkable_ice(tile: int) -> bool:
    """Check if tile is walkable in ice biome (not wall, chasm, void)."""
    from game.world.tile import TileType, is_walkable
    return is_walkable(tile) and tile not in (TileType.CHASM, TileType.VOID, TileType.LAVA, TileType.DEEP_WATER)


def carve_ice_corridor(map_: GameMap, a: Point, b: Point, rng: Rng) -> None:
    """Carve a snow-floored corridor with snow walls."""
    x, y = a.x, a.y
    tx, ty = b.x, b.y

    # L-shaped
    step_x = 1 if tx > x else -1
    for xx in range(x, tx + step_x, step_x):
        if map_.in_bounds((xx, y)):
            map_.set_tile((xx, y), TileType.SNOW)
            for dy in (-1, 1):
                ny = y + dy
                if map_.in_bounds((xx, ny)) and map_.tile_at((xx, ny)) == TileType.WALL:
                    map_.set_tile((xx, ny), TileType.SNOW_WALL)

    step_y = 1 if ty > y else -1
    for yy in range(y, ty + step_y, step_y):
        if map_.in_bounds((tx, yy)):
            map_.set_tile((tx, yy), TileType.SNOW)
            for dx in (-1, 1):
                nx = tx + dx
                if map_.in_bounds((nx, yy)) and map_.tile_at((nx, yy)) == TileType.WALL:
                    map_.set_tile((nx, ny), TileType.SNOW_WALL)

    # Add some ice patches in corridor
    for _ in range(rng.randint(0, 2)):
        ix = rng.randint(min(x, tx), max(x, tx))
        iy = rng.randint(min(y, ty), max(y, ty))
        if map_.in_bounds((ix, iy)) and map_.tile_at((ix, iy)) == TileType.SNOW:
            map_.set_tile((ix, iy), TileType.ICE)