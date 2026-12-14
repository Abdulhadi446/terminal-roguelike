"""Status effect system: application, removal, ticking, curing.

All valid status kinds are defined in CONTENT.VALID_STATUSES.
"""
from __future__ import annotations

from game.core.data import VALID_STATUSES
from game.core.state import GameState
from game.core.ecs import Entity
from game.entities.components import Status, StatusSet


def add_status(
    state: GameState,
    target: Entity,
    kind: str,
    turns: int = 3,
    potency: int = 1,
    source: Entity | None = None,
    meta: dict | None = None,
) -> bool:
    """Add or refresh a status effect. Returns True if applied (new or refreshed)."""
    if kind not in VALID_STATUSES:
        return False
    if not target.alive:
        return False

    statuses = target.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        statuses = StatusSet()
        target.components["StatusSet"] = statuses

    existing = statuses.get(kind)
    if existing:
        # Refresh duration, take max potency
        existing.turns = max(existing.turns, turns)
        existing.potency = max(existing.potency, potency)
        if meta:
            existing.meta.update(meta)
        state.emit("status", pos=(target.x, target.y), status=kind, applied=True, turns=existing.turns, potency=existing.potency)
        return True

    status = Status(kind=kind, turns=turns, potency=potency, source_id=source.eid if source else None, meta=dict(meta or {}))
    statuses.effects.append(status)
    state.emit("status", pos=(target.x, target.y), status=kind, applied=True, turns=turns, potency=potency)
    return True


def remove_status(state: GameState, target: Entity, kind: str) -> bool:
    """Remove a status effect entirely. Returns True if it was present."""
    statuses = target.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        return False
    removed = statuses.remove(kind)
    if removed:
        state.emit("status", pos=(target.x, target.y), status=kind, applied=False)
    return removed


def has_status(target: Entity, kind: str) -> bool:
    """Check if target has a status."""
    statuses = target.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        return False
    return statuses.has(kind)


def status_potency(target: Entity, kind: str) -> int:
    """Get the potency of a status, or 0 if not present."""
    statuses = target.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        return 0
    s = statuses.get(kind)
    return s.potency if s else 0


def tick_statuses(state: GameState, entity: Entity) -> None:
    """Process all status effects on entity for one world tick."""
    from game.core.rules import status_power
    from game.systems.combat import apply_damage, heal

    statuses = entity.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        return

    stats = entity.components.get("Stats")
    if not isinstance(stats, Stats):
        return

    # Process each status
    for status in list(statuses.effects):
        kind = status.kind
        potency = status.potency

        # Damage over time
        if kind == "poison":
            dmg = status_power("poison", potency)
            apply_damage(state, entity, dmg, "poison", source=None, tags=("dot", "poison"))
        elif kind == "burning":
            dmg = status_power("burning", potency)
            apply_damage(state, entity, dmg, "fire", source=None, tags=("dot", "burning"))
        elif kind == "bleeding":
            dmg = status_power("bleeding", potency)
            apply_damage(state, entity, dmg, "physical", source=None, tags=("dot", "bleeding"))
        elif kind == "regenerating":
            heal_amt = status_power("regenerating", potency)
            heal(state, entity, heal_amt, source=None)

        # Duration decrement
        status.turns -= 1
        if status.turns <= 0:
            statuses.effects.remove(status)
            state.emit("status", pos=(entity.x, entity.y), status=kind, applied=False)

    # Status interactions: wet + cold/electric
    if has_status(entity, "wet"):
        if has_status(entity, "chilled") or has_status(entity, "frozen"):
            # Wet + cold -> frozen (upgrade)
            if has_status(entity, "chilled"):
                remove_status(state, entity, "chilled")
            if not has_status(entity, "frozen"):
                add_status(state, entity, "frozen", 3, max(status_potency(entity, "chilled"), 1))
        if has_status(entity, "burning"):
            # Wet removes burning
            remove_status(state, entity, "burning")
            state.emit("ambient", type="steam", pos=(entity.x, entity.y))


def cure_statuses(state: GameState, entity: Entity, kinds: set[str] | list[str]) -> int:
    """Remove specific status kinds. Returns count cured."""
    if isinstance(kinds, list):
        kinds = set(kinds)
    cured = 0
    for kind in kinds:
        if remove_status(state, entity, kind):
            cured += 1
    return cured


# Import for type checking
from game.entities.components import Stats  # noqa: E402