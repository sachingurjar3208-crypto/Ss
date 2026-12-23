"""Bonus drop: a few strong cards at random times in random servers, then it switches itself off.

Started from the VPS with tools/bonus_spawn.py (no restart needed). The plan lives in bonus_spawns.json;
bonus_spawn_cog.py reads it every 30 seconds, so a restart in the middle loses nothing.
"""
from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path

FILE = Path(__file__).parent / "bonus_spawns.json"
_rng = secrets.SystemRandom()


def load() -> dict | None:
    try:
        return json.loads(FILE.read_text())
    except (OSError, ValueError):
        return None


def save(plan: dict) -> None:
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(plan))
    os.replace(tmp, FILE)


def stop() -> bool:
    try:
        FILE.unlink()
        return True
    except FileNotFoundError:
        return False


def random_times(start: float, seconds: float, n: int) -> list[float]:
    """n random moments inside the window, never bunched together (at least a third of the even gap apart)."""
    gap = seconds / n / 3
    free = seconds - gap * (n - 1)
    return [start + t + i * gap for i, t in enumerate(sorted(_rng.uniform(0, free) for _ in range(n)))]


def new_plan(wait_min: float, hours: float, cards: int, lo: int, hi: int) -> dict:
    start = time.time() + wait_min * 60
    return {"id": f"{int(time.time())}", "start": start, "end": start + hours * 3600, "lo": lo, "hi": hi,
            "times": random_times(start, hours * 3600, cards), "done": []}
