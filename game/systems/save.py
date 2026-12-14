"""Save/load with pickle, atomic writes, and a single save slot."""
from __future__ import annotations

import os
import pickle
import tempfile
from pathlib import Path

from game.core.state import GameState

SAVE_VERSION = 1


def save_dir() -> Path:
    d = os.environ.get("NEON_DEPTHS_SAVE_DIR")
    path = Path(d) if d else Path("saves")
    path.mkdir(parents=True, exist_ok=True)
    return path


def save_path() -> Path:
    return save_dir() / "savegame.pkl"


def has_save() -> bool:
    return save_path().exists()


def save_game(state: GameState) -> Path:
    state.save_version = SAVE_VERSION
    payload = {
        "version": SAVE_VERSION,
        "state": state,
    }
    target = save_path()
    fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".save-", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            pickle.dump(payload, f, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp_name, target)
    finally:
        try:
            if os.path.exists(tmp_name):
                os.remove(tmp_name)
        except OSError:
            pass
    return target


def load_game(path: Path | None = None) -> GameState | None:
    p = path or save_path()
    if not p.exists():
        return None
    with open(p, "rb") as f:
        payload = pickle.load(f)
    state = payload.get("state") if isinstance(payload, dict) else payload
    if not isinstance(state, GameState):
        return None
    try:
        state.reindex()
    except Exception:
        pass
    try:
        from game.world.fov import compute_fov
        if state.map is not None and state.player is not None:
            compute_fov(state)
    except Exception:
        pass
    return state


def delete_save() -> None:
    p = save_path()
    if p.exists():
        p.unlink()


def finalize_run(state: GameState, meta=None) -> dict:
    """Mark run ended, persist meta/morgue (via meta module if present), remove save."""
    info = {}
    try:
        from game.core import meta as meta_mod
        if meta is not None:
            info = meta_mod.record_run(meta, state)
        else:
            m = meta_mod.load_meta()
            info = meta_mod.record_run(m, state)
            meta_mod.save_meta(m)
    except Exception:
        info = {"ok": False}
    try:
        delete_save()
    except Exception:
        pass
    return info