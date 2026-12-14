"""Minimal entity/component container.

Entities are plain dataclasses; behaviour lives in systems.  Components are
typed dataclasses stored in a name-keyed dict (see game.entities.components),
which keeps serialization and iteration simple and explicit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterator

from game.core.geom import Point


@dataclass
class Entity:
    eid: int
    kind: str                 # player | monster | item | feature | trap
    name: str
    glyph: str
    color: str
    x: int = 0
    y: int = 0
    components: dict[str, Any] = field(default_factory=dict)
    tags: set[str] = field(default_factory=set)
    alive: bool = True
    blocks: bool = False      # features/monsters block movement
    layer: int = 1            # render priority within a cell

    @property
    def pos(self) -> Point:
        return Point(self.x, self.y)

    @pos.setter
    def pos(self, value) -> None:
        self.x, self.y = int(value[0]), int(value[1])

    def get(self, name: str, default=None):
        return self.components.get(name, default)

    def __getitem__(self, name: str):
        return self.components[name]

    def __contains__(self, name: str) -> bool:
        return name in self.components

    def add(self, component) -> None:
        self.components[type(component).__name__] = component

    def has(self, *names: str) -> bool:
        return all(n in self.components for n in names)

    def has_tag(self, *tags: str) -> bool:
        return all(t in self.tags for t in tags)

    def distance_to(self, other) -> int:
        if isinstance(other, Entity):
            other = other.pos
        return self.pos.chebyshev(other)

    def __repr__(self) -> str:  # pragma: no cover
        return f"<{self.kind} {self.name!r} #{self.eid} at {self.x},{self.y}>"


def component(entity: Entity, name: str):
    return entity.components.get(name)


def require(entity: Entity, name: str):
    try:
        return entity.components[name]
    except KeyError as exc:  # pragma: no cover - developer error
        raise KeyError(f"{entity.name} is missing component {name}") from exc
