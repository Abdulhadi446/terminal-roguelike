"""Forest generator (dense vegetation, trees, tall grass, clearings).

Overgrown biome with fire hazard potential, trees as walls, and natural clearings.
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


@register_generator("forest")
def generate_forest(rng: Rng, biome: dict, depth: int, width: int = 80, height: int = 34) -> Generation:
    """Generate overgrown forest with trees, grass, and clearings."""
    map_ = GameMap(width, height, fill=TileType.TREE)  # Start with dense forest
    params = biome.get("params", {})
    tree_density = params.get("trees", 0.18)
    num_clearings = params.get("clearings", 7)

    # RNG streams
    clearing_rng = rng.derive("clearings")
    veg_rng = rng.derive("vegetation")
    spawn_rng = rng.derive("spawns")
    special_rng = rng.derive("special")
    stair_rng = rng.derive("stairs")

    # ---------------------------------------------------------------- clearings (rooms)
    rooms: list[Room] = []
    min_w, min_h = 5, 4
    max_w, max_h = 14, 10

    for i in range(num_clearings):
        attempts = 0
        while attempts < 100:
            attempts += 1
            w = clearing_rng.randint(min_w, max_w)
            h = clearing_rng.randint(min_h, max_h)
            x = clearing_rng.randint(1, width - w - 1)
            y = clearing_rng.randint(1, height - h - 1)
            rect = Rect(x, y, w, h)

            overlaps = False
            for r in rooms:
                if rect.intersects(r.rect, pad=3):
                    overlaps = True
                    break
            if overlaps:
                continue

            # Carve clearing with grass floor
            carve_rect(map_, rect, TileType.GRASS)
            room = Room(id=len(rooms), x=x, y=y, w=w, h=h, kind="clearing")
            rooms.append(room)
            map_.add_room(room)
            break

    if not rooms:
        carve_rect(map_, Rect(2, 2, width - 4, height - 4), TileType.GRASS)
        rooms.append(Room(id=0, x=2, y=2, w=width-4, h=height-4, kind="clearing"))
        map_.add_room(rooms[0])

    # ---------------------------------------------------------------- paths between clearings (game trails)
    centers = [r.center for r in rooms]
    for i in range(1, len(rooms)):
        a = centers[i - 1]
        b = centers[i]
        carve_forest_path(map_, a, b, clearing_rng)

    # Additional cross-paths
    for _ in range(clearing_rng.randint(1, 3)):
        if len(rooms) >= 2:
            a, b = clearing_rng.sample(centers, 2)
            carve_forest_path(map_, a, b, clearing_rng)

    # ---------------------------------------------------------------- vegetation in clearings
    for room in rooms:
        # Tall grass patches
        grass_count = veg_rng.randint(1, max(1, (room.w * room.h) // 6))
        for _ in range(grass_count):
            gx = veg_rng.randint(room.x, room.x + room.w - 1)
            gy = veg_rng.randint(room.y, room.y + room.h - 1)
            if map_.tile_at((gx, gy)) == TileType.GRASS and veg_rng.chance(0.6):
                map_.set_tile((gx, gy), TileType.TALL_GRASS)

        # Shrubs
        shrub_count = veg_rng.randint(0, max(1, (room.w * room.h) // 12))
        for _ in range(shrub_count):
            sx = veg_rng.randint(room.x, room.x + room.w - 1)
            sy = veg_rng.randint(room.y, room.y + room.h - 1)
            if map_.tile_at((sx, sy)) == TileType.GRASS and veg_rng.chance(0.5):
                map_.set_tile((sx, sy), TileType.SHRUB)

        # Trees inside clearings (scattered)
        tree_count = veg_rng.randint(0, max(1, (room.w * room.h) // 20))
        for _ in range(tree_count):
            tx = veg_rng.randint(room.x, room.x + room.w - 1)
            ty = veg_rng.randint(room.y, room.y + room.h - 1)
            if map_.tile_at((tx, ty)) == TileType.GRASS and veg_rng.chance(0.3):
                map_.set_tile((tx, ty), TileType.TREE)

    # ---------------------------------------------------------------- forest density (trees in walls)
    # The map started as TREE, clearings carved GRASS. Now add variation to remaining trees.
    for y in range(height):
        for x in range(width):
            if map_.tile_at((x, y)) == TileType.TREE:
                if veg_rng.chance(0.05):
                    map_.set_tile((x, y), TileType.MUSHROOM_WALL)
                elif veg_rng.chance(0.02):
                    map_.set_tile((x, y), TileType.FUNGUS)

    # ---------------------------------------------------------------- stairs & player start
    start_room = rooms[0]
    walkable_spots = [Point(x, y) for y in range(start_room.y, start_room.y + start_room.h)
                      for x in range(start_room.x, start_room.x + start_room.w)
                      if is_walkable_forest(map_.tile_at((x, y)))]
    if not walkable_spots:
        p = start_room.center
        map_.set_tile(p, TileType.GRASS)
        walkable_spots = [p]
    player_start = stair_rng.choice(walkable_spots)

    farthest_room = max(rooms, key=lambda r: player_start.manhattan(r.center))
    walkable_spots = [Point(x, y) for y in range(farthest_room.y, farthest_room.y + farthest_room.h)
                      for x in range(farthest_room.x, farthest_room.x + farthest_room.w)
                      if is_walkable_forest(map_.tile_at((x, y)))]
    if not walkable_spots:
        p = farthest_room.center
        map_.set_tile(p, TileType.GRASS)
        walkable_spots = [p]
    down_pos = stair_rng.choice(walkable_spots)

    up_pos = None
    if depth > 1:
        other_rooms = [r for r in rooms if r != start_room]
        if other_rooms:
            up_room = min(other_rooms, key=lambda r: player_start.manhattan(r.center))
            walkable_spots = [Point(x, y) for y in range(up_room.y, up_room.y + up_room.h)
                              for x in range(up_room.x, up_room.x + up_room.w)
                              if is_walkable_forest(map_.tile_at((x, y)))]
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

    # Ancient grove vault (locked, dense trees around)
    if len(rooms) >= 3 and special_rng.chance(0.5):
        vault_room = special_rng.choice([r for r in rooms if r != start_room and r != farthest_room])
        # Surround with trees
        for y in range(vault_room.y - 1, vault_room.y + vault_room.h + 1):
            for x in (vault_room.x - 1, vault_room.x + vault_room.w):
                if map_.in_bounds((x, y)) and map_.tile_at((x, y)) == TileType.GRASS:
                    map_.set_tile((x, y), TileType.TREE)
        for x in range(vault_room.x - 1, vault_room.x + vault_room.w + 1):
            for y in (vault_room.y - 1, vault_room.y + vault_room.h):
                if map_.in_bounds((x, y)) and map_.tile_at((x, y)) == TileType.GRASS:
                    map_.set_tile((x, y), TileType.TREE)
        # Entrance with locked door (secret door in tree)
        for dx, dy in DIRS4:
            nx, ny = vault_room.center.x + dx, vault_room.center.y + dy
            if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.TREE:
                map_.set_tile((nx, ny), TileType.SECRET_DOOR)
                break
        vr = Room(id=len(map_.rooms), x=vault_room.x, y=vault_room.y, w=vault_room.w, h=vault_room.h, kind="vault")
        vr.name = "Ancient Grove Vault"
        map_.add_room(vr)
        special_rooms.append(vr)

    # Wandering merchant (shop)
    if len(rooms) >= 2 and special_rng.chance(0.4):
        shop_room = special_rng.choice([r for r in rooms if r != start_room])
        shop_pos = random_pos_in_room(map_, shop_room, special_rng, margin=1)
        if shop_pos and is_walkable_forest(map_.tile_at(shop_pos)):
            map_.set_tile(shop_pos, TileType.SHOP_RUG)
            sr = Room(id=len(map_.rooms), x=shop_pos.x-1, y=shop_pos.y-1, w=3, h=3, kind="shop")
            sr.name = "Wandering Merchant"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Nature shrine
    if special_rng.chance(0.35):
        shrine_room = special_rng.choice(rooms)
        shrine_pos = random_pos_in_room(map_, shrine_room, special_rng, margin=1)
        if shrine_pos and is_walkable_forest(map_.tile_at(shrine_pos)):
            map_.set_tile(shrine_pos, TileType.ALTAR)
            sr = Room(id=len(map_.rooms), x=shrine_pos.x-1, y=shrine_pos.y-1, w=3, h=3, kind="shrine")
            sr.name = "Nature Shrine"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Hidden glade (secret room behind trees)
    if len(rooms) >= 2 and special_rng.chance(0.25):
        secret_room = special_rng.choice([r for r in rooms if r != start_room])
        sx = special_rng.randint(secret_room.x + 1, secret_room.x + secret_room.w - 2)
        sy = special_rng.randint(secret_room.y + 1, secret_room.y + secret_room.h - 2)
        secret_rect = Rect(sx - 1, sy - 1, 3, 3)
        carve_rect(map_, secret_rect, TileType.GRASS)
        # Entrance through tree
        for dx, dy in DIRS4:
            nx, ny = sx + dx, sy + dy
            if map_.in_bounds((nx, ny)) and map_.tile_at((nx, ny)) == TileType.TREE:
                map_.set_tile((nx, ny), TileType.SECRET_DOOR)
                break
        sr = Room(id=len(map_.rooms), x=secret_rect.x, y=secret_rect.y, w=3, h=3, kind="secret")
        sr.name = "Hidden Glade"
        map_.add_room(sr)
        special_rooms.append(sr)

    # Campfire (safe spot, potential puzzle)
    if special_rng.chance(0.3):
        camp_room = special_rng.choice(rooms)
        camp_pos = random_pos_in_room(map_, camp_room, special_rng, margin=1)
        if camp_pos and is_walkable_forest(map_.tile_at(camp_pos)):
            map_.set_tile(camp_pos, TileType.CAMPFIRE)
            sr = Room(id=len(map_.rooms), x=camp_pos.x-1, y=camp_pos.y-1, w=3, h=3, kind="campfire")
            sr.name = "Old Campfire"
            map_.add_room(sr)
            special_rooms.append(sr)

    # Trapped path (snare/pressure plate)
    if special_rng.chance(0.2):
        path_tiles = [Point(x, y) for y in range(height) for x in range(width)
                      if is_walkable_forest(map_.tile_at((x, y)))
                      and not any(r.x <= x < r.x + r.w and r.y <= y < r.y + r.h for r in rooms)]
        if path_tiles:
            trap_pos = special_rng.choice(path_tiles)
            map_.set_tile(trap_pos, TileType.PRESSURE_PLATE)
            sr = Room(id=len(map_.rooms), x=trap_pos.x-1, y=trap_pos.y-1, w=3, h=3, kind="trap_path")
            sr.name = "Snare Trap"
            map_.add_room(sr)
            special_rooms.append(sr)

    # ---------------------------------------------------------------- spawns
    monster_spawns: list[MonsterSpawn] = []
    item_spawns: list[ItemSpawn] = []
    trap_spawns: list[TrapSpawn] = []
    feature_spawns: list[FeatureSpawn] = []

    biome_id = biome["id"]

    # Monster spawns in clearings
    for room in rooms:
        if room.kind in ("vault", "shop", "shrine", "secret", "campfire", "trap_path"):
            continue
        walkable_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                          for x in range(room.x, room.x + room.w)
                          if is_walkable_forest(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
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

    # Forest monsters in dense trees (rare, on tree-adjacent grass)
    tree_adjacent = [Point(x, y) for y in range(height) for x in range(width)
                     if is_walkable_forest(map_.tile_at((x, y)))
                     and any(map_.in_bounds((x+dx, y+dy)) and map_.tile_at((x+dx, y+dy)) == TileType.TREE
                             for dx, dy in DIRS8)
                     and Point(x, y) not in exclude_spawns]
    for _ in range(spawn_rng.randint(1, 3)):
        if tree_adjacent:
            pos = spawn_rng.choice(tree_adjacent)
            tree_adjacent.remove(pos)
            monster_spawns.append(MonsterSpawn(
                def_id=pick_monsters_for_floor(spawn_rng, depth, biome_id, 1)[0],
                pos=pos
            ))
            exclude_spawns.add(pos)

    # Item spawns
    for room in rooms:
        if room.kind in ("shop", "shrine", "secret", "campfire", "trap_path"):
            continue
        walkable_spots = [Point(x, y) for y in range(room.y, room.y + room.h)
                          for x in range(room.x, room.x + room.w)
                          if is_walkable_forest(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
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
                                  if is_walkable_forest(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
                if walkable_spots:
                    key_pos = special_rng.choice(walkable_spots)
                    item_spawns.append(ItemSpawn(pos=key_pos, base_id="key_iron"))
                    exclude_spawns.add(key_pos)
            walkable_spots = [Point(x, y) for y in range(sroom.y, sroom.y + sroom.h)
                              for x in range(sroom.x, sroom.x + sroom.w)
                              if is_walkable_forest(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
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

    # Campfire feature
    for sroom in special_rooms:
        if sroom.kind == "campfire":
            feature_spawns.append(FeatureSpawn(kind="campfire", pos=sroom.center,
                                               meta={"rest": True}))
            exclude_spawns.add(sroom.center)

    # Traps (pit, spike, snare)
    trap_kinds = ["pit", "spike", "teleport", "alarm", "gas"]
    for _ in range(spawn_rng.randint(2, 5)):
        all_walkable = [Point(x, y) for y in range(height) for x in range(width)
                        if is_walkable_forest(map_.tile_at((x, y))) and Point(x, y) not in exclude_spawns]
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
                              if is_walkable_forest(map_.tile_at((x, y)))]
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
        notes={"generator": "forest"},
    )


def is_walkable_forest(tile: int) -> bool:
    from game.world.tile import TileType, is_walkable
    return is_walkable(tile) and tile not in (TileType.CHASM, TileType.VOID, TileType.LAVA, TileType.DEEP_WATER, TileType.TREE)


def carve_forest_path(map_: GameMap, a: Point, b: Point, rng: Rng) -> None:
    """Carve a winding dirt/grass path through trees."""
    x, y = a.x, a.y
    tx, ty = b.x, b.y
    steps = 0
    max_steps = abs(tx - x) + abs(ty - y) + 20

    while (x != tx or y != ty) and steps < max_steps:
        if map_.in_bounds((x, y)):
            # Path is grass, occasionally dirt
            map_.set_tile((x, y), rng.choice([TileType.GRASS, TileType.GRASS, TileType.FLOOR]))

        # Meandering toward target
        dx = 0 if x == tx else (1 if tx > x else -1)
        dy = 0 if y == ty else (1 if ty > y else -1)

        if rng.chance(0.4):
            dx = rng.choice([-1, 0, 1])
        if rng.chance(0.4):
            dy = rng.choice([-1, 0, 1])

        nx, ny = x + dx, y + dy
        if 1 <= nx < map_.width - 1 and 1 <= ny < map_.height - 1:
            x, y = nx, ny
        steps += 1

    if map_.in_bounds((tx, ty)):
        map_.set_tile((tx, ty), TileType.GRASS)