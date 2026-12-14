"""The thin player-action facade between the Textual UI and the simulation.

Every public function performs **one** player action and (when that action
actually consumed a turn) calls ``turn.advance_turn`` exactly once.  Systems
never call the scheduler themselves.  Functions return ``True`` when the world
moved on, so the UI can refresh and check for death/victory.

Keeping this layer separate means the UI never needs to know whether an item
effect, a spell or a melee bump counts as a turn.
"""
from __future__ import annotations

from typing import Any, Iterable

from game.core.data import CONTENT
from game.core.geom import Point


class ActionError(RuntimeError):
    pass


def _advance(state, cost: int = 100) -> bool:
    from game.systems.turn import advance_turn
    advance_turn(state, cost)
    return True


def _finish(state, spent: bool, cost: int = 100) -> bool:
    if not spent:
        return False
    return _advance(state, cost)


def _after_change(state) -> None:
    """Cheap bookkeeping that is safe before optional systems exist."""
    try:
        from game.systems.inventory import refresh_equipment
        refresh_equipment(state)
    except Exception:
        pass


# --------------------------------------------------------------------- movement
def move(state, dx: int, dy: int) -> bool:
    from game.systems.movement import try_player_move
    if state.dead or state.victory:
        return False
    spent = bool(try_player_move(state, dx, dy))
    return _finish(state, spent)


def wait(state) -> bool:
    state.log("You listen to the dark.", "#7f95ad")
    return _advance(state)


def rest(state) -> bool:
    """Wait once; the UI can hold this action for repeated rest."""
    return wait(state)


def descend(state) -> bool:
    from game.systems.dungeon import descend as _descend
    if state.dead or state.victory:
        return False
    return bool(_descend(state))


def ascend(state) -> bool:
    from game.systems.dungeon import ascend as _ascend
    if state.dead or state.victory:
        return False
    return bool(_ascend(state))


def pickup(state) -> bool:
    from game.systems.items import pickup as _pickup
    return _finish(state, bool(_pickup(state)))


# ------------------------------------------------------------------------ items
def use_item(state, item, target: Point | None = None) -> bool:
    from game.systems.items import use_item as _use
    spent = bool(_use(state, item, target))
    if spent:
        _after_change(state)
    return _finish(state, spent)


def equip_item(state, item) -> bool:
    from game.systems.items import equip
    from game.entities.factory import equip_item as factory_equip
    try:
        spent = bool(equip(state, item))
    except Exception:
        spent = bool(factory_equip(state, item))
    if spent:
        _after_change(state)
    return _finish(state, spent)


def unequip_slot(state, slot: str) -> bool:
    from game.systems.items import unequip
    spent = bool(unequip(state, slot))
    if spent:
        _after_change(state)
    return _finish(state, spent)


def drop_item(state, item) -> bool:
    from game.systems.items import drop_item
    spent = bool(drop_item(state, item))
    if spent:
        _after_change(state)
    return _finish(state, spent)


def identify_item(state, item) -> bool:
    from game.entities.factory import identify_item as _identify
    return bool(_identify(state, item))


def identify_with_scroll(state, scroll, item=None) -> bool:
    from game.systems.items import identify_with_scroll
    spent = bool(identify_with_scroll(state, scroll, item))
    return _finish(state, spent)


# ------------------------------------------------------------------------ magic
def cast_spell(state, spell_id: str, target: Point | None = None,
               target_id: int | None = None) -> bool:
    from game.systems.magic import cast_spell as _cast
    player = state.player_or_none
    if player is None:
        return False
    spent = bool(_cast(state, player, spell_id, target, target_id))
    return _finish(state, spent)


def use_ability(state, target: Point | None = None) -> bool:
    from game.systems.magic import use_ability as _use
    player = state.player_or_none
    if player is None:
        return False
    spent = bool(_use(state, player, target_pos=target))
    return _finish(state, spent)


def spell_ready(state, spell_id: str) -> bool:
    try:
        from game.systems.magic import can_cast
        return bool(can_cast(state, state.player, spell_id))
    except Exception:
        return True


# ------------------------------------------------------------------ progression
def learn_skill(state, skill_id: str) -> bool:
    from game.systems.progression import learn_skill as _learn
    ok = bool(_learn(state, skill_id))
    if ok:
        _after_change(state)
    return ok


def available_skills(state) -> list[dict]:
    try:
        from game.systems.progression import available_skills as _available
        return list(_available(state))
    except Exception:
        return []


# ------------------------------------------------------------------------ shops
def buy(state, shop_entity, stock_index: int) -> bool:
    from game.systems.shops import buy as _buy
    return _finish(state, bool(_buy(state, shop_entity, stock_index)), 100)


def sell(state, shop_entity, item) -> bool:
    from game.systems.shops import sell as _sell
    return _finish(state, bool(_sell(state, shop_entity, item)), 100)


def gamble(state, shop_entity) -> bool:
    from game.systems.shops import gamble as _gamble
    return _finish(state, bool(_gamble(state, shop_entity)), 100)


def craft(state, recipe_id: str) -> bool:
    from game.systems.crafting import craft as _craft
    return _finish(state, bool(_craft(state, recipe_id)), 100)


# ------------------------------------------------------------------------ meta
def start_run(class_id: str = "warrior", seed: int | None = None,
              daily: bool = False, width: int = 78, height: int = 32):
    from game.systems.dungeon import start_new_run
    state = start_new_run(class_id=class_id, seed=seed, daily=daily,
                          width=width, height=height)
    state.config["class_id"] = class_id
    return state


def save_run(state) -> bool:
    if state.dead or state.victory:
        return False
    try:
        from game.systems.save import save_game
        save_game(state)
        state.log("The run is sealed in amber.", "#5ff0e0")
        return True
    except Exception as exc:  # pragma: no cover - diagnostics in game
        state.log(f"Could not save: {exc}", "#ff4d6d")
        return False


def load_run():
    try:
        from game.systems.save import load_game
        return load_game()
    except Exception:
        return None


def has_save() -> bool:
    try:
        from game.systems.save import has_save as _has
        return bool(_has())
    except Exception:
        return False


def finalize_run(state):
    if state.flags.get("_finalized"):
        return state.flags.get("_finalize_result")
    state.flags["_finalized"] = True
    try:
        from game.systems.save import finalize_run as _finalize
        result = _finalize(state)
        state.flags["_finalize_result"] = result
        return result
    except Exception:
        try:
            from game.systems.save import delete_save
            delete_save()
        except Exception:
            pass
        return None


# ------------------------------------------------------------------ pathfinding
def plan_path(state, target: Point, *, allow_hostile_stop: bool = True) -> list[Point]:
    """A UI convenience for click-to-travel.  Only known tiles are used."""
    from game.core.geom import astar
    player = state.player_or_none
    if player is None:
        return []
    start = Point(player.x, player.y)
    if target == start:
        return []

    def walkable(pos) -> bool:
        if not state.map.is_seen(pos):
            return False
        if not state.map.is_walkable(pos):
            return False
        blocker = state.entity_at(pos, blocking=True, exclude=(state.player_id,))
        if blocker is not None:
            if allow_hostile_stop and blocker.kind == "monster":
                return False
            return False
        return True

    path = astar(start, target, walkable, max_nodes=3000, diagonal=True)
    if path is None:
        # Adjacent to a visible monster: walk toward it, then bump.
        for nb in target.neighbors(diagonal=True):
            if walkable(nb):
                path = astar(start, nb, walkable, max_nodes=3000, diagonal=True)
                if path:
                    path.append(target)
                    break
    return path or []


def nearest_hostile(state, origin: Point | None = None) -> Point | None:
    player = state.player_or_none
    if player is None:
        return None
    origin = origin or Point(player.x, player.y)
    best: tuple[int, int, Point] | None = None
    for monster in state.monsters():
        if not monster.alive:
            continue
        d = abs(monster.x - origin.x) + abs(monster.y - origin.y)
        if not state.map.is_visible((monster.x, monster.y)):
            continue
        if best is None or (d, monster.eid) < (best[0], best[1]):
            best = (d, monster.eid, Point(monster.x, monster.y))
    return best[2] if best else None
