# NEON DEPTHS

![Gameplay](docs/gameplay-real.gif)

A deterministic, data-driven terminal roguelike built with **Python 3.14 + Textual (Rich truecolor)**. Explore 27 floors across 8 biomes, fight 60+ monsters, collect loot, and reach the Hollow King.

> Run in an interactive terminal. The game uses a full TUI (Textual).

## Quick start

```bash
git clone <your-fork-or-repo> terminal-roguelike
cd terminal-roguelike
python3 -m venv .venv
.venv/bin/pip install -e .
./run.sh
```

Or:

```bash
.venv/bin/python -m game
```

Common flags:

```bash
.venv/bin/python -m game --seed 12345
.venv/bin/python -m game --daily
.venv/bin/python -m game --class mage
```

## How to play

1. Launch the game (see Quick start).
2. Pick a class when prompted/started (or use `--class ...`).
3. Move with arrow keys or `h/j/k/l`, wait with `.`, pick up with `g`.
4. Descend via stairs `>` when standing on them (use actions in UI). Find the way down through 27 floors, manage HP/MP/hunger/torches, and survive bosses.

## Controls (default)

- Movement: arrow keys or `h/j/k/l`
- Wait: `.`
- Pick up: `g`
- Inventory: `i`
- Spells/abilities: `a` / spell keys as shown in UI
- Look/examine: `x`
- Help: `?`
- Quit: `q`

## Architecture (high level)

- **Core**: `game/core/` (state, RNG streams, events, content loading)
- **World**: `game/world/` (map tiles, FOV, worldgen generators, physics)
- **Entities**: `game/entities/` (components, factory)
- **Systems**: `game/systems/` (combat, magic, AI, movement, turn, dungeon, save, progression, …)
- **UI**: `game/ui/` (Textual app, screens, panels)
- **Data**: `game/data/*.json` (monsters, items, spells, biomes, classes, …)

Worldgen is registered in `game/world/worldgen/__init__.py`; biome generators live under `game/world/worldgen/`.

## Tests

```bash
.venv/bin/python -m pytest -q
```

Some legacy tests may need updates after content/system changes; core content tests live in `game/tests/test_content.py`.

## Notes

- Saves are written under `./saves/` by default (override with `NEON_DEPTHS_SAVE_DIR`).
- Optional LLM narrator: set `NEON_LLM_BASE_URL`, `NEON_LLM_API_KEY`, `NEON_LLM_MODEL` (offline fallback strings are used otherwise).

## License

TBD
