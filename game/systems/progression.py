"""Character progression: XP, leveling, skills, and passive rebuilding.

All class data comes from CONTENT.class_def; no hardcoded definitions.
Deterministic and idempotent where relevant.
"""
from __future__ import annotations

from typing import Any

from game.core.data import CONTENT
from game.core.events import GameEvent
from game.core.rules import xp_to_next
from game.core.state import GameState
from game.entities.components import (
    Passives, Player, Skills, Spellbook, Stats,
)


def _get_class_def(state: GameState) -> dict | None:
    player = state.player.get("Player")
    if player is None:
        return None
    return CONTENT.class_def(player.class_id)


def _get_skills(state: GameState) -> Skills | None:
    return state.player.get("Skills")


def _get_spellbook(state: GameState) -> Spellbook | None:
    return state.player.get("Spellbook")


def _get_passives(state: GameState) -> Passives | None:
    return state.player.get("Passives")


def _get_player_comp(state: GameState) -> Player | None:
    return state.player.get("Player")


def _get_stats(state: GameState) -> Stats | None:
    return state.player.get("Stats")


def gain_xp(state: GameState, amount: int) -> int:
    """Add XP to the player, leveling up as needed.

    Returns the number of levels gained.
    """
    if amount <= 0:
        return 0

    player = _get_player_comp(state)
    if player is None:
        return 0

    player.xp += amount
    levels_gained = 0

    while player.xp >= player.xp_next:
        player.xp -= player.xp_next
        player.level += 1
        player.xp_next = xp_to_next(player.level)
        levels_gained += 1
        level_up(state)

    return levels_gained


def level_up(state: GameState) -> None:
    """Perform a single level up: stats, HP/MP, skill points, heal, event."""
    player = _get_player_comp(state)
    stats = _get_stats(state)
    class_def = _get_class_def(state)

    if player is None or stats is None or class_def is None:
        return

    # Grant skill point (1 per level, plus maybe more at milestones)
    player.skill_points += 1
    if player.level % 5 == 0:
        player.skill_points += 1  # Bonus at 5, 10, 15, 20, 25

    # Increase max HP/MP based on class
    hp_gain = int(class_def.get("hp_per_level", 4))
    mp_gain = int(class_def.get("mp_per_level", 2))

    # Minimum gains
    hp_gain = max(2, hp_gain)
    mp_gain = max(1, mp_gain)

    stats.max_hp += hp_gain
    stats.hp = stats.max_hp  # Full heal on level up
    stats.max_mp += mp_gain
    stats.mp = stats.max_mp

    # Base stat increases (small, class-dependent)
    stat_ups = class_def.get("stat_gains_per_level", {})
    for stat_name, value in stat_ups.items():
        if hasattr(stats, stat_name):
            current = getattr(stats, stat_name)
            setattr(stats, stat_name, current + int(value))

    # Rebuild passives to incorporate any level-dependent effects
    rebuild_passives(state)

    # Emit levelup event
    state.emit("levelup", level=player.level, hp_gain=hp_gain, mp_gain=mp_gain,
               skill_points=player.skill_points)
    state.log(f"Level up! You are now level {player.level}.", "#e0b45c")
    state.log(f"Max HP +{hp_gain}, Max MP +{mp_gain}. Skill points: {player.skill_points}", "#c8c8c8")


def available_skills(state: GameState) -> list[dict]:
    """Return a list of skills the player can currently learn.

    Each entry includes the skill definition plus computed availability.
    """
    skills_comp = _get_skills(state)
    player = _get_player_comp(state)
    class_def = _get_class_def(state)

    if skills_comp is None or player is None or class_def is None:
        return []

    # Return empty if no skill points
    if player.skill_points <= 0:
        return []

    available = []
    class_skills = class_def.get("skills", [])
    learned_ids = set(skills_comp.ranks.keys())
    branches = class_def.get("branches", [])

    for skill in class_skills:
        skill_id = skill.get("id")
        if not skill_id:
            continue

        # Already maxed?
        current_rank = skills_comp.ranks.get(skill_id, 0)
        max_rank = 1  # All skills are single-rank in current design
        if current_rank >= max_rank:
            continue

        # Check prerequisites
        requires = skill.get("requires", [])
        if not all(req in learned_ids for req in requires):
            continue

        # Check branch compatibility (can only pick one branch focus at tier 3?)
        branch = skill.get("branch", "")
        tier = int(skill.get("tier", 1))

        # For tier 3 skills, check if player has committed to this branch
        if tier >= 3:
            chosen = skills_comp.branches.get(branch)
            if chosen is not None and chosen != skill_id:
                continue  # Already committed to a different skill in this branch at tier 3

        # Build availability info
        info = dict(skill)
        info["can_learn"] = True
        info["current_rank"] = current_rank
        info["max_rank"] = max_rank
        info["branch"] = branch
        available.append(info)

    return available


def learn_skill(state: GameState, skill_id: str) -> bool:
    """Learn a skill, applying its effects.

    Validates: class, branch, tier, requires, skill points.
    Applies: stats to Passives.stats, flags to Passives.flags,
             spells to Spellbook, records rank/points.
    Emits: skill_learned event.
    """
    skills_comp = _get_skills(state)
    player = _get_player_comp(state)
    class_def = _get_class_def(state)

    if skills_comp is None or player is None or class_def is None:
        return False

    if player.skill_points <= 0:
        state.log("No skill points available.", "#ff8c42")
        return False

    # Find the skill definition
    class_skills = class_def.get("skills", [])
    skill_def = None
    for s in class_skills:
        if s.get("id") == skill_id:
            skill_def = s
            break

    if skill_def is None:
        state.log(f"Unknown skill: {skill_id}", "#ff5f5f")
        return False

    # Check already learned
    if skills_comp.ranks.get(skill_id, 0) >= 1:
        state.log(f"Already learned: {skill_def.get('name', skill_id)}", "#ff8c42")
        return False

    # Check prerequisites
    requires = skill_def.get("requires", [])
    learned = set(skills_comp.ranks.keys())
    if not all(req in learned for req in requires):
        state.log("Prerequisites not met.", "#ff8c42")
        return False

    # Check branch/tier constraints
    branch = skill_def.get("branch", "")
    tier = int(skill_def.get("tier", 1))
    if tier >= 3:
        chosen = skills_comp.branches.get(branch)
        if chosen is not None and chosen != skill_id:
            state.log(f"Already specialized in a different {branch} path.", "#ff8c42")
            return False

    # All checks passed — apply the skill
    player.skill_points -= 1
    skills_comp.ranks[skill_id] = 1
    skills_comp.points_spent += 1

    # Branch commitment for tier 3
    if tier >= 3 and branch:
        skills_comp.branches[branch] = skill_id

    # Apply stat bonuses
    stats_bonus = skill_def.get("stats", {})
    if stats_bonus:
        passives = _get_passives(state)
        if passives is None:
            passives = Passives()
            state.player.components["Passives"] = passives
        for stat_name, value in stats_bonus.items():
            passives.stats[stat_name] = passives.stats.get(stat_name, 0) + int(value)

    # Apply flags
    flags = skill_def.get("flags", [])
    if flags:
        passives = _get_passives(state)
        if passives is None:
            passives = Passives()
            state.player.components["Passives"] = passives
        for flag in flags:
            passives.flags.add(flag)

    # Grant spells
    granted_spells = skill_def.get("spells", [])
    if granted_spells:
        spellbook = _get_spellbook(state)
        if spellbook is None:
            spellbook = Spellbook()
            state.player.components["Spellbook"] = spellbook
        for spell_id in granted_spells:
            if spell_id not in spellbook.spells:
                spellbook.spells.append(spell_id)
                spell_data = CONTENT.spell(spell_id)
                spell_name = spell_data.get("name", spell_id) if spell_data else spell_id
                state.log(f"Learned spell: {spell_name}", "#6c9ce8")

    # Rebuild passives to incorporate equipment/set bonuses
    rebuild_passives(state)

    # Emit event
    state.emit("skill_learned", skill_id=skill_id, name=skill_def.get("name", skill_id),
               branch=branch, tier=tier, points_left=player.skill_points)

    state.log(f"Learned: {skill_def.get('name', skill_id)}!", "#e0b45c")
    return True


def rebuild_passives(state: GameState) -> None:
    """Reset and re-apply all passive effects from learned skills and equipment.

    This ensures passives are always in sync with skills, equipment, and set bonuses.
    Called after learning skills, equipping/unequipping items, or level up.
    """
    player_ent = state.player
    skills_comp = _get_skills(state)
    class_def = _get_class_def(state)

    # Get or create Passives component
    passives = player_ent.get("Passives")
    if passives is None:
        passives = Passives()
        player_ent.components["Passives"] = passives

    # Reset dynamic passives (keep only permanent/intrinsic flags if any)
    # We'll rebuild stats and flags from scratch
    passives.stats.clear()
    passives.flags.clear()
    passives.perks.clear()
    passives.elemental.clear()

    # 1. Apply learned skill effects
    if skills_comp and class_def:
        class_skills = class_def.get("skills", [])
        skill_map = {s.get("id"): s for s in class_skills if s.get("id")}
        for skill_id, rank in skills_comp.ranks.items():
            if rank <= 0:
                continue
            skill_def = skill_map.get(skill_id)
            if not skill_def:
                continue
            # Stats
            for stat_name, value in skill_def.get("stats", {}).items():
                passives.stats[stat_name] = passives.stats.get(stat_name, 0) + int(value) * rank
            # Flags
            for flag in skill_def.get("flags", []):
                passives.flags.add(flag)
            # Perks
            for perk in skill_def.get("perks", []):
                if perk not in passives.perks:
                    passives.perks.append(perk)
            # Elemental resistances
            for elem, mult in skill_def.get("elemental", {}).items():
                passives.elemental[elem] = passives.elemental.get(elem, 1.0) * float(mult)

    # 2. Apply equipment effects (Item.stats already handled by rules.effective_stat,
    #    but equipment can also grant flags/perks/elemental via meta)
    equipment = player_ent.get("Equipment")
    if equipment:
        for slot in ("weapon", "offhand", "helm", "armor", "gloves", "boots", "ring", "amulet"):
            item_eid = equipment.slots.get(slot)
            if not item_eid:
                continue
            item_ent = state.entity(item_eid)
            if not item_ent:
                continue
            item = item_ent.get("Item")
            if not item:
                continue
            # Equipment passives from meta
            meta = item.meta or {}
            for flag in meta.get("passive_flags", []):
                passives.flags.add(flag)
            for perk in meta.get("perks", []):
                if perk not in passives.perks:
                    passives.perks.append(perk)
            for elem, mult in meta.get("elemental", {}).items():
                passives.elemental[elem] = passives.elemental.get(elem, 1.0) * float(mult)

    # 3. Apply set bonuses
    _apply_set_bonuses(state, passives)

    # 4. Apply class innate passives (from class_def)
    if class_def:
        for flag in class_def.get("innate_flags", []):
            passives.flags.add(flag)
        for stat_name, value in class_def.get("innate_stats", {}).items():
            passives.stats[stat_name] = passives.stats.get(stat_name, 0) + int(value)
        for elem, mult in class_def.get("innate_elemental", {}).items():
            passives.elemental[elem] = passives.elemental.get(elem, 1.0) * float(mult)

    # Emit rebuild event for UI
    state.emit("passives_rebuilt", flags=sorted(passives.flags),
               stats=dict(passives.stats), perks=list(passives.perks),
               elemental=dict(passives.elemental))


def _apply_set_bonuses(state: GameState, passives: Passives) -> None:
    """Check equipped items for set bonuses and apply them."""
    equipment = state.player.get("Equipment")
    if not equipment:
        return

    # Count equipped pieces per set
    set_counts: dict[str, int] = {}
    for slot in ("weapon", "offhand", "helm", "armor", "gloves", "boots", "ring", "amulet"):
        item_eid = equipment.slots.get(slot)
        if not item_eid:
            continue
        item_ent = state.entity(item_eid)
        if not item_ent:
            continue
        item = item_ent.get("Item")
        if not item or not item.set_id:
            continue
        set_counts[item.set_id] = set_counts.get(item.set_id, 0) + 1

    # Apply bonuses for each set
    for set_id, count in set_counts.items():
        set_def = CONTENT.set_def(set_id)
        if not set_def:
            continue
        bonuses = set_def.get("bonuses", {})
        for threshold_str, bonus in bonuses.items():
            try:
                threshold = int(threshold_str)
            except ValueError:
                continue
            if count >= threshold:
                # Apply this tier's bonuses
                for stat_name, value in bonus.items():
                    if stat_name == "desc":
                        continue
                    if isinstance(value, bool):
                        if value:
                            passives.flags.add(stat_name)
                    elif isinstance(value, (int, float)):
                        if stat_name.startswith("elemental_"):
                            elem = stat_name[len("elemental_"):]
                            passives.elemental[elem] = passives.elemental.get(elem, 1.0) * float(value)
                        else:
                            passives.stats[stat_name] = passives.stats.get(stat_name, 0) + int(value)
                    elif isinstance(value, dict):
                        # Nested dict for complex bonuses
                        pass


__all__ = [
    "gain_xp", "level_up", "available_skills", "learn_skill", "rebuild_passives",
]