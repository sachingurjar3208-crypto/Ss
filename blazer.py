"""IN FORM boost ("Blazer"): a batter who is in great form in real cricket gets a boost for a few days.

It belongs to the CARD, so every user who owns the card has it. That the boost exists is announced to all players;
which cards carry it is shown nowhere. The owner sets it with `rcblazer` (owner_tools_cog.py).

An over he bats through is worth about 18 runs, and he gets out in about 7 of 100 overs. Safe shots stay safe shots:
Defend and Push never turn into sixes, they are only harder to get him out with.
"""
from __future__ import annotations

import random
import time

import economy

DAYS = 7
MAX_DAYS = 30
FIRST_TOURNAMENT = 8          # tournaments before this one started without the boost, so they stay without it
OUT = 0.012                   # chance to get out per ball (about 7% an over)
RUNS = {"0": 12, "1": 22, "2": 13, "4": 28, "6": 25}      # about 3 a ball
PUSH = {"0": 18, "1": 47, "2": 24, "4": 11}
_REFRESH = 30.0
_cache: list = [0.0, {}]      # read time, {playername_key: ends at}


def _table(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS form_boost (player_key TEXT PRIMARY KEY, until REAL NOT NULL)")


def active() -> dict[str, float]:
    """{playername_key: ends at} of the cards that have the boost now."""
    now = time.time()
    if now - _cache[0] > _REFRESH:
        with economy._tx() as conn:
            _table(conn)
            conn.execute("DELETE FROM form_boost WHERE until <= ?", (now,))
            _cache[1] = {r[0]: float(r[1]) for r in conn.execute("SELECT player_key, until FROM form_boost")}
        _cache[0] = now
    return {k: u for k, u in _cache[1].items() if u > now}


def give(player_key: str, days: int = DAYS) -> float:
    until = time.time() + max(1, min(MAX_DAYS, int(days))) * 86400
    with economy._tx() as conn:
        _table(conn)
        conn.execute("INSERT OR REPLACE INTO form_boost VALUES (?, ?)", (player_key, until))
    _cache[0] = 0.0
    return until


def take(player_key: str) -> bool:
    with economy._tx() as conn:
        _table(conn)
        n = conn.execute("DELETE FROM form_boost WHERE player_key = ?", (player_key,)).rowcount
    _cache[0] = 0.0
    return bool(n)


def ball(game, striker: dict, outcome: str, intent: str | None, defend: bool) -> str:
    """The result of this ball when the batter has the boost (otherwise unchanged). Never raises."""
    try:
        t = game.__dict__.get("tournament")
        if t and int(t.get("tid", 0)) < FIRST_TOURNAMENT:
            return outcome
        if str(striker.get("name") or "").strip().lower() not in active():
            return outcome
        if outcome in ("Wd", "NB", "NB+1"):
            return outcome
        if random.random() < OUT:
            return "W"
        if defend:
            return "0" if outcome == "W" else outcome
        table = PUSH if intent == "Push" else RUNS
        return random.choices(list(table), list(table.values()))[0]
    except Exception as e:
        print(f"[form boost] skipped: {type(e).__name__}: {e}")
        return outcome
