"""Item use, pickup, dropping, equipping and identification.

Every public function performs one player action and returns ``True`` when it
deserves a turn.  Time itself is advanced by the action facade's caller.
"""
from __future__ import annotations

from game.core.data import CONTENT
from game.core.rules import roll_dice
from game.entities.components import EQUIP_SLOTS, Item, Player
from game.systems import inventory as invs


def _player_comp(state) -> Player | None:
    player = state.player_or_none
    return player.get("Player") if player is not None else None


def _consume(state, entity) -> None:
    invs.remove_one(state, entity)


def _apply_dice(state, entity, amount_expr: str) -> int:
    rng = state.stream("item")
    return max(1, roll_dice(str(amount_expr), rng))


def _status_effect(state, entity, effect: dict) -> bool:
    from game.systems.combat import add_status
    kind = str(effect.get("status") or "")
    if not kind:
        return False
    resist = effect.get("resist") or {}
    if resist:
        from game.systems.combat import add_status as _add
        return bool(_add(state, entity, kind,
                         turns=int(effect.get("turns", 12)),
                         potency=int(effect.get("potency", 1)),
                         source=state.player_or_none,
                         meta={"resist": resist}))
    return bool(add_status(state, entity, kind,
                           turns=int(effect.get("turns", 12)),
                           potency=int(effect.get("potency", 1)),
                           source=state.player_or_none))


def apply_item_effect(state, item_entity, target=None) -> bool:
    """Apply a consumable's effect.  Returns True if anything happened."""
    item = item_entity.get("Item")
    player = state.player_or_none
    if item is None or player is None:
        return False
    effect = dict(item.effect or {})
    kind = str(effect.get("kind") or "")

    if kind == "heal":
        from game.systems.combat import heal
        stats = player.get("Stats")
        amount = _apply_dice(state, player, effect.get("dice", "1d8"))
        healed = heal(state, player, amount, player)
        state.log(f"{item.true_name} knits {healed or amount} points of you back together.",
                  "#6bff9e")
        return True

    if kind == "mana":
        stats = player.get("Stats")
        amount = _apply_dice(state, player, effect.get("dice", "1d6"))
        if stats is not None:
            before = stats.mp
            stats.mp = min(stats.max_mp, stats.mp + amount)
            state.log(f"Mana returns: +{stats.mp - before} MP.", "#6fc7ff")
        return True

    if kind == "status":
        target_entity = target if hasattr(target, "components") else player
        _status_effect(state, target_entity, effect)
        state.log(f"{item.true_name} takes hold.", "#bb7bff")
        return True

    if kind == "cure":
        from game.systems.combat import cure_statuses
        kinds = set(effect.get("statuses") or [])
        dirty = kinds or {"poison", "bleeding", "burning", "wet", "frozen"}
        removed = cure_statuses(state, player, dirty)
        state.log(f"{item.true_name} scours {removed} affliction(s).", "#6bff9e")
        return True

    if kind == "food":
        pc = _player_comp(state)
        if pc is not None:
            pc.hunger = min(pc.max_hunger, pc.hunger + int(effect.get("nutrition", 300)))
        if effect.get("heal"):
            from game.systems.combat import heal
            heal(state, player, int(effect["heal"]))
        if effect.get("mana"):
            stats = player.get("Stats")
            if stats is not None:
                stats.mp = min(stats.max_mp, stats.mp + int(effect["mana"]))
        state.log(f"You eat the {item.true_name}. It tastes like old machinery.",
                  "#e0b45c")
        return True

    if kind == "fuel":
        pc = _player_comp(state)
        if pc is not None:
            pc.torch_fuel = min(pc.max_torch, pc.torch_fuel + int(effect.get("amount", 500)))
            state.log("The torch drinks the fuel and burns brighter.", "#ffb347")
        return True

    if kind == "identify":
        target_entity = target if hasattr(target, "components") else None
        if target_entity is None:
            for candidate in invs.carried_items(state):
                ci = candidate.get("Item")
                if ci is not None and not ci.identified:
                    target_entity = candidate
                    break
        if target_entity is None:
            state.log("There is nothing left to name.", "#5f7186")
            return False
        from game.entities.factory import identify_item
        identify_item(state, target_entity)
        return True

    if kind == "map":
        game_map = state.map
        for pos in game_map.iter_points():
            game_map.seen[game_map.idx(pos.x, pos.y)] = 1
            game_map.memory[game_map.idx(pos.x, pos.y)] = game_map.tile_at(pos)
        state.log("The floor's true shape blooms behind your eyes.", "#5ff0e0")
        state.emit("flash", pos=(player.x, player.y), color="#5ff0e0", strength=0.7)
        return True

    if kind == "remove_curse":
        target_entity = target if hasattr(target, "components") else None
        candidates = [target_entity] if target_entity is not None else []
        if target_entity is None:
            candidates = [e for _, e in invs.worn_items(state)
                          if (e.get("Item") and e.get("Item").cursed)]
            candidates += [e for e in invs.carried_items(state)
                           if (e.get("Item") and e.get("Item").cursed)]
        removed = False
        for candidate in candidates:
            ci = candidate.get("Item") if candidate is not None else None
            if ci is not None and ci.cursed:
                ci.cursed = False
                from game.entities.factory import refresh_item
                refresh_item(candidate)
                state.log(f"The curse lets go of {ci.true_name}.", "#6bff9e")
                removed = True
                break
        if not removed:
            state.log("No curse answers the scroll.", "#5f7186")
            return False
        return True

    if kind in {"use_spell", "wand"} and effect.get("spell"):
        return cast_item_spell(state, item_entity, target)

    state.log(f"The {item.true_name} does nothing. A very confident nothing.",
              "#5f7186")
    return False


def cast_item_spell(state, item_entity, target=None) -> bool:
    item = item_entity.get("Item")
    player = state.player_or_none
    if item is None or player is None:
        return False
    spell_id = item.use_spell or (item.effect or {}).get("spell")
    if not spell_id:
        return False
    if item.charges == 0:
        state.log(f"The {item.true_name} is spent.", "#5f7186")
        return False
    target_pos = None
    if target is not None and hasattr(target, "x"):
        target_pos = target
    from game.systems.magic import cast_spell
    ok = bool(cast_spell(state, player, str(spell_id), target_pos=target_pos,
                         free=True))
    if ok and item.charges > 0:
        item.charges -= 1
        if item.charges == 0:
            state.log(f"The {item.true_name} cracks and goes dark.", "#7a2f86")
    return ok


def use_item(state, item_entity, target=None) -> bool:
    """Use, drink, read, zap or equip one item."""
    item = item_entity.get("Item")
    if item is None:
        return False
    if item.meta.get("slot"):
        return equip(state, item_entity)
    if item.use_spell or (item.effect or {}).get("spell"):
        if item.category in {"wand", "scroll"}:
            from game.entities.factory import identify_item
            if not item.identified:
                identify_item(state, item_entity)
        ok = cast_item_spell(state, item_entity, target)
        if ok:
            _consume(state, item_entity)
        return ok
    from game.entities.factory import identify_item
    if item.category in {"potion", "scroll", "wand", "ring", "amulet"} and not item.identified:
        identify_item(state, item_entity)
    ok = apply_item_effect(state, item_entity, target)
    if ok and item.category in {"potion", "scroll", "food"}:
        _consume(state, item_entity)
    return ok


def pickup(state, pos=None) -> bool:
    player = state.player_or_none
    if player is None:
        return False
    at = pos or player.pos
    candidates = [e for e in state.items_at(at) if e.get("Item") is not None]
    if not candidates:
        state.log("There is nothing here to carry.", "#5f7186")
        return False
    carried = False
    for entity in candidates:
        if invs.add_item(state, entity):
            item = entity.get("Item")
            state.log(f"You take {item.true_name if item and item.identified else (item.display_name if item else entity.name)}.",
                      "#e0b45c")
            carried = True
            break
    if not carried:
        return False
    invs.refresh_equipment(state)
    return True


def drop_item(state, item_entity, pos=None) -> bool:
    item = item_entity.get("Item")
    if item is None:
        return False
    invs.drop_to_floor(state, item_entity, pos)
    state.log(f"You set down {item.true_name if item.identified else item.display_name}.",
              "#5f7186")
    invs.refresh_equipment(state)
    return True


def equip(state, item_entity) -> bool:
    from game.entities.factory import equip_item, identify_item, slot_for
    item = item_entity.get("Item")
    if item is None or slot_for(item_entity) is None:
        return False
    if not item.identified:
        identify_item(state, item_entity)
    ok = bool(equip_item(state, item_entity))
    if ok:
        state.log(f"You wear {item.true_name}.", "#e0b45c")
        invs.refresh_equipment(state)
    return ok


def unequip(state, slot: str) -> bool:
    if slot not in EQUIP_SLOTS:
        return False
    equipment = invs.equipment_of(state)
    eid = equipment.slots.get(slot)
    entity = state.entity(eid)
    if entity is None:
        state.log(f"Nothing is worn on your {slot}.", "#5f7186")
        return False
    item = entity.get("Item")
    if item is not None and item.cursed:
        state.log(f"{item.true_name} will not come off. A remove-curse scroll might persuade it.",
                  "#ff4d6d")
        return False
    inventory = invs.inventory_of(state)
    if len(inventory.items) >= inventory.capacity:
        state.log("Your pack is full; there is nowhere to put it.", "#ffb347")
        return False
    equipment.slots[slot] = None
    state.stash(entity)
    inventory.items.append(entity.eid)
    if item is not None:
        state.log(f"You remove {item.true_name}.", "#5f7186")
    invs.refresh_equipment(state)
    return True


def identify_with_scroll(state, scroll_entity, target=None) -> bool:
    scroll = scroll_entity.get("Item")
    if scroll is None:
        return False
    if target is not None and hasattr(target, "get"):
        target_entity = target
    else:
        target_entity = None
        for entity in invs.carried_items(state):
            item = entity.get("Item")
            if item is not None and not item.identified:
                target_entity = entity
                break
    if target_entity is None:
        state.log("Every name is already known to you.", "#5f7186")
        return False
    from game.entities.factory import identify_item
    identify_item(state, target_entity)
    state.log("The scroll reads the item's true name aloud.", "#5ff0e0")
    _consume(state, scroll_entity)
    return True


def tick_carried(state) -> None:
    """Per-tick artifact behaviour (kept deliberately cheap)."""
    player = state.player_or_none
    if player is None:
        return
    equipment = invs.equipment_of(state)
    for slot, eid in equipment.slots.items():
        entity = state.entity(eid)
        item = entity.get("Item") if entity is not None else None
        if item is None:
            continue
        if item.effect.get("regen") and state.turn % 10 == 0:
            from game.systems.combat import heal
            heal(state, player, int(item.effect["regen"]))
