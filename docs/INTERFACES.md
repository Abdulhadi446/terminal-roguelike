# NEON DEPTHS — shared interfaces (v1)

This file is the contract between every module and every agent. **Read it before
writing code.** If a signature here is wrong or impossible, report the problem
in your final message instead of silently changing a shared name. Additive
helpers are fine; renaming/removing anything below is not.

Repo: `/home/abdulhadi/Projects/terminal-roguelike`
Interpreter: `.venv/bin/python` (Python 3.14, Textual 8.2.8, Rich 15, pytest 9).

## Non-negotiable rules

1. **Core and systems never import `game.ui` or Textual.** The UI consumes
   `GameState`, its message list and its `GameEvent`s. `game.core.*` and
   `game.systems.*` must stay headless and testable.
2. **All randomness comes from `Rng`** (`game/core/rng.py`). Never use the
   `random` module, `time`, or `hash()` for simulation decisions. Use named
   streams: `state.stream("label")` or `state.floor_stream("loot", depth)`.
3. **Action functions do not advance time.** A player-facing UI wrapper performs
   one action, then calls `game.systems.turn.advance_turn(state)` exactly once
   (unless the action was free, e.g. examine/help). Systems may call each other,
   but never call `advance_turn` themselves.
4. **One mutable state object.** Everything lives in `GameState`; no module
   globals except the immutable content database.
5. **Determinism.** Same seed + same ordered actions = same result. Save/load
   must preserve RNG state, named streams, entity ids and the position index.
6. **Disjoint file ownership.** Do not edit files owned by another worker.
   Shared files (`docs/INTERFACES.md`, `game/core/*`, `game/entities/*`,
   `game/data/*`, UI, README) are owned by the main thread (content JSON is
   owned by the content worker).
7. Run `/home/abdulhadi/Projects/terminal-roguelike/.venv/bin/python -m pytest -q`
   before reporting done. Add tests in your own `test_*.py` files. Keep commands
   short; long ones in the background.

## Package layout

```
game/
  core/        geom.py rng.py events.py ecs.py rules.py data.py state.py
  entities/    components.py factory.py
  world/       tile.py map.py fov.py physics.py worldgen/
  systems/     ai.py combat.py movement.py status.py turn.py noise.py
               items.py inventory.py crafting.py shops.py
               magic.py progression.py dungeon.py save.py
  data/        *.json
  ui/          Textual app/screens/widgets (main thread)
  tests/
```

## State and entities

`game.core.state.GameState` (dataclass, picklable) key fields:

| field | meaning |
|---|---|
| `seed: int` | origin seed, shown on death screen |
| `rng: Rng` | root stream |
| `streams: dict[str, Rng]` | stable named streams (saved) |
| `map: GameMap` | current floor only |
| `width, height` | map dimensions |
| `depth: int` | 1..27 |
| `turn: int` | world ticks (not player actions) |
| `player_turns: int` | accepted player actions |
| `player_id: int` | always 1 |
| `entities: dict[int, Entity]` | every entity, including carried items |
| `entities_at: dict[(x,y), set[int]]` | derived occupancy index |
| `messages: list[dict]` | `{text,color,turn,count}` for the log |
| `events: list[GameEvent]` | drained by the UI each frame |
| `run_stats: dict[str,int]` | counters for achievements |
| `identified_bases: set[str]` | per-run item-base knowledge |
| `appearances: dict[category, dict[base_id, word]]` | per-run looks |
| `seen_monsters: set[str]` | bestiary knowledge |
| `flags, notes, config` | free-form run metadata |
| `run_id, started_at` | morgue/history |
| `run_active, dead, victory` | run lifecycle |
| `death_cause, death_text, killer_id, killer_name` | death details |

Important methods: `state.player`, `state.entity(eid)`, `state.place(e,pos)`,
`state.move(e,pos)`, `state.stash(e)` (carried, pos `(-1,-1)`),
`state.remove_entity(e)`, `state.reindex()`, `state.entity_at(pos, blocking=…)`,
`state.items_at(pos)`, `state.free_at(pos)`, `state.find_free_near(pos,r)`,
`state.log(text,color)`, `state.emit(kind,**data)`, `state.drain_events()`,
`state.stream(label)`, `state.floor_stream(purpose,depth)`, `state.bump(key,n)`,
`state.record_kill(monster)`, `state.game_over(cause,text,killer)`, `state.win()`.

Entity: `Entity(eid, kind, name, glyph, color, x, y, components, tags, alive,
blocks, layer)`. `kind` is one of `player | monster | item | feature | trap`.
Component keys are the **class names** from `game/entities/components.py`:
`Stats`, `Actor`, `Attack`/`Attacks`, `MonsterInfo`, `AI`, `Player`,
`Inventory`, `Equipment`, `Item`, `StatusSet`, `Skills`, `Spellbook`, `Trap`,
`Feature`, `Chest`, `Shop`, `Light`, `Boss`, `Resistances`, `Passives`, `Regen`,
`Lore`, `Aura`, `Timer`.

Carried items are still real entities; the inventory and equipment slots store
entity ids. Always use `state.stash(item)` when removing an item from the floor.

## Content database

`game.core.data.CONTENT` is loaded at import. Accessors: `monster(id)`,
`item_base(id)`, `spell(id)`, `biome(id)`, `class_def(id)`, `achievement(id)`,
`affix(id)`, `set_def(id)`, `recipe(id)`, `appearances_for(category)`,
`biome_for_floor(depth)`, `boss_for_floor(depth)`, `floor_name(depth)`,
`monster_ok_for`, `monsters_for(depth,biome_id,include_boss=False)`,
`items_for(depth,category,biome_id)`, `max_depth`, `validate()`.
Content files are `game/data/{biomes,monsters,items,spells,classes,achievements,
recipes,lore}.json`.

## Entity factory

`game/entities/factory.py` is the only place content becomes entities:

```python
blank_state(seed, width=80, height=34, depth=1, game_map=None) -> GameState
prepare_appearances(state) -> None          # run start, idempotent
make_item(state, base_id|dict, rng, depth, *, pos=None, identified=None,
          with_affixes=True, rarity=None, enchant=None) -> Entity
refresh_item(item_entity) -> None           # after identify/curse
identify_item(state, item_entity) -> bool
slot_for(item_entity) -> str | None
equip_item(state, item_entity) -> bool
add_to_inventory(state, item_entity, *, auto_equip=False, pos=None) -> bool
make_player(state, class_id="warrior") -> Entity      # eid 1 + starting kit
make_monster(state, id|dict, pos, rng, depth, *, pack_id=None, boss=None,
             name_suffix="") -> Entity
spawn_pack(state, id, origin, count, rng, depth, radius=2) -> list[Entity]
make_trap(state, kind, pos, *, potency=1, hidden=True, armed=True, meta=None)
make_feature(state, kind, pos, *, name=None, glyph="&", color="#e0b45c",
             meta=None, blocks=False) -> Entity
make_chest(state, pos, *, locked=False, trapped=False, gold=0, loot=None,
           key_id="") -> Entity
make_shop(state, pos, *, name="Merchant", gold=200, gambling=False,
          stock=()) -> Entity
```

`make_player` sets up `Stats`, `Actor(energy=100)`, `Player`, `Inventory`,
`Equipment`, `StatusSet`, `Skills`, `Spellbook`, `Passives`, `Resistances` and
equips the class kit. Unidentified categories are `potion`, `scroll`, `wand`,
`ring`, `amulet`; `prepare_appearances` assigns each base id a per-run adjective.

## World generation

`game/world/worldgen/__init__.py` exports `generate_map` and the dataclasses.
Every generator (`rooms`, `caves`, `flooded`, `lava`, `ice`, `crypt`, `forest`,
`void`, `arena`) must be reachable through `biome["generator"]`.

```python
@dataclass
class MonsterSpawn:
    def_id: str
    pos: Point
    boss: bool = False
    pack_id: int | None = None
    name_suffix: str = ""

@dataclass
class ItemSpawn:
    pos: Point
    base_id: str | None = None       # if None dungeon picks by category/depth
    category: str | None = None
    identified: bool | None = None

@dataclass
class TrapSpawn:
    kind: str                        # spike gas pit teleport alarm acid arrow
    pos: Point
    potency: int = 1
    hidden: bool = True

@dataclass
class FeatureSpawn:
    kind: str                        # shop shrine alchemy chest lever portal
    pos: Point                       # vault puzzle fountain campfire
    meta: dict = field(default_factory=dict)

@dataclass
class Generation:
    map: GameMap
    rooms: list[Room]
    player_start: Point
    up_pos: Point | None
    down_pos: Point | None           # None on floor 27
    monster_spawns: list[MonsterSpawn]
    item_spawns: list[ItemSpawn]
    trap_spawns: list[TrapSpawn]
    feature_spawns: list[FeatureSpawn]
    special_rooms: list[Room]
    boss_arena: dict | None = None
    notes: dict = field(default_factory=dict)

GenerateMap = Callable[[Rng, dict, int, int, int], Generation]
def generate_map(rng, biome: dict, depth: int, width: int = 80,
                 height: int = 34) -> Generation: ...
```

Worldgen must: set `map.depth`, `map.biome_id`, `map.ambient_light` (from
`biome["ambient"]`), `map.theme` (palette), `map.rooms`, `map.player_start`,
`map.up_pos`, `map.down_pos`, `map.special`; carve connected walkable floors
(prove with `flood_fill` from `player_start`); place stairs, doors, water/lava/
grass/ice/forest tiles as the biome demands; put the down stairs far from the
start; and choose valid monsters/items with `CONTENT.monsters_for` /
`CONTENT.items_for`. Boss floors (5, 10, 15, 20, 25, 27) get a
`MonsterSpawn(boss=True)` for `CONTENT.boss_for_floor(depth)` and a boss arena
note. `down_pos` is still returned on boss floors; the dungeon gates it on the
boss being alive. Include special rooms: locked vault with key, shop, shrine,
secret room, trapped corridor, lever/pressure-plate puzzle. Use only tile enums
and hazard/feature kinds that exist in `tile.py` / `components.py`.

## FOV and environment physics

`game/world/fov.py`:

```python
compute_fov(state) -> None       # shadowcast from player, respects walls,
                                 # torch radius/fuel, ambient light, lit rooms,
                                 # static tile/hazard lights; updates map.visible,
                                 # map.seen, map.memory, map.memory_light, map.light
visible_points(state) -> list[Point]
light_level(state, pos) -> int
```

`compute_fov` must be deterministic and cheap (<10 ms for 80x34 is plenty).
Walls are visible but block further rays. Remembered tiles survive in
`map.seen`/`map.memory`, never in `visible`.

`game/world/physics.py`:

```python
tick_environment(state) -> None      # one world tick; called by turn.tick_world
apply_tile_effects(state, entity) -> None  # entry/ongoing lava, water, chasm,
                                           # spikes, gas, status_on_enter
ignite(state, pos, turns=8, potency=1) -> None
extinguish(state, pos) -> None
conduct(state, pos, power=1) -> None
```

Requirements: fire hazards (map.hazards kind `"fire"`) damage and spread to
flammable tiles (`GRASS`, `TALL_GRASS`, `WEB`, `SHRUB`, `TREE`, `MUSHROOM_WALL`),
water/liquid extinguishes, gas near fire explodes in an AoE, electricity
conducts through water, burning entities ignite their tile, lava/burning floors
damage, deep water applies `wet`/drowning pressure, chasms kill or block. Emit
`ambient`/`burst`/`shake` events and use `combat.apply_damage` /
`status.add_status` through lazy imports to avoid cycles. Never apply lethal
damage twice or loop forever; cap spread per tick.

## Combat, status, movement, AI, time

`game/systems/combat.py`:

```python
attack(state, attacker, defender, attack: Attack | None = None,
       *, ranged: bool | None = None) -> dict
apply_damage(state, target, amount, element="physical", source=None,
             tags=()) -> int
heal(state, target, amount, source=None) -> int
add_status(state, target, kind, turns=3, potency=1, source=None, meta=None) -> bool
remove_status(state, target, kind) -> bool
tick_statuses(state, entity) -> None
kill(state, target, source=None, cause=None) -> None
knockback(state, target, origin, distance) -> None
```

`attack` returns `{hit, crit, damage, killed, dodged, blocked}`. Use
`rules.hit_chance`, `crit_chance`, `mitigate`, `damage_multiplier`, weapon
`Attack` from `Attacks.list` or equipped weapon's `combat` (item meta may supply
it). All damage goes through `apply_damage`; all deaths through `kill` (which
also calls `state.record_kill`, drops loot and, for a boss, lazily calls
`game.systems.dungeon.on_boss_killed`). Emit `attack`, `damage`, `float`,
`death`, `shake`, `flash` events. Player death calls `state.game_over(...)`.

`status.py`: `add_status`, `remove_status`, `has_status`, `status_potency`,
`tick_statuses`, `cure_statuses(state, entity, kinds)`. Supported kinds are
`CONTENT` `VALID_STATUSES`. DOTs (`poison`, `burning`, `bleeding`) damage per
tick; `frozen`/`stunned` skip actions; `haste`/`slow` modify Speed via
`rules.STATUS_STAT_MODS` (already handled by `effective_stat`, do not double
apply); `regenerating` heals; `invisible`/`confused` affect AI; `blessed`/
`cursed` affect rolls; `wet` interacts with electricity/cold.

`movement.py`:

```python
passable(state, pos, *, ignore=None, allow_doors=False) -> bool
step(state, entity, dest) -> bool
move_or_attack(state, entity, dest) -> str   # "moved"|"attacked"|"opened"|"blocked"
try_player_move(state, dx, dy) -> bool
open_door(state, pos) -> bool
```

Movement uses `state.map.is_walkable`, blocking entities, no corner-cutting for
diagonals (both orthogonal cells must be open), and locked doors need a matching
key (`Item.tags` `iron`/`bone`, `Chest.key_id` for chests). Closed doors open on
bump. Water is walkable (with consequences from physics); lava/chasm are not.
`try_player_move` must reject if `not turn.can_player_act(state)`. It returns
whether the attempted action counts as a turn.

`noise.py`: `emit_noise(state, pos, radius, source=None)`,
`wake_around(state, pos, radius)`, `heard(state, monster, pos, loudness=1)`.
Noise wakes sleeping AI and gives `AI.last_known`; do not reveal the player
through walls.

`ai.py`:

```python
monster_act(state, monster) -> None
boss_phase_check(state, monster) -> None
```

AI behaviors: melee, pack (flank/avoid crowding), archer/caster (keep distance,
use ranged `Attacks`/`Spellbook`), thief (steal item, flee), ghost (phase through
walls with bounded frequency), mimic (disguised as item until adjacent),
regenerator, exploder (bomb on death), summoner, ambusher, patrol/sleeping,
morale/fleeing, pack alert propagation, A* via `geom.astar`, ranged target
selection, status/cooldown checks. Monsters act only when the scheduler calls
`monster_act`; it must not call `advance_turn`.

`turn.py`:

```python
advance_turn(state, cost=100) -> None
tick_world(state, ticks=1) -> None
can_player_act(state) -> bool
```

Scheduler: `Actor.energy`; 100 = action. `advance_turn` subtracts `cost` from the
player, increments `player_turns`, then ticks the world until the player has
≥100 energy. Each tick: `state.turn += 1`; add each actor's effective Speed to
its energy; when a monster reaches 100, subtract 100 and call
`monster_act` (repeat while ≥100, cap actions per tick); tick statuses,
cooldowns, regen, torch fuel, hunger; call `physics.tick_environment`; run FOV;
stop immediately if `state.dead`/`state.victory`; cap total ticks to avoid
infinite loops. Player starts at 100 energy; after acting at Speed 100 the next
action is available after one world tick. Status/hazard timer units are world
ticks unless otherwise documented.

## Items, crafting, shops

`game/systems/items.py`:

```python
use_item(state, item, target=None) -> bool      # True if a turn is spent
apply_item_effect(state, item, target=None) -> bool
pickup(state, pos=None) -> bool
drop_item(state, item, pos=None) -> bool
equip(state, item) -> bool
unequip(state, slot) -> bool
identify_with_scroll(state, scroll, target=None) -> bool
tick_carried(state) -> None                     # optional per-tick artifacts
```

`use_item` handles potions (`heal`, `mana`, `status`, `cure`, `food`, `fuel`),
scrolls (`identify`, `map`, `remove_curse`, `use_spell`), wands (`use_spell`,
charges), and equipables (equip instead of use). Using an unidentified potion/
scroll/wand identifies its base (`factory.identify_item`); rings/amulets
identify on equip. Cursed equipment cannot be removed without a remove-curse
scroll. Item effects use the same combat/magic primitives. Every action logs and
returns a bool; it never advances time.

`inventory.py`: helpers for stacking, capacity, encumbrance tags
(`encumbered`/`overloaded`/`nimble` on player), equipment stat refresh, item
lookup by base, and `inventory_value`. `rules.effective_stat` already sums
equipped `Item.stats`; add/remove `Passives` flags for equipment effects and
set-bonus flags. Rebuild after equip/unequip.

`crafting.py`: `available_recipes(state)`, `craft(state, recipe_id) -> bool`,
`consume_ingredients`, `discover_recipe`. Recipes require an `alchemy`/`altar`
or `campfire`/forge feature within 1 tile and all ingredients in the pack.

`shops.py`: `open_shop(state, shop_entity)`, `buy(state, shop_entity,
stock_index) -> bool`, `sell(state, shop_entity, item) -> bool`,
`gamble(state, shop_entity) -> bool`, `restock(state, shop_entity)`,
`shop_price(item, shop)`. Gold lives in `Player.gold`; stock lives in
`Shop.stock` as item entity ids. Prices use `Item.value * Shop.multiplier`.
Buying transfers gold, stashes the item and adds it to the inventory; selling
removes it from the pack and adds gold. No time advance.

## Magic, progression, dungeon

`game/systems/magic.py`:

```python
cast_spell(state, caster, spell_id, target_pos=None, target_id=None, *,
           free=False) -> bool
use_ability(state, caster=None, ability_id=None, target_pos=None) -> bool
can_cast(state, caster, spell_id) -> bool
known_spells(state) -> list[str]
```

Spell schema: `kind` damage/heal/buff/debuff/teleport/summon, `mp`, `range`,
`radius`, `target` enemy/tile/self/ally/self_random, `dice`, `element`,
`effects`, `lifesteal`, `summon`, `duration`, `hp_cost`. Apply AoE around the
target, line-of-sight validation, MP/HP cost, cooldown in
`Player.cooldowns`/`AI.cooldowns`, and events (`spell`, `projectile`, `burst`,
`beam`, `flash`). `use_ability` reads the class ability from `CONTENT.class_def`
and mirrors its kind/effects/summon/teleport. Monster casting uses the same
function with `target_pos`. Never advance time.

`progression.py`:

```python
gain_xp(state, amount) -> int             # levels gained
level_up(state) -> None
available_skills(state) -> list[dict]
learn_skill(state, skill_id) -> bool
rebuild_passives(state) -> None
```

`gain_xp` adds to `Player.xp`, levels while `xp >= xp_next`, increases max
HP/MP and base stats, grants skill points, heals a little, and emits `levelup`.
`learn_skill` validates class, branch, tier/requires, and points; applies
`stats` to `Passives.stats`, flags to `Passives.flags`, spells to `Spellbook`,
and records the rank/points. `rebuild_passives` resets learned-skill passives
and re-applies them plus equipment flags/set bonuses. Class skills and abilities
already exist in `classes.json`; never duplicate definitions in Python.

`dungeon.py`:

```python
start_new_run(class_id="warrior", seed=None, daily=False,
              width=80, height=34) -> GameState
enter_floor(state, depth, generation=None) -> bool
descend(state) -> bool
next_floor(state) -> bool                 # alias
ascend(state) -> bool                     # floor 1 only: leave/abandon
can_descend(state) -> bool
on_boss_killed(state, boss) -> None       # called from combat.kill
```

`start_new_run` seeds from `seed` / `daily_seed(date.today())` / a fresh
`secrets.randbits(64)`; builds `blank_state`, calls `generate_map`, sets
`map`/`width`/`height`/`depth`, `make_player`, prepares appearances, spawns all
`monster_spawns`/`item_spawns`/`trap_spawns`/`feature_spawns` through the
factory, sets `run_active`, logs the floor intro/seed, calls `fov.compute_fov`.

`enter_floor` removes all floor entities except the player and carried items
(keep their eids), then generates a new map and spawns. Keep inventory,
equipment, statuses, hunger, torch fuel, gold, XP. Reset player energy to 100,
`map.player_start`, FOV, and floor-specific `map.special`. Boss floors (5, 10,
15, 20, 25, 27) spawn `CONTENT.boss_for_floor`; `can_descend` is false while that
boss is alive. Killing the floor-27 boss calls `state.win()` and emits
`victory`. Floor transitions log `GameEvent("floor", …)` and `notice`.

Floor 1 `ascend()` may leave the dungeon (abandon, not a win). Deeper up stairs
are blocked with a message ("the way back has collapsed") unless you add a
coherent backtracking cache; keep the save small.

## Save, meta, narration

`game/systems/save.py`:

```python
SAVE_VERSION = 1
save_dir() -> Path            # $NEON_DEPTHS_SAVE_DIR or ./saves
save_path() -> Path           # save_dir()/run.save
save_game(state, path=None) -> Path
load_game(path=None) -> GameState | None
has_save() -> bool
delete_save() -> None
finalize_run(state, meta=None) -> dict   # record run, write morgue, delete save
```

Save is a pickle of `{"version": 1, "state": state}` (atomic write via temp +
replace), so adding dataclass fields is safe. `load_game` reindexes, recomputes
FOV, and returns None for missing/corrupt saves. Never save after the run has
been finalized. Single save file, overwritten on quit. `finalize_run` is called
once on death/victory, records meta/history/morgue, and deletes the save.

`game/core/meta.py`:

```python
@dataclass
class MetaState:
    version: int = 1
    achievements: dict[str, str] = field(default_factory=dict)  # id -> ISO time
    points: int = 0
    unlocked: set[str] = field(default_factory=set)  # class ids / cosmetics
    runs: int = 0
    wins: int = 0
    best_depth: int = 1
    total_kills: int = 0
    history: list[dict] = field(default_factory=list)
    leaderboard: list[dict] = field(default_factory=list)
    daily: dict[str, str] = field(default_factory=dict)
    discovered: dict[str, int] = field(default_factory=dict)
    settings: dict = field(default_factory=dict)

load_meta() -> MetaState
save_meta(meta) -> Path
record_run(state, meta=None) -> MetaState
check_achievements(state, meta) -> list[str]
morgue_text(state) -> str
write_morgue(state) -> Path
unlock_class(meta, class_id) -> bool
```

Meta JSON lives in `save_dir()/meta.json`; morgue files in
`save_dir()/morgue/`. Class unlock costs are in `classes.json`
(`unlock.initial` / `unlock.cost`); achievement points pay for unlocks. History
entries include seed, class, depth, turns, kills, gold, victory, cause, date,
run_id. Leaderboard is sorted by victory then depth then turns. `check_achievements`
understands every `kind` used in `achievements.json` (see that file), is
idempotent, and returns newly earned ids. `record_run` is idempotent per run_id.

`game/llm.py`: optional OpenAI-compatible narrator. Env:
`NEON_LLM_BASE_URL` (e.g. `https://api.trillionir.example/v1`),
`NEON_LLM_API_KEY`, `NEON_LLM_MODEL`, `NEON_LLM_TIMEOUT` (seconds, default 8).
Expose `Narrator` with `enabled`, `flavor(kind, context=None) -> str`,
`boss_intro(boss_id, state=None) -> str`, `epitaph(state) -> str`,
`shrine_line() -> str`. Use only stdlib (`urllib.request`, json) and always fall
back to `lore.json` immediately when unconfigured or on any error. Offline is
the default; no network in tests unless explicitly mocked.

## Content schemas (already on disk)

- `biomes.json`: `{biomes:[{id,name,names,generator,ambient,description,palette,
  monsters,hazards,params}], schedule:[27 biome ids], bosses:{"5":"boss_gaoler",…}}`
- `monsters.json`: `{monsters:[{id,name,glyph,color,hp,power,defense,speed,
  accuracy,evasion,xp,depth:[lo,hi],biomes,ai,attacks:[{name,dice,element,range,
  aoe,knockback,projectile,effects:[{status,chance,turns,potency}],crit}],
  traits:{...},resist:{element:mult},tags,lore}]}`. **Needs 60+** valid
  non-boss monsters; boss floors 5/10/15/20/25/27.
- `items.json`: bases + `appearances` + `affixes.prefixes/suffixes` + `sets`.
- `spells.json`: `{spells:[...]}` 25+ spells.
- `classes.json`: exactly 5 classes, 9 skills each, 3 branches, starting kit,
  starting spells, ability.
- `achievements.json`, `recipes.json`, `lore.json`: written; expand carefully.

## UI boundary (main thread only)

UI calls a player-facing action once, then `turn.advance_turn(state)` once. It
must tolerate unknown event kinds, never mutate simulation internals, and drain
`state.drain_events()` every frame. Screens needed: title/meta, game, inventory/
equipment, spellbook, character/skills, help, death/victory, morgue. Truecolor,
resize-responsive, mouse tile clicks, animated projectiles/bursts/shake/flash/
floating numbers, minimap toggle, colorblind palette. UI reads `GameState`.
`game/actions.py` is the thin facade between key handlers and systems.

## Acceptance checks for every worker

- Module imports cleanly with `.venv/bin/python -c "import …"`.
- New public functions have type hints and concise docstrings.
- At least focused pytest coverage for deterministic behavior and edge cases.
- No `random`, no UI imports in core/systems, no renamed shared APIs.
- No edit outside owned files; report contract problems instead.
