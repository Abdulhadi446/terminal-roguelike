"""Persistent meta: achievements, runs, leaderboard, settings (JSON)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass
class MetaState:
    version: int = 1
    achievements: dict[str, str] = field(default_factory=dict)  # id -> ISO timestamp
    points: int = 0
    unlocked: list[str] = field(default_factory=list)  # class ids
    runs: list[dict] = field(default_factory=list)
    wins: int = 0
    best_depth: int = 0
    total_kills: int = 0
    history: list[dict] = field(default_factory=list)
    leaderboard: list[dict] = field(default_factory=list)
    daily: dict[str, Any] = field(default_factory=dict)
    discovered: dict[str, Any] = field(default_factory=dict)
    settings: dict[str, Any] = field(default_factory=dict)


def _meta_dir() -> Path:
    from game.systems.save import save_dir
    return save_dir()


def meta_path() -> Path:
    return _meta_dir() / "meta.json"


def load_meta() -> MetaState:
    p = meta_path()
    if not p.exists():
        return MetaState()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        m = MetaState()
        for k, v in data.items():
            if hasattr(m, k):
                setattr(m, k, v)
        return m
    except Exception:
        return MetaState()


def save_meta(meta: MetaState) -> Path:
    p = meta_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(meta), indent=2, ensure_ascii=True), encoding="utf-8")
    return p


def check_achievements(meta: MetaState, state, reason: str = "run") -> list[str]:
    """Simple achievement checks; returns newly unlocked ids."""
    from game.core.data import CONTENT
    gained: list[str] = []
    now = datetime.now(timezone.utc).isoformat()
    defs = CONTENT.achievements or []
    for ach in defs:
        aid = str(ach.get("id"))
        if not aid or aid in meta.achievements:
            continue
        kind = str(ach.get("kind", ""))
        cond = ach.get("condition", {}) or {}
        ok = False
        pc = state.player.get("Player") if state.player else None
        if kind == "depth" and pc is not None:
            ok = pc.deepest >= int(cond.get("depth", 999))
        elif kind == "kills":
            ok = meta.total_kills >= int(cond.get("kills", 999999))
        elif kind == "win":
            ok = reason == "win" or state.victory
        if ok:
            meta.achievements[aid] = now
            gained.append(aid)
            meta.points += int(ach.get("points", 1))
    return gained


def record_run(meta: MetaState, state) -> dict:
    run_id = hex(state.seed)
    pc = state.player.get("Player") if state.player else None
    entry = {
        "run_id": run_id,
        "seed": state.seed,
        "class_id": getattr(pc, "class_id", ""),
        "depth": state.depth,
        "victory": bool(state.victory),
        "killed_by": state.killed_by,
        "turns": state.turn,
        "time": datetime.now(timezone.utc).isoformat(),
    }
    if not any(r.get("run_id") == run_id for r in meta.runs):
        meta.runs.append(entry)
        meta.history.append(entry)
        meta.best_depth = max(meta.best_depth, int(entry["depth"]))
        meta.total_kills += int(state.kills_this_run)
        if state.victory:
            meta.wins += 1
        check_achievements(meta, state, "win" if state.victory else "run")
        # Leaderboard: score = depth*1000 + kills
        score = int(entry["depth"]) * 1000 + int(state.kills_this_run)
        meta.leaderboard.append({
            "run_id": run_id,
            "class_id": entry["class_id"],
            "score": score,
            "depth": entry["depth"],
            "victory": entry["victory"],
            "time": entry["time"],
        })
        meta.leaderboard.sort(key=lambda x: x.get("score", 0), reverse=True)
        meta.leaderboard = meta.leaderboard[:50]
    return entry


def unlock_class(meta: MetaState, class_id: str) -> None:
    if class_id not in meta.unlocked:
        meta.unlocked.append(class_id)


def morgue_text(state) -> str:
    pc = state.player.get("Player") if state.player else None
    lines = [
        "NEON DEPTHS — MORGUE",
        f"Run: {hex(state.seed)}",
        f"Class: {getattr(pc, 'class_id', '?')}  Level: {getattr(pc, 'level', '?')}",
        f"Depth: {state.depth}  Turns: {state.turn}  Kills: {state.kills_this_run}",
        f"Killed by: {state.killed_by or 'unknown'}",
        f"Cause: {state.death_cause or 'unknown'}",
    ]
    return "\n".join(lines) + "\n"


def write_morgue(state, path: Path | None = None) -> Path:
    d = _meta_dir()
    morgue_dir = d / "morgue"
    morgue_dir.mkdir(parents=True, exist_ok=True)
    fname = path or (morgue_dir / f"run_{hex(state.seed)}.txt")
    fname.write_text(morgue_text(state), encoding="utf-8")
    return fname