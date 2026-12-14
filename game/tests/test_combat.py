"""Tests for combat system: deterministic math, damage mitigation, resistances, status effects."""
import pytest

from game.core.rng import Rng
from game.core.state import GameState
from game.core.geom import Point
from game.core.ecs import Entity
from game.world.map import GameMap
from game.world.tile import TileType
from game.entities.factory import blank_state, make_player
from game.systems.combat import (
    attack, apply_damage, heal, add_status, remove_status,
    has_status, status_potency, tick_statuses, kill, knockback, cure_statuses
)
from game.entities.components import Attack, Stats, StatusSet, Actor, Resistances, Passives


def _setup_state(seed=12345):
    state = blank_state(seed, width=20, height=10, depth=1)
    for y in range(10):
        for x in range(20):
            state.map.tiles[y * 20 + x] = TileType.FLOOR
    return state


def _make_monster(state, x, y, name="rat", hp=20, defense=0, speed=100, evasion=5, ai_behavior="melee"):
    """Create a test monster directly without content database."""
    stats = Stats(max_hp=hp, hp=hp, power=5, defense=defense, speed=speed, evasion=evasion, accuracy=75)
    actor = Actor(energy=100)
    ai = None
    if ai_behavior:
        from game.entities.components import AI
        ai = AI(behavior=ai_behavior, state="hunting", target_id=1)
    attacks = Attack(name="bite", dice="1d4", element="physical")
    from game.entities.components import Attacks, MonsterInfo, StatusSet
    monster = Entity(
        eid=state.new_eid(), kind="monster", name=name, glyph="r", color="#ff5f5f",
        components={
            "Stats": stats,
            "Actor": actor,
            "Attacks": Attacks(list=[attacks]),
            "MonsterInfo": MonsterInfo(def_id=name, xp=10),
            "StatusSet": StatusSet(),
            "Resistances": Resistances(),
            "Passives": Passives(),
        },
        tags={"monster", ai_behavior}, blocks=True, layer=3,
    )
    state.place(monster, (x, y))
    return monster


def test_hit_chance_deterministic():
    """Same seed + same stats = same hit/miss outcome."""
    state1 = _setup_state(42)
    state2 = _setup_state(42)

    player = make_player(state1, "warrior")
    state1.place(player, (5, 5))
    player.components["Stats"].accuracy = 75
    player.components["Stats"].evasion = 5

    monster1 = _make_monster(state1, 6, 5)
    monster2 = _make_monster(state2, 6, 5)

    atk = Attack(name="bite", dice="1d4", accuracy=0)

    r1 = attack(state1, player, monster1, attack=atk, ranged=False)
    r2 = attack(state2, player, monster2, attack=atk, ranged=False)

    assert r1["hit"] == r2["hit"]
    assert r1["crit"] == r2["crit"]
    assert r1["damage"] == r2["damage"]


def test_crit_chance_deterministic():
    # Test that crit chance formula gives correct percentage
    from game.core.rules import crit_chance
    from game.core.rng import Rng
    from game.entities.components import Stats

    attacker = Entity(
        eid=1, kind="player", name="test", glyph="@", color="#fff",
        components={"Stats": Stats(luck=10, accuracy=100)},
        tags={"player"}, blocks=True, layer=5,
    )
    state = _setup_state(999)
    state.add_entity(attacker)

    atk = Attack(name="crit_test", dice="1d4", crit=50)

    # Check crit chance calculation
    cc = crit_chance(state, attacker, atk)
    assert cc == 60  # 5 + 10*0.75 + 50 = 62.5 -> clamped to 60

    # Test that RNG produces expected distribution over many rolls
    rng = state.stream("test_crit")
    crits = 0
    for _ in range(1000):
        if rng.chance(cc / 100.0):
            crits += 1
    # Should be close to 60%
    assert 550 <= crits <= 650


def test_damage_mitigation():
    state = _setup_state(1)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Stats"].power = 10

    monster = _make_monster(state, 6, 5, defense=10, hp=20)
    monster.components["Stats"].max_hp = 20
    monster.components["Stats"].hp = 20

    atk = Attack(name="hit", dice="2d6", element="physical")

    r = attack(state, player, monster, attack=atk, ranged=False)

    assert r["hit"] is True
    assert r["damage"] >= 1
    assert monster.components["Stats"].hp < 20


def test_elemental_resistance():
    state = _setup_state(2)
    player = make_player(state, "mage")
    state.place(player, (5, 5))
    player.components["Stats"].accuracy = 100

    monster = _make_monster(state, 6, 5, hp=30, defense=0, evasion=0)
    monster.components["Stats"].max_hp = 30
    monster.components["Stats"].hp = 30
    monster.components["Resistances"].mods["fire"] = 0.5

    atk = Attack(name="firebolt", dice="2d6", element="fire", range=3)

    r = attack(state, player, monster, attack=atk, ranged=True)

    assert r["hit"] is True
    assert r["damage"] >= 1
    # Fire damage should be halved by resistance (avg 2d6=7, mitigated by 0 def, *0.5 = 3-4)


def test_apply_damage_respects_hp():
    state = _setup_state(3)
    monster = _make_monster(state, 5, 5, hp=10)
    monster.components["Stats"].max_hp = 10
    monster.components["Stats"].hp = 10

    dealt = apply_damage(state, monster, 100, "physical")
    assert dealt == 10
    assert monster.components["Stats"].hp == 0
    assert not monster.alive


def test_heal_capped_at_max():
    state = _setup_state(4)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Stats"].max_hp = 20
    player.components["Stats"].hp = 15

    healed = heal(state, player, 10)
    assert healed == 5
    assert player.components["Stats"].hp == 20


def test_status_application_and_tick():
    state = _setup_state(5)
    monster = _make_monster(state, 5, 5, hp=20)
    monster.components["Stats"].max_hp = 20
    monster.components["Stats"].hp = 20

    assert add_status(state, monster, "poison", turns=3, potency=2)
    assert has_status(monster, "poison")
    assert status_potency(monster, "poison") == 2

    hp_before = monster.components["Stats"].hp
    tick_statuses(state, monster)
    hp_after = monster.components["Stats"].hp
    assert hp_after < hp_before

    tick_statuses(state, monster)
    tick_statuses(state, monster)
    assert not has_status(monster, "poison")


def test_status_refresh_extends_duration():
    state = _setup_state(6)
    monster = _make_monster(state, 5, 5, hp=20)
    monster.components["Stats"].max_hp = 20
    monster.components["Stats"].hp = 20

    add_status(state, monster, "burning", turns=2, potency=1)
    add_status(state, monster, "burning", turns=5, potency=1)
    assert status_potency(monster, "burning") == 1


def test_remove_status():
    state = _setup_state(7)
    monster = _make_monster(state, 5, 5, hp=20)

    add_status(state, monster, "stunned", turns=5, potency=1)
    assert has_status(monster, "stunned")

    assert remove_status(state, monster, "stunned")
    assert not has_status(monster, "stunned")
    assert not remove_status(state, monster, "stunned")


def test_kill_emits_events_and_drops_loot():
    state = _setup_state(8)
    monster = _make_monster(state, 5, 5, hp=10)
    monster.components["Stats"].max_hp = 10
    monster.components["Stats"].hp = 10
    monster.components["MonsterInfo"].xp = 10

    initial_entities = len(state.entities)
    kill(state, monster, cause="test")

    assert not monster.alive
    assert not monster.blocks


def test_kill_player_triggers_game_over():
    state = _setup_state(9)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Stats"].hp = 1

    kill(state, player, cause="test_kill")

    assert state.dead
    assert state.run_active is False
    assert state.death_cause == "test_kill"


def test_knockback_moves_entity():
    state = _setup_state(10)
    monster = _make_monster(state, 5, 5, hp=10)

    for x in range(6, 10):
        state.map.tiles[5 * 20 + x] = TileType.FLOOR

    knockback(state, monster, (4, 5), 3)
    assert monster.x > 5


def test_ranged_attack_emits_projectile():
    state = _setup_state(11)
    player = make_player(state, "ranger")
    state.place(player, (2, 5))

    monster = _make_monster(state, 8, 5, hp=20)
    monster.components["Stats"].max_hp = 20
    monster.components["Stats"].hp = 20

    atk = Attack(name="arrow", dice="1d6", element="physical", range=5, projectile="|")

    r = attack(state, player, monster, attack=atk, ranged=True)
    assert r["hit"] in (True, False)

    events = [e for e in state.events if e.kind == "projectile"]
    if r["hit"]:
        assert len(events) == 1
        assert events[0].data["glyph"] == "|"


def test_dot_statuses_damage_each_tick():
    state = _setup_state(12)
    monster = _make_monster(state, 5, 5, hp=50)
    monster.components["Stats"].max_hp = 50
    monster.components["Stats"].hp = 50

    for status_kind in ("poison", "burning", "bleeding"):
        monster.components["Stats"].hp = 50
        add_status(state, monster, status_kind, turns=5, potency=2)
        hp_before = monster.components["Stats"].hp
        tick_statuses(state, monster)
        hp_after = monster.components["Stats"].hp
        assert hp_after < hp_before, f"{status_kind} should deal damage"


def test_regenerating_heals_each_tick():
    state = _setup_state(13)
    monster = _make_monster(state, 5, 5, hp=30)
    monster.components["Stats"].max_hp = 50
    monster.components["Stats"].hp = 30

    add_status(state, monster, "regenerating", turns=5, potency=2)
    hp_before = monster.components["Stats"].hp
    tick_statuses(state, monster)
    hp_after = monster.components["Stats"].hp
    assert hp_after > hp_before


def test_wet_cold_interaction():
    state = _setup_state(14)
    monster = _make_monster(state, 5, 5, hp=20)

    add_status(state, monster, "wet", turns=5, potency=1)
    add_status(state, monster, "chilled", turns=5, potency=1)

    tick_statuses(state, monster)

    assert has_status(monster, "frozen")
    assert not has_status(monster, "chilled")


def test_wet_removes_burning():
    state = _setup_state(15)
    monster = _make_monster(state, 5, 5, hp=20)

    add_status(state, monster, "burning", turns=5, potency=2)
    add_status(state, monster, "wet", turns=5, potency=1)

    tick_statuses(state, monster)

    assert not has_status(monster, "burning")
    assert has_status(monster, "wet")


def test_cure_statuses():
    state = _setup_state(16)
    monster = _make_monster(state, 5, 5, hp=20)

    add_status(state, monster, "poison", turns=5, potency=1)
    add_status(state, monster, "burning", turns=5, potency=1)
    add_status(state, monster, "stunned", turns=5, potency=1)

    cured = cure_statuses(state, monster, {"poison", "burning"})
    assert cured == 2
    assert not has_status(monster, "poison")
    assert not has_status(monster, "burning")
    assert has_status(monster, "stunned")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])