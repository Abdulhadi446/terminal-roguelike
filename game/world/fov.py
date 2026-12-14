"""Deterministic raycasting FOV with lighting.

This module implements a simple, correct raycasting FOV algorithm:
- For each tile within Chebyshev radius, cast a ray from source using Bresenham
- If the ray is unobstructed, the tile is visible
- Walls are visible but block further vision
- Corner cutting prevented: diagonals require both orthogonals clear
- Wall visibility: walls adjacent to visible floor are visible
- Simple, correct, deterministic, and fast enough for radius <= 12

Light sources: player torch, ambient light, lit rooms, static lights, hazard lights.
"""

from __future__ import annotations

from game.core.geom import Point, chebyshev, spiral, bresenham
from game.core.state import GameState
from game.world.map import GameMap, Hazard
from game.world.tile import tdef, TileType, is_transparent, TileDef


# -----------------------------------------------------------------------------
# Raycasting FOV implementation
# -----------------------------------------------------------------------------

# Direction vectors for 8-way movement
DIRS8 = (
    (1, 0), (1, -1), (0, -1), (-1, -1),
    (-1, 0), (-1, 1), (0, 1), (1, 1),
)

# Orthogonal directions for corner cutting check
DIRS4 = ((1, 0), (0, -1), (-1, 0), (0, 1))


def _compute_fov_from_source(
    map_: GameMap,
    cx: int,
    cy: int,
    radius: int,
    visible: bytearray,
    light: bytearray,
    light_contrib: list[list[int]],
) -> None:
    """Compute FOV from a single light source using raycasting with Bresenham.

    Algorithm:
    1. For each tile within Chebyshev radius (spiral order), cast a ray
    2. Ray uses Bresenham line; stops at first opaque tile
    3. All tiles on ray up to and including first opaque are visible
    4. Corner cutting prevented: diagonal requires both orthogonals clear
    5. Post-process: walls adjacent to visible floor are visible
    """
    width, height = map_.width, map_.height
    
    # Mark source tile
    if map_.in_bounds((cx, cy)):
        visible[map_.idx(cx, cy)] = 1
        if light_contrib[cy][cx] < 255:
            light_contrib[cy][cx] = 255

    # Track which tiles we've already processed to avoid duplicate raycasts
    # (not strictly necessary but avoids some duplicate work)
    
    # Process tiles in spiral order (near to far)
    for pt in spiral(Point(cx, cy), radius):
        px, py = pt.x, pt.y
        if not map_.in_bounds((px, py)):
            continue
        
        if px == cx and py == cy:
            continue
        
        # Corner cutting prevention: for diagonal tiles, check orthogonals
        dx = px - cx
        dy = py - cy
        is_diagonal = (dx != 0 and dy != 0)
        if is_diagonal:
            # Check if both orthogonals are walls (corner cutting prevention)
            ortho1_x, ortho1_y = cx + (1 if dx > 0 else -1), cy
            ortho2_x, ortho2_y = cx, cy + (1 if dy > 0 else -1)
            ortho1_wall = (map_.in_bounds((ortho1_x, ortho1_y)) and 
                          not is_transparent(map_.tiles[map_.idx(ortho1_x, ortho1_y)]))
            ortho2_wall = (map_.in_bounds((ortho2_x, ortho2_y)) and 
                          not is_transparent(map_.tiles[map_.idx(ortho2_x, ortho2_y)]))
            if ortho1_wall and ortho2_wall:
                # Both orthogonals blocked - corner is not visible
                continue
        
        # Cast ray using Bresenham
        line = bresenham((cx, cy), (px, py))
        blocked = False
        
        for i, cell in enumerate(line):
            cell_x, cell_y = cell.x, cell.y
            if not map_.in_bounds((cell_x, cell_y)):
                break
            
            idx = map_.idx(cell_x, cell_y)
            opaque = not is_transparent(map_.tiles[idx])
            
            # Light contribution
            dist = max(abs(cell_x - cx), abs(cell_y - cy))
            if dist <= radius and radius > 0:
                base_light = max(0, 255 - int(255 * (dist / radius) ** 1.5))
                if base_light > light_contrib[cell_y][cell_x]:
                    light_contrib[cell_y][cell_x] = base_light
            
            if opaque:
                # Wall blocks but is visible
                visible[map_.idx(cell_x, cell_y)] = 1
                blocked = True
                break
            else:
                # Floor/transparent: visible
                visible[map_.idx(cell_x, cell_y)] = 1

    # Post-process: mark walls adjacent to visible floor as visible
    # This ensures wall tiles are visible even if no ray passes through them exactly
    # We iterate over all visible floor tiles and mark adjacent walls
    newly_visible_walls = []
    for y in range(map_.height):
        base = y * map_.width
        for x in range(map_.width):
            if visible[base + x] and is_transparent(map_.tiles[base + x]):
                # This is a visible floor tile - check neighbors
                for dx, dy in ((1,0), (-1,0), (0,1), (0,-1)):
                    nx, ny = x + dx, y + dy
                    if map_.in_bounds((nx, ny)):
                        nidx = map_.idx(nx, ny)
                        if not is_transparent(map_.tiles[nidx]) and not visible[nidx]:
                            newly_visible_walls.append(nidx)
    
    for idx in newly_visible_walls:
        visible[idx] = 1


# -----------------------------------------------------------------------------
# Public API
# -----------------------------------------------------------------------------

def compute_fov(state: GameState) -> None:
    """Compute field of view and lighting for the current game state.

    Updates map.visible, map.seen, map.memory, map.memory_light, map.light.
    Called once per world tick after entities move.

    Light sources (in order of precedence for visibility):
    1. Player torch (radius from Player.light_radius, fuel-dependent)
    2. Ambient light (map.ambient_light from biome)
    3. Lit rooms (room.lit = True)
    4. Static tile lights (tiles with TileDef.light > 0)
    5. Hazard lights (hazards with bright > 0)

    For light levels: all sources contribute additively with distance falloff.
    """
    map_ = state.map
    width, height = map_.width, map_.height
    player = state.player_or_none

    # Clear visibility for this tick
    map_.clear_visibility()

    # Prepare light contribution grid (2D for easier indexing)
    light_contrib = [[0 for _ in range(width)] for _ in range(height)]
    visible = map_.visible
    light = map_.light

    # Determine player torch radius
    torch_radius = 0
    if player is not None:
        player_comp = player.get("Player")
        if player_comp is not None and player_comp.torch_fuel > 0:
            torch_radius = player_comp.light_radius

    # Effective vision radius = max of torch radius and a minimal ambient radius
    vision_radius = max(torch_radius, 1)

    # --- Compute visibility from player position ---
    if player is not None:
        px, py = player.x, player.y
        if map_.in_bounds((px, py)):
            _compute_fov_from_source(map_, px, py, vision_radius, visible, light, light_contrib)

    # --- Apply ambient light (does not grant visibility, only light levels) ---
    ambient = map_.ambient_light
    if ambient > 0:
        for y in range(height):
            row = light_contrib[y]
            for x in range(width):
                if row[x] < ambient:
                    row[x] = ambient

    # --- Lit rooms: full brightness within room bounds ---
    for room in map_.rooms:
        if room.lit:
            room_light = 180
            for y in range(room.y, min(room.y + room.h, height)):
                row = light_contrib[y]
                for x in range(room.x, min(room.x + room.w, width)):
                    if row[x] < room_light:
                        row[x] = room_light

    # --- Static tile lights (braziers, crystals, campfires, etc.) ---
    for pt, radius, color in map_.static_lights():
        if radius > 0 and map_.in_bounds(pt):
            _compute_fov_from_source(map_, pt.x, pt.y, radius, visible, light, light_contrib)

    # --- Hazard lights (burning tiles, gas vents, etc.) ---
    for (x, y), hazard in map_.hazards.items():
        if hazard.bright > 0:
            _compute_fov_from_source(map_, x, y, hazard.bright, visible, light, light_contrib)

    # --- Finalize light array from contributions ---
    for y in range(height):
        row = light_contrib[y]
        for x in range(width):
            light[map_.idx(x, y)] = min(255, row[x])

    # --- Update seen/memory ---
    map_.remember_visible()


def _compute_fov_from_source(
    map_: GameMap,
    cx: int,
    cy: int,
    radius: int,
    visible: bytearray,
    light: bytearray,
    light_contrib: list[list[int]],
) -> None:
    """Compute FOV from a single light source using raycasting with Bresenham."""
    width, height = map_.width, map_.height
    
    # Mark source tile
    if map_.in_bounds((cx, cy)):
        visible[map_.idx(cx, cy)] = 1
        if light_contrib[cy][cx] < 255:
            light_contrib[cy][cx] = 255

    # Process tiles in spiral order (near to far)
    for pt in spiral(Point(cx, cy), radius):
        px, py = pt.x, pt.y
        if not map_.in_bounds((px, py)):
            continue
        
        if px == cx and py == cy:
            continue
        
        # Corner cutting prevention: for diagonal tiles, check orthogonals
        dx = px - cx
        dy = py - cy
        is_diagonal = (dx != 0 and dy != 0)
        if is_diagonal:
            # Check if both orthogonals are walls (corner cutting prevention)
            ortho1_x, ortho1_y = cx + (1 if dx > 0 else -1), cy
            ortho2_x, ortho2_y = cx, cy + (1 if dy > 0 else -1)
            ortho1_wall = (map_.in_bounds((ortho1_x, ortho1_y)) and 
                          not is_transparent(map_.tiles[map_.idx(ortho1_x, ortho1_y)]))
            ortho2_wall = (map_.in_bounds((ortho2_x, ortho2_y)) and 
                          not is_transparent(map_.tiles[map_.idx(ortho2_x, ortho2_y)]))
            if ortho1_wall and ortho2_wall:
                # Both orthogonals blocked - corner is not visible
                continue
        
        # Cast ray using Bresenham
        line = bresenham((cx, cy), (px, py))
        blocked = False
        
        for i, cell in enumerate(line):
            cell_x, cell_y = cell.x, cell.y
            if not map_.in_bounds((cell_x, cell_y)):
                break
            
            idx = map_.idx(cell_x, cell_y)
            opaque = not is_transparent(map_.tiles[idx])
            
            # Light contribution
            dist = max(abs(cell_x - cx), abs(cell_y - cy))
            if dist <= radius and radius > 0:
                base_light = max(0, 255 - int(255 * (dist / radius) ** 1.5))
                if base_light > light_contrib[cell_y][cell_x]:
                    light_contrib[cell_y][cell_x] = base_light
            
            if opaque:
                # Wall blocks but is visible
                visible[map_.idx(cell_x, cell_y)] = 1
                blocked = True
                break
            else:
                # Floor/transparent: visible
                visible[map_.idx(cell_x, cell_y)] = 1

    # Post-process: mark walls adjacent to visible floor as visible
    newly_visible_walls = []
    for y in range(map_.height):
        base = y * map_.width
        for x in range(map_.width):
            if visible[base + x] and is_transparent(map_.tiles[base + x]):
                # This is a visible floor tile - check neighbors
                for dx, dy in ((1,0), (-1,0), (0,1), (0,-1)):
                    nx, ny = x + dx, y + dy
                    if map_.in_bounds((nx, ny)):
                        nidx = map_.idx(nx, ny)
                        if not is_transparent(map_.tiles[nidx]) and not visible[nidx]:
                            newly_visible_walls.append(nidx)
    
    for idx in newly_visible_walls:
        visible[idx] = 1


# -----------------------------------------------------------------------------
# Public API
# -----------------------------------------------------------------------------

def compute_fov(state: GameState) -> None:
    """Compute field of view and lighting for the current game state.

    Updates map.visible, map.seen, map.memory, map.memory_light, map.light.
    Called once per world tick after entities move.

    Light sources (in order of precedence for visibility):
    1. Player torch (radius from Player.light_radius, fuel-dependent)
    2. Ambient light (map.ambient_light from biome)
    3. Lit rooms (room.lit = True)
    4. Static tile lights (tiles with TileDef.light > 0)
    5. Hazard lights (hazards with bright > 0)

    For light levels: all sources contribute additively with distance falloff.
    """
    map_ = state.map
    width, height = map_.width, map_.height
    player = state.player_or_none

    # Clear visibility for this tick
    map_.clear_visibility()

    # Prepare light contribution grid (2D for easier indexing)
    light_contrib = [[0 for _ in range(width)] for _ in range(height)]
    visible = map_.visible
    light = map_.light

    # Determine player torch radius
    torch_radius = 0
    if player is not None:
        player_comp = player.get("Player")
        if player_comp is not None and player_comp.torch_fuel > 0:
            torch_radius = player_comp.light_radius

    # Effective vision radius = max of torch radius and a minimal ambient radius
    vision_radius = max(torch_radius, 1)

    # --- Compute visibility from player position ---
    if player is not None:
        px, py = player.x, player.y
        if map_.in_bounds((px, py)):
            _compute_fov_from_source(map_, px, py, vision_radius, visible, light, light_contrib)

    # --- Apply ambient light (does not grant visibility, only light levels) ---
    ambient = map_.ambient_light
    if ambient > 0:
        for y in range(height):
            row = light_contrib[y]
            for x in range(width):
                if row[x] < ambient:
                    row[x] = ambient

    # --- Lit rooms: full brightness within room bounds ---
    for room in map_.rooms:
        if room.lit:
            room_light = 180
            for y in range(room.y, min(room.y + room.h, height)):
                row = light_contrib[y]
                for x in range(room.x, min(room.x + room.w, width)):
                    if row[x] < room_light:
                        row[x] = room_light

    # --- Static tile lights (braziers, crystals, campfires, etc.) ---
    for pt, radius, color in map_.static_lights():
        if radius > 0 and map_.in_bounds(pt):
            _compute_fov_from_source(map_, pt.x, pt.y, radius, visible, light, light_contrib)

    # --- Hazard lights (burning tiles, gas vents, etc.) ---
    for (x, y), hazard in map_.hazards.items():
        if hazard.bright > 0:
            _compute_fov_from_source(map_, x, y, hazard.bright, visible, light, light_contrib)

    # --- Finalize light array from contributions ---
    for y in range(height):
        row = light_contrib[y]
        for x in range(width):
            light[map_.idx(x, y)] = min(255, row[x])

    # --- Update seen/memory ---
    map_.remember_visible()


def visible_points(state: GameState) -> list[Point]:
    """Return a list of all currently visible points."""
    map_ = state.map
    points: list[Point] = []
    for y in range(map_.height):
        base = y * map_.width
        for x in range(map_.width):
            if map_.visible[base + x]:
                points.append(Point(x, y))
    return points


def light_level(state: GameState, pos: Point) -> int:
    """Return the light level (0-255) at the given position."""
    map_ = state.map
    if not map_.in_bounds(pos):
        return 0
    return map_.light_at(pos)


# -----------------------------------------------------------------------------
# Convenience: check if a tile is lit enough to see details
# -----------------------------------------------------------------------------

LIGHT_THRESHOLD_DIM = 32
LIGHT_THRESHOLD_NORMAL = 96
LIGHT_THRESHOLD_BRIGHT = 160

def light_category(state: GameState, pos: Point) -> str:
    """Return a qualitative light category: 'dark', 'dim', 'normal', 'bright'."""
    lvl = light_level(state, pos)
    if lvl >= LIGHT_THRESHOLD_BRIGHT:
        return "bright"
    elif lvl >= LIGHT_THRESHOLD_NORMAL:
        return "normal"
    elif lvl >= LIGHT_THRESHOLD_DIM:
        return "dim"
    return "dark"


# -----------------------------------------------------------------------------
# Internal helpers for testing
# -----------------------------------------------------------------------------

def _debug_fov_map(map_: GameMap, cx: int, cy: int, radius: int) -> str:
    """Generate a debug string showing FOV from (cx, cy)."""
    width, height = map_.width, map_.height
    visible = bytearray(width * height)
    light = bytearray(width * height)
    light_contrib = [[0 for _ in range(width)] for _ in range(height)]
    _compute_fov_from_source(map_, cx, cy, radius, visible, light, light_contrib)
    
    lines = []
    for y in range(height):
        line = []
        for x in range(width):
            idx = y * width + x
            if x == cx and y == cy:
                line.append("@")
            elif visible[idx]:
                line.append(".")
            else:
                line.append("#")
        lines.append("".join(line))
    return "\n".join(lines)


__all__ = [
    "compute_fov",
    "visible_points",
    "light_level",
    "light_category",
    "LIGHT_THRESHOLD_DIM",
    "LIGHT_THRESHOLD_NORMAL",
    "LIGHT_THRESHOLD_BRIGHT",
]