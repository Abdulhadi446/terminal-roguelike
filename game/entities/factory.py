"""Entity factories: the one place that knows how JSON content becomes ECS.

World generation, shops, the starting kit and the item system all come through
here.  The functions are deterministic when handed a seeded ``Rng`` and never
read the wall clock except for the run's display timestamp.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any, Iterable

from game.core.data import CONTENT
from game.core.ecs import Entity
from game.core.geom import Point, PointLike
from game.core.rng import Rng
from game.core.state import CARRY_POS, GameState
from game.entities.components import (
    AI, Actor, Attack, Attacks, Aura, Boss, Chest, Equipment, Feature, Inventory,
    Item, Light, MonsterInfo, Passives, Player, Regen, Resistances, Shop, Skills,
    Spellbook, Stats, StatusSet, Trap, ensure_equipment,
)
from game.world.map import GameMap

EQUIP_CATEGORIES = {"weapon", "armor", "helm", "gloves", "boots", "shield", "ring", "amulet"}
UNIDENTIFIED_CATEGORIES = {"potion", "scroll", "wand", "ring", "amulet"}
APPEARANCE_NOUNS = {
    "potion": "potion", "scroll": "scroll", "wand": "wand", "ring": "ring",
    "amulet": "amulet", "weapon": "weapon", "armor": "armor",
}
CATEGORY_COLORS = {
    "potion": "#b9c3cf", "scroll": "#d8d3c0", "wand": "#c8b483",
    "ring": "#c9a86a", "amulet": "#c9a86a",
}
STAT_FIELDS = {
    "max_hp", "hp", "max_mp", "mp", "power", "defense", "speed",
    "perception", "luck", "accuracy", "evasion",
}
CATEGORY_SLOTS = {
    "weapon": "weapon", "armor": "armor", "helm": "helm", "gloves": "gloves",
    "boots": "boots", "shield": "offhand", "ring": "ring", "amulet": "amulet",
}


# --------------------------------------------------------------------------- state
def blank_state(seed: int, width: int = 80, height: int = 34,
                depth: int = 1, game_map: GameMap | None = None) -> GameState:
    """A state with no content in it.  Mostly useful for focused tests."""
    rng = Rng(seed)
    if game_map is None:
        from game.world.tile import TileType
        game_map = GameMap(width, height, fill=TileType.FLOOR)
        game_map.depth = depth
    state = GameState(seed=seed, rng=rng, map=game_map, width=width, height=height,
                      depth=depth)
    state.run_id = f"{seed:016x}"
    state.started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    prepare_appearances(state)
    return state


# ------------------------------------------------------------------- appearances
def appearance_label(category: str, word: str) -> str:
    noun = APPEARANCE_NOUNS.get(category, category)
    if not word:
        return f"Unidentified {noun}"
    return f"{word[:1].upper()}{word[1:]} {noun}"


def prepare_appearances(state: GameState) -> None:
    """Assign each base id a per-run appearance word.

    Called once at run start.  The mapping is stored in the save, so an item's
    look is stable even after quitting and returning.
    """
    if state.appearances:
        return
    rng = state.stream("appearances")
    for category, words in CONTENT.appearances.items():
        bases = [base for base in CONTENT.items.values()
                 if base.get("category") == category
                 and not base.get("artifact")]
        if not bases:
            continue
        pool = list(words)
        rng.shuffle(pool)
        mapping: dict[str, str] = {}
        for i, base in enumerate(sorted(bases, key=lambda b: b["id"])):
            mapping[base["id"]] = pool[i % len(pool)] if pool else ""
        state.appearances[category] = mapping


def _unidentified_label(state: GameState, base: dict) -> str:
    category = base.get("category", "misc")
    word = state.appearance_for(str(base.get("appearance") or category), base["id"])
    return appearance_label(category, word)


# --------------------------------------------------------------------------- items
def _item_name(state: GameState, base: dict, affix_defs: list[dict],
               identified: bool) -> str:
    name = base.get("name") or base["id"].replace("_", " ").title()
    if not identified:
        return _unidentified_label(state, base)
    prefix = " ".join(a["name"] for a in affix_defs if a.get("type") == "prefix")
    suffix = " ".join(a["name"] for a in affix_defs if a.get("type") == "suffix")
    parts = [p for p in (prefix, name, suffix) if p]
    return " ".join(parts)


def _slot_for_base(base: dict) -> str | None:
    return base.get("slot") or CATEGORY_SLOTS.get(base.get("category", ""))


def _equippable(base: dict) -> bool:
    return base.get("category") in EQUIP_CATEGORIES and _slot_for_base(base) is not None


def _roll_charges(base: dict, rng: Rng) -> tuple[int, int]:
    charges = base.get("charges")
    if isinstance(charges, list) and len(charges) >= 2:
        return rng.randint(int(charges[0]), int(charges[1])), int(charges[1])
    if isinstance(charges, int):
        return charges, charges
    return -1, -1


def _choose_affixes(base: dict, rng: Rng, depth: int,
                    forced_rarity: str | None = None) -> list[dict]:
    if not _equippable(base) or base.get("artifact"):
        return []
    slot = _slot_for_base(base)
    chosen: list[dict] = []
    categories = (slot, base.get("category"), base.get("id", ""))
    pool = [a for a in CONTENT.affixes.values()
            if any(s in a.get("slots", []) for s in categories if s)]
    for kind in ("prefix", "suffix"):
        candidates = [a for a in pool if a.get("type") == kind]
        if not candidates:
            continue
        chance = min(0.78, 0.22 + depth * 0.022)
        if forced_rarity in ("rare", "epic", "artifact"):
            chance = 0.9
        if rng.chance(chance):
            rarity_rank = {"common": 0, "uncommon": 1, "rare": 2, "epic": 3,
                           "artifact": 4}
            allowed = [a for a in candidates
                       if rarity_rank.get(a.get("rarity", "common"), 1)
                       <= (3 if depth >= 16 else 2 if depth >= 8 else 1)]
            if not allowed:
                allowed = candidates
            chosen.append(rng.choice(allowed))
    return chosen


def make_item(state: GameState, base_id: str | dict, rng: Rng, depth: int,
              *, pos: PointLike | None = None, identified: bool | None = None,
              with_affixes: bool = True, rarity: str | None = None,
              enchant: int | None = None) -> Entity:
    """Create one item entity (not yet placed in the inventory)."""
    base = base_id if isinstance(base_id, dict) else CONTENT.item_base(str(base_id))
    if base is None:
        raise KeyError(f"unknown item base {base_id!r}")
    category = base.get("category", "misc")
    unidentifiable = category in UNIDENTIFIED_CATEGORIES and not base.get("artifact")
    if identified is None:
        identified = (not unidentifiable) or state.is_identified(base["id"])
    if base.get("artifact") or base.get("unique"):
        identified = True

    affixes = _choose_affixes(base, rng, depth, rarity) if with_affixes else []
    stats = {k: int(v) for k, v in (base.get("stats") or {}).items()
             if k in STAT_FIELDS}
    for affix in affixes:
        for key, value in (affix.get("stats") or {}).items():
            if key in STAT_FIELDS:
                stats[key] = stats.get(key, 0) + int(value)

    if enchant is None:
        enchant = 0
        if _equippable(base) and rng.chance(min(0.35, 0.04 + depth * 0.012)):
            enchant = 1
            if depth >= 14 and rng.chance(0.18):
                enchant = 2
    if enchant:
        stats["power" if category == "weapon" else "defense"] = (
            stats.get("power" if category == "weapon" else "defense", 0) + enchant
        )

    cursed = False
    if _equippable(base) and not base.get("artifact") and rng.chance(0.09):
        cursed = True
        key = rng.choice(["power", "defense", "speed"])
        delta = {"power": -1, "defense": -1, "speed": -6}[key]
        stats[key] = stats.get(key, 0) + delta

    word = state.appearance_for(str(base.get("appearance") or category), base["id"])
    look = appearance_label(category, word)
    true_name = _item_name(state, base, affixes, True)
    display_name = look if (unidentifiable and not identified) else true_name
    value = int(base.get("value", 10))
    for affix in affixes:
        value = int(value * float(affix.get("value_mult", 1.0)))
    if enchant:
        value = int(value * (1.0 + 0.25 * enchant))
    if cursed:
        value = max(1, int(value * 0.5))
    charges, max_charges = _roll_charges(base, rng)

    item = Item(
        base_id=base["id"],
        category=category,
        display_name=display_name,
        true_name=true_name,
        identified=bool(identified),
        quantity=1,
        charges=charges,
        max_charges=max_charges,
        enchant=int(enchant),
        cursed=cursed,
        rarity=rarity or base.get("rarity", "common"),
        affixes=[a["id"] for a in affixes],
        set_id=base.get("set_id"),
        artifact=bool(base.get("artifact")),
        value=value,
        weight=int(base.get("weight", 1)),
        effect=copy.deepcopy(base.get("effect") or {}),
        stats=stats,
        tags=set(base.get("tags") or []) | {category, "item"},
        use_spell=base.get("use_spell"),
        appearance=base.get("appearance") or category,
        lore=base.get("lore", ""),
        meta=copy.deepcopy(base.get("meta") or {}),
    )
    item.meta["base_color"] = base.get("color", "#b9c3cf")
    item.meta["slot"] = _slot_for_base(base)
    item.meta["equippable"] = _equippable(base)
    for affix in affixes:
        item.meta["affix_defs"] = [a.get("id") for a in affixes]
        for effect in affix.get("effects", []):
            item.meta.setdefault("affix_effects", []).append(copy.deepcopy(effect))
        if affix.get("element"):
            item.meta.setdefault("elements", []).append(affix["element"])
    if cursed:
        item.meta["curse_known"] = False

    entity = Entity(
        eid=0, kind="item", name=display_name, glyph=base.get("glyph", "?"),
        color=base.get("color", "#b9c3cf") if identified else "#aeb8c4",
        components={"Item": item}, tags={"item", category}, blocks=False, layer=0,
    )
    item.meta["display_color"] = entity.color
    if pos is not None:
        entity.x, entity.y = int(pos[0]), int(pos[1])
    else:
        entity.x, entity.y = CARRY_POS
    return state.add_entity(entity)


def refresh_item(item_entity: Entity) -> None:
    """Recompute an item's visible name/color after identify/curse events."""
    item: Item | None = item_entity.get("Item")
    if item is None:
        return
    if item.identified:
        item_entity.name = item.true_name
        color = item.meta.get("base_color", "#b9c3cf")
        if item.cursed:
            item_entity.name = f"Cursed {item.true_name}"
            color = "#ff5f5f"
        item_entity.color = color
    else:
        item_entity.name = item.display_name
        item_entity.color = "#aeb8c4"


def identify_item(state: GameState, item_entity: Entity) -> bool:
    item: Item | None = item_entity.get("Item")
    if item is None or item.identified:
        return False
    item.identified = True
    state.identify_base(item.base_id)
    refresh_item(item_entity)
    state.emit("identify", name=item.true_name, kind=item.category)
    return True


def slot_for(item_entity: Entity) -> str | None:
    item: Item | None = item_entity.get("Item")
    if item is None:
        return None
    return item.meta.get("slot")


def equip_item(state: GameState, item_entity: Entity) -> bool:
    item: Item | None = item_entity.get("Item")
    slot = slot_for(item_entity)
    if item is None or slot is None:
        return False
    equipment = ensure_equipment(state.player)
    previous = equipment.slots.get(slot)
    equipment.slots[slot] = item_entity.eid
    state.stash(item_entity)
    inv: Inventory | None = state.player.get("Inventory")
    if inv is not None and item_entity.eid in inv.items:
        inv.items.remove(item_entity.eid)
    if previous and previous != item_entity.eid:
        old = state.entity(previous)
        if old is not None:
            if inv is not None and len(inv.items) < inv.capacity:
                inv.items.append(old.eid)
                state.stash(old)
            else:
                spot = state.find_free_near(state.player.pos, 2) or state.player.pos
                state.place(old, spot)
    state.emit("equip", item=item_entity.eid, slot=slot)
    return True


def add_to_inventory(state: GameState, item_entity: Entity, *,
                     auto_equip: bool = False, pos: PointLike | None = None) -> bool:
    """Put an item in the pack, stacking where legal.  Returns True if carried."""
    item: Item | None = item_entity.get("Item")
    if item is None:
        return False
    if auto_equip and slot_for(item_entity) and not (
        ensure_equipment(state.player).slots.get(slot_for(item_entity))
    ):
        return equip_item(state, item_entity)
    inv = state.player.get("Inventory")
    if inv is None:
        return False
    base = CONTENT.item_base(item.base_id) or {}
    if base.get("stackable"):
        for eid in inv.items:
            other = state.entity(eid)
            other_item = other.get("Item") if other else None
            if (other_item is not None and other_item.base_id == item.base_id
                    and other_item.identified == item.identified
                    and not other_item.affixes and other_item.enchant == 0
                    and other_item.cursed == item.cursed):
                other_item.quantity += item.quantity
                state.remove_entity(item_entity)
                return True
    if len(inv.items) >= inv.capacity:
        spot = Point(*pos) if pos is not None else (
            state.find_free_near(state.player.pos, 2) or state.player.pos)
        state.place(item_entity, spot)
        state.log("Your pack is full.", "#ffb347")
        return False
    state.stash(item_entity)
    inv.items.append(item_entity.eid)
    return True


# ------------------------------------------------------------------------- player
def make_player(state: GameState, class_id: str = "warrior") -> Entity:
    class_def = CONTENT.class_def(class_id)
    if class_def is None:
        raise KeyError(f"unknown class {class_id!r}")
    class_stats = {k: int(v) for k, v in (class_def.get("stats") or {}).items()
                   if k in STAT_FIELDS}
    stats = Stats(
        max_hp=int(class_def.get("hp", 20)), hp=int(class_def.get("hp", 20)),
        max_mp=int(class_def.get("mp", 0)), mp=int(class_def.get("mp", 0)),
    )
    for key, value in class_stats.items():
        setattr(stats, key, value)
    stats.hp = stats.max_hp
    stats.mp = stats.max_mp
    player_comp = Player(
        class_id=class_id,
        level=1,
        xp=0,
        xp_next=20,
        gold=0,
        hunger=1200,
        max_hunger=1200,
        torch_fuel=900,
        max_torch=1200,
        light_radius=7,
        skill_points=0,
        run_started=state.started_at,
        abilities=[str((class_def.get("ability") or {}).get("id", ""))],
    )
    player = Entity(
        eid=state.player_id, kind="player", name=class_def.get("name", class_id.title()),
        glyph=class_def.get("glyph", "@"), color=class_def.get("color", "#ffffff"),
        components={
            "Stats": stats,
            "Actor": Actor(energy=100),
            "Player": player_comp,
            "Inventory": Inventory(capacity=18),
            "Equipment": Equipment(),
            "StatusSet": StatusSet(),
            "Skills": Skills(branches={}),
            "Spellbook": Spellbook(spells=list(class_def.get("starting_spells") or [])),
            "Passives": Passives(),
            "Resistances": Resistances(),
        },
        tags={"player", class_id}, blocks=True, layer=5,
    )
    # Player is entity 1; state.entities starts empty.
    state.entities[player.eid] = player
    state.next_eid = max(state.next_eid, player.eid + 1)
    state.config.setdefault("class_id", class_id)
    for base_id in class_def.get("starting_kit", []):
        item = make_item(state, base_id, state.stream("starting_kit"), 1,
                         identified=True, with_affixes=False)
        add_to_inventory(state, item, auto_equip=True)
    state.index(player)
    return player


# ------------------------------------------------------------------------ monsters
def _make_attack(data: dict) -> Attack:
    return Attack(
        name=data.get("name", "attack"),
        dice=data.get("dice", "1d4"),
        element=data.get("element", "physical"),
        range=int(data.get("range", 1)),
        aoe=int(data.get("aoe", 0)),
        accuracy=int(data.get("accuracy", 0)),
        crit=int(data.get("crit", 0)),
        knockback=int(data.get("knockback", 0)),
        effects=copy.deepcopy(data.get("effects") or []),
        verb=data.get("verb", "hits"),
        projectile=data.get("projectile", ""),
        heal=int(data.get("heal", 0)),
        summon=data.get("summon", ""),
        meta=copy.deepcopy(data.get("meta") or {}),
    )


def make_monster(state: GameState, monster_id: str | dict, pos: PointLike,
                 rng: Rng, depth: int, *, pack_id: int | None = None,
                 boss: bool | None = None, name_suffix: str = "") -> Entity:
    data = monster_id if isinstance(monster_id, dict) else CONTENT.monster(str(monster_id))
    if data is None:
        raise KeyError(f"unknown monster {monster_id!r}")
    traits = data.get("traits") or {}
    is_boss = bool(data.get("boss_floor") or traits.get("boss")) if boss is None else boss
    max_hp = int(data.get("hp", 1))
    stats = Stats(
        max_hp=max_hp, hp=max_hp,
        max_mp=int(data.get("mp", 0)), mp=int(data.get("mp", 0)),
        power=int(data.get("power", 1)),
        defense=int(data.get("defense", 0)),
        speed=int(data.get("speed", 100)),
        accuracy=int(data.get("accuracy", 75)),
        evasion=int(data.get("evasion", 5)),
        perception=int(data.get("perception", 7)),
        luck=int(data.get("luck", 0)),
    )
    behavior = data.get("ai", "melee")
    sleeping = bool(traits.get("sleeping")) and not is_boss
    awake = not sleeping
    ai = AI(
        behavior=behavior,
        state="sleeping" if sleeping else "idle",
        home=(int(pos[0]), int(pos[1])),
        sight=int(traits.get("sight", data.get("sight", 8))),
        hearing=int(traits.get("hearing", data.get("hearing", 7))),
        flee_at=float(traits.get("flee_at", 0.25)),
        abilities=list(data.get("abilities") or []),
        pack_id=pack_id,
        awake=awake,
    )
    attacks = [_make_attack(a) for a in data.get("attacks", [])]
    if not attacks:
        attacks = [Attack(name="claw", dice="1d3")]
    info = MonsterInfo(
        def_id=data["id"], xp=int(data.get("xp", 1)), lore=data.get("lore", ""),
        boss=is_boss, boss_floor=int(data.get("boss_floor") or 0),
        traits=copy.deepcopy(traits), depth=int(depth),
    )
    components: dict[str, Any] = {
        "Stats": stats,
        "Actor": Actor(energy=0),
        "AI": ai,
        "Attacks": Attacks(list=attacks),
        "MonsterInfo": info,
        "StatusSet": StatusSet(),
        "Resistances": Resistances(mods=dict(data.get("resist") or {})),
        "Passives": Passives(flags={k for k, v in traits.items() if v is True}),
    }
    if data.get("regenerate") or traits.get("regenerate"):
        rate = traits.get("regenerate")
        components["Regen"] = Regen(hp_per_tick=rate if isinstance(rate, int) else 1)
    if data.get("aura"):
        aura = data["aura"]
        components["Aura"] = Aura(kind=aura.get("kind", "fear"),
                                  radius=int(aura.get("radius", 3)),
                                  potency=int(aura.get("potency", 1)),
                                  element=aura.get("element", ""))
    if data.get("light") or traits.get("glow"):
        light = data.get("light") or {}
        components["Light"] = Light(radius=int(light.get("radius", 3)),
                                    color=light.get("color", data.get("color", "#ffb347")))
    if is_boss:
        phases = traits.get("phases") or []
        components["Boss"] = Boss(
            floor=int(data.get("boss_floor") or depth),
            phase=1, phase_count=max(1, len(phases) + 1),
            thresholds=[float(p.get("at", 0.5)) for p in phases],
            mechanics=copy.deepcopy(phases),
            intro="", epithet=data.get("epithet", ""),
        )
    name = data.get("name", data["id"].replace("_", " ").title()) + name_suffix
    entity = Entity(
        eid=0, kind="monster", name=name, glyph=data.get("glyph", "m"),
        color=data.get("color", "#ff5f5f"), components=components,
        tags={"monster", behavior} | set(data.get("tags") or []),
        blocks=True, layer=3 if not is_boss else 4,
    )
    state.place(entity, pos)
    return entity


def spawn_pack(state: GameState, monster_id: str, origin: PointLike, count: int,
               rng: Rng, depth: int, radius: int = 2) -> list[Entity]:
    """Spawn a pack around ``origin``; shared ``pack_id`` lets AI coordinate."""
    pack_id = state.new_eid()
    spawned: list[Entity] = []
    for i in range(count):
        spot = origin if i == 0 else state.find_free_near(origin, radius)
        if spot is None:
            break
        spawned.append(make_monster(state, monster_id, spot, rng, depth,
                                    pack_id=pack_id))
    return spawned


# ------------------------------------------------------------------- props/features
def make_trap(state: GameState, kind: str, pos: PointLike, *,
              potency: int = 1, hidden: bool = True, armed: bool = True,
              meta: dict | None = None) -> Entity:
    entity = Entity(
        eid=0, kind="trap", name=f"{kind.title()} Trap", glyph="^",
        color="#ff5f5f" if hidden else "#ffb347",
        components={"Trap": Trap(kind=kind, hidden=hidden, armed=armed,
                                 potency=potency, meta=dict(meta or {}))},
        tags={"trap", kind}, blocks=False, layer=0,
    )
    state.place(entity, pos)
    return entity


def make_feature(state: GameState, kind: str, pos: PointLike, *,
                 name: str | None = None, glyph: str = "&",
                 color: str = "#e0b45c", meta: dict | None = None,
                 blocks: bool = False) -> Entity:
    entity = Entity(
        eid=0, kind="feature", name=name or kind.replace("_", " ").title(),
        glyph=glyph, color=color,
        components={"Feature": Feature(kind=kind, meta=dict(meta or {}))},
        tags={"feature", kind}, blocks=blocks, layer=2,
    )
    state.place(entity, pos)
    return entity


def make_chest(state: GameState, pos: PointLike, *, locked: bool = False,
               trapped: bool = False, gold: int = 0, loot: list[str] | None = None,
               key_id: str = "") -> Entity:
    entity = Entity(
        eid=0, kind="feature", name="Chest", glyph="=", color="#e0b45c",
        components={
            "Feature": Feature(kind="chest"),
            "Chest": Chest(opened=False, locked=locked, trapped=trapped,
                           loot=[{"base_id": b} for b in (loot or [])],
                           gold=gold, key_id=key_id),
        },
        tags={"feature", "chest", "container"}, blocks=False, layer=2,
    )
    state.place(entity, pos)
    return entity


def make_shop(state: GameState, pos: PointLike, *, name: str = "Merchant",
              gold: int = 200, gambling: bool = False,
              stock: Iterable[int] = ()) -> Entity:
    entity = Entity(
        eid=0, kind="feature", name=name, glyph="$", color="#ffe66d",
        components={
            "Feature": Feature(kind="shop"),
            "Shop": Shop(gold=gold, gambling=gambling,
                         stock=list(stock), shopkeeper_name=name),
        },
        tags={"feature", "shop", "merchant"}, blocks=True, layer=3,
    )
    state.place(entity, pos)
    return entity


__all__ = [
    "blank_state", "prepare_appearances", "appearance_label", "make_item",
    "refresh_item", "identify_item", "slot_for", "equip_item", "add_to_inventory",
    "make_player", "make_monster", "spawn_pack", "make_trap", "make_feature",
    "make_chest", "make_shop", "EQUIP_CATEGORIES", "UNIDENTIFIED_CATEGORIES",
]
