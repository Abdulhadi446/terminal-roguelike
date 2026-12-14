"""Dungeon flow: run creation, floor transitions, boss gating, victory.

Lazy imports worldgen/factory to avoid circular dependencies.
"""
from __future__ import annotations

import secrets
from datetime import date
from typing import Any

from game.core.data import CONTENT
from game.core.events import GameEvent
from game.core.rng import Rng, daily_seed
from game.core.state import GameState
from game.entities import factory
from game.entities.components import Actor, Player
from game.world.map import GameMap
from game.world.tile import TileType


# Module-level cache for worldgen to avoid repeated imports
_worldgen_module = None


def _get_worldgen():
    """Lazy import of worldgen.generate_map."""
    global _worldgen_module
    if _worldgen_module is None:
        from game.world import worldgen
        _worldgen_module = worldgen
    return _worldgen_module


def _make_floor_stream(state: GameState, purpose: str) -> Rng:
    """Get a floor-specific RNG stream."""
    return state.floor_stream(purpose, state.depth)


def start_new_run(
    class_id: str = "warrior",
    seed: int | str | None = None,
    daily: bool = False,
    width: int = 80,
    height: int = 34,
) -> GameState:
    """Create a fresh run state at floor 1.

    Seeds: explicit int/str -> parsed; daily -> daily_seed(today);
    None -> fresh secrets.randbits(64).
    """
    # Resolve seed
    if seed is None:
        if daily:
            origin_seed = daily_seed(date.today().isoformat())
        else:
            origin_seed = secrets.randbits(64)
    else:
        if isinstance(seed, str):
            from game.core.rng import parse_seed
            origin_seed = parse_seed(seed)
        else:
            origin_seed = int(seed) & ((1 << 64) - 1)

    # Build blank state (includes prepare_appearances)
    state = factory.blank_state(origin_seed, width=width, height=height, depth=1)
    state.config["class_id"] = class_id

    # Create player
    factory.make_player(state, class_id)

    # Generate first floor
    _generate_and_spawn_floor(state, 1)

    # Initialize run metadata
    state.run_active = True
    state.dead = False
    state.victory = False
    player = state.player.get("Player")
    if player:
        player.deepest = 1
        player.run_started = state.started_at

    # Log intro
    floor_name = state.floor_name()
    state.log(f"Welcome to NEON DEPTHS. Seed: {origin_seed:#x}", "#e0b45c")
    state.log(f"Descending into {floor_name}...", "#c8c8c8")
    state.emit("floor", depth=1, name=floor_name, biome=state.biome_id, seed=origin_seed)

    # Initial FOV
    from game.world.fov import compute_fov
    compute_fov(state)

    return state


def _generate_and_spawn_floor(state: GameState, depth: int) -> None:
    """Generate a floor map and spawn all entities from the generation result."""
    biome = CONTENT.biome_for_floor(depth)
    worldgen = _get_worldgen()
    rng = _make_floor_stream(state, "worldgen")

    # Generate the map
    generation = worldgen.generate_map(rng, biome, depth, state.width, state.height)

    # Apply map to state
    state.map = generation.map
    state.width = generation.map.width
    state.height = generation.map.height
    state.depth = depth
    state.map.depth = depth
    state.map.biome_id = biome["id"]

    # Spawn monsters
    monster_rng = _make_floor_stream(state, "monsters")
    for spawn in generation.monster_spawns:
        factory.make_monster(
            state, spawn.def_id, spawn.pos, monster_rng, depth,
            pack_id=spawn.pack_id, boss=spawn.boss, name_suffix=spawn.name_suffix
        )

    # Spawn items
    item_rng = _make_floor_stream(state, "items")
    for spawn in generation.item_spawns:
        base_id = spawn.base_id
        if base_id is None and spawn.category:
            # Pick random item of category at this depth
            items = CONTENT.items_for(depth, spawn.category, biome["id"])
            if items:
                base_id = item_rng.choice(items)["id"]
        if base_id:
            factory.make_item(state, base_id, item_rng, depth, pos=spawn.pos,
                              identified=spawn.identified)

    # Spawn traps
    trap_rng = _make_floor_stream(state, "traps")
    for spawn in generation.trap_spawns:
        factory.make_trap(state, spawn.kind, spawn.pos,
                          potency=spawn.potency, hidden=spawn.hidden)

    # Spawn features (shops, shrines, chests, etc.)
    feature_rng = _make_floor_stream(state, "features")
    for spawn in generation.feature_spawns:
        kind = spawn.kind
        meta = spawn.meta or {}
        if kind == "shop":
            factory.make_shop(state, spawn.pos, name=meta.get("name", "Merchant"),
                              gold=meta.get("gold", 200), gambling=meta.get("gambling", False))
        elif kind == "chest":
            factory.make_chest(state, spawn.pos, locked=meta.get("locked", False),
                               trapped=meta.get("trapped", False), gold=meta.get("gold", 0),
                               loot=meta.get("loot"), key_id=meta.get("key_id", ""))
        elif kind == "shrine":
            factory.make_feature(state, "shrine", spawn.pos, meta=meta, glyph="Λ", color="#c9a227")
        elif kind == "alchemy":
            factory.make_feature(state, "alchemy", spawn.pos, meta=meta, glyph="∆", color="#7fd8a8")
        elif kind == "portal":
            factory.make_feature(state, "portal", spawn.pos, meta=meta, glyph="◉", color="#c07fff")
        elif kind == "campfire":
            factory.make_feature(state, "campfire", spawn.pos, meta=meta, glyph="▲", color="#ff8c42")
        elif kind == "lever":
            factory.make_feature(state, "lever", spawn.pos, meta=meta, glyph="╬", color="#e0b45c")
        elif kind == "vault":
            factory.make_feature(state, "vault", spawn.pos, meta=meta, glyph="□", color="#e0b45c", blocks=False)
        elif kind == "fountain":
            factory.make_feature(state, "fountain", spawn.pos, meta=meta, glyph="◉", color="#5fbfff")
        else:
            # Generic feature
            factory.make_feature(state, kind, spawn.pos, meta=meta)

    # Place stairs
    if generation.up_pos:
        state.map.up_pos = generation.up_pos
        state.map.set_tile(generation.up_pos, TileType.STAIRS_UP)
    if generation.down_pos:
        state.map.down_pos = generation.down_pos
        state.map.set_tile(generation.down_pos, TileType.STAIRS_DOWN)

    # Place player at start position (for new runs) or at stairs (for transitions)
    if depth == 1 and generation.player_start:
        start_pos = generation.player_start
        if not state.map.is_walkable(start_pos):
            # Fallback: find nearest walkable tile
            start_pos = state.find_free_near(start_pos, 5) or start_pos
        state.move(state.player, start_pos)
    elif generation.up_pos and state.player:
        # For floor transitions, player starts at up stairs
        start_pos = generation.up_pos
        if not state.map.is_walkable(start_pos):
            start_pos = state.find_free_near(start_pos, 5) or start_pos
        state.move(state.player, start_pos)

    # Mark special rooms on map
    state.map.special = generation.notes or {}
    if generation.boss_arena:
        state.map.special["boss_arena"] = generation.boss_arena


def enter_floor(state: GameState, depth: int, generation: Any | None = None) -> bool:
    """Transition to a new floor, preserving player state.

    If generation is provided, use it; otherwise generate a new floor.
    Returns True on success.
    """
    if not state.run_active or state.dead or state.victory:
        return False

    # Validate depth
    max_depth = CONTENT.max_depth
    if depth < 1 or depth > max_depth:
        return False

    # Preserve player entity and carried items
    player = state.player
    player_eid = player.eid
    inventory = player.get("Inventory")
    equipment = player.get("Equipment")
    carried_item_ids = list(inventory.items) if inventory else []
    equipped_item_ids = {}
    if equipment:
        for slot, item_eid in equipment.slots.items():
            if item_eid:
                equipped_item_ids[slot] = item_eid

    # Preserve player components we need to keep
    player_stats = player.get("Stats")
    player_actor = player.get("Actor")
    player_comp = player.get("Player")
    player_skills = player.get("Skills")
    player_spellbook = player.get("Spellbook")
    player_passives = player.get("Passives")
    player_resist = player.get("Resistances")
    player_statuses = player.get("StatusSet")

    # Remove ALL floor entities (monsters, items on floor, traps, features)
    # Keep only the player and carried/equipped items
    entities_to_keep = {player_eid}
    entities_to_keep.update(carried_item_ids)
    entities_to_keep.update(equipped_item_ids.values())

    for eid in list(state.entities.keys()):
        if eid not in entities_to_keep:
            state.remove_entity(state.entity(eid))

    # Clear the map (will be replaced by generation)
    from game.world.tile import TileType
    state.map = GameMap(state.width, state.height, fill=TileType.FLOOR)

    # Generate or use provided generation
    if generation is None:
        _generate_and_spawn_floor(state, depth)
    else:
        # Apply provided generation
        biome = CONTENT.biome_for_floor(depth)
        state.map = generation.map
        state.width = generation.map.width
        state.height = generation.map.height
        state.depth = depth
        state.map.depth = depth
        state.map.biome_id = biome["id"]

        # Spawn from generation (same as _generate_and_spawn_floor but with provided data)
        monster_rng = _make_floor_stream(state, "monsters")
        for spawn in generation.monster_spawns:
            factory.make_monster(state, spawn.def_id, spawn.pos, monster_rng, depth,
                                 pack_id=spawn.pack_id, boss=spawn.boss, name_suffix=spawn.name_suffix)

        item_rng = _make_floor_stream(state, "items")
        for spawn in generation.item_spawns:
            base_id = spawn.base_id
            if base_id is None and spawn.category:
                items = CONTENT.items_for(depth, spawn.category, biome["id"])
                if items:
                    base_id = item_rng.choice(items)["id"]
            if base_id:
                factory.make_item(state, base_id, item_rng, depth, pos=spawn.pos,
                                  identified=spawn.identified)

        trap_rng = _make_floor_stream(state, "traps")
        for spawn in generation.trap_spawns:
            factory.make_trap(state, spawn.kind, spawn.pos,
                              potency=spawn.potency, hidden=spawn.hidden)

        feature_rng = _make_floor_stream(state, "features")
        for spawn in generation.feature_spawns:
            kind = spawn.kind
            meta = spawn.meta or {}
            if kind == "shop":
                factory.make_shop(state, spawn.pos, name=meta.get("name", "Merchant"),
                                  gold=meta.get("gold", 200), gambling=meta.get("gambling", False))
            elif kind == "chest":
                factory.make_chest(state, spawn.pos, locked=meta.get("locked", False),
                                   trapped=meta.get("trapped", False), gold=meta.get("gold", 0),
                                   loot=meta.get("loot"), key_id=meta.get("key_id", ""))
            elif kind == "shrine":
                factory.make_feature(state, "shrine", spawn.pos, meta=meta, glyph="Λ", color="#c9a227")
            elif kind == "alchemy":
                factory.make_feature(state, "alchemy", spawn.pos, meta=meta, glyph="∆", color="#7fd8a8")
            elif kind == "portal":
                factory.make_feature(state, "portal", spawn.pos, meta=meta, glyph="◉", color="#c07fff")
            elif kind == "campfire":
                factory.make_feature(state, "campfire", spawn.pos, meta=meta, glyph="▲", color="#ff8c42")
            elif kind == "lever":
                factory.make_feature(state, "lever", spawn.pos, meta=meta, glyph="╬", color="#e0b45c")
            elif kind == "vault":
                factory.make_feature(state, "vault", spawn.pos, meta=meta, glyph="□", color="#e0b45c", blocks=False)
            elif kind == "fountain":
                factory.make_feature(state, "fountain", spawn.pos, meta=meta, glyph="◉", color="#5fbfff")
            else:
                factory.make_feature(state, kind, spawn.pos, meta=meta)

        if generation.up_pos:
            state.map.up_pos = generation.up_pos
            state.map.set_tile(generation.up_pos, TileType.STAIRS_UP)
        if generation.down_pos:
            state.map.down_pos = generation.down_pos
            state.map.set_tile(generation.down_pos, TileType.STAIRS_DOWN)

        state.map.special = generation.notes or {}
        if generation.boss_arena:
            state.map.special["boss_arena"] = generation.boss_arena

    # Restore player to the map at up stairs (or player_start for floor 1)
    start_pos = state.map.up_pos if state.map.up_pos else state.map.player_start
    if start_pos is None:
        # Fallback: find any walkable tile
        start_pos = state.map.random_point(state.stream("player_start"), lambda p: state.map.is_walkable(p))
        if start_pos is None:
            start_pos = (1, 1)

    state.move(player, start_pos)

    # Reset player energy to 100 (ready to act)
    if player_actor:
        player_actor.energy = 100

    # Update deepest floor reached
    if player_comp:
        player_comp.deepest = max(player_comp.deepest, depth)

    # Recompute FOV
    from game.world.fov import compute_fov
    compute_fov(state)

    # Log floor transition
    floor_name = state.floor_name()
    state.log(f"Entering {floor_name} (Depth {depth})...", "#c8c8c8")
    state.emit("floor", depth=depth, name=floor_name, biome=state.biome_id)

    return True


def descend(state: GameState) -> bool:
    """Go down one floor. Returns True on success."""
    if not can_descend(state):
        return False

    next_depth = state.depth + 1
    max_depth = CONTENT.max_depth

    if next_depth > max_depth:
        return False

    return enter_floor(state, next_depth)


def next_floor(state: GameState) -> bool:
    """Alias for descend."""
    return descend(state)


def ascend(state: GameState) -> bool:
    """Go up one floor. Floor 1 only: abandon run."""
    if state.depth == 1:
        # Abandon run
        state.log("You climb out of the dungeon, abandoning your run.", "#ffb347")
        state.emit("abandon", depth=1)
        state.run_active = False
        state.dead = True  # Treat as "dead" for save purposes (game over)
        state.death_cause = "abandoned"
        state.death_text = "You fled the depths, leaving the Hollow Crown unclaimed."
        return True

    # Deeper floors: up stairs are blocked (collapsed)
    state.log("The way back has collapsed. There is only deeper.", "#ff8c42")
    state.emit("blocked", direction="up", depth=state.depth)
    return False


def can_descend(state: GameState) -> bool:
    """Check if the down stairs are accessible.

    Boss floors (5, 10, 15, 20, 25, 27): cannot descend while boss lives.
    """
    if not state.run_active or state.dead or state.victory:
        return False

    max_depth = CONTENT.max_depth
    if state.depth >= max_depth:
        return False

    # Boss floors: check if boss is alive
    boss_floors = {5, 10, 15, 20, 25, 27}
    if state.depth in boss_floors:
        boss = state.boss_entity()
        if boss and boss.alive:
            return False

    # Player must be on down stairs
    down_pos = state.map.down_pos
    if down_pos is None:
        return False

    player = state.player
    if player.x != down_pos.x or player.y != down_pos.y:
        return False

    return True


def on_boss_killed(state: GameState, boss: Entity) -> None:
    """Called from combat.kill when a boss dies."""
    if not boss.get("Boss"):
        return
    depth = state.depth
    boss_floors = {5, 10, 15, 20, 25, 27}

    # Emit boss death event
    state.emit("boss_killed", floor=depth, boss_id=boss.get("MonsterInfo").def_id if boss.get("MonsterInfo") else "unknown")
    state.log(f"{boss.name} falls. The dark remembers.", "#c9a227")

    if depth == 27:
        # Victory!
        state.win()
        state.log("The Hollow King falls. The Crown shatters. Dawn breaks.", "#ffe66d")
        state.emit("victory", depth=depth, turn=state.turn)
    elif depth in boss_floors:
        # Gate opened
        state.log("The way down clears. A heavy silence lifts.", "#e0b45c")
        state.emit("gate_opened", floor=depth)

        # Ensure down stairs exist and are visible
        if state.map.down_pos:
            state.map.set_tile(state.map.down_pos, TileType.STAIRS_DOWN)
            from game.world.fov import compute_fov
            compute_fov(state)


__all__ = [
    "start_new_run", "enter_floor", "descend", "next_floor", "ascend",
    "can_descend", "on_boss_killed",
]