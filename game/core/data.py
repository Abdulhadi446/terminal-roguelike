"""Content database: all monsters, items, spells, biomes and classes are JSON.

Loading is intentionally forgiving so a partially-written content pack still
boots; ``validate()`` reports everything that is wrong for the test suite.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Iterable

DATA_FILES = (
    "biomes", "monsters", "items", "spells", "classes",
    "achievements", "lore", "recipes",
)

VALID_GENERATORS = {"rooms", "caves", "flooded", "lava", "ice", "crypt", "forest", "void", "arena"}
VALID_STATUSES = {
    "poison", "burning", "frozen", "stunned", "bleeding", "haste", "slow",
    "invisible", "confused", "blessed", "cursed", "wet", "chilled", "blind",
    "silenced", "weakened", "fortified", "shielded", "might", "regenerating",
}


def _read_json(path: Path) -> dict:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as exc:
        raise ValueError(f"bad JSON in {path}: {exc}") from exc


class ContentDB:
    def __init__(self, data_dir: str | Path | None = None):
        self.data_dir: Path | None = Path(data_dir) if data_dir else None
        self.raw: dict[str, dict] = {}
        self.biomes: dict[str, dict] = {}
        self.monsters: dict[str, dict] = {}
        self.items: dict[str, dict] = {}
        self.spells: dict[str, dict] = {}
        self.classes: dict[str, dict] = {}
        self.achievements: dict[str, dict] = {}
        self.recipes: dict[str, dict] = {}
        self.affixes: dict[str, dict] = {}
        self.sets: dict[str, dict] = {}
        self.appearances: dict[str, list[str]] = {}
        self.lore: dict = {}
        self.schedule: list[str] = []
        self.boss_floors: dict[int, str] = {}
        self.load()

    # ------------------------------------------------------------------ load
    def _text(self, name: str) -> str:
        if self.data_dir is not None:
            path = self.data_dir / f"{name}.json"
            if path.exists():
                return path.read_text(encoding="utf-8")
        try:
            from importlib.resources import files
            return files("game.data").joinpath(f"{name}.json").read_text(encoding="utf-8")
        except (FileNotFoundError, ModuleNotFoundError, TypeError):
            return "{}"

    def load(self) -> None:
        for name in DATA_FILES:
            try:
                self.raw[name] = json.loads(self._text(name))
            except json.JSONDecodeError as exc:
                raise ValueError(f"bad JSON in {name}.json: {exc}") from exc

        biomes_doc = self.raw.get("biomes", {})
        self.biomes = {b["id"]: b for b in biomes_doc.get("biomes", [])}
        self.schedule = list(biomes_doc.get("schedule", []))
        self.boss_floors = {int(k): v for k, v in biomes_doc.get("bosses", {}).items()}

        self.monsters = {m["id"]: m for m in self.raw.get("monsters", {}).get("monsters", [])}

        items_doc = self.raw.get("items", {})
        self.items = {i["id"]: i for i in items_doc.get("bases", [])}
        self.appearances = items_doc.get("appearances", {})
        self.affixes = {
            a["id"]: a
            for group in ("prefixes", "suffixes")
            for a in items_doc.get("affixes", {}).get(group, [])
        }
        self.sets = {s["id"]: s for s in items_doc.get("sets", [])}

        self.spells = {s["id"]: s for s in self.raw.get("spells", {}).get("spells", [])}
        self.classes = {c["id"]: c for c in self.raw.get("classes", {}).get("classes", [])}
        self.achievements = {
            a["id"]: a for a in self.raw.get("achievements", {}).get("achievements", [])
        }
        self.recipes = {r["id"]: r for r in self.raw.get("recipes", {}).get("recipes", [])}
        self.lore = self.raw.get("lore", {})

    # --------------------------------------------------------------- lookups
    def monster(self, monster_id: str) -> dict | None:
        return self.monsters.get(monster_id)

    def item_base(self, base_id: str) -> dict | None:
        return self.items.get(base_id)

    def spell(self, spell_id: str) -> dict | None:
        return self.spells.get(spell_id)

    def biome(self, biome_id: str) -> dict | None:
        return self.biomes.get(biome_id)

    def class_def(self, class_id: str) -> dict | None:
        return self.classes.get(class_id)

    def achievement(self, ach_id: str) -> dict | None:
        return self.achievements.get(ach_id)

    def affix(self, affix_id: str) -> dict | None:
        return self.affixes.get(affix_id)

    def set_def(self, set_id: str) -> dict | None:
        return self.sets.get(set_id)

    def recipe(self, recipe_id: str) -> dict | None:
        return self.recipes.get(recipe_id)

    def appearances_for(self, category: str) -> list[str]:
        return list(self.appearances.get(category, []))

    # ----------------------------------------------------------------- floors
    def biome_for_floor(self, depth: int) -> dict:
        depth = max(1, min(int(depth), max(1, len(self.schedule))))
        if not self.schedule:
            return self.biomes.get("crypt", {
                "id": "crypt", "name": "The Crypt", "generator": "rooms",
                "ambient": 40, "palette": {},
            })
        bid = self.schedule[depth - 1]
        return self.biomes.get(bid, next(iter(self.biomes.values())))

    def boss_for_floor(self, depth: int) -> dict | None:
        boss_id = self.boss_floors.get(int(depth))
        return self.monster(boss_id) if boss_id else None

    def floor_name(self, depth: int) -> str:
        biome = self.biome_for_floor(depth)
        names = biome.get("names") or [biome.get("name", "The Depths")]
        # Stable variation by depth without consuming run RNG.
        base = names[(depth - 1) % len(names)]
        if depth in self.boss_floors:
            return f"{base} · Boss Gate"
        if depth == len(self.schedule):
            return "The Hollow Throne"
        return base

    @property
    def max_depth(self) -> int:
        return max(1, len(self.schedule)) if self.schedule else 27

    # -------------------------------------------------------------- filtering
    def monster_ok_for(self, monster: dict, depth: int, biome_id: str | None = None) -> bool:
        if monster.get("boss_floor"):
            return int(monster["boss_floor"]) == int(depth)
        lo, hi = (monster.get("depth") or [1, self.max_depth])[:2]
        if not (lo <= depth <= hi):
            return False
        biomes = monster.get("biomes")
        if biomes is not None and biome_id is not None and biome_id not in biomes:
            return False
        return True

    def monsters_for(self, depth: int, biome_id: str | None = None,
                     include_boss: bool = False) -> list[dict]:
        out = []
        for m in self.monsters.values():
            if m.get("boss_floor") and not include_boss:
                continue
            if self.monster_ok_for(m, depth, biome_id):
                out.append(m)
        return out

    def items_for(self, depth: int, category: str | None = None,
                  biome_id: str | None = None) -> list[dict]:
        out = []
        for item in self.items.values():
            lo, hi = (item.get("depth") or [1, self.max_depth])[:2]
            if not (lo <= depth <= hi):
                continue
            if category and item.get("category") != category:
                continue
            biomes = item.get("biomes")
            if biomes is not None and biome_id is not None and biome_id not in biomes:
                continue
            if item.get("unique") and not item.get("artifact"):
                continue
            out.append(item)
        return out

    # -------------------------------------------------------------- validate
    def validate(self) -> list[str]:
        errors: list[str] = []

        def ref(collection: dict, value, where: str):
            if value and value not in collection:
                errors.append(f"{where}: unknown reference {value!r}")

        if len(self.monsters) < 1:
            errors.append("monsters: empty")
        for mid, m in self.monsters.items():
            for key in ("name", "glyph", "hp", "depth", "ai", "attacks"):
                if key not in m:
                    errors.append(f"monster {mid}: missing {key}")
            for atk in m.get("attacks", []):
                for eff in atk.get("effects", []):
                    st = eff.get("status")
                    if st and st not in VALID_STATUSES:
                        errors.append(f"monster {mid}: unknown status {st!r}")
            for st in m.get("traits", {}).get("aura_status", []) or []:
                if st not in VALID_STATUSES:
                    errors.append(f"monster {mid}: unknown aura status {st!r}")
            bf = m.get("boss_floor")
            if bf is not None and int(bf) not in self.boss_floors:
                errors.append(f"monster {mid}: boss floor {bf} missing from biomes.bosses")

        if len(self.spells) < 1:
            errors.append("spells: empty")
        for sid, s in self.spells.items():
            for cid in s.get("classes", []):
                ref(self.classes, cid, f"spell {sid}")
            for eff in s.get("effects", []):
                st = eff.get("status")
                if st and st not in VALID_STATUSES:
                    errors.append(f"spell {sid}: unknown status {st!r}")

        if len(self.classes) != 5:
            errors.append(f"classes: expected 5, got {len(self.classes)}")
        for cid, c in self.classes.items():
            for item_id in c.get("starting_kit", []):
                if item_id.startswith("spell:"):
                    ref(self.spells, item_id.split(":", 1)[1], f"class {cid} kit")
                else:
                    ref(self.items, item_id, f"class {cid} kit")
            for skill in c.get("skills", []):
                for req in skill.get("requires", []):
                    if req not in {s.get("id") for s in c.get("skills", [])}:
                        errors.append(f"class {cid} skill {skill.get('id')}: unknown requirement {req}")
            ability = c.get("ability", {}).get("id")
            if ability:
                # abilities may live in spells.json or be built into magic.py
                if ability not in self.spells and ability not in {
                    "battle_cry", "shadow_step", "blink", "volley", "raise_dead",
                    "arcane_pulse", "second_wind", "hunters_mark", "bone_armor",
                }:
                    errors.append(f"class {cid}: unknown ability {ability!r}")

        for iid, item in self.items.items():
            cat = item.get("category")
            if cat in ("potion", "scroll", "wand", "ring", "amulet", "food") and not item.get("appearance"):
                errors.append(f"item {iid}: missing appearance category")
            if cat == "wand" and not item.get("use_spell"):
                errors.append(f"item {iid}: wand without use_spell")
            if cat == "scroll" and not item.get("use_spell") and not item.get("effect"):
                errors.append(f"item {iid}: scroll with no spell/effect")
            ref(self.spells, item.get("use_spell"), f"item {iid}")

        for rid, r in self.recipes.items():
            ref(self.items, r.get("result"), f"recipe {rid}")
            for ing in r.get("ingredients", []):
                ref(self.items, ing, f"recipe {rid}")

        for set_id, s in self.sets.items():
            for piece in s.get("pieces", []):
                ref(self.items, piece, f"set {set_id}")

        if not self.schedule:
            errors.append("biomes: empty schedule")
        else:
            if len(self.schedule) < 27:
                errors.append(f"biomes: schedule has {len(self.schedule)} floors, need 27")
            for i, bid in enumerate(self.schedule, start=1):
                if bid not in self.biomes:
                    errors.append(f"biomes: floor {i} references unknown biome {bid!r}")
        for bid, b in self.biomes.items():
            gen = b.get("generator")
            if gen not in VALID_GENERATORS:
                errors.append(f"biome {bid}: unknown generator {gen!r}")
        for floor, boss_id in self.boss_floors.items():
            if boss_id not in self.monsters:
                errors.append(f"boss floor {floor}: unknown monster {boss_id!r}")
            if not (1 <= floor <= max(1, len(self.schedule))):
                errors.append(f"boss floor {floor}: outside schedule")
        return errors


_CONTENT: ContentDB | None = None


def get_content(reload: bool = False) -> ContentDB:
    global _CONTENT
    if _CONTENT is None or reload:
        _CONTENT = ContentDB()
    return _CONTENT


CONTENT = get_content()
