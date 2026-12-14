"""The single mutable object every system operates on.

``GameState`` is deliberately a plain, picklable dataclass-of-dicts.  The UI,
the simulation and the test suite all share it; nothing in here imports the
presentation layer.

Coordinate and identity conventions
-----------------------------------
* The player is entity id 1.  ``next_eid`` allocates upwards from 2.
* Items on the floor, in the inventory and in equipment slots are all the same
  ``Entity`` objects.  Inventory/slot references are entity ids.  An entity
  that is carried has position ``(-1, -1)`` and is not in ``entities_at``.
* ``entities_at`` is a derived index: call :meth:`place` / :meth:`remove` and
  :meth:`reindex` rather than editing positions by hand.  ``move`` does it for
  you.
* ``turn`` counts world ticks (the energy scheduler's clock).  ``player_turns``
  counts accepted player actions.  Use ``turn`` for time limits and cooldowns.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable, Iterator

from game.core.ecs import Entity
from game.core.events import GameEvent
from game.core.geom import Point, PointLike, chebyshev, line_of_sight
from game.core.rng import Rng
from game.world.map import GameMap

CARRY_POS = (-1, -1)


@dataclass
class GameState:
    seed: int
    rng: Rng
    map: GameMap
    width: int = 80
    height: int = 34
    depth: int = 1
    turn: int = 0
    player_turns: int = 0
    player_id: int = 1
    next_eid: int = 2
    entities: dict[int, Entity] = field(default_factory=dict)
    entities_at: dict[tuple[int, int], set[int]] = field(default_factory=dict)
    messages: list[dict[str, Any]] = field(default_factory=list)
    events: list[GameEvent] = field(default_factory=list)
    streams: dict[str, Rng] = field(default_factory=dict)
    run_stats: dict[str, int] = field(default_factory=dict)
    identified_bases: set[str] = field(default_factory=set)
    appearances: dict[str, dict[str, str]] = field(default_factory=dict)
    seen_monsters: set[str] = field(default_factory=set)
    flags: dict[str, Any] = field(default_factory=dict)
    notes: dict[str, Any] = field(default_factory=dict)
    run_id: str = ""
    started_at: str = ""
    run_active: bool = True
    dead: bool = False
    victory: bool = False
    death_cause: str = ""
    death_text: str = ""
    killer_id: int | None = None
    killer_name: str = ""
    config: dict[str, Any] = field(default_factory=dict)

    # ------------------------------------------------------------------ basics
    @property
    def player(self) -> Entity:
        entity = self.entities.get(self.player_id)
        if entity is None:  # pragma: no cover - state corruption
            raise RuntimeError("state has no player entity")
        return entity

    @property
    def player_or_none(self) -> Entity | None:
        return self.entities.get(self.player_id)

    @property
    def game_map(self) -> GameMap:
        return self.map

    @property
    def biome_id(self) -> str:
        return self.map.biome_id

    def entity(self, eid: int | None) -> Entity | None:
        if eid is None:
            return None
        return self.entities.get(int(eid))

    def require_entity(self, eid: int) -> Entity:
        entity = self.entities.get(int(eid))
        if entity is None:
            raise KeyError(f"no entity {eid}")
        return entity

    def new_eid(self) -> int:
        eid = self.next_eid
        self.next_eid += 1
        return eid

    # ------------------------------------------------------------- entity index
    def index(self, entity: Entity) -> None:
        if entity.x < 0 or entity.y < 0:
            return
        if not self.map.in_bounds((entity.x, entity.y)):
            return
        self.entities_at.setdefault((entity.x, entity.y), set()).add(entity.eid)

    def unindex(self, entity: Entity) -> None:
        key = (entity.x, entity.y)
        bucket = self.entities_at.get(key)
        if bucket is not None:
            bucket.discard(entity.eid)
            if not bucket:
                self.entities_at.pop(key, None)

    def add_entity(self, entity: Entity) -> Entity:
        if entity.eid <= 0:
            entity.eid = self.new_eid()
        else:
            self.next_eid = max(self.next_eid, entity.eid + 1)
        self.entities[entity.eid] = entity
        self.index(entity)
        return entity

    def place(self, entity: Entity, pos: PointLike) -> Entity:
        """Move ``entity`` to ``pos`` (or add it if it is new)."""
        self.unindex(entity)
        entity.x, entity.y = int(pos[0]), int(pos[1])
        if entity.eid not in self.entities:
            if entity.eid <= 0:
                entity.eid = self.new_eid()
            self.entities[entity.eid] = entity
            self.next_eid = max(self.next_eid, entity.eid + 1)
        self.index(entity)
        return entity

    def move(self, entity: Entity, pos: PointLike) -> None:
        self.place(entity, pos)

    def remove_entity(self, entity: Entity | int) -> Entity | None:
        if isinstance(entity, int):
            entity = self.entities.get(entity)
        if entity is None:
            return None
        self.unindex(entity)
        self.entities.pop(entity.eid, None)
        return entity

    def stash(self, entity: Entity) -> None:
        """Remove an entity from the floor index because it is now carried."""
        self.unindex(entity)
        entity.x, entity.y = CARRY_POS

    def reindex(self) -> None:
        self.entities_at.clear()
        for entity in self.entities.values():
            self.index(entity)

    def entities_at_point(self, pos: PointLike) -> list[Entity]:
        key = (int(pos[0]), int(pos[1]))
        bucket = self.entities_at.get(key)
        if not bucket:
            return []
        found = [self.entities[eid] for eid in bucket if eid in self.entities]
        found.sort(key=lambda e: (-e.layer, e.eid))
        return found

    def entity_at(self, pos: PointLike, *, blocking: bool | None = None,
                  kind: str | None = None, exclude: Iterable[int] = ()) -> Entity | None:
        skip = set(exclude)
        for entity in self.entities_at_point(pos):
            if entity.eid in skip:
                continue
            if kind is not None and entity.kind != kind:
                continue
            if blocking is True and not (entity.blocks and entity.alive):
                continue
            if blocking is False and entity.blocks and entity.alive:
                continue
            return entity
        return None

    def blocking_at(self, pos: PointLike, exclude: Iterable[int] = ()) -> Entity | None:
        return self.entity_at(pos, blocking=True, exclude=exclude)

    def items_at(self, pos: PointLike) -> list[Entity]:
        return [e for e in self.entities_at_point(pos) if e.kind == "item"]

    def free_at(self, pos: PointLike, *, exclude: Iterable[int] = (),
                allow_liquid: bool = True) -> bool:
        if not self.map.is_walkable(pos):
            return False
        if not allow_liquid and self.map.is_liquid(pos):
            return False
        return self.blocking_at(pos, exclude=exclude) is None

    def find_free_near(self, pos: PointLike, radius: int = 3,
                       *, prefer: PointLike | None = None) -> Point | None:
        """Nearest walkable, unoccupied point around ``pos`` (BFS on the grid)."""
        start = Point(int(pos[0]), int(pos[1]))
        if self.free_at(start):
            return start
        if radius <= 0:
            return None
        frontier: list[Point] = [start]
        seen = {start}
        while frontier:
            nxt: list[Point] = []
            for cur in frontier:
                for nb in cur.neighbors(diagonal=True):
                    if nb in seen or not self.map.in_bounds(nb):
                        continue
                    if chebyshev(nb, start) > radius:
                        continue
                    seen.add(nb)
                    if self.free_at(nb):
                        return nb
                    nxt.append(nb)
            frontier = nxt
        return None

    # ---------------------------------------------------------------- queries
    def monsters(self, *, hostile: bool = True) -> Iterator[Entity]:
        from game.entities.components import AI

        for entity in self.entities.values():
            if entity.kind != "monster" or not entity.alive:
                continue
            ai = entity.get("AI")
            if hostile and isinstance(ai, AI) and ai.friendly:
                continue
            yield entity

    def items(self) -> Iterator[Entity]:
        for entity in self.entities.values():
            if entity.kind == "item":
                yield entity

    def features(self) -> Iterator[Entity]:
        for entity in self.entities.values():
            if entity.kind in ("feature", "trap"):
                yield entity

    def monsters_within(self, pos: PointLike, radius: int,
                        *, hostile: bool = True) -> list[Entity]:
        return [m for m in self.monsters(hostile=hostile)
                if chebyshev(m.pos, pos) <= radius]

    def nearest_monster(self, pos: PointLike, radius: int = 99,
                        *, hostile: bool = True) -> Entity | None:
        best = None
        best_d = radius + 1
        for monster in self.monsters(hostile=hostile):
            d = chebyshev(monster.pos, pos)
            if d < best_d:
                best, best_d = monster, d
        return best

    def hostile_to_player(self, entity: Entity) -> bool:
        if entity.kind != "monster" or not entity.alive:
            return False
        ai = entity.get("AI")
        return not (ai is not None and getattr(ai, "friendly", False))

    def in_view(self, pos: PointLike) -> bool:
        return self.map.is_visible(pos)

    def los(self, a: PointLike, b: PointLike) -> bool:
        """AI/sight line of sight (walls block, entities do not)."""
        return line_of_sight(a, b, self.map.is_transparent)

    def can_see(self, a: PointLike, b: PointLike, radius: int = 99) -> bool:
        return chebyshev(a, b) <= radius and self.los(a, b)

    def is_player_tile(self, pos: PointLike) -> bool:
        return self.player.x == int(pos[0]) and self.player.y == int(pos[1])

    def boss_entity(self) -> Entity | None:
        for entity in self.entities.values():
            if entity.kind == "monster" and entity.alive and entity.get("Boss") is not None:
                return entity
        return None

    # ------------------------------------------------------------------ events
    def emit(self, kind: str, **data: Any) -> GameEvent:
        event = GameEvent(kind, self.turn, dict(data))
        self.events.append(event)
        return event

    def log(self, text: str, color: str = "#c8c8c8", *, count: bool = True) -> None:
        if not text:
            return
        if count and self.messages and self.messages[-1].get("text") == text:
            self.messages[-1]["count"] = int(self.messages[-1].get("count", 1)) + 1
            if len(self.messages) > 400:
                del self.messages[:-400]
            return
        entry = {"text": text, "color": color, "turn": self.turn, "count": 1}
        self.messages.append(entry)
        if len(self.messages) > 400:
            del self.messages[:-400]
        self.emit("message", text=text, color=color)

    def notice(self, text: str, category: str = "notice") -> None:
        self.log(text, "#ffd166")
        self.emit("notice", text=text, category=category)

    def drain_events(self) -> list[GameEvent]:
        events = self.events
        self.events = []
        return events

    def take_messages(self) -> list[dict[str, Any]]:
        messages = self.messages
        self.messages = []
        return messages

    # -------------------------------------------------------------------- rng
    def stream(self, label: str, *, reset: bool = False) -> Rng:
        """Stable named RNG stream, seeded from the run's origin seed.

        Streams are independent of player actions and of floor order, which
        makes ``--seed`` reproducibility and daily runs meaningful.
        """
        if reset or label not in self.streams:
            self.streams[label] = self.rng.derive("stream", label)
        return self.streams[label]

    def floor_stream(self, purpose: str, depth: int | None = None) -> Rng:
        return self.stream(f"{purpose}:{self.depth if depth is None else depth}")

    # ------------------------------------------------------------------- stats
    def bump(self, key: str, amount: int = 1) -> int:
        self.run_stats[key] = int(self.run_stats.get(key, 0)) + int(amount)
        return self.run_stats[key]

    def record_kill(self, monster: Entity) -> None:
        info = monster.get("MonsterInfo")
        player = self.player.get("Player")
        if player is not None:
            player.kills += 1
        if info is not None:
            self.seen_monsters.add(info.def_id)
            if info.boss:
                self.run_stats["boss_kills"] = self.run_stats.get("boss_kills", 0) + 1
        self.bump("kills")

    # -------------------------------------------------------------- game over
    def game_over(self, cause: str = "unknown", text: str = "",
                  killer: Entity | None = None) -> None:
        if self.dead or self.victory:
            return
        self.dead = True
        self.run_active = False
        self.death_cause = cause
        if killer is not None:
            self.killer_id = killer.eid
            self.killer_name = killer.name
        if not text:
            from game.core.data import CONTENT
            causes = (CONTENT.lore or {}).get("death_causes", {})
            text = causes.get(cause, "The dark kept what it was owed.")
        self.death_text = text
        self.emit("death", pos=(self.player.x, self.player.y), name=self.player.name,
                  cause=cause, text=text)
        self.log(text, "#ff5f5f")

    def win(self) -> None:
        if self.dead or self.victory:
            return
        self.victory = True
        self.run_active = False
        self.emit("victory", depth=self.depth, turn=self.turn)
        self.log("The Hollow Crown breaks. You climb toward dawn.", "#ffe66d")

    # ------------------------------------------------------------------ misc
    def appearance_for(self, category: str, base_id: str) -> str:
        table = self.appearances.get(category) or {}
        return table.get(base_id, "")

    def is_identified(self, base_id: str) -> bool:
        return base_id in self.identified_bases

    def identify_base(self, base_id: str) -> bool:
        if base_id in self.identified_bases:
            return False
        self.identified_bases.add(base_id)
        self.bump("identified")
        return True

    def floor_name(self) -> str:
        try:
            from game.core.data import CONTENT
            return CONTENT.floor_name(self.depth)
        except Exception:  # pragma: no cover - content should always load
            return f"Depth {self.depth}"

    def summary(self) -> str:  # pragma: no cover - debugging aid
        player = self.player_or_none
        hp = "?"
        if player is not None:
            stats = player.get("Stats")
            hp = f"{stats.hp}/{stats.max_hp}" if stats else "?"
        return (f"depth={self.depth} turn={self.turn} hp={hp} "
                f"entities={len(self.entities)} biome={self.biome_id}")


__all__ = ["GameState", "CARRY_POS"]
