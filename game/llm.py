"""Optional offline-fallback LLM narrator (OpenAI-compatible)."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any

from game.core.data import CONTENT


@dataclass
class Narrator:
    enabled: bool = False
    _base_url: str = ""
    _api_key: str = ""
    _model: str = ""
    _timeout: int = 8

    @classmethod
    def from_env(cls) -> "Narrator":
        base = os.environ.get("NEON_LLM_BASE_URL", "").strip()
        key = os.environ.get("NEON_LLM_API_KEY", "").strip()
        model = os.environ.get("NEON_LLM_MODEL", "").strip() or "gpt-4o-mini"
        timeout = int(os.environ.get("NEON_LLM_TIMEOUT", "8") or "8")
        enabled = bool(base and key)
        return cls(enabled=enabled, _base_url=base, _api_key=key, _model=model, _timeout=timeout)

    def _fallback(self, kind: str, context: dict | None = None) -> str:
        lore = CONTENT.lore or {}
        context = context or {}
        if kind == "flavor":
            messages = lore.get("flavor_messages") or [
                "The neon gutters hiss behind your eyes. You count your footsteps twice."
            ]
            # pick deterministically-ish by a hash
            idx = hash(json.dumps(context, sort_keys=True, default=str)) % len(messages)
            return str(messages[idx])
        if kind == "boss_intro":
            names = lore.get("boss_intros") or ["Something old notices you."]
            idx = hash(str(context)) % len(names)
            return str(names[idx])
        if kind == "epitaph":
            tomb = lore.get("epitaphs") or ["Lost in the neon dark."]
            idx = hash(str(context)) % len(tomb)
            return str(tomb[idx])
        if kind == "shrine_line":
            return "A shrine accepts the bargain you almost said aloud."
        return "The dark remembers."

    def _call(self, prompt: str) -> str | None:
        if not self.enabled:
            return None
        url = self._base_url.rstrip("/") + "/chat/completions"
        body = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": "You are a terse, neon-noir dungeon narrator. One sentence."},
                {"role": "user", "content": prompt},
            ],
            "max_tokens": 80,
            "temperature": 0.8,
        }
        data = json.dumps(body).encode("utf-8")
        req = urllib.request.Request(url, data=data, method="POST", headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self._api_key}",
        })
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            return (payload.get("choices") or [{}])[0].get("message", {}).get("content")
        except Exception:
            return None

    def flavor(self, kind: str, context: dict | None = None) -> str:
        prompt = f"Write a one-line {kind} line for context: {json.dumps(context or {}, default=str)[:200]}"
        out = self._call(prompt)
        return out.strip() if out else self._fallback(kind, context)

    def boss_intro(self, boss_name: str, biome_name: str = "") -> str:
        return self.flavor("boss_intro", {"boss": boss_name, "biome": biome_name})

    def epitaph(self, cause: str, depth: int) -> str:
        return self.flavor("epitaph", {"cause": cause, "depth": depth})

    def shrine_line(self) -> str:
        return self.flavor("shrine_line", {})