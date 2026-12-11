"""Tiered achievements (rcachievements / rcshowcase).

Ladders: every stat has 5 levels, named like the ranked tiers:
    1 Bronze · 2 Silver · 3 Gold · 4 Platinum · 5 Legendary
Specials: one level only (shown with the Ruby badge).

Everything is worked out from data the bot already keeps:
    card_career_personal (economy.db)  runs, wickets, 50s, 100s, sixes, five-fers, maidens, ducks
    match_participants   (cards.db)    matches, wins, longest win streak (ties are not stored)
    ranked_players / ranked_history    Ruby tier, season global No. 1, perfect season
    tourney                            tournament champion

Reached levels are saved in `achievements` (economy.db) and never go down, so a
monthly ranked reset or selling a card can't take an achievement away.
Nothing here talks to Discord. Every check is wrapped: one broken source = 0, never an error.
"""
from __future__ import annotations

import json
import sqlite3
import time

import economy

LEVEL_NAMES = ["", "Bronze", "Silver", "Gold", "Platinum", "Legendary"]

# (id, name, unit, thresholds for levels 1..5)
LADDERS = [
    ("runs",      "Run Machine",     "runs",       (1_000, 5_000, 15_000, 35_000, 75_000)),
    ("wickets",   "Wicket Hunter",   "wickets",    (100, 500, 1_500, 3_500, 7_500)),
    ("hundreds",  "Century Maker",   "centuries",  (1, 5, 15, 40, 100)),
    ("fifties",   "Fifty Factory",   "fifties",    (5, 25, 75, 200, 500)),
    ("sixes",     "Six Hitter",      "sixes",      (100, 500, 1_500, 4_000, 10_000)),
    ("five_fers", "Five-Fer Hero",   "five-fers",  (1, 3, 10, 25, 50)),
    ("maidens",   "Maiden Master",   "maidens",    (10, 50, 150, 400, 1_000)),
    ("wins",      "Winner",          "wins",       (25, 100, 300, 750, 1_500)),
    ("streak",    "Unstoppable",     "wins in a row", (5, 10, 15, 20, 30)),
    ("matches",   "Veteran",         "matches",    (50, 250, 750, 1_500, 3_000)),
]

# (id, name, how to get it, badge)
SPECIALS = [
    ("ruby_elite",   "Ruby Elite",          "Reach Ruby tier in ranked",                    "ruby"),
    ("global1",      "Global No. 1",        "Finish a ranked season at global rank 1",      "ruby"),
    ("champion",     "Tournament Champion", "Win a tournament",                             "ruby"),
    ("perfect",      "Perfect Season",      "20+ ranked matches in a season, 80%+ wins",    "ruby"),
]

LADDER_BY_ID = {a[0]: a for a in LADDERS}
SPECIAL_BY_ID = {s[0]: s for s in SPECIALS}
ALL_IDS = [a[0] for a in LADDERS] + [s[0] for s in SPECIALS]
MAX_SCORE = 5 * len(LADDERS) + len(SPECIALS)
SHOWCASE_MAX = 3


def name_of(aid: str) -> str:
    if aid in LADDER_BY_ID:
        return LADDER_BY_ID[aid][1]
    return SPECIAL_BY_ID[aid][1] if aid in SPECIAL_BY_ID else aid


def badge_of(aid: str, level: int) -> str:
    """Badge file name (without .png) for an achievement at a level."""
    if aid in SPECIAL_BY_ID:
        return SPECIAL_BY_ID[aid][3]
    return LEVEL_NAMES[max(1, min(5, level))].lower()


def emoji_of(aid: str, level: int) -> str:
    """The uploaded rank badge emoji that matches the badge."""
    try:
        import ranked
        return ranked.tier_emoji(badge_of(aid, level).title())
    except Exception:
        return "🏅"


def label_of(aid: str, level: int) -> str:
    """'Run Machine (Gold)' for ladders, the plain name for specials."""
    if aid in LADDER_BY_ID:
        return f"{name_of(aid)} ({LEVEL_NAMES[level]})"
    return name_of(aid)


# ── storage ──────────────────────────────────────────────────────────────────
def _ensure(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS achievements ("
        "user_id INTEGER NOT NULL, aid TEXT NOT NULL, level INTEGER NOT NULL, ts REAL NOT NULL, "
        "PRIMARY KEY (user_id, aid))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS achievement_showcase (user_id INTEGER PRIMARY KEY, aids TEXT NOT NULL)"
    )


def _saved_levels(conn, uid: int) -> dict[str, int]:
    return {r[0]: int(r[1]) for r in conn.execute(
        "SELECT aid, level FROM achievements WHERE user_id = ?", (uid,))}


# ── reading stats ────────────────────────────────────────────────────────────
def _career_totals(conn, uid: int) -> dict[str, int]:
    out = dict.fromkeys(("runs", "wickets", "hundreds", "fifties", "sixes", "five_fers", "maidens", "ducks"), 0)
    try:
        r = conn.execute(
            "SELECT SUM(runs), SUM(wickets), SUM(hundreds), SUM(fifties), SUM(sixes), "
            "SUM(five_fers), SUM(maidens), SUM(ducks) FROM card_career_personal WHERE user_id = ?",
            (str(uid),)).fetchone()
        for k, v in zip(out, r or ()):
            out[k] = int(v or 0)
    except Exception:
        pass
    return out


def _match_totals(uid: int) -> tuple[int, int, int]:
    """(matches, wins, longest win streak) from match_participants."""
    try:
        import match_records
        c = match_records._conn()
        try:
            rows = c.execute("SELECT won FROM match_participants WHERE user_id = ? ORDER BY played_at",
                             (str(uid),)).fetchall()
        finally:
            c.close()
    except Exception:
        return 0, 0, 0
    best = cur = wins = 0
    for (won,) in rows:
        if won:
            wins += 1
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return len(rows), wins, best


def _special_checks(conn, uid: int, ducks: int) -> dict[str, bool]:
    got = dict.fromkeys(SPECIAL_BY_ID, False)
    try:
        r = conn.execute("SELECT stars, played, wins FROM ranked_players WHERE user_id = ?", (uid,)).fetchone()
        if r and int(r[0] or 0) >= 200:
            got["ruby_elite"] = True
        if r and int(r[1] or 0) >= 20 and int(r[2] or 0) * 100 >= 80 * int(r[1]):
            got["perfect"] = True
    except Exception:
        pass
    try:
        if conn.execute("SELECT 1 FROM ranked_history WHERE user_id = ? AND tier = 'Ruby' LIMIT 1", (uid,)).fetchone():
            got["ruby_elite"] = True
        if conn.execute(
                "SELECT 1 FROM ranked_history h WHERE h.user_id = ? AND h.stars > 0 AND "
                "NOT EXISTS (SELECT 1 FROM ranked_history h2 WHERE h2.season = h.season AND h2.stars > h.stars) "
                "LIMIT 1", (uid,)).fetchone():
            got["global1"] = True
    except Exception:
        pass
    try:
        for (rj,) in conn.execute("SELECT result_json FROM tourney WHERE status = 'done'"):
            try:
                if int(json.loads(rj or "{}").get("1", 0)) == uid:
                    got["champion"] = True
                    break
            except Exception:
                continue
    except Exception:
        pass
    return got


def level_for(aid: str, value: int) -> int:
    lvl = 0
    for i, need in enumerate(LADDER_BY_ID[aid][3], start=1):
        if value >= need:
            lvl = i
    return lvl


# ── public ───────────────────────────────────────────────────────────────────
def sync(user_id) -> tuple[list[dict], list[tuple[str, int]]]:
    """Work out every achievement for a user, save any new level, and return
    (rows for display, [(aid, new_level), ...] newly reached this call).

    Row: {id, name, special, level, value, next (threshold or None), prev, desc, badge}
    """
    uid = int(user_id)
    try:
        import ranked
        ranked.rollover_if_needed()          # season changes write, so do it before reading
    except Exception:
        pass
    # 1) read everything (no write lock held while reading other databases)
    conn = economy._conn()
    try:
        _ensure(conn)
        saved = _saved_levels(conn, uid)
        car = _career_totals(conn, uid)
        specials = _special_checks(conn, uid, car["ducks"])
    finally:
        conn.close()
    matches, wins, streak = _match_totals(uid)
    values = dict(car, matches=matches, wins=wins, streak=streak)

    rows, fresh = [], []
    for aid, name, unit, steps in LADDERS:
        val = values.get(aid, 0)
        lvl = max(level_for(aid, val), saved.get(aid, 0))
        if lvl > saved.get(aid, 0):
            fresh.append((aid, lvl))
        rows.append({
            "id": aid, "name": name, "special": False, "level": lvl, "value": val, "unit": unit,
            "next": steps[lvl] if lvl < 5 else None, "prev": steps[lvl - 1] if lvl else 0,
            "desc": None, "badge": badge_of(aid, lvl),
        })
    for aid, name, desc, badge in SPECIALS:
        lvl = 1 if (specials.get(aid) or saved.get(aid, 0)) else 0
        if lvl and not saved.get(aid):
            fresh.append((aid, 1))
        rows.append({"id": aid, "name": name, "special": True, "level": lvl, "value": None, "unit": "",
                     "next": None, "prev": 0, "desc": desc, "badge": badge})

    # 2) save only what is new, in one short transaction. A level never goes down.
    if fresh:
        now = time.time()
        with economy._tx() as c:
            _ensure(c)
            for aid, lvl in fresh:
                c.execute(
                    "INSERT INTO achievements (user_id, aid, level, ts) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(user_id, aid) DO UPDATE SET level = excluded.level, ts = excluded.ts "
                    "WHERE excluded.level > achievements.level", (uid, aid, lvl, now))
    return rows, fresh


def score(rows: list[dict]) -> int:
    return sum(r["level"] for r in rows)


def get_showcase(user_id) -> list[str]:
    try:
        conn = economy._conn()
        try:
            _ensure(conn)
            r = conn.execute("SELECT aids FROM achievement_showcase WHERE user_id = ?", (int(user_id),)).fetchone()
        finally:
            conn.close()
    except Exception:
        return []
    return [a for a in (r[0].split(",") if r else []) if a in LADDER_BY_ID or a in SPECIAL_BY_ID][:SHOWCASE_MAX]


def set_showcase(user_id, aids: list[str]) -> None:
    aids = [a for a in aids if a in LADDER_BY_ID or a in SPECIAL_BY_ID][:SHOWCASE_MAX]
    with economy._tx() as conn:
        _ensure(conn)
        if aids:
            conn.execute("INSERT OR REPLACE INTO achievement_showcase (user_id, aids) VALUES (?, ?)",
                         (int(user_id), ",".join(aids)))
        else:
            conn.execute("DELETE FROM achievement_showcase WHERE user_id = ?", (int(user_id),))


def showcase_items(user_id) -> list[dict]:
    """Showcase for the profile image: [{name, word, badge}], saved levels only (fast)."""
    aids = get_showcase(user_id)
    if not aids:
        return []
    conn = economy._conn()
    try:
        _ensure(conn)
        saved = _saved_levels(conn, int(user_id))
    finally:
        conn.close()
    out = []
    for a in aids:
        lvl = saved.get(a, 0)
        if lvl:
            out.append({"name": name_of(a), "badge": badge_of(a, lvl),
                        "word": "UNLOCKED" if a in SPECIAL_BY_ID else LEVEL_NAMES[lvl].upper()})
    return out


def showcase_line(user_id) -> str | None:
    """'🏅 Showcase: <badge> Run Machine (Gold) · ...' or None. Uses saved levels only (fast)."""
    aids = get_showcase(user_id)
    if not aids:
        return None
    conn = economy._conn()
    try:
        _ensure(conn)
        saved = _saved_levels(conn, int(user_id))
    finally:
        conn.close()
    parts = [f"{emoji_of(a, saved[a])} {label_of(a, saved[a])}" for a in aids if saved.get(a)]
    return ("Showcase: " + " · ".join(parts)) if parts else None
