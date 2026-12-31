"""Card Bet: database rules (no Discord code). Screens and commands: bet_cog.py, picture: bet_image.py.

Two players put cards in, a fair 50-50 draw picks one, the winner gets every card of both sides.

ONLY FREE CARDS can be put in: caught from wild spawns, economy.FREE_CARD_SOURCES (claims, vote, ranked, redeem ...)
and giveaway cards that staff marked with rcbetallow. Packs, passes and vouchers can be bought with RCP, and RCP
is sold for real money: a stake that can be bought would make this a money game. So no coins, no RCP and no card
from any other source. `wild_cards` counts how many free copies of a card a player holds:
    + spawn_db.catch, + _grant from a free source, + rcbetallow, + a won bet          - every copy that leaves the squad, - a waiting copy that is sold

Tables (economy.db): wild_cards (user_id, player_key, n), bet_log (one row per finished bet), bet_meta
"""
from __future__ import annotations

import json
import secrets
import time
from datetime import datetime, timedelta, timezone

import economy
import sales

MAX_CARDS = 10           # cards a player can put into one bet
MAX_PER_DAY = 10         # finished bets a player can have in a day (India time)
_rng = secrets.SystemRandom()
_IST = timezone(timedelta(hours=5, minutes=30))


def _ensure(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS wild_cards (user_id INTEGER NOT NULL, player_key TEXT NOT NULL, "
                 "n INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, player_key))")
    conn.execute("CREATE TABLE IF NOT EXISTS bet_log (id INTEGER PRIMARY KEY AUTOINCREMENT, a_id INTEGER NOT NULL, "
                 "b_id INTEGER NOT NULL, winner_id INTEGER NOT NULL, a_cards TEXT NOT NULL, b_cards TEXT NOT NULL, "
                 "ts REAL NOT NULL)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_bet_a ON bet_log (a_id, ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_bet_b ON bet_log (b_id, ts)")
    conn.execute("CREATE TABLE IF NOT EXISTS bet_meta (key TEXT PRIMARY KEY, value TEXT)")


# ── counting caught copies (called inside other modules' transactions, must never break them) ──
def wild_change(conn, uid: int, key: str, delta: int) -> None:
    try:
        if delta > 0:
            _ensure(conn)
            conn.execute("INSERT INTO wild_cards (user_id, player_key, n) VALUES (?, ?, ?) "
                         "ON CONFLICT(user_id, player_key) DO UPDATE SET n = n + excluded.n", (int(uid), key, int(delta)))
        elif delta < 0 and conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'wild_cards'").fetchone():
            conn.execute("UPDATE wild_cards SET n = MAX(0, n + ?) WHERE user_id = ? AND player_key = ?",
                         (int(delta), int(uid), key))
    except Exception as e:
        print(f"[bet] wild card count failed for {uid} {key}: {type(e).__name__}: {e}")


def wild_clear(conn, uid: int) -> None:
    try:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'wild_cards'").fetchone():
            conn.execute("DELETE FROM wild_cards WHERE user_id = ?", (int(uid),))
    except Exception as e:
        print(f"[bet] wild card reset failed for {uid}: {type(e).__name__}: {e}")


def init() -> int:
    """Once: count the cards players caught before this existed (spawn_log), minus copies that left since."""
    with economy._tx() as conn:
        _ensure(conn)
        if conn.execute("SELECT 1 FROM bet_meta WHERE key = 'backfill'").fetchone():
            return 0
        done = 0
        if conn.execute("SELECT 1 FROM sqlite_master WHERE name = 'spawn_log'").fetchone():
            economy._ensure_undo_tables(conn)
            for r in conn.execute("SELECT caught_by AS u, player_key AS k, COUNT(*) AS n, MIN(caught_ts) AS t FROM spawn_log "
                                  "WHERE caught_by IS NOT NULL GROUP BY caught_by, player_key").fetchall():
                gone = conn.execute("SELECT COALESCE(SUM(-delta), 0) AS n FROM card_log WHERE user_id = ? AND player_key = ? "
                                    "AND delta < 0 AND place = 'squad' AND ts >= ?", (r["u"], r["k"], r["t"] or 0)).fetchone()["n"]
                held = economy._own_qty(conn, r["u"], r["k"]) + economy._pending_qty(conn, r["u"], r["k"])
                n = min(int(r["n"]) - int(gone), held)
                if n > 0:
                    conn.execute("INSERT OR REPLACE INTO wild_cards VALUES (?, ?, ?)", (r["u"], r["k"], n))
                    done += n
        conn.execute("INSERT INTO bet_meta VALUES ('backfill', ?)", (str(time.time()),))
        return done


# ── what can be put in ──
def _free(conn, uid: int, key: str) -> int:
    """Copies of a card this player may bet: caught, owned, and the last copy stays if it is in use."""
    if economy.is_myplayer_key(key) or economy._event_disabled(key):
        return 0
    qty = economy._own_qty(conn, uid, key)
    if sales.OPEN:
        w = conn.execute("SELECT n FROM wild_cards WHERE user_id = ? AND player_key = ?", (uid, key)).fetchone()
        free = int(w["n"]) if w else 0
    else:
        free = qty                                     # nothing is sold: every card is a free card
    if free <= 0:
        return 0
    economy._ensure_favourite(conn)
    economy._ensure_impact_subs_table(conn)
    used = any(conn.execute(f"SELECT 1 FROM {t} WHERE user_id = ? AND player_key = ?", (uid, key)).fetchone()
               for t in ("xi", "impact_subs", "profile_favourite"))
    return max(0, min(free, qty - (1 if used else 0)))


def available(user_id: int) -> dict[str, int]:
    """{player_key: copies} this player may put into a bet."""
    uid = int(user_id)
    with economy._tx() as conn:
        _ensure(conn)
        q = "SELECT player_key FROM wild_cards WHERE user_id = ? AND n > 0" if sales.OPEN else "SELECT player_key FROM owned WHERE user_id = ?"
        keys = [r["player_key"] for r in conn.execute(q, (uid,))]
        out = {k: _free(conn, uid, k) for k in keys}
    return {k: n for k, n in out.items() if n > 0}


def _today(conn, uid: int) -> int:
    start = datetime.now(_IST).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    return int(conn.execute("SELECT COUNT(*) AS n FROM bet_log WHERE ts >= ? AND (a_id = ? OR b_id = ?)",
                            (start, uid, uid)).fetchone()["n"])


def problem(user_id: int) -> str | None:
    """Why this player can't start a bet now (None = fine). `{who}` is filled in by the caller."""
    uid = int(user_id)
    if economy.AUCTION_LOCK:
        return "The Live Auction is running. Bets are paused until it ends."
    with economy._tx() as conn:
        _ensure(conn)
        u = conn.execute("SELECT banned FROM users WHERE user_id = ?", (uid,)).fetchone()
        if u is None:
            return "{who} hasn't debuted yet. Use `rcdebut` first."
        if int(u["banned"] or 0):
            return "{who} can't use bets."
        if _today(conn, uid) >= MAX_PER_DAY:
            return f"{{who}} already played {MAX_PER_DAY} bets today. Come back tomorrow."
    return None


# ── the draw ──
@economy._tagged("trade:bet")      # "trade:" keeps it out of a one-sided admin undo
def settle(a_id: int, b_id: int, a_cards: dict[str, int], b_cards: dict[str, int]) -> dict | str:
    """Draw the winner and move every card, all in one transaction. Everything is checked again here, so a
    card that is gone by now cancels the bet and nobody loses anything.
    Returns {"winner": id, "loser": id, "waiting": n} or a text."""
    a, b = int(a_id), int(b_id)
    if a == b:
        return "You can't bet against yourself."
    if economy.AUCTION_LOCK:
        return "The Live Auction is running. Bets are paused until it ends."
    if economy.is_undo_locked(a) or economy.is_undo_locked(b):
        return "One of the accounts is locked right now."
    with economy._tx() as conn:
        _ensure(conn)
        for uid, cards in ((a, a_cards), (b, b_cards)):
            if not 1 <= sum(cards.values()) <= MAX_CARDS or min(cards.values()) < 1:
                return "Both players need 1 to 10 cards in the bet."
            u = conn.execute("SELECT banned FROM users WHERE user_id = ?", (uid,)).fetchone()
            if u is None or int(u["banned"] or 0):
                return "One of the players can't use bets."
            if _today(conn, uid) >= MAX_PER_DAY:
                return f"One of the players already played {MAX_PER_DAY} bets today."
            for k, n in cards.items():
                if _free(conn, uid, k) < n:
                    return f"A card of <@{uid}> is no longer available. The bet was cancelled and nobody lost a card."
        winner, loser = _rng.choice(((a, b), (b, a)))
        waiting = 0
        for k, n in (b_cards if winner == a else a_cards).items():
            economy._remove_copies(conn, loser, k, n)            # also takes n caught copies off the loser
            for _ in range(n):
                if economy._squad_count(conn, winner) >= economy._limit(conn, winner):
                    economy._pending_add(conn, winner, k, "bet")  # squad full: it waits in rcpending
                    waiting += 1
                else:
                    economy._add_copy(conn, winner, k, fill_xi=False)
            wild_change(conn, winner, k, n)
        conn.execute("INSERT INTO bet_log (a_id, b_id, winner_id, a_cards, b_cards, ts) VALUES (?, ?, ?, ?, ?, ?)",
                     (a, b, winner, json.dumps(a_cards), json.dumps(b_cards), time.time()))
        return {"winner": winner, "loser": loser, "waiting": waiting}


def history(user_id: int, limit: int = 10) -> dict:
    uid = int(user_id)
    with economy._tx() as conn:
        _ensure(conn)
        rows = [dict(r) for r in conn.execute("SELECT * FROM bet_log WHERE a_id = ? OR b_id = ? ORDER BY id DESC LIMIT ?",
                                              (uid, uid, limit))]
        t = conn.execute("SELECT COUNT(*) AS n, COALESCE(SUM(winner_id = ?), 0) AS w FROM bet_log WHERE a_id = ? OR b_id = ?",
                         (uid, uid, uid)).fetchone()
    for r in rows:
        r["a_cards"], r["b_cards"] = json.loads(r["a_cards"]), json.loads(r["b_cards"])
    return {"rows": rows, "played": int(t["n"]), "won": int(t["w"])}


def allow(user_id: int, player_key: str, on: bool = True) -> str:
    """Staff (rcbetallow): one copy of a card that was given away for free may be used (on=False: may not).
    Returns "ok", "missing" (not owned) or "same" (nothing to change)."""
    uid = int(user_id)
    with economy._tx() as conn:
        _ensure(conn)
        qty = economy._own_qty(conn, uid, player_key)
        if qty <= 0:
            return "missing"
        r = conn.execute("SELECT n FROM wild_cards WHERE user_id = ? AND player_key = ?", (uid, player_key)).fetchone()
        n = min(int(r["n"]) if r else 0, qty)
        if n >= qty if on else n <= 0:
            return "same"
        conn.execute("INSERT OR REPLACE INTO wild_cards VALUES (?, ?, ?)", (uid, player_key, n + (1 if on else -1)))
        return "ok"
