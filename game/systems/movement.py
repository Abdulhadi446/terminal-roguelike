"""Movement system: passable checks, stepping, move-or-attack, door handling.

No corner cutting for diagonals. Blocking entities prevent movement.
Doors: closed doors open on bump; locked doors need matching key (iron/bone).
Water is walkable; lava/chasm are not.
"""
from __future__ import annotations

from game.core.state import GameState
from game.core.geom import Point
from game.core.ecs import Entity
from game.entities.components import Item, Chest
from game.world.tile import TileType, is_door, door_state
from game.systems.turn import can_player_act


def passable(state: GameState, pos: tuple[int, int], *, ignore: Entity | None = None, allow_doors: bool = False) -> bool:
    """Check if a position is passable for movement.

    Args:
        state: Game state
        pos: Target position (x, y)
        ignore: Entity to ignore for blocking check (e.g. the mover)
        allow_doors: If True, treat closed/locked doors as passable (for pathfinding)
    """
    if not state.map.in_bounds(pos):
        return False
    if not state.map.is_walkable(pos):
        return False

    # Check for blocking entity
    blocking = state.blocking_at(pos, exclude={ignore.eid} if ignore else set())
    if blocking:
        return False

    # Check doors
    if is_door(state.map.tile_at(pos)):
        ds = door_state(state.map.tile_at(pos))
        if ds in ("closed", "locked") and not allow_doors:
            return False

    return True


def step(state: GameState, entity: Entity, dest: tuple[int, int]) -> bool:
    """Move entity to dest if passable. Returns True if moved."""
    if not passable(state, dest, ignore=entity):
        return False
    state.move(entity, dest)
    return True


def move_or_attack(state: GameState, entity: Entity, dest: tuple[int, int]) -> str:
    """Try to move entity to dest. If blocked by monster, attack it.
    If blocked by closed door, open it. Returns action result string.
    """
    if not state.map.in_bounds(dest):
        return "blocked"

    # Check for blocking monster
    target = state.entity_at(dest, blocking=True, kind="monster")
    if target and target.alive:
        from game.systems.combat import attack
        attack(state, entity, target)
        return "attacked"

    # Check for door
    tile = state.map.tile_at(dest)
    if is_door(tile):
        ds = door_state(tile)
        if ds == "closed":
            state.map.open_door(dest)
            state.emit("message", text="You open the door.", color="#c9a227")
            state.emit("ambient", type="door_open", pos=dest)
            return "opened"
        elif ds == "locked":
            # Try to unlock with key
            if _try_unlock_door(state, entity, dest):
                state.map.open_door(dest)
                state.emit("message", text="You unlock and open the door.", color="#c9a227")
                state.emit("ambient", type="door_unlock", pos=dest)
                return "opened"
            else:
                state.emit("message", text="The door is locked.", color="#ff5f5f")
                return "blocked"
        elif ds == "secret":
            # Secret doors act as walls until discovered
            return "blocked"

    # Check for blocking feature (chest, etc)
    feature = state.entity_at(dest, blocking=True, kind="feature")
    if feature:
        # Could interact with feature here
        return "blocked"

    # Try to move
    if step(state, entity, dest):
        return "moved"

    return "blocked"


def _try_unlock_door(state: GameState, entity: Entity, pos: tuple[int, int]) -> bool:
    """Check if entity has the right key to unlock a door at pos."""
    if entity.kind != "player":
        return False

    inv = entity.components.get("Inventory")
    if not inv:
        return False

    for item_eid in inv.items:
        item = state.entity(item_eid)
        if not item:
            continue
        item_comp = item.components.get("Item")
        if not item_comp:
            continue
        # Check for iron key or bone key tags
        if "iron" in item_comp.tags or "bone" in item_comp.tags:
            if item_comp.category == "key":
                return True
    return False


def try_player_move(state: GameState, dx: int, dy: int) -> bool:
    """Attempt to move the player by (dx, dy).

    Returns True if the action consumes a turn (moved, attacked, opened).
    Returns False if blocked or cannot act.
    """
    if not can_player_act(state):
        return False

    player = state.player
    dest = (player.x + dx, player.y + dy)

    # Diagonal corner cutting check
    if dx != 0 and dy != 0:
        # Both orthogonal cells must be walkable
        orth1 = (player.x + dx, player.y)
        orth2 = (player.x, player.y + dy)
        if not passable(state, orth1) or not passable(state, orth2):
            return False

    result = move_or_attack(state, player, dest)
    return result in ("moved", "attacked", "opened")


def open_door(state: GameState, pos: tuple[int, int]) -> bool:
    """Open a door at position. Returns True if door was opened."""
    if not state.map.in_bounds(pos):
        return False
    if not is_door(state.map.tile_at(pos)):
        return False
    ds = door_state(state.map.tile_at(pos))
    if ds in ("closed", "locked"):
        if ds == "locked":
            # For now, just open it (key check would be in move_or_attack)
            pass
        state.map.open_door(pos)
        state.emit("ambient", type="door_open", pos=pos)
        return True
    return False