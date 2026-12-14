"""Shared rules math: stats, dice, mitigation, hit chance, status modifiers.

Both the simulation and the UI read from here, so what the sidebar shows is
exactly what combat uses.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from game.core.rng import Rng
from game.entities.components import (
    EQUIP_SLOTS,
    Item,
    Passives,
    Stats,
    StatusSet,
)

_DICE_RE = re.compile(r"^\s*(\d*)d(\d+)\s*([+-]\s*\d+)?\s*$", re.I)

# Status effects alter effective stats.  Values are multiplied by potency for
# most effects (clamped so stacking cannot create silly numbers).
STATUS_STAT_MODS: dict[str, dict[str, int]] = {
    "haste":        {"speed": 55},
    "slow":         {"speed": -35},
    "frozen":       {"speed": -70, "evasion": -10},
    "chilled":      {"speed": -22},
    "stunned":      {"speed": -100, "evasion": -25},
    "invisible":    {"evasion": 35},
    "confused":     {"accuracy": -25},
    "blessed":      {"power": 2, "defense": 2, "luck": 4, "accuracy": 5},
    "cursed":       {"power": -2, "defense": -2, "luck": -4, "accuracy": -5},
    "wet":          {"evasion": -8},
    "blind":        {"accuracy": -35},
    "weakened":     {"power": -3},
    "fortified":    {"defense": 4},
    "shielded":     {"defense": 6},
    "might":        {"power": 4},
    "regenerating": {},
    "poison":       {},
    "burning":      {},
    "bleeding":     {},
    "silenced":     {},
}

DOT_STATUSES = {"poison", "burning", "bleeding"}
BUFF_STATUSES = {"haste", "blessed", "invisible", "regenerating", "fortified", "shielded", "might"}
DEBUFF_STATUSES = {"slow", "frozen", "stunned", "confused", "cursed", "wet", "blind", "silenced", "weakened", "poison", "burning", "bleeding", "chilled"}

STATUS_GLYPHS = {
    "poison": "☠", "burning": "🔥", "frozen": "❄", "stunned": "✦", "bleeding": "🩸",
    "haste": "»", "slow": "«", "invisible": "◌", "confused": "?", "blessed": "✧",
    "cursed": "☾", "wet": "≈", "chilled": "❅", "blind": "●", "silenced": "…",
    "weakened": "↓", "fortified": "▲", "shielded": "◈", "might": "↑", "regenerating": "♥",
}

SLOT_FOR_CATEGORY = {
    "weapon": "weapon", "armor": "armor", "helm": "helm", "gloves": "gloves",
    "boots": "boots", "ring": "ring", "amulet": "amulet", "shield": "offhand",
    "offhand": "offhand",
}


def clamp(value, lo, hi):
    return max(lo, min(hi, value))


def roll_dice(expr, rng: Rng) -> int:
    """Roll standard dice notation ('2d6+3', '1d8', '4').  Invalid -> 0."""
    if expr is None:
        return 0
    if isinstance(expr, int):
        return expr
    text = str(expr).strip()
    if not text:
        return 0
    if text.lstrip("+-").isdigit():
        return int(text)
    m = _DICE_RE.match(text)
    if not m:
        return 0
    count = int(m.group(1) or 1)
    sides = max(1, int(m.group(2)))
    bonus = int((m.group(3) or "0").replace(" ", ""))
    return sum(rng.randint(1, sides) for _ in range(max(0, count))) + bonus


def average_dice(expr) -> float:
    if expr is None:
        return 0.0
    if isinstance(expr, int):
        return float(expr)
    text = str(expr).strip()
    if text.lstrip("+-").isdigit():
        return float(text)
    m = _DICE_RE.match(text)
    if not m:
        return 0.0
    count = int(m.group(1) or 1)
    sides = max(1, int(m.group(2)))
    bonus = int((m.group(3) or "0").replace(" ", ""))
    return count * (sides + 1) / 2 + bonus


def _entity_item(state, eid):
    if eid is None or state is None:
        return None
    return state.entities.get(eid)


def effective_stat(state, entity, name: str) -> int:
    """Base + equipment + passives + statuses + burden tags, as an int."""
    if entity is None:
        return 0
    stats = entity.components.get("Stats")
    if stats is None:
        return 0
    if name in ("hp", "mp"):
        return int(getattr(stats, name, 0))
    base = int(getattr(stats, name, 0))

    equipment = entity.components.get("Equipment")
    if equipment is not None and state is not None:
        for slot in EQUIP_SLOTS:
            item_eid = equipment.slots.get(slot)
            item_ent = _entity_item(state, item_eid)
            if item_ent is None:
                continue
            item = item_ent.components.get("Item")
            if isinstance(item, Item):
                base += int(item.stats.get(name, 0))

    passives = entity.components.get("Passives")
    if isinstance(passives, Passives):
        base += int(passives.stats.get(name, 0))

    statuses = entity.components.get("StatusSet")
    if isinstance(statuses, StatusSet):
        for status in statuses.effects:
            mods = STATUS_STAT_MODS.get(status.kind)
            if not mods or name not in mods:
                continue
            amount = mods[name]
            potency = max(1, int(status.potency))
            # Potency boosts buffs and worsens penalties, but cap at x3.
            scale = min(3, potency)
            base += amount * scale if amount > 0 else amount * scale

    # Encumbrance is represented by tags maintained by the inventory system.
    if name == "speed":
        if "overloaded" in entity.tags:
            base -= 45
        elif "encumbered" in entity.tags:
            base -= 22
        if "nimble" in entity.tags:
            base += 15
        base = int(clamp(base, 25, 300))
    return int(base)


def max_hp(state, entity) -> int:
    return max(1, effective_stat(state, entity, "max_hp"))


def hit_chance(state, attacker, defender, attack=None) -> int:
    if attacker is None or defender is None:
        return 0
    acc = effective_stat(state, attacker, "accuracy")
    eva = effective_stat(state, defender, "evasion")
    if attack is not None:
        acc += int(getattr(attack, "accuracy", 0))
    acc += effective_stat(state, attacker, "luck") // 2
    acc -= eva
    # very fast defenders are harder to hit
    acc -= max(0, (effective_stat(state, defender, "speed") - 110) // 10)
    if "blind" in getattr(attacker, "tags", set()):
        acc -= 20
    return int(clamp(acc, 8, 96))


def crit_chance(state, attacker, attack=None, luck_bonus: int = 0) -> int:
    luck = effective_stat(state, attacker, "luck") if attacker else 0
    chance = 5 + luck * 0.75 + luck_bonus
    if attack is not None:
        chance += int(getattr(attack, "crit", 0))
    return int(clamp(chance, 0, 60))


def mitigate(raw: float, defense: int) -> int:
    defense = max(0, int(defense))
    return max(1, int(round(raw * 100.0 / (100.0 + defense * 2.4))))


def damage_multiplier(state, target, element: str) -> float:
    if target is None:
        return 1.0
    mult = 1.0
    res = target.components.get("Resistances")
    if res is not None:
        mult *= float(getattr(res, "mods", {}).get(element, 1.0))
    passives = target.components.get("Passives")
    if isinstance(passives, Passives):
        mult *= float(passives.elemental.get(element, 1.0))
    tags = getattr(target, "tags", set())
    if element == "fire":
        if "fire_immune" in tags:
            mult *= 0.0
        elif "fire_resist" in tags:
            mult *= 0.55
        if "plant" in tags or "wood" in tags:
            mult *= 1.5
    elif element == "cold":
        if "cold_immune" in tags:
            mult *= 0.0
        elif "cold_resist" in tags:
            mult *= 0.55
        if "fire" in tags:
            mult *= 1.35
    elif element == "poison":
        if "poison_immune" in tags or "construct" in tags or "undead" in tags:
            mult *= 0.0 if "poison_immune" in tags else 0.35
        if "plant" in tags:
            mult *= 1.25
    elif element == "holy":
        if "undead" in tags or "demon" in tags:
            mult *= 1.65
    elif element == "physical":
        if "ghost" in tags:
            mult *= 0.5
        if "ethereal" in tags:
            mult *= 0.6
    return max(0.0, mult)


def xp_to_next(level: int) -> int:
    return int(18 * (level ** 1.55) + 12 * level)


def xp_reward_for(monster_info, depth: int = 1) -> int:
    if monster_info is None:
        return 0
    value = int(getattr(monster_info, "xp", 0) or 0)
    if value <= 0:
        value = 4 + depth * 3
    return value


def status_power(kind: str, potency: int = 1) -> int:
    """Damage/regeneration magnitude for damage-over-time effects."""
    base = {
        "poison": 1, "burning": 2, "bleeding": 1, "regenerating": 2,
        "wet": 0, "chilled": 1, "frozen": 2,
    }.get(kind, 0)
    return base * max(1, int(potency))


def hunger_tier(hunger: int) -> str:
    if hunger <= 0:
        return "starving"
    if hunger < 180:
        return "famished"
    if hunger < 450:
        return "hungry"
    return "fed"


def torch_radius(actor) -> int:
    player = actor.components.get("Player")
    if player is None:
        return 0
    if player.torch_fuel <= 0:
        return 1
    if player.torch_fuel < player.max_torch * 0.15:
        return max(2, player.light_radius - 3)
    if player.torch_fuel < player.max_torch * 0.4:
        return max(3, player.light_radius - 1)
    return player.light_radius
