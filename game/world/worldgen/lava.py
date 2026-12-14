"""Lava generator (obsidian chambers, lava rivers, safe paths).

Fire-themed biome with lava pools, obsidian walls, and safe stepping stones.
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


@register_generator("lava")
def generate_lava(rng: Rng, biome: dict, depth: int, width: int = 80, height: int = 34) -> Generation:
    """Generate lava-filled chambers with obsidian and safe paths."""
    map_ = GameMap(width, height, fill=TileType.WALL)
    params = biome.get("params", {})
    lava_ratio = params.get("lava", 0.12)
    target_rooms = params.get("rooms", 13)

    # RNG streams
    chamber_rng = rng.derive("chambers")
    lava_rng = rng.derive("lava")
    path_rng = rng.derive("paths")
    spawn_rng = rng.derive("spawns")
    special_rng = rng.derive("special")
    stair_rng = rng.derive("stairs")

    # ---------------------------------------------------------------- obsidian chambers
    rooms: list[Room] = []
    min_w, min_h = 5, 4
    max_w, max_h = 14, 10

    for i in range(target_rooms):
        attempts = 0
        while attempts < 50:
            attempts += 1
            w = chamber_rng.randint(min_w, max_w)
            h = chamber_rng.randint(min_h, max_h)
            x = chamber_rng.randint(1, width - w - 1)
            y = chamber_rng.randint(1, height - h - 1)
            rect = Rect(x, y, w, h)

            overlaps = False
            for r in rooms:
                if rect.intersects(r.rect, pad=2):
                    overlaps = True
                    break
            if overlaps:
                continue

            # Carve chamber with obsidian walls
            carve_rect(map_, rect, TileType.FLOOR)
            # Walls become obsidian
            for yy in range(y - 1, y + h + 1):
                for xx in (x - 1, x + w):
                    if map_.in_bounds((xx, yy)) and map_.tile_at((xx, yy)) == TileType.WALL:
                        map_.tile_at((xx, yy))
                        map_.set_tile((xx, yy), TileType.OBSIDIAN)
            for xx in range(x - 1, x + w + 1):
                for yy in (y - 1, y + h):
                    if map_.in_bounds((xx, yy)) and map_.tile_at((xx, yy)) == TileType.WALL:
                        map_.set_tile((xx, yy), TileType.OBSIDIAN)

            room = Room(id=len(rooms), x=x, y=y, w=w, h=h, kind="chamber")
            rooms.append(room)
            map_.add_room(room)
            break

    if not rooms:
        carve_rect(map_, Rect(2, 2, width - 4, height - 4), TileType.FLOOR)
        rooms.append(Room(id=0, x=2, y=2, w=width-4, h=height-4, kind="chamber"))
        map_.add_room(rooms[0])

    # Connect chambers with corridors (obsidian-lined)
    centers = [r.center for r in rooms]
    for i in range(1, len(rooms)):
        a = centers[i - 1]
        b = centers[i]
        carve_lava_corridor(map_, a, b, chamber_rng)

    # ---------------------------------------------------------------- lava rivers
    # Carve main lava rivers through the map
    num_rivers = lava_rng.randint(2, 3)
    river_paths: list[list[Point]] = []

    for _ in range(num_rivers):
        edge = lava_rng.choice(["top", "bottom", "left", "right"])
        if edge == "top":
            start = Point(lava_rng.randint(5, width - 6), 0)
            end = Point(lava_rng.randint(5, width - 6), height - 1)
        elif edge == "bottom":
            start = Point(lava_rng.randint(5, width - 6), height - 1)
            end = Point(lava_rng.randint(5, width - 6), 0)
        elif edge == "left":
            start = Point(0, lava_rng.randint(3, height - 4))
            end = Point(width - 1, lava_rng.randint(3, height - 4))
        else:
            start = Point(width - 1, lava_rng.randint(3, height - 4))
            end = Point(0, lava_rng.randint(3, height - 4))

        path = carve_lava_river(map_, start, end, lava_rng, width=lava_rng.randint(2, 3))
        river_paths.append(path)

    # Lava pools in chambers
    for room in rooms:
        if lava_rng.chance(0.4):
            pool_count = lava_rng.randint(1, 2)
            for _ in range(pool_count):
                px = lava_rng.randint(room.x + 1, room.x + room.w - 2)
                py = lava_rng.randint(room.y + 1, room.y + room.h - 2)
                pool_size = lava_rng.randint(2, 4)
                for dy in range(pool_size):
                    for dx in range(pool_size):
                        nx, ny = px + dx, py + dy
                        if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.FLOOR:
                            if lava_rng.chance(0.7):
                                map_.set_tile((nx, ny), TileType.LAVA)

    # ---------------------------------------------------------------- safe paths (stepping stones / bridges)
    # Obsidian bridges over lava
    for y in range(1, height - 1):
        for x in range(1, width - 1):
            if map_.tile_at((x, y)) == TileType.LAVA:
                # Horizontal bridge
                left_safe = map_.in_bounds((x - 1, y)) and is_safe_tile(map_.tile_at((x - 1, y)))
                right_safe = map_.in_bounds((x + 1, y)) and is_safe_tile(map_.tile_at((x + 1, y)))
                if left_safe and right_safe and path_rng.chance(0.5):
                    map_.set_tile((x, y), TileType.OBSIDIAN)

                # Vertical bridge
                up_safe = map_.in_bounds((x, y - 1)) and is_safe_tile(map_.tile_at((x, y - 1)))
                down_safe = map_.in_bounds((x, y + 1)) and is_safe_tile(map_.tile_at((x, y + 1)))
                if up_safe and down_safe and path_rng.chance(0.5):
                    map_.set_tile((x, y), TileType.OBSIDIAN)

    # Stepping stones in lava pools
    lava_tiles = [Point(x, y) for y in range(height) for x in range(width)
                  if map_.tile_at((x, y)) == TileType.LAVA]
    for p in lava_tiles:
        lava_neighbors = sum(1 for dx, dy in DIRS8
                             if map_.in_bounds((p.x + dx, p.y + dy))
                             and map_.tile_at((p.x + dx, p.y + dy)) == TileType.LAVA)
        if lava_neighbors >= 5 and path_rng.chance(0.12):
            map_.set_tile(p, TileType.OBSIDIAN)

    # Ash/sand patches on floor
    for room in rooms:
        for _ in range(max(1, (room.w * room.h) // 60)):
            px = chamber_rng.randint(room.x + 1, room.x + room.w - 2)
            py = chamber_rng.randint(room.y + 1, room.y + room.h - 2)
            if map_.tile_at((px, py)) == TileType.FLOOR and chamber_rng.chance(0.3):
                map_.set_tile((px, py), chamber_rng.choice([TileType.ASH, TileType.SAND, TileType.RUBBLE]))

    # Brazier lighting
    for room in rooms:
        for _ in range(chamber_rng.randint(1, 3)):
            px = chamber_rng.randint(room.x + 1, room.x + room.w - 2)
            py = chamber_rng.randint(room.y + 1, room.y + room.h - 2)
            if map_.tile_at((px, py)) == TileType.FLOOR and chamber_rng.chance(0.4):
                map_.set_tile((px, py), TileType.BRAZIER)

    # ---------------------------------------------------------------- stairs & player start
    # Player start in first chamber (guaranteed safe)
    start_room = rooms[0]
    safe_spots = [Point(x, y) for y in range(start_room.y, start_room.y + start_room.h)
                  for x in range(start_room.x, start_room.x + start_room.w)
                  if is_safe_tile(map_.tile_at((x, y)))]
    if not safe_spots:
        p = start_room.center
        map_.set_tile(p, TileType.FLOOR)
        safe_spots = [p]
    player_start = stair_rng.choice(safe_spots)

    # Down stairs in farthest chamber
    farthest_room = max(rooms, key=lambda r: player_start.manhattan(r.center))
    safe_spots = [Point(x, y) for y in range(farthest_room.y, farthest_room.y + farthest_room.h)
                  for x in range(farthest_room.x, farthest_room.x + farthest_room.w)
                  if is_safe_tile(map_.tile_at((x, y)))]
    if not safe_spots:
        p = farthest_room.center
        map_.set_tile(p, TileType.FLOOR)
        safe_spots = [p]
    down_pos = stair_rng.choice(safe_spots)

    # Up stairs
    up_pos = None
    if depth > 1:
        other_rooms = [r for r in rooms if r != start_room]
        if other_rooms:
            up_room = min(other_rooms, key=lambda r: player_start.manhattan(r.center))
            safe_spots = [Point(x, y) for y in range(up_room.y, up_room.y + up_room.h)
                          for x in range(up_room.x, up_room.x + up_room.w)
                          if is_safe_tile(map_.tile_at((x, y)))]
            if safe_spots:
                up_pos = stair_rng.choice(safe_spots)

    if depth == 27:
        down_pos = None

    # ---------------------------------------------------------------- special rooms
    special_rooms: list[Room] = []
    exclude_spawns: set[Point] = {player_start}
    if up_pos:
        exclude_spawns.add(up_pos)
    if down_pos:
        exclude_spawns.add(down_pos)

    # Forge vault (locked, obsidian floor)
    if len(rooms) >= 3 and special_rng.chance(0.5):
        vault_room = special_rng.choice([r for r in rooms if r != start_room and r != farthest_room])
        # Convert floor to vault floor
        for y in range(vault_room.y, vault_room.y + vault_room.h):
            for x in range(vault_room.x, vault_room.x + vault_room.w):
                if map_.tile_at((x, y)) == TileType.FLOOR:
                    map_.set_tile((x, y), TileType.VAULT_FLOOR)
        # Locked door
        for dx, dy in DIRS4:
            nx, ny = vault_room.center.x + dx, vault_room.center.y + dy
            if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.FLOOR:
                place_door(map_, Point(nx, ny), locked=True)
                break
        vr = Room(id=len(map_.rooms), x=vault_room.x, y=vault_room.y, w=vault_room.w, h=vault_room.h, kind="vault")
        vr.name = "Forge Vault"
        map_.add_room(vr)
        special_rooms.append(vr)

    # Magma shop
    if len(rooms) >= 2 and special_rng.chance(0.4):
        shop_room = special_rng.choice([r for r in rooms if r != start_room])
        shop_pos = random_pos_in_room(map_, shop_room, special_rng, margin=1)
        if shop_pos and is_safe_tile(map_.tile_at(shop_pos)):
            map_.set_tile(shop_pos, TileType.SHOP_RUG)
            sr = Room(id=len(map_.rooms), x=shop_pos.x-1, y=shop_pos.y-1, w=3, h=3, kind="shop")
            sr.name = "Magma Merchant"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Fire shrine
    if special_rng.chance(0.3):
        shrine_room = special_rng.choice(rooms)
        shrine_pos = random_pos_in_room(map_, shrine_room, special_rng, margin=1)
        if shrine_pos and is_safe_tile(map_.tile_at(shrine_pos)):
            map_.set_tile(shrine_pos, TileType.ALTAR)
            sr = Room(id=len(map_.rooms), x=shrine_pos.x-1, y=shrine_pos.y-1, w=3, h=3, kind="shrine")
            sr.name = "Fire Shrine"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Hidden magma chamber (secret)
    if len(rooms) >= 2 and special_rng.chance(0.25):
        secret_room = special_rng.choice([r for r in rooms if r != start_room])
        sx = special_rng.randint(secret_room.x + 1, secret_room.x + secret_room.w - 2)
        sy = special_rng.randint(secret_room.y + 1, secret_room.y + secret_room.h - 2)
        secret_rect = Rect(sx - 1, sy - 1, 3, 3)
        carve_rect(map_, secret_rect, TileType.FLOOR)
        for dx, dy in DIRS4:
            nx, ny = sx + dx, sy + dy
            if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.OBSIDIAN:
                map_.set_tile((nx, ny), TileType.SECRET_DOOR)
                break
        sr = Room(id=len(map_.rooms), x=secret_rect.x, y=secret_rect.y, w=3, h=3, kind="secret")
        sr.name = "Hidden Magma Chamber"
        map_.add_room(sr)
        special_rooms.append(sr)

    # Pressure plate trap (opens lava gate)
    if special_rng.chance(0.2):
        corridor_tiles = [Point(x, y) for y in range(height) for x in range(width)
                          if map_.tile_at((x, y)) == TileType.FLOOR
                          and not any(r.x <= x < r.x + r.w and r.y <= y < r.y + r.h for r in rooms)]
        if corridor_tiles:
            trap_pos = special_rng.choice(corridor_tiles)
            map_.set_tile(trap_pos, TileType.PRESSURE_PLATE)
            sr = Room(id=len(map_.rooms), x=trap_pos.x-1, y=trap_pos.y-1, w=3, h=3, kind="trap_corridor")
            sr.name = "Lava Gate Trap"
            map_.add_room(sr)
            special_rooms.append(sr)

    # ---------------------------------------------------------------- spawns
    monster_spawns: list[MonsterSpawn] = []
    item_spawns: list[ItemSpawn] = []
    trap_spawns: list[TrapSpawn] = []
    feature_spawns: list[FeatureSpawn] = []

    biome_id = biome["id"]

    # Monster spawns on safe tiles
    for room in rooms:
        if room.kind in ("vault", "shop", "shrine", "secret", "trap_corridor"):
            continue
        safe_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                      for x in range(room.x, room.x + room.w)
                      if is_safe_tile(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
        if not safe_spots:
            continue
        count = min(spawn_rng.randint(1, 3), len(safe_spots))
        spawn_rng.shuffle(safe_spots)
        for i in range(count):
            pos = safe_spots[i]
            monster_spawns.append(MonsterSpawn(
                def_id=pick_monsters_for_floor(spawn_rng, depth, biome_id, 1)[0],
                pos=pos
            ))
            exclude_spawns.add(pos)

    # Fire-immune monsters on lava-adjacent tiles
    lava_adjacent = [Point(x, y) for y in range(height) for x in range(width)
                     if is_safe_tile(map_.tile_at((x, y)))
                     and any(map_.in_bounds((x+dx, y+dy)) and map_.tile_at((x+dx, y+dy)) == TileType.LAVA
                             for dx, dy in DIRS8)
                     and Point(x, y) not in exclude_spawns]
    for _ in range(spawn_rng.randint(1, 3)):
        if lava_adjacent:
            pos = spawn_rng.choice(lava_adjacent)
            lava_adjacent.remove(pos)
            monster_spawns.append(MonsterSpawn(
                def_id=pick_monsters_for_floor(spawn_rng, depth, biome_id, 1)[0],
                pos=pos
            ))
            exclude_spawns.add(pos)

    # Item spawns on safe tiles
    for room in rooms:
        if room.kind in ("shop", "shrine", "secret", "trap_corridor"):
            continue
        safe_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                      for x in range(room.x, room.x + room.w)
                      if is_safe_tile(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
        if not safe_spots:
            continue
        count = min(spawn_rng.randint(0, 2), len(safe_spots))
        spawn_rng.shuffle(safe_spots)
        for i in range(count):
            pos = safe_spots[i]
            item_spawns.append(ItemSpawn(pos=pos,
                base_id=pick_items_for_floor(spawn_rng, depth, biome_id, 1)[0]))
            exclude_spawns.add(pos)

    # Vault key and loot
    for sroom in special_rooms:
        if sroom.kind == "vault":
            other_rooms = [r for r in rooms if r != sroom and r != start_room]
            if other_rooms:
                key_room = special_rng.choice(other_rooms)
                safe_spots = [Point(x, y) for y in range(key_room.y, key_room.y + key_room.h)
                              for x in range(key_room.x, key_room.x + key_room.w)
                              if is_safe_tile(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
                if safe_spots:
                    key_pos = special_rng.choice(safe_spots)
                    item_spawns.append(ItemSpawn(pos=key_pos, base_id="key_iron"))
                    exclude_spawns.add(key_pos)
            # Vault loot
            safe_spots = [Point(x, y) for y in range(sroom.y, sroom.y + sroom.h)
                          for x in range(sroom.x, sroom.x + sroom.w)
                          if is_safe_tile(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
            for _ in range(special_rng.randint(2, 4)):
                if safe_spots:
                    pos = special_rng.choice(safe_spots)
                    safe_spots.remove(pos)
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

    # Traps (spike, gas, fire)
    trap_kinds = ["spike", "gas", "teleport", "alarm", "acid"]
    for _ in range(spawn_rng.randint(2, 5)):
        all_safe = [Point(x, y) for y in range(height) for x in range(width)
                    if is_safe_tile(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
        if all_safe:
            pos = spawn_rng.choice(all_safe)
            trap_spawns.append(TrapSpawn(kind=spawn_rng.choice(trap_kinds), pos=pos))
            exclude_spawns.add(pos)

    # Boss floor
    boss_arena = None
    if depth in (5, 10, 15, 20, 25, 27):
        boss_data = CONTENT.boss_for_floor(depth)
        if boss_data:
            boss_id = boss_data["id"]
            arena_room = farthest_room
            safe_spots = [Point(x, y) for y in range(arena_room.y, arena_room.y + arena_room.h)
                          for x in range(arena_room.x, arena_room.x + arena_room.w)
                          if is_safe_tile(map_.tile_at((x, y)))]
            if safe_spots:
                boss_pos = spawn_rng.choice(safe_spots)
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
        notes={"generator": "lava"},
    )


def is_safe_tile(tile: int) -> bool:
    """Check if tile is safe to stand on (not lava, chasm, void, and is walkable)."""
    from game.world.tile import TileType, is_walkable
    return is_walkable(tile) and tile not in (TileType.LAVA, TileType.CHASM, TileType.VOID, TileType.DEEP_WATER)


def carve_lava_corridor(map_: GameMap, a: Point, b: Point, rng: Rng) -> None:
    """Carve an obsidian-lined corridor."""
    x, y = a.x, a.y
    tx, ty = b.x, b.y

    # Horizontal then vertical
    step_x = 1 if tx > x else -1
    for xx in range(x, tx + step_x, step_x):
        if map_.in_bounds((xx, y)):
            map_.set_tile((xx, y), TileType.FLOOR)
            # Obsidian walls
            for dy in (-1, 1):
                ny = y + dy
                if map_.in_bounds((xx, ny)) and map_.tile_at((xx, ny)) == TileType.WALL:
                    map_.set_tile((xx, ny), TileType.OBSIDIAN)

    step_y = 1 if ty > y else -1
    for yy in range(y, ty + step_y, step_y):
        if map_.in_bounds((tx, yy)):
            map_.set_tile((tx, yy), TileType.FLOOR)
            for dx in (-1, 1):
                nx = tx + dx
                if map_.in_bounds((nx, yy)) and map_.tile_at((nx, yy)) == TileType.WALL:
                    map_.set_tile((nx, yy), TileType.OBSIDIAN)


def carve_lava_river(map_: GameMap, start: Point, end: Point, rng: Rng, width: int = 3) -> list[Point]:
    """Carve a lava river, return centerline. Only carves on WALL tiles to preserve rooms/corridors."""
    path = []
    x, y = start.x, start.y
    tx, ty = end.x, end.y
    steps = 0
    max_steps = abs(tx - x) + abs(ty - y) + 30

    while (x != tx or y != ty) and steps < max_steps:
        if 0 <= x < map_.width and 0 <= y < map_.height:
            path.append(Point(x, y))
            # Carve river width - only on WALL tiles
            for dx in range(-width//2, width//2 + 1):
                for dy in range(-width//2, width//2 + 1):
                    nx, ny = x + dx, y + dy
                    if map_.in_bounds((nx, ny)):
                        if dx*dx + dy*dy <= (width//2)**2:
                            if map_.tile_at((nx, ny)) == TileType.WALL:
                                map_.set_tile((nx, ny), TileType.LAVA)
                        elif map_.tile_at((nx, ny)) == TileType.WALL:
                            map_.set_tile((nx, ny), TileType.OBSIDIAN)

        dx = 0 if x == tx else (1 if tx > x else -1)
        dy = 0 if y == ty else (1 if ty > y else -1)

        if rng.chance(0.3):
            dx = rng.choice([-1, 0, 1])
        if rng.chance(0.3):
            dy = rng.choice([-1, 0, 1])

        nx, ny = x + dx, y + dy
        if 1 <= nx < map_.width - 1 and 1 <= ny < map_.height - 1:
            x, y = nx, ny
        steps += 1

    if 0 <= tx < map_.width and 0 <= ty < map_.height:
        path.append(Point(tx, ty))

    return path