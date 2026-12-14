"""Passive event messages from the simulation to the presentation layer.

The core never imports UI.  Systems append events; the app drains them and turns
them into animation, sound-less effects, screen shake, and log flourishes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class GameEvent:
    kind: str
    turn: int = 0
    data: dict[str, Any] = field(default_factory=dict)


# Common event kinds emitted by systems (UI should tolerate unknown kinds):
#   message     {text, category}
#   attack      {attacker, target, pos, verb}
#   damage      {pos, amount, element, crit, target}
#   heal        {pos, amount, target}
#   projectile  {path: [(x,y)...], glyph, color, speed}
#   burst       {pos, radius, color, glyph}
#   beam        {path, color}
#   shake       {strength}
#   flash       {color}
#   float       {pos, text, color}
#   status      {pos, status, applied}
#   death       {pos, name, glyph, color}
#   pickup      {item, name}
#   identify    {name, kind}
#   levelup     {level}
#   spell       {name, pos, color}
#   floor       {depth, name, biome}
#   achievement {id, name}
#   notice      {text, category}
#   portal      {pos, color}
#   ambient     {kind, pos}
