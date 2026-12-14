"""World generation package for NEON DEPTHS.

Exports the generate_map function and all spawn dataclasses.
Each biome generator implements a distinct procedural algorithm.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable

from game.core.geom import Point
from game.core.rng import Rng
from game.world.map import GameMap, Room


# --------------------------------------------------------------------------- spawn specs
@dataclass
class MonsterSpawn:
    """A monster to spawn on the generated floor."""
    def_id: str
    pos: Point
    boss: bool = False
    pack_id: int | None = None
    name_suffix: str = ""


@dataclass
class ItemSpawn:
    """An item to spawn on the generated floor."""
    pos: Point
    base_id: str | None = None       # if None, dungeon picks by category/depth
    category: str | None = None
    identified: bool | None = None


@dataclass
class TrapSpawn:
    """A trap to spawn on the generated floor."""
    kind: str                        # spike gas pit teleport alarm acid arrow
    pos: Point
    potency: int = 1
    hidden: bool = True


@dataclass
class FeatureSpawn:
    """A feature (shop, shrine, chest, etc.) to spawn on the generated floor."""
    kind: str                        # shop shrine alchemy chest lever portal vault puzzle fountain campfire
    pos: Point
    meta: dict = field(default_factory=dict)


@dataclass
class Generation:
    """Complete result of floor generation."""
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


# --------------------------------------------------------------------------- biome registry
_GENERATORS: dict[str, GenerateMap] = {}


def register_generator(biome_id: str) -> Callable[[GenerateMap], GenerateMap]:
    """Decorator to register a biome generator."""
    def decorator(fn: GenerateMap) -> GenerateMap:
        _GENERATORS[biome_id] = fn
        return fn
    return decorator


def get_generator(biome_id: str) -> GenerateMap | None:
    """Get a registered generator by biome id."""
    return _GENERATORS.get(biome_id)


# --------------------------------------------------------------------------- main entry point
def generate_map(
    rng: Rng,
    biome: dict,
    depth: int,
    width: int = 80,
    height: int = 34,
) -> Generation:
    """Generate a dungeon floor for the given biome and depth.

    Dispatches to the biome-specific generator registered via @register_generator.
    Falls back to the 'rooms' generator if the biome's generator is unknown.
    """
    generator_id = biome.get("generator", "rooms")
    generator = _GENERATORS.get(generator_id)
    if generator is None:
        # Fallback to rooms generator
        generator = _GENERATORS.get("rooms")
        if generator is None:
            raise ValueError(f"No generator registered for '{generator_id}' and no fallback")
    return generator(rng, biome, depth, width, height)


# Import all generators to register them
from . import rooms, caves, flooded, lava, ice, crypt, forest, void, arena

# Register known generators if present
for name, mod in {
    "rooms": rooms, "caves": caves, "flooded": flooded, "lava": lava, "ice": ice,
    "crypt": crypt, "forest": forest, "void": void, "arena": arena,
}.items():
    fn = getattr(mod, "generate", None) or getattr(mod, f"generate_{name}", None)
    if fn is not None:
        if name not in _GENERATORS:
            register_generator(name)(fn)


__all__ = [
    "MonsterSpawn",
    "ItemSpawn",
    "TrapSpawn",
    "FeatureSpawn",
    "Generation",
    "GenerateMap",
    "generate_map",
    "register_generator",
    "get_generator",
]