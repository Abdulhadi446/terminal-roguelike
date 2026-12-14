"""Title screen: class selection, daily seed, meta and the neon wordmark."""
from __future__ import annotations

from datetime import date
import math

from rich.text import Text
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import Screen
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from game import actions
from game.core.data import CONTENT
from game.core.rng import daily_seed
from game.ui.logo import divider_words, logo_text
from game.ui.modals import HelpScreen, MetaScreen, SeedScreen
from game.ui.text import spell_label
from game.ui.theme import Theme


class LogoWidget(Static):
    DEFAULT_CSS = """
    LogoWidget {
        height: auto;
        width: 100%;
        text-align: center;
    }
    """

    def __init__(self, theme: Theme, subtitle: str = "", **kwargs) -> None:
        super().__init__("", **kwargs)
        self.theme = theme
        self.subtitle = subtitle
        self.phase = 0.0

    def on_mount(self) -> None:
        self.update(logo_text(self.theme, self.phase, self.subtitle))
        self.set_interval(1 / 9, self._animate)

    def _animate(self) -> None:
        self.phase += 0.16
        self.update(logo_text(self.theme, self.phase, self.subtitle))


class TitleScreen(Screen):
    BINDINGS = [
        Binding("q", "quit_game", "quit"),
        Binding("escape", "quit_game", "quit", show=False),
    ]

    def __init__(self, theme: Theme | None = None) -> None:
        super().__init__()
        self.theme = theme or Theme()
        self.meta = None
        self.selected_class = "warrior"
        self._option_ids: dict[str, str] = {}

    # ------------------------------------------------------------------ setup
    def _load_meta(self):
        try:
            from game.core.meta import load_meta
            self.meta = load_meta()
        except Exception:
            self.meta = None
        return self.meta

    def _is_unlocked(self, class_info: dict) -> bool:
        cid = str(class_info.get("id"))
        unlock = class_info.get("unlock") or {}
        if unlock.get("initial"):
            return True
        if self.meta is not None and cid in getattr(self.meta, "unlocked", set()):
            return True
        return False

    def _can_unlock(self, class_info: dict) -> bool:
        unlock = class_info.get("unlock") or {}
        cost = int(unlock.get("cost", 0) or 0)
        return self.meta is not None and int(getattr(self.meta, "points", 0)) >= cost

    def _class_options(self) -> list[Option]:
        out = []
        for class_info in CONTENT.classes.values():
            cid = str(class_info.get("id"))
            glyph = str(class_info.get("glyph", "@"))
            name = str(class_info.get("name", cid))
            title = str(class_info.get("title", ""))
            unlocked = self._is_unlocked(class_info)
            prompt = Text()
            if unlocked:
                prompt.append(f" {glyph} ", style=f"bold {class_info.get('color', self.theme.accent)}")
                prompt.append(f"{name}", style=f"bold {self.theme.text}")
                prompt.append(f"  ·  {title}", style=self.theme.dim)
            else:
                cost = int((class_info.get("unlock") or {}).get("cost", 0) or 0)
                prompt.append(" ◈ ", style=self.theme.gold)
                prompt.append(f"{name}", style=self.theme.dim)
                prompt.append(f"  ·  locked · {cost} pts", style=self.theme.red)
            out.append(Option(prompt, id=f"class:{cid}"))
        return out

    def _action_options(self) -> list[Option]:
        out = []
        has_save = actions.has_save()
        if has_save:
            out.append(Option(Text(" ▸ Continue the descent", style=f"bold {self.theme.accent}"),
                              id="continue"))
        out.append(Option(Text(" ☀ Daily descent  — everyone gets the same dark",
                               style=self.theme.gold), id="daily"))
        out.append(Option(Text(" ✦ Custom seed", style=self.theme.text), id="seed"))
        out.append(Option(Text(" ☠ Hall of the dead", style=self.theme.dim), id="meta"))
        out.append(Option(Text(" ? Field manual", style=self.theme.dim), id="help"))
        out.append(Option(Text(" × Leave the terminal", style=self.theme.faint), id="quit"))
        return out

    def compose(self) -> ComposeResult:
        self._load_meta()
        lore = CONTENT.lore or {}
        tagline = str(lore.get("tagline") or "Descent is a language. Learn it.")
        with Vertical(id="title-root"):
            yield LogoWidget(self.theme, tagline, id="logo")
            yield Static(divider_words(self.theme, "A TERMINAL ROGUELIKE", "v1.0"),
                         id="title-rule")
            with Horizontal(id="title-main"):
                with Vertical(id="title-menu-pane"):
                    yield Static(Text("CHOOSE WHAT THE DARK FINDS", style=f"bold {self.theme.accent}"),
                                 classes="pane-label")
                    yield OptionList(*self._class_options(), id="class-list")
                    yield Static(Text("THE DESCENT", style=f"bold {self.theme.accent2}"),
                                 classes="pane-label")
                    yield OptionList(*self._action_options(), id="action-list")
                with VerticalScroll(id="class-detail-pane"):
                    yield Static("", id="class-detail")
                    yield Static("", id="meta-strip")
            yield Static("", id="title-footer")

    def on_mount(self) -> None:
        self._refresh_meta()
        options = self.query_one("#class-list", OptionList)
        options.focus()
        if options.option_count:
            options.highlighted = 0
            self._show_class("warrior")
        self._update_footer()
        self.set_interval(1 / 6, self._ambient)

    def _ambient(self) -> None:
        if self.meta is None:
            return
        # A quiet breathing status line; cheap enough at 6 fps.
        self._update_footer()

    def _update_footer(self) -> None:
        t = self.theme
        out = Text(no_wrap=True)
        out.append(" seed is destiny ", style=f"bold {t.accent2} on #12091c")
        out.append("  ·  ", style=t.faint)
        out.append("SSS: same seed, same dark", style=t.dim)
        out.append("  ·  ", style=t.faint)
        try:
            out.append(f"daily {date.today().isoformat()}", style=t.accent)
        except Exception:
            out.append("daily seed ready", style=t.accent)
        out.append("  ·  ", style=t.faint)
        out.append("arrows navigate · Enter chooses · q leaves", style=t.dim)
        self.query_one("#title-footer", Static).update(out)

    def _refresh_meta(self) -> None:
        t = self.theme
        meta = self.meta
        out = Text(no_wrap=False)
        out.append("THE RECORD\n", style=f"bold {t.accent}")
        if meta is None:
            out.append("No persistent record yet. Achievements are waiting in the walls.",
                       style=t.dim)
        else:
            total = len(CONTENT.achievements)
            got = len(getattr(meta, "achievements", {}) or {})
            out.append(f" achievements  {got}/{total}\n", style=t.text)
            out.append(f" points        {getattr(meta, 'points', 0)}\n", style=t.gold)
            out.append(f" runs          {getattr(meta, 'runs', 0)}\n", style=t.text)
            out.append(f" victories     {getattr(meta, 'wins', 0)}\n",
                       style=t.gold if getattr(meta, "wins", 0) else t.dim)
            out.append(f" best depth    {getattr(meta, 'best_depth', 1)}\n", style=t.accent)
            if getattr(meta, "unlocked", None):
                out.append(" unlocked      " + ", ".join(sorted(meta.unlocked)) + "\n",
                           style=t.purple)
        lore = CONTENT.lore or {}
        line = str(lore.get("daily_line") or "The daily seed is the same dungeon for every soul.")
        out.append("\n")
        out.append(line, style=f"italic {t.dim}")
        self.query_one("#meta-strip", Static).update(out)

    def _show_class(self, class_id: str) -> None:
        info = CONTENT.classes.get(class_id)
        if info is None:
            return
        t = self.theme
        out = Text(no_wrap=False)
        out.append(f"{info.get('name', class_id).upper()}\n", style=f"bold {info.get('color', t.accent)}")
        out.append(f"{info.get('title', '')}\n\n", style=f"italic {t.dim}")
        unlock = info.get("unlock") or {}
        if not self._is_unlocked(info):
            cost = int(unlock.get("cost", 0) or 0)
            out.append(f"LOCKED · costs {cost} points\n", style=f"bold {t.red}")
            out.append("Earn points from achievements, then choose this class again.\n\n",
                       style=t.dim)
        out.append("VITALS\n", style=f"bold {t.accent}")
        out.append(f"  HP {info.get('hp', 0)}   MP {info.get('mp', 0)}   ", style=t.text)
        stats = info.get("stats") or {}
        out.append(f"Power {stats.get('power', 0)}  Defense {stats.get('defense', 0)}  "
                   f"Speed {stats.get('speed', 0)}\n\n", style=t.dim)
        ability = info.get("ability") or {}
        out.append("SIGNATURE\n", style=f"bold {t.accent2}")
        out.append(f"  {ability.get('name', '—')}  ", style=f"bold {t.gold}")
        out.append(f"cooldown {ability.get('cooldown', 0)}\n", style=t.faint)
        out.append(f"  {ability.get('desc', '')}\n\n", style=t.text)
        out.append("OPENING KIT\n", style=f"bold {t.accent}")
        for base_id in info.get("starting_kit", [])[:8]:
            base = CONTENT.items.get(base_id, {})
            out.append(f"  · {base.get('name', base_id)}\n", style=t.dim)
        spells = info.get("starting_spells") or []
        if spells:
            out.append("  spells: " + ", ".join(spell_label(s) for s in spells) + "\n",
                       style=t.blue)
        out.append("\nPATHS\n", style=f"bold {t.accent}")
        out.append("  " + " · ".join(info.get("branches", [])) + "\n", style=t.purple)
        out.append("  Each branch teaches three skills. Spend points at level up.\n",
                   style=t.dim)
        self.query_one("#class-detail", Static).update(out)
        self.selected_class = class_id

    # ------------------------------------------------------------- interaction
    def on_option_list_option_highlighted(self, event: OptionList.OptionHighlighted) -> None:
        oid = str(event.option.id)
        if oid.startswith("class:"):
            self.selected_class = oid.split(":", 1)[1]
            self._show_class(self.selected_class)

    def on_option_list_option_selected(self, event: OptionList.OptionSelected) -> None:
        oid = str(event.option.id)
        if oid.startswith("class:"):
            self._launch(oid.split(":", 1)[1])
        elif oid == "continue":
            self._continue()
        elif oid == "daily":
            self._launch_daily()
        elif oid == "seed":
            self.app.push_screen(SeedScreen(), callback=self._custom_seed)
        elif oid == "meta":
            self.app.push_screen(MetaScreen())
        elif oid == "help":
            self.app.push_screen(HelpScreen())
        elif oid == "quit":
            self.app.exit()

    def _custom_seed(self, seed: int | None) -> None:
        if seed is not None:
            self._launch(self.selected_class, seed=seed)

    def _launch(self, class_id: str, seed: int | None = None) -> None:
        info = CONTENT.classes.get(class_id, {})
        if not self._is_unlocked(info):
            if self._can_unlock(info):
                try:
                    from game.core.meta import load_meta, save_meta, unlock_class
                    meta = load_meta()
                    if unlock_class(meta, class_id):
                        save_meta(meta)
                        self.meta = meta
                        self.notify(f"{info.get('name', class_id)} unlocked.", severity="information")
                        self.query_one("#class-list", OptionList).set_options(self._class_options())
                        self._refresh_meta()
                        return
                except Exception:
                    pass
            cost = int((info.get("unlock") or {}).get("cost", 0) or 0)
            self.notify(f"Locked. Earn {cost} achievement points first.", severity="warning")
            return
        self.app.start_run(class_id, seed=seed, daily=False)

    def _launch_daily(self) -> None:
        info = CONTENT.classes.get(self.selected_class, {})
        if not self._is_unlocked(info):
            self.notify("Unlock that class before taking it into the daily.", severity="warning")
            return
        self.app.start_run(self.selected_class, seed=daily_seed(date.today().isoformat()), daily=True)

    def _continue(self) -> None:
        state = actions.load_run()
        if state is None:
            self.notify("That save has collapsed into static.", severity="error")
            return
        self.app.resume_run(state)

    def action_quit_game(self) -> None:
        self.app.exit()

    def on_resize(self) -> None:
        detail = self.query("#class-detail-pane")
        try:
            if self.size.width < 112:
                self.query_one("#class-detail-pane").display = False
            else:
                self.query_one("#class-detail-pane").display = True
        except Exception:
            pass
