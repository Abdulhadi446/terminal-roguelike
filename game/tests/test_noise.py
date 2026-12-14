"""Tests for noise system: emission, wake, hearing, alert propagation."""
import pytest

from game.core.state import GameState
from game.core.geom import Point
from game.core.ecs import Entity
from game.world.map import GameMap
from game.world.tile import TileType
from game.entities.factory import blank_state
from game.systems.noise import emit_noise, wake_around, heard, propagate_alert
from game.entities.components import AI, Stats, Actor, StatusSet, Resistances, Passives


def _setup_state(seed=12345):
    state = blank_state(seed, width=20, height=10, depth=1)
    for y in range(10):
        for x in range(20):
            state.map.tiles[y * 20 + x] = TileType.FLOOR
    return state


def _make_monster(state, x, y, hearing=10, ai_state="sleeping"):
    stats = Stats(max_hp=20, hp=20)
    actor = Actor(energy=100)
    ai = AI(behavior="melee", state=ai_state, hearing=hearing)
    monster = Entity(
        eid=state.new_eid(), kind="monster", name="rat", glyph="r", color="#ff5f5f",
        components={
            "Stats": stats,
            "Actor": actor,
            "AI": ai,
            "StatusSet": StatusSet(),
            "Resistances": Resistances(),
            "Passives": Passives(),
        },
        tags={"monster"}, blocks=True, layer=3,
    )
    state.place(monster, (x, y))
    return monster


def test_emit_noise_wakes_sleeping():
    state = _setup_state(1)
    monster = _make_monster(state, 5, 5)
    monster.components["AI"].state = "sleeping"
    monster.components["AI"].awake = False

    emit_noise(state, (5, 5), radius=3)

    assert monster.components["AI"].state == "idle"
    assert monster.components["AI"].awake is True


def test_emit_noise_sets_last_known():
    state = _setup_state(2)
    monster = _make_monster(state, 10, 5)
    monster.components["AI"].state = "idle"

    emit_noise(state, (5, 5), radius=10)

    assert monster.components["AI"].last_known == (5, 5)
    assert monster.components["AI"].alert > 0


def test_emit_noise_respects_radius():
    state = _setup_state(3)
    monster = _make_monster(state, 15, 5)
    monster.components["AI"].state = "sleeping"

    emit_noise(state, (5, 5), radius=5)

    assert monster.components["AI"].state == "sleeping"


def test_emit_noise_ignores_source():
    state = _setup_state(4)
    monster = _make_monster(state, 5, 5)
    monster.components["AI"].state = "sleeping"

    emit_noise(state, (5, 5), radius=3, source=monster)

    assert monster.components["AI"].state == "sleeping"


def test_wake_around_wakes_all_in_radius():
    state = _setup_state(5)
    m1 = _make_monster(state, 4, 5)
    m1.components["AI"].state = "sleeping"

    m2 = _make_monster(state, 6, 5)
    m2.components["AI"].state = "sleeping"

    m3 = _make_monster(state, 10, 5)
    m3.components["AI"].state = "sleeping"

    wake_around(state, (5, 5), radius=2)

    assert m1.components["AI"].state == "idle"
    assert m2.components["AI"].state == "idle"
    assert m3.components["AI"].state == "sleeping"


def test_heard_returns_true_when_in_range():
    state = _setup_state(6)
    monster = _make_monster(state, 5, 5, hearing=10)

    result = heard(state, monster, (8, 5), loudness=1)
    assert result is True
    assert monster.components["AI"].last_known == (8, 5)


def test_heard_returns_false_when_out_of_range():
    state = _setup_state(7)
    monster = _make_monster(state, 5, 5, hearing=5)

    result = heard(state, monster, (15, 5), loudness=1)
    assert result is False


def test_heard_wakes_sleeping():
    state = _setup_state(8)
    monster = _make_monster(state, 5, 5, hearing=10, ai_state="sleeping")

    heard(state, monster, (8, 5), loudness=1)
    assert monster.components["AI"].state == "idle"
    assert monster.components["AI"].awake is True


def test_heard_updates_alert():
    state = _setup_state(9)
    monster = _make_monster(state, 5, 5, hearing=10)
    monster.components["AI"].alert = 0

    heard(state, monster, (8, 5), loudness=5)
    assert monster.components["AI"].alert == 5


def test_heard_respects_line_of_sight():
    state = _setup_state(10)
    monster = _make_monster(state, 5, 5, hearing=10)

    for y in range(10):
        state.map.tiles[y * 20 + 7] = TileType.WALL

    result = heard(state, monster, (8, 5), loudness=2)
    assert result is False


def test_propagate_alert_to_pack_members():
    state = _setup_state(11)
    pack_id = 100

    source = _make_monster(state, 5, 5, ai_state="hunting")
    source.components["AI"].behavior = "pack"
    source.components["AI"].target_id = 999
    source.components["AI"].last_known = (10, 5)
    source.components["AI"].alert = 10
    source.components["AI"].pack_id = pack_id

    member = _make_monster(state, 8, 8, ai_state="idle")
    member.components["AI"].behavior = "pack"
    member.components["AI"].pack_id = pack_id

    non_member = _make_monster(state, 6, 6, ai_state="idle")
    non_member.components["AI"].behavior = "pack"
    non_member.components["AI"].pack_id = 999

    propagate_alert(state, source, radius=10)

    assert member.components["AI"].state == "hunting"
    assert member.components["AI"].target_id == 999
    assert member.components["AI"].last_known == (10, 5)
    assert member.components["AI"].alert == 10

    assert non_member.components["AI"].state == "idle"


def test_propagate_alert_respects_radius():
    state = _setup_state(12)
    pack_id = 100

    source = _make_monster(state, 5, 5, ai_state="hunting")
    source.components["AI"].behavior = "pack"
    source.components["AI"].alert = 10
    source.components["AI"].pack_id = pack_id

    member = _make_monster(state, 15, 15, ai_state="idle")
    member.components["AI"].behavior = "pack"
    member.components["AI"].pack_id = pack_id

    propagate_alert(state, source, radius=5)

    assert member.components["AI"].state == "idle"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])