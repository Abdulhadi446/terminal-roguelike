"""Merchants: buying, selling, gambling and restocking."""
from __future__ import annotations

from game.core.data import CONTENT
from game.systems import inventory as invs


def _shop(state, shop_entity):
    return shop_entity.get("Shop") if shop_entity is not None else None


def shop_price(item, shop) -> int:
    multiplier = float(shop.multiplier if shop is not None else 1.0)
    return max(1, int(round(float(item.value) * multiplier)))


def open_shop(state, shop_entity) -> bool:
    shop = _shop(state, shop_entity)
    if shop is None:
        return False
    lore = CONTENT.lore or {}
    greetings = lore.get("shop_greetings") or ["Gold for steel. Steel for gold."]
    rng = state.floor_stream("shop_greeting")
    greeting = rng.choice(list(greetings))
    state.log(f"{shop.shopkeeper_name}: {greeting}", "#ffe66d")
    state.emit("shop", shop=shop_entity.eid)
    return True


def restock(state, shop_entity) -> None:
    shop = _shop(state, shop_entity)
    if shop is None:
        return
    rng = state.floor_stream("restock")
    shop.restocks += 1
    count = max(4, 8 - shop.restocks // 2)
    for _ in range(count):
        base = _random_item_base(state, rng, state.depth, "shop")
        if base is None:
            continue
        from game.entities.factory import make_item
        entity = make_item(state, base, rng, state.depth)
        state.stash(entity)
        shop.stock.append(entity.eid)


def _random_item_base(state, rng, depth: int, purpose: str) -> str | None:
    candidates = CONTENT.items_for(depth, None, state.biome_id)
    candidates = [c for c in candidates
                  if not c.get("artifact") and c.get("category") not in {"tool"}]
    if not candidates:
        return None
    return str(rng.choice(candidates)["id"])


def buy(state, shop_entity, stock_index: int) -> bool:
    shop = _shop(state, shop_entity)
    player = state.player_or_none
    if shop is None or player is None:
        return False
    if stock_index < 0 or stock_index >= len(shop.stock):
        return False
    eid = shop.stock[stock_index]
    entity = state.entity(eid)
    item = entity.get("Item") if entity is not None else None
    if item is None:
        shop.stock.pop(stock_index)
        return False
    price = shop_price(item, shop)
    pc = player.get("Player")
    if pc is None or pc.gold < price:
        state.log(f"{shop.shopkeeper_name} wants {price} gold. You have "
                  f"{pc.gold if pc else 0}.", "#ff4d6d")
        return False
    inventory = invs.inventory_of(state)
    if len(inventory.items) >= inventory.capacity:
        state.log("Your pack cannot hold another thing.", "#ffb347")
        return False
    pc.gold -= price
    shop.gold += price
    shop.stock.pop(stock_index)
    from game.entities.factory import add_to_inventory
    add_to_inventory(state, entity)
    label = item.true_name if item.identified else item.display_name
    state.log(f"You buy {label} for {price} gold.", "#ffe66d")
    state.bump("gold_spent", price)
    invs.refresh_equipment(state)
    return True


def sell(state, shop_entity, item_entity) -> bool:
    shop = _shop(state, shop_entity)
    player = state.player_or_none
    item = item_entity.get("Item") if item_entity is not None else None
    if shop is None or player is None or item is None:
        return False
    inventory = invs.inventory_of(state)
    equipment = invs.equipment_of(state)
    worn_slot = next((slot for slot, eid in equipment.slots.items()
                      if eid == item_entity.eid), None)
    if item_entity.eid not in inventory.items and worn_slot is None:
        return False
    if item.cursed:
        state.log("The shop will not touch a cursed thing.", "#ff4d6d")
        return False
    if item.quantity > 1:
        price = max(1, int(item.value * float(shop.multiplier) * 0.45))
        invs.remove_one(state, item_entity)
    else:
        price = max(1, int(item.value * float(shop.multiplier) * 0.45))
        if worn_slot is not None:
            equipment.slots[worn_slot] = None
        if item_entity.eid in inventory.items:
            inventory.items.remove(item_entity.eid)
        shop.stock.append(item_entity.eid)
        state.stash(item_entity)
    pc = player.get("Player")
    if pc is not None:
        pc.gold += price
    shop.gold = max(0, shop.gold - price)
    label = item.true_name if item.identified else item.display_name
    state.log(f"You sell {label} for {price} gold.", "#ffe66d")
    invs.refresh_equipment(state)
    return True


def gamble(state, shop_entity) -> bool:
    shop = _shop(state, shop_entity)
    player = state.player_or_none
    if shop is None or player is None:
        return False
    pc = player.get("Player")
    price = 25
    if pc is None or pc.gold < price:
        state.log("The wheel wants 25 gold before it will spin.", "#ff4d6d")
        return False
    inventory = invs.inventory_of(state)
    if len(inventory.items) >= inventory.capacity:
        state.log("Make room before you gamble.", "#ffb347")
        return False
    pc.gold -= price
    shop.gold += price
    rng = state.floor_stream("gamble")
    base = _random_item_base(state, rng, min(27, state.depth + 3), "gamble")
    if base is None:
        state.log("The wheel lands on nothing. The house thanks you.", "#ff4d6d")
        return True
    rarity = None
    if rng.chance(0.06):
        rarity = "epic"
    elif rng.chance(0.18):
        rarity = "rare"
    elif rng.chance(0.35):
        rarity = "uncommon"
    from game.entities.factory import add_to_inventory, make_item
    entity = make_item(state, base, rng, state.depth, rarity=rarity)
    add_to_inventory(state, entity)
    item = entity.get("Item")
    label = item.true_name if item and item.identified else (item.display_name if item else "something")
    state.log(f"The wheel stops. You win {label}!", "#ffe66d" if not rarity else "#bb7bff")
    state.emit("flash", pos=state.player.pos, color="#ffe66d", strength=0.5)
    invs.refresh_equipment(state)
    return True
