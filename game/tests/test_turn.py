"""Tests for turn/energy scheduler: ordering, player death stops, energy math."""
import pytest

from game.core.state import GameState
from game.core.geom import Point
from game.core.ecs import Entity
from game.world.map import GameMap
from game.world.tile import TileType
from game.entities.factory import blank_state, make_player
from game.systems.turn import advance_turn, tick_world, can_player_act
from game.systems.combat import kill
from game.entities.components import Actor, Stats, StatusSet, Resistances, Passives, AI, Regen


def _setup_state(seed=12345):
    state = blank_state(seed, width=20, height=10, depth=1)
    for y in range(10):
        for x in range(20):
            state.map.tiles[y * 20 + x] = TileType.FLOOR
    return state


def _make_monster(state, x, y, hp=20, speed=100, energy=100):
    stats = Stats(max_hp=hp, hp=hp, speed=speed)
    actor = Actor(energy=energy)
    monster = Entity(
        eid=state.new_eid(), kind="monster", name="rat", glyph="r", color="#ff5f5f",
        components={
            "Stats": stats,
            "Actor": actor,
            "AI": AI(behavior="melee", state="hunting", target_id=1),
            "StatusSet": StatusSet(),
            "Resistances": Resistances(),
            "Passives": Passives(),
        },
        tags={"monster"}, blocks=True, layer=3,
    )
    state.place(monster, (x, y))
    return monster


def test_player_starts_at_100_energy():
    state = _setup_state(1)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    actor = player.components.get("Actor")
    assert isinstance(actor, Actor)
    assert actor.energy == 100


def test_can_player_act_true_at_100():
    state = _setup_state(2)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    assert can_player_act(state) is True


def test_can_player_act_false_below_100():
    state = _setup_state(3)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 99
    assert can_player_act(state) is False


def test_can_player_act_false_when_dead():
    state = _setup_state(4)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    state.dead = True
    assert can_player_act(state) is False


def test_advance_turn_subtracts_cost():
    state = _setup_state(5)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100

    advance_turn(state, cost=100)
    assert player.components["Actor"].energy >= 100
    assert state.player_turns == 1


def test_advance_turn_increments_player_turns():
    state = _setup_state(6)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100

    advance_turn(state, cost=100)
    assert state.player_turns == 1
    advance_turn(state, cost=100)
    assert state.player_turns == 2


def test_advance_turn_with_different_cost():
    state = _setup_state(7)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].speed = 100

    advance_turn(state, cost=200)
    assert state.player_turns == 1
    assert state.turn >= 2


def test_monster_acts_when_energy_100():
    state = _setup_state(8)
    player = make_player(state, "warrior")
    state.place(player, (10, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].speed = 100
    # Clear equipment to avoid encumbrance affecting effective speed
    player.components["Equipment"].slots = {k: None for k in player.components["Equipment"].slots}
    player.components["Inventory"].items.clear()

    monster = _make_monster(state, 5, 5, energy=100, speed=100)
    monster.components["AI"].target_id = player.eid

    tick_world(state, 1)

    assert monster.components["Actor"].energy == 0
    # Player gains effective speed (should be 100 with no encumbrance)
    assert player.components["Actor"].energy == 200


def test_monster_multiple_actions_per_tick_capped():
    state = _setup_state(9)
    player = make_player(state, "warrior")
    state.place(player, (10, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].speed = 100
    player.components["Equipment"].slots = {k: None for k in player.components["Equipment"].slots}
    player.components["Inventory"].items.clear()

    # Monster starts with 350 energy, gains 100 at tick start = 450
    # Acts 3 times (capped), spends 300, ends with 150
    monster = _make_monster(state, 5, 5, energy=350, speed=100)
    monster.components["AI"].target_id = player.eid

    tick_world(state, 1)
    assert monster.components["Actor"].energy == 150


def test_tick_world_increments_turn():
    state = _setup_state(10)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    initial_turn = state.turn

    tick_world(state, 1)
    assert state.turn == initial_turn + 1

    tick_world(state, 5)
    assert state.turn == initial_turn + 6


def test_tick_world_stops_on_player_death():
    state = _setup_state(11)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].hp = 1

    monster = _make_monster(state, 6, 5, energy=100)
    monster.components["AI"].target_id = player.eid

    tick_world(state, 10)
    assert state.dead is True
    final_turn = state.turn

    tick_world(state, 10)
    assert state.turn == final_turn


def test_tick_world_stops_on_victory():
    state = _setup_state(12)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    state.victory = True

    initial_turn = state.turn
    tick_world(state, 10)
    assert state.turn == initial_turn


def test_energy_gain_uses_effective_speed():
    state = _setup_state(13)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].speed = 150
    player.components["Equipment"].slots = {k: None for k in player.components["Equipment"].slots}
    player.components["Inventory"].items.clear()

    tick_world(state, 1)
    # Player energy capped at 200
    assert player.components["Actor"].energy == 200


def test_monster_speed_affects_action_frequency():
    state = _setup_state(14)
    player = make_player(state, "warrior")
    state.place(player, (10, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].speed = 100

    fast = _make_monster(state, 5, 5, energy=100, speed=200)
    fast.components["AI"].target_id = player.eid

    slow = _make_monster(state, 5, 6, energy=100, speed=50)
    slow.components["AI"].target_id = player.eid

    for _ in range(4):
        tick_world(state, 1)


def test_status_ticked_each_world_tick():
    state = _setup_state(15)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100

    monster = _make_monster(state, 6, 5, hp=50, energy=100)

    from game.systems.combat import add_status
    add_status(state, monster, "poison", turns=5, potency=2)

    hp_before = monster.components["Stats"].hp
    tick_world(state, 1)
    hp_after = monster.components["Stats"].hp
    assert hp_after < hp_before


def test_regen_ticked_each_world_tick():
    state = _setup_state(16)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100

    monster = _make_monster(state, 6, 5, hp=30, energy=100)
    monster.components["Stats"].max_hp = 50
    monster.components["Regen"] = Regen(hp_per_tick=3)

    hp_before = monster.components["Stats"].hp
    tick_world(state, 1)
    hp_after = monster.components["Stats"].hp
    assert hp_after == hp_before + 3


def test_torch_fuel_decrements():
    state = _setup_state(17)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Player"].torch_fuel = 100

    tick_world(state, 1)
    assert player.components["Player"].torch_fuel == 99

    tick_world(state, 5)
    assert player.components["Player"].torch_fuel == 94


def test_hunger_decrements():
    state = _setup_state(18)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Player"].hunger = 500

    tick_world(state, 1)
    assert player.components["Player"].hunger == 499


def test_starvation_damages_player():
    state = _setup_state(19)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Player"].hunger = 0
    player.components["Stats"].hp = 20
    player.components["Stats"].max_hp = 20

    tick_world(state, 1)
    assert player.components["Stats"].hp == 19


def test_cooldowns_decrement():
    state = _setup_state(20)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Player"].cooldowns = {"fireball": 3}

    tick_world(state, 1)
    assert player.components["Player"].cooldowns["fireball"] == 2

    tick_world(state, 2)
    assert "fireball" not in player.components["Player"].cooldowns


def test_advance_turn_caps_player_energy():
    state = _setup_state(21)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].speed = 300

    advance_turn(state, cost=100)
    assert player.components["Actor"].energy <= 200


def test_kill_stops_further_processing():
    state = _setup_state(22)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].hp = 1

    monster = _make_monster(state, 6, 5, energy=100)
    monster.components["AI"].target_id = player.eid

    tick_world(state, 1)
    assert state.dead is True

    turn_at_death = state.turn
    tick_world(state, 5)
    assert state.turn == turn_at_death


def test_monster_energy_persists_between_ticks():
    state = _setup_state(23)
    player = make_player(state, "warrior")
    state.place(player, (10, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].speed = 100

    monster = _make_monster(state, 5, 5, energy=50, speed=60)
    monster.components["AI"].target_id = player.eid

    tick_world(state, 1)
    assert monster.components["Actor"].energy == 10

    tick_world(state, 1)
    assert monster.components["Actor"].energy == 70

    tick_world(state, 1)
    assert monster.components["Actor"].energy == 30


def test_player_energy_recovery_after_action():
    state = _setup_state(24)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 100
    player.components["Stats"].speed = 100

    advance_turn(state, cost=100)
    assert player.components["Actor"].energy >= 100
    assert state.turn == 1


def test_no_infinite_loop_on_zero_speed():
    state = _setup_state(25)
    player = make_player(state, "warrior")
    state.place(player, (5, 5))
    player.components["Actor"].energy = 50
    player.components["Stats"].speed = 0

    advance_turn(state, cost=100)
    assert player.components["Actor"].energy >= 100
    assert state.turn <= 1000


if __name__ == "__main__":
    pytest.main([__file__, "-v"])