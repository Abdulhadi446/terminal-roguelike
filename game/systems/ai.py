"""Monster AI system: behavior execution, boss phase checks.

Supports all documented AI behaviors: melee, pack, archer, caster, thief,
ghost, mimic, regenerator, exploder, summoner, ambusher, patrol, sleeping,
morale/fleeing, pack alert. Uses A* pathfinding, LOS/FOV, ranged target
selection, cooldowns, status gating.
"""
from __future__ import annotations

import math
from typing import TYPE_CHECKING

from game.core.geom import Point, astar, bresenham, chebyshev, manhattan
from game.core.state import GameState
from game.core.ecs import Entity
from game.entities.components import AI, Attack, Attacks, Stats, StatusSet
from game.systems.noise import propagate_alert

if TYPE_CHECKING:
    from game.systems.magic import cast_spell


def monster_act(state: GameState, monster: Entity) -> None:
    """Execute one action for a monster. Does not advance time."""
    if not monster.alive:
        return

    ai = monster.components.get("AI")
    if not isinstance(ai, AI):
        return

    # Status gating
    statuses = monster.components.get("StatusSet")
    if isinstance(statuses, StatusSet):
        if statuses.has("stunned") or statuses.has("frozen"):
            return  # Skip turn
        if statuses.has("confused"):
            _act_confused(state, monster)
            return

    behavior = ai.behavior

    # Dispatch to behavior
    if behavior == "melee":
        _act_melee(state, monster, ai)
    elif behavior == "pack":
        _act_pack(state, monster, ai)
    elif behavior == "archer":
        _act_archer(state, monster, ai)
    elif behavior == "caster":
        _act_caster(state, monster, ai)
    elif behavior == "thief":
        _act_thief(state, monster, ai)
    elif behavior == "ghost":
        _act_ghost(state, monster, ai)
    elif behavior == "mimic":
        _act_mimic(state, monster, ai)
    elif behavior == "regenerator":
        _act_regenerator(state, monster, ai)
    elif behavior == "exploder":
        _act_exploder(state, monster, ai)
    elif behavior == "summoner":
        _act_summoner(state, monster, ai)
    elif behavior == "ambusher":
        _act_ambusher(state, monster, ai)
    elif behavior == "patrol":
        _act_patrol(state, monster, ai)
    elif behavior == "sleeping":
        _act_sleeping(state, monster, ai)
    else:
        _act_melee(state, monster, ai)

    # Morale check
    _check_morale(state, monster, ai)

    # Cooldowns are decremented in tick_world, not here


def _act_melee(state: GameState, monster: Entity, ai: AI) -> None:
    """Standard melee: move toward target and attack."""
    target = _get_target(state, monster, ai)
    if not target:
        _wander(state, monster, ai)
        return

    dist = chebyshev((monster.x, monster.y), (target.x, target.y))

    if dist <= 1:
        # Adjacent - attack
        from game.systems.combat import attack
        attack(state, monster, target)
        return

    # Move toward target
    _move_toward(state, monster, ai, target)


def _act_pack(state: GameState, monster: Entity, ai: AI) -> None:
    """Pack behavior: flank, avoid crowding, coordinate."""
    target = _get_target(state, monster, ai)
    if not target:
        _wander(state, monster, ai)
        return

    # Find pack mates nearby
    pack_mates = []
    for entity in state.entities.values():
        if entity.kind != "monster" or not entity.alive or entity is monster:
            continue
        other_ai = entity.components.get("AI")
        if isinstance(other_ai, AI) and other_ai.pack_id == ai.pack_id:
            pack_mates.append(entity)

    dist = chebyshev((monster.x, monster.y), (target.x, target.y))

    if dist <= 1:
        # Check crowding - don't attack if too many allies adjacent
        adjacent_allies = sum(1 for m in pack_mates if chebyshev((m.x, m.y), (target.x, target.y)) <= 1)
        if adjacent_allies < 2:
            from game.systems.combat import attack
            attack(state, monster, target)
        return

    # Flank: try to approach from a different angle than pack mates
    _move_toward(state, monster, ai, target, avoid=pack_mates)


def _act_archer(state: GameState, monster: Entity, ai: AI) -> None:
    """Archer: keep distance, use ranged attacks."""
    target = _get_target(state, monster, ai)
    if not target:
        _wander(state, monster, ai)
        return

    attacks_comp = monster.components.get("Attacks")
    ranged_attacks = []
    if attacks_comp:
        for atk in attacks_comp.list:
            if atk.range > 1:
                ranged_attacks.append(atk)

    dist = chebyshev((monster.x, monster.y), (target.x, target.y))
    preferred_range = 5

    if dist <= preferred_range and dist > 1:
        # Back away if too close
        _move_away(state, monster, ai, target)
        return

    if dist <= 1:
        # Too close, try to disengage
        _move_away(state, monster, ai, target)
        return

    # At good range - shoot
    if ranged_attacks and state.los((monster.x, monster.y), (target.x, target.y)):
        from game.systems.combat import attack
        attack(state, monster, target, attack=ranged_attacks[0], ranged=True)
        return

    # Move to better position
    _move_toward(state, monster, ai, target)


def _act_caster(state: GameState, monster: Entity, ai: AI) -> None:
    """Caster: keep distance, use spells from spellbook."""
    target = _get_target(state, monster, ai)
    if not target:
        _wander(state, monster, ai)
        return

    spellbook = monster.components.get("Spellbook")
    if not spellbook or not spellbook.spells:
        _act_melee(state, monster, ai)
        return

    # Check cooldowns
    available_spells = [s for s in spellbook.spells if spellbook.cooldowns.get(s, 0) == 0]
    if not available_spells:
        _move_toward(state, monster, ai, target)
        return

    dist = chebyshev((monster.x, monster.y), (target.x, target.y))

    if dist <= 1:
        _move_away(state, monster, ai, target)
        return

    # Try to cast a spell
    from game.core.data import CONTENT
    for spell_id in available_spells:
        spell = CONTENT.spell(spell_id)
        if not spell:
            continue
        spell_range = spell.get("range", 5)
        if dist <= spell_range and state.los((monster.x, monster.y), (target.x, target.y)):
            # Lazy import to avoid cycle
            try:
                from game.systems.magic import cast_spell
                if cast_spell(state, monster, spell_id, target_pos=(target.x, target.y)):
                    spellbook.cooldowns[spell_id] = spell.get("cooldown", 3)
                    return
            except Exception:
                pass

    # Move to casting position
    _move_toward(state, monster, ai, target)


def _act_thief(state: GameState, monster: Entity, ai: AI) -> None:
    """Thief: steal item then flee."""
    target = _get_target(state, monster, ai)
    if not target:
        _wander(state, monster, ai)
        return

    dist = chebyshev((monster.x, monster.y), (target.x, target.y))

    if dist <= 1 and not ai.stolen:
        # Steal
        _steal_item(state, monster, target)
        ai.stolen.append(target.eid)  # Track stolen from
        # Flee after stealing
        _move_away(state, monster, ai, target)
        return

    if ai.stolen:
        # Already stole, keep fleeing
        _move_away(state, monster, ai, target)
        return

    _move_toward(state, monster, ai, target)


def _act_ghost(state: GameState, monster: Entity, ai: AI) -> None:
    """Ghost: phase through walls with bounded frequency."""
    target = _get_target(state, monster, ai)
    if not target:
        _wander(state, monster, ai)
        return

    # Phase cooldown
    phase_cd = ai.cooldowns.get("phase", 0)
    can_phase = phase_cd == 0

    dist = chebyshev((monster.x, monster.y), (target.x, target.y))

    if dist <= 1:
        from game.systems.combat import attack
        attack(state, monster, target)
        return

    # Try to pathfind normally first
    path = _find_path(state, monster, target, allow_phase=False)
    if path:
        next_pos = path[0]
        state.move(monster, (next_pos.x, next_pos.y))
        return

    # No normal path - try phasing
    if can_phase:
        path = _find_path(state, monster, target, allow_phase=True)
        if path:
            ai.cooldowns["phase"] = 4  # Phase cooldown
            next_pos = path[0]
            state.move(monster, (next_pos.x, next_pos.y))
            state.emit("ambient", type="phase", pos=(monster.x, monster.y))
            return

    _wander(state, monster, ai)


def _act_mimic(state: GameState, monster: Entity, ai: AI) -> None:
    """Mimic: disguised as item until adjacent."""
    # Check if player is adjacent
    player = state.player_or_none
    if not player or not player.alive:
        return
    dist = chebyshev((monster.x, monster.y), (player.x, player.y))

    if dist <= 1:
        # Reveal and attack
        if ai.state != "hunting":
            ai.state = "hunting"
            monster.glyph = "M"
            monster.color = "#ff5f5f"
            state.emit("message", text="The item reveals itself as a mimic!", color="#ff5f5f")
            state.emit("ambient", type="mimic_reveal", pos=(monster.x, monster.y))
        from game.systems.combat import attack
        attack(state, monster, player)
        return

    # Still disguised - don't move
    if ai.state == "sleeping":
        return

    # If player got close but not adjacent, reveal
    if dist <= 3:
        ai.state = "hunting"
        monster.glyph = "M"
        monster.color = "#ff5f5f"


def _act_regenerator(state: GameState, monster: Entity, ai: AI) -> None:
    """Regenerator: normal melee but heals each turn."""
    # Regen is handled by Regen component in tick_world
    _act_melee(state, monster, ai)


def _act_exploder(state: GameState, monster: Entity, ai: AI) -> None:
    """Exploder: moves to player and explodes on death (handled in combat.kill)."""
    _act_melee(state, monster, ai)


def _act_summoner(state: GameState, monster: Entity, ai: AI) -> None:
    """Summoner: keeps distance, spawns minions on cooldown."""
    target = _get_target(state, monster, ai)
    if not target:
        _wander(state, monster, ai)
        return

    # Summon cooldown
    summon_cd = ai.cooldowns.get("summon", 0)
    dist = chebyshev((monster.x, monster.y), (target.x, target.y))

    if summon_cd == 0 and dist <= 8:
        # Try to summon
        _summon_minion(state, monster, ai)
        ai.cooldowns["summon"] = 8
        return

    if dist <= 2:
        _move_away(state, monster, ai, target)
        return

    _move_toward(state, monster, ai, target)


def _act_ambusher(state: GameState, monster: Entity, ai: AI) -> None:
    """Ambusher: waits hidden until player is close, then strikes."""
    player = state.player_or_none
    if not player or not player.alive:
        return
    dist = chebyshev((monster.x, monster.y), (player.x, player.y))

    if ai.state == "sleeping":
        if dist <= ai.sight:
            ai.state = "hunting"
            state.emit("ambient", type="ambush", pos=(monster.x, monster.y))
        return

    if dist <= 1:
        from game.systems.combat import attack
        attack(state, monster, player)
        return

    _move_toward(state, monster, ai, player)


def _act_patrol(state: GameState, monster: Entity, ai: AI) -> None:
    """Patrol: follows patrol route, switches to hunting if player seen."""
    player = state.player_or_none
    if not player or not player.alive:
        return
    dist = chebyshev((monster.x, monster.y), (player.x, player.y))

    if dist <= ai.sight and state.los((monster.x, monster.y), (player.x, player.y)):
        ai.state = "hunting"
        ai.target_id = player.eid
        _act_melee(state, monster, ai)
        return

    if ai.state == "hunting":
        _act_melee(state, monster, ai)
        return

    # Follow patrol route
    if ai.patrol:
        current_idx = ai.memory.get("patrol_index", 0)
        target_pos = ai.patrol[current_idx]
        if chebyshev((monster.x, monster.y), target_pos) <= 1:
            current_idx = (current_idx + 1) % len(ai.patrol)
            ai.memory["patrol_index"] = current_idx
            target_pos = ai.patrol[current_idx]

        path = _find_path(state, monster, target_pos)
        if path:
            next_pos = path[0]
            state.move(monster, (next_pos.x, next_pos.y))


def _act_sleeping(state: GameState, monster: Entity, ai: AI) -> None:
    """Sleeping: does nothing until woken by noise or player proximity."""
    player = state.player_or_none
    if not player or not player.alive:
        return
    dist = chebyshev((monster.x, monster.y), (player.x, player.y))

    if dist <= ai.sight and state.los((monster.x, monster.y), (player.x, player.y)):
        ai.state = "idle"
        ai.awake = True
        ai.target_id = player.eid


def _get_target(state: GameState, monster: Entity, ai: AI) -> Entity | None:
    """Get the current target for the monster."""
    if ai.target_id:
        target = state.entity(ai.target_id)
        if target and target.alive:
            return target
        ai.target_id = None

    # Default to player
    player = state.player_or_none
    if player and player.alive:
        ai.target_id = player.eid
        return player
    return None


def _move_toward(
    state: GameState,
    monster: Entity,
    ai: AI,
    target: Entity,
    avoid: list[Entity] | None = None,
) -> None:
    """Move monster one step toward target using A*."""
    path = _find_path(state, monster, target, avoid=avoid)
    if path:
        next_pos = path[0]
        # Check if next_pos is occupied by another monster
        blocking = state.entity_at((next_pos.x, next_pos.y), blocking=True, kind="monster")
        if blocking and blocking is not target:
            # Try to find alternative
            return
        state.move(monster, (next_pos.x, next_pos.y))


def _move_away(state: GameState, monster: Entity, ai: AI, target: Entity) -> None:
    """Move monster one step away from target."""
    # Find adjacent tile that increases distance
    best_dist = -1
    best_pos = None
    for dx, dy in [(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1)]:
        nx, ny = monster.x + dx, monster.y + dy
        if not state.map.in_bounds((nx, ny)):
            continue
        from game.systems.movement import passable
        if not passable(state, (nx, ny), ignore=monster):
            continue
        dist = chebyshev((nx, ny), (target.x, target.y))
        if dist > best_dist:
            best_dist = dist
            best_pos = (nx, ny)
    if best_pos:
        state.move(monster, best_pos)


def _find_path(
    state: GameState,
    monster: Entity,
    target: Entity | tuple[int, int],
    avoid: list[Entity] | None = None,
    allow_phase: bool = False,
) -> list[Point] | None:
    """Find path to target using A*."""
    if isinstance(target, Entity):
        goal = (target.x, target.y)
    else:
        goal = target

    start = (monster.x, monster.y)
    if start == goal:
        return []

    # Build passable function
    avoid_set = {e.eid for e in (avoid or [])}
    avoid_set.add(monster.eid)

    def passable(pos: Point) -> bool:
        if not state.map.in_bounds(pos):
            return False
        if not state.map.is_walkable(pos):
            return False
        if allow_phase:
            # Ghosts can phase through walls (but not chasms/void)
            tile = state.map.tile_at(pos)
            from game.world.tile import TileType
            if tile in (TileType.CHASM, TileType.VOID):
                return False
            return True
        # Check blocking entities
        blocking = state.entity_at(pos, blocking=True, kind="monster")
        if blocking and blocking.eid in avoid_set:
            return False
        # Check doors
        from game.world.tile import is_door, door_state
        if is_door(state.map.tile_at(pos)):
            ds = door_state(state.map.tile_at(pos))
            if ds in ("closed", "locked"):
                return False
        return True

    return astar(start, goal, passable, max_nodes=500)


def _wander(state: GameState, monster: Entity, ai: AI) -> None:
    """Random wander near home position."""
    if ai.home:
        hx, hy = ai.home
        # Try to return home if far
        if chebyshev((monster.x, monster.y), ai.home) > 10:
            path = _find_path(state, monster, ai.home)
            if path:
                next_pos = path[0]
                state.move(monster, (next_pos.x, next_pos.y))
            return

    # Random adjacent move
    import random
    dirs = [(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1)]
    random.shuffle(dirs)
    for dx, dy in dirs:
        nx, ny = monster.x + dx, monster.y + dy
        from game.systems.movement import passable
        if passable(state, (nx, ny), ignore=monster):
            state.move(monster, (nx, ny))
            break


def _steal_item(state: GameState, thief: Entity, target: Entity) -> None:
    """Steal a random item from target's inventory."""
    inv = target.components.get("Inventory")
    if not inv or not inv.items:
        return

    import random
    item_eid = random.choice(inv.items)
    item = state.entity(item_eid)
    if not item:
        return

    thief_inv = thief.components.get("Inventory")
    if not thief_inv:
        from game.entities.components import Inventory
        thief_inv = Inventory()
        thief.components["Inventory"] = thief_inv

    if len(thief_inv.items) >= thief_inv.capacity:
        return

    inv.items.remove(item_eid)
    thief_inv.items.append(item_eid)
    state.stash(item)

    state.emit("message", text=f"The {thief.name} steals your {item.name}!", color="#ffb347")
    state.emit("ambient", type="steal", pos=(thief.x, thief.y))


def _summon_minion(state: GameState, summoner: Entity, ai: AI) -> None:
    """Spawn a minion near the summoner."""
    from game.core.data import CONTENT
    from game.entities.factory import make_monster

    # Find a summonable monster (simplified)
    spawns = CONTENT.monsters_for(state.depth, state.biome_id)
    if not spawns:
        return

    import random
    base = random.choice(spawns)
    if base.get("boss_floor"):
        return

    # Find free spot near summoner
    spot = state.find_free_near((summoner.x, summoner.y), 2)
    if not spot:
        return

    rng = state.stream(f"summon:{summoner.eid}")
    minion = make_monster(state, base["id"], spot, rng, state.depth, pack_id=ai.pack_id)
    state.emit("ambient", type="summon", pos=spot)
    state.emit("message", text=f"The {summoner.name} summons a {minion.name}!", color="#c07fff")


def _check_morale(state: GameState, monster: Entity, ai: AI) -> None:
    """Check if monster should flee."""
    stats = monster.components.get("Stats")
    if not isinstance(stats, Stats):
        return

    hp_pct = stats.hp / max(1, stats.max_hp)
    if hp_pct <= ai.flee_at and ai.morale > 0:
        ai.state = "fleeing"
        ai.morale = 0
        state.emit("message", text=f"The {monster.name} flees in terror!", color="#ffb347")


def _act_confused(state: GameState, monster: Entity) -> None:
    """Confused monster acts randomly."""
    import random
    dirs = [(0,-1),(1,-1),(1,0),(1,1),(0,1),(-1,1),(-1,0),(-1,-1)]
    random.shuffle(dirs)
    for dx, dy in dirs:
        nx, ny = monster.x + dx, monster.y + dy
        from game.systems.movement import passable
        if passable(state, (nx, ny), ignore=monster):
            # 50% chance to attack if monster there
            target = state.entity_at((nx, ny), blocking=True, kind="monster")
            if target and target.alive and random.random() < 0.5:
                from game.systems.combat import attack
                attack(state, monster, target)
            else:
                state.move(monster, (nx, ny))
            break


def boss_phase_check(state: GameState, monster: Entity) -> None:
    """Check and handle boss phase transitions."""
    boss = monster.components.get("Boss")
    if not boss:
        return

    stats = monster.components.get("Stats")
    if not isinstance(stats, Stats):
        return

    hp_pct = stats.hp / max(1, stats.max_hp)

    # Check thresholds
    for i, threshold in enumerate(boss.thresholds):
        phase_num = i + 2  # phases are 1-indexed, thresholds start at phase 2
        if hp_pct <= threshold and boss.phase < phase_num:
            boss.phase = phase_num
            boss.enraged = True
            _apply_boss_phase(state, monster, boss, phase_num)


def _apply_boss_phase(state: GameState, monster: Entity, boss, phase: int) -> None:
    """Apply phase mechanics."""
    # Mechanics from boss data (indexed by phase-2, so phase 2 -> index 0)
    mech_index = phase - 2
    if 0 <= mech_index < len(boss.mechanics):
        mech = boss.mechanics[mech_index]
        mech_type = mech.get("type")

        if mech_type == "enrage":
            # Increase power/speed
            stats = monster.components.get("Stats")
            if stats:
                stats.power = int(stats.power * 1.5)
                stats.speed = int(stats.speed * 1.3)
            state.emit("message", text=f"The {monster.name} enters a rage!", color="#ff5f5f")
            state.emit("boss", boss=monster.eid, phase=phase, type="enrage")

        elif mech_type == "summon":
            # Summon minions
            count = mech.get("count", 2)
            for _ in range(count):
                _summon_minion(state, monster, monster.components.get("AI"))
            state.emit("boss", boss=monster.eid, phase=phase, type="summon")

        elif mech_type == "haste":
            add_status(state, monster, "haste", 20, 2)
            state.emit("boss", boss=monster.eid, phase=phase, type="haste")

        elif mech_type == "heal":
            amount = mech.get("amount", 50)
            from game.systems.combat import heal
            heal(state, monster, amount)
            state.emit("boss", boss=monster.eid, phase=phase, type="heal")

        elif mech_type == "flood":
            # Flood arena with hazard
            hazard = mech.get("hazard", "fire")
            from game.systems.magic import cast_spell
            # Simplified: just emit event
            state.emit("boss", boss=monster.eid, phase=phase, type="flood", hazard=hazard)

    state.emit("shake", strength=0.5)
    state.emit("flash", color="#ff5f5f")