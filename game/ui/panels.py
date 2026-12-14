"""Sidebar, header and message-log widgets.

These are deliberately lightweight ``Static`` widgets: all simulation state
lives in ``GameState`` and the UI only formats it.  Rebuilding a handful of
short lines at 10 fps is cheaper than maintaining a second mutable model.
"""
from __future__ import annotations

from rich.text import Text
from textual.widgets import Static

from game.core.data import CONTENT
from game.ui.text import (
    ability_label, class_label, depth_title, equipment_short, hunger_label,
    item_text, spell_label, status_text,
)
from game.ui.theme import Theme, blend, health_color, shade


def _bar(value: float, maximum: float, width: int, color: str, theme: Theme) -> Text:
    out = Text()
    ratio = max(0.0, min(1.0, float(value) / max(1.0, float(maximum))))
    fill = int(round(ratio * width))
    out.append("█" * fill, style=color)
    out.append("░" * (width - fill), style=theme.faint)
    return out


class HeaderBar(Static):
    DEFAULT_CSS = """
    HeaderBar {
        height: 1;
        width: 100%;
        background: #070c16;
        color: #c9d7e6;
        padding: 0 1;
    }
    """

    def __init__(self, state_getter, theme: Theme, **kwargs) -> None:
        super().__init__("", **kwargs)
        self.state_getter = state_getter
        self.theme = theme

    def render(self) -> Text:
        state = self.state_getter()
        if state is None:
            return Text("NEON DEPTHS", style=f"bold {self.theme.accent}")
        player = state.player_or_none
        seed = f"{state.seed:016X}"
        out = Text(no_wrap=True)
        out.append(" ◆ NEON DEPTHS ", style=f"bold {self.theme.accent2} on #12091c")
        out.append("  floor ", style=self.theme.dim)
        out.append(f"{state.depth:02d}", style=f"bold {self.theme.gold}")
        out.append(f" · {depth_title(state)}", style=self.theme.text)
        out.append("   seed ", style=self.theme.faint)
        out.append(seed[-8:], style=self.theme.accent)
        if player is not None:
            p = player.get("Player")
            out.append("   turn ", style=self.theme.faint)
            out.append(str(state.player_turns), style=self.theme.text)
            if p is not None:
                out.append("   gold ", style=self.theme.faint)
                out.append(str(p.gold), style=self.theme.gold)
        out.append("   [?] help", style=self.theme.dim)
        return out


class PlayerPanel(Static):
    DEFAULT_CSS = """
    PlayerPanel {
        height: 1fr;
        width: 100%;
        padding: 0 1;
        background: #070c16;
    }
    """

    def __init__(self, state_getter, theme: Theme, **kwargs) -> None:
        super().__init__("", **kwargs)
        self.state_getter = state_getter
        self.theme = theme

    def _header(self, label: str) -> Text:
        out = Text()
        out.append(f" {label} ", style=f"bold {self.theme.accent} on #0e1a27")
        out.append("─" * 22, style=self.theme.border)
        return out

    def render(self) -> Text:
        state = self.state_getter()
        t = self.theme
        if state is None or state.player_or_none is None:
            return Text("No signal.", style=t.dim)
        player = state.player
        stats = player.get("Stats")
        p = player.get("Player")
        if stats is None or p is None:
            return Text("No signal.", style=t.dim)
        out = Text(no_wrap=True)
        hp_ratio = stats.hp / max(1, stats.max_hp)
        out.append_text(self._header(f"{class_label(state).upper()}  LV {p.level}"))
        out.append("\n")
        out.append(" HP ", style=t.dim)
        out.append_text(_bar(stats.hp, stats.max_hp, 15, health_color(hp_ratio, t), t))
        out.append(f" {stats.hp:>3}/{stats.max_hp:<3}", style=health_color(hp_ratio, t))
        out.append("\n")
        out.append(" MP ", style=t.dim)
        out.append_text(_bar(stats.mp, stats.max_mp, 15, t.mp, t))
        out.append(f" {stats.mp:>3}/{stats.max_mp:<3}", style=t.mp)
        out.append("\n")
        out.append(" XP ", style=t.dim)
        out.append_text(_bar(p.xp, p.xp_next, 15, t.xp, t))
        out.append(f" {p.xp:>3}/{p.xp_next:<3}", style=t.xp)
        out.append("\n")
        out.append("──── stats ──────────────", style=t.faint)
        out.append("\n")
        out.append(" ⚔ power ", style=t.dim)
        out.append(f"{stats.power:>2}", style=t.text)
        out.append("   ▣ def ", style=t.dim)
        out.append(f"{stats.defense:>2}", style=t.text)
        out.append("   » spd ", style=t.dim)
        out.append(f"{stats.speed:>3}", style=t.text)
        out.append("\n")
        out.append(" ◉ sight ", style=t.dim)
        out.append(f"{stats.perception:>2}", style=t.text)
        out.append("   ✦ luck ", style=t.dim)
        out.append(f"{stats.luck:>2}", style=t.text)
        out.append("   ⌖ acc ", style=t.dim)
        out.append(f"{stats.accuracy:>2}", style=t.text)
        out.append("\n")
        out.append_text(self._header("BODY"))
        out.append("\n")
        hunger, hunger_color = hunger_label(p)
        out.append(" hunger ", style=t.dim)
        out.append(hunger, style=hunger_color)
        out.append("  ", style=t.faint)
        out.append_text(_bar(p.hunger, p.max_hunger, 8, hunger_color, t))
        out.append("\n")
        torch_ratio = p.torch_fuel / max(1, p.max_torch)
        out.append(" torch  ", style=t.dim)
        out.append_text(_bar(p.torch_fuel, p.max_torch, 8, t.torch if torch_ratio > 0.2 else t.red, t))
        out.append(f" r{p.light_radius}", style=t.torch)
        out.append("  gold ", style=t.dim)
        out.append(str(p.gold), style=t.gold)
        out.append("\n")
        out.append(" state  ", style=t.dim)
        out.append_text(status_text(state, t))
        out.append("\n")
        out.append_text(self._header("KIT"))
        out.append("\n")
        out.append_text(equipment_short(state, t, ("weapon", "offhand", "armor")))
        out.append("\n")
        out.append_text(equipment_short(state, t, ("helm", "gloves", "boots", "ring", "amulet")))
        out.append("\n")
        skills = player.get("Skills")
        branch = ""
        if skills is not None and skills.branches:
            branch = " · ".join(skills.branches[:3])
        if branch:
            out.append(" path   ", style=t.dim)
            out.append(branch, style=t.purple)
            out.append("\n")
        spellbook = player.get("Spellbook")
        if spellbook is not None and spellbook.spells:
            shown = ", ".join(spell_label(s) for s in spellbook.spells[:3])
            if len(spellbook.spells) > 3:
                shown += f" +{len(spellbook.spells) - 3}"
            out.append(" spells ", style=t.dim)
            out.append(shown, style=t.blue)
            out.append("\n")
        name, _, cooldown = ability_label(state)
        current = p.cooldowns.get(
            CONTENT.classes.get(p.class_id, {}).get("ability", {}).get("id", ""), 0)
        out.append(" ability ", style=t.dim)
        out.append(name, style=t.accent)
        if current:
            out.append(f"  ready in {current}", style=t.dim)
        else:
            out.append("  READY", style=f"bold {t.green}")
        out.append("\n")
        out.append(" " + "─" * 25, style=t.faint)
        out.append("\n")
        out.append(" > stairs down    < stairs up", style=t.dim)
        out.append("\n")
        out.append(" g pick up   i pack   c cast", style=t.dim)
        out.append("\n")
        out.append(" a ability   x look   M map", style=t.dim)
        out.append("\n")
        out.append(" S save & quit   ? help", style=t.dim)
        return out


class LogPanel(Static):
    DEFAULT_CSS = """
    LogPanel {
        height: 100%;
        width: 100%;
        background: #060b14;
        padding: 0 1;
        overflow: hidden;
    }
    """

    def __init__(self, state_getter, theme: Theme, **kwargs) -> None:
        super().__init__("", **kwargs)
        self.state_getter = state_getter
        self.theme = theme

    def render(self) -> Text:
        state = self.state_getter()
        t = self.theme
        if state is None:
            return Text("The dark waits.", style=t.dim)
        out = Text(no_wrap=True)
        height = max(1, self.size.height)
        messages = state.messages[-height:]
        for i, message in enumerate(messages):
            color = str(message.get("color") or t.text)
            count = int(message.get("count") or 1)
            text = str(message.get("text") or "")
            if len(text) > max(8, self.size.width - 4):
                text = text[: max(8, self.size.width - 6)] + "…"
            out.append(" › ", style=blend(t.border, t.bg, 0.35))
            out.append(text, style=color)
            if count > 1:
                out.append(f" ×{count}", style=t.faint)
            if i != len(messages) - 1:
                out.append("\n")
        if not messages:
            out.append(" › ", style=t.faint)
            out.append("The dungeon smells of rain and old electricity.", style=t.dim)
        return out


class FooterBar(Static):
    DEFAULT_CSS = """
    FooterBar {
        height: 1;
        width: 100%;
        padding: 0 1;
        background: #070c16;
        color: #5f7186;
    }
    """

    def __init__(self, state_getter, theme: Theme, **kwargs) -> None:
        super().__init__("", **kwargs)
        self.state_getter = state_getter
        self.theme = theme

    def render(self) -> Text:
        t = self.theme
        out = Text(no_wrap=True)
        out.append(" hjkl/yubn ", style=f"bold {t.accent}")
        out.append("move", style=t.dim)
        out.append("  > ", style=f"bold {t.accent}")
        out.append("descend", style=t.dim)
        out.append("  g ", style=f"bold {t.accent}")
        out.append("take", style=t.dim)
        out.append("  i ", style=f"bold {t.accent}")
        out.append("pack", style=t.dim)
        out.append("  c ", style=f"bold {t.accent}")
        out.append("cast", style=t.dim)
        out.append("  a ", style=f"bold {t.accent}")
        out.append("ability", style=t.dim)
        out.append("  x ", style=f"bold {t.accent}")
        out.append("look", style=t.dim)
        out.append("  S ", style=f"bold {t.accent}")
        out.append("save", style=t.dim)
        out.append("  ? ", style=f"bold {t.accent}")
        out.append("help", style=t.dim)
        return out
