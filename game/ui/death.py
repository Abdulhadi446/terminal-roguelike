"""Death and victory: the run's obituary, seed and achieved marks."""
from __future__ import annotations

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import Static

from game.core.data import CONTENT
from game.ui.text import class_label, equipment_short
from game.ui.theme import Theme, blend, shade


class EndScreen(Screen):
    BINDINGS = [
        Binding("r", "restart", "descend again"),
        Binding("t", "title", "title"),
        Binding("q", "quit_game", "quit"),
        Binding("m", "meta", "hall of dead"),
        Binding("escape", "title", "title"),
    ]

    def __init__(self, state, theme: Theme | None = None, result=None) -> None:
        super().__init__()
        self.state = state
        self.theme = theme or Theme()
        self.result = result or {}

    def _banner(self) -> Text:
        t = self.theme
        victory = bool(self.state.victory)
        color = t.gold if victory else t.red
        out = Text(justify="center", no_wrap=True)
        out.append("\n")
        out.append("╔" + "═" * 64 + "╗\n", style=color)
        if victory:
            out.append("║" + "THE HOLLOW KING FALLS".center(64) + "║\n", style=f"bold {color}")
            out.append("║" + "the dark finally blinks".center(64) + "║\n", style=t.dim)
        else:
            out.append("║" + "YOU DIED".center(64) + "║\n", style=f"bold {color}")
            cause = (self.state.death_cause or "the depths").replace("_", " ")
            out.append("║" + f"cause: {cause}".center(64) + "║\n", style=t.dim)
        out.append("╚" + "═" * 64 + "╝\n", style=color)
        return out

    def _tombstone(self) -> Text:
        t = self.theme
        player = self.state.player_or_none
        name = class_label(self.state) if player is not None else "UNKNOWN"
        cause = (self.state.death_cause or "the dark").replace("_", " ")
        depth = self.state.depth
        out = Text(no_wrap=True)
        color = t.gold if self.state.victory else t.dim
        out.append("          _____________\n", style=color)
        out.append("         /             \\\n", style=color)
        out.append("        |   R. I. P.    |\n", style=color)
        out.append(f"        |  {name[:11]:<11}  |\n", style=color)
        out.append(f"        |  floor {depth:>2}     |\n", style=color)
        out.append("        |               |\n", style=color)
        out.append("     ___|_______________|___\n", style=color)
        out.append("        ~  ~  ~  ~  ~  ~\n", style=t.faint)
        return out

    def _stats(self) -> Text:
        t = self.theme
        state = self.state
        p = state.player.get("Player") if state.player_or_none is not None else None
        stats = state.player.get("Stats") if state.player_or_none is not None else None
        out = Text(no_wrap=True)
        out.append("THE RECORD\n", style=f"bold {t.accent}")
        out.append(f" seed       {state.seed:016X}\n", style=t.accent)
        out.append(f" class      {class_label(state)}\n", style=t.text)
        out.append(f" depth      {state.depth}  ·  best {p.deepest if p else state.depth}\n", style=t.text)
        out.append(f" turns      {state.player_turns}  ·  kills {p.kills if p else 0}\n", style=t.text)
        out.append(f" gold       {p.gold if p else 0}\n", style=t.gold)
        out.append(f" cause      {state.death_cause or ('the final door' if state.victory else 'unknown')}\n",
                   style=t.red if not state.victory else t.gold)
        if stats is not None:
            out.append(f" vitals     {stats.hp}/{stats.max_hp} hp · {stats.mp}/{stats.max_mp} mp\n",
                       style=t.dim)
        out.append("\n")
        out.append("LAST KIT\n", style=f"bold {t.accent2}")
        out.append_text(equipment_short(state, t, ("weapon", "offhand", "armor", "ring", "amulet")))
        out.append("\n")
        if state.death_text:
            out.append("\n")
            out.append(str(state.death_text), style=f"italic {t.dim}")
        return out

    def _marks(self) -> Text:
        t = self.theme
        out = Text(no_wrap=False)
        new = self.result.get("achievements") if isinstance(self.result, dict) else None
        if new:
            out.append("NEW MARKS\n", style=f"bold {t.gold}")
            for aid in new:
                ach = CONTENT.achievements.get(aid, {})
                out.append(f" ✦ {ach.get('name', aid)}", style=f"bold {t.gold}")
                out.append(f"  {ach.get('desc', '')}\n", style=t.dim)
            out.append("\n")
        try:
            from game.core.meta import load_meta
            meta = load_meta()
        except Exception:
            meta = None
        if meta is not None:
            out.append(f" meta: {meta.runs} runs · {meta.wins} victories · "
                       f"{len(meta.achievements)}/{len(CONTENT.achievements)} marks · "
                       f"{meta.points} points\n", style=t.dim)
            if meta.history:
                last = meta.history[-1]
                out.append(f" morgue written for run {last.get('run_id', state.run_id)}\n",
                           style=t.faint)
        return out

    def compose(self) -> ComposeResult:
        with Vertical(id="end-root"):
            yield Static(self._banner(), id="end-banner")
            with Horizontal(id="end-main"):
                yield Static(self._tombstone(), id="end-tombstone")
                with VerticalScroll(id="end-record"):
                    yield Static(self._stats(), id="end-stats")
                    yield Static(self._marks(), id="end-marks")
            yield Static(Text("R descend again   T title   M hall of the dead   Q quit",
                              style=self.theme.dim, justify="center"), id="end-footer")

    def action_restart(self) -> None:
        p = self.state.player.get("Player") if self.state.player_or_none is not None else None
        class_id = p.class_id if p is not None else "warrior"
        self.app.start_run(class_id)

    def action_title(self) -> None:
        self.app.show_title()

    def action_meta(self) -> None:
        from game.ui.modals import MetaScreen
        self.app.push_screen(MetaScreen())

    def action_quit_game(self) -> None:
        self.app.exit()
