"""Tests for status system: application, removal, ticking, curing, interactions."""
import pytest

from game.core.state import GameState
from game.core.geom import Point
from game.core.ecs import Entity
from game.world.map import GameMap
from game.world.tile import TileType
from game.entities.factory import blank_state
from game.systems.status import (
    add_status, remove_status, has_status, status_potency,
    tick_statuses, cure_statuses
)
from game.entities.components import Stats, StatusSet, Actor, Resistances, Passives
from game.core.data import VALID_STATUSES


def _setup_state(seed=12345):
    state = blank_state(seed, width=20, height=10, depth=1)
    for y in range(10):
        for x in range(20):
            state.map.tiles[y * 20 + x] = TileType.FLOOR
    return state


def _make_monster(state, x, y, hp=30):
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
        },
        tags={"monster"}, blocks=True, layer=3,
    )
    state.place(monster, (x, y))
    return monster


def test_valid_statuses_constant():
    expected = {
        "poison", "burning", "frozen", "stunned", "bleeding", "haste", "slow",
        "invisible", "confused", "blessed", "cursed", "wet", "chilled", "blind",
        "silenced", "weakened", "fortified", "shielded", "might", "regenerating",
    }
    assert VALID_STATUSES == expected


def test_add_status_new():
    state = _setup_state(1)
    monster = _make_monster(state, 5, 5)

    assert add_status(state, monster, "poison", turns=3, potency=2)
    assert has_status(monster, "poison")
    assert status_potency(monster, "poison") == 2


def test_add_status_refresh():
    state = _setup_state(2)
    monster = _make_monster(state, 5, 5)

    add_status(state, monster, "burning", turns=2, potency=1)
    add_status(state, monster, "burning", turns=5, potency=3)

    assert has_status(monster, "burning")
    assert status_potency(monster, "burning") == 3


def test_add_status_invalid_kind():
    state = _setup_state(3)
    monster = _make_monster(state, 5, 5)

    assert not add_status(state, monster, "not_a_real_status", turns=3, potency=1)
    assert not has_status(monster, "not_a_real_status")


def test_add_status_dead_entity():
    state = _setup_state(4)
    monster = _make_monster(state, 5, 5)
    monster.alive = False

    assert not add_status(state, monster, "poison", turns=3, potency=1)
    assert not has_status(monster, "poison")


def test_remove_status():
    state = _setup_state(5)
    monster = _make_monster(state, 5, 5)

    add_status(state, monster, "stunned", turns=5, potency=1)
    assert has_status(monster, "stunned")

    assert remove_status(state, monster, "stunned")
    assert not has_status(monster, "stunned")
    assert not remove_status(state, monster, "stunned")


def test_has_status():
    state = _setup_state(6)
    monster = _make_monster(state, 5, 5)

    assert not has_status(monster, "invisible")
    add_status(state, monster, "invisible", turns=10, potency=1)
    assert has_status(monster, "invisible")


def test_status_potency():
    state = _setup_state(7)
    monster = _make_monster(state, 5, 5)

    assert status_potency(monster, "might") == 0
    add_status(state, monster, "might", turns=5, potency=2)
    assert status_potency(monster, "might") == 2


def test_tick_statuses_decrements_duration():
    state = _setup_state(8)
    monster = _make_monster(state, 5, 5, hp=30)

    add_status(state, monster, "blessed", turns=3, potency=1)

    tick_statuses(state, monster)
    assert has_status(monster, "blessed")

    tick_statuses(state, monster)
    assert has_status(monster, "blessed")

    tick_statuses(state, monster)
    assert not has_status(monster, "blessed")


def test_tick_statuses_dot_damage():
    state = _setup_state(9)
    monster = _make_monster(state, 5, 5, hp=50)

    add_status(state, monster, "poison", turns=5, potency=2)
    hp_before = monster.components["Stats"].hp
    tick_statuses(state, monster)
    hp_after = monster.components["Stats"].hp
    assert hp_after == hp_before - 2


def test_tick_statuses_regenerating():
    state = _setup_state(10)
    monster = _make_monster(state, 5, 5, hp=30)
    monster.components["Stats"].max_hp = 50

    add_status(state, monster, "regenerating", turns=5, potency=2)
    hp_before = monster.components["Stats"].hp
    tick_statuses(state, monster)
    hp_after = monster.components["Stats"].hp
    assert hp_after == hp_before + 4


def test_tick_statuses_frozen_stunned_skip():
    state = _setup_state(11)
    monster = _make_monster(state, 5, 5, hp=50)

    add_status(state, monster, "frozen", turns=2, potency=1)
    hp_before = monster.components["Stats"].hp
    tick_statuses(state, monster)
    hp_after = monster.components["Stats"].hp
    assert hp_after == hp_before

    add_status(state, monster, "stunned", turns=2, potency=1)
    hp_before = monster.components["Stats"].hp
    tick_statuses(state, monster)
    hp_after = monster.components["Stats"].hp
    assert hp_after == hp_before


def test_wet_chilled_interaction_creates_frozen():
    state = _setup_state(12)
    monster = _make_monster(state, 5, 5)

    add_status(state, monster, "wet", turns=5, potency=1)
    add_status(state, monster, "chilled", turns=5, potency=1)

    tick_statuses(state, monster)

    assert has_status(monster, "frozen")
    assert not has_status(monster, "chilled")
    assert has_status(monster, "wet")


def test_wet_frozen_interaction():
    state = _setup_state(13)
    monster = _make_monster(state, 5, 5)

    add_status(state, monster, "wet", turns=5, potency=1)
    add_status(state, monster, "frozen", turns=5, potency=2)

    tick_statuses(state, monster)

    assert has_status(monster, "frozen")
    assert has_status(monster, "wet")
    assert status_potency(monster, "frozen") == 2


def test_wet_removes_burning():
    state = _setup_state(14)
    monster = _make_monster(state, 5, 5)

    add_status(state, monster, "burning", turns=5, potency=3)
    add_status(state, monster, "wet", turns=5, potency=1)

    tick_statuses(state, monster)

    assert not has_status(monster, "burning")
    assert has_status(monster, "wet")


def test_cure_statuses_set():
    state = _setup_state(15)
    monster = _make_monster(state, 5, 5)

    add_status(state, monster, "poison", turns=5, potency=1)
    add_status(state, monster, "burning", turns=5, potency=1)
    add_status(state, monster, "bleeding", turns=5, potency=1)
    add_status(state, monster, "stunned", turns=5, potency=1)

    cured = cure_statuses(state, monster, {"poison", "burning", "bleeding"})
    assert cured == 3
    assert not has_status(monster, "poison")
    assert not has_status(monster, "burning")
    assert not has_status(monster, "bleeding")
    assert has_status(monster, "stunned")


def test_cure_statuses_list():
    state = _setup_state(16)
    monster = _make_monster(state, 5, 5)

    add_status(state, monster, "cursed", turns=5, potency=1)
    add_status(state, monster, "weakened", turns=5, potency=1)

    cured = cure_statuses(state, monster, ["cursed", "weakened"])
    assert cured == 2
    assert not has_status(monster, "cursed")
    assert not has_status(monster, "weakened")


def test_cure_statuses_nonexistent():
    state = _setup_state(17)
    monster = _make_monster(state, 5, 5)

    cured = cure_statuses(state, monster, {"poison", "burning"})
    assert cured == 0


def test_status_emits_events():
    state = _setup_state(18)
    monster = _make_monster(state, 5, 5)

    add_status(state, monster, "haste", turns=5, potency=1)
    events = [e for e in state.events if e.kind == "status"]
    assert len(events) == 1
    assert events[0].data["status"] == "haste"
    assert events[0].data["applied"] is True

    remove_status(state, monster, "haste")
    events = [e for e in state.events if e.kind == "status"]
    assert len(events) == 2
    assert events[1].data["applied"] is False


def test_multiple_statuses_independent():
    state = _setup_state(19)
    monster = _make_monster(state, 5, 5, hp=50)
    monster.components["Stats"].max_hp = 100

    add_status(state, monster, "poison", turns=3, potency=1)
    add_status(state, monster, "regenerating", turns=3, potency=1)

    hp_before = monster.components["Stats"].hp
    tick_statuses(state, monster)
    hp_after = monster.components["Stats"].hp

    # Poison 1, regen 2 -> net +1 (50 -> 51)
    assert hp_after == hp_before + 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])