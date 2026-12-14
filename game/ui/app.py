"""Textual application shell and truecolor stylesheet for NEON DEPTHS."""
from __future__ import annotations

from typing import Any

from textual.app import App
from textual.binding import Binding
from textual.screen import Screen

from game import actions
from game.ui.game import GameScreen
from game.ui.theme import COLORBLIND, NEON, Theme
from game.ui.title import TitleScreen
from game.ui.death import EndScreen


CSS = """
Screen {
    background: #05070d;
    color: #c9d7e6;
}

/* ------------------------------------------------------------------ title */
#title-root {
    layout: vertical;
    padding: 1 3;
    background: #05070d;
}
LogoWidget {
    height: auto;
    width: 100%;
    text-align: center;
}
#title-rule {
    height: 1;
    width: 100%;
    text-align: center;
    color: #1e6f7a;
    margin: 0 0 1 0;
}
#title-main {
    height: 1fr;
    layout: horizontal;
}
#title-menu-pane {
    width: 46;
    height: 1fr;
    padding: 0 1 0 0;
}
#class-detail-pane {
    width: 1fr;
    height: 1fr;
    border: round #1e6f7a;
    background: #070c16;
    padding: 1 2;
    margin-left: 1;
    color: #c9d7e6;
    scrollbar-size-vertical: 0;
}
.pane-label {
    height: 1;
    color: #5ff0e0;
    text-style: bold;
    margin: 1 0 0 0;
    padding: 0 1;
}
#class-list {
    height: 8;
    background: #070c16;
    border: solid #1b2b3d;
}
#action-list {
    height: 9;
    background: #070c16;
    border: solid #1b2b3d;
}
OptionList {
    background: #070c16;
    color: #c9d7e6;
    scrollbar-size-vertical: 1;
}
OptionList > .option-list--option-highlighted {
    background: #123040;
    color: #5ff0e0;
    text-style: bold;
}
OptionList > .option-list--option-hover {
    background: #0e1f2c;
}
#meta-strip {
    height: auto;
    margin-top: 1;
    color: #5f7186;
}
#title-footer {
    height: 1;
    width: 100%;
    color: #5f7186;
    background: #070c16;
    padding: 0 1;
}

/* ------------------------------------------------------------------- game */
GameScreen {
    layout: vertical;
}
#header {
    height: 1;
}
#modebar {
    height: 1;
    background: #12091c;
    color: #c9d7e6;
    display: none;
    padding: 0 1;
}
#game-main {
    height: 1fr;
    layout: horizontal;
}
#map {
    width: 1fr;
    height: 1fr;
    border: round #1e6f7a;
    background: #03050a;
}
#sidebar {
    width: 36;
    height: 1fr;
    border: round #7a2f86;
    background: #070c16;
    margin-left: 1;
    padding: 0;
}
#log-frame {
    height: 7;
    border: round #1e3a4a;
    background: #060b14;
    margin: 0 1;
}
#log {
    height: 1fr;
}
#footer {
    height: 1;
}
GameScreen.compact #sidebar {
    display: none;
}
GameScreen.compact #map {
    margin: 0 1;
}
GameScreen.compact #log-frame {
    height: 5;
}
GameScreen.tiny #footer {
    display: none;
}
GameScreen.tiny #log-frame {
    height: 3;
}
GameScreen.tiny #map {
    border: none;
}

/* ---------------------------------------------------------------- modals */
SpellScreen, InventoryScreen, SkillsScreen, MetaScreen, HelpScreen, SeedScreen {
    align: center middle;
    background: rgba(2, 4, 9, 0.86);
}
.neon-modal {
    width: 92;
    height: 82%;
    max-width: 96%;
    max-height: 92%;
    border: round #7a2f86;
    background: #070c16;
    padding: 1 2;
    layout: vertical;
}
#inventory-modal {
    width: 108;
    height: 80%;
}
#skills-modal {
    width: 96;
    height: 84%;
}
#spell-modal {
    width: 84;
    height: 74%;
}
#meta-modal {
    width: 104;
    height: 88%;
}
#help-modal {
    width: 94;
    height: 88%;
}
#modal-title {
    height: auto;
    width: 100%;
    margin-bottom: 1;
}
#inv-body, #skills-body {
    height: 1fr;
    layout: horizontal;
}
.inv-list-wrap, .skills-list-wrap {
    width: 58%;
    height: 1fr;
    border-right: solid #1b2b3d;
    padding-right: 1;
}
.inv-detail-wrap, .skills-detail-wrap {
    width: 42%;
    height: 1fr;
    padding: 0 0 0 1;
}
#item-list, #skill-list {
    height: 1fr;
    background: #070c16;
    border: none;
}
#item-detail, #skill-detail {
    height: auto;
    padding: 0 1;
    color: #c9d7e6;
}
#spell-list {
    height: 1fr;
    background: #070c16;
    border: none;
}
#spell-detail {
    height: 9;
    border-top: solid #1b2b3d;
    margin-top: 1;
    padding: 1 1;
    color: #c9d7e6;
}
.hint {
    height: 1;
    width: 100%;
    color: #5f7186;
    text-align: center;
    margin-top: 1;
}
.muted {
    color: #5f7186;
    height: auto;
    margin: 1 0;
}
.small-modal {
    width: 60;
    height: auto;
    max-height: 40%;
}
Input {
    background: #0b1422;
    color: #c9d7e6;
    border: tall #1e6f7a;
    margin: 1 0;
}
.button-row {
    height: 3;
    align: center middle;
}
Button {
    margin: 0 1;
    background: #123040;
    color: #c9d7e6;
    border: none;
}
Button.-primary {
    background: #1e6f7a;
    color: #ffffff;
}
#help-md {
    height: auto;
    padding: 0 1;
    color: #c9d7e6;
}
#help-md > * {
    color: #c9d7e6;
}

/* ------------------------------------------------------------------- end */
#end-root {
    layout: vertical;
    padding: 1 3;
    background: #05070d;
}
#end-banner {
    height: auto;
    width: 100%;
    text-align: center;
}
#end-main {
    height: 1fr;
    layout: horizontal;
}
#end-tombstone {
    width: 42;
    height: auto;
    padding: 2 1;
    text-align: center;
}
#end-record {
    width: 1fr;
    height: 1fr;
    border: round #1e6f7a;
    background: #070c16;
    padding: 1 2;
    margin-left: 1;
}
#end-stats {
    height: auto;
}
#end-marks {
    height: auto;
    margin-top: 1;
}
#end-footer {
    height: 1;
    width: 100%;
    text-align: center;
}
"""


class NeonDepthsApp(App):
    """The application owns the screen lifecycle, not the simulation."""

    CSS = CSS
    TITLE = "NEON DEPTHS"
    SUB_TITLE = "a deterministic descent"
    ENABLE_COMMAND_PALETTE = False

    def __init__(self, seed: int | None = None, class_id: str | None = None,
                 daily: bool = False, colorblind: bool = False,
                 auto_start: bool = False) -> None:
        super().__init__()
        self.ui_theme: Theme = COLORBLIND if colorblind else NEON
        self.initial_seed = seed
        self.initial_class = class_id or "warrior"
        self.daily = daily
        self._started = False
        self._finalized_runs: set[str] = set()
        self.auto_start = auto_start or seed is not None or daily

    # ------------------------------------------------------------------ boot
    def on_mount(self) -> None:
        try:
            from game.core.meta import load_meta
            meta = load_meta()
            if meta.settings.get("colorblind") and self.ui_theme.name != "colorblind":
                self.ui_theme = COLORBLIND
        except Exception:
            pass
        if self.auto_start:
            self.call_after_refresh(self._auto_start)
        else:
            self._swap(TitleScreen(self.ui_theme))

    def _auto_start(self) -> None:
        if self._started:
            return
        self._started = True
        self.start_run(self.initial_class, seed=self.initial_seed, daily=self.daily)

    # --------------------------------------------------------------- screens
    def _swap(self, screen: Screen) -> None:
        try:
            if len(self.screen_stack) > 1:
                self.switch_screen(screen)
            else:
                self.push_screen(screen)
        except Exception:
            self.push_screen(screen)

    def show_title(self) -> None:
        self._swap(TitleScreen(self.ui_theme))

    def start_run(self, class_id: str = "warrior", seed: int | None = None,
                  daily: bool = False) -> None:
        self._started = True
        try:
            state = actions.start_run(class_id=class_id, seed=seed, daily=daily,
                                      width=80, height=34)
        except Exception as exc:
            self.notify(f"Could not open the dungeon: {exc}", severity="error", timeout=8)
            return
        self._swap(GameScreen(state, self.ui_theme))

    def resume_run(self, state) -> None:
        self._started = True
        self._swap(GameScreen(state, self.ui_theme))

    def finish_run(self, state) -> None:
        run_id = state.run_id or f"{state.seed:016x}"
        if run_id in self._finalized_runs:
            return
        self._finalized_runs.add(run_id)
        result = actions.finalize_run(state)
        self._swap(EndScreen(state, self.ui_theme, result))

    # ------------------------------------------------------------------ theme
    def toggle_palette(self) -> Theme:
        self.ui_theme = NEON if self.ui_theme.name == "colorblind" else COLORBLIND
        try:
            from game.core.meta import load_meta, save_meta
            meta = load_meta()
            meta.settings["colorblind"] = self.ui_theme.name == "colorblind"
            save_meta(meta)
        except Exception:
            pass
        current = self.screen
        if isinstance(current, GameScreen):
            self._retint_game(current)
        elif isinstance(current, TitleScreen):
            self._swap(TitleScreen(self.ui_theme))
        elif isinstance(current, EndScreen):
            self._swap(EndScreen(current.state, self.ui_theme, current.result))
        return self.ui_theme

    def _retint_game(self, screen: GameScreen) -> None:
        screen.theme = self.ui_theme
        try:
            from game.ui.map_view import MapView
            screen.query_one(MapView).set_theme(self.ui_theme)
            for selector in ("#header", "#player-panel", "#log", "#footer"):
                widget = screen.query_one(selector)
                widget.theme = self.ui_theme
                widget.refresh()
            screen._refresh_all()
        except Exception:
            pass
        try:
            screen.notify(f"Palette: {self.ui_theme.name}", severity="information")
        except Exception:
            pass


def run(seed: int | None = None, class_id: str | None = None,
        daily: bool = False, colorblind: bool = False) -> None:
    app = NeonDepthsApp(seed=seed, class_id=class_id, daily=daily,
                        colorblind=colorblind)
    app.run()
