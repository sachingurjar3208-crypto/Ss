"""Hall of Fame: the No. 1 player of every finished ranked season (`rchall`).

Seasons that ended before this existed come from ranked_history (stars and tier only).
From now on ranked._settle_season also saves the champion's record and his playing XI in hall_of_fame.
"""
from __future__ import annotations

import json
import re
import time

import economy

_DDL = ("CREATE TABLE IF NOT EXISTS hall_of_fame ("
        "season TEXT PRIMARY KEY, user_id INTEGER NOT NULL, stars INTEGER NOT NULL, tier TEXT NOT NULL, "
        "wins INTEGER, losses INTEGER, xi TEXT NOT NULL DEFAULT '[]', team_name TEXT NOT NULL DEFAULT '', "
        "captain_key TEXT, ts REAL NOT NULL)")


def record(conn, season: str, prow, tier: str) -> None:
    """Called while a season is being settled. It must never stop the rewards, so every error is swallowed."""
    try:
        conn.execute("SAVEPOINT hall")
        try:
            uid = int(prow["user_id"])
            conn.execute(_DDL)
            xi = [r["player_key"] for r in conn.execute("SELECT player_key FROM xi WHERE user_id = ? ORDER BY slot", (uid,))]
            u = conn.execute("SELECT team_name, captain_key FROM users WHERE user_id = ?", (uid,)).fetchone()
            conn.execute("INSERT OR REPLACE INTO hall_of_fame VALUES (?,?,?,?,?,?,?,?,?,?)",
                         (season, uid, int(prow["stars"]), tier, int(prow["wins"]), int(prow["losses"]),
                          json.dumps(xi), u["team_name"] or "", u["captain_key"], time.time()))
        except Exception:
            conn.execute("ROLLBACK TO hall")
            raise
        finally:
            conn.execute("RELEASE hall")
    except Exception as e:
        print(f"[hall] could not save the champion of {season}: {e}")


def champions() -> list[dict]:
    """Every finished season's No. 1, newest first."""
    conn = economy._conn()
    try:
        has = {r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE name IN ('ranked_history', 'hall_of_fame')")}
        saved = ({r["season"]: dict(r) for r in conn.execute("SELECT * FROM hall_of_fame")}
                 if "hall_of_fame" in has else {})
        out: dict[str, dict] = {}
        if "ranked_history" in has:
            # rows of one season were written best player first, so on equal stars the lower rowid is the No. 1
            for r in conn.execute("SELECT rowid AS rid, * FROM ranked_history ORDER BY rowid"):
                old = out.get(r["season"])
                if old is None or int(r["stars"]) > old["stars"]:
                    out[r["season"]] = {"season": r["season"], "user_id": int(r["user_id"]), "stars": int(r["stars"]),
                                        "tier": r["tier"], "wins": None, "losses": None, "xi": [],
                                        "team_name": "", "captain_key": None,
                                        "order": old["order"] if old else int(r["rid"])}
        for s, h in saved.items():
            order = out[s]["order"] if s in out else 1 << 60
            out[s] = {**h, "xi": json.loads(h["xi"] or "[]"), "order": order}
        return sorted(out.values(), key=lambda c: c["order"], reverse=True)
    finally:
        conn.close()


def pick(champs: list[dict], text: str | None) -> dict | None:
    """`rchall 1` / `rchall season 1` -> that season; nothing written -> the newest one."""
    if not text:
        return champs[0] if champs else None
    n = re.search(r"\d+", text)
    if not n:
        return None
    for c in champs:
        if re.fullmatch(rf"\D*0*{int(n.group())}", c["season"]):
            return c
    return None
