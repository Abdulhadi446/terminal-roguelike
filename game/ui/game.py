"""The playable game screen: map, HUD, commands, targeting and travel."""
from __future__ import annotations

import traceback
from typing import Any

from rich.text import Text
from textual import events
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.screen import Screen
from textual.widgets import Static

from game import actions
from game.core.data import CONTENT
from game.core.geom import Point
from game.entities.components import Item
from game.ui.effects import EffectManager
from game.ui.map_view import MapView
from game.ui.modals import HelpScreen, InventoryScreen, SkillsScreen, SpellScreen
from game.ui.panels import FooterBar, HeaderBar, LogPanel, PlayerPanel
from game.ui.text import item_label, spell_label
from game.ui.theme import Theme, shade
from game.world.tile import tdef


def _modal_header(text: str, theme: Theme) -> Text:
    out = Text(no_wrap=True)
    out.append(" " + text + " ", style=f"bold {theme.bg} on {theme.accent}")
    out.append("  TAB nearest · arrows move · ENTER confirm · ESC cancel", style=theme.dim)
    return out


class GameScreen(Screen):
    BINDINGS = [
        Binding("h", "move_left", "west", show=False),
        Binding("j", "move_down", "south", show=False),
        Binding("k", "move_up", "north", show=False),
        Binding("l", "move_right", "east", show=False),
        Binding("left", "move_left", "west", show=False),
        Binding("down", "move_down", "south", show=False),
        Binding("right", "move_right", "east", show=False),
        Binding("up", "move_up", "north", show=False),
        Binding("y", "move_nw", "northwest", show=False),
        Binding("u", "move_ne", "northeast", show=False),
        Binding("b", "move_sw", "southwest", show=False),
        Binding("n", "move_se", "southeast", show=False),
        Binding("full_stop", "wait", "wait", show=False),
        Binding("5", "wait", "wait", show=False),
        Binding("g", "pickup", "take", show=False),
        Binding("greater_than_sign", "descend", "descend", show=False),
        Binding(">", "descend", "descend", show=False),
        Binding("less_than_sign", "ascend", "ascend", show=False),
        Binding("<", "ascend", "ascend", show=False),
        Binding("i", "inventory", "pack", show=False),
        Binding("e", "equipment", "worn kit", show=False),
        Binding("c", "cast", "cast", show=False),
        Binding("a", "ability", "ability", show=False),
        Binding("x", "look", "look", show=False),
        Binding("v", "character", "character", show=False),
        Binding("m", "minimap", "minimap", show=False),
        Binding("s", "save", "save", show=False),
        Binding("q", "save_quit", "save & quit", show=False),
        Binding("question_mark", "help", "help", show=False),
        Binding("f1", "help", "help", show=False),
        Binding("tab", "nearest", "nearest", show=False),
        Binding("enter", "confirm", "confirm", show=False),
        Binding("escape", "cancel", "cancel", show=False),
        Binding("z", "examine", "examine", show=False),
    ]

    def __init__(self, state, theme: Theme | None = None) -> None:
        super().__init__()
        self.state = state
        self.theme = theme or Theme()
        self.effects = EffectManager()
        self.mode = "normal"
        self.payload: Any = None
        self.cursor = Point(state.player.x, state.player.y)
        self._look = False
        self._over_pending = False
        self._travel_path: list[Point] = []
        self._travel_timer = None
        self._ui_timer = None

    # ------------------------------------------------------------------ layout
    def compose(self) -> ComposeResult:
        yield HeaderBar(lambda: self.state, self.theme, id="header")
        yield Static("", id="modebar")
        with Horizontal(id="game-main"):
            yield MapView(lambda: self.state, self.effects, self.theme,
                          click_handler=self._on_map_click, id="map")
            with Vertical(id="sidebar"):
                yield PlayerPanel(lambda: self.state, self.theme, id="player-panel")
        with Vertical(id="log-frame"):
            yield LogPanel(lambda: self.state, self.theme, id="log")
        yield FooterBar(lambda: self.state, self.theme, id="footer")

    def on_mount(self) -> None:
        self._ui_timer = self.set_interval(1 / 12, self._ui_tick)
        self._travel_timer = self.set_interval(1 / 11, self._travel_step, pause=True)
        self._modebar().display = False
        try:
            from game.world.fov import compute_fov
            if not any(self.state.map.visible):
                compute_fov(self.state)
        except Exception:
            pass
        self._refresh_all()
        try:
            self.query_one("#map", MapView).focus()
        except Exception:
            pass

    def _modebar(self) -> Static:
        return self.query_one("#modebar", Static)

    # ------------------------------------------------------------------- tick
    def _ui_tick(self) -> None:
        if self.state is None:
            return
        try:
            events = self.state.drain_events()
        except Exception:
            events = []
        for event in events:
            self.effects.ingest(event)
        if self.state.dead or self.state.victory:
            self._schedule_over()
            return
        if getattr(self, "is_mounted", False):
            self._refresh_ui()

    def _refresh_ui(self) -> None:
        for selector in ("#header", "#player-panel", "#log", "#footer"):
            try:
                self.query_one(selector).refresh()
            except Exception:
                pass
        try:
            self.query_one("#map", MapView).refresh()
        except Exception:
            pass

    def _refresh_all(self) -> None:
        self._refresh_ui()
        self._update_modebar()

    def _schedule_over(self) -> None:
        if self._over_pending:
            return
        self._over_pending = True
        self._cancel_travel()
        self.effects.shake(None, 0.75)
        self.set_timer(0.75, self._finish_now)

    def _finish_now(self) -> None:
        if self.state.dead or self.state.victory:
            try:
                self.app.finish_run(self.state)
            except Exception:
                pass

    # ------------------------------------------------------------------ errors
    def _run(self, fn, *args, **kwargs) -> bool:
        try:
            changed = bool(fn(*args, **kwargs))
        except Exception as exc:
            self.notify(f"{type(exc).__name__}: {exc}", severity="error", timeout=6)
            self.log.error(traceback.format_exc())
            changed = False
        self._refresh_all()
        if self.state.dead or self.state.victory:
            self._schedule_over()
        return changed

    # --------------------------------------------------------------- movement
    def _cancel_travel(self) -> None:
        self._travel_path.clear()
        if self._travel_timer is not None:
            try:
                self._travel_timer.pause()
            except Exception:
                pass

    def _move_cursor(self, dx: int, dy: int) -> None:
        game_map = self.state.map
        self.cursor = Point(
            max(0, min(game_map.width - 1, self.cursor.x + dx)),
            max(0, min(game_map.height - 1, self.cursor.y + dy)),
        )
        try:
            self.query_one("#map", MapView).set_look(self.cursor)
        except Exception:
            pass
        self._update_modebar()

    def _movement(self, dx: int, dy: int) -> None:
        if self.mode in {"look", "target"}:
            self._move_cursor(dx, dy)
            return
        self._cancel_travel()
        self._run(actions.move, self.state, dx, dy)

    def action_move_left(self) -> None:
        self._movement(-1, 0)

    def action_move_right(self) -> None:
        self._movement(1, 0)

    def action_move_up(self) -> None:
        self._movement(0, -1)

    def action_move_down(self) -> None:
        self._movement(0, 1)

    def action_move_nw(self) -> None:
        self._movement(-1, -1)

    def action_move_ne(self) -> None:
        self._movement(1, -1)

    def action_move_sw(self) -> None:
        self._movement(-1, 1)

    def action_move_se(self) -> None:
        self._movement(1, 1)

    def action_wait(self) -> None:
        if self.mode != "normal":
            return
        self._cancel_travel()
        self._run(actions.wait, self.state)

    def action_pickup(self) -> None:
        if self.mode != "normal":
            return
        self._run(actions.pickup, self.state)

    def action_descend(self) -> None:
        if self.mode != "normal":
            return
        self._run(actions.descend, self.state)

    def action_ascend(self) -> None:
        if self.mode != "normal":
            return
        self._run(actions.ascend, self.state)

    # ---------------------------------------------------------------- targeting
    def _start_target(self, mode: str, payload: Any, start: Point | None = None) -> None:
        self.mode = mode
        self.payload = payload
        player = self.state.player
        self.cursor = start or Point(player.x, player.y)
        try:
            self.query_one("#map", MapView).set_look(self.cursor)
        except Exception:
            pass
        self._modebar().display = True
        self._update_modebar()

    def _stop_target(self) -> None:
        self.mode = "normal"
        self.payload = None
        self._look = False
        try:
            self.query_one("#map", MapView).set_look(None)
        except Exception:
            pass
        self._modebar().display = False
        self._refresh_ui()

    def _update_modebar(self) -> None:
        if self.mode == "normal":
            return
        t = self.theme
        out = Text(no_wrap=True)
        if self.mode == "look":
            out.append(" LOOK ", style=f"bold {t.bg} on {t.accent}")
            out.append(f"  ({self.cursor.x},{self.cursor.y})  ", style=t.faint)
            out.append(self._describe(self.cursor), style=t.text)
        elif self.mode == "target":
            payload = self.payload or {}
            prompt = payload.get("prompt") or "Choose a target"
            out.append(" TARGET ", style=f"bold {t.bg} on {t.accent2}")
            out.append(f"  {prompt}  ", style=t.text)
            out.append("  TAB nearest · ENTER confirm · ESC cancel", style=t.dim)
        try:
            self._modebar().update(out)
        except Exception:
            pass

    def _describe(self, pos: Point) -> Text:
        game_map = self.state.map
        tile = game_map.tile_at((pos.x, pos.y))
        info = tdef(tile)
        out = Text(no_wrap=True)
        out.append(info.name, style=self.theme.accent)
        out.append(" · " + (info.description or ""), style=self.theme.dim)
        entity = self.state.entity_at((pos.x, pos.y), blocking=True)
        if entity is not None and entity.kind == "monster":
            stats = entity.get("Stats")
            out.append("  |  ", style=self.theme.faint)
            out.append(entity.name, style=f"bold {entity.color or self.theme.red}")
            if stats is not None:
                out.append(f" {stats.hp}/{stats.max_hp} hp", style=self.theme.red)
            info2 = entity.get("MonsterInfo")
            if info2 is not None and info2.lore:
                lore = str(info2.lore)
                if len(lore) > 80:
                    lore = lore[:78] + "…"
                out.append("  " + lore, style=self.theme.dim)
        else:
            for ent in self.state.items_at((pos.x, pos.y)):
                out.append("  |  ", style=self.theme.faint)
                out.append(item_label(ent, self.state), style=self.theme.gold)
                break
        return out

    def action_cancel(self) -> None:
        if self.mode != "normal":
            self._stop_target()
            return
        self._cancel_travel()

    def action_confirm(self) -> None:
        if self.mode == "look":
            self._stop_target()
            return
        if self.mode != "target":
            return
        payload = self.payload or {}
        kind = payload.get("kind")
        target = Point(self.cursor.x, self.cursor.y)
        if kind == "spell":
            changed = self._run(actions.cast_spell, self.state, payload["spell"], target)
        elif kind == "ability":
            changed = self._run(actions.use_ability, self.state, target)
        elif kind == "item":
            item = self.state.entity(payload.get("eid"))
            if item is None:
                self._stop_target()
                return
            changed = self._run(actions.use_item, self.state, item, target)
        else:
            self._stop_target()
            return
        if changed:
            self._stop_target()
        else:
            self._update_modebar()

    def action_look(self) -> None:
        if self.mode == "look":
            self._stop_target()
            return
        if self.mode != "normal":
            return
        self.mode = "look"
        player = self.state.player
        self.cursor = Point(player.x, player.y)
        try:
            self.query_one("#map", MapView).set_look(self.cursor)
        except Exception:
            pass
        self._modebar().display = True
        self._update_modebar()

    def action_nearest(self) -> None:
        if self.mode != "target":
            return
        pos = actions.nearest_hostile(self.state, self.cursor)
        if pos is not None:
            self.cursor = pos
            try:
                self.query_one("#map", MapView).set_look(pos)
            except Exception:
                pass
            self._update_modebar()

    def action_examine(self) -> None:
        self.action_look()

    # ------------------------------------------------------------------- spells
    def action_cast(self) -> None:
        if self.mode != "normal":
            return
        self.app.push_screen(SpellScreen(self.state, self.theme), callback=self._chose_spell)

    def _chose_spell(self, spell_id: str | None) -> None:
        if not spell_id:
            return
        spell = CONTENT.spells.get(spell_id, {})
        target = str(spell.get("target", "enemy"))
        player = self.state.player
        if target in {"self", "self_random", "ally"}:
            self._run(actions.cast_spell, self.state, spell_id, Point(player.x, player.y))
            return
        pos = actions.nearest_hostile(self.state) or Point(player.x, player.y)
        self._start_target("target", {"kind": "spell", "spell": spell_id,
                                      "prompt": f"Cast {spell_label(spell_id)}"}, pos)

    def action_ability(self) -> None:
        if self.mode != "normal":
            return
        player = self.state.player
        p = player.get("Player")
        info = CONTENT.classes.get(p.class_id if p else "warrior", {})
        ability = info.get("ability") or {}
        if not ability:
            self.notify("You have no signature ability.", severity="warning")
            return
        kind = str(ability.get("kind", ""))
        needs_target = kind == "teleport" or (int(ability.get("range", 0) or 0) > 0 and kind == "damage")
        if needs_target:
            pos = actions.nearest_hostile(self.state) or Point(player.x, player.y)
            self._start_target("target", {"kind": "ability",
                                          "prompt": f"{ability.get('name', 'Ability')}"}, pos)
        else:
            self._run(actions.use_ability, self.state)
            # Self-centred damage may need a free target position on some builds.

    def _item_target(self, eid: int) -> None:
        item = self.state.entity(eid)
        if item is None:
            return
        comp = item.get("Item")
        prompt = item_label(item, self.state) if comp is not None else "Item"
        pos = actions.nearest_hostile(self.state) or Point(self.state.player.x, self.state.player.y)
        self._start_target("target", {"kind": "item", "eid": eid, "prompt": prompt}, pos)

    # ---------------------------------------------------------------- windows
    def action_inventory(self) -> None:
        if self.mode != "normal":
            return
        self._cancel_travel()
        self.app.push_screen(InventoryScreen(self.state, self.theme),
                             callback=self._inventory_result)

    def action_equipment(self) -> None:
        if self.mode != "normal":
            return
        self._cancel_travel()
        self.app.push_screen(InventoryScreen(self.state, self.theme, view="equipment"),
                             callback=self._inventory_result)

    def _inventory_result(self, result: dict | None) -> None:
        self._refresh_all()
        if not result:
            return
        if result.get("kind") == "target_item":
            self._item_target(int(result["eid"]))
        elif self.state.dead or self.state.victory:
            self._schedule_over()

    def action_character(self) -> None:
        if self.mode != "normal":
            return
        self._cancel_travel()
        self.app.push_screen(SkillsScreen(self.state, self.theme),
                             callback=lambda _: self._refresh_all())

    def action_help(self) -> None:
        self.app.push_screen(HelpScreen())

    def action_minimap(self) -> None:
        try:
            map_view = self.query_one("#map", MapView)
            map_view.show_minimap = not map_view.show_minimap
            map_view.refresh()
            self.state.log("Minimap " + ("on" if map_view.show_minimap else "off") + ".",
                           "#5ff0e0" if map_view.show_minimap else "#5f7186")
        except Exception:
            pass

    # ------------------------------------------------------------------- save
    def action_save(self) -> None:
        if self.mode == "target":
            return
        if actions.save_run(self.state):
            self._refresh_all()

    def action_save_quit(self) -> None:
        if self.mode == "target":
            self._stop_target()
            return
        actions.save_run(self.state)
        self.app.exit()

    # -------------------------------------------------------------- map clicks
    def _on_map_click(self, pos: Point, button: int = 1) -> None:
        if not self.state.map.in_bounds((pos.x, pos.y)):
            return
        if self.mode == "target":
            self.cursor = pos
            try:
                self.query_one("#map", MapView).set_look(pos)
            except Exception:
                pass
            self.action_confirm()
            return
        if self.mode == "look":
            self.cursor = pos
            self._move_cursor(0, 0)
            return
        if self.state.dead or self.state.victory:
            return
        self._cancel_travel()
        player = self.state.player
        if abs(pos.x - player.x) <= 1 and abs(pos.y - player.y) <= 1:
            self._run(actions.move, self.state, pos.x - player.x, pos.y - player.y)
            return
        path = actions.plan_path(self.state, pos)
        if not path:
            self.state.log("No remembered path leads there.", "#5f7186")
            self._refresh_all()
            return
        self._travel_path = path
        if self._travel_timer is not None:
            self._travel_timer.resume()

    def _travel_step(self) -> None:
        if self.state.dead or self.state.victory:
            self._cancel_travel()
            return
        if not self._travel_path:
            self._cancel_travel()
            return
        player = self.state.player
        if self._travel_path and self._travel_path[0] == Point(player.x, player.y):
            self._travel_path.pop(0)
        if not self._travel_path:
            self._cancel_travel()
            return
        nxt = self._travel_path.pop(0)
        dx = max(-1, min(1, nxt.x - player.x))
        dy = max(-1, min(1, nxt.y - player.y))
        changed = self._run(actions.move, self.state, dx, dy)
        if not changed:
            self._cancel_travel()
        if not self._travel_path or self.state.dead or self.state.victory:
            self._cancel_travel()

    # --------------------------------------------------------------- responsive
    def on_resize(self, event: events.Resize) -> None:
        width = event.size.width
        if width < 106:
            self.add_class("compact")
        else:
            self.remove_class("compact")
        if width < 78:
            self.add_class("tiny")
        else:
            self.remove_class("tiny")
