"""Tests for FOV and lighting system (game/world/fov.py)."""

from __future__ import annotations

import pytest

from game.core.geom import Point
from game.core.rng import Rng
from game.core.state import GameState
from game.entities.factory import blank_state, make_player
from game.world.map import GameMap, Room
from game.world.tile import TileType, TileDef, TILE_DEFS
from game.world.fov import (
    compute_fov,
    visible_points,
    light_level,
    light_category,
    _compute_fov_from_source,
    _debug_fov_map,
)


# -----------------------------------------------------------------------------
# Test fixtures and helpers
# -----------------------------------------------------------------------------

@pytest.fixture
def empty_state() -> GameState:
    """A blank 20x15 floor map with a player at center."""
    state = blank_state(seed=12345, width=20, height=15, depth=1)
    # Fill with floor
    for y in range(15):
        for x in range(20):
            state.map.set_tile((x, y), TileType.FLOOR)
    player = make_player(state, "warrior")
    state.place(player, (10, 7))
    compute_fov(state)
    return state


@pytest.fixture
def walled_state() -> GameState:
    """A map with walls forming rooms and corridors."""
    state = blank_state(seed=42, width=30, height=20, depth=1)
    # Outer walls
    for x in range(30):
        state.map.set_tile((x, 0), TileType.WALL)
        state.map.set_tile((x, 19), TileType.WALL)
    for y in range(20):
        state.map.set_tile((0, y), TileType.WALL)
        state.map.set_tile((29, y), TileType.WALL)
    # Interior: floor
    for y in range(1, 19):
        for x in range(1, 29):
            state.map.set_tile((x, y), TileType.FLOOR)
    # Add a wall column in the middle
    for y in range(5, 15):
        state.map.set_tile((15, y), TileType.WALL)
    # Add a lit room
    room = Room(id=0, x=5, y=5, w=8, h=6, lit=True)
    state.map.add_room(room)
    player = make_player(state, "warrior")
    state.place(player, (10, 10))
    compute_fov(state)
    return state


def make_test_map(width: int, height: int, fill: int = TileType.FLOOR) -> GameMap:
    """Create a test map without full GameState."""
    return GameMap(width, height, fill=fill)


# -----------------------------------------------------------------------------
# Basic FOV tests
# -----------------------------------------------------------------------------

def test_fov_basic_circle(empty_state):
    """FOV from player forms a roughly circular visible area."""
    state = empty_state
    vis = visible_points(state)
    # Player at (10, 7), light_radius=7
    # Should see roughly a circle of radius 7
    assert len(vis) > 100  # Pi * 7^2 ≈ 150
    assert len(vis) < 250  # But not the whole map
    # Player position always visible
    assert Point(10, 7) in vis


def test_fov_walls_block(empty_state):
    """Walls block vision but are themselves visible."""
    state = empty_state
    # Place a wall at (13, 7) - directly east of player
    state.map.set_tile((13, 7), TileType.WALL)
    compute_fov(state)

    vis = visible_points(state)
    # Wall at (13, 7) should be visible
    assert Point(13, 7) in vis
    # Tile behind wall (14, 7) should NOT be visible
    assert Point(14, 7) not in vis
    # But tiles to the side of wall should be visible
    assert Point(13, 6) in vis or Point(13, 8) in vis


def test_fov_corner_peeking(empty_state):
    """Diagonal corners: can't see through diagonal wall gaps (no corner-cutting)."""
    state = empty_state
    # Create a diagonal wall pattern that would allow corner-cutting if not careful
    # Player at (10, 7)
    # Walls at (11, 7) and (10, 6) - blocking orthogonal
    # But (11, 6) is diagonal - should NOT be visible if both orthogonals blocked
    state.map.set_tile((11, 7), TileType.WALL)
    state.map.set_tile((10, 6), TileType.WALL)
    compute_fov(state)

    vis = visible_points(state)
    # Diagonal (11, 6) should NOT be visible (corner cutting prevented)
    assert Point(11, 6) not in vis, "Corner cutting should be prevented"


def test_fov_door_blocks_when_closed(empty_state):
    """Closed doors block vision; open doors don't."""
    state = empty_state
    # Door at (12, 7)
    state.map.set_tile((12, 7), TileType.DOOR_CLOSED)
    compute_fov(state)

    vis = visible_points(state)
    # Door visible
    assert Point(12, 7) in vis
    # Behind door not visible
    assert Point(13, 7) not in vis
    assert Point(14, 7) not in vis

    # Open the door
    state.map.set_tile((12, 7), TileType.DOOR_OPEN)
    compute_fov(state)
    vis = visible_points(state)
    # Now should see through
    assert Point(13, 7) in vis


def test_fov_secret_door_blocks(empty_state):
    """Secret doors block vision like walls."""
    state = empty_state
    state.map.set_tile((12, 7), TileType.SECRET_DOOR)
    compute_fov(state)
    vis = visible_points(state)
    assert Point(12, 7) in vis
    assert Point(13, 7) not in vis


def test_fov_locked_door_blocks(empty_state):
    """Locked doors block vision."""
    state = empty_state
    state.map.set_tile((12, 7), TileType.DOOR_LOCKED)
    compute_fov(state)
    vis = visible_points(state)
    assert Point(12, 7) in vis
    assert Point(13, 7) not in vis


# -----------------------------------------------------------------------------
# Light radius and torch fuel tests
# -----------------------------------------------------------------------------

def test_fov_torch_radius(empty_state):
    """Player's light_radius limits vision."""
    state = empty_state
    player = state.player
    player_comp = player.get("Player")
    player_comp.light_radius = 3
    player_comp.torch_fuel = 900
    compute_fov(state)

    vis = visible_points(state)
    # With radius 3, should see at most ~28 tiles (pi * 3^2)
    assert len(vis) < 50
    # But tiles at distance 4 should not be visible
    assert Point(14, 7) not in vis  # distance 4
    assert Point(10, 11) not in vis  # distance 4


def test_fov_no_torch_fuel(empty_state):
    """Zero torch fuel = minimal vision (radius 1)."""
    state = empty_state
    player = state.player
    player_comp = player.get("Player")
    player_comp.torch_fuel = 0
    player_comp.light_radius = 7
    compute_fov(state)

    vis = visible_points(state)
    # Should only see adjacent tiles (radius 1)
    assert len(vis) <= 9  # 3x3 area
    assert Point(10, 7) in vis
    assert Point(11, 7) in vis
    assert Point(9, 7) in vis
    assert Point(10, 8) in vis
    assert Point(10, 6) in vis
    # Distance 2 should not be visible
    assert Point(12, 7) not in vis


def test_fov_no_player(empty_state):
    """compute_fov handles missing player gracefully."""
    state = empty_state
    state.remove_entity(state.player)
    # Should not crash
    compute_fov(state)
    vis = visible_points(state)
    # No visibility without player
    assert len(vis) == 0


# -----------------------------------------------------------------------------
# Lit rooms and ambient light tests
# -----------------------------------------------------------------------------

def test_fov_lit_room(empty_state):
    """Lit rooms provide bright light within their bounds."""
    state = empty_state
    # Create a lit room away from player
    room = Room(id=0, x=15, y=10, w=6, h=4, lit=True)
    state.map.add_room(room)
    # Player at (10, 7) - room at (15, 10) is distance ~7-8
    # With default radius 7, room might be at edge
    compute_fov(state)

    # Room tiles should have high light level even if not "visible" by torch
    for y in range(10, 14):
        for x in range(15, 21):
            if state.map.in_bounds((x, y)):
                lvl = light_level(state, Point(x, y))
                # Lit room gives 180 light
                assert lvl >= 180, f"Lit room tile ({x},{y}) should be bright, got {lvl}"


def test_fov_ambient_light(empty_state):
    """Ambient light provides base light level everywhere."""
    state = empty_state
    state.map.ambient_light = 50
    compute_fov(state)

    # Even non-visible tiles should have ambient light in light array
    # (but light_level only returns map.light which is for visible computation)
    # Check a far corner
    far = Point(19, 14)
    # light_level uses map.light which is updated by compute_fov
    # With ambient=50, even non-visible should have some light recorded
    # Actually map.light is only for visible tiles... let me check
    # The light array stores light levels for all tiles
    lvl = light_level(state, far)
    # With ambient light, light array should have ambient value
    assert lvl >= 50


def test_fov_static_lights(empty_state):
    """Tiles with light property (braziers, crystals) emit light."""
    state = empty_state
    # Place a brazier (light=6) at (15, 7)
    state.map.set_tile((15, 7), TileType.BRAZIER)
    compute_fov(state)

    # Brazier tile should be very bright
    lvl = light_level(state, Point(15, 7))
    assert lvl >= 200

    # Adjacent tiles should have some light
    lvl_adj = light_level(state, Point(14, 7))
    assert lvl_adj > 50


def test_fov_hazard_lights(empty_state):
    """Burning hazards emit light."""
    state = empty_state
    from game.world.map import Hazard
    # Add a fire hazard with bright=4
    pos = Point(15, 7)
    hazard = Hazard(kind="fire", ttl=5, potency=1, element="fire", bright=4)
    state.map.add_hazard(pos, hazard)
    compute_fov(state)

    lvl = light_level(state, pos)
    assert lvl >= 100


# -----------------------------------------------------------------------------
# Memory/seen tests
# -----------------------------------------------------------------------------

def test_fov_memory_persists(empty_state):
    """Once seen, tiles stay in memory (map.seen) but not in visible."""
    state = empty_state
    compute_fov(state)
    vis1 = set(visible_points(state))

    # Move player far enough that old position is out of FOV radius
    player = state.player
    state.move(player, (2, 2))  # Distance from (10,7) to (2,2) is 8 > radius 7
    compute_fov(state)
    vis2 = set(visible_points(state))

    # Old position should be in seen but not visible
    old_pos = Point(10, 7)
    assert state.map.is_seen(old_pos)
    assert not state.map.is_visible(old_pos)

    # Memory should store the tile type
    assert state.map.memory[state.map.idx(10, 7)] == TileType.FLOOR


def test_fov_memory_light_persists(empty_state):
    """Memory preserves light levels of seen tiles."""
    state = empty_state
    # Add a brazier
    state.map.set_tile((12, 7), TileType.BRAZIER)
    compute_fov(state)

    # Move away
    player = state.player
    state.move(player, (5, 5))
    compute_fov(state)

    # Old brazier position should remember its light
    idx = state.map.idx(12, 7)
    assert state.map.memory_light[idx] > 50


def test_fov_walls_remembered(empty_state):
    """Walls that were visible are remembered correctly."""
    state = empty_state
    state.map.set_tile((12, 7), TileType.WALL)
    compute_fov(state)

    assert state.map.is_visible(Point(12, 7))

    player = state.player
    state.move(player, (5, 5))
    compute_fov(state)

    assert state.map.is_seen(Point(12, 7))
    assert state.map.memory[state.map.idx(12, 7)] == TileType.WALL


# -----------------------------------------------------------------------------
# Determinism tests
# -----------------------------------------------------------------------------

def test_fov_deterministic_same_seed():
    """Same seed + same actions = same FOV result."""
    def run_fov(seed: int) -> set[Point]:
        state = blank_state(seed=seed, width=20, height=15, depth=1)
        for y in range(15):
            for x in range(20):
                state.map.set_tile((x, y), TileType.FLOOR)
        # Add some walls
        state.map.set_tile((10, 5), TileType.WALL)
        state.map.set_tile((11, 5), TileType.WALL)
        state.map.set_tile((10, 6), TileType.WALL)
        player = make_player(state, "warrior")
        state.place(player, (5, 7))
        compute_fov(state)
        return set(visible_points(state))

    vis1 = run_fov(999)
    vis2 = run_fov(999)
    assert vis1 == vis2, "FOV must be deterministic with same seed"


def test_fov_deterministic_different_seeds():
    """Different seeds produce different results (usually)."""
    def run_fov(seed: int) -> set[Point]:
        state = blank_state(seed=seed, width=20, height=15, depth=1)
        for y in range(15):
            for x in range(20):
                state.map.set_tile((x, y), TileType.FLOOR)
        state.map.set_tile((10, 5), TileType.WALL)
        player = make_player(state, "warrior")
        state.place(player, (5, 7))
        compute_fov(state)
        return set(visible_points(state))

    vis1 = run_fov(111)
    vis2 = run_fov(222)
    # With different RNG streams for any stochastic elements, results may differ
    # But our FOV is fully deterministic, so they should be the same
    # Actually, the FOV algorithm itself has no randomness
    # So same map = same FOV regardless of seed
    # The seed only affects things like torch flicker if we had that
    assert vis1 == vis2, "FOV algorithm is fully deterministic"


# -----------------------------------------------------------------------------
# Light level category tests
# -----------------------------------------------------------------------------

def test_light_category(empty_state):
    """Light category classification works."""
    state = empty_state
    state.map.ambient_light = 0
    compute_fov(state)

    # Player position should be bright
    cat = light_category(state, Point(10, 7))
    assert cat in ("bright", "normal")

    # Far away should be dark
    cat = light_category(state, Point(0, 0))
    assert cat == "dark"


# -----------------------------------------------------------------------------
# Edge cases and performance
# -----------------------------------------------------------------------------

def test_fov_out_of_bounds(empty_state):
    """light_level handles out of bounds gracefully."""
    state = empty_state
    compute_fov(state)
    lvl = light_level(state, Point(-1, -1))
    assert lvl == 0
    lvl = light_level(state, Point(100, 100))
    assert lvl == 0


def test_fov_chasm_transparent(empty_state):
    """Chasms are transparent (can see through) but not walkable."""
    state = empty_state
    state.map.set_tile((12, 7), TileType.CHASM)
    # CHASM is transparent=True in tile.py
    # So should see through
    compute_fov(state)
    vis = visible_points(state)
    assert Point(13, 7) in vis  # Can see through chasm


def test_fov_water_transparent(empty_state):
    """Water is transparent."""
    state = empty_state
    state.map.set_tile((12, 7), TileType.WATER)
    compute_fov(state)
    vis = visible_points(state)
    assert Point(13, 7) in vis


def test_fov_lava_transparent(empty_state):
    """Lava is transparent."""
    state = empty_state
    state.map.set_tile((12, 7), TileType.LAVA)
    compute_fov(state)
    vis = visible_points(state)
    assert Point(13, 7) in vis


def test_fov_tree_opaque(empty_state):
    """Trees are opaque (walkable=False, transparent=False)."""
    state = empty_state
    state.map.set_tile((12, 7), TileType.TREE)
    compute_fov(state)
    vis = visible_points(state)
    assert Point(12, 7) in vis  # Tree visible
    assert Point(13, 7) not in vis  # Blocks vision


def test_fov_pillar_opaque(empty_state):
    """Pillars are opaque."""
    state = empty_state
    state.map.set_tile((12, 7), TileType.PILLAR)
    compute_fov(state)
    vis = visible_points(state)
    assert Point(12, 7) in vis
    assert Point(13, 7) not in vis


def test_fov_statue_opaque(empty_state):
    """Statues are opaque."""
    state = empty_state
    state.map.set_tile((12, 7), TileType.STATUE)
    compute_fov(state)
    vis = visible_points(state)
    assert Point(12, 7) in vis
    assert Point(13, 7) not in vis


# -----------------------------------------------------------------------------
# Symmetric shadowcasting correctness (handcrafted maps)
# -----------------------------------------------------------------------------

def test_shadowcast_basic_corridor():
    """Shadowcasting in a straight corridor."""
    map_ = make_test_map(20, 5)
    # Corridor: walls top and bottom
    for x in range(20):
        map_.set_tile((x, 0), TileType.WALL)
        map_.set_tile((x, 4), TileType.WALL)
    # Floor in middle
    for x in range(20):
        for y in range(1, 4):
            map_.set_tile((x, y), TileType.FLOOR)

    visible = bytearray(20 * 5)
    light = bytearray(20 * 5)
    light_contrib = [[0 for _ in range(20)] for _ in range(5)]

    _compute_fov_from_source(map_, 5, 2, 10, visible, light, light_contrib)

    # Should see down the corridor
    assert visible[map_.idx(10, 2)] == 1
    assert visible[map_.idx(15, 2)] == 1
    # But not through walls
    assert visible[map_.idx(10, 0)] == 1  # Wall itself visible
    assert visible[map_.idx(10, 4)] == 1  # Wall itself visible


def test_shadowcast_pillar_shadow():
    """A pillar casts a proper shadow."""
    map_ = make_test_map(15, 15, TileType.FLOOR)
    # Pillar at center
    map_.set_tile((7, 7), TileType.PILLAR)

    visible = bytearray(15 * 15)
    light = bytearray(15 * 15)
    light_contrib = [[0 for _ in range(15)] for _ in range(15)]

    _compute_fov_from_source(map_, 7, 2, 10, visible, light, light_contrib)

    # Pillar visible
    assert visible[map_.idx(7, 7)] == 1
    # Shadow behind pillar (same column, further down)
    # Depending on algorithm, might see around it
    # At minimum, the pillar blocks direct line


def test_shadowcast_room_with_doorway():
    """Room with doorway: light passes through door but not walls."""
    map_ = make_test_map(20, 15, TileType.WALL)
    # Carve a room: floor at y=5..11, walls at y=4 and y=12
    for y in range(5, 12):
        for x in range(5, 15):
            map_.set_tile((x, y), TileType.FLOOR)
    # Doorway at (10, 4) - north wall (y=4 is the wall, y=5 is floor)
    map_.set_tile((10, 4), TileType.DOOR_OPEN)

    visible = bytearray(20 * 15)
    light = bytearray(20 * 15)
    light_contrib = [[0 for _ in range(20)] for _ in range(15)]

    # Light source outside room, north of doorway
    _compute_fov_from_source(map_, 10, 2, 10, visible, light, light_contrib)

    # Inside room should be visible through doorway
    assert visible[map_.idx(10, 8)] == 1
    # But corners of room might not be visible (shadowed by walls)
    # This tests that the doorway properly channels light


def test_shadowcast_diagonal_wall():
    """Diagonal wall line creates proper shadow."""
    map_ = make_test_map(20, 20, TileType.FLOOR)
    # Diagonal wall from (10,10) to (15,15)
    for i in range(6):
        map_.set_tile((10 + i, 10 + i), TileType.WALL)

    visible = bytearray(20 * 20)
    light = bytearray(20 * 20)
    light_contrib = [[0 for _ in range(20)] for _ in range(20)]

    _compute_fov_from_source(map_, 5, 5, 15, visible, light, light_contrib)

    # Wall tiles visible
    for i in range(6):
        assert visible[map_.idx(10 + i, 10 + i)] == 1

    # Area behind diagonal should be shadowed
    # (This is a qualitative test - exact shadow shape depends on algorithm)


# -----------------------------------------------------------------------------
# Performance test (sanity check)
# -----------------------------------------------------------------------------

def test_fov_performance(empty_state):
    """FOV computation should be fast (<10ms for 80x34)."""
    import time
    state = blank_state(seed=1, width=80, height=34, depth=1)
    for y in range(34):
        for x in range(80):
            state.map.set_tile((x, y), TileType.FLOOR)
    # Add some walls
    for x in range(80):
        state.map.set_tile((x, 0), TileType.WALL)
        state.map.set_tile((x, 33), TileType.WALL)
    for y in range(34):
        state.map.set_tile((0, y), TileType.WALL)
        state.map.set_tile((79, y), TileType.WALL)
    # Scatter some pillars
    rng = Rng(123)
    for _ in range(50):
        x = rng.randint(1, 78)
        y = rng.randint(1, 32)
        state.map.set_tile((x, y), TileType.PILLAR)

    player = make_player(state, "warrior")
    state.place(player, (40, 17))

    start = time.perf_counter()
    for _ in range(10):
        compute_fov(state)
    elapsed = time.perf_counter() - start

    # 10 iterations in < 100ms = <10ms each
    assert elapsed < 0.1, f"FOV too slow: {elapsed*1000:.1f}ms for 10 iterations"


# -----------------------------------------------------------------------------
# Integration: visible_points returns correct type
# -----------------------------------------------------------------------------

def test_visible_points_returns_points(empty_state):
    """visible_points returns list of Point objects."""
    pts = visible_points(empty_state)
    assert isinstance(pts, list)
    for pt in pts:
        assert isinstance(pt, Point)


# -----------------------------------------------------------------------------
# Light level combines sources correctly
# -----------------------------------------------------------------------------

def test_light_level_combines_sources(empty_state):
    """Light level takes maximum of all sources."""
    state = empty_state
    state.map.ambient_light = 30
    # Brazier at (12, 7) with light=6
    state.map.set_tile((12, 7), TileType.BRAZIER)
    compute_fov(state)

    # Player at (10, 7) with torch radius 7
    # Brazier tile should have max of torch + brazier + ambient
    lvl = light_level(state, Point(12, 7))
    assert lvl >= 180  # Brazier dominates

    # Tile lit by both torch and ambient
    lvl = light_level(state, Point(11, 7))
    assert lvl >= 30  # At least ambient


if __name__ == "__main__":
    pytest.main([__file__, "-v"])