"""Comprehensive tests for world generation.

Tests all 8 biome generators across multiple depths and seeds,
verifying connectivity, stairs, boss floors, spawn validity,
determinism, and special room requirements.
"""
from __future__ import annotations

import pytest

from game.core.geom import Point, flood_fill
from game.core.rng import Rng
from game.core.data import CONTENT
from game.world.tile import TileType, is_walkable
from game.world.worldgen import (
    generate_map, Generation, MonsterSpawn, ItemSpawn, TrapSpawn, FeatureSpawn,
    get_generator,
)
from game.world.map import GameMap


# --------------------------------------------------------------------------- fixtures
@pytest.fixture(params=[12345, 67890, 11111, 22222, 99999])
def rng(request) -> Rng:
    return Rng(request.param)


@pytest.fixture(params=[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26, 27])
def depth(request) -> int:
    return request.param


# --------------------------------------------------------------------------- biome list
# Use biome IDs from CONTENT.biomes (not generator names)
BIOME_IDS = ["crypt", "caves", "flooded", "forest", "ice", "lava", "haunted", "void"]
BOSS_FLOORS = {5, 10, 15, 20, 25, 27}


# --------------------------------------------------------------------------- helper functions
def get_biome_for_depth(depth: int) -> dict:
    """Get biome data for a given depth from schedule."""
    schedule = CONTENT.schedule
    if not schedule:
        return CONTENT.biomes.get("crypt", {})
    bid = schedule[(depth - 1) % len(schedule)]
    return CONTENT.biomes.get(bid, {})


def check_connectivity(gen: Generation) -> tuple[bool, set[Point]]:
    """Verify all walkable tiles are reachable from player_start."""
    map_ = gen.map
    start = gen.player_start

    def passable(p: Point) -> bool:
        return map_.in_bounds(p) and is_walkable(map_.tile_at(p))

    reachable = flood_fill(start, passable, max_cells=map_.width * map_.height)
    walkable = set(map_.walkable_points())
    unreachable = walkable - reachable
    return len(unreachable) == 0, unreachable


def check_stairs_reachable(gen: Generation) -> tuple[bool, list[str]]:
    """Verify stairs are reachable from player_start."""
    map_ = gen.map
    errors = []

    def passable(p: Point) -> bool:
        return map_.in_bounds(p) and is_walkable(map_.tile_at(p))

    reachable = flood_fill(gen.player_start, passable, max_cells=map_.width * map_.height)

    if gen.up_pos and gen.up_pos not in reachable:
        errors.append(f"Up stairs at {gen.up_pos} not reachable")
    if gen.down_pos and gen.down_pos not in reachable:
        errors.append(f"Down stairs at {gen.down_pos} not reachable")

    return len(errors) == 0, errors


def check_spawn_validity(gen: Generation) -> tuple[bool, list[str]]:
    """Verify all spawns are on valid, non-overlapping, walkable tiles."""
    map_ = gen.map
    errors = []
    occupied = set()

    def check_spawn(pos: Point, name: str) -> None:
        if not map_.in_bounds(pos):
            errors.append(f"{name} at {pos} out of bounds")
            return
        if not is_walkable(map_.tile_at(pos)):
            errors.append(f"{name} at {pos} on non-walkable tile {map_.tile_at(pos)}")
        if pos in occupied:
            errors.append(f"{name} at {pos} overlaps with another spawn")
        occupied.add(pos)

    for s in gen.monster_spawns:
        check_spawn(s.pos, f"Monster {s.def_id}")
    for s in gen.item_spawns:
        check_spawn(s.pos, f"Item {s.base_id or 'random'}")
    for s in gen.trap_spawns:
        check_spawn(s.pos, f"Trap {s.kind}")
    for s in gen.feature_spawns:
        check_spawn(s.pos, f"Feature {s.kind}")

    # Check no spawn on stairs
    if gen.up_pos and gen.up_pos in occupied:
        errors.append(f"Spawn overlaps up stairs at {gen.up_pos}")
    if gen.down_pos and gen.down_pos in occupied:
        errors.append(f"Spawn overlaps down stairs at {gen.down_pos}")
    if gen.player_start in occupied:
        errors.append(f"Spawn overlaps player start at {gen.player_start}")

    return len(errors) == 0, errors


def check_boss_floor(gen: Generation, depth: int) -> tuple[bool, list[str]]:
    """Verify boss floor has correct boss spawn."""
    errors = []
    if depth in BOSS_FLOORS:
        boss_spawns = [s for s in gen.monster_spawns if s.boss]
        if not boss_spawns:
            errors.append(f"Floor {depth} is boss floor but no boss spawn found")
        else:
            boss_data = CONTENT.boss_for_floor(depth)
            if boss_data:
                expected_id = boss_data["id"]
                for s in boss_spawns:
                    if s.def_id != expected_id:
                        errors.append(f"Floor {depth} boss is {s.def_id}, expected {expected_id}")
            if not gen.boss_arena:
                errors.append(f"Floor {depth} missing boss_arena metadata")
    else:
        boss_spawns = [s for s in gen.monster_spawns if s.boss]
        if boss_spawns:
            errors.append(f"Floor {depth} is not a boss floor but has boss spawns")
    return len(errors) == 0, errors


def check_floor_27(gen: Generation) -> tuple[bool, list[str]]:
    """Verify floor 27 has no down stairs."""
    errors = []
    if gen.map.depth == 27:
        if gen.down_pos is not None:
            errors.append("Floor 27 should have down_pos=None")
        if gen.map.down_pos is not None:
            errors.append("Floor 27 map.down_pos should be None")
    return len(errors) == 0, errors


def check_floor_1(gen: Generation) -> tuple[bool, list[str]]:
    """Verify floor 1 has no up stairs (or appropriate)."""
    errors = []
    if gen.map.depth == 1:
        if gen.up_pos is not None:
            errors.append("Floor 1 should have up_pos=None")
        if gen.map.up_pos is not None:
            errors.append("Floor 1 map.up_pos should be None")
    return len(errors) == 0, errors


def check_special_rooms(gen: Generation) -> tuple[bool, list[str]]:
    """Verify special rooms exist and locked vault has reachable key."""
    errors = []
    has_vault = False
    has_key = False
    key_pos = None

    for sroom in gen.special_rooms:
        if sroom.kind == "vault":
            has_vault = True
        # Check for key item spawn
    for item in gen.item_spawns:
        if item.base_id in ("key_iron", "key_bone"):
            has_key = True
            key_pos = item.pos

    # Note: Not all floors guaranteed to have vault, so just check if vault exists
    if has_vault and not has_key:
        errors.append("Locked vault present but no key spawned")

    if has_key and key_pos:
        # Verify key is reachable
        def passable(p: Point) -> bool:
            return gen.map.in_bounds(p) and is_walkable(gen.map.tile_at(p))
        reachable = flood_fill(gen.player_start, passable, max_cells=gen.map.width * gen.map.height)
        if key_pos not in reachable:
            errors.append(f"Key at {key_pos} not reachable from player start")

    return len(errors) == 0, errors


def check_no_duplicate_spawns(gen: Generation) -> tuple[bool, list[str]]:
    """Check no duplicate monster/item specs at same position."""
    errors = []
    seen_monsters = set()
    seen_items = set()

    for s in gen.monster_spawns:
        key = (s.def_id, s.pos)
        if key in seen_monsters:
            errors.append(f"Duplicate monster spawn: {s.def_id} at {s.pos}")
        seen_monsters.add(key)

    for s in gen.item_spawns:
        key = (s.base_id, s.pos)
        if key in seen_items:
            errors.append(f"Duplicate item spawn: {s.base_id} at {s.pos}")
        seen_items.add(key)

    return len(errors) == 0, errors


def check_determinism(rng_seed: int, biome: dict, depth: int, width: int, height: int) -> tuple[bool, list[str]]:
    """Verify same seed produces identical generation."""
    errors = []

    rng1 = Rng(rng_seed)
    gen1 = generate_map(rng1, biome, depth, width, height)

    rng2 = Rng(rng_seed)
    gen2 = generate_map(rng2, biome, depth, width, height)

    # Compare maps
    if gen1.map.tiles != gen2.map.tiles:
        errors.append("Map tiles differ between runs")

    # Compare spawns
    def spawn_key(s):
        return (type(s).__name__, s.pos.x, s.pos.y, getattr(s, 'def_id', getattr(s, 'base_id', getattr(s, 'kind', ''))))

    spawns1 = sorted([spawn_key(s) for s in gen1.monster_spawns + gen1.item_spawns + gen1.trap_spawns + gen1.feature_spawns])
    spawns2 = sorted([spawn_key(s) for s in gen2.monster_spawns + gen2.item_spawns + gen2.trap_spawns + gen2.feature_spawns])

    if spawns1 != spawns2:
        errors.append("Spawns differ between runs")

    if gen1.player_start != gen2.player_start:
        errors.append("Player start differs")
    if gen1.up_pos != gen2.up_pos:
        errors.append("Up pos differs")
    if gen1.down_pos != gen2.down_pos:
        errors.append("Down pos differs")

    return len(errors) == 0, errors


# --------------------------------------------------------------------------- tests
class TestGeneratorRegistration:
    """Test that all biome generators are registered."""

    @pytest.mark.parametrize("gen_id", ["rooms", "caves", "flooded", "lava", "ice", "crypt", "forest", "void", "arena"])
    def test_all_generators_registered(self, gen_id):
        generator = get_generator(gen_id)
        assert generator is not None, f"Generator '{gen_id}' not registered"

    def test_generate_map_dispatches(self, rng):
        biome = get_biome_for_depth(1)
        gen = generate_map(rng, biome, 1, 80, 34)
        assert isinstance(gen, Generation)
        assert gen.map is not None


class TestConnectivity:
    """Test that all walkable areas are connected."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890, 11111])
    def test_connectivity(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)
        connected, unreachable = check_connectivity(gen)
        assert connected, f"{biome_id} depth {depth} seed {seed}: {len(unreachable)} unreachable tiles"

    @pytest.mark.parametrize("depth", range(1, 28))
    @pytest.mark.parametrize("seed", [12345, 67890])
    def test_schedule_connectivity(self, depth, seed):
        biome = get_biome_for_depth(depth)
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)
        connected, unreachable = check_connectivity(gen)
        assert connected, f"Schedule depth {depth} seed {seed}: {len(unreachable)} unreachable tiles"


class TestStairs:
    """Test stair placement and reachability."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 2, 5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890])
    def test_stairs_exist(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        assert gen.player_start is not None, "Player start missing"
        assert gen.map.player_start == gen.player_start

        if depth == 1:
            assert gen.up_pos is None, f"Floor 1 should not have up stairs, got {gen.up_pos}"
            assert gen.map.up_pos is None
        else:
            assert gen.up_pos is not None, f"Floor {depth} should have up stairs"
            assert gen.map.up_pos == gen.up_pos

        if depth == 27:
            assert gen.down_pos is None, f"Floor 27 should not have down stairs, got {gen.down_pos}"
            assert gen.map.down_pos is None
        else:
            assert gen.down_pos is not None, f"Floor {depth} should have down stairs"
            assert gen.map.down_pos == gen.down_pos

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 2, 5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890, 11111])
    def test_stairs_reachable(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)
        ok, errors = check_stairs_reachable(gen)
        assert ok, f"{biome_id} depth {depth} seed {seed}: {errors}"

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890])
    def test_stairs_far_apart(self, biome_id, depth, seed):
        """Down stairs should be far from player start."""
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        if gen.down_pos:
            dist = gen.player_start.manhattan(gen.down_pos)
            # Should be at least 1/3 of map diagonal
            min_dist = (80 + 34) // 3
            assert dist >= min_dist, f"Stairs too close: {dist} < {min_dist}"


class TestBossFloors:
    """Test boss floor generation."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890])
    def test_boss_spawn(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)
        ok, errors = check_boss_floor(gen, depth)
        assert ok, f"{biome_id} depth {depth} seed {seed}: {errors}"

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 2, 3, 4, 6, 7, 8, 9, 11, 12, 13, 14, 16, 17, 18, 19, 21, 22, 23, 24, 26])
    @pytest.mark.parametrize("seed", [12345])
    def test_no_boss_on_non_boss_floor(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)
        ok, errors = check_boss_floor(gen, depth)
        assert ok, f"{biome_id} depth {depth} seed {seed}: {errors}"


class TestFloor27:
    """Test floor 27 special handling."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("seed", [12345, 67890, 11111])
    def test_floor_27_no_down(self, biome_id, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, 27, 80, 34)
        ok, errors = check_floor_27(gen)
        assert ok, f"{biome_id} seed {seed}: {errors}"

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("seed", [12345, 67890])
    def test_floor_27_boss(self, biome_id, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, 27, 80, 34)
        ok, errors = check_boss_floor(gen, 27)
        assert ok, f"{biome_id} seed {seed}: {errors}"


class TestFloor1:
    """Test floor 1 special handling."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("seed", [12345, 67890, 11111])
    def test_floor_1_no_up(self, biome_id, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, 1, 80, 34)
        ok, errors = check_floor_1(gen)
        assert ok, f"{biome_id} seed {seed}: {errors}"


class TestSpawnValidity:
    """Test that all spawns are on valid tiles."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890, 11111, 22222])
    def test_spawn_validity(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)
        ok, errors = check_spawn_validity(gen)
        assert ok, f"{biome_id} depth {depth} seed {seed}: {errors}"


class TestNoDuplicateSpawns:
    """Test no duplicate spawn specifications."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890])
    def test_no_duplicates(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)
        ok, errors = check_no_duplicate_spawns(gen)
        assert ok, f"{biome_id} depth {depth} seed {seed}: {errors}"


class TestDeterminism:
    """Test deterministic generation for same seed."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890, 11111, 22222, 99999])
    def test_deterministic(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        ok, errors = check_determinism(seed, biome, depth, 80, 34)
        assert ok, f"{biome_id} depth {depth} seed {seed}: {errors}"


class TestSpecialRooms:
    """Test special room generation and locked vault key reachability."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890, 11111])
    def test_special_rooms(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)
        ok, errors = check_special_rooms(gen)
        assert ok, f"{biome_id} depth {depth} seed {seed}: {errors}"


class TestMapProperties:
    """Test map metadata is set correctly."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345])
    def test_map_metadata(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        assert gen.map.depth == depth
        assert gen.map.biome_id == biome.get("id", biome_id)
        assert gen.map.ambient_light == biome.get("ambient", 38)
        assert gen.map.theme == biome.get("palette", {})
        assert gen.map.player_start == gen.player_start
        assert gen.map.up_pos == gen.up_pos
        assert gen.map.down_pos == gen.down_pos
        assert isinstance(gen.map.rooms, list)
        assert len(gen.map.rooms) > 0


class TestVariableDimensions:
    """Test generation works with different map sizes."""

    @pytest.mark.parametrize("width,height", [
        (40, 20),   # Small
        (80, 34),   # Standard
        (120, 50),  # Large
        (60, 60),   # Square
    ])
    @pytest.mark.parametrize("biome_id", ["crypt", "caves", "flooded"])
    @pytest.mark.parametrize("depth", [1, 10, 27])
    def test_various_sizes(self, width, height, biome_id, depth):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(12345)
        gen = generate_map(rng, biome, depth, width, height)

        assert gen.map.width == width
        assert gen.map.height == height
        connected, _ = check_connectivity(gen)
        assert connected
        ok, errors = check_spawn_validity(gen)
        assert ok, errors


class TestScheduleFloors:
    """Test generation across all 27 schedule floors."""

    @pytest.mark.parametrize("depth", range(1, 28))
    @pytest.mark.parametrize("seed", [12345, 67890])
    def test_all_schedule_floors(self, depth, seed):
        biome = get_biome_for_depth(depth)
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        assert gen.map.depth == depth
        connected, unreachable = check_connectivity(gen)
        assert connected, f"Depth {depth} seed {seed}: {len(unreachable)} unreachable"
        ok, errors = check_stairs_reachable(gen)
        assert ok, f"Depth {depth} seed {seed}: {errors}"
        ok, errors = check_spawn_validity(gen)
        assert ok, f"Depth {depth} seed {seed}: {errors}"
        ok, errors = check_boss_floor(gen, depth)
        assert ok, f"Depth {depth} seed {seed}: {errors}"
        if depth == 27:
            ok, errors = check_floor_27(gen)
            assert ok, f"Depth 27 seed {seed}: {errors}"
        if depth == 1:
            ok, errors = check_floor_1(gen)
            assert ok, f"Depth 1 seed {seed}: {errors}"


class TestAllBiomesAllDepths:
    """Test each biome generator at multiple depths."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 3, 5, 8, 10, 13, 15, 18, 20, 23, 25, 27])
    @pytest.mark.parametrize("seed", [12345, 67890])
    def test_biome_at_depth(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        connected, _ = check_connectivity(gen)
        assert connected, f"{biome_id} depth {depth} seed {seed} not connected"
        ok, errors = check_spawn_validity(gen)
        assert ok, f"{biome_id} depth {depth} seed {seed}: {errors}"
        ok, errors = check_boss_floor(gen, depth)
        assert ok, f"{biome_id} depth {depth} seed {seed}: {errors}"


class TestSpawnTypes:
    """Test that spawn types are valid."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345])
    def test_monster_spawns_use_content(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        for spawn in gen.monster_spawns:
            assert spawn.def_id in CONTENT.monsters, f"Unknown monster {spawn.def_id}"
            monster = CONTENT.monsters[spawn.def_id]
            # Check biome compatibility
            biomes = monster.get("biomes")
            if biomes and biome["id"] not in biomes:
                # Allow some flexibility for boss monsters
                if not spawn.boss:
                    pytest.fail(f"Monster {spawn.def_id} not valid for biome {biome['id']}")

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [5, 10, 15, 20, 25, 27])
    @pytest.mark.parametrize("seed", [12345])
    def test_item_spawns_use_content(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        for spawn in gen.item_spawns:
            if spawn.base_id:
                assert spawn.base_id in CONTENT.items, f"Unknown item {spawn.base_id}"
                item = CONTENT.items[spawn.base_id]
                # Check depth compatibility
                lo, hi = (item.get("depth") or [1, 27])[:2]
                assert lo <= depth <= hi, f"Item {spawn.base_id} depth {lo}-{hi} not valid for floor {depth}"


class TestValidTileTypes:
    """Test that only valid tile types are used."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 10, 27])
    @pytest.mark.parametrize("seed", [12345])
    def test_valid_tiles(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        for tile in gen.map.tiles:
            assert tile in TileType._value2member_map_, f"Invalid tile type: {tile}"


class TestValidTrapKinds:
    """Test that trap kinds are valid."""

    VALID_TRAPS = {"spike", "gas", "pit", "teleport", "alarm", "acid", "arrow"}

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 10, 27])
    @pytest.mark.parametrize("seed", [12345])
    def test_valid_traps(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        for trap in gen.trap_spawns:
            assert trap.kind in self.VALID_TRAPS, f"Invalid trap kind: {trap.kind}"


class TestValidFeatureKinds:
    """Test that feature kinds are valid."""

    VALID_FEATURES = {
        "shop", "shrine", "alchemy", "chest", "lever", "portal",
        "vault", "puzzle", "fountain", "campfire", "brazier", "altar", "mirror", "throne",
    }

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    @pytest.mark.parametrize("depth", [1, 10, 27])
    @pytest.mark.parametrize("seed", [12345])
    def test_valid_features(self, biome_id, depth, seed):
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")
        rng = Rng(seed)
        gen = generate_map(rng, biome, depth, 80, 34)

        for feat in gen.feature_spawns:
            assert feat.kind in self.VALID_FEATURES, f"Invalid feature kind: {feat.kind}"


class TestGenerationPerformance:
    """Test generation is reasonably fast."""

    @pytest.mark.parametrize("biome_id", BIOME_IDS)
    def test_generation_speed(self, biome_id):
        import time
        biome = CONTENT.biomes.get(biome_id, {})
        if not biome:
            pytest.skip(f"Biome {biome_id} not in CONTENT")

        times = []
        for seed in range(100):
            rng = Rng(seed)
            start = time.perf_counter()
            generate_map(rng, biome, 10, 80, 34)
            elapsed = time.perf_counter() - start
            times.append(elapsed)

        avg_time = sum(times) / len(times)
        max_time = max(times)
        assert avg_time < 0.08, f"{biome_id} avg generation time {avg_time:.3f}s > 80ms"
        assert max_time < 0.2, f"{biome_id} max generation time {max_time:.3f}s too slow"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])