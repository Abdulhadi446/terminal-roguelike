"""Terrain types and their physical properties.

The map stores ``TileType`` integers (compact + trivially serializable).  All
behaviour is table-driven from ``TILE_DEFS`` so renderers, FOV, physics and AI
agree on what a tile means.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum


class TileType(IntEnum):
    VOID = 0
    WALL = 1
    FLOOR = 2
    DOOR_CLOSED = 3
    DOOR_OPEN = 4
    DOOR_LOCKED = 5
    SECRET_DOOR = 6
    STAIRS_DOWN = 7
    STAIRS_UP = 8

    WATER = 9
    DEEP_WATER = 10
    LAVA = 11
    CHASM = 12

    GRASS = 13
    TALL_GRASS = 14
    TREE = 15
    SHRUB = 16

    ICE = 17
    SNOW = 18
    FROZEN_WATER = 19

    CRYPT_FLOOR = 20
    BONE = 21
    GRAVE = 22
    WEB = 23

    FUNGUS = 24
    MOSS = 25
    RUBBLE = 26

    ROCK = 27
    OBSIDIAN = 28
    CRYSTAL = 29
    PILLAR = 30
    STATUE = 31

    BRAZIER = 32
    BRAZIER_OUT = 33
    CAMPFIRE = 34
    ALTAR = 35
    ALCHEMY = 36
    SHOP_RUG = 37
    VAULT_FLOOR = 38
    RUNE = 39
    FOUNTAIN = 40
    MIRROR = 41
    THRONE = 42

    SAND = 43
    ASH = 44
    BLOOD = 45
    GAS_VENT = 46
    SPIKE_FLOOR = 47
    PRESSURE_PLATE = 48
    SNOW_WALL = 49
    MUSHROOM_WALL = 50


@dataclass(frozen=True)
class TileDef:
    name: str
    glyph: str
    color: str
    walkable: bool = True
    transparent: bool = True
    flammable: bool = False
    liquid: str = ""           # water | lava | ""
    damage: int = 0            # per turn while standing here
    damage_element: str = ""
    status_on_enter: str = ""
    door: str = ""             # closed | open | locked | secret
    light: int = 0             # static light radius
    opaque: bool = False
    sight_cost: int = 1
    description: str = ""


def _d(name: str, glyph: str, color: str, **kw) -> TileDef:
    return TileDef(name, glyph, color, **kw)


TILE_DEFS: dict[int, TileDef] = {
    TileType.VOID: _d("void", " ", "#04060a", walkable=False, transparent=False, opaque=True),
    TileType.WALL: _d("wall", "#", "#4a5568", walkable=False, transparent=False, opaque=True,
                      description="A rough stone wall."),
    TileType.FLOOR: _d("floor", "·", "#8a94a6", description="Worn stone floor."),
    TileType.DOOR_CLOSED: _d("closed door", "+", "#c9a227", walkable=True, transparent=False,
                             opaque=True, door="closed", flammable=True,
                             description="A closed wooden door."),
    TileType.DOOR_OPEN: _d("open door", "'", "#c9a227", door="open",
                           description="An open doorway."),
    TileType.DOOR_LOCKED: _d("locked door", "‡", "#e0b45c", walkable=True, transparent=False,
                             opaque=True, door="locked", description="A locked iron door."),
    TileType.SECRET_DOOR: _d("secret door", "▓", "#4a5568", walkable=False, transparent=False,
                             opaque=True, door="secret", description="A wall, oddly drafty."),
    TileType.STAIRS_DOWN: _d("stairs down", ">", "#e8e3d5", description="Stairs descending into darkness."),
    TileType.STAIRS_UP: _d("stairs up", "<", "#e8e3d5", description="Stairs climbing back."),

    TileType.WATER: _d("shallow water", "≈", "#3f7fbf", liquid="water", status_on_enter="wet",
                       description="Cold, ankle-deep water."),
    TileType.DEEP_WATER: _d("deep water", "≋", "#2a5f9f", liquid="water",
                            status_on_enter="wet", description="Black, deep water."),
    TileType.LAVA: _d("lava", "≈", "#ff6b35", liquid="lava", damage=12,
                      damage_element="fire", status_on_enter="burning",
                      walkable=False, description="Molten rock. Do not touch."),
    TileType.CHASM: _d("chasm", "▓", "#05070b", walkable=False, transparent=True,
                       description="A bottomless drop."),

    TileType.GRASS: _d("grass", "\"", "#5f8f4f", flammable=True, description="Dry grass."),
    TileType.TALL_GRASS: _d("tall grass", "♣", "#3f7f3f", flammable=True,
                            description="Tall, dry grass."),
    TileType.TREE: _d("tree", "♠", "#2f6f3f", walkable=False, transparent=False, opaque=True,
                      flammable=True, description="A gnarled tree."),
    TileType.SHRUB: _d("shrub", "♣", "#4f8f4f", flammable=True, description="A dense shrub."),

    TileType.ICE: _d("ice", "░", "#8fd8e8", description="Slick ice."),
    TileType.SNOW: _d("snow", "·", "#dfefff", description="Packed snow."),
    TileType.FROZEN_WATER: _d("frozen water", "≈", "#7fc8e0", description="A frozen pond."),

    TileType.CRYPT_FLOOR: _d("crypt floor", "·", "#9a92a8", description="Flagstones worn by centuries."),
    TileType.BONE: _d("bones", "%", "#d8d3c0", description="A drift of old bones."),
    TileType.GRAVE: _d("grave", "†", "#8a94a6", walkable=False, description="A leaning gravestone."),
    TileType.WEB: _d("cobweb", "╳", "#c8c8c8", flammable=True,
                     description="Sticky old cobwebs."),

    TileType.FUNGUS: _d("fungus", "\"", "#a06fd0", flammable=True, description="Glowing fungus."),
    TileType.MOSS: _d("moss", "·", "#5f8f6f", flammable=True, description="Soft moss."),
    TileType.RUBBLE: _d("rubble", "▓", "#6a6470", walkable=True, description="Broken stone."),

    TileType.ROCK: _d("rock", "●", "#5a5560", walkable=False, transparent=False, opaque=True),
    TileType.OBSIDIAN: _d("obsidian", "◆", "#2a2040", walkable=False, transparent=False, opaque=True),
    TileType.CRYSTAL: _d("crystal", "◈", "#7fd8ff", walkable=False, transparent=True, light=4),
    TileType.PILLAR: _d("pillar", "║", "#6a6470", walkable=False, transparent=False, opaque=True),
    TileType.STATUE: _d("statue", "♟", "#8a8490", walkable=False, transparent=False, opaque=True),

    TileType.BRAZIER: _d("brazier", "Ω", "#ffb347", walkable=False, light=6, description="A burning brazier."),
    TileType.BRAZIER_OUT: _d("cold brazier", "ω", "#5a5560", walkable=False, description="A cold brazier."),
    TileType.CAMPFIRE: _d("campfire", "▲", "#ff8c42", walkable=False, light=5, flammable=False,
                          description="A banked campfire."),
    TileType.ALTAR: _d("altar", "Λ", "#c9a227", walkable=False, description="An old altar."),
    TileType.ALCHEMY: _d("alchemy bench", "∆", "#7fd8a8", walkable=False,
                         description="A dusty alchemy bench."),
    TileType.SHOP_RUG: _d("shop rug", "▤", "#b06f8f", description="A garish shop rug."),
    TileType.VAULT_FLOOR: _d("vault floor", "□", "#e0b45c", description="Gleaming vault stone."),
    TileType.RUNE: _d("rune", "◉", "#c07fff", description="A humming rune."),
    TileType.FOUNTAIN: _d("fountain", "◉", "#5fbfff", walkable=False, description="A dry fountain."),
    TileType.MIRROR: _d("mirror", "▭", "#bfe8ff", walkable=False, transparent=False, opaque=True,
                        description="A tarnished mirror."),
    TileType.THRONE: _d("throne", "♛", "#e0b45c", walkable=False, description="A throne of black bone."),

    TileType.SAND: _d("sand", "·", "#c8b483", description="Fine pale sand."),
    TileType.ASH: _d("ash", "·", "#6a6470", description="A layer of ash."),
    TileType.BLOOD: _d("blood", "·", "#8f2f3f", description="Old, dark blood."),
    TileType.GAS_VENT: _d("gas vent", "○", "#8fb86f", description="A vent exhaling foul gas."),
    TileType.SPIKE_FLOOR: _d("spikes", "∧", "#8a94a6", damage=5, damage_element="physical",
                             description="Iron spikes."),
    TileType.PRESSURE_PLATE: _d("pressure plate", "▫", "#b0a080", description="A suspicious plate."),
    TileType.SNOW_WALL: _d("snow wall", "▚", "#bfe0f0", walkable=False, transparent=False, opaque=True),
    TileType.MUSHROOM_WALL: _d("fungal wall", "▚", "#7f5f9f", walkable=False, transparent=False,
                               opaque=True, flammable=True),
}

# Backwards-compatible lookup for unknown ints.
DEFAULT_DEF = TILE_DEFS[TileType.FLOOR]


def tdef(tile: int) -> TileDef:
    return TILE_DEFS.get(int(tile), TILE_DEFS[TileType.WALL])


def is_walkable(tile: int) -> bool:
    return tdef(tile).walkable


def is_transparent(tile: int) -> bool:
    return tdef(tile).transparent


def is_flammable(tile: int) -> bool:
    return tdef(tile).flammable


def is_liquid(tile: int) -> bool:
    return bool(tdef(tile).liquid)


def is_door(tile: int) -> bool:
    return bool(tdef(tile).door)


def door_state(tile: int) -> str:
    return tdef(tile).door


def floor_like(tile: int) -> bool:
    d = tdef(tile)
    return d.walkable and not d.door and tile not in (
        TileType.STAIRS_DOWN, TileType.STAIRS_UP
    )
