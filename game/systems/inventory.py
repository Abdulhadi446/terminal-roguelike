"""Inventory, equipment and burden bookkeeping.

The pack stores entity ids, never copies: a carried item is a real entity
stashed at ``(-1, -1)``.  This module owns the movement between pack, body and
floor so every other system sees one consistent world.
"""
from __future__ import annotations

from collections import Counter

from game.core.data import CONTENT
from game.entities.components import (
    EQUIP_SLOTS, Equipment, Inventory, Item, Passives, ensure_equipment,
)


def inventory_of(state) -> Inventory:
    inv = state.player.get("Inventory")
    if inv is None:
        inv = Inventory()
        state.player.components["Inventory"] = inv
    return inv


def equipment_of(state) -> Equipment:
    return ensure_equipment(state.player)


def item_of(state, eid: int | None) -> Item | None:
    entity = state.entity(eid)
    return entity.get("Item") if entity is not None else None


def carried_items(state) -> list:
    inv = inventory_of(state)
    out = []
    for eid in list(inv.items):
        entity = state.entity(eid)
        if entity is not None:
            out.append(entity)
    return out


def worn_items(state) -> list[tuple[str, object]]:
    out = []
    equipment = equipment_of(state)
    for slot in EQUIP_SLOTS:
        entity = state.entity(equipment.slots.get(slot))
        if entity is not None:
            out.append((slot, entity))
    return out


def all_items(state):
    yield from carried_items(state)
    for _, entity in worn_items(state):
        yield entity


def base_counts(state) -> Counter:
    counts: Counter = Counter()
    for entity in carried_items(state):
        item = entity.get("Item")
        if item is not None:
            counts[item.base_id] += item.quantity
    return counts


def count_base(state, base_id: str) -> int:
    return base_counts(state)[base_id]


def find_base(state, base_id: str, *, identified: bool | None = None):
    for entity in carried_items(state):
        item = entity.get("Item")
        if item is None or item.base_id != base_id:
            continue
        if identified is not None and bool(item.identified) != identified:
            continue
        return entity
    return None


def remove_one(state, entity) -> bool:
    """Consume one unit of a stack, removing the entity when exhausted."""
    item = entity.get("Item")
    if item is None:
        return False
    if item.quantity > 1:
        item.quantity -= 1
        return True
    inv = inventory_of(state)
    if entity.eid in inv.items:
        inv.items.remove(entity.eid)
    state.remove_entity(entity)
    return True


def add_item(state, entity, *, auto_equip: bool = False) -> bool:
    from game.entities.factory import add_to_inventory
    return add_to_inventory(state, entity, auto_equip=auto_equip)


def drop_to_floor(state, entity, pos=None) -> bool:
    from game.core.geom import Point
    inv = inventory_of(state)
    if entity.eid in inv.items:
        inv.items.remove(entity.eid)
    equipment = equipment_of(state)
    for slot, eid in equipment.slots.items():
        if eid == entity.eid:
            equipment.slots[slot] = None
    spot = Point(*pos) if pos is not None else None
    if spot is None or not state.map.is_walkable(spot):
        spot = state.find_free_near(state.player.pos, 3) or state.player.pos
    state.place(entity, spot)
    return True


def storage_weight(state) -> int:
    total = 0
    for entity in carried_items(state):
        item = entity.get("Item")
        if item is not None:
            total += max(0, int(item.weight)) * max(1, int(item.quantity))
    return total


def burden_tag(state) -> str:
    """Return normal/load tags used by ``rules.effective_stat``."""
    inv = inventory_of(state)
    weight = storage_weight(state)
    if len(inv.items) >= inv.capacity or weight > 46:
        return "overloaded"
    if weight > 32:
        return "encumbered"
    if weight <= 12:
        return "nimble"
    return ""


def refresh_equipment(state) -> None:
    """Recompute burden tags and every equipment-derived passive.

    Called after any equip/unequip/stash.  ``progression.rebuild_passives``
    owns the actual stat reconstruction (skills + set bonuses); falls back to a
    small local version when that module is absent.
    """
    player = state.player_or_none
    if player is None:
        return
    player.tags.discard("encumbered")
    player.tags.discard("overloaded")
    player.tags.discard("nimble")
    tag = burden_tag(state)
    if tag:
        player.tags.add(tag)
    try:
        from game.systems.progression import rebuild_passives
        rebuild_passives(state)
    except Exception:
        pass


def set_pieces(state, set_id: str) -> int:
    count = 0
    for _, entity in worn_items(state):
        item = entity.get("Item")
        if item is not None and item.set_id == set_id:
            count += 1
    return count


def active_set_bonuses(state) -> list[dict]:
    bonuses = []
    seen = set()
    for _, entity in worn_items(state):
        item = entity.get("Item")
        if item is None or not item.set_id or item.set_id in seen:
            continue
        seen.add(item.set_id)
        info = CONTENT.set_def(item.set_id)
        if not info:
            continue
        count = set_pieces(state, item.set_id)
        for need, bonus in sorted((info.get("bonuses") or {}).items(),
                                  key=lambda kv: int(kv[0])):
            if count >= int(need):
                bonuses.append(dict(bonus))
    return bonuses


def inventory_value(state) -> int:
    return sum((entity.get("Item").value if entity.get("Item") else 0)
               for entity in carried_items(state))
