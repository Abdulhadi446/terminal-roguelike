"""The map viewport: truecolor tiles, fog memory, entities and effects.

The renderer is intentionally a plain Rich ``Text`` grid.  Textual diffs the
result, so 80x34 cells at 30 fps stays comfortable in a terminal.
"""
from __future__ import annotations

import time
from typing import Iterable

from rich.text import Text
from textual import events
from textual.widget import Widget

from game.core.geom import Point
from game.entities.components import Feature, Item, Trap
from game.ui.effects import EffectManager
from game.ui.theme import Theme, blend, item_rarity_color, shade
from game.world.tile import (
    TileType, floor_like, is_door, tdef,
)

_STAIR_TILES = {int(TileType.STAIRS_DOWN), int(TileType.STAIRS_UP)}
_DOOR_TILES = {
    int(TileType.DOOR_CLOSED), int(TileType.DOOR_OPEN),
    int(TileType.DOOR_LOCKED), int(TileType.SECRET_DOOR),
}
_WALL_TILES = {
    int(TileType.WALL), int(TileType.SNOW_WALL), int(TileType.MUSHROOM_WALL),
    int(TileType.ROCK), int(TileType.OBSIDIAN), int(TileType.PILLAR),
    int(TileType.STATUE), int(TileType.TREE), int(TileType.GRAVE),
    int(TileType.SECRET_DOOR),
}
_WATER_TILES = {
    int(TileType.WATER), int(TileType.DEEP_WATER), int(TileType.FROZEN_WATER),
}
_FIRE_TILES = {int(TileType.LAVA), int(TileType.BRAZIER), int(TileType.CAMPFIRE)}
_GRASS_TILES = {
    int(TileType.GRASS), int(TileType.TALL_GRASS), int(TileType.SHRUB),
    int(TileType.MOSS), int(TileType.FUNGUS),
}


def _visible_glyph(glyph: str) -> str:
    """Keep the grid monospaced even if content uses a wide emoji."""
    if not glyph:
        return "?"
    # Rich's cell count is authoritative; wide glyphs would shift every row.
    from rich.cells import cell_len
    if cell_len(glyph[0]) <= 1:
        return glyph[0]
    narrow = "◆"
    return narrow


class MapView(Widget):
    """Draws the current floor.  Camera follows the player when clipped."""

    can_focus = True
    DEFAULT_CSS = """
    MapView {
        width: 100%;
        height: 100%;
        overflow: hidden;
        background: #03050a;
    }
    """

    def __init__(self, state_getter, effects: EffectManager, theme: Theme,
                 click_handler=None, **kwargs) -> None:
        super().__init__(**kwargs)
        self.state_getter = state_getter
        self.effects = effects
        self.theme = theme
        self.click_handler = click_handler
        self.look_pos: Point | None = None
        self.show_minimap = False
        self._reveal: dict[tuple[int, int], float] = {}
        self._floor_key: tuple[int, int, str] = (0, 0, "")
        self._cam_x = 0
        self._cam_y = 0
        self._last_player: Point | None = None
        self._ox = 0
        self._oy = 0
        self.set_interval(1 / 30, self._tick)

    @property
    def state(self):
        return self.state_getter()

    def set_theme(self, theme: Theme) -> None:
        self.theme = theme
        self.refresh()

    def _tick(self) -> None:
        if self.state is None:
            return
        self.effects.update()
        self.refresh()

    # -------------------------------------------------------------- colours
    def _palette(self) -> dict:
        state = self.state
        if state is None:
            return {}
        theme = state.map.theme or {}
        return theme.get("palette", theme) if isinstance(theme, dict) else {}

    def _tile_color(self, tile: int) -> str:
        t = int(tile)
        theme = self.theme
        palette = self._palette()
        if t in _WALL_TILES:
            return palette.get("wall", theme.wall)
        if t in _DOOR_TILES:
            return palette.get("accent", theme.gold)
        if t in _STAIR_TILES:
            return palette.get("glow", theme.accent)
        if t in _WATER_TILES:
            return theme.ice if t == int(TileType.FROZEN_WATER) else palette.get("glow", theme.water)
        if t in _FIRE_TILES:
            return theme.fire
        if t in _GRASS_TILES:
            return palette.get("accent", tdef(t).color)
        if t == int(TileType.LAVA):
            return theme.fire
        if t == int(TileType.CHASM):
            return theme.void
        if t in {int(TileType.VOID)}:
            return theme.void
        if floor_like(t):
            return palette.get("floor", theme.floor)
        return tdef(t).color

    def _entity_color(self, entity) -> str:
        color = entity.color or "#ffffff"
        if entity.kind == "item":
            comp = entity.get("Item")
            if comp is not None:
                color = item_rarity_color(comp, self.theme) if comp.identified else self.theme.dim
        statuses = entity.get("StatusSet")
        if statuses is not None:
            kinds = {s.kind for s in statuses.effects}
            if "burning" in kinds:
                color = self.theme.fire
            elif "frozen" in kinds or "chilled" in kinds:
                color = self.theme.ice
            elif "poisoned" in kinds or "poison" in kinds:
                color = self.theme.poison
            elif "invisible" in kinds:
                color = shade(color, 0.42)
        return color

    # --------------------------------------------------------------- camera
    def _layout_camera(self, width: int, height: int) -> None:
        state = self.state
        if state is None:
            return
        map_w, map_h = state.map.width, state.map.height
        player = state.player_or_none
        px, py = (player.x, player.y) if player is not None else (map_w // 2, map_h // 2)
        if map_w <= width:
            self._cam_x = 0
            ox = (width - map_w) // 2
        else:
            target = max(0, min(map_w - width, px - width // 2))
            # Gently follow when the player wanders; snap on floor change.
            if self._last_player is None or abs(target - self._cam_x) > 8:
                self._cam_x = target
            else:
                self._cam_x += max(-2, min(2, target - self._cam_x))
            ox = 0
        if map_h <= height:
            self._cam_y = 0
            oy = (height - map_h) // 2
        else:
            target_y = max(0, min(map_h - height, py - height // 2))
            if self._last_player is None or abs(target_y - self._cam_y) > 6:
                self._cam_y = target_y
            else:
                self._cam_y += max(-2, min(2, target_y - self._cam_y))
            oy = 0
        if player is not None:
            self._last_player = Point(player.x, player.y)
        self._ox = ox
        self._oy = oy

    # --------------------------------------------------------------- render
    def render(self) -> Text:
        state = self.state
        if state is None:
            return Text("The dark is patient.", style=self.theme.dim)
        width = max(1, self.size.width)
        height = max(1, self.size.height)
        floor_key = (state.depth, state.map.width + state.map.height, state.run_id)
        if floor_key != self._floor_key:
            self._floor_key = floor_key
            self._reveal.clear()
            self._last_player = None
        self._layout_camera(width, height)
        flash_color, flash = self.effects.screen_flash()
        shake_x, shake_y = self.effects.shake_offset()
        ox = self._ox + shake_x
        oy = self._oy + shake_y
        cam_x, cam_y = self._cam_x, self._cam_y
        game_map = state.map
        visible_cells = max(1, width * height)
        now = time.monotonic()
        rows: list[list[tuple[str, str]]] = [
            [(" ", self.theme.bg) for _ in range(width)] for _ in range(height)
        ]

        def put(x: int, y: int, glyph: str, color: str) -> None:
            if 0 <= x < width and 0 <= y < height:
                rows[y][x] = (_visible_glyph(glyph), color)

        # tiles and entities -------------------------------------------------
        for sy in range(height):
            my = cam_y + sy - oy
            if my < 0 or my >= game_map.height:
                continue
            for sx in range(width):
                mx = cam_x + sx - ox
                if mx < 0 or mx >= game_map.width:
                    continue
                pos = (mx, my)
                tile = game_map.tile_at(pos)
                visible = game_map.is_visible(pos)
                seen = game_map.is_seen(pos)
                if not visible and not seen:
                    continue
                if seen and not visible:
                    key = (mx, my)
                    seen_at = self._reveal.get(key)
                    if seen_at is None:
                        self._reveal[key] = now
                        seen_at = now
                    fade = min(1.0, (now - seen_at) / 0.38)
                    light = max(18, game_map.memory_light[my * game_map.width + mx])
                    tile_int = game_map.memory[my * game_map.width + mx]
                    color = self._tile_color(tile_int)
                    color = shade(color, 0.24 + 0.18 * (light / 255.0) * fade)
                    glyph = tdef(tile_int).glyph
                    if flash:
                        color = blend(color, flash_color, flash * 0.55)
                    put(sx, sy, glyph, color)
                    continue

                light = max(0, game_map.light_at(pos))
                # A visible floor should read even in a dark room.
                light_factor = 0.46 + 0.68 * min(1.0, light / 255.0)
                tile_color = self._tile_color(tile)
                glyph = tdef(tile).glyph
                color = shade(tile_color, light_factor)

                # Hazards sit above terrain but below creatures.
                hazard = game_map.hazard_at(pos)
                if hazard is not None:
                    hcolor = {
                        "fire": self.theme.fire, "burning": self.theme.fire,
                        "poison": self.theme.poison, "gas": self.theme.poison,
                        "acid": self.theme.poison, "electric": self.theme.ice,
                        "steam": self.theme.dim, "blood": self.theme.red,
                        "smoke": self.theme.dim,
                    }.get(hazard.kind, self.theme.accent)
                    hglyph = {
                        "fire": "≈", "burning": "▲", "poison": "☠",
                        "gas": "☁", "acid": "≈", "electric": "⚡",
                        "steam": "░", "smoke": "▒",
                    }.get(hazard.kind, "~")
                    glyph = hglyph
                    color = shade(hcolor, 0.9 + 0.1 * hazard.bright)

                # Creature/item/feature stack at this point.
                entity = self._top_entity(state, pos)
                if entity is not None:
                    glyph = entity.glyph or "?"
                    color = self._entity_color(entity)
                    if entity.eid == state.player_id:
                        color = blend(color, "#ffffff", 0.25)
                if flash:
                    color = blend(color, flash_color, flash)
                if self.look_pos is not None and (mx, my) == (self.look_pos.x, self.look_pos.y):
                    color = blend(color, self.theme.look, 0.65)
                    glyph = glyph if glyph.strip() else "·"
                put(sx, sy, glyph, color)

        # effects ------------------------------------------------------------
        overlays = self.effects.cell_overlays()
        for (ex, ey), (glyph, color) in overlays.items():
            sx = ex - cam_x + ox
            sy = ey - cam_y + oy
            if 0 <= sx < width and 0 <= sy < height:
                rows[sy][sx] = (glyph, color)

        # floating numbers can overwrite several cells
        for fx, fy, text, color in self.effects.floats():
            sx = fx - cam_x + ox
            sy = fy - cam_y + oy
            for i, char in enumerate(text):
                if 0 <= sx + i < width and 0 <= sy < height:
                    rows[sy][sx + i] = (char, color)

        # minimap overlay (optional) ----------------------------------------
        if self.show_minimap:
            self._draw_minimap(rows, width, height, game_map)

        out = Text(no_wrap=True)
        for y, row in enumerate(rows):
            for glyph, color in row:
                out.append(glyph, style=color)
            if y != height - 1:
                out.append("\n")
        return out

    def _top_entity(self, state, pos):
        player = state.player_or_none
        if player is not None and (player.x, player.y) == pos:
            return player
        best = None
        for entity in state.entities_at_point(pos):
            if not entity.alive and entity.kind == "monster":
                continue
            if entity.eid == state.player_id:
                return entity
            if entity.kind == "monster":
                return entity
            trap = entity.get("Trap")
            if trap is not None and trap.hidden:
                continue
            layer = entity.layer
            if best is None or layer >= best.layer:
                best = entity
        return best

    def _draw_minimap(self, rows, width: int, height: int, game_map) -> None:
        mw, mh = min(28, max(12, width // 3)), min(12, max(6, height // 3))
        x0, y0 = width - mw - 1, 1
        border = self.theme.border_alt
        for x in range(x0, width - 1):
            if 0 <= x < width:
                rows[0][x] = ("─", border)
                rows[y0 + mh][x] = ("─", border)
        for y in range(1, y0 + mh):
            rows[y][x0 - 1] = ("│", border)
            rows[y][min(width - 1, x0 + mw)] = ("│", border)
        rows[y0 - 1][x0 - 1] = ("╭", border)
        rows[y0 - 1][x0 + mw] = ("╮", border)
        rows[y0 + mh][x0 - 1] = ("╰", border)
        rows[y0 + mh][x0 + mw] = ("╯", border)
        scale_x = game_map.width / max(1, mw)
        scale_y = game_map.height / max(1, mh)
        for sy in range(mh):
            for sx in range(mw):
                mx = int(sx * scale_x)
                my = int(sy * scale_y)
                pos = (mx, my)
                if not game_map.is_seen(pos):
                    continue
                if game_map.is_visible(pos):
                    color = self.theme.accent
                else:
                    color = self.theme.faint
                glyph = "·"
                if game_map.tile_at(pos) == int(TileType.STAIRS_DOWN):
                    glyph, color = ">", self.theme.gold
                elif game_map.tile_at(pos) == int(TileType.STAIRS_UP):
                    glyph = "<"
                rows[y0 + sy][x0 + sx] = (glyph, color)
        player = self.state.player_or_none
        if player is not None:
            px = x0 + min(mw - 1, int(player.x / scale_x))
            py = y0 + min(mh - 1, int(player.y / scale_y))
            rows[py][px] = ("@", self.theme.accent2)

    # ---------------------------------------------------------------- mouse
    def on_click(self, event: events.Click) -> None:
        if self.click_handler is None:
            return
        try:
            sx, sy = event.offset
        except (TypeError, ValueError):
            return
        mx = self._cam_x + int(sx) - self._ox
        my = self._cam_y + int(sy) - self._oy
        self.click_handler(Point(mx, my), event.button)
        event.stop()

    def set_look(self, pos: Point | None) -> None:
        self.look_pos = pos
        self.refresh()
