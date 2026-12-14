"""Visual language for NEON DEPTHS: truecolor neon, readable in a terminal.

Every colour the UI uses is either a semantic role from :class:`Theme` or a
content colour passed through :func:`shade`.  The second palette is a
colourblind-safe remapping of the semantic roles (the map keeps glyph shape and
light level, which remain the primary information channel).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from rich.text import Text


def _rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    if len(value) == 3:
        value = "".join(ch * 2 for ch in value)
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _hex(rgb: Iterable[float]) -> str:
    return "#" + "".join(f"{max(0, min(255, int(round(c)))):02x}" for c in rgb)


def blend(a: str, b: str, t: float) -> str:
    """Linear mix between two ``#rrggbb`` colours."""
    t = max(0.0, min(1.0, t))
    ar, ag, ab = _rgb(a)
    br, bg, bb = _rgb(b)
    return _hex((ar + (br - ar) * t, ag + (bg - ag) * t, ab + (bb - ab) * t))


def shade(color: str, factor: float, toward: str = "#03050a") -> str:
    """Brighten (factor > 1) or dim (factor < 1) toward a background."""
    factor = max(0.0, factor)
    if factor <= 1.0:
        return blend(toward, color, factor)
    return blend(color, "#ffffff", min(0.85, (factor - 1.0) * 0.7))


def pulse(color: str, phase: float) -> str:
    return blend(color, "#ffffff", 0.16 * (0.5 + 0.5 * phase))


def strip_color(text: str) -> str:
    return text


@dataclass(frozen=True)
class Theme:
    name: str
    bg: str = "#05070d"
    void: str = "#010204"
    panel: str = "#0a101c"
    panel_alt: str = "#0e1728"
    border: str = "#1e6f7a"
    border_alt: str = "#7a2f86"
    text: str = "#c9d7e6"
    dim: str = "#5f7186"
    faint: str = "#354255"
    accent: str = "#5ff0e0"
    accent2: str = "#ff3fb4"
    gold: str = "#e8b45a"
    red: str = "#ff4d6d"
    green: str = "#6bff9e"
    blue: str = "#64a8ff"
    purple: str = "#bb7bff"
    orange: str = "#ff9f43"
    hp: str = "#ff4d6d"
    mp: str = "#5f9fff"
    xp: str = "#ffd166"
    hunger_color: str = "#d9a066"
    torch: str = "#ffb347"
    fire: str = "#ff6b35"
    water: str = "#3f9fdf"
    ice: str = "#7fe6ff"
    poison: str = "#8bff6b"
    trap: str = "#ff5470"
    # Cardinal roles used by the map.  Kept separate so a palette can remap.
    wall: str = "#4a5568"
    floor: str = "#8993a5"
    fog: str = "#0a0f18"
    look: str = "#ffe6a0"

    @property
    def roles(self) -> dict[str, str]:
        return {
            "hp": self.hp, "mp": self.mp, "xp": self.xp, "gold": self.gold,
            "red": self.red, "green": self.green, "blue": self.blue,
            "purple": self.purple, "orange": self.orange, "accent": self.accent,
            "accent2": self.accent2, "fire": self.fire, "water": self.water,
            "ice": self.ice, "poison": self.poison, "trap": self.trap,
        }

    def bar(self, value: float, maximum: float, width: int = 12, color: str | None = None,
            empty: str = "░", full: str = "█") -> Text:
        maximum = max(1.0, float(maximum))
        value = max(0.0, min(maximum, float(value)))
        ratio = value / maximum
        filled = int(round(ratio * width))
        out = Text()
        out.append(full * filled, style=(color or self.hp))
        out.append(empty * (width - filled), style=self.faint)
        return out


NEON = Theme("neon")
# Okabe-Ito-derived semantic remap.  Orange/blue rather than red/green carry
# the HP/MP distinction; every status still has a glyph and a label.
COLORBLIND = Theme(
    "colorblind",
    bg="#05080c", void="#010204", panel="#0a1118", panel_alt="#0e1822",
    border="#2277aa", border_alt="#aa6f22", text="#d7e3ee", dim="#66788a",
    faint="#344454", accent="#00b7d4", accent2="#e69f00", gold="#f0e442",
    red="#e69f00", green="#56b4e9", blue="#0072b2", purple="#cc79a7",
    orange="#d55e00", hp="#e69f00", mp="#56b4e9", xp="#f0e442",
    hunger_color="#d55e00", torch="#f0b429", fire="#d55e00", water="#56b4e9",
    ice="#88ccee", poison="#009e73", trap="#cc79a7", wall="#506070",
    floor="#8a9aaa", fog="#071018", look="#f0e442",
)


def item_rarity_color(item, theme: Theme) -> str:
    rarity = getattr(item, "rarity", "common") or "common"
    return {
        "common": theme.text, "uncommon": theme.green,
        "rare": theme.blue, "epic": theme.purple,
        "legendary": theme.gold, "artifact": theme.accent2,
        "cursed": theme.red,
    }.get(rarity, theme.text)


def health_color(ratio: float, theme: Theme) -> str:
    if ratio > 0.6:
        return theme.hp
    if ratio > 0.3:
        return blend(theme.hp, theme.gold, 0.55)
    return blend(theme.hp, "#ffffff", 0.2 + 0.25 * (1.0 - max(0.0, ratio)))


def divider(theme: Theme, width: int = 34, glyph: str = "─") -> Text:
    text = Text()
    text.append(glyph * max(0, width), style=theme.border)
    return text
