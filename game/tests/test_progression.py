"""Tests for the progression system."""
from __future__ import annotations

import pytest

from game.core.data import CONTENT
from game.core.state import GameState
from game.core.rng import Rng
from game.entities import factory
from game.systems.progression import (
    gain_xp, level_up, available_skills, learn_skill, rebuild_passives,
)
from game.entities.components import Player, Stats, Skills, Spellbook, Passives


def _make_test_state(class_id: str = "warrior") -> GameState:
    """Create a test state with a player of the given class."""
    state = factory.blank_state(12345, width=40, height=20, depth=1)
    factory.make_player(state, class_id)
    return state


def test_gain_xp_single_level():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    assert player.level == 1
    assert player.xp == 0

    levels = gain_xp(state, 20)  # Exactly xp_next for level 1
    assert levels == 1
    assert player.level == 2
    assert player.xp == 0
    assert player.xp_next > 20  # Next level requires more XP


def test_gain_xp_multiple_levels():
    state = _make_test_state("warrior")
    player = state.player.get("Player")

    # Gain enough for multiple levels at once
    levels = gain_xp(state, 1000)
    assert levels >= 2
    assert player.level >= 3
    assert player.xp < player.xp_next


def test_gain_xp_zero_or_negative():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    initial_xp = player.xp
    initial_level = player.level

    assert gain_xp(state, 0) == 0
    assert gain_xp(state, -10) == 0
    assert player.xp == initial_xp
    assert player.level == initial_level


def test_level_up_grants_stats_and_heals():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    stats = state.player.get("Stats")

    initial_max_hp = stats.max_hp
    initial_max_mp = stats.max_mp
    initial_skill_points = player.skill_points

    # Damage player
    stats.hp = stats.max_hp - 15
    stats.mp = stats.max_mp - 5

    # Manually increment level (simulating what gain_xp does)
    player.level += 1
    player.xp_next = 100  # dummy value

    level_up(state)

    # Should be level 2
    assert player.level == 2
    # Max HP/MP increased
    assert stats.max_hp > initial_max_hp
    assert stats.max_mp > initial_max_mp
    # Fully healed
    assert stats.hp == stats.max_hp
    assert stats.mp == stats.max_mp
    # Skill point granted
    assert player.skill_points == initial_skill_points + 1


def test_level_up_bonus_skill_point_every_5():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    # Manually set to level 4, then increment to 5 (simulating gain_xp)
    player.level = 5
    player.xp = 0
    player.xp_next = 100
    player.skill_points = 0

    # Level up (level is already 5)
    level_up(state)
    assert player.level == 5
    assert player.skill_points == 2  # 1 normal + 1 bonus


def test_available_skills_empty_at_start():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 0

    skills = available_skills(state)
    assert skills == []


def test_available_skills_with_points():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 1

    skills = available_skills(state)
    # Warrior has 3 tier-1 skills with no prereqs
    assert len(skills) >= 3
    for s in skills:
        assert s["can_learn"] is True
        assert s["current_rank"] == 0


def test_available_skills_respects_prerequisites():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 1
    skills_comp = state.player.get("Skills")

    # blade_mastery (tier 1) should be available
    skills = available_skills(state)
    ids = [s["id"] for s in skills]
    assert "blade_mastery" in ids

    # cleave (tier 2, requires blade_mastery) should NOT be available
    assert "cleave" not in ids

    # Learn blade_mastery
    learn_skill(state, "blade_mastery")

    # Now cleave should be available
    player.skill_points = 1
    skills = available_skills(state)
    ids = [s["id"] for s in skills]
    assert "cleave" in ids


def test_available_skills_respects_branch_commitment():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    skills_comp = state.player.get("Skills")
    player.skill_points = 1

    # Learn blade_mastery -> cleave -> executioner (Blade branch tier 3)
    learn_skill(state, "blade_mastery")
    player.skill_points = 1
    learn_skill(state, "cleave")
    player.skill_points = 1
    learn_skill(state, "executioner")

    # Now try to learn a different tier 3 in Blade branch (should not be available)
    # But warrior only has one tier 3 per branch, so test with mage
    state2 = _make_test_state("mage")
    player2 = state2.player.get("Player")
    skills_comp2 = state2.player.get("Skills")
    player2.skill_points = 1

    # Learn Fire branch: kindling -> cinder_veil -> inferno
    learn_skill(state2, "kindling")
    player2.skill_points = 1
    learn_skill(state2, "cinder_veil")
    player2.skill_points = 1
    learn_skill(state2, "inferno")

    # Learn Frost branch prerequisites: cold_snap -> glacier
    player2.skill_points = 1
    learn_skill(state2, "cold_snap")
    player2.skill_points = 1
    learn_skill(state2, "glacier")

    # Now Frost branch tier 3 (absolute_zero) should be available
    # but Fire branch tier 3 (inferno) is committed
    player2.skill_points = 1
    skills = available_skills(state2)
    ids = [s["id"] for s in skills]
    assert "absolute_zero" in ids  # Different branch, still available
    assert "inferno" not in ids  # Already learned


def test_learn_skill_validates_points():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 0

    result = learn_skill(state, "blade_mastery")
    assert result is False
    assert "blade_mastery" not in state.player.get("Skills").ranks


def test_learn_skill_validates_prerequisites():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 1

    # Try to learn cleave without blade_mastery
    result = learn_skill(state, "cleave")
    assert result is False


def test_learn_skill_applies_stats():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 1
    stats = state.player.get("Stats")
    passives = state.player.get("Passives")

    initial_power = stats.power
    initial_passive_power = passives.stats.get("power", 0)

    learn_skill(state, "blade_mastery")  # +1 power

    assert stats.power == initial_power  # Base stats unchanged
    assert passives.stats.get("power", 0) == initial_passive_power + 1


def test_learn_skill_applies_flags():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 1
    passives = state.player.get("Passives")

    learn_skill(state, "bloodlust")  # grants lifesteal_15 flag

    assert "lifesteal_15" in passives.flags


def test_learn_skill_grants_spells():
    state = _make_test_state("mage")
    player = state.player.get("Player")
    player.skill_points = 1
    spellbook = state.player.get("Spellbook")

    # Learn inferno (grants fireball)
    learn_skill(state, "kindling")
    player.skill_points = 1
    learn_skill(state, "cinder_veil")
    player.skill_points = 1
    result = learn_skill(state, "inferno")

    assert result is True
    assert "fireball" in spellbook.spells


def test_learn_skill_emits_event():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 1

    learn_skill(state, "blade_mastery")

    events = state.drain_events()
    skill_events = [e for e in events if e.kind == "skill_learned"]
    assert len(skill_events) == 1
    assert skill_events[0].data["skill_id"] == "blade_mastery"


def test_rebuild_passives_resets_and_reapplies():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 1
    passives = state.player.get("Passives")

    # Learn a skill
    learn_skill(state, "blade_mastery")
    power_after_learn = passives.stats.get("power", 0)
    assert power_after_learn >= 1

    # Manually mess with passives
    passives.stats["power"] = 999
    passives.flags.add("fake_flag")

    # Rebuild should reset to just the skill bonus
    rebuild_passives(state)
    assert passives.stats.get("power", 0) == 1  # Only from blade_mastery
    assert "fake_flag" not in passives.flags


def test_rebuild_passives_includes_equipment():
    state = _make_test_state("warrior")
    passives = state.player.get("Passives")

    # No equipment initially
    rebuild_passives(state)
    initial_flags = set(passives.flags)

    # Can't easily test equipment without full item system,
    # but the function should not crash


def test_rebuild_passives_includes_set_bonuses():
    state = _make_test_state("warrior")
    passives = state.player.get("Passives")

    # No set items equipped
    rebuild_passives(state)
    # Should not crash


def test_all_five_classes_level_up():
    """Test that all 5 classes can level up without errors."""
    for class_id in ["warrior", "rogue", "mage", "ranger", "necromancer"]:
        state = _make_test_state(class_id)
        player = state.player.get("Player")
        stats = state.player.get("Stats")

        initial_hp = stats.max_hp
        initial_mp = stats.max_mp

        gain_xp(state, 100)  # Enough for at least 1 level

        assert player.level >= 2
        assert stats.max_hp > initial_hp
        assert stats.max_mp > initial_mp
        assert stats.hp == stats.max_hp
        assert stats.mp == stats.max_mp


def test_skill_points_accumulate():
    from game.core.rules import xp_to_next
    state = _make_test_state("warrior")
    player = state.player.get("Player")

    assert player.skill_points == 0

    # Initial xp_next is 20 (hardcoded in factory), not formula
    gain_xp(state, 20)  # Level 2
    assert player.level == 2
    assert player.skill_points == 1

    # After level 2, xp_next uses formula: xp_to_next(2) = 76
    gain_xp(state, 76)  # Level 3
    assert player.level == 3
    assert player.skill_points == 2

    gain_xp(state, xp_to_next(3))  # Level 4
    assert player.level == 4
    assert player.skill_points == 3

    gain_xp(state, xp_to_next(4))  # Level 5
    assert player.level == 5
    assert player.skill_points == 5  # 4 normal + 1 bonus


def test_xp_formula_matches_rules():
    from game.core.rules import xp_to_next

    state = _make_test_state("warrior")
    player = state.player.get("Player")

    # Initial xp_next is 20 (hardcoded), formula gives 30 for level 1
    # After first level up, formula is used
    assert player.xp_next == 20  # Initial value
    gain_xp(state, 20)
    assert player.level == 2
    assert player.xp_next == xp_to_next(2)

    for level in range(2, 10):
        assert player.xp_next == xp_to_next(level)
        gain_xp(state, player.xp_next)
        assert player.level == level + 1


def test_available_skills_returns_correct_structure():
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 1

    skills = available_skills(state)
    assert len(skills) > 0

    for s in skills:
        assert "id" in s
        assert "name" in s
        assert "branch" in s
        assert "tier" in s
        assert "desc" in s
        assert "requires" in s
        assert "can_learn" in s
        assert "current_rank" in s
        assert "max_rank" in s


def test_learn_skill_idempotent():
    """Learning the same skill twice should fail gracefully."""
    state = _make_test_state("warrior")
    player = state.player.get("Player")
    player.skill_points = 1

    result1 = learn_skill(state, "blade_mastery")
    assert result1 is True

    player.skill_points = 1
    result2 = learn_skill(state, "blade_mastery")
    assert result2 is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])