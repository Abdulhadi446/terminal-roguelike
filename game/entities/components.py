"""Typed components for the entity/component world.

These classes are the shared vocabulary of every system.  Systems add runtime
state through ``meta`` / ``memory`` dicts rather than editing these definitions,
so saves and cross-module contracts stay stable.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Stats:
    max_hp: int = 10
    hp: int = 10
    max_mp: int = 0
    mp: int = 0
    power: int = 1
    defense: int = 0
    speed: int = 100
    perception: int = 6
    luck: int = 0
    accuracy: int = 75
    evasion: int = 5


@dataclass
class Actor:
    """Turn-scheduler state. Energy ticks up by speed; 100 = one action."""
    energy: int = 0


@dataclass
class Attack:
    name: str = "claw"
    dice: str = "1d4"
    element: str = "physical"
    range: int = 1
    aoe: int = 0
    accuracy: int = 0
    crit: int = 0
    knockback: int = 0
    effects: list[dict] = field(default_factory=list)  # {status,chance,turns,potency}
    verb: str = "hits"
    projectile: str = ""
    heal: int = 0
    summon: str = ""
    meta: dict = field(default_factory=dict)


@dataclass
class Attacks:
    list: list[Attack] = field(default_factory=list)


@dataclass
class MonsterInfo:
    def_id: str = ""
    xp: int = 0
    lore: str = ""
    boss: bool = False
    boss_floor: int = 0
    traits: dict = field(default_factory=dict)
    depth: int = 1


@dataclass
class AI:
    behavior: str = "melee"       # melee | archer | caster | pack | ghost | thief | mimic | ...
    state: str = "sleeping"       # sleeping | idle | wandering | hunting | fleeing | dead
    target_id: int | None = None
    home: tuple[int, int] | None = None
    alert: int = 0
    morale: int = 100
    cooldowns: dict[str, int] = field(default_factory=dict)
    patrol: list[tuple[int, int]] = field(default_factory=list)
    sight: int = 8
    hearing: int = 7
    flee_at: float = 0.25
    abilities: list[str] = field(default_factory=list)
    stolen: list[int] = field(default_factory=list)
    last_known: tuple[int, int] | None = None
    memory: dict = field(default_factory=dict)
    pack_id: int | None = None
    friendly: bool = False
    awake: bool = False


@dataclass
class Player:
    class_id: str = "warrior"
    level: int = 1
    xp: int = 0
    xp_next: int = 20
    gold: int = 0
    hunger: int = 1200
    max_hunger: int = 1200
    torch_fuel: int = 900
    max_torch: int = 1200
    light_radius: int = 7
    skill_points: int = 0
    kills: int = 0
    deepest: int = 1
    steps: int = 0
    run_started: str = ""
    abilities: list[str] = field(default_factory=list)
    cooldowns: dict[str, int] = field(default_factory=dict)
    notes: dict = field(default_factory=dict)


@dataclass
class Inventory:
    capacity: int = 18
    items: list[int] = field(default_factory=list)


EQUIP_SLOTS = ("weapon", "offhand", "helm", "armor", "gloves", "boots", "ring", "amulet")
SLOT_LABELS = {
    "weapon": "Weapon", "offhand": "Offhand", "helm": "Head",
    "armor": "Body", "gloves": "Hands", "boots": "Feet",
    "ring": "Ring", "amulet": "Amulet",
}


@dataclass
class Equipment:
    slots: dict[str, int | None] = field(
        default_factory=lambda: {k: None for k in EQUIP_SLOTS}
    )


@dataclass
class Item:
    base_id: str = ""
    category: str = "misc"        # potion scroll wand ring amulet weapon armor food tool ingredient key artifact
    display_name: str = "something"
    true_name: str = "something"
    identified: bool = False
    quantity: int = 1
    charges: int = -1
    max_charges: int = -1
    enchant: int = 0
    cursed: bool = False
    rarity: str = "common"        # common uncommon rare epic artifact
    affixes: list[str] = field(default_factory=list)
    set_id: str | None = None
    artifact: bool = False
    value: int = 0
    weight: int = 1
    effect: dict = field(default_factory=dict)
    stats: dict[str, int] = field(default_factory=dict)
    tags: set[str] = field(default_factory=set)
    use_spell: str | None = None
    appearance: str | None = None
    lore: str = ""
    meta: dict = field(default_factory=dict)


@dataclass
class Status:
    kind: str
    turns: int = 3
    potency: int = 1
    source_id: int | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class StatusSet:
    effects: list[Status] = field(default_factory=list)

    def get(self, kind: str) -> Status | None:
        for s in self.effects:
            if s.kind == kind:
                return s
        return None

    def has(self, kind: str) -> bool:
        return self.get(kind) is not None

    def remove(self, kind: str) -> bool:
        before = len(self.effects)
        self.effects = [s for s in self.effects if s.kind != kind]
        return len(self.effects) != before


@dataclass
class Skills:
    ranks: dict[str, int] = field(default_factory=dict)
    branches: dict[str, str] = field(default_factory=dict)  # branch -> chosen focus
    unlocked: set[str] = field(default_factory=set)
    points_spent: int = 0


@dataclass
class Spellbook:
    spells: list[str] = field(default_factory=list)
    cooldowns: dict[str, int] = field(default_factory=dict)


@dataclass
class Trap:
    kind: str = "spike"           # spike gas pit teleport alarm net acid
    hidden: bool = True
    armed: bool = True
    potency: int = 1
    meta: dict = field(default_factory=dict)


@dataclass
class Feature:
    kind: str = "lever"           # lever shrine alchemy brazier chest portal ...
    used: bool = False
    meta: dict = field(default_factory=dict)


@dataclass
class Chest:
    opened: bool = False
    locked: bool = False
    trapped: bool = False
    loot: list[dict] = field(default_factory=list)
    gold: int = 0
    key_id: str = ""


@dataclass
class Shop:
    stock: list[int] = field(default_factory=list)
    gold: int = 200
    multiplier: float = 1.0
    gambling: bool = False
    sold: list[int] = field(default_factory=list)
    shopkeeper_name: str = "Merchant"
    restocks: int = 0


@dataclass
class Light:
    radius: int = 6
    color: str = "#ffb347"
    fuel: int = -1                # -1 = eternal
    max_fuel: int = -1
    flicker: float = 0.0


@dataclass
class Boss:
    floor: int = 5
    phase: int = 1
    phase_count: int = 3
    thresholds: list[float] = field(default_factory=lambda: [0.66, 0.33])
    mechanics: list[dict] = field(default_factory=list)
    intro: str = ""
    epithet: str = ""
    enraged: bool = False
    arena: dict = field(default_factory=dict)


@dataclass
class Resistances:
    mods: dict[str, float] = field(default_factory=dict)  # element -> multiplier


@dataclass
class Passives:
    flags: set[str] = field(default_factory=set)
    stats: dict[str, int] = field(default_factory=dict)
    perks: list[str] = field(default_factory=list)
    elemental: dict[str, float] = field(default_factory=dict)


@dataclass
class Regen:
    hp_per_tick: int = 0
    mp_per_tick: int = 0


@dataclass
class Lore:
    text: str = ""
    title: str = ""


@dataclass
class Aura:
    kind: str = "fear"            # fear | heal | fire | frost | poison
    radius: int = 3
    potency: int = 1
    element: str = ""


@dataclass
class Timer:
    """Generic countdown timers for scripted mechanics."""
    values: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------- helpers
def get(entity, name: str, default=None):
    if entity is None:
        return default
    return entity.components.get(name, default)


def ensure_statuses(entity) -> StatusSet:
    ss = entity.components.get("StatusSet")
    if ss is None:
        ss = StatusSet()
        entity.components["StatusSet"] = ss
    return ss


def ensure_equipment(entity) -> Equipment:
    eq = entity.components.get("Equipment")
    if eq is None:
        eq = Equipment()
        entity.components["Equipment"] = eq
    return eq
