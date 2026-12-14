"""Visual-only effects: projectiles, bursts, beams, floating numbers, shake.

This module is part of the presentation layer.  It never mutates the simulation
and it tolerates unknown/partially-specified event payloads so the engine can
add new event kinds without breaking an older UI.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Any, Iterable

from game.core.geom import Point
from game.ui.theme import blend, pulse, shade


def _point(value: Any) -> Point | None:
    if value is None:
        return None
    if isinstance(value, Point):
        return value
    try:
        return Point(int(value[0]), int(value[1]))
    except (TypeError, ValueError, IndexError):
        try:
            return Point(int(value["x"]), int(value["y"]))
        except (KeyError, TypeError, ValueError):
            return None


def _path(value: Any) -> list[Point]:
    if not value:
        return []
    out: list[Point] = []
    for item in value:
        point = _point(item)
        if point is not None:
            out.append(point)
    return out


@dataclass
class Effect:
    kind: str
    started: float
    duration: float
    color: str = "#ffffff"
    glyph: str = "•"
    path: list[Point] = field(default_factory=list)
    pos: Point | None = None
    radius: int = 0
    text: str = ""
    strength: float = 1.0
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def progress(self) -> float:
        if self.duration <= 0:
            return 1.0
        return max(0.0, min(1.0, (time.monotonic() - self.started) / self.duration))

    @property
    def done(self) -> bool:
        return time.monotonic() >= self.started + self.duration


class EffectManager:
    """A tiny deterministic-enough particle system for a turn-based game.

    Animation randomness would make screenshots unstable, so the only
    time-varying inputs are wall-clock time and pure sine functions.
    """

    def __init__(self, max_effects: int = 180) -> None:
        self.effects: list[Effect] = []
        self.max_effects = max_effects
        self.flash_started = 0.0
        self.flash_color = "#ffffff"
        self.flash_strength = 0.0
        self.shake_started = 0.0
        self.shake_strength = 0.0
        self.shake_duration = 0.22

    # ---------------------------------------------------------------- ingest
    def ingest(self, event: Any) -> None:
        kind = getattr(event, "kind", "")
        data = getattr(event, "data", {}) or {}
        now = time.monotonic()
        if kind == "projectile":
            path = _path(data.get("path"))
            glyph = str(data.get("glyph") or "•")
            color = str(data.get("color") or "#7fe6ff")
            speed = max(0.25, min(3.0, float(data.get("speed") or 1.0)))
            duration = max(0.12, min(0.48, 0.10 + len(path) * 0.012 / speed))
            self._add(Effect("projectile", now, duration, color, glyph, path=path))
            if path:
                self.shake(path[-1], 0.12 * speed)
        elif kind in {"burst", "spell", "death"}:
            pos = _point(data.get("pos")) or _point(data.get("source"))
            radius = max(0, int(data.get("radius") or (1 if kind == "death" else 2)))
            color = str(data.get("color") or ("#ff4d6d" if kind == "death" else "#bb7bff"))
            glyph = str(data.get("glyph") or ("✶" if kind == "death" else "◉"))
            self._add(Effect(kind, now, 0.40 if kind != "death" else 0.55,
                             color, glyph, pos=pos, radius=radius))
            if kind == "death":
                self.shake(pos, 0.35 if radius < 3 else 0.75)
        elif kind == "beam":
            path = _path(data.get("path"))
            color = str(data.get("color") or "#ffe6a0")
            self._add(Effect("beam", now, 0.24, color, str(data.get("glyph") or "━"),
                             path=path))
            self.flash_started = now
            self.flash_color = color
            self.flash_strength = max(self.flash_strength, 0.075)
        elif kind == "damage":
            pos = _point(data.get("pos")) or _point(data.get("target"))
            amount = data.get("amount")
            text = str(amount) if amount is not None else "-"
            color = str(data.get("color") or "#ff4d6d")
            self._add(Effect("float", now, 0.62, color, "", pos=pos, text=text,
                             strength=float(data.get("strength") or 1.0)))
        elif kind == "float":
            pos = _point(data.get("pos"))
            text = str(data.get("text") or data.get("value") or "")
            color = str(data.get("color") or "#ffffff")
            if pos is not None and text:
                self._add(Effect("float", now, float(data.get("duration") or 0.75),
                                 color, "", pos=pos, text=text))
        elif kind == "flash":
            color = str(data.get("color") or "#ffffff")
            self.flash_started = now
            self.flash_color = color
            self.flash_strength = max(self.flash_strength,
                                      max(0.06, min(0.42, float(data.get("strength") or 0.16))))
        elif kind == "shake":
            self.shake(_point(data.get("pos")), float(data.get("strength") or 0.3))
        elif kind == "attack":
            defender = _point(data.get("defender")) or _point(data.get("pos"))
            if defender:
                self.shake(defender, 0.10)
        elif kind in {"identify", "levelup", "achievement", "portal", "notice"}:
            pos = _point(data.get("pos"))
            if pos is not None:
                color = str(data.get("color") or "#5ff0e0")
                self._add(Effect("burst", now, 0.55, color, "✧", pos=pos, radius=1))

    def _add(self, effect: Effect) -> None:
        if len(self.effects) >= self.max_effects:
            self.effects.pop(0)
        self.effects.append(effect)

    def shake(self, pos: Point | None, strength: float) -> None:
        self.shake_started = time.monotonic()
        self.shake_strength = max(self.shake_strength, max(0.0, min(1.2, strength)))

    # ----------------------------------------------------------------- draw
    def update(self) -> None:
        now = time.monotonic()
        self.effects = [e for e in self.effects if not e.done]
        self.shake_strength *= 0.90
        if self.flash_strength > 0:
            self.flash_strength *= 0.86
        if now - self.flash_started > 0.35:
            self.flash_strength = 0.0

    def shake_offset(self) -> tuple[int, int]:
        if self.shake_strength <= 0.02:
            return (0, 0)
        t = time.monotonic() - self.shake_started
        envelope = max(0.0, 1.0 - t / max(0.05, self.shake_duration))
        dx = int(round(math.sin(t * 91.0) * self.shake_strength * 2.2 * envelope))
        dy = int(round(math.cos(t * 73.0) * self.shake_strength * 1.2 * envelope))
        return dx, dy

    def screen_flash(self) -> tuple[str, float]:
        if self.flash_strength <= 0.005:
            return self.flash_color, 0.0
        return self.flash_color, self.flash_strength

    def cell_overlays(self) -> dict[tuple[int, int], tuple[str, str]]:
        """Map-coordinate glyph overlays, drawn above entities."""
        out: dict[tuple[int, int], tuple[str, str]] = {}
        now = time.monotonic()
        for effect in self.effects:
            p = effect.progress
            if effect.kind == "projectile" and effect.path:
                idx = min(len(effect.path) - 1, int(p * len(effect.path)))
                for trail in range(4):
                    j = idx - trail
                    if 0 <= j < len(effect.path):
                        point = effect.path[j]
                        alpha = (1.0 - trail / 4.0) * (1.0 - 0.45 * p)
                        out[(point.x, point.y)] = (
                            effect.glyph if trail == 0 else "·",
                            shade(effect.color, max(0.18, alpha)),
                        )
            elif effect.kind in {"burst", "spell", "death"} and effect.pos:
                radius = max(1, effect.radius)
                ring = max(1, int(round(1 + (radius - 1) * p)))
                for dx in range(-ring, ring + 1):
                    for dy in range(-ring, ring + 1):
                        cheb = max(abs(dx), abs(dy))
                        if cheb != ring:
                            continue
                        alpha = (1.0 - p) * (1.0 if radius <= 1 else 0.85)
                        glyph = effect.glyph if (dx == 0 or dy == 0) else "·"
                        out[(effect.pos.x + dx, effect.pos.y + dy)] = (
                            glyph, shade(effect.color, max(0.12, alpha)))
                if p < 0.45 and effect.pos:
                    out[(effect.pos.x, effect.pos.y)] = (
                        "✹" if effect.kind == "death" else "◉",
                        pulse(effect.color, p * 4))
            elif effect.kind == "beam" and effect.path:
                alpha = (1.0 - p) * 0.95
                for j, point in enumerate(effect.path):
                    out[(point.x, point.y)] = (
                        effect.glyph if j < 12 else "·",
                        shade(effect.color, max(0.10, alpha)))
            elif effect.kind == "float" and effect.pos:
                # Floats are rendered as strings by :meth:`floats`; draw a tiny
                # sparkle so even a blank tile gets feedback.
                out[(effect.pos.x, effect.pos.y)] = ("·", shade(effect.color, 0.3 * (1.0 - p)))
        return out

    def floats(self) -> list[tuple[int, int, str, str]]:
        """``(x, y, text, color)`` floats; y rises one row over the effect."""
        out: list[tuple[int, int, str, str]] = []
        for effect in self.effects:
            if effect.kind != "float" or effect.pos is None or not effect.text:
                continue
            p = effect.progress
            out.append((
                effect.pos.x,
                effect.pos.y - int(round(p * 1.8)),
                effect.text,
                shade(effect.color, max(0.30, 1.0 - p * 0.55)),
            ))
        return out
