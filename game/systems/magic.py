"""Magic system: spell casting, abilities, and magical effects.

All spell logic lives here.  Player and monsters share the same casting path.
Never advances time — the caller decides when a turn is consumed.
"""
from __future__ import annotations

import copy
from typing import Any

from game.core.data import CONTENT
from game.core.ecs import Entity
from game.core.events import GameEvent
from game.core.geom import Point, chebyshev, line_of_sight
from game.core.rng import Rng
from game.core.rules import roll_dice, damage_multiplier, xp_reward_for
from game.core.state import GameState
from game.entities.components import (
    Actor, AI, Attack, Attacks, Boss, MonsterInfo, Player, Skills, Spellbook, Stats, Status, StatusSet,
)
from game.entities import factory


def _get_spell(spell_id: str) -> dict | None:
    return CONTENT.spell(spell_id)


def _get_caster_rng(state: GameState, caster: Entity) -> Rng:
    """Get an RNG stream for this caster's magic actions."""
    if caster.kind == "player":
        return state.stream("player_magic")
    else:
        # Derive from monster's unique ID for determinism
        return state.floor_stream(f"monster_magic:{caster.eid}")


def _spell_cooldown_key(spell_id: str) -> str:
    return f"spell:{spell_id}"


def _ability_cooldown_key(ability_id: str) -> str:
    return f"ability:{ability_id}"


def _get_cooldowns(caster: Entity) -> dict[str, int]:
    """Get the cooldown dict for this caster."""
    if caster.kind == "player":
        player = caster.get("Player")
        if player is None:
            player = Player()
            caster.components["Player"] = player
        return player.cooldowns
    else:
        ai = caster.get("AI")
        if ai is None:
            ai = AI()
            caster.components["AI"] = ai
        return ai.cooldowns


def _set_cooldown(caster: Entity, key: str, turns: int) -> None:
    cd = _get_cooldowns(caster)
    cd[key] = max(0, turns)


def _get_cooldown(caster: Entity, key: str) -> int:
    cd = _get_cooldowns(caster)
    return cd.get(key, 0)


def _tick_cooldowns(caster: Entity) -> None:
    """Decrement cooldowns by 1 (called by turn system)."""
    cd = _get_cooldowns(caster)
    for key in list(cd.keys()):
        cd[key] = max(0, cd[key] - 1)
        if cd[key] == 0:
            cd.pop(key, None)


def known_spells(state: GameState) -> list[str]:
    """Return the list of spell IDs the player knows."""
    spellbook = state.player.get("Spellbook")
    if spellbook is None:
        return []
    return list(spellbook.spells)


def can_cast(state: GameState, caster: Entity, spell_id: str) -> bool:
    """Check if caster can cast the given spell right now."""
    spell = _get_spell(spell_id)
    if spell is None:
        return False

    # Check if caster knows the spell
    if caster.kind == "player":
        spellbook = caster.get("Spellbook")
        if spellbook is None or spell_id not in spellbook.spells:
            # Monsters can cast spells they don't "know" if they have them in abilities
            pass

    # Check cooldown
    if _get_cooldown(caster, _spell_cooldown_key(spell_id)) > 0:
        return False

    # Check MP
    mp_cost = int(spell.get("mp", 0))
    if mp_cost > 0:
        stats = caster.get("Stats")
        if stats is None or stats.mp < mp_cost:
            return False

    # Check HP cost
    hp_cost = int(spell.get("hp_cost", 0))
    if hp_cost > 0:
        stats = caster.get("Stats")
        if stats is None or stats.hp - hp_cost <= 0:  # Can't cast if it would kill you
            return False

    # Check silenced
    statuses = caster.get("StatusSet")
    if statuses and statuses.has("silenced"):
        return False

    return True


def _get_target_pos(state: GameState, caster: Entity, spell: dict,
                    target_pos: Point | None, target_id: int | None) -> Point | None:
    """Resolve the target position for a spell."""
    target_type = spell.get("target", "enemy")

    if target_type == "self":
        return Point(caster.x, caster.y)

    if target_type == "self_random":
        # Find a random walkable tile within range
        rng = _get_caster_rng(state, caster)
        range_val = int(spell.get("range", 0))
        candidates = []
        for y in range(max(0, caster.y - range_val), min(state.height, caster.y + range_val + 1)):
            for x in range(max(0, caster.x - range_val), min(state.width, caster.x + range_val + 1)):
                if chebyshev((x, y), (caster.x, caster.y)) <= range_val:
                    if state.free_at((x, y)):
                        candidates.append(Point(x, y))
        if candidates:
            return rng.choice(candidates)
        return Point(caster.x, caster.y)

    if target_id is not None:
        target = state.entity(target_id)
        if target and target.alive:
            return Point(target.x, target.y)

    if target_pos is not None:
        return Point(int(target_pos[0]), int(target_pos[1]))

    # Auto-target for enemy spells
    if target_type == "enemy":
        range_val = int(spell.get("range", 0))
        # Prefer visible hostile monsters in range
        for monster in state.monsters(hostile=True):
            if chebyshev(monster.pos, caster.pos) <= range_val:
                if state.los(caster.pos, monster.pos):
                    return Point(monster.x, monster.y)
        # Fallback: nearest hostile in range (even without LOS)
        nearest = state.nearest_monster(caster.pos, range_val, hostile=True)
        if nearest:
            return Point(nearest.x, nearest.y)

    # For tile-targeted spells without explicit target, target caster's position
    if target_type == "tile":
        return Point(caster.x, caster.y)

    if target_type == "ally":
        # Find friendly monster or self
        if caster.kind == "player":
            return Point(caster.x, caster.y)
        # For monster casters, find other friendly monsters
        for monster in state.monsters(hostile=False):
            if monster.eid != caster.eid and chebyshev(monster.pos, caster.pos) <= int(spell.get("range", 0)):
                return Point(monster.x, monster.y)
        return Point(caster.x, caster.y)

    return Point(caster.x, caster.y)


def _check_range_and_los(state: GameState, caster: Entity, spell: dict, target: Point) -> bool:
    """Validate range and line of sight for a spell."""
    range_val = int(spell.get("range", 0))
    dist = chebyshev(caster.pos, target)

    if dist > range_val:
        return False

    target_type = spell.get("target", "enemy")
    # Self-targeted and self_random don't need LOS
    if target_type in ("self", "self_random"):
        return True

    # Tile-targeted spells need LOS to the target tile
    if target_type == "tile":
        return state.los(caster.pos, target)

    # Enemy/ally targeted spells need LOS to the target entity
    target_entity = state.entity_at(target, blocking=True)
    if target_entity:
        return state.los(caster.pos, target_entity.pos)

    return state.los(caster.pos, target)


def _get_aoe_targets(state: GameState, center: Point, radius: int,
                     caster: Entity, spell: dict) -> list[Entity]:
    """Get all entities affected by an AoE spell."""
    if radius <= 0:
        # Single target at center
        entity = state.entity_at(center, blocking=True)
        return [entity] if entity and entity.alive else []

    targets = []
    for entity in state.entities.values():
        if not entity.alive:
            continue
        if entity.eid == caster.eid and spell.get("target") != "self":
            continue  # Don't hit self unless self-targeted
        dist = chebyshev(entity.pos, center)
        if dist <= radius:
            targets.append(entity)
    return targets


def _apply_spell_effects(state: GameState, caster: Entity, target: Entity,
                         spell: dict, rng: Rng, potency: int = 1) -> None:
    """Apply status effects from a spell to a target."""
    effects = spell.get("effects", [])
    for eff in effects:
        status_kind = eff.get("status")
        chance = float(eff.get("chance", 1.0))
        turns = int(eff.get("turns", 3))
        eff_potency = int(eff.get("potency", 1)) * potency

        if not status_kind:
            continue

        if rng.chance(chance):
            # Directly add status to target's StatusSet (inline since status.py not yet implemented)
            statuses = target.get("StatusSet")
            if statuses is None:
                statuses = StatusSet()
                target.components["StatusSet"] = statuses
            # Check if status already exists, if so refresh/extend
            existing = statuses.get(status_kind)
            if existing:
                existing.turns = max(existing.turns, turns)
                existing.potency = max(existing.potency, eff_potency)
            else:
                statuses.effects.append(Status(kind=status_kind, turns=turns, potency=eff_potency, source_id=caster.eid))
            state.emit("status", pos=(target.x, target.y), status=status_kind, applied=True)


def _deal_spell_damage(state: GameState, caster: Entity, target: Entity,
                       spell: dict, rng: Rng, base_damage: int,
                       distance_from_center: int = 0) -> int:
    """Apply damage to a target from a spell, with AoE falloff."""
    element = spell.get("element", "physical")
    radius = int(spell.get("radius", 0))

    # Apply AoE falloff: damage decreases with distance from center
    if radius > 0 and distance_from_center > 0:
        falloff = 1.0 - (distance_from_center / (radius + 1)) * 0.5  # 50% falloff at edge
        base_damage = max(1, int(base_damage * falloff))

    # Apply elemental resistance
    mult = damage_multiplier(state, target, element)
    final_damage = max(1, int(base_damage * mult))

    # Apply damage
    from game.systems.combat import apply_damage
    dealt = apply_damage(state, target, final_damage, element=element, source=caster,
                         tags=("spell", spell.get("school", "magic")))

    # Lifesteal
    lifesteal = float(spell.get("lifesteal", 0.0))
    if lifesteal > 0 and dealt > 0:
        heal_amount = int(dealt * lifesteal)
        from game.systems.combat import heal
        heal(state, caster, heal_amount, source=spell.get("id", "spell"))
        state.emit("heal", pos=(caster.x, caster.y), amount=heal_amount, target=caster.eid)

    # Apply status effects
    _apply_spell_effects(state, caster, target, spell, rng)

    return dealt


def _cast_damage_spell(state: GameState, caster: Entity, spell: dict,
                       target_pos: Point, rng: Rng, free: bool, spell_id: str) -> bool:
    """Cast a damage spell."""
    radius = int(spell.get("radius", 0))
    dice = spell.get("dice", "1d4")
    element = spell.get("element", "physical")
    glyph = spell.get("glyph", "*")
    color = spell.get("color", "#ffffff")

    targets = _get_aoe_targets(state, target_pos, radius, caster, spell)
    if not targets:
        state.log(f"The {spell.get('name', 'spell')} fizzles with no target.", "#888888")
        return False

    # Emit spell event
    state.emit("spell", name=spell.get("name", spell_id), pos=(target_pos.x, target_pos.y), color=color)

    # Emit projectile/beam/burst visual events
    target_type = spell.get("target", "enemy")
    if target_type == "enemy" and radius == 0:
        # Single-target projectile
        path = [Point(int(p.x), int(p.y)) for p in
                __import__("game.core.geom", fromlist=["bresenham"]).bresenham(caster.pos, target_pos)]
        state.emit("projectile", path=path, glyph=glyph, color=color, speed=12)
    elif radius > 0:
        # AoE burst
        state.emit("burst", pos=(target_pos.x, target_pos.y), radius=radius, color=color, glyph=glyph)

    hit_any = False
    for target in targets:
        dist = chebyshev(target.pos, target_pos)
        damage = roll_dice(dice, rng)
        dealt = _deal_spell_damage(state, caster, target, spell, rng, damage, dist)
        if dealt > 0:
            hit_any = True
            state.emit("damage", pos=(target.x, target.y), amount=dealt, element=element, target=target.eid)
            state.emit("float", pos=(target.x, target.y), text=str(dealt), color=color)

    # Log
    if hit_any:
        names = ", ".join(t.name for t in targets[:3])
        if len(targets) > 3:
            names += f" and {len(targets) - 3} more"
        state.log(f"{caster.name} casts {spell.get('name', 'a spell')}, hitting {names}!", color)
    else:
        state.log(f"{caster.name}'s {spell.get('name', 'spell')} misses!", "#888888")

    return True


def _cast_heal_spell(state: GameState, caster: Entity, spell: dict,
                     target_pos: Point, rng: Rng, free: bool, spell_id: str) -> bool:
    """Cast a healing spell."""
    dice = spell.get("dice", "1d4")
    target_type = spell.get("target", "self")

    if target_type == "self":
        target = caster
    elif target_type == "ally":
        target = state.entity_at(target_pos, blocking=True)
        if target is None or not target.alive:
            target = caster
    else:
        target = caster

    heal_amount = roll_dice(dice, rng)
    from game.systems.combat import heal
    actual = heal(state, target, heal_amount, source=spell.get("id", "spell"))

    color = spell.get("color", "#8fd8a8")
    state.emit("spell", name=spell.get("name", spell_id), pos=(target.x, target.y), color=color)
    state.emit("heal", pos=(target.x, target.y), amount=actual, target=target.eid)
    state.emit("float", pos=(target.x, target.y), text=f"+{actual}", color=color)

    state.log(f"{caster.name} casts {spell.get('name', 'heal')} and recovers {actual} HP!", color)
    return True


def _cast_buff_spell(state: GameState, caster: Entity, spell: dict,
                     target_pos: Point, rng: Rng, free: bool, spell_id: str) -> bool:
    """Cast a buff spell."""
    target_type = spell.get("target", "self")

    if target_type == "self":
        targets = [caster]
    elif target_type == "ally":
        target = state.entity_at(target_pos, blocking=True)
        targets = [target] if target and target.alive else [caster]
    else:
        targets = [caster]

    color = spell.get("color", "#e0b45c")
    state.emit("spell", name=spell.get("name", spell_id), pos=(target_pos.x, target_pos.y), color=color)

    for target in targets:
        _apply_spell_effects(state, caster, target, spell, rng)
        for eff in spell.get("effects", []):
            status_kind = eff.get("status")
            if status_kind:
                state.log(f"{target.name} gains {status_kind}!", color)

    return True


def _cast_debuff_spell(state: GameState, caster: Entity, spell: dict,
                       target_pos: Point, rng: Rng, free: bool, spell_id: str) -> bool:
    """Cast a debuff spell (AoE or single target)."""
    radius = int(spell.get("radius", 0))
    color = spell.get("color", "#8f7fbf")

    targets = _get_aoe_targets(state, target_pos, radius, caster, spell)
    if not targets:
        state.log(f"The {spell.get('name', 'spell')} finds no mark.", "#888888")
        return False

    state.emit("spell", name=spell.get("name", spell_id), pos=(target_pos.x, target_pos.y), color=color)
    if radius > 0:
        state.emit("burst", pos=(target_pos.x, target_pos.y), radius=radius, color=color, glyph=spell.get("glyph", "?"))

    for target in targets:
        _apply_spell_effects(state, caster, target, spell, rng)
        for eff in spell.get("effects", []):
            status_kind = eff.get("status")
            if status_kind:
                state.emit("status", pos=(target.x, target.y), status=status_kind, applied=True)
                state.log(f"{target.name} is afflicted with {status_kind}!", color)

    return True


def _cast_teleport_spell(state: GameState, caster: Entity, spell: dict,
                         target_pos: Point, rng: Rng, free: bool, spell_id: str) -> bool:
    """Cast a teleport/blink spell."""
    target_type = spell.get("target", "tile")

    if target_type == "self_random":
        # Random teleport within range
        range_val = int(spell.get("range", 10))
        candidates = []
        for y in range(max(0, caster.y - range_val), min(state.height, caster.y + range_val + 1)):
            for x in range(max(0, caster.x - range_val), min(state.width, caster.x + range_val + 1)):
                if chebyshev((x, y), (caster.x, caster.y)) <= range_val:
                    if state.free_at((x, y)):
                        candidates.append(Point(x, y))
        if not candidates:
            state.log("Nowhere to blink to.", "#888888")
            return False
        target_pos = rng.choice(candidates)

    # Validate destination
    if not state.free_at(target_pos):
        # Try to find a nearby free tile
        free_pos = state.find_free_near(target_pos, 3)
        if free_pos is None:
            state.log("The way is blocked.", "#888888")
            return False
        target_pos = free_pos

    # Emit teleport visual
    color = spell.get("color", "#c07fff")
    glyph = spell.get("glyph", "◌")
    state.emit("spell", name=spell.get("name", spell_id), pos=(target_pos.x, target_pos.y), color=color)
    state.emit("flash", color=color)

    old_pos = Point(caster.x, caster.y)
    state.move(caster, target_pos)

    # Apply any effects (e.g., shadow_step invisibility)
    _apply_spell_effects(state, caster, caster, spell, rng)

    # Recompute FOV for player
    if caster.kind == "player":
        from game.world.fov import compute_fov
        compute_fov(state)

    state.log(f"{caster.name} {spell.get('name', 'blinks')} to {target_pos.x},{target_pos.y}!", color)
    return True


def _cast_summon_spell(state: GameState, caster: Entity, spell: dict,
                       target_pos: Point, rng: Rng, free: bool, spell_id: str) -> bool:
    """Cast a summon spell."""
    summon_id = spell.get("summon")
    duration = int(spell.get("duration", 100))
    count = int(spell.get("count", 1))

    if not summon_id:
        state.log("The summoning fails — nothing answers.", "#888888")
        return False

    # Find valid spawn positions near target
    positions = []
    for _ in range(count):
        pos = state.find_free_near(target_pos, 2)
        if pos is None:
            break
        positions.append(pos)

    if not positions:
        state.log("No room to summon.", "#888888")
        return False

    color = spell.get("color", "#b8a0d8")
    state.emit("spell", name=spell.get("name", spell_id), pos=(target_pos.x, target_pos.y), color=color)

    summoned = []
    for pos in positions:
        # Make the summoned monster friendly to the caster
        monster = factory.make_monster(state, summon_id, pos, rng, state.depth, boss=False, name_suffix="")
        ai = monster.get("AI")
        if ai:
            ai.friendly = True
            ai.pack_id = caster.eid if caster.kind == "player" else ai.pack_id
            ai.state = "hunting"
        # Add timer component for duration
        from game.entities.components import Timer
        timer = Timer(values={"summon_duration": duration})
        monster.components["Timer"] = timer
        summoned.append(monster)

    names = ", ".join(m.name for m in summoned)
    state.log(f"{caster.name} summons {names}!", color)
    return True


def cast_spell(state: GameState, caster: Entity, spell_id: str,
               target_pos: tuple[int, int] | Point | None = None,
               target_id: int | None = None, *, free: bool = False) -> bool:
    """Cast a spell.

    Args:
        state: The game state.
        caster: The entity casting the spell.
        spell_id: The ID of the spell to cast.
        target_pos: Optional target position (tile coordinates).
        target_id: Optional target entity ID.
        free: If True, don't spend MP/HP or trigger cooldown (for items/wands).

    Returns:
        True if the spell was cast successfully, False otherwise.
    """
    spell = _get_spell(spell_id)
    if spell is None:
        return False

    if not free and not can_cast(state, caster, spell_id):
        return False

    rng = _get_caster_rng(state, caster)

    # Resolve target
    target = _get_target_pos(state, caster, spell,
                             Point(*target_pos) if target_pos else None, target_id)
    if target is None:
        return False

    # Check range and LOS
    if not _check_range_and_los(state, caster, spell, target):
        if caster.kind == "player":
            state.log("Target out of range or blocked.", "#ff8c42")
        return False

    # Pay costs
    if not free:
        mp_cost = int(spell.get("mp", 0))
        hp_cost = int(spell.get("hp_cost", 0))
        stats = caster.get("Stats")
        if stats:
            if mp_cost > 0:
                stats.mp = max(0, stats.mp - mp_cost)
            if hp_cost > 0:
                from game.systems.combat import apply_damage
                apply_damage(state, caster, hp_cost, element="physical", source=caster, tags=("spell_cost",))

        # Set cooldown
        cooldown = int(spell.get("cooldown", 0))
        if cooldown > 0:
            _set_cooldown(caster, _spell_cooldown_key(spell_id), cooldown)

    # Dispatch by spell kind
    kind = spell.get("kind", "damage")
    success = False

    if kind == "damage":
        success = _cast_damage_spell(state, caster, spell, target, rng, free, spell_id)
    elif kind == "heal":
        success = _cast_heal_spell(state, caster, spell, target, rng, free, spell_id)
    elif kind == "buff":
        success = _cast_buff_spell(state, caster, spell, target, rng, free, spell_id)
    elif kind == "debuff":
        success = _cast_debuff_spell(state, caster, spell, target, rng, free, spell_id)
    elif kind == "teleport":
        success = _cast_teleport_spell(state, caster, spell, target, rng, free, spell_id)
    elif kind == "summon":
        success = _cast_summon_spell(state, caster, spell, target, rng, free, spell_id)
    else:
        state.log(f"Unknown spell kind: {kind}", "#ff5f5f")
        return False

    return success


def use_ability(state: GameState, caster: Entity | None = None,
                ability_id: str | None = None, target_pos: tuple[int, int] | Point | None = None) -> bool:
    """Use a class ability.

    Abilities are defined in the class definition and mirror spell mechanics.
    """
    if caster is None:
        caster = state.player

    if ability_id is None:
        # Get the class ability from the player's class
        player = caster.get("Player")
        if player is None:
            return False
        class_def = CONTENT.class_def(player.class_id)
        if class_def is None:
            return False
        ability = class_def.get("ability", {})
        ability_id = ability.get("id")
        if not ability_id:
            return False
        # Use the ability definition directly
        ability_data = ability
    else:
        # Look up ability from content (might be in spells or classes)
        class_def = None
        player = caster.get("Player")
        if player:
            class_def = CONTENT.class_def(player.class_id)
        if class_def:
            ability = class_def.get("ability", {})
            if ability.get("id") == ability_id:
                ability_data = ability
            else:
                # Try spells
                spell = _get_spell(ability_id)
                if spell:
                    return cast_spell(state, caster, ability_id, target_pos)
                return False
        else:
            return False

    # Check cooldown
    if _get_cooldown(caster, _ability_cooldown_key(ability_id)) > 0:
        if caster.kind == "player":
            state.log("Ability not ready.", "#ff8c42")
        return False

    rng = _get_caster_rng(state, caster)

    # Resolve target
    range_val = int(ability_data.get("range", 0))
    if target_pos is None:
        if range_val == 0:
            target = Point(caster.x, caster.y)
        else:
            # Auto-target nearest enemy
            target = None
            for monster in state.monsters(hostile=True):
                if chebyshev(monster.pos, caster.pos) <= range_val:
                    if state.los(caster.pos, monster.pos):
                        target = Point(monster.x, monster.y)
                        break
            if target is None:
                target = Point(caster.x, caster.y)
    else:
        target = Point(*target_pos)

    # Check range
    if chebyshev(caster.pos, target) > range_val:
        if caster.kind == "player":
            state.log("Out of range.", "#ff8c42")
        return False

    # Pay MP cost (abilities usually have mp=0)
    mp_cost = int(ability_data.get("mp", 0))
    if mp_cost > 0:
        stats = caster.get("Stats")
        if stats and stats.mp >= mp_cost:
            stats.mp -= mp_cost
        else:
            return False

    # Set cooldown
    cooldown = int(ability_data.get("cooldown", 0))
    if cooldown > 0:
        _set_cooldown(caster, _ability_cooldown_key(ability_id), cooldown)

    # Execute ability based on kind
    kind = ability_data.get("kind", "buff")
    color = ability_data.get("color", "#e0b45c")
    glyph = ability_data.get("glyph", "✧")

    state.emit("spell", name=ability_data.get("name", ability_id), pos=(target.x, target.y), color=color)

    success = False
    if kind == "damage":
        # Convert ability to spell-like dict
        spell_like = {
            "id": ability_id, "name": ability_data.get("name", "Ability"),
            "kind": "damage", "dice": ability_data.get("dice", "1d6"),
            "element": ability_data.get("element", "physical"),
            "radius": int(ability_data.get("radius", 0)),
            "target": "tile" if ability_data.get("radius", 0) > 0 else "enemy",
            "glyph": glyph, "color": color,
            "effects": ability_data.get("effects", []),
        }
        success = _cast_damage_spell(state, caster, spell_like, target, rng, free=True, spell_id=ability_id)
    elif kind == "buff":
        spell_like = {
            "id": ability_id, "name": ability_data.get("name", "Ability"),
            "kind": "buff", "target": "self", "radius": 0,
            "effects": ability_data.get("effects", []),
            "color": color,
        }
        success = _cast_buff_spell(state, caster, spell_like, target, rng, free=True, spell_id=ability_id)
    elif kind == "teleport":
        spell_like = {
            "id": ability_id, "name": ability_data.get("name", "Ability"),
            "kind": "teleport", "target": "tile", "range": range_val,
            "color": color, "glyph": glyph,
            "effects": ability_data.get("effects", []),
        }
        success = _cast_teleport_spell(state, caster, spell_like, target, rng, free=True, spell_id=ability_id)
    elif kind == "summon":
        spell_like = {
            "id": ability_id, "name": ability_data.get("name", "Ability"),
            "kind": "summon", "target": "tile", "range": range_val,
            "summon": ability_data.get("summon"),
            "duration": int(ability_data.get("duration", 100)),
            "count": int(ability_data.get("count", 1)),
            "color": color, "glyph": glyph,
        }
        success = _cast_summon_spell(state, caster, spell_like, target, rng, free=True, spell_id=ability_id)
    else:
        state.log(f"Unknown ability kind: {kind}", "#ff5f5f")
        return False

    return success


# Export cooldown ticking for the turn system
def tick_spell_cooldowns(state: GameState) -> None:
    """Decrement all spell/ability cooldowns for the player."""
    _tick_cooldowns(state.player)
    # Also tick monster cooldowns
    for monster in state.monsters(hostile=True):
        _tick_cooldowns(monster)


__all__ = [
    "cast_spell", "use_ability", "can_cast", "known_spells", "tick_spell_cooldowns",
]