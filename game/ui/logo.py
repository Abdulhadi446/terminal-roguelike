"""The NEON DEPTHS wordmark, drawn from a tiny block font.

No external figlet dependency: a five-row font is enough to make a large neon
sign that reads at a glance and fits an 80-column terminal when stacked.
"""
from __future__ import annotations

import math

from rich.text import Text

from game.ui.theme import Theme, blend, shade

_FONT: dict[str, list[str]] = {
    "N": ["█  █", "██ █", "█ ██", "█  █", "█  █"],
    "E": ["████", "█   ", "███ ", "█   ", "████"],
    "O": [" ██ ", "█  █", "█  █", "█  █", " ██ "],
    "D": ["███ ", "█  █", "█  █", "█  █", "███ "],
    "P": ["███ ", "█  █", "███ ", "█   ", "█   "],
    "T": ["████", " ██ ", " ██ ", " ██ ", " ██ "],
    "H": ["█  █", "█  █", "████", "█  █", "█  █"],
    "S": ["████", "█   ", "████", "   █", "████"],
    " ": ["  ", "  ", "  ", "  ", "  "],
}


def _word(word: str) -> list[str]:
    rows = ["" for _ in range(5)]
    for index, char in enumerate(word):
        glyph = _FONT.get(char, _FONT[" "])
        if index:
            for row in rows:
                row += "  "
        for row_index, line in enumerate(glyph):
            rows[row_index] += "".join(ch * 2 if ch == "█" else "  " for ch in line)
    return rows


def _gradient_line(line: str, left: str, right: str, row: int, phase: float) -> Text:
    out = Text(no_wrap=True)
    width = max(1, len(line) - 1)
    for x, char in enumerate(line):
        if char == " ":
            out.append(" ")
            continue
        t = x / width
        wave = 0.5 + 0.5 * math.sin(phase * 1.8 + t * 5.5 + row * 0.6)
        color = blend(left, right, min(1.0, max(0.0, t * 0.9 + 0.08)))
        color = blend(color, "#ffffff", 0.10 * wave)
        out.append(char, style=f"bold {color}")
    return out


def logo_text(theme: Theme, phase: float = 0.0, subtitle: str = "") -> Text:
    """Return the stacked wordmark as one Rich ``Text``."""
    out = Text(no_wrap=True, justify="center")
    neon_rows = _word("NEON")
    depth_rows = _word("DEPTHS")
    for row, line in enumerate(neon_rows):
        out.append_text(_gradient_line(line, theme.accent, theme.blue, row, phase))
        out.append("\n")
    out.append("\n")
    for row, line in enumerate(depth_rows):
        out.append_text(_gradient_line(line, theme.accent2, theme.gold, row, phase + 1.1))
        out.append("\n")
    if subtitle:
        out.append("\n")
        out.append(subtitle, style=f"italic {theme.dim}")
    return out


def divider_words(theme: Theme, left: str, right: str, width: int = 58) -> Text:
    label = f" {left} "
    tail = f" {right} "
    line = "─" * max(2, width - len(label) - len(tail))
    out = Text(no_wrap=True, justify="center")
    out.append(label, style=f"bold {theme.accent2}")
    out.append(line, style=theme.border)
    out.append(tail, style=f"bold {theme.accent}")
    return out
