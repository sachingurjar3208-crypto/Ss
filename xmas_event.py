"""Christmas Token event (database side, economy.db).

Earn (IST days, till EARN_END):
    first rcclaim of the day  +5
    rcdaily (once a day)      +10
    rcweekly (Premium)        +20
Spend in the store (till STORE_END):
    Christmas card (pick one) 100   cards whose name has "(XMAS)", "(XMAS26)" or "(Christmas)", or event "xmas26"
    6 Vouchers                 50
    2 Vouchers                 20
    25,000 coins               10
Every buy is ONE transaction: tokens and the item can't be lost or doubled.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

import card_db
import economy

IST = timezone(timedelta(hours=5, minutes=30))
EARN_START = datetime(2026, 12, 15, 0, 0, tzinfo=IST).timestamp()
EARN_END = datetime(2026, 12, 24, 23, 59, 59, tzinfo=IST).timestamp()     # tokens are earned till 24 Dec
STORE_END = datetime(2026, 12, 25, 23, 59, 59, tzinfo=IST).timestamp()    # and can be spent till 25 Dec

TOKEN_NAME = "Christmas Token"
TOKEN_EMOJI = "🎄"
EARN = {"claim": 5, "daily": 10, "weekly": 20}
CARD_TAGS = ("(xmas26)", "(xmas)", "(christmas)")   # any of these in the card name = a Christmas card
CARD_EVENT = "xmas26"

# item id -> (label, price, kind, value)
ITEMS = {
    "card":     ("Christmas Card (you pick)", 100, "card", None),
    "vouchers6": ("6 Vouchers", 50, "vouchers", 6),
    "vouchers": ("2 Vouchers", 20, "vouchers", 2),
    "coins":    ("25,000 Coins", 10, "coins", 25_000),
}


def _ensure(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS xmas_tokens (user_id INTEGER PRIMARY KEY, tokens INTEGER NOT NULL DEFAULT 0, "
                 "earned INTEGER NOT NULL DEFAULT 0, spent INTEGER NOT NULL DEFAULT 0)")
    conn.execute("CREATE TABLE IF NOT EXISTS xmas_earn (user_id INTEGER, day TEXT, kind TEXT, amount INTEGER, ts REAL, "
                 "PRIMARY KEY (user_id, day, kind))")
    conn.execute("CREATE TABLE IF NOT EXISTS xmas_buys (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, item TEXT, "
                 "price INTEGER, detail TEXT, ts REAL)")


def _today(now: float | None = None) -> str:
    return datetime.fromtimestamp(now or time.time(), IST).strftime("%Y-%m-%d")


def earning_open(now: float | None = None) -> bool:
    now = now or time.time()
    return EARN_START <= now <= EARN_END


def store_open(now: float | None = None) -> bool:
    now = now or time.time()
    return EARN_START <= now <= STORE_END


def balance(uid: int) -> int:
    with economy._tx() as conn:
        _ensure(conn)
        r = conn.execute("SELECT tokens FROM xmas_tokens WHERE user_id = ?", (int(uid),)).fetchone()
        return int(r["tokens"]) if r else 0


def today_status(uid: int) -> dict:
    """Which token rewards the player already got today."""
    with economy._tx() as conn:
        _ensure(conn)
        rows = conn.execute("SELECT kind FROM xmas_earn WHERE user_id = ? AND day = ?", (int(uid), _today())).fetchall()
        return {r["kind"] for r in rows}


def _add(conn, uid: int, n: int, earned: bool) -> int:
    conn.execute("INSERT INTO xmas_tokens (user_id, tokens, earned) VALUES (?, 0, 0) ON CONFLICT(user_id) DO NOTHING", (uid,))
    if earned:
        conn.execute("UPDATE xmas_tokens SET tokens = tokens + ?, earned = earned + ? WHERE user_id = ?", (n, n, uid))
    else:
        conn.execute("UPDATE xmas_tokens SET tokens = tokens + ? WHERE user_id = ?", (n, uid))
    return int(conn.execute("SELECT tokens FROM xmas_tokens WHERE user_id = ?", (uid,)).fetchone()["tokens"])


def earn(uid: int, kind: str, now: float | None = None) -> tuple[int, int]:
    """Give the tokens for this reward if not given yet today. Returns (given, new_balance); given 0 = nothing."""
    amount = EARN.get(kind, 0)
    if not amount or not earning_open(now):
        return 0, 0
    uid = int(uid)
    with economy._tx() as conn:
        _ensure(conn)
        cur = conn.execute("INSERT OR IGNORE INTO xmas_earn (user_id, day, kind, amount, ts) VALUES (?, ?, ?, ?, ?)",
                           (uid, _today(now), kind, amount, time.time()))
        if cur.rowcount == 0:
            r = conn.execute("SELECT tokens FROM xmas_tokens WHERE user_id = ?", (uid,)).fetchone()
            return 0, int(r["tokens"]) if r else 0
        return amount, _add(conn, uid, amount, True)


def owner_give(uid: int, n: int) -> int:
    with economy._tx() as conn:
        _ensure(conn)
        return _add(conn, int(uid), int(n), False)


def christmas_cards() -> list:
    out = []
    for c in card_db.list_all_cards():
        name = str(c["playername"] or "")
        ev = ""
        try:
            ev = (c["event_key"] or "").lower()
        except (KeyError, IndexError):
            pass
        if any(t in name.lower() for t in CARD_TAGS) or ev == CARD_EVENT:
            out.append(c)
    return sorted(out, key=lambda c: (-int(c["ovr"]), str(c["playername"]).lower()))


def buy(uid: int, item: str, card_key: str | None = None) -> dict:
    """{"ok": True, "left": tokens, "detail": text, "status": card status} or {"ok": False, "why": text}."""
    if not store_open():
        return {"ok": False, "why": "The Christmas store is closed."}
    if item not in ITEMS:
        return {"ok": False, "why": "Unknown item."}
    label, price, kind, value = ITEMS[item]
    uid = int(uid)
    card = None
    if kind == "card":
        if not card_key:
            return {"ok": False, "why": "Pick a card first."}
        card = card_db.get_card(card_key)
        if card is None or card["playername_key"] not in {c["playername_key"] for c in christmas_cards()}:
            return {"ok": False, "why": "That is not a Christmas card."}
    with economy._tx() as conn:
        _ensure(conn)
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return {"ok": False, "why": "Make your team first with `rcdebut`."}
        r = conn.execute("SELECT tokens FROM xmas_tokens WHERE user_id = ?", (uid,)).fetchone()
        have = int(r["tokens"]) if r else 0
        if have < price:
            return {"ok": False, "why": f"You need **{price}** {TOKEN_EMOJI} but have **{have}**."}
        status, detail = None, label
        if kind == "card":
            status = economy._grant(conn, uid, card["playername_key"], "Christmas store", allow_disabled=True)
            if status == "blocked":
                return {"ok": False, "why": "That card can't be given right now."}
            detail = f"{card['playername']} ({card['ovr']} OVR)"
        elif kind == "pack":
            conn.execute("INSERT INTO packs (user_id, pack_type, qty) VALUES (?, ?, 1) "
                         "ON CONFLICT(user_id, pack_type) DO UPDATE SET qty = qty + 1", (uid, value))
        elif kind == "vouchers":
            economy._voucher_change(conn, uid, int(value), "Christmas store")
        elif kind == "coins":
            economy._apply_coins(conn, uid, int(value), "Christmas store")
        conn.execute("UPDATE xmas_tokens SET tokens = tokens - ?, spent = spent + ? WHERE user_id = ?", (price, price, uid))
        conn.execute("INSERT INTO xmas_buys (user_id, item, price, detail, ts) VALUES (?, ?, ?, ?, ?)",
                     (uid, item, price, detail, time.time()))
        left = have - price
    return {"ok": True, "left": left, "detail": detail, "status": status, "card": card}
