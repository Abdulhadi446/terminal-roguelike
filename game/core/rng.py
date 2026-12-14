"""Deterministic, save-friendly RNG.

SplitMix64, implemented in pure Python.  State is a single 64-bit integer, so a
run save is a handful of bytes and replaying from a seed is exact across
platforms and Python versions.

Named streams are derived from the *origin seed*, not the current state, so
systems never perturb each other's sequences.
"""
from __future__ import annotations

import hashlib
from typing import Iterable, Sequence, TypeVar

MASK64 = (1 << 64) - 1
GOLDEN = 0x9E3779B97F4A7C15

T = TypeVar("T")


def seed_from_text(text: str) -> int:
    """Stable 64-bit seed from arbitrary text (sha256 based)."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def daily_seed(date_str: str) -> int:
    """Everyone playing on ``YYYY-MM-DD`` gets this dungeon."""
    return seed_from_text(f"NEON-DEPTHS-DAILY::{date_str}")


def parse_seed(text: str) -> int:
    """Accept an integer seed or hash any other string to a stable seed."""
    text = text.strip()
    if text.lstrip("-").isdigit():
        return int(text) & MASK64
    return seed_from_text(text)


class Rng:
    __slots__ = ("seed", "state", "calls")

    def __init__(self, seed: int = 0):
        self.seed = int(seed) & MASK64
        self.state = self.seed
        self.calls = 0

    # ------------------------------------------------------------------ core
    def next_u64(self) -> int:
        self.state = (self.state + GOLDEN) & MASK64
        z = self.state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & MASK64
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & MASK64
        self.calls += 1
        return (z ^ (z >> 31)) & MASK64

    def random(self) -> float:
        return (self.next_u64() >> 11) * (1.0 / 9007199254740992.0)

    def randint(self, a: int, b: int) -> int:
        if b < a:
            a, b = b, a
        span = b - a + 1
        if span <= 0:
            return a
        # rejection sampling removes modulo bias
        limit = (1 << 64) - ((1 << 64) % span)
        while True:
            n = self.next_u64()
            if n < limit:
                return a + (n % span)

    def chance(self, probability: float) -> bool:
        return self.random() < probability

    def choice(self, seq: Sequence[T]) -> T:
        if not seq:
            raise ValueError("choice from empty sequence")
        return seq[self.randint(0, len(seq) - 1)]

    def choose(self, seq: Sequence[T]) -> T:
        return self.choice(seq)

    def weighted(self, pairs: Sequence[tuple[T, float]]) -> T:
        """Pick from (value, weight) pairs."""
        total = sum(max(0.0, w) for _, w in pairs)
        if total <= 0:
            return self.choice([v for v, _ in pairs])
        roll = self.random() * total
        acc = 0.0
        last = pairs[0][0]
        for value, weight in pairs:
            last = value
            w = max(0.0, weight)
            acc += w
            if roll < acc:
                return value
        return last

    def shuffle(self, seq: list[T]) -> None:
        for i in range(len(seq) - 1, 0, -1):
            j = self.randint(0, i)
            seq[i], seq[j] = seq[j], seq[i]

    def sample(self, seq: Sequence[T], k: int) -> list[T]:
        pool = list(seq)
        k = min(k, len(pool))
        for i in range(k):
            j = self.randint(i, len(pool) - 1)
            pool[i], pool[j] = pool[j], pool[i]
        return pool[:k]

    def randrange(self, start: int, stop: int) -> int:
        if stop <= start:
            return start
        return self.randint(start, stop - 1)

    def uniform(self, a: float, b: float) -> float:
        return a + (b - a) * self.random()

    # -------------------------------------------------------------- streams
    def derive(self, *parts: object) -> "Rng":
        """Independent stream keyed by origin seed + labels (does not advance)."""
        label = "::".join(str(x) for x in parts)
        return Rng(seed_from_text(f"{self.seed}:{label}"))

    @property
    def stream_rng(self) -> "Rng":
        return Rng(self.state)

    # ---------------------------------------------------------- persistence
    def to_dict(self) -> dict:
        return {"seed": self.seed, "state": self.state, "calls": self.calls}

    @classmethod
    def from_dict(cls, data: dict) -> "Rng":
        r = cls(int(data["seed"]))
        r.state = int(data["state"]) & MASK64
        r.calls = int(data.get("calls", 0))
        return r

    def __getstate__(self):
        return (self.seed, self.state, self.calls)

    def __setstate__(self, state):
        self.seed, self.state, self.calls = state

    def __repr__(self) -> str:  # pragma: no cover
        return f"Rng(seed={self.seed:#x}, state={self.state:#x})"
