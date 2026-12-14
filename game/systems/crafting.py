"""Crafting at alchemy benches, altars, forges and campfires."""
from __future__ import annotations

from game.core.data import CONTENT
from game.core.geom import Point
from game.systems import inventory as invs

STATION_FEATURES = {
    "alchemy": {"alchemy", "altar"},
    "forge": {"campfire", "forge", "brazier"},
    "campfire": {"campfire", "forge", "brazier"},
}


def _near_station(state, station: str) -> bool:
    player = state.player_or_none
    if player is None:
        return False
    accepted = STATION_FEATURES.get(station, STATION_FEATURES.get("alchemy", set()))
    origin = Point(player.x, player.y)
    for entity in state.features():
        feature = entity.get("Feature")
        if feature is None:
            continue
        if feature.kind in accepted and origin.chebyshev(entity.pos) <= 1:
            return True
    from game.world.tile import TileType
    for nb in origin.neighbors(diagonal=True):
        tile = state.map.tile_at(nb)
        if station in {"alchemy", "campfire"} and tile in {TileType.ALTAR, TileType.ALCHEMY}:
            return True
        if station == "forge" and tile in {TileType.CAMPFIRE, TileType.BRAZIER}:
            return True
    return False


def available_recipes(state) -> list[dict]:
    """Recipes whose station is adjacent and whose ingredients are carried."""
    counts = invs.base_counts(state)
    out = []
    for recipe in CONTENT.recipes.values():
        station = str(recipe.get("station", "alchemy"))
        if not _near_station(state, station):
            continue
        if all(counts.get(str(ing), 0) >= int(recipe.get("quantity", 1) if isinstance(recipe.get("quantity"), int) else 1)
               for ing in recipe.get("ingredients", [])):
            out.append(recipe)
    return out


def consume_ingredients(state, recipe: dict) -> bool:
    for base_id in recipe.get("ingredients", []):
        entity = invs.find_base(state, base_id)
        if entity is None or not invs.remove_one(state, entity):
            return False
    return True


def craft(state, recipe_id: str) -> bool:
    recipe = CONTENT.recipe(recipe_id)
    if recipe is None:
        state.log("No such recipe exists.", "#5f7186")
        return False
    station = str(recipe.get("station", "alchemy"))
    if not _near_station(state, station):
        state.log(f"A {station} station is required. Stand beside one.", "#ffb347")
        return False
    if not consume_ingredients(state, recipe):
        state.log("The ingredients are not all in your pack.", "#ffb347")
        return False
    from game.entities.factory import add_to_inventory, make_item
    for i in range(int(recipe.get("count", 1) or 1)):
        entity = make_item(state, str(recipe["result"]), state.stream("crafting"),
                           state.depth, identified=True, with_affixes=False)
        add_to_inventory(state, entity)
    state.bump("craft_count")
    state.log(f"You make {recipe.get('name', recipe_id)}. The dark takes notes.",
              "#7fd8a8")
    state.emit("craft", recipe=recipe_id, pos=state.player.pos)
    invs.refresh_equipment(state)
    return True


def discover_recipe(state, recipe_id: str) -> bool:
    notes = state.player.get("Player").notes
    known = set(notes.get("recipes") or [])
    if recipe_id in known:
        return False
    known.add(recipe_id)
    notes["recipes"] = sorted(known)
    return True
