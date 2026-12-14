"""Environment physics: fire, water, lava, gas, electricity, and tile effects.

This module handles all environmental hazards and their interactions:
- Fire spreads to flammable tiles, burns entities, has TTL
- Water/liquid extinguishes fire, applies wet status
- Lava damages and burns
- Deep water: drowning pressure
- Chasm: lethal/blocking
- Gas vents: explode near fire in AoE
- Electricity: conducts through water/metal, interacts with wet/cold

All functions are deterministic, use lazy imports to avoid cycles,
and emit events through state.emit().
"""

from __future__ import annotations

from game.core.geom import Point, DIRS4, DIRS8
from game.core.state import GameState
from game.core.events import GameEvent
from game.world.map import GameMap, Hazard
from game.world.tile import (
    TileType, tdef, is_flammable, is_liquid, is_walkable
)
from game.entities.components import ensure_statuses


# -----------------------------------------------------------------------------
# Constants and configuration
# -----------------------------------------------------------------------------

# Flammable tile types (from tile.py)
FLAMMABLE_TILES = {
    TileType.GRASS,
    TileType.TALL_GRASS,
    TileType.WEB,
    TileType.SHRUB,
    TileType.TREE,
    TileType.MUSHROOM_WALL,
    TileType.FUNGUS,
    TileType.MOSS,
    TileType.DOOR_CLOSED,
}

# Fire spread configuration
MAX_FIRE_SPREAD_PER_TICK = 8  # Cap to prevent runaway fires
FIRE_BASE_TTL = 8
FIRE_SPREAD_CHANCE = 0.35

# Water interaction
WATER_EXTINGUISH_RADIUS = 1

# Electricity conduction
CONDUCTION_MAX_CHAIN = 6
CONDUCTION_BASE_DAMAGE = 6
CONDUCTION_WATER_BONUS = 4
CONDUCTION_METAL_BONUS = 3

# Gas explosion
GAS_EXPLOSION_RADIUS = 2
GAS_EXPLOSION_DAMAGE = 18
GAS_EXPLOSION_FIRE_CHANCE = 0.4

# Lava
LAVA_DAMAGE = 12
LAVA_BURN_CHANCE = 0.6

# Deep water
DEEP_WATER_DROWN_DAMAGE = 8
DEEP_WATER_WET_TURNS = 5

# Chasm
CHASM_INSTANT_DEATH = True


# -----------------------------------------------------------------------------
# Lazy import helpers (avoid circular imports)
# -----------------------------------------------------------------------------

_combat_module = None
_status_module = None

def _get_combat():
    global _combat_module
    if _combat_module is None:
        import game.systems.combat as _combat_module
    return _combat_module

def _get_status():
    global _status_module
    if _status_module is None:
        import game.systems.status as _status_module
    return _status_module


def _apply_damage(state: GameState, target, amount: int, element: str = "physical",
                  source=None, tags=()) -> int:
    """Lazy wrapper for combat.apply_damage."""
    combat = _get_combat()
    return combat.apply_damage(state, target, amount, element, source, tags)


def _add_status(state: GameState, target, kind: str, turns: int = 3,
                potency: int = 1, source=None, meta=None) -> bool:
    """Lazy wrapper for status.add_status."""
    status = _get_status()
    return status.add_status(state, target, kind, turns, potency, source, meta)


def _has_status(entity, kind: str) -> bool:
    """Check if entity has a status."""
    ss = entity.get("StatusSet")
    return ss is not None and ss.has(kind)


def _tick_statuses(state: GameState, entity) -> None:
    """Lazy wrapper for status.tick_statuses."""
    status = _get_status()
    status.tick_statuses(state, entity)


# -----------------------------------------------------------------------------
# Core physics functions
# -----------------------------------------------------------------------------

def tick_environment(state: GameState) -> None:
    """Process one world tick of environmental effects.

    Called by turn.tick_world. Handles:
    - Fire spread and TTL decay
    - Gas vent explosion checks
    - Electricity conduction decay
    - Hazard TTL management
    - Ambient/burst events for visual feedback
    """
    map_ = state.map
    hazards = map_.hazards

    # Track positions to process (avoid mutation during iteration)
    fire_positions: list[tuple[int, int]] = []
    gas_positions: list[tuple[int, int]] = []
    electric_positions: list[tuple[int, int]] = []
    other_hazards: list[tuple[tuple[int, int], Hazard]] = []

    for pos, hazard in hazards.items():
        if hazard.kind == "fire":
            fire_positions.append(pos)
        elif hazard.kind == "gas":
            gas_positions.append(pos)
        elif hazard.kind == "electricity":
            electric_positions.append(pos)
        else:
            other_hazards.append((pos, hazard))

    # Process fire: spread, damage entities, decay TTL
    _process_fire(state, fire_positions)

    # Process gas vents: check for nearby fire -> explode
    _process_gas(state, gas_positions)

    # Process electricity: conduct through water/metal
    _process_electricity(state, electric_positions)

    # Process other hazards (smoke, acid, frost): just decay TTL
    for pos, hazard in other_hazards:
        hazard.ttl -= 1
        if hazard.ttl <= 0:
            map_.remove_hazard(Point(*pos))
        else:
            # Emit ambient for persistent hazards
            if hazard.kind in ("smoke", "acid", "frost"):
                state.emit("ambient", ambient_type=hazard.kind, pos=pos)


def apply_tile_effects(state: GameState, entity) -> None:
    """Apply ongoing/entry effects from the tile an entity stands on.

    Called when an entity enters a tile or at the start of their turn.
    Handles: lava, water, deep water, chasm, spikes, gas, status_on_enter.
    """
    if not entity.alive:
        return

    map_ = state.map
    pos = Point(entity.x, entity.y)

    if not map_.in_bounds(pos):
        return

    tile = map_.tile_at(pos)
    tile_def = tdef(tile)

    # Hazard on this tile
    hazard = map_.hazard_at(pos)

    # --- Lava ---
    if tile == TileType.LAVA or (hazard and hazard.kind == "fire" and tile == TileType.LAVA):
        # Lava damage
        dmg = _apply_damage(state, entity, LAVA_DAMAGE, "fire", source=None)
        if dmg > 0:
            state.emit("damage", pos=pos.to_tuple(), amount=dmg, element="fire", target=entity.eid)
            state.emit("float", pos=pos.to_tuple(), text=str(dmg), color="#ff6b35")
        # Chance to apply burning
        from game.core.rng import Rng
        # Use a deterministic stream for this effect
        rng = state.stream("physics_lava")
        if rng.chance(LAVA_BURN_CHANCE):
            _add_status(state, entity, "burning", turns=4, potency=1, source=None)
            state.emit("status", pos=pos.to_tuple(), status="burning", applied=True)

    # --- Deep water ---
    elif tile == TileType.DEEP_WATER:
        # Drowning pressure damage
        dmg = _apply_damage(state, entity, DEEP_WATER_DROWN_DAMAGE, "drowning", source=None)
        if dmg > 0:
            state.emit("damage", pos=pos.to_tuple(), amount=dmg, element="drowning", target=entity.eid)
            state.emit("float", pos=pos.to_tuple(), text=str(dmg), color="#3f7fbf")
        # Apply wet status
        _add_status(state, entity, "wet", turns=DEEP_WATER_WET_TURNS, potency=1, source=None)
        state.emit("status", pos=pos.to_tuple(), status="wet", applied=True)

    # --- Shallow water ---
    elif tile == TileType.WATER:
        # Apply wet status (shorter duration)
        _add_status(state, entity, "wet", turns=3, potency=1, source=None)
        state.emit("status", pos=pos.to_tuple(), status="wet", applied=True)

    # --- Chasm ---
    elif tile == TileType.CHASM:
        if CHASM_INSTANT_DEATH:
            # Instant death for non-flying entities
            # Check for flight/levitate status
            if not _has_status(entity, "flying") and not _has_status(entity, "levitate"):
                combat = _get_combat()
                combat.kill(state, entity, source=None, cause="fell into a chasm")
                state.emit("death", pos=pos.to_tuple(), name=entity.name, glyph=entity.glyph, color=entity.color)

    # --- Spike floor ---
    elif tile == TileType.SPIKE_FLOOR:
        dmg = _apply_damage(state, entity, tile_def.damage, tile_def.damage_element or "physical", source=None)
        if dmg > 0:
            state.emit("damage", pos=pos.to_tuple(), amount=dmg, element=tile_def.damage_element, target=entity.eid)
            state.emit("float", pos=pos.to_tuple(), text=str(dmg), color="#8a94a6")

    # --- Gas vent ---
    elif tile == TileType.GAS_VENT:
        # Gas vents release gas hazard periodically
        if hazard is None or hazard.kind != "gas":
            # Create gas hazard
            gas_hazard = Hazard(kind="gas", ttl=6, potency=1, element="poison", bright=2)
            map_.add_hazard(pos, gas_hazard)
            state.emit("ambient", ambient_type="gas", pos=pos.to_tuple())

    # --- Tile's status_on_enter ---
    if tile_def.status_on_enter:
        _add_status(state, entity, tile_def.status_on_enter, turns=4, potency=1, source=None)
        state.emit("status", pos=pos.to_tuple(), status=tile_def.status_on_enter, applied=True)

    # --- Hazard effects ---
    if hazard:
        if hazard.kind == "fire":
            dmg = _apply_damage(state, entity, 6 * hazard.potency, "fire", source=None)
            if dmg > 0:
                state.emit("damage", pos=pos.to_tuple(), amount=dmg, element="fire", target=entity.eid)
            if not _has_status(entity, "burning"):
                _add_status(state, entity, "burning", turns=3, potency=hazard.potency, source=None)
                state.emit("status", pos=pos.to_tuple(), status="burning", applied=True)
        elif hazard.kind == "gas":
            dmg = _apply_damage(state, entity, 4 * hazard.potency, "poison", source=None)
            if dmg > 0:
                state.emit("damage", pos=pos.to_tuple(), amount=dmg, element="poison", target=entity.eid)
            _add_status(state, entity, "poisoned", turns=3, potency=hazard.potency, source=None)
            state.emit("status", pos=pos.to_tuple(), status="poisoned", applied=True)
        elif hazard.kind == "electricity":
            dmg = _apply_damage(state, entity, 8 * hazard.potency, "electric", source=None)
            if dmg > 0:
                state.emit("damage", pos=pos.to_tuple(), amount=dmg, element="electric", target=entity.eid)
                state.emit("float", pos=pos.to_tuple(), text=str(dmg), color="#ffe66d")
            _add_status(state, entity, "shocked", turns=2, potency=hazard.potency, source=None)
            state.emit("status", pos=pos.to_tuple(), status="shocked", applied=True)
        elif hazard.kind == "acid":
            dmg = _apply_damage(state, entity, 5 * hazard.potency, "acid", source=None)
            if dmg > 0:
                state.emit("damage", pos=pos.to_tuple(), amount=dmg, element="acid", target=entity.eid)
            _add_status(state, entity, "corroded", turns=4, potency=hazard.potency, source=None)
            state.emit("status", pos=pos.to_tuple(), status="corroded", applied=True)
        elif hazard.kind == "frost":
            dmg = _apply_damage(state, entity, 3 * hazard.potency, "cold", source=None)
            if dmg > 0:
                state.emit("damage", pos=pos.to_tuple(), amount=dmg, element="cold", target=entity.eid)
            _add_status(state, entity, "frozen", turns=2, potency=hazard.potency, source=None)
            state.emit("status", pos=pos.to_tuple(), status="frozen", applied=True)

    # --- Burning entities ignite their tile ---
    if _has_status(entity, "burning"):
        ignite(state, pos, turns=4, potency=1)


def ignite(state: GameState, pos: Point, turns: int = FIRE_BASE_TTL, potency: int = 1) -> None:
    """Create or refresh a fire hazard at the given position.

    Fire spreads to adjacent flammable tiles on subsequent ticks.
    Water and deep water extinguish fire.
    """
    map_ = state.map

    if not map_.in_bounds(pos):
        return

    # Water extinguishes fire immediately
    liquid = map_.is_liquid(pos)
    if liquid == "water":
        extinguish(state, pos)
        return

    # Already burning? Refresh TTL and potentially increase potency
    existing = map_.hazard_at(pos)
    if existing and existing.kind == "fire":
        existing.ttl = max(existing.ttl, turns)
        existing.potency = max(existing.potency, potency)
        existing.bright = max(existing.bright, 4 + potency)
        return

    # Check if tile is flammable or is a valid fire location
    tile = map_.tile_at(pos)
    if tile in FLAMMABLE_TILES or tile in (TileType.FLOOR, TileType.CRYPT_FLOOR, TileType.CAMPFIRE,
                                             TileType.BRAZIER, TileType.BRAZIER_OUT):
        hazard = Hazard(kind="fire", ttl=turns, potency=potency, element="fire", bright=4 + potency)
        map_.add_hazard(pos, hazard)
        state.emit("burst", pos=pos.to_tuple(), radius=1, color="#ff8c42", glyph="▲")
        state.emit("ambient", ambient_type="fire", pos=pos.to_tuple())


def extinguish(state: GameState, pos: Point) -> None:
    """Remove fire hazard at position, emit steam burst if was burning."""
    map_ = state.map

    if not map_.in_bounds(pos):
        return

    existing = map_.hazard_at(pos)
    if existing and existing.kind == "fire":
        map_.remove_hazard(pos)
        state.emit("burst", pos=pos.to_tuple(), radius=1, color="#8fd8e8", glyph="≈")
        state.emit("ambient", ambient_type="steam", pos=pos.to_tuple())

    # Also extinguish adjacent fire if this is water
    tile = map_.tile_at(pos)
    if tile in (TileType.WATER, TileType.DEEP_WATER):
        for dx, dy in DIRS8:
            adj = Point(pos.x + dx, pos.y + dy)
            if map_.in_bounds(adj):
                adj_hazard = map_.hazard_at(adj)
                if adj_hazard and adj_hazard.kind == "fire":
                    map_.remove_hazard(adj)
                    state.emit("burst", pos=adj.to_tuple(), radius=1, color="#8fd8e8", glyph="≈")


def conduct(state: GameState, pos: Point, power: int = 1) -> None:
    """Create or refresh an electricity hazard that conducts through water/metal.

    Electricity chains to adjacent water tiles and metal entities/tiles.
    Wet entities take bonus damage. Cold/frozen entities take bonus damage.
    """
    map_ = state.map

    if not map_.in_bounds(pos):
        return

    # Water conducts electricity well
    liquid = map_.is_liquid(pos)
    if liquid != "water" and liquid != "lava":
        # Only conduct through water (not lava) for chain lightning
        # But we can still place electricity on any tile for direct strikes
        pass

    existing = map_.hazard_at(pos)
    if existing and existing.kind == "electricity":
        existing.ttl = max(existing.ttl, 3)
        existing.potency = max(existing.potency, power)
        existing.bright = max(existing.bright, 3 + power)
        return

    hazard = Hazard(kind="electricity", ttl=3, potency=power, element="electric", bright=3 + power)
    map_.add_hazard(pos, hazard)
    state.emit("burst", pos=pos.to_tuple(), radius=1, color="#ffe66d", glyph="◆")
    state.emit("ambient", ambient_type="electricity", pos=pos.to_tuple())

    # Immediate conduction to adjacent water
    _conduct_chain(state, pos, power, set())


# -----------------------------------------------------------------------------
# Internal processing functions
# -----------------------------------------------------------------------------

def _process_fire(state: GameState, fire_positions: list[tuple[int, int]]) -> None:
    """Process all fire hazards: spread, damage, decay."""
    map_ = state.map
    spread_count = 0

    for x, y in fire_positions:
        pos = Point(x, y)
        hazard = map_.hazard_at(pos)
        if not hazard or hazard.kind != "fire":
            continue

        # Decay TTL
        hazard.ttl -= 1
        if hazard.ttl <= 0:
            map_.remove_hazard(pos)
            continue

        # Damage entities on this tile
        entities = state.entities_at_point(pos)
        for entity in entities:
            if entity.alive:
                dmg = _apply_damage(state, entity, 6 * hazard.potency, "fire", source=None)
                if dmg > 0:
                    state.emit("damage", pos=pos.to_tuple(), amount=dmg, element="fire", target=entity.eid)
                if not _has_status(entity, "burning"):
                    _add_status(state, entity, "burning", turns=3, potency=hazard.potency, source=None)
                    state.emit("status", pos=pos.to_tuple(), status="burning", applied=True)

        # Spread to adjacent flammable tiles (capped per tick)
        if spread_count < MAX_FIRE_SPREAD_PER_TICK:
            rng = state.stream("fire_spread")
            for dx, dy in DIRS8:
                if spread_count >= MAX_FIRE_SPREAD_PER_TICK:
                    break
                adj = Point(x + dx, y + dy)
                if not map_.in_bounds(adj):
                    continue
                # Don't spread through walls
                if not map_.is_transparent(adj):
                    continue
                # Check if flammable
                adj_tile = map_.tile_at(adj)
                if adj_tile in FLAMMABLE_TILES:
                    # Water extinguishes
                    if map_.is_liquid(adj) == "water":
                        continue
                    # Chance to spread
                    if rng.chance(FIRE_SPREAD_CHANCE):
                        ignite(state, adj, turns=hazard.ttl, potency=hazard.potency)
                        spread_count += 1

        # Flammable floor tiles burn away (become ash/floor)
        tile = map_.tile_at(pos)
        if tile in FLAMMABLE_TILES and hazard.ttl <= 2:
            # Burn down to floor/ash
            if tile == TileType.TREE or tile == TileType.MUSHROOM_WALL:
                map_.set_tile(pos, TileType.ASH)
            elif tile == TileType.WEB:
                map_.set_tile(pos, TileType.FLOOR)
            elif tile == TileType.DOOR_CLOSED:
                map_.set_tile(pos, TileType.FLOOR)
            else:
                map_.set_tile(pos, TileType.ASH)
            state.emit("ambient", ambient_type="burnout", pos=pos.to_tuple())


def _process_gas(state: GameState, gas_positions: list[tuple[int, int]]) -> None:
    """Process gas vents: check for nearby fire -> explode."""
    map_ = state.map

    for x, y in gas_positions:
        pos = Point(x, y)
        hazard = map_.hazard_at(pos)
        if not hazard or hazard.kind != "gas":
            continue

        hazard.ttl -= 1
        if hazard.ttl <= 0:
            map_.remove_hazard(pos)
            continue

        # Check for nearby fire (including fire hazards and lava)
        explode = False
        for dx, dy in DIRS8:
            adj = Point(x + dx, y + dy)
            if not map_.in_bounds(adj):
                continue
            # Fire hazard
            adj_hazard = map_.hazard_at(adj)
            if adj_hazard and adj_hazard.kind == "fire":
                explode = True
                break
            # Lava tile
            if map_.tile_at(adj) == TileType.LAVA:
                explode = True
                break
            # Burning entity
            for entity in state.entities_at_point(adj):
                if entity.alive and _has_status(entity, "burning"):
                    explode = True
                    break
            if explode:
                break

        if explode:
            _gas_explode(state, pos, hazard.potency)
            map_.remove_hazard(pos)


def _gas_explode(state: GameState, pos: Point, potency: int) -> None:
    """Trigger a gas explosion at position."""
    map_ = state.map
    radius = GAS_EXPLOSION_RADIUS

    state.emit("burst", pos=pos.to_tuple(), radius=radius, color="#8fb86f", glyph="○")
    state.emit("shake", strength=0.3)

    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            if dx * dx + dy * dy > radius * radius:
                continue
            target = Point(pos.x + dx, pos.y + dy)
            if not map_.in_bounds(target):
                continue

            # Damage entities
            for entity in state.entities_at_point(target):
                if entity.alive:
                    dmg = _apply_damage(state, entity, GAS_EXPLOSION_DAMAGE * potency, "explosion", source=None)
                    if dmg > 0:
                        state.emit("damage", pos=target.to_tuple(), amount=dmg, element="explosion", target=entity.eid)
                        state.emit("float", pos=target.to_tuple(), text=str(dmg), color="#8fb86f")

            # Chance to ignite flammable tiles
            rng = state.stream("gas_explosion")
            if rng.chance(GAS_EXPLOSION_FIRE_CHANCE):
                tile = map_.tile_at(target)
                if tile in FLAMMABLE_TILES:
                    ignite(state, target, turns=6, potency=potency)


def _process_electricity(state: GameState, electric_positions: list[tuple[int, int]]) -> None:
    """Process electricity hazards: conduct through water, damage entities."""
    map_ = state.map

    for x, y in electric_positions:
        pos = Point(x, y)
        hazard = map_.hazard_at(pos)
        if not hazard or hazard.kind != "electricity":
            continue

        hazard.ttl -= 1
        if hazard.ttl <= 0:
            map_.remove_hazard(pos)
            continue

        # Damage entities on this tile
        for entity in state.entities_at_point(pos):
            if entity.alive:
                dmg = _apply_damage(state, entity, 8 * hazard.potency, "electric", source=None)
                if dmg > 0:
                    state.emit("damage", pos=pos.to_tuple(), amount=dmg, element="electric", target=entity.eid)
                    state.emit("float", pos=pos.to_tuple(), text=str(dmg), color="#ffe66d")
                if not _has_status(entity, "shocked"):
                    _add_status(state, entity, "shocked", turns=2, potency=hazard.potency, source=None)
                    state.emit("status", pos=pos.to_tuple(), status="shocked", applied=True)

        # Conduct to adjacent water tiles (chain lightning)
        _conduct_chain(state, pos, hazard.potency, set())


def _conduct_chain(state: GameState, start: Point, power: int, visited: set[tuple[int, int]]) -> None:
    """Recursively conduct electricity through water and metal.

    Chain: water -> adjacent water/metal -> entities in water/metal
    Max chain length limited by CONDUCTION_MAX_CHAIN.
    """
    map_ = state.map

    if power <= 0:
        return
    if len(visited) >= CONDUCTION_MAX_CHAIN:
        return

    pos_key = (start.x, start.y)
    if pos_key in visited:
        return
    visited.add(pos_key)

    # Check adjacent tiles for conduction
    for dx, dy in DIRS4:  # Orthogonal conduction for chain lightning
        target = Point(start.x + dx, start.y + dy)
        if not map_.in_bounds(target):
            continue

        target_key = (target.x, target.y)
        if target_key in visited:
            continue

        liquid = map_.is_liquid(target)
        tile = map_.tile_at(target)

        # Conduct through water
        if liquid == "water":
            # Place/refresh electricity hazard
            conduct(state, target, power - 1)
            # Damage entities in water
            for entity in state.entities_at_point(target):
                if entity.alive:
                    bonus = CONDUCTION_WATER_BONUS if _has_status(entity, "wet") else 0
                    cold_bonus = CONDUCTION_METAL_BONUS if _has_status(entity, "frozen") else 0
                    dmg = _apply_damage(state, entity, CONDUCTION_BASE_DAMAGE + bonus + cold_bonus, "electric", source=None)
                    if dmg > 0:
                        state.emit("damage", pos=target.to_tuple(), amount=dmg, element="electric", target=entity.eid)
                        state.emit("float", pos=target.to_tuple(), text=str(dmg), color="#ffe66d")
                    if not _has_status(entity, "shocked"):
                        _add_status(state, entity, "shocked", turns=2, potency=1, source=None)
                        state.emit("status", pos=target.to_tuple(), status="shocked", applied=True)
            # Continue chain
            _conduct_chain(state, target, power - 1, visited)

        # Conduct through metal-like tiles (crystal, mirror, etc.)
        elif tile in (TileType.CRYSTAL, TileType.MIRROR, TileType.RUNE):
            conduct(state, target, power - 1)
            for entity in state.entities_at_point(target):
                if entity.alive:
                    dmg = _apply_damage(state, entity, CONDUCTION_BASE_DAMAGE + CONDUCTION_METAL_BONUS, "electric", source=None)
                    if dmg > 0:
                        state.emit("damage", pos=target.to_tuple(), amount=dmg, element="electric", target=entity.eid)
            _conduct_chain(state, target, power - 1, visited)


# -----------------------------------------------------------------------------
# Additional utility functions
# -----------------------------------------------------------------------------

def is_tile_hazardous(state: GameState, pos: Point) -> bool:
    """Check if a tile has any hazardous effect (for AI/pathfinding)."""
    map_ = state.map
    if not map_.in_bounds(pos):
        return True  # Out of bounds = hazardous

    tile = map_.tile_at(pos)
    hazard = map_.hazard_at(pos)

    if tile in (TileType.LAVA, TileType.CHASM, TileType.DEEP_WATER, TileType.SPIKE_FLOOR, TileType.GAS_VENT):
        return True
    if hazard and hazard.kind in ("fire", "gas", "electricity", "acid", "frost"):
        return True
    return False


def get_tile_damage(state: GameState, pos: Point) -> tuple[int, str]:
    """Get the base damage and element for standing on a tile (for AI evaluation)."""
    map_ = state.map
    if not map_.in_bounds(pos):
        return (999, "void")

    tile = map_.tile_at(pos)
    tile_def = tdef(tile)
    hazard = map_.hazard_at(pos)

    base_dmg = tile_def.damage
    base_elem = tile_def.damage_element or "physical"

    if hazard:
        if hazard.kind == "fire":
            return (max(base_dmg, 6 * hazard.potency), "fire")
        elif hazard.kind == "gas":
            return (max(base_dmg, 4 * hazard.potency), "poison")
        elif hazard.kind == "electricity":
            return (max(base_dmg, 8 * hazard.potency), "electric")
        elif hazard.kind == "acid":
            return (max(base_dmg, 5 * hazard.potency), "acid")
        elif hazard.kind == "frost":
            return (max(base_dmg, 3 * hazard.potency), "cold")

    return (base_dmg, base_elem)


__all__ = [
    "tick_environment",
    "apply_tile_effects",
    "ignite",
    "extinguish",
    "conduct",
    "is_tile_hazardous",
    "get_tile_damage",
    # Constants
    "FLAMMABLE_TILES",
    "MAX_FIRE_SPREAD_PER_TICK",
    "FIRE_BASE_TTL",
    "GAS_EXPLOSION_RADIUS",
    "GAS_EXPLOSION_DAMAGE",
    "LAVA_DAMAGE",
    "DEEP_WATER_DROWN_DAMAGE",
    "CONDUCTION_MAX_CHAIN",
]