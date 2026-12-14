"""Noise system: emission, wake propagation, hearing checks.

Noise wakes sleeping AI and sets last_known position. Does not reveal
the player through walls.
"""
from __future__ import annotations

from game.core.state import GameState
from game.core.geom import Point, chebyshev
from game.core.ecs import Entity
from game.entities.components import AI


def emit_noise(state: GameState, pos: tuple[int, int], radius: int, source: Entity | None = None) -> None:
    """Emit noise at position with given radius. Wakes sleeping monsters."""
    if radius <= 0:
        return

    px, py = pos
    for entity in state.entities.values():
        if entity.kind != "monster" or not entity.alive:
            continue
        if entity is source:
            continue

        ai = entity.components.get("AI")
        if not isinstance(ai, AI):
            continue

        dist = chebyshev((entity.x, entity.y), pos)
        if dist <= radius:
            # Noise heard - wake if sleeping
            if ai.state == "sleeping":
                ai.state = "idle"
                ai.awake = True
            # Update last_known if louder than current alert
            # Loudness decays with distance
            loudness = max(1, radius - dist + 1)
            if loudness > ai.alert:
                ai.alert = loudness
                ai.last_known = (px, py)


def wake_around(state: GameState, pos: tuple[int, int], radius: int) -> None:
    """Wake all sleeping monsters within radius."""
    for entity in state.entities.values():
        if entity.kind != "monster" or not entity.alive:
            continue
        ai = entity.components.get("AI")
        if not isinstance(ai, AI):
            continue
        if ai.state == "sleeping":
            dist = chebyshev((entity.x, entity.y), pos)
            if dist <= radius:
                ai.state = "idle"
                ai.awake = True
                ai.last_known = pos


def heard(state: GameState, monster: Entity, pos: tuple[int, int], loudness: int = 1) -> bool:
    """Check if monster hears a sound at pos with given loudness.
    Returns True if heard. Updates monster's AI state.
    """
    ai = monster.components.get("AI")
    if not isinstance(ai, AI):
        return False

    dist = chebyshev((monster.x, monster.y), pos)
    hearing = ai.hearing

    # Sound must reach the monster
    if dist > hearing + loudness:
        return False

    # Line of sight check - sound doesn't go through walls
    # (simplified: just distance for now, could add LOS)
    if not state.los((monster.x, monster.y), pos):
        # Muffled through walls - reduce effective loudness
        if dist > loudness:
            return False

    # Heard it
    if ai.state == "sleeping":
        ai.state = "idle"
        ai.awake = True
    ai.last_known = pos
    ai.alert = max(ai.alert, loudness)
    return True


def propagate_alert(state: GameState, source: Entity, radius: int = 10) -> None:
    """Propagate alert to pack members (same pack_id) within radius."""
    ai = source.components.get("AI")
    if not isinstance(ai, AI) or ai.pack_id is None:
        return

    for entity in state.entities.values():
        if entity.kind != "monster" or not entity.alive or entity is source:
            continue
        other_ai = entity.components.get("AI")
        if not isinstance(other_ai, AI) or other_ai.pack_id != ai.pack_id:
            continue
        dist = chebyshev((entity.x, entity.y), (source.x, source.y))
        if dist <= radius:
            if other_ai.state in ("sleeping", "idle", "wandering"):
                other_ai.state = "hunting"
                other_ai.target_id = ai.target_id
                other_ai.last_known = ai.last_known
                other_ai.alert = max(other_ai.alert, ai.alert)