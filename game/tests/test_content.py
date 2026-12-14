"""Content validation tests for NEON DEPTHS.

Proves:
- CONTENT.validate() == []
- >= 60 non-boss monsters, >= 66 total
- Every monster schema/attack/status/biome valid
- Every floor 1..27 has monster candidates
- Exactly 5 class ids, 9 skills each
- Every boss floor resolves, boss summons resolve
- All item/spell/recipe/achievement refs resolve
- Every monster instantiates via make_monster on blank state
- Every item instantiates via make_item on blank state
"""
import pytest
from game.core.data import CONTENT, VALID_STATUSES, VALID_GENERATORS
from game.entities.factory import blank_state, make_monster, make_item
from game.core.rng import Rng
from game.core.geom import Point


class TestContentValidation:
    """Core validation - must pass with zero errors."""

    def test_validate_returns_empty(self):
        """CONTENT.validate() must return empty list."""
        errors = CONTENT.validate()
        assert errors == [], f"Validation errors: {errors}"


class TestMonsterCounts:
    """Monster count requirements."""

    def test_total_monsters_at_least_66(self):
        """Total monsters (including bosses) >= 66."""
        total = len(CONTENT.monsters)
        assert total >= 66, f"Expected >= 66 total monsters, got {total}"

    def test_non_boss_monsters_at_least_60(self):
        """Non-boss monsters >= 60."""
        non_boss = sum(1 for m in CONTENT.monsters.values() if not m.get("boss_floor"))
        assert non_boss >= 60, f"Expected >= 60 non-boss monsters, got {non_boss}"

    def test_exactly_6_bosses(self):
        """Exactly 6 boss monsters on floors 5, 10, 15, 20, 25, 27."""
        bosses = [m for m in CONTENT.monsters.values() if m.get("boss_floor")]
        assert len(bosses) == 6, f"Expected 6 bosses, got {len(bosses)}"
        boss_floors = sorted(int(b["boss_floor"]) for b in bosses)
        assert boss_floors == [5, 10, 15, 20, 25, 27], f"Boss floors: {boss_floors}"


class TestMonsterSchema:
    """Every monster has valid schema, attacks, statuses, biomes."""

    def test_all_monsters_have_required_fields(self):
        """Each monster has all required fields."""
        required = {"id", "name", "glyph", "color", "hp", "power", "defense",
                    "speed", "accuracy", "evasion", "xp", "depth", "biomes",
                    "ai", "attacks", "traits", "tags", "lore"}
        for mid, m in CONTENT.monsters.items():
            missing = required - set(m.keys())
            assert not missing, f"Monster {mid} missing fields: {missing}"

    def test_all_attacks_have_valid_statuses(self):
        """All attack effects reference valid statuses."""
        for mid, m in CONTENT.monsters.items():
            for atk in m.get("attacks", []):
                for eff in atk.get("effects", []):
                    st = eff.get("status")
                    assert st in VALID_STATUSES, f"Monster {mid} attack '{atk.get('name')}': unknown status {st!r}"

    def test_all_traits_auras_have_valid_statuses(self):
        """All aura_status traits reference valid statuses."""
        for mid, m in CONTENT.monsters.items():
            for st in m.get("traits", {}).get("aura_status", []) or []:
                assert st in VALID_STATUSES, f"Monster {mid}: unknown aura status {st!r}"

    def test_all_biomes_valid(self):
        """All monster biomes reference valid biome ids."""
        valid_biomes = set(CONTENT.biomes.keys())
        for mid, m in CONTENT.monsters.items():
            for b in m.get("biomes", []):
                assert b in valid_biomes, f"Monster {mid}: unknown biome {b!r}"

    def test_all_depths_valid(self):
        """All monster depth ranges are within 1..27."""
        for mid, m in CONTENT.monsters.items():
            depth = m.get("depth", [1, 27])
            lo, hi = depth[0], depth[1]
            assert 1 <= lo <= 27, f"Monster {mid}: depth lo {lo} out of range"
            assert 1 <= hi <= 27, f"Monster {mid}: depth hi {hi} out of range"
            assert lo <= hi, f"Monster {mid}: depth lo > hi"

    def test_boss_floor_mapping_valid(self):
        """Boss floor mapping matches monster boss_floor."""
        for floor, boss_id in CONTENT.boss_floors.items():
            boss = CONTENT.monster(boss_id)
            assert boss is not None, f"Boss floor {floor}: unknown monster {boss_id!r}"
            assert int(boss.get("boss_floor", 0)) == int(floor), \
                f"Boss {boss_id} has boss_floor {boss.get('boss_floor')}, expected {floor}"


class TestFloorCoverage:
    """Every floor 1..27 has monster candidates for its biome."""

    def test_every_floor_has_monsters(self):
        """Each floor 1-27 has at least 3 non-boss monster candidates."""
        for depth in range(1, 28):
            biome = CONTENT.biome_for_floor(depth)
            monsters = CONTENT.monsters_for(depth, biome["id"], include_boss=False)
            assert len(monsters) >= 3, \
                f"Floor {depth} ({biome['id']}): only {len(monsters)} monsters, need >= 3"


class TestClasses:
    """Class definitions - exactly 5 classes, 9 skills each."""

    def test_exactly_5_classes(self):
        """Exactly 5 class definitions."""
        assert len(CONTENT.classes) == 5, f"Expected 5 classes, got {len(CONTENT.classes)}"

    def test_class_ids_match_expected(self):
        """Class ids are the expected ones."""
        expected = {"warrior", "rogue", "mage", "ranger", "necromancer"}
        actual = set(CONTENT.classes.keys())
        assert actual == expected, f"Class ids mismatch: expected {expected}, got {actual}"

    def test_each_class_has_9_skills(self):
        """Each class has exactly 9 skills."""
        for cid, c in CONTENT.classes.items():
            skills = c.get("skills", [])
            assert len(skills) == 9, f"Class {cid}: expected 9 skills, got {len(skills)}"

    def test_each_class_has_3_branches(self):
        """Each class has exactly 3 branches."""
        for cid, c in CONTENT.classes.items():
            branches = c.get("branches", [])
            assert len(branches) == 3, f"Class {cid}: expected 3 branches, got {len(branches)}"

    def test_skill_requirements_resolve(self):
        """All skill requirements reference existing skill ids in the same class."""
        for cid, c in CONTENT.classes.items():
            skill_ids = {s["id"] for s in c.get("skills", [])}
            for skill in c.get("skills", []):
                for req in skill.get("requires", []):
                    assert req in skill_ids, f"Class {cid} skill {skill['id']}: unknown requirement {req}"

    def test_starting_kit_items_resolve(self):
        """All starting kit items exist in item database."""
        for cid, c in CONTENT.classes.items():
            for item_id in c.get("starting_kit", []):
                assert item_id in CONTENT.items, f"Class {cid}: starting kit item {item_id!r} not found"

    def test_starting_spells_resolve(self):
        """All starting spells exist in spell database."""
        for cid, c in CONTENT.classes.items():
            for spell_id in c.get("starting_spells", []):
                assert spell_id in CONTENT.spells, f"Class {cid}: starting spell {spell_id!r} not found"


class TestBossSummons:
    """Boss summons must resolve to existing monsters."""

    def test_all_boss_summons_resolve(self):
        """Every monster summoned by a boss phase exists."""
        for floor, boss_id in CONTENT.boss_floors.items():
            boss = CONTENT.monster(boss_id)
            assert boss is not None
            for phase in boss.get("traits", {}).get("phases", []):
                for summon_id in phase.get("summons", []):
                    summon = CONTENT.monster(summon_id)
                    assert summon is not None, \
                        f"Boss {boss_id} (floor {floor}) summons unknown monster {summon_id!r}"


class TestItemReferences:
    """All item references in spells, recipes, affixes, sets resolve."""

    def test_spell_use_spell_items_resolve(self):
        """Items with use_spell reference valid spells."""
        for iid, item in CONTENT.items.items():
            spell_id = item.get("use_spell")
            if spell_id:
                assert spell_id in CONTENT.spells, f"Item {iid}: use_spell {spell_id!r} not found"

    def test_scroll_items_have_effect_or_spell(self):
        """Scroll items have either effect or use_spell."""
        for iid, item in CONTENT.items.items():
            if item.get("category") == "scroll":
                assert item.get("effect") or item.get("use_spell"), \
                    f"Scroll {iid}: missing effect and use_spell"

    def test_wand_items_have_use_spell(self):
        """Wand items have use_spell."""
        for iid, item in CONTENT.items.items():
            if item.get("category") == "wand":
                assert item.get("use_spell"), f"Wand {iid}: missing use_spell"

    def test_unidentified_categories_have_appearance(self):
        """Items in unidentified categories have appearance field."""
        unidentified_cats = {"potion", "scroll", "wand", "ring", "amulet", "food"}
        for iid, item in CONTENT.items.items():
            cat = item.get("category")
            if cat in unidentified_cats and not item.get("artifact"):
                assert item.get("appearance"), f"Item {iid}: missing appearance for category {cat}"

    def test_recipe_result_resolves(self):
        """All recipe results exist as item bases."""
        for rid, recipe in CONTENT.recipes.items():
            result = recipe.get("result")
            assert result in CONTENT.items, f"Recipe {rid}: result {result!r} not found"

    def test_recipe_ingredients_resolve(self):
        """All recipe ingredients exist as item bases."""
        for rid, recipe in CONTENT.recipes.items():
            for ing in recipe.get("ingredients", []):
                assert ing in CONTENT.items, f"Recipe {rid}: ingredient {ing!r} not found"

    def test_set_pieces_resolve(self):
        """All set pieces exist as item bases."""
        for set_id, s in CONTENT.sets.items():
            for piece in s.get("pieces", []):
                assert piece in CONTENT.items, f"Set {set_id}: piece {piece!r} not found"

    def test_affix_references_valid_slots(self):
        """Affix slots reference valid equipment slots."""
        valid_slots = {"weapon", "armor", "helm", "gloves", "boots", "shield", "ring", "amulet", "staff"}
        for aid, affix in CONTENT.affixes.items():
            for slot in affix.get("slots", []):
                assert slot in valid_slots, f"Affix {aid}: unknown slot {slot!r}"


class TestSpellReferences:
    """All spell references in classes resolve."""

    def test_spell_class_references_resolve(self):
        """Spells reference valid class ids."""
        for sid, spell in CONTENT.spells.items():
            for cid in spell.get("classes", []):
                assert cid in CONTENT.classes, f"Spell {sid}: unknown class {cid!r}"

    def test_spell_effect_statuses_valid(self):
        """Spell effects reference valid statuses."""
        for sid, spell in CONTENT.spells.items():
            for eff in spell.get("effects", []):
                st = eff.get("status")
                if st:
                    assert st in VALID_STATUSES, f"Spell {sid}: unknown status {st!r}"


class TestAchievementReferences:
    """Achievement references are valid."""

    def test_achievement_kinds_valid(self):
        """Achievement kinds are from known set."""
        known_kinds = {
            "kill_count", "run_kill_count", "reach_depth", "win",
            "defeat_boss", "run_gold_spent", "gold_held", "run_identify",
            "craft_count", "hoarder", "full_set", "find_artifact",
            "class_win", "death_depth", "death_by", "death_cause",
            "depth_under_turns", "depth_without_kills", "daily_runs"
        }
        for aid, ach in CONTENT.achievements.items():
            kind = ach.get("kind")
            assert kind in known_kinds, f"Achievement {aid}: unknown kind {kind!r}"

    def test_achievement_defeat_boss_references_valid_boss(self):
        """defeat_boss achievements reference valid boss ids."""
        for aid, ach in CONTENT.achievements.items():
            if ach.get("kind") == "defeat_boss":
                boss_id = ach.get("value")
                assert boss_id in CONTENT.monsters, f"Achievement {aid}: defeat_boss references unknown {boss_id!r}"
                assert CONTENT.monsters[boss_id].get("boss_floor"), f"Achievement {aid}: {boss_id} is not a boss"


class TestFactoryInstantiation:
    """Every monster and item can be instantiated via factory on blank state."""

    @pytest.fixture
    def state(self):
        """Blank game state for testing."""
        return blank_state(seed=12345, depth=1)

    @pytest.fixture
    def rng(self):
        """Deterministic RNG for testing."""
        return Rng(12345)

    def test_all_monsters_instantiate(self, state, rng):
        """Every non-boss monster can be created via make_monster."""
        for mid, m in CONTENT.monsters.items():
            if m.get("boss_floor"):
                continue  # skip bosses for this test (need specific depth)
            # Use a depth within the monster's range
            depth = max(1, min(m["depth"][0], 27))
            # Create a fresh state at the right depth for each monster
            test_state = blank_state(seed=12345, depth=depth)
            test_rng = Rng(12345 + hash(mid) % 10000)
            pos = Point(10, 10)
            try:
                entity = make_monster(test_state, mid, pos, test_rng, depth)
                assert entity is not None
                assert entity.kind == "monster"
                assert entity.components.get("MonsterInfo") is not None
                assert entity.components.get("AI") is not None
                assert entity.components.get("Attacks") is not None
                assert entity.components.get("Stats") is not None
            except Exception as e:
                pytest.fail(f"Failed to instantiate monster {mid}: {e}")

    def test_all_bosses_instantiate_at_correct_floor(self, state, rng):
        """Each boss can be created at its designated floor."""
        for floor, boss_id in CONTENT.boss_floors.items():
            test_state = blank_state(seed=12345, depth=floor)
            test_rng = Rng(12345 + floor * 100)
            pos = Point(10, 10)
            try:
                entity = make_monster(test_state, boss_id, pos, test_rng, floor, boss=True)
                assert entity is not None
                assert entity.kind == "monster"
                info = entity.components.get("MonsterInfo")
                assert info is not None
                assert info.boss is True
                assert info.boss_floor == floor
                assert entity.components.get("Boss") is not None
            except Exception as e:
                pytest.fail(f"Failed to instantiate boss {boss_id} at floor {floor}: {e}")

    def test_all_items_instantiate(self, state, rng):
        """Every item base can be created via make_item."""
        for iid, base in CONTENT.items.items():
            # Use depth within item's range
            depth = max(1, min(base.get("depth", [1, 27])[0], 27))
            test_state = blank_state(seed=12345, depth=depth)
            test_rng = Rng(12345 + hash(iid) % 10000)
            try:
                entity = make_item(test_state, iid, test_rng, depth, identified=True, with_affixes=False)
                assert entity is not None
                assert entity.kind == "item"
                assert entity.components.get("Item") is not None
                item_comp = entity.components["Item"]
                assert item_comp.base_id == iid
            except Exception as e:
                pytest.fail(f"Failed to instantiate item {iid}: {e}")

    def test_all_spells_resolve_in_factory(self):
        """All spells referenced by items/classes exist."""
        # This is covered by other tests, but verify spell database integrity
        for sid, spell in CONTENT.spells.items():
            assert "id" in spell
            assert "name" in spell
            assert "kind" in spell
            assert "mp" in spell
            assert "range" in spell
            assert "target" in spell


class TestBiomeGenerators:
    """All biomes have valid generators."""

    def test_all_biomes_have_valid_generator(self):
        """Each biome's generator is in VALID_GENERATORS."""
        for bid, biome in CONTENT.biomes.items():
            gen = biome.get("generator")
            assert gen in VALID_GENERATORS, f"Biome {bid}: unknown generator {gen!r}"

    def test_schedule_has_27_floors(self):
        """Biome schedule has exactly 27 entries."""
        assert len(CONTENT.schedule) == 27, f"Schedule has {len(CONTENT.schedule)} floors, expected 27"

    def test_schedule_biomes_exist(self):
        """All biomes in schedule exist in biomes dict."""
        for i, bid in enumerate(CONTENT.schedule, 1):
            assert bid in CONTENT.biomes, f"Schedule floor {i}: unknown biome {bid!r}"


class TestDataIntegrity:
    """Additional data integrity checks."""

    def test_monster_ai_types_known(self):
        """Monster AI types are from known set."""
        known_ai = {
            "melee", "pack", "archer", "caster", "thief", "ghost",
            "mimic", "regenerator", "exploder", "summoner", "ambusher",
            "patrol", "boss_melee", "boss_caster"
        }
        for mid, m in CONTENT.monsters.items():
            ai = m.get("ai")
            assert ai in known_ai, f"Monster {mid}: unknown AI type {ai!r}"

    def test_monster_elements_known(self):
        """Monster attack elements are from known set."""
        known_elements = {
            "physical", "fire", "cold", "poison", "acid", "psychic",
            "void", "necrotic", "holy", "lightning", "arcane"
        }
        for mid, m in CONTENT.monsters.items():
            for atk in m.get("attacks", []):
                elem = atk.get("element", "physical")
                assert elem in known_elements, f"Monster {mid} attack '{atk.get('name')}': unknown element {elem!r}"

    def test_no_duplicate_monster_ids(self):
        """No duplicate monster ids."""
        ids = list(CONTENT.monsters.keys())
        assert len(ids) == len(set(ids)), "Duplicate monster ids found"

    def test_no_duplicate_item_ids(self):
        """No duplicate item ids."""
        ids = list(CONTENT.items.keys())
        assert len(ids) == len(set(ids)), "Duplicate item ids found"

    def test_no_duplicate_spell_ids(self):
        """No duplicate spell ids."""
        ids = list(CONTENT.spells.keys())
        assert len(ids) == len(set(ids)), "Duplicate spell ids found"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])