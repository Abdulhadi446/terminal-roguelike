"""Tests for the magic system."""
from __future__ import annotations

import pytest

from game.core.data import CONTENT
from game.core.state import GameState
from game.core.rng import Rng
from game.entities import factory
from game.systems.magic import (
    cast_spell, use_ability, can_cast, known_spells, tick_spell_cooldowns,
)
from game.entities.components import Stats, Player, Spellbook, StatusSet


def _make_test_state() -> GameState:
    """Create a minimal test state with a player."""
    state = factory.blank_state(12345, width=40, height=20, depth=1)
    factory.make_player(state, "mage")  # Mage has spells
    # Place player at a valid position
    state.move(state.player, (5, 5))
    from game.world.fov import compute_fov
    compute_fov(state)
    return state


def _add_spell(state: GameState, spell_id: str) -> None:
    """Add a spell to the player's spellbook."""
    spellbook = state.player.get("Spellbook")
    if spellbook is None:
        spellbook = Spellbook()
        state.player.components["Spellbook"] = spellbook
    if spell_id not in spellbook.spells:
        spellbook.spells.append(spell_id)


def _set_mp(state: GameState, mp: int) -> None:
    stats = state.player.get("Stats")
    if stats:
        stats.mp = mp
        stats.max_mp = max(stats.max_mp, mp)


def test_known_spells():
    state = _make_test_state()
    # Mage starts with firebolt and magic_missile
    spells = known_spells(state)
    assert "firebolt" in spells
    assert "magic_missile" in spells


def test_can_cast_mp_check():
    state = _make_test_state()
    _add_spell(state, "firebolt")  # costs 4 MP

    # Should be able to cast with enough MP
    _set_mp(state, 10)
    assert can_cast(state, state.player, "firebolt")

    # Should not be able to cast with insufficient MP
    _set_mp(state, 3)
    assert not can_cast(state, state.player, "firebolt")


def test_can_cast_cooldown():
    state = _make_test_state()
    _add_spell(state, "firebolt")
    _set_mp(state, 10)

    # First cast should work
    assert can_cast(state, state.player, "firebolt")

    # Simulate cooldown
    from game.systems.magic import _get_cooldowns, _spell_cooldown_key
    cds = _get_cooldowns(state.player)
    cds[_spell_cooldown_key("firebolt")] = 3

    assert not can_cast(state, state.player, "firebolt")


def test_can_cast_silenced():
    state = _make_test_state()
    _add_spell(state, "firebolt")
    _set_mp(state, 10)

    statuses = state.player.get("StatusSet")
    if statuses is None:
        statuses = StatusSet()
        state.player.components["StatusSet"] = statuses
    from game.entities.components import Status
    statuses.effects.append(Status(kind="silenced", turns=5))

    assert not can_cast(state, state.player, "firebolt")


def test_cast_firebolt_damage():
    state = _make_test_state()
    _add_spell(state, "firebolt")
    _set_mp(state, 10)

    # Spawn a target monster within range and LOS (player at 5,5)
    target = factory.make_monster(state, "skeleton", (8, 5), Rng(999), 1)
    target_hp_before = target.get("Stats").hp

    # Cast at target
    result = cast_spell(state, state.player, "firebolt", target_pos=(8, 5))
    assert result is True

    # Target should have taken damage
    target_hp_after = target.get("Stats").hp
    assert target_hp_after < target_hp_before

    # MP should be spent
    stats = state.player.get("Stats")
    assert stats.mp == 6  # 10 - 4


def test_cast_magic_missile_always_hits():
    state = _make_test_state()
    _add_spell(state, "magic_missile")
    _set_mp(state, 10)

    # Spawn a target far away but in range (magic_missile range 8, player at 5,5)
    target = factory.make_monster(state, "skeleton", (12, 5), Rng(999), 1)
    target_hp_before = target.get("Stats").hp

    result = cast_spell(state, state.player, "magic_missile", target_pos=(12, 5))
    assert result is True

    target_hp_after = target.get("Stats").hp
    assert target_hp_after < target_hp_before


def test_cast_fireball_aoe():
    state = _make_test_state()
    _add_spell(state, "fireball")  # radius 2, target tile
    _set_mp(state, 20)

    # Spawn multiple targets in a cluster around player (5,5)
    targets = []
    for dx, dy in [(2, 0), (3, 0), (2, 1), (1, 0)]:
        m = factory.make_monster(state, "skeleton", (5 + dx, 5 + dy), Rng(999), 1)
        targets.append(m)

    hp_before = [t.get("Stats").hp for t in targets]

    # Cast at center of cluster
    result = cast_spell(state, state.player, "fireball", target_pos=(7, 5))
    assert result is True

    hp_after = [t.get("Stats").hp for t in targets]
    # All should have taken damage (center gets full, others get falloff)
    for before, after in zip(hp_before, hp_after):
        assert after < before


def test_cast_heal_spell():
    state = _make_test_state()
    _add_spell(state, "heal")  # heal self
    _set_mp(state, 10)

    # Damage player
    stats = state.player.get("Stats")
    stats.hp = stats.max_hp - 10
    hp_before = stats.hp

    result = cast_spell(state, state.player, "heal")
    assert result is True

    hp_after = stats.hp
    assert hp_after > hp_before
    assert hp_after <= stats.max_hp


def test_cast_blink_teleport():
    state = _make_test_state()
    _add_spell(state, "blink")  # teleport to tile, range 7
    _set_mp(state, 10)

    pos_before = (state.player.x, state.player.y)

    # Blink to a specific valid tile within range (player at 5,5)
    result = cast_spell(state, state.player, "blink", target_pos=(10, 5))
    assert result is True

    pos_after = (state.player.x, state.player.y)
    assert pos_after == (10, 5)
    assert pos_after != pos_before


def test_cast_raise_dead_summon():
    state = _make_test_state()
    _add_spell(state, "raise_dead")  # summon skeleton, duration 80
    _set_mp(state, 10)

    initial_entity_count = len(state.entities)

    # Target a tile near player (raise_dead range 3, target tile)
    result = cast_spell(state, state.player, "raise_dead", target_pos=(7, 5))
    assert result is True

    # Should have spawned a skeleton
    assert len(state.entities) > initial_entity_count

    # Find the summoned skeleton
    summoned = None
    for e in state.entities.values():
        if e.kind == "monster" and e.get("AI") and e.get("AI").friendly:
            summoned = e
            break
    assert summoned is not None
    assert summoned.get("MonsterInfo").def_id == "skeleton"

    # Check timer for duration
    timer = summoned.get("Timer")
    assert timer is not None
    assert timer.values.get("summon_duration") == 80


def test_cast_soul_drain_lifesteal():
    state = _make_test_state()
    _add_spell(state, "soul_drain")  # lifesteal 0.6
    _set_mp(state, 10)

    # Damage player
    stats = state.player.get("Stats")
    stats.hp = stats.max_hp - 20
    hp_before = stats.hp

    # Spawn target within range (soul_drain range 5, player at 5,5)
    target = factory.make_monster(state, "skeleton", (9, 5), Rng(999), 1)

    result = cast_spell(state, state.player, "soul_drain", target_pos=(9, 5))
    assert result is True

    # Player should have healed
    hp_after = stats.hp
    assert hp_after > hp_before


def test_use_ability_mage_arcane_pulse():
    state = _make_test_state()  # mage has arcane_pulse ability
    _set_mp(state, 10)

    # Spawn targets around player (player at 5,5)
    for dx, dy in [(1, 0), (0, 1), (-1, 0)]:
        factory.make_monster(state, "skeleton", (5 + dx, 5 + dy), Rng(999), 1)

    # Record HP before
    hp_before = [e.get("Stats").hp for e in state.entities.values() if e.kind == "monster" and e.alive]

    result = use_ability(state, state.player)
    assert result is True

    # Should have damaged all adjacent monsters (radius 2)
    hp_after = [e.get("Stats").hp for e in state.entities.values() if e.kind == "monster" and e.alive]
    for before, after in zip(hp_before, hp_after):
        assert after < before  # All should have taken damage


def test_use_ability_rogue_shadow_step():
    state = factory.blank_state(12345, width=40, height=20, depth=1)
    factory.make_player(state, "rogue")
    state.move(state.player, (5, 5))
    from game.world.fov import compute_fov
    compute_fov(state)
    _set_mp(state, 10)

    pos_before = (state.player.x, state.player.y)

    # Shadow step to a valid tile within range 6
    target_x = state.player.x + 4
    target_y = state.player.y
    result = use_ability(state, state.player, target_pos=(target_x, target_y))
    assert result is True

    pos_after = (state.player.x, state.player.y)
    assert pos_after == (target_x, target_y)

    # Should have brief invisibility
    statuses = state.player.get("StatusSet")
    assert statuses and statuses.has("invisible")


def test_use_ability_warrior_battle_cry():
    state = factory.blank_state(12345, width=40, height=20, depth=1)
    factory.make_player(state, "warrior")
    state.move(state.player, (5, 5))
    from game.world.fov import compute_fov
    compute_fov(state)
    _set_mp(state, 10)

    result = use_ability(state, state.player)
    assert result is True

    # Should gain might status
    statuses = state.player.get("StatusSet")
    assert statuses and statuses.has("might")


def test_use_ability_necromancer_raise_dead():
    state = factory.blank_state(12345, width=40, height=20, depth=1)
    factory.make_player(state, "necromancer")
    state.move(state.player, (5, 5))
    from game.world.fov import compute_fov
    compute_fov(state)
    _set_mp(state, 10)

    initial_count = len(state.entities)

    result = use_ability(state, state.player, target_pos=(6, 5))
    assert result is True

    # Should summon 2 skeletons
    assert len(state.entities) >= initial_count + 2

    friendly_count = len([e for e in state.entities.values()
                          if e.kind == "monster" and e.get("AI") and e.get("AI").friendly])
    assert friendly_count >= 2


def test_monster_casting_same_path():
    """Monsters should be able to cast spells via the same cast_spell function."""
    state = _make_test_state()

    # Create a caster monster with a spell in its abilities
    caster = factory.make_monster(state, "skeleton", (8, 5), Rng(111), 1)
    ai = caster.get("AI")
    if ai:
        ai.abilities = ["firebolt"]
        ai.behavior = "caster"

    # Give it MP
    stats = caster.get("Stats")
    stats.mp = 10
    stats.max_mp = 10

    # Player is at (5,5)
    target_hp_before = state.player.get("Stats").hp

    # Monster casts firebolt at player
    result = cast_spell(state, caster, "firebolt", target_pos=(5, 5))
    assert result is True

    target_hp_after = state.player.get("Stats").hp
    assert target_hp_after < target_hp_before


def test_spell_cooldowns_tick():
    state = _make_test_state()
    _add_spell(state, "firebolt")
    _set_mp(state, 10)

    # Manually set a cooldown
    from game.systems.magic import _get_cooldowns, _spell_cooldown_key
    cds = _get_cooldowns(state.player)
    cds[_spell_cooldown_key("firebolt")] = 3

    assert not can_cast(state, state.player, "firebolt")

    # Tick cooldowns
    tick_spell_cooldowns(state)
    assert cds[_spell_cooldown_key("firebolt")] == 2

    tick_spell_cooldowns(state)
    tick_spell_cooldowns(state)
    assert _spell_cooldown_key("firebolt") not in cds

    assert can_cast(state, state.player, "firebolt")


def test_hp_cost_spell():
    state = _make_test_state()
    _add_spell(state, "life_tap")  # hp_cost 6, lifesteal 0.5
    _set_mp(state, 10)

    stats = state.player.get("Stats")
    stats.hp = 5  # Less than hp_cost (6), would kill
    assert not can_cast(state, state.player, "life_tap")

    stats.hp = stats.max_hp
    assert can_cast(state, state.player, "life_tap")

    hp_before = stats.hp
    target = factory.make_monster(state, "skeleton", (9, 5), Rng(999), 1)

    result = cast_spell(state, state.player, "life_tap", target_pos=(9, 5))
    assert result is True

    # Should have paid HP cost and gained some back via lifesteal
    hp_after = stats.hp
    # Net effect: -6 + (damage * 0.5)
    assert hp_after < hp_before


def test_spell_range_and_los():
    state = _make_test_state()
    _add_spell(state, "firebolt")  # range 7
    _set_mp(state, 10)

    # Target out of range
    result = cast_spell(state, state.player, "firebolt", target_pos=(state.player.x + 10, state.player.y))
    assert result is False

    # Target in range but no LOS (behind wall)
    # We can't easily test LOS without a map, but the function should check it


def test_free_cast_from_items():
    """Spells cast from items (wands/scrolls) should be free (no MP/cooldown)."""
    state = _make_test_state()
    _set_mp(state, 0)  # No MP

    # Add firebolt to spellbook
    _add_spell(state, "firebolt")

    # Cast with free=True (simulating wand use)
    target = factory.make_monster(state, "skeleton", (8, 5), Rng(999), 1)
    target_hp_before = target.get("Stats").hp

    result = cast_spell(state, state.player, "firebolt", target_pos=(8, 5), free=True)
    assert result is True

    # MP should not change (still 0)
    assert state.player.get("Stats").mp == 0

    # No cooldown should be set
    from game.systems.magic import _get_cooldowns, _spell_cooldown_key
    cds = _get_cooldowns(state.player)
    assert _spell_cooldown_key("firebolt") not in cds

    target_hp_after = target.get("Stats").hp
    assert target_hp_after < target_hp_before


if __name__ == "__main__":
    pytest.main([__file__, "-v"])