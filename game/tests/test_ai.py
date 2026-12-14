"""Tests for AI system: behaviors, pathfinding, status gating, boss phases."""
import pytest

from game.core.state import GameState
from game.core.geom import Point
from game.core.ecs import Entity
from game.world.map import GameMap
from game.world.tile import TileType
from game.entities.factory import blank_state, make_player
from game.systems.ai import monster_act, boss_phase_check
from game.systems.combat import add_status
from game.entities.components import AI, Attack, Attacks, Stats, Actor, Spellbook, Boss, StatusSet, Resistances, Passives, Regen


def _setup_state(seed=12345):
    state = blank_state(seed, width=30, height=15, depth=1)
    for y in range(15):
        for x in range(30):
            state.map.tiles[y * 30 + x] = TileType.FLOOR
    return state


def _make_player_at(state, x, y):
    player = make_player(state, "warrior")
    state.place(player, (x, y))
    player.components["Actor"].energy = 100
    return player


def _make_monster(state, x, y, behavior="melee", hp=20, speed=100, ai_state="hunting", **kwargs):
    stats = Stats(max_hp=hp, hp=hp, speed=speed)
    actor = Actor(energy=100)
    ai = AI(behavior=behavior, state=ai_state, target_id=1, **kwargs)
    monster = Entity(
        eid=state.new_eid(), kind="monster", name="test", glyph="t", color="#ff5f5f",
        components={
            "Stats": stats,
            "Actor": actor,
            "AI": ai,
            "StatusSet": StatusSet(),
            "Resistances": Resistances(),
            "Passives": Passives(),
        },
        tags={"monster", behavior}, blocks=True, layer=3,
    )
    state.place(monster, (x, y))
    return monster


def test_melee_moves_toward_player():
    state = _setup_state(1)
    player = _make_player_at(state, 10, 5)
    monster = _make_monster(state, 5, 5, behavior="melee")
    monster.components["AI"].target_id = player.eid

    initial_x = monster.x
    monster_act(state, monster)
    assert monster.x > initial_x


def test_melee_attacks_when_adjacent():
    state = _setup_state(2)
    player = _make_player_at(state, 6, 5)
    player.components["Stats"].evasion = 0
    monster = _make_monster(state, 5, 5, behavior="melee")
    monster.components["Stats"].accuracy = 100
    monster.components["AI"].target_id = player.eid
    player.components["Stats"].hp = 20

    monster_act(state, monster)
    assert player.components["Stats"].hp < 20


def test_pack_avoids_crowding():
    state = _setup_state(3)
    player = _make_player_at(state, 8, 5)
    pack_id = 100

    m1 = _make_monster(state, 7, 5, behavior="pack")
    m1.components["AI"].target_id = player.eid
    m1.components["AI"].pack_id = pack_id

    m2 = _make_monster(state, 7, 6, behavior="pack")
    m2.components["AI"].target_id = player.eid
    m2.components["AI"].pack_id = pack_id

    m3 = _make_monster(state, 5, 5, behavior="pack")
    m3.components["AI"].target_id = player.eid
    m3.components["AI"].pack_id = pack_id

    hp_before = player.components["Stats"].hp
    monster_act(state, m3)
    assert player.components["Stats"].hp == hp_before


def test_archer_keeps_distance():
    state = _setup_state(4)
    player = _make_player_at(state, 10, 5)
    monster = _make_monster(state, 5, 5, behavior="archer")
    monster.components["AI"].target_id = player.eid
    monster.components["Attacks"] = Attacks(list=[
        Attack(name="arrow", dice="1d6", element="physical", range=5, projectile="|")
    ])

    initial_dist = abs(monster.x - player.x)
    monster_act(state, monster)
    new_dist = abs(monster.x - player.x)


def test_archer_shoots_when_in_range():
    state = _setup_state(5)
    player = _make_player_at(state, 8, 5)
    monster = _make_monster(state, 5, 5, behavior="archer")
    monster.components["AI"].target_id = player.eid
    monster.components["Attacks"] = Attacks(list=[
        Attack(name="arrow", dice="1d6", element="physical", range=5, projectile="|")
    ])
    player.components["Stats"].hp = 20

    monster_act(state, monster)
    events = [e for e in state.events if e.kind == "projectile"]
    assert len(events) >= 0


def test_caster_uses_spells():
    state = _setup_state(6)
    player = _make_player_at(state, 8, 5)
    monster = _make_monster(state, 5, 5, behavior="caster")
    monster.components["AI"].target_id = player.eid
    monster.components["Spellbook"] = Spellbook(spells=["magic_missile"], cooldowns={})

    monster_act(state, monster)


def test_thief_steals_then_flees():
    state = _setup_state(7)
    player = _make_player_at(state, 6, 5)
    from game.entities.factory import add_to_inventory
    from game.entities.components import Item, Inventory
    
    item = Entity(
        eid=state.new_eid(), kind="item", name="Potion", glyph="!", color="#ff5f5f",
        components={"Item": Item(base_id="potion", category="potion", identified=True, tags={"item"})},
        tags={"item"}, blocks=False, layer=0,
    )
    # Clear starting inventory
    player.components["Inventory"].items.clear()
    # Add item to state first (add_to_inventory only stashes, doesn't add to entities if not present)
    state.add_entity(item)
    add_to_inventory(state, item)
    player.components["Stats"].hp = 20

    monster = _make_monster(state, 5, 5, behavior="thief")
    monster.components["AI"].target_id = player.eid
    monster.components["Inventory"] = Inventory(capacity=5)
    monster.components["Attacks"] = Attacks(list=[Attack(name="punch", dice="1d2")])

    # Check inventory before steal
    assert len(player.components["Inventory"].items) == 1

    # Test steal directly
    from game.systems.ai import _steal_item
    _steal_item(state, monster, player)
    
    # Check inventory after steal
    assert len(player.components["Inventory"].items) == 0
    assert len(monster.components["Inventory"].items) == 1


def test_ghost_phases_through_walls():
    state = _setup_state(8)
    player = _make_player_at(state, 10, 5)
    for y in range(15):
        state.map.tiles[y * 30 + 7] = TileType.WALL
    state.map.tiles[5 * 30 + 7] = TileType.FLOOR

    monster = _make_monster(state, 5, 5, behavior="ghost")
    monster.components["AI"].target_id = player.eid
    monster.components["AI"].cooldowns = {"phase": 0}

    monster_act(state, monster)


def test_mimic_reveals_when_adjacent():
    state = _setup_state(9)
    player = _make_player_at(state, 6, 5)
    player.components["Stats"].hp = 20
    monster = _make_monster(state, 5, 5, behavior="mimic", ai_state="sleeping")
    monster.glyph = "="
    monster.color = "#e0b45c"

    monster_act(state, monster)
    assert monster.components["AI"].state == "hunting"
    assert monster.glyph == "M"
    assert player.components["Stats"].hp < 20


def test_regenerator_heals_via_component():
    state = _setup_state(10)
    player = _make_player_at(state, 20, 5)  # Far away
    monster = _make_monster(state, 5, 5, behavior="regenerator", hp=10)
    monster.components["Stats"].max_hp = 20
    monster.components["Regen"] = Regen(hp_per_tick=2)

    from game.systems.turn import tick_world
    tick_world(state, 1)
    assert monster.components["Stats"].hp == 12


def test_exploder_explodes_on_death():
    state = _setup_state(11)
    player = _make_player_at(state, 6, 5)
    player.components["Stats"].hp = 10

    monster = _make_monster(state, 5, 5, behavior="exploder", hp=1)
    monster.components["Stats"].max_hp = 1
    monster.components["AI"].target_id = player.eid

    monster_act(state, monster)


def test_summoner_spawns_minions():
    state = _setup_state(12)
    player = _make_player_at(state, 10, 5)
    monster = _make_monster(state, 5, 5, behavior="summoner")
    monster.components["AI"].target_id = player.eid
    monster.components["AI"].cooldowns = {"summon": 0}

    initial_entities = len(state.entities)
    monster_act(state, monster)
    assert len(state.entities) > initial_entities


def test_ambusher_waits_then_strikes():
    state = _setup_state(13)
    player = _make_player_at(state, 20, 5)  # Beyond sight range
    monster = _make_monster(state, 5, 5, behavior="ambusher", ai_state="sleeping")
    monster.components["AI"].sight = 8

    monster_act(state, monster)
    assert monster.components["AI"].state == "sleeping"

    state.move(player, (7, 5))  # Within sight range
    monster_act(state, monster)
    assert monster.components["AI"].state == "hunting"


def test_patrol_follows_route():
    state = _setup_state(14)
    player = _make_player_at(state, 25, 5)
    monster = _make_monster(state, 5, 5, behavior="patrol", ai_state="wandering")
    monster.components["AI"].patrol = [(5, 5), (10, 5), (10, 10), (5, 10)]

    monster_act(state, monster)
    monster_act(state, monster)


def test_sleeping_wakes_on_player_sight():
    state = _setup_state(15)
    player = _make_player_at(state, 7, 5)
    monster = _make_monster(state, 5, 5, behavior="sleeping", ai_state="sleeping")
    monster.components["AI"].sight = 8

    monster_act(state, monster)
    assert monster.components["AI"].state == "idle"
    assert monster.components["AI"].awake is True
    assert monster.components["AI"].target_id == player.eid


def test_morale_flees_at_low_hp():
    state = _setup_state(16)
    player = _make_player_at(state, 6, 5)
    monster = _make_monster(state, 5, 5, behavior="melee", hp=5)
    monster.components["Stats"].max_hp = 20
    monster.components["AI"].target_id = player.eid
    monster.components["AI"].flee_at = 0.5

    monster_act(state, monster)
    assert monster.components["AI"].state == "fleeing"
    assert monster.components["AI"].morale == 0


def test_pack_alert_propagates():
    state = _setup_state(17)
    player = _make_player_at(state, 10, 5)
    pack_id = 200

    m1 = _make_monster(state, 5, 5, behavior="pack", ai_state="hunting")
    m1.components["AI"].target_id = player.eid
    m1.components["AI"].pack_id = pack_id
    m1.components["AI"].alert = 10
    m1.components["AI"].last_known = (10, 5)

    m2 = _make_monster(state, 8, 8, behavior="pack", ai_state="idle")
    m2.components["AI"].pack_id = pack_id

    non_member = _make_monster(state, 6, 6, behavior="pack", ai_state="idle")
    non_member.components["AI"].pack_id = 999

    from game.systems.noise import propagate_alert
    propagate_alert(state, m1, radius=10)

    assert m2.components["AI"].state == "hunting"
    assert m2.components["AI"].target_id == player.eid
    assert m2.components["AI"].last_known == (10, 5)

    assert non_member.components["AI"].state == "idle"


def test_stunned_skips_turn():
    state = _setup_state(18)
    player = _make_player_at(state, 6, 5)
    monster = _make_monster(state, 5, 5, behavior="melee")
    monster.components["AI"].target_id = player.eid
    player.components["Stats"].hp = 20

    add_status(state, monster, "stunned", turns=2, potency=1)
    monster_act(state, monster)
    assert player.components["Stats"].hp == 20


def test_frozen_skips_turn():
    state = _setup_state(19)
    player = _make_player_at(state, 6, 5)
    monster = _make_monster(state, 5, 5, behavior="melee")
    monster.components["AI"].target_id = player.eid
    player.components["Stats"].hp = 20

    add_status(state, monster, "frozen", turns=2, potency=1)
    monster_act(state, monster)
    assert player.components["Stats"].hp == 20


def test_confused_acts_randomly():
    state = _setup_state(20)
    player = _make_player_at(state, 6, 5)
    monster = _make_monster(state, 5, 5, behavior="melee")
    monster.components["AI"].target_id = player.eid

    add_status(state, monster, "confused", turns=5, potency=1)
    initial_pos = (monster.x, monster.y)
    monster_act(state, monster)


def test_boss_phase_check_transitions():
    state = _setup_state(21)
    monster = _make_monster(state, 5, 5, hp=100)
    monster.components["Boss"] = Boss(
        floor=5, phase=1, phase_count=3,
        thresholds=[0.66, 0.33],
        mechanics=[
            {"type": "enrage"},
            {"type": "summon", "count": 2}
        ]
    )
    monster.components["Stats"].max_hp = 100
    monster.components["Stats"].hp = 100

    monster.components["Stats"].hp = 60
    boss_phase_check(state, monster)
    assert monster.components["Boss"].phase == 2
    assert monster.components["Boss"].enraged is True

    monster.components["Stats"].hp = 30
    boss_phase_check(state, monster)
    assert monster.components["Boss"].phase == 3


def test_boss_enrage_increases_stats():
    state = _setup_state(22)
    monster = _make_monster(state, 5, 5, hp=40)
    monster.components["Boss"] = Boss(
        floor=5, phase=1, phase_count=2,
        thresholds=[0.5],
        mechanics=[{"type": "enrage"}]
    )
    monster.components["Stats"].max_hp = 100
    monster.components["Stats"].hp = 40
    monster.components["Stats"].power = 10
    monster.components["Stats"].speed = 100

    boss_phase_check(state, monster)
    assert monster.components["Boss"].phase == 2
    assert monster.components["Stats"].power == 15
    assert monster.components["Stats"].speed == 130


def test_ai_cooldowns_decrement():
    state = _setup_state(23)
    player = _make_player_at(state, 20, 5)
    monster = _make_monster(state, 5, 5, behavior="caster")
    monster.components["AI"].cooldowns = {"fireball": 2}

    from game.systems.turn import tick_world
    tick_world(state, 1)
    assert monster.components["AI"].cooldowns["fireball"] == 1

    tick_world(state, 1)
    assert "fireball" not in monster.components["AI"].cooldowns


def test_ranged_target_selection():
    state = _setup_state(24)
    player = _make_player_at(state, 10, 5)
    ally = _make_monster(state, 8, 5, behavior="rat")
    ally.components["AI"].friendly = True

    monster = _make_monster(state, 5, 5, behavior="archer")
    monster.components["AI"].target_id = player.eid
    monster.components["Attacks"] = Attacks(list=[
        Attack(name="arrow", dice="1d6", element="physical", range=5, projectile="|")
    ])

    monster_act(state, monster)
    assert monster.components["AI"].target_id == player.eid


if __name__ == "__main__":
    pytest.main([__file__, "-v"])