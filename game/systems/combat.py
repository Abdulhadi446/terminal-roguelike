"""Combat system: attacks, damage, healing, status application, death, knockback.

All randomness comes from named RNG streams. Events are emitted for the UI layer.
No time is advanced here; the caller (turn system or UI action wrapper) handles that.
"""
from __future__ import annotations

import copy
from typing import TYPE_CHECKING

from game.core.events import GameEvent
from game.core.rng import Rng
from game.core.rules import (
    average_dice,
    crit_chance,
    damage_multiplier,
    effective_stat,
    hit_chance,
    mitigate,
    roll_dice,
    status_power,
)
from game.entities.components import Attack, Attacks, Stats, Status, StatusSet

if TYPE_CHECKING:
    from game.core.state import GameState
    from game.entities.components import Entity


def _get_attacks(entity) -> Attacks | None:
    return entity.components.get("Attacks")


def _choose_attack(attacks: Attacks, rng: Rng, *, ranged: bool | None) -> Attack | None:
    if not attacks or not attacks.list:
        return None
    candidates = []
    for atk in attacks.list:
        if ranged is None:
            candidates.append(atk)
        elif ranged and atk.range > 1:
            candidates.append(atk)
        elif not ranged and atk.range == 1:
            candidates.append(atk)
    if not candidates:
        return None
    return rng.choice(candidates)


def _get_weapon_attack(state, entity) -> Attack | None:
    """Get the attack from the entity's equipped weapon, if any."""
    from game.entities.components import Equipment, Item, EQUIP_SLOTS
    equipment = entity.components.get("Equipment")
    if not isinstance(equipment, Equipment):
        return None
    weapon_eid = equipment.slots.get("weapon")
    if not weapon_eid:
        return None
    weapon = state.entity(weapon_eid)
    if not weapon:
        return None
    item = weapon.components.get("Item")
    if not isinstance(item, Item):
        return None
    # Weapon may have a combat dict in meta or effect
    combat = item.meta.get("combat") or item.effect.get("combat")
    if not combat:
        return None
    return Attack(
        name=combat.get("name", "strike"),
        dice=combat.get("dice", "1d4"),
        element=combat.get("element", "physical"),
        range=int(combat.get("range", 1)),
        aoe=int(combat.get("aoe", 0)),
        accuracy=int(combat.get("accuracy", 0)),
        crit=int(combat.get("crit", 0)),
        knockback=int(combat.get("knockback", 0)),
        effects=copy.deepcopy(combat.get("effects") or []),
        verb=combat.get("verb", "hits"),
        projectile=combat.get("projectile", ""),
        heal=int(combat.get("heal", 0)),
        summon=combat.get("summon", ""),
        meta=copy.deepcopy(combat.get("meta") or {}),
    )


def attack(
    state: GameState,
    attacker: Entity,
    defender: Entity,
    attack: Attack | None = None,
    *,
    ranged: bool | None = None,
) -> dict:
    """Resolve one attack from attacker to defender.

    Returns a dict with keys: hit, crit, damage, killed, dodged, blocked.
    Emits: attack, damage, float, death, shake, flash, projectile (for ranged).
    """
    if not attacker.alive or not defender.alive:
        return {"hit": False, "crit": False, "damage": 0, "killed": False, "dodged": True, "blocked": False}

    # Determine the attack to use
    if attack is None:
        attacks = _get_attacks(attacker)
        if attacks:
            attack = _choose_attack(attacks, state.stream("combat"), ranged=ranged)
        if attack is None:
            attack = _get_weapon_attack(state, attacker)
        if attack is None:
            # Fallback unarmed
            attack = Attack(name="punch", dice="1d2", element="physical", range=1, verb="punches")

    combat_stream = state.stream("combat")

    # Hit chance
    hc = hit_chance(state, attacker, defender, attack)
    hit = combat_stream.chance(hc / 100.0)

    # Crit chance
    cc = crit_chance(state, attacker, attack)
    crit = hit and combat_stream.chance(cc / 100.0)

    # Dodge/block tracking
    dodged = not hit
    blocked = False  # Could be expanded with shield mechanics

    # Emit attack event
    state.emit(
        "attack",
        attacker=attacker.eid,
        target=defender.eid,
        pos=(defender.x, defender.y),
        verb=attack.verb,
        hit=hit,
        crit=crit,
        ranged=bool(ranged) if ranged is not None else attack.range > 1,
    )

    damage = 0
    killed = False

    if hit:
        # Base damage
        base_damage = roll_dice(attack.dice, combat_stream)
        if crit:
            base_damage = int(base_damage * 1.5)

        # Apply defender's defense
        defense = effective_stat(state, defender, "defense")
        mitigated = mitigate(float(base_damage), defense)

        # Elemental multiplier
        mult = damage_multiplier(state, defender, attack.element)
        final_damage = max(1, int(round(mitigated * mult)))

        # Apply damage through the central function
        actual = apply_damage(state, defender, final_damage, attack.element, source=attacker, tags=("attack",))

        damage = actual
        killed = not defender.alive

        # Emit damage event
        state.emit(
            "damage",
            pos=(defender.x, defender.y),
            amount=damage,
            element=attack.element,
            crit=crit,
            target=defender.eid,
        )
        # Floating damage number
        color = "#ff5f5f" if attack.element == "physical" else {
            "fire": "#ff6b35", "cold": "#5fbfff", "poison": "#a0e05f",
            "electric": "#ffe066", "holy": "#ffe66d", "dark": "#c07fff",
        }.get(attack.element, "#ff5f5f")
        state.emit("float", pos=(defender.x, defender.y), text=str(damage), color=color)

        # Screen shake on crit or big hit
        if crit or damage >= defender.components.get("Stats").max_hp // 3:
            state.emit("shake", strength=0.3 if crit else 0.15)

        # Flash on hit
        state.emit("flash", color=color)

        # Projectile event for ranged
        if attack.range > 1:
            # Simple straight line path
            path = []
            from game.core.geom import bresenham
            for pt in bresenham((attacker.x, attacker.y), (defender.x, defender.y))[1:]:
                path.append((pt.x, pt.y))
            state.emit(
                "projectile",
                path=path,
                glyph=attack.projectile or ("•" if attack.element == "physical" else "*"),
                color=color,
                speed=8,
            )

        # Apply on-hit effects (status)
        for eff in attack.effects:
            status_kind = eff.get("status")
            chance = float(eff.get("chance", 1.0))
            turns = int(eff.get("turns", 3))
            potency = int(eff.get("potency", 1))
            if status_kind and combat_stream.chance(chance):
                add_status(state, defender, status_kind, turns, potency, source=attacker)

        # Heal on hit (lifesteal)
        if attack.heal > 0:
            heal(state, attacker, attack.heal, source=attacker)

        # Knockback
        if attack.knockback > 0:
            knockback(state, defender, (attacker.x, attacker.y), attack.knockback)

    else:
        # Miss
        state.emit("float", pos=(defender.x, defender.y), text="Miss", color="#888888")

    return {"hit": hit, "crit": crit, "damage": damage, "killed": killed, "dodged": dodged, "blocked": blocked}


def apply_damage(
    state: GameState,
    target: Entity,
    amount: int,
    element: str = "physical",
    source: Entity | None = None,
    tags: tuple[str, ...] = (),
) -> int:
    """Apply damage to target, respecting resistances, shields, passives.

    Returns actual damage dealt. Emits damage/float events. Death is handled
    by the caller (attack) via kill().
    """
    if not target.alive or amount <= 0:
        return 0

    stats = target.components.get("Stats")
    if not isinstance(stats, Stats):
        return 0

    # Shields / temporary HP (could be a status or passive)
    # For now, apply directly to HP
    actual = min(amount, stats.hp)
    stats.hp -= actual

    # Emit float (already done in attack, but here for other damage sources)
    if actual > 0:
        color = {
            "physical": "#ff5f5f", "fire": "#ff6b35", "cold": "#5fbfff",
            "poison": "#a0e05f", "electric": "#ffe066", "holy": "#ffe66d",
            "dark": "#c07fff", "acid": "#8fff8f",
        }.get(element, "#ff5f5f")
        state.emit("float", pos=(target.x, target.y), text=str(actual), color=color)

    # Check for death
    if stats.hp <= 0 and target.alive:
        kill(state, target, source=source, cause=element)

    return actual


def heal(state: GameState, target: Entity, amount: int, source: Entity | None = None) -> int:
    """Heal target, capped at max HP. Returns actual amount healed."""
    if not target.alive or amount <= 0:
        return 0
    stats = target.components.get("Stats")
    if not isinstance(stats, Stats):
        return 0
    before = stats.hp
    stats.hp = min(stats.max_hp, stats.hp + amount)
    actual = stats.hp - before
    if actual > 0:
        state.emit("heal", pos=(target.x, target.y), amount=actual, target=target.eid)
        state.emit("float", pos=(target.x, target.y), text=f"+{actual}", color="#5fff5f")
    return actual


def add_status(
    state: GameState,
    target: Entity,
    kind: str,
    turns: int = 3,
    potency: int = 1,
    source: Entity | None = None,
    meta: dict | None = None,
) -> bool:
    """Add or refresh a status effect. Returns True if applied (new or refreshed)."""
    from game.core.data import VALID_STATUSES
    if kind not in VALID_STATUSES:
        return False
    if not target.alive:
        return False

    statuses = target.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        statuses = StatusSet()
        target.components["StatusSet"] = statuses

    existing = statuses.get(kind)
    if existing:
        # Refresh duration, take max potency
        existing.turns = max(existing.turns, turns)
        existing.potency = max(existing.potency, potency)
        if meta:
            existing.meta.update(meta)
        state.emit("status", pos=(target.x, target.y), status=kind, applied=True, turns=existing.turns, potency=existing.potency)
        return True

    status = Status(kind=kind, turns=turns, potency=potency, source_id=source.eid if source else None, meta=dict(meta or {}))
    statuses.effects.append(status)
    state.emit("status", pos=(target.x, target.y), status=kind, applied=True, turns=turns, potency=potency)
    return True


def remove_status(state: GameState, target: Entity, kind: str) -> bool:
    """Remove a status effect entirely. Returns True if it was present."""
    statuses = target.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        return False
    removed = statuses.remove(kind)
    if removed:
        state.emit("status", pos=(target.x, target.y), status=kind, applied=False)
    return removed


def has_status(target: Entity, kind: str) -> bool:
    """Check if target has a status."""
    statuses = target.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        return False
    return statuses.has(kind)


def status_potency(target: Entity, kind: str) -> int:
    """Get the potency of a status, or 0 if not present."""
    statuses = target.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        return 0
    s = statuses.get(kind)
    return s.potency if s else 0


def tick_statuses(state: GameState, entity: Entity) -> None:
    """Process all status effects on entity for one world tick."""
    statuses = entity.components.get("StatusSet")
    if not isinstance(statuses, StatusSet):
        return

    stats = entity.components.get("Stats")
    if not isinstance(stats, Stats):
        return

    # Process each status
    for status in list(statuses.effects):
        kind = status.kind
        potency = status.potency

        # Damage over time
        if kind == "poison":
            dmg = status_power("poison", potency)
            apply_damage(state, entity, dmg, "poison", source=None, tags=("dot", "poison"))
        elif kind == "burning":
            dmg = status_power("burning", potency)
            apply_damage(state, entity, dmg, "fire", source=None, tags=("dot", "burning"))
        elif kind == "bleeding":
            dmg = status_power("bleeding", potency)
            apply_damage(state, entity, dmg, "physical", source=None, tags=("dot", "bleeding"))
        elif kind == "regenerating":
            heal_amt = status_power("regenerating", potency)
            heal(state, entity, heal_amt, source=None)

        # Duration decrement
        status.turns -= 1
        if status.turns <= 0:
            statuses.effects.remove(status)
            state.emit("status", pos=(entity.x, entity.y), status=kind, applied=False)

    # Status interactions: wet + cold/electric
    if has_status(entity, "wet"):
        if has_status(entity, "chilled") or has_status(entity, "frozen"):
            # Wet + cold -> frozen (upgrade)
            if has_status(entity, "chilled"):
                remove_status(state, entity, "chilled")
            if not has_status(entity, "frozen"):
                add_status(state, entity, "frozen", 3, max(status_potency(entity, "chilled"), 1))
        if has_status(entity, "burning"):
            # Wet removes burning
            remove_status(state, entity, "burning")
            state.emit("ambient", type="steam", pos=(entity.x, entity.y))


def cure_statuses(state: GameState, entity: Entity, kinds: set[str] | list[str]) -> int:
    """Remove specific status kinds. Returns count cured."""
    if isinstance(kinds, list):
        kinds = set(kinds)
    cured = 0
    for kind in kinds:
        if remove_status(state, entity, kind):
            cured += 1
    return cured


def kill(state: GameState, target: Entity, source: Entity | None = None, cause: str | None = None) -> None:
    """Handle entity death: mark dead, emit events, drop loot, handle boss."""
    if not target.alive:
        return

    target.alive = False
    target.blocks = False

    # Record kill if monster
    if target.kind == "monster":
        state.record_kill(target)

    # Death event
    state.emit("death", pos=(target.x, target.y), name=target.name, glyph=target.glyph, color=target.color)

    # Loot drops (lazy import to avoid cycles)
    if target.kind == "monster":
        _drop_loot(state, target)

    # Boss hook
    if target.kind == "monster" and target.get("Boss") is not None:
        try:
            from game.systems.dungeon import on_boss_killed
            on_boss_killed(state, target)
        except Exception:
            pass  # Dungeon system not yet loaded

    # Player death
    if target.kind == "player":
        cause = cause or "unknown"
        killer_name = source.name if source else ""
        state.game_over(cause, f"You were slain by {killer_name}." if killer_name else "You have fallen.", source)


def _drop_loot(state: GameState, monster: Entity) -> None:
    """Drop loot from a dead monster."""
    info = monster.get("MonsterInfo")
    if not info:
        return

    rng = state.stream(f"loot:{info.def_id}")
    # Simple loot: gold + chance for item
    gold = rng.randint(1, max(1, info.xp // 2))
    if gold > 0:
        from game.core.ecs import Entity
        from game.entities.components import Item
        gold_item = Entity(
            eid=state.new_eid(), kind="item", name=f"{gold} gold", glyph="$", color="#ffe66d",
            components={"Item": Item(base_id="gold", category="gold", identified=True, quantity=gold, tags={"gold", "item"})},
            tags={"item", "gold"}, blocks=False, layer=0,
        )
        state.place(gold_item, (monster.x, monster.y))

    # Item drop chance based on depth
    if rng.chance(0.15 + state.depth * 0.01):
        from game.core.data import CONTENT
        items = CONTENT.items_for(state.depth)
        if items:
            base = rng.choice(items)
            from game.entities.factory import make_item
            make_item(state, base["id"], rng, state.depth, pos=(monster.x, monster.y))


def knockback(state: GameState, target: Entity, origin: tuple[int, int], distance: int) -> None:
    """Push target away from origin by distance tiles."""
    if not target.alive or distance <= 0:
        return

    from game.core.geom import Point
    from game.systems.movement import passable

    ox, oy = origin
    tx, ty = target.x, target.y

    # Direction away from origin
    dx = 0 if tx == ox else (1 if tx > ox else -1)
    dy = 0 if ty == oy else (1 if ty > oy else -1)

    # Try to move in that direction
    for _ in range(distance):
        nx, ny = tx + dx, ty + dy
        if not state.map.in_bounds((nx, ny)):
            break
        if not passable(state, (nx, ny)):
            break
        # Check for blocking entity
        blocking = state.blocking_at((nx, ny), exclude={target.eid})
        if blocking:
            break
        tx, ty = nx, ny

    if tx != target.x or ty != target.y:
        state.move(target, (tx, ty))
        state.emit("shake", strength=0.1)