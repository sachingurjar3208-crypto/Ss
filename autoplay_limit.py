"""Daily limit for rcautoplay in RANKED matches (normal matches stay unlimited).
One use = one ranked match where the player switched autoplay on (switching it off and on
again in the same match costs nothing extra). The day resets at midnight India time."""
from __future__ import annotations

import time

import economy

RANKED_AUTOPLAY_PER_DAY = 5      # ranked matches a day with autoplay (0 = unlimited). The owner changes it live with rcautolimit


def _day() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(time.time() + 5.5 * 3600))   # IST date


def _ensure(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS autoplay_daily (user_id INTEGER NOT NULL, day TEXT NOT NULL, "
                 "used INTEGER NOT NULL, PRIMARY KEY (user_id, day))")


def _settings(conn) -> dict[int, int]:
    """{user_id: limit}, 0 = everyone. 0 as a limit = unlimited."""
    conn.execute("CREATE TABLE IF NOT EXISTS autoplay_limits (user_id INTEGER PRIMARY KEY, per_day INTEGER NOT NULL)")
    return {int(r[0]): int(r[1]) for r in conn.execute("SELECT user_id, per_day FROM autoplay_limits")}


def _limit(conn, user_id: int) -> int:
    s = _settings(conn)
    return s.get(int(user_id), s.get(0, RANKED_AUTOPLAY_PER_DAY))


def limit_for(user_id: int = 0) -> int:
    """Ranked autoplay matches a day for this user (0 = unlimited). user_id 0 = the limit for everyone."""
    with economy._tx() as conn:
        return _limit(conn, user_id)


def set_limit(per_day: int | None, user_id: int = 0) -> None:
    """per_day 0 = no limit, None = back to normal (a user: the limit for everyone, everyone: the default)."""
    with economy._tx() as conn:
        _settings(conn)
        if per_day is None:
            conn.execute("DELETE FROM autoplay_limits WHERE user_id = ?", (int(user_id),))
        else:
            conn.execute("INSERT OR REPLACE INTO autoplay_limits VALUES (?, ?)", (int(user_id), max(0, int(per_day))))


def own_limits() -> dict[int, int]:
    """Users with a limit of their own."""
    with economy._tx() as conn:
        return {u: n for u, n in _settings(conn).items() if u}


def used_today(user_id: int) -> int:
    with economy._tx() as conn:
        _ensure(conn)
        r = conn.execute("SELECT used FROM autoplay_daily WHERE user_id = ? AND day = ?",
                         (int(user_id), _day())).fetchone()
    return int(r[0]) if r else 0


def try_use(user_id: int) -> tuple[bool, int]:
    """Take one ranked use. (ok, uses left after this). Unlimited: (True, -1)."""
    day = _day()
    with economy._tx() as conn:
        _ensure(conn)
        limit = _limit(conn, user_id)
        if limit <= 0:
            return True, -1
        r = conn.execute("SELECT used FROM autoplay_daily WHERE user_id = ? AND day = ?",
                         (int(user_id), day)).fetchone()
        used = int(r[0]) if r else 0
        if used >= limit:
            return False, 0
        conn.execute("INSERT INTO autoplay_daily (user_id, day, used) VALUES (?, ?, 1) "
                     "ON CONFLICT(user_id, day) DO UPDATE SET used = used + 1", (int(user_id), day))
    return True, limit - used - 1
