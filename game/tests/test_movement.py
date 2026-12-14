"""Tests for movement system: passable checks, blockers, doors, corner cutting, water/lava."""
import pytest

from game.core.state import GameState
from game.core.geom import Point
from game.core.ecs import Entity
from game.world.map import GameMap
from game.world.tile import TileType, TileDef, TILE_DEFS
from game.entities.factory import blank_state, make_player
from game.systems.movement import (
    passable, step, move_or_attack, try_player_move, open_door
)
from game.entities.components import Item, Inventory, Stats, Actor, StatusSet, Resistances, Passives, Equipment, AI
from game.systems.turn import can_player_act


def _setup_state(seed=12345):
    state = blank_state(seed, width=20, height=10, depth=1)
    for y in range(10):
        for x in range(20):
            state.map.tiles[y * 20 + x] = TileType.FLOOR
    return state


def _make_monster(state, x, y, hp=20, blocks=True):
    stats = Stats(max_hp=hp, hp=hp)
    actor = Actor(energy=100)
    monster = Entity(
        eid=state.new_eid(), kind="monster", name="rat", glyph="r", color="#ff5f5f",
        components={
            "Stats": stats,
            "Actor": actor,
            "StatusSet": StatusSet(),
            "Resistances": Resistances(),
            "Passives": Passives(),
            "AI": AI(behavior="melee", state="hunting"),
        },
        tags={"monster"}, blocks=blocks, layer=3,
    )
    state.place(monster, (x, y))
    return monster


def _make_feature(state, x, y, blocks=False, name="chest"):
    from game.entities.components import Feature
    feat = Entity(
        eid=state.new_eid(), kind="feature", name=name, glyph="=", color="#e0b45c",
        components={"Feature": Feature(kind=name)},
        tags={"feature"}, blocks=blocks, layer=2,
    )
    state.place(feat, (x, y))
    return feat


def test_passable_floor():
    state = _setup_state(1)
    assert passable(state, (5, 5))
    assert passable(state, (0, 0))
    assert passable(state, (19, 9))


def test_passable_wall():
    state = _setup_state(2)
    state.map.tiles[5 * 20 + 5] = TileType.WALL
    assert not passable(state, (5, 5))


def test_passable_out_of_bounds():
    state = _setup_state(3)
    assert not passable(state, (-1, 0))
    assert not passable(state, (20, 0))
    assert not passable(state, (0, -1))
    assert not passable(state, (0, 10))


def test_passable_blocking_entity():
    state = _setup_state(4)
    monster = _make_monster(state, 5, 5)

    assert not passable(state, (5, 5))
    assert passable(state, (5, 5), ignore=monster)


def test_passable_closed_door():
    state = _setup_state(5)
    state.map.tiles[5 * 20 + 5] = TileType.DOOR_CLOSED
    assert not passable(state, (5, 5))
    assert passable(state, (5, 5), allow_doors=True)


def test_passable_locked_door():
    state = _setup_state(6)
    state.map.tiles[5 * 20 + 5] = TileType.DOOR_LOCKED
    assert not passable(state, (5, 5))
    assert passable(state, (5, 5), allow_doors=True)


def test_passable_open_door():
    state = _setup_state(7)
    state.map.tiles[5 * 20 + 5] = TileType.DOOR_OPEN
    assert passable(state, (5, 5))


def test_passable_water():
    state = _setup_state(8)
    state.map.tiles[5 * 20 + 5] = TileType.WATER
    assert passable(state, (5, 5))


def test_passable_deep_water():
    state = _setup_state(9)
    state.map.tiles[5 * 20 + 5] = TileType.DEEP_WATER
    assert passable(state, (5, 5))


def test_passable_lava_not_walkable():
    state = _setup_state(10)
    state.map.tiles[5 * 20 + 5] = TileType.LAVA
    assert not passable(state, (5, 5))


def test_passable_chasm_not_walkable():
    state = _setup_state(11)
    state.map.tiles[5 * 20 + 5] = TileType.CHASM
    assert not passable(state, (5, 5))


def test_step_moves_entity():
    state = _setup_state(12)
    monster = _make_monster(state, 5, 5)

    assert step(state, monster, (6, 5))
    assert monster.x == 6
    assert monster.y == 5


def test_step_fails_into_wall():
    state = _setup_state(13)
    monster = _make_monster(state, 5, 5)
    state.map.tiles[5 * 20 + 6] = TileType.WALL  # Position (6, 5)

    assert not step(state, monster, (6, 5))
    assert monster.x == 5


def test_step_fails_into_blocking_entity():
    state = _setup_state(14)
    monster1 = _make_monster(state, 5, 5)
    monster2 = _make_monster(state, 6, 5)

    assert not step(state, monster1, (6, 5))
    assert monster1.x == 5


def test_move_or_attack_attacks_monster():
    state = _setup_state(15)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))

    monster = _make_monster(state, 6, 5, hp=20)
    monster.components["Stats"].max_hp = 20
    monster.components["Stats"].hp = 20

    result = move_or_attack(state, player, (6, 5))
    assert result == "attacked"
    assert player.x == 5
    assert monster.components["Stats"].hp < 20


def test_move_or_attack_opens_closed_door():
    state = _setup_state(16)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    state.map.tiles[5 * 20 + 6] = TileType.DOOR_CLOSED  # Position (6, 5)

    result = move_or_attack(state, player, (6, 5))
    assert result == "opened"
    assert state.map.tile_at((6, 5)) == TileType.DOOR_OPEN
    assert player.x == 5


def test_move_or_attack_locked_door_no_key():
    state = _setup_state(17)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    state.map.tiles[5 * 20 + 6] = TileType.DOOR_LOCKED  # Position (6, 5)

    result = move_or_attack(state, player, (6, 5))
    assert result == "blocked"
    assert state.map.tile_at((6, 5)) == TileType.DOOR_LOCKED


def test_move_or_attack_locked_door_with_iron_key():
    state = _setup_state(18)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    state.map.tiles[5 * 20 + 6] = TileType.DOOR_LOCKED  # Position (6, 5)

    key = Entity(
        eid=state.new_eid(), kind="item", name="Iron Key", glyph="!", color="#c9a227",
        components={
            "Item": Item(
                base_id="iron_key", category="key", identified=True,
                tags={"iron", "key", "item"},
            )
        },
        tags={"item", "key"}, blocks=False, layer=0,
    )
    state.add_entity(key)
    player.components["Inventory"].items.append(key.eid)
    state.stash(key)

    result = move_or_attack(state, player, (6, 5))
    assert result == "opened"
    assert state.map.tile_at((6, 5)) == TileType.DOOR_OPEN


def test_move_or_attack_locked_door_with_bone_key():
    state = _setup_state(19)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    state.map.tiles[5 * 20 + 6] = TileType.DOOR_LOCKED  # Position (6, 5)

    key = Entity(
        eid=state.new_eid(), kind="item", name="Bone Key", glyph="!", color="#c9a227",
        components={
            "Item": Item(
                base_id="bone_key", category="key", identified=True,
                tags={"bone", "key", "item"},
            )
        },
        tags={"item", "key"}, blocks=False, layer=0,
    )
    state.add_entity(key)
    player.components["Inventory"].items.append(key.eid)
    state.stash(key)

    result = move_or_attack(state, player, (6, 5))
    assert result == "opened"


def test_move_or_attack_moves_into_empty():
    state = _setup_state(20)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))

    result = move_or_attack(state, player, (6, 5))
    assert result == "moved"
    assert player.x == 6
    assert player.y == 5


def test_try_player_move_rejects_when_cannot_act():
    state = _setup_state(21)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 0

    assert not try_player_move(state, 1, 0)
    assert player.x == 5


def test_try_player_move_allows_when_can_act():
    state = _setup_state(22)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100

    assert try_player_move(state, 1, 0)
    assert player.x == 6


def test_try_player_move_corner_cutting_blocked():
    state = _setup_state(23)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100

    state.map.tiles[6 * 20 + 5] = TileType.WALL
    state.map.tiles[5 * 20 + 6] = TileType.WALL

    assert not try_player_move(state, 1, 1)
    assert player.x == 5
    assert player.y == 5


def test_try_player_move_diagonal_allowed_when_orthogonals_open():
    state = _setup_state(24)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100

    assert try_player_move(state, 1, 1)
    assert player.x == 6
    assert player.y == 6


def test_open_door_opens_closed():
    state = _setup_state(25)
    state.map.tiles[5 * 20 + 5] = TileType.DOOR_CLOSED

    assert open_door(state, (5, 5))
    assert state.map.tile_at((5, 5)) == TileType.DOOR_OPEN


def test_open_door_opens_locked():
    state = _setup_state(26)
    state.map.tiles[5 * 20 + 5] = TileType.DOOR_LOCKED

    assert open_door(state, (5, 5))
    assert state.map.tile_at((5, 5)) == TileType.DOOR_OPEN


def test_open_door_fails_on_open_door():
    state = _setup_state(27)
    state.map.tiles[5 * 20 + 5] = TileType.DOOR_OPEN

    assert not open_door(state, (5, 5))


def test_open_door_fails_on_non_door():
    state = _setup_state(28)
    state.map.tiles[5 * 20 + 5] = TileType.FLOOR

    assert not open_door(state, (5, 5))


def test_move_or_attack_blocked_by_feature():
    state = _setup_state(29)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))

    chest = _make_feature(state, 6, 5, blocks=True)

    result = move_or_attack(state, player, (6, 5))
    assert result == "blocked"
    assert player.x == 5


def test_passable_secret_door():
    state = _setup_state(30)
    state.map.tiles[5 * 20 + 5] = TileType.SECRET_DOOR
    assert not passable(state, (5, 5))


if __name__ == "__main__":
    pytest.main([__file__, "-v"])