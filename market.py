"""Player Market: database side (economy.db). An order book, like FC Mobile's market.

Players never deal with each other directly. You place a BUY order or a SELL order and the
market matches them by itself.

  BUY order    the price is HELD at once (coins leave the purse). When a seller matches, the
               card waits in "My Orders" until you claim it (`rcmkclaim`). If the deal is
               cheaper than your price, the difference comes back to you straight away.
  SELL order   the card leaves your squad at once (it is "in escrow", nobody can sell / trade it
               meanwhile). When a buyer matches, you get the coins right away, minus 10% tax.

Matching
  * same card, never your own order
  * a new BUY meets the cheapest SELL that is at or below its price
  * a new SELL meets the highest BUY that is at or above its price
  * on the same price the OLDER order goes first (queue)
  * the deal is made at the price of the order that was waiting first
  * every deal happens in ONE transaction: coins and cards can't be lost or doubled

Rules
  * price must be inside the card's band (min..max). The band is a % of the shop price
    (squad_logic.buy_price) and moves with demand every few hours (refresh_bands)
  * My Player cards and cards of a disabled event can't be listed
  * a card that is in your XI (last copy) is LOCKED: take it out of the XI first
  * orders expire after ORDER_HOURS (coins / card come back)
  * no listing / buying while the Live Auction runs (economy.AUCTION_LOCK)

Tables
  market_orders   one row per order, status: open -> filled (buy, waits for claim) -> done
                  or open -> done (sell paid) or open -> cancelled / expired
  market_band     per card: min_pct, max_pct, next_refresh
"""
from __future__ import annotations

import time
import zlib

import card_db
import economy
import squad_logic

TAX_PERCENT = 10              # taken from the seller's money on every sale (coins are destroyed)
ORDER_HOURS = 48              # an order that is still open after this long is cancelled
MAX_OPEN_ORDERS = 20          # open orders one player may have at the same time
DEFAULT_MIN_PCT = 70          # band at the start: 70% ... 130% of the shop price
DEFAULT_MAX_PCT = 130
BAND_STEP = 5                 # a refresh moves the band by this many %
BAND_MIN_FLOOR = 40           # the lower end never goes below this %
BAND_MAX_CEIL = 200           # the upper end never goes above this %
REFRESH_BASE_HOURS = (1, 2, 3)  # every card refreshes on its own schedule (1, 2 or 3 hours)

_ready = False


def ensure_tables(conn=None) -> None:
    global _ready
    if _ready:
        return

    def make(c):
        c.execute(
            """CREATE TABLE IF NOT EXISTS market_orders (
                   id         INTEGER PRIMARY KEY AUTOINCREMENT,
                   user_id    INTEGER NOT NULL,
                   player_key TEXT    NOT NULL,
                   side       TEXT    NOT NULL CHECK (side IN ('buy', 'sell')),
                   price      INTEGER NOT NULL,
                   status     TEXT    NOT NULL DEFAULT 'open',
                   fill_price INTEGER,
                   fee        INTEGER NOT NULL DEFAULT 0,
                   created    REAL    NOT NULL,
                   expires    REAL    NOT NULL,
                   closed     REAL
               )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_mo_book ON market_orders (player_key, side, status, price, id)")
        c.execute("CREATE INDEX IF NOT EXISTS idx_mo_user ON market_orders (user_id, status)")
        c.execute("CREATE TABLE IF NOT EXISTS market_band (player_key TEXT PRIMARY KEY, min_pct INTEGER NOT NULL, "
                  "max_pct INTEGER NOT NULL, next_refresh REAL NOT NULL DEFAULT 0)")

    if conn is not None:
        make(conn)
    else:
        with economy._tx() as c:
            make(c)
    _ready = True


# ── prices ────────────────────────────────────────────────────────────────────
def tax_of(price: int) -> int:
    return int(price) * TAX_PERCENT // 100


def _pcts(conn, key: str) -> tuple[int, int]:
    r = conn.execute("SELECT min_pct, max_pct FROM market_band WHERE player_key = ?", (key,)).fetchone()
    return (int(r["min_pct"]), int(r["max_pct"])) if r else (DEFAULT_MIN_PCT, DEFAULT_MAX_PCT)


def _band_from(card, min_pct: int, max_pct: int) -> dict:
    base = int(squad_logic.buy_price(card))
    return {"base": base, "min": max(1, base * min_pct // 100), "max": max(1, base * max_pct // 100),
            "min_pct": min_pct, "max_pct": max_pct}


def band(key: str) -> dict | None:
    """{"base", "min", "max", "min_pct", "max_pct"} for a card, None if the card does not exist."""
    card = card_db.get_card(key)
    if card is None:
        return None
    ensure_tables()
    with economy._tx() as conn:
        lo, hi = _pcts(conn, key)
    return _band_from(card, lo, hi)


# ── helpers inside a transaction ──────────────────────────────────────────────
def _open_count(conn, uid: int) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM market_orders WHERE user_id = ? AND status = 'open'",
                            (uid,)).fetchone()[0])


def _close(conn, oid: int, status: str, fill_price: int | None = None, fee: int = 0) -> None:
    conn.execute("UPDATE market_orders SET status = ?, fill_price = ?, fee = ?, closed = ? WHERE id = ?",
                 (status, fill_price, fee, time.time(), oid))


def _return_order(conn, row, status: str) -> None:
    """Cancel / expire an OPEN order: a buy gets its coins back, a sell gets its card back."""
    uid, key = int(row["user_id"]), row["player_key"]
    if row["side"] == "buy":
        economy._apply_coins(conn, uid, int(row["price"]), f"Market: order #{row['id']} {status}, coins back")
    else:
        # allow_disabled: it is the player's own card, they get it back even if its event was switched off
        economy._grant(conn, uid, key, "market return", allow_disabled=True)
    _close(conn, int(row["id"]), status)


def _expire(conn) -> int:
    rows = conn.execute("SELECT * FROM market_orders WHERE status = 'open' AND expires <= ?", (time.time(),)).fetchall()
    for r in rows:
        _return_order(conn, r, "expired")
    return len(rows)


def _is_locked(conn, uid: int, key: str) -> bool:
    """The last copy of a card that is in the XI (or is the captain) can't be listed."""
    if economy._own_qty(conn, uid, key) > 1:
        return False
    if conn.execute("SELECT 1 FROM xi WHERE user_id = ? AND player_key = ?", (uid, key)).fetchone():
        return True
    cap = conn.execute("SELECT captain_key FROM users WHERE user_id = ?", (uid,)).fetchone()
    return bool(cap and cap["captain_key"] == key)


# ── place an order ────────────────────────────────────────────────────────────
@economy._tagged("market")
def place_order(user_id, player_key: str, side: str, price: int) -> dict:
    """Place a BUY or SELL order and match it at once if possible.

    Returns {"ok": True, "order_id", "matched": bool, "price" (deal price), "net" (coins the seller got),
             "counter": other player's id, "counter_order"} or {"ok": False, "error": text}."""
    uid = economy._uid(user_id)
    key = str(player_key).strip().lower()
    price = int(price)
    if side not in ("buy", "sell"):
        return {"ok": False, "error": "Side must be buy or sell."}
    if economy.AUCTION_LOCK:
        return {"ok": False, "error": economy.AUCTION_LOCK_MSG}
    if economy.is_myplayer_key(key):
        return {"ok": False, "error": economy.MYP_MSG}
    if economy._event_disabled(key):
        return {"ok": False, "error": "A card of a disabled event can't be traded right now."}
    card = card_db.get_card(key)
    if card is None:
        return {"ok": False, "error": "That player doesn't exist."}
    if price <= 0:
        return {"ok": False, "error": "Price must be above 0."}
    if side == "sell" and not card_db.is_sellable(card):
        return {"ok": False, "error": economy.UNSELLABLE_MSG}

    ensure_tables()
    with economy._tx() as conn:
        user = conn.execute("SELECT purse, banned FROM users WHERE user_id = ?", (uid,)).fetchone()
        if user is None:
            return {"ok": False, "error": "You haven't debuted yet."}
        if int(user["banned"] or 0):
            return {"ok": False, "error": "You are banned."}
        _expire(conn)
        lo, hi = _pcts(conn, key)
        b = _band_from(card, lo, hi)
        if not (b["min"] <= price <= b["max"]):
            return {"ok": False, "error": f"The price must be between {b['min']:,} and {b['max']:,} coins for this player."}
        if _open_count(conn, uid) >= MAX_OPEN_ORDERS:
            return {"ok": False, "error": f"You already have {MAX_OPEN_ORDERS} open orders. Cancel one first."}

        now = time.time()
        if side == "sell":
            if economy._own_qty(conn, uid, key) <= 0:
                return {"ok": False, "error": "You don't own that player."}
            if _is_locked(conn, uid, key):
                return {"ok": False, "error": "That player is in your XI (or is your captain). Take him out of the XI first."}
            economy._remove_copies(conn, uid, key, 1)          # escrow: the card leaves the squad
        else:
            if int(user["purse"]) < price:
                return {"ok": False, "error": "Not enough coins."}
            economy._apply_coins(conn, uid, -price, f"Market: buy order for {key}")   # held

        cur = conn.execute(
            "INSERT INTO market_orders (user_id, player_key, side, price, created, expires) VALUES (?, ?, ?, ?, ?, ?)",
            (uid, key, side, price, now, now + ORDER_HOURS * 3600))
        oid = int(cur.lastrowid)

        # ── match ──
        if side == "buy":
            other = conn.execute(
                "SELECT * FROM market_orders WHERE player_key = ? AND side = 'sell' AND status = 'open' "
                "AND price <= ? AND user_id != ? AND expires > ? ORDER BY price ASC, id ASC LIMIT 1",
                (key, price, uid, now)).fetchone()
        else:
            other = conn.execute(
                "SELECT * FROM market_orders WHERE player_key = ? AND side = 'buy' AND status = 'open' "
                "AND price >= ? AND user_id != ? AND expires > ? ORDER BY price DESC, id ASC LIMIT 1",
                (key, price, uid, now)).fetchone()
        if other is None:
            return {"ok": True, "order_id": oid, "matched": False, "price": price}

        deal = int(other["price"])                 # the order that waited first sets the price
        if side == "buy":
            buy_id, buyer, sell_id, seller = oid, uid, int(other["id"]), int(other["user_id"])
        else:
            buy_id, buyer, sell_id, seller = int(other["id"]), int(other["user_id"]), oid, uid
        buy_held = int(price if side == "buy" else other["price"])
        fee = tax_of(deal)
        net = deal - fee
        if buy_held > deal:                         # bought cheaper than the bid: give the rest back
            economy._apply_coins(conn, buyer, buy_held - deal, f"Market: cheaper deal, refund ({key})")
        economy._apply_coins(conn, seller, net, f"Market: sold {key} (tax {fee:,})")
        _close(conn, sell_id, "done", deal, fee)
        _close(conn, buy_id, "filled", deal, 0)    # the buyer claims the card from My Orders
        return {"ok": True, "order_id": oid, "matched": True, "price": deal, "net": net, "fee": fee,
                "counter": int(other["user_id"]), "counter_order": int(other["id"]), "side": side,
                "refund": max(0, buy_held - deal)}


# ── cancel / claim ────────────────────────────────────────────────────────────
@economy._tagged("market")
def cancel_order(user_id, order_id: int) -> dict:
    uid = economy._uid(user_id)
    ensure_tables()
    with economy._tx() as conn:
        row = conn.execute("SELECT * FROM market_orders WHERE id = ?", (int(order_id),)).fetchone()
        if row is None or int(row["user_id"]) != uid:
            return {"ok": False, "error": "You have no order with that number."}
        if row["status"] != "open":
            return {"ok": False, "error": "That order is not open any more."}
        _return_order(conn, row, "cancelled")
        return {"ok": True, "side": row["side"], "player_key": row["player_key"], "price": int(row["price"])}


@economy._tagged("market")
def claim(user_id, order_id: int | None = None) -> dict:
    """Claim bought cards. order_id None = every filled buy order. Cards go through the normal
    flow: a duplicate / full squad waits in rcpending for keep / sell / replace."""
    uid = economy._uid(user_id)
    ensure_tables()
    with economy._tx() as conn:
        q = "SELECT * FROM market_orders WHERE user_id = ? AND side = 'buy' AND status = 'filled'"
        args: list = [uid]
        if order_id is not None:
            q += " AND id = ?"
            args.append(int(order_id))
        rows = conn.execute(q + " ORDER BY id", args).fetchall()
        got = []
        for r in rows:
            res = economy._grant(conn, uid, r["player_key"], "market", allow_disabled=True)
            conn.execute("UPDATE market_orders SET status = 'done', closed = ? WHERE id = ?", (time.time(), int(r["id"])))
            got.append({"order_id": int(r["id"]), "player_key": r["player_key"], "result": res,
                        "price": int(r["fill_price"] or r["price"])})
        return {"ok": True, "claimed": got}


def expire_due() -> int:
    """Background task: cancel orders that ran out of time (coins / cards go back)."""
    ensure_tables()
    with economy._tx() as conn:
        return _expire(conn)


# ── reading ───────────────────────────────────────────────────────────────────
def my_orders(user_id, history: int = 5) -> dict:
    uid = economy._uid(user_id)
    ensure_tables()
    with economy._tx() as conn:
        _expire(conn)
        live = conn.execute("SELECT * FROM market_orders WHERE user_id = ? AND status IN ('open', 'filled') "
                            "ORDER BY id", (uid,)).fetchall()
        past = conn.execute("SELECT * FROM market_orders WHERE user_id = ? AND status NOT IN ('open', 'filled') "
                            "ORDER BY id DESC LIMIT ?", (uid, int(history))).fetchall()
    return {"live": [dict(r) for r in live], "past": [dict(r) for r in past]}


def book(key: str, depth: int = 5) -> dict | None:
    """Sale Quantity / Purchase Quantity and the best prices of one card."""
    key = str(key).strip().lower()
    card = card_db.get_card(key)
    if card is None:
        return None
    ensure_tables()
    now = time.time()
    with economy._tx() as conn:
        _expire(conn)
        lo, hi = _pcts(conn, key)
        b = _band_from(card, lo, hi)
        sells = conn.execute("SELECT price, COUNT(*) AS n FROM market_orders WHERE player_key = ? AND side = 'sell' "
                             "AND status = 'open' AND expires > ? GROUP BY price ORDER BY price ASC LIMIT ?",
                             (key, now, depth)).fetchall()
        buys = conn.execute("SELECT price, COUNT(*) AS n FROM market_orders WHERE player_key = ? AND side = 'buy' "
                            "AND status = 'open' AND expires > ? GROUP BY price ORDER BY price DESC LIMIT ?",
                            (key, now, depth)).fetchall()
        sell_qty = int(conn.execute("SELECT COUNT(*) FROM market_orders WHERE player_key = ? AND side = 'sell' "
                                    "AND status = 'open'", (key,)).fetchone()[0])
        buy_qty = int(conn.execute("SELECT COUNT(*) FROM market_orders WHERE player_key = ? AND side = 'buy' "
                                   "AND status = 'open'", (key,)).fetchone()[0])
        last = conn.execute("SELECT fill_price FROM market_orders WHERE player_key = ? AND side = 'sell' "
                            "AND status = 'done' AND fill_price IS NOT NULL ORDER BY closed DESC LIMIT 1",
                            (key,)).fetchone()
    return {"card": card, "band": b, "sell_qty": sell_qty, "buy_qty": buy_qty,
            "sells": [(int(r["price"]), int(r["n"])) for r in sells],
            "buys": [(int(r["price"]), int(r["n"])) for r in buys],
            "last_price": int(last["fill_price"]) if last else None}


# ── market refresh: the band moves with demand ────────────────────────────────
def _refresh_gap(key: str) -> float:
    """Each card has its own refresh time (1, 2 or 3 hours), always the same for the same card."""
    return REFRESH_BASE_HOURS[zlib.crc32(key.encode()) % len(REFRESH_BASE_HOURS)] * 3600


def refresh_bands() -> int:
    """Move the band of every card with market activity whose refresh time has come.
    Many buyers and few sellers: the band moves up. Many sellers and few buyers: down.
    Balanced: it drifts back to the starting band. Returns how many cards changed."""
    ensure_tables()
    now = time.time()
    changed = 0
    with economy._tx() as conn:
        keys = [r[0] for r in conn.execute(
            "SELECT DISTINCT player_key FROM market_orders WHERE status IN ('open', 'filled') OR closed >= ?",
            (now - 86400,)).fetchall()]
        keys += [r[0] for r in conn.execute("SELECT player_key FROM market_band").fetchall() if r[0] not in keys]
        for key in keys:
            row = conn.execute("SELECT min_pct, max_pct, next_refresh FROM market_band WHERE player_key = ?",
                               (key,)).fetchone()
            if row is not None and float(row["next_refresh"]) > now:
                continue
            lo, hi = (int(row["min_pct"]), int(row["max_pct"])) if row else (DEFAULT_MIN_PCT, DEFAULT_MAX_PCT)
            sells = int(conn.execute("SELECT COUNT(*) FROM market_orders WHERE player_key = ? AND side = 'sell' "
                                     "AND status = 'open'", (key,)).fetchone()[0])
            buys = int(conn.execute("SELECT COUNT(*) FROM market_orders WHERE player_key = ? AND side = 'buy' "
                                    "AND status = 'open'", (key,)).fetchone()[0])
            if buys >= 2 and buys >= 2 * sells:
                step = BAND_STEP
            elif sells >= 2 and sells >= 2 * buys:
                step = -BAND_STEP
            elif lo != DEFAULT_MIN_PCT or hi != DEFAULT_MAX_PCT:
                step = 0                                   # balanced: drift back
                lo += max(-BAND_STEP, min(BAND_STEP, DEFAULT_MIN_PCT - lo))
                hi += max(-BAND_STEP, min(BAND_STEP, DEFAULT_MAX_PCT - hi))
            else:
                step = 0
            lo = max(BAND_MIN_FLOOR, min(100, lo + step))
            hi = max(100, min(BAND_MAX_CEIL, hi + step))
            conn.execute("INSERT OR REPLACE INTO market_band (player_key, min_pct, max_pct, next_refresh) "
                         "VALUES (?, ?, ?, ?)", (key, lo, hi, now + _refresh_gap(key)))
            if row is None or (lo, hi) != (int(row["min_pct"]), int(row["max_pct"])):
                changed += 1
    return changed
