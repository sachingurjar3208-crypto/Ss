"""Transfer Market: database side (economy.db). Used by market_cog.py.

Every card has ONE market price = its base price (squad_logic.base_price: OVR table or the owner's own
price) x a factor that moves with demand.

How the price moves (refresh_due)
  * every card has its own refresh time, 1.5 to 2.5 hours apart, random. Players are never told when.
  * demand = different PLAYERS who want to buy minus different players who want to sell, last 24 hours
    (deals and open orders). One player counts once per card, however often they buy.
    A quick sell of a card that was not bought in the market counts half (people clear free cards).
  * |demand| below MIN_NET: the price goes back towards the base price, very slowly (DRIFT)
  * otherwise it moves STEP per player, at most MAX_STEP, and never leaves FLOOR .. CEIL

Buying
  buy_now       the cheapest player listing, or the bot at the market price, whichever is cheaper
  buy order     coins are held. Filled by a player who lists at that price, or by the bot as soon as the
                market price comes down to it. The card arrives by itself (rcpending if the squad is full)
Selling
  quick_sell    the bot takes the card at once. FREE_PCT of the market price, or BOUGHT_PCT for a card
                that was bought in the market at least HOLD_HOURS ago (max BOUGHT_PER_DAY a day), but never
                more than the player paid. A profit always comes from another player (sell order), never
                from the bot: otherwise a few friends could push a price and let the bot pay them.
  sell order    the card waits in the market; the seller gets the price minus TAX_PERCENT

A "lot" is one card bought in the market: it is what makes the better quick sell price possible.
A free card that is sold from player to player becomes a lot with only PLAYER_PCT, so two friends can't
turn free cards into the full price. At most LOTS_PER_CARD unsold lots of the same card per player.
"""
from __future__ import annotations

import random
import time

import card_db
import economy
import squad_logic

FLOOR, CEIL = 0.50, 1.50       # hidden limits of the factor
STEP, MAX_STEP = 0.005, 0.03   # per player of demand / per refresh
MIN_NET = 1.5
DRIFT = 0.005
REFRESH_HOURS = (1.5, 2.5)
DEMAND_HOURS = 24
WINDOW = 0.05                  # an order may be this far from the market price
TAX_PERCENT = 10
FREE_PCT, PLAYER_PCT, BOUGHT_PCT = 60, 75, 90
HOLD_HOURS = 24
BOUGHT_PER_DAY = 10
LOTS_PER_CARD = 3
ORDER_HOURS = 48
ORDER_MIN_AGE = 1800           # an open order counts as demand after this many seconds
MAX_OPEN_ORDERS = 20
DAY = 86400

_rng = random.SystemRandom()
_ready = False
_factors: dict[str, float] | None = None


class _Stop(Exception):
    """Aborts the running transaction; the text is shown to the player."""


def _ensure(conn) -> None:
    global _ready
    if _ready:
        return
    for sql in (
        """CREATE TABLE IF NOT EXISTS market_orders (
               id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, player_key TEXT NOT NULL,
               side TEXT NOT NULL CHECK (side IN ('buy', 'sell')), price INTEGER NOT NULL,
               status TEXT NOT NULL DEFAULT 'open', fill_price INTEGER, fee INTEGER NOT NULL DEFAULT 0,
               created REAL NOT NULL, expires REAL NOT NULL, closed REAL)""",
        "CREATE INDEX IF NOT EXISTS idx_mo_book ON market_orders (player_key, side, status, price, id)",
        "CREATE INDEX IF NOT EXISTS idx_mo_user ON market_orders (user_id, status)",
        """CREATE TABLE IF NOT EXISTS market_price (
               player_key TEXT PRIMARY KEY, factor REAL NOT NULL DEFAULT 1, next_refresh REAL NOT NULL)""",
        "CREATE TABLE IF NOT EXISTS market_history (player_key TEXT NOT NULL, ts REAL NOT NULL, factor REAL NOT NULL)",
        "CREATE INDEX IF NOT EXISTS idx_mh ON market_history (player_key, ts)",
        """CREATE TABLE IF NOT EXISTS market_trades (
               id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, player_key TEXT NOT NULL,
               side TEXT NOT NULL, price INTEGER NOT NULL, weight REAL NOT NULL DEFAULT 1, ts REAL NOT NULL, tag TEXT)""",
        "CREATE INDEX IF NOT EXISTS idx_mt ON market_trades (player_key, ts)",
        "CREATE INDEX IF NOT EXISTS idx_mt_ts ON market_trades (ts)",
        """CREATE TABLE IF NOT EXISTS market_lots (
               id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, player_key TEXT NOT NULL,
               price INTEGER NOT NULL, pct INTEGER NOT NULL, ts REAL NOT NULL, used TEXT, used_ts REAL)""",
        "CREATE INDEX IF NOT EXISTS idx_ml ON market_lots (user_id, player_key, used)",
    ):
        conn.execute(sql)
    if conn.execute("SELECT 1 FROM market_trades LIMIT 1").fetchone() is None:
        _seed(conn)
    _ready = True


def _seed(conn) -> None:
    """First start: the shop buys and sells of the last 24 hours are the first demand."""
    since = time.time() - DAY
    try:
        rows = [(int(r["user_id"]), r["reason"][7:].strip().lower(), "buy", 1.0, float(r["ts"])) for r in conn.execute(
            "SELECT user_id, reason, ts FROM ledger WHERE ts >= ? AND delta < 0 AND undone = 0 AND reason LIKE 'Bought %'", (since,))]
        rows += [(int(r["user_id"]), r["player_key"], "sell", .5, float(r["ts"])) for r in conn.execute(
            "SELECT user_id, player_key, ts FROM card_log WHERE ts >= ? AND delta < 0 AND undone = 0 AND tag LIKE 'sell:%'", (since,))]
    except Exception as e:                               # a very old database: simply start without history
        print(f"[market] no earlier trades: {e}")
        return
    cards = card_db.get_cards(list({r[1] for r in rows})) if rows else {}
    for uid, key, side, w, ts in rows:
        if key in cards and not economy.is_myplayer_key(key):
            _trade(conn, uid, key, side, squad_logic.base_price(cards[key]), w, ts)


# ── prices ────────────────────────────────────────────────────────────────────
def _load_factors() -> dict[str, float]:
    global _factors
    if _factors is None:
        with economy._tx() as conn:
            _ensure(conn)
            _factors = {r["player_key"]: float(r["factor"]) for r in conn.execute("SELECT player_key, factor FROM market_price")}
    return _factors


def factor(key: str) -> float:
    """How far the market price is from the base price (1.0 = equal). Never raises."""
    try:
        return _load_factors().get(key, 1.0)
    except Exception as e:
        print(f"[market] prices not readable: {type(e).__name__}: {e}")
        return 1.0


def price_of(card) -> int:
    return squad_logic.buy_price(card)


def window(card) -> tuple[int, int]:
    p = price_of(card)
    return max(1, round(p * (1 - WINDOW))), max(1, round(p * (1 + WINDOW)))


def tax_of(price: int) -> int:
    return int(price) * TAX_PERCENT // 100


def _touch(conn, key: str) -> None:
    """The card has market activity: give it a refresh time if it has none."""
    conn.execute("INSERT OR IGNORE INTO market_price (player_key, factor, next_refresh) VALUES (?, 1, ?)",
                 (key, time.time() + _rng.uniform(*REFRESH_HOURS) * 3600))


def _trade(conn, uid: int, key: str, side: str, price: int, weight: float = 1.0, ts: float | None = None) -> None:
    conn.execute("INSERT INTO market_trades (user_id, player_key, side, price, weight, ts, tag) VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (uid, key, side, int(price), weight, ts or time.time(), economy._TAG.get()))
    _touch(conn, key)


# ── cards in and out ──────────────────────────────────────────────────────────
def _add_lot(conn, uid: int, key: str, price: int, pct: int) -> bool:
    n = conn.execute("SELECT COUNT(*) FROM market_lots WHERE user_id = ? AND player_key = ? AND used IS NULL", (uid, key)).fetchone()[0]
    if n >= LOTS_PER_CARD:
        return False
    conn.execute("INSERT INTO market_lots (user_id, player_key, price, pct, ts) VALUES (?, ?, ?, ?, ?)", (uid, key, int(price), pct, time.time()))
    return True


def _order_pct(conn, order_id: int) -> int:
    """Quick sell share a listed card gives its buyer: the seller's own lot goes along, a free card gives less."""
    r = conn.execute("SELECT pct FROM market_lots WHERE used = ?", (f"order:{order_id}",)).fetchone()
    return int(r["pct"]) if r else PLAYER_PCT


def _deliver(conn, uid: int, key: str, price: int, pct: int = BOUGHT_PCT) -> str:
    """The bought card joins the squad, or waits in rcpending when the squad is full."""
    _add_lot(conn, uid, key, price, pct)
    _trade(conn, uid, key, "buy", price)
    if economy._squad_count(conn, uid) < economy._limit(conn, uid):
        economy._add_copy(conn, uid, key)
        return "added"
    economy._pending_add(conn, uid, key, "market")
    return "pending"


def _close(conn, oid: int, status: str, price: int | None = None, fee: int = 0) -> None:
    conn.execute("UPDATE market_orders SET status = ?, fill_price = ?, fee = ?, closed = ? WHERE id = ?",
                 (status, price, fee, time.time(), oid))


def _return_order(conn, row, status: str) -> None:
    uid, key = int(row["user_id"]), row["player_key"]
    if row["side"] == "buy":
        economy._apply_coins(conn, uid, int(row["price"]), f"Market: order #{row['id']} {status}, coins back")
    else:                                                # their own card: they always get it back
        conn.execute("UPDATE market_lots SET used = NULL, used_ts = NULL WHERE used = ?", (f"order:{row['id']}",))
        if economy._squad_count(conn, uid) < economy._limit(conn, uid):
            economy._add_copy(conn, uid, key)
        else:
            economy._pending_add(conn, uid, key, "market return")
    _close(conn, int(row["id"]), status)


def _settle_sale(conn, order, deal: int) -> dict:
    """A player's sell order was bought: pay the seller minus tax."""
    fee = tax_of(deal)
    economy._apply_coins(conn, int(order["user_id"]), deal - fee, f"Market: sold {order['player_key']} (tax {fee:,})")
    _close(conn, int(order["id"]), "done", deal, fee)
    _trade(conn, int(order["user_id"]), order["player_key"], "sell", deal)
    return {"user": int(order["user_id"]), "side": "sell", "key": order["player_key"], "price": deal, "net": deal - fee}


def _best_sell(conn, key: str, uid: int, limit: int | None = None):
    return conn.execute("SELECT * FROM market_orders WHERE player_key = ? AND side = 'sell' AND status = 'open' AND user_id != ? "
                        "AND expires > ? AND price <= ? ORDER BY price, id LIMIT 1",
                        (key, uid, time.time(), limit if limit is not None else 1 << 60)).fetchone()


def _check(card, uid: int, conn) -> None:
    user = conn.execute("SELECT banned FROM users WHERE user_id = ?", (uid,)).fetchone()
    if user is None:
        raise _Stop("You haven't debuted yet. Type `rcdebut` first.")
    if int(user["banned"] or 0):
        raise _Stop("You are banned.")


def _refuse(card) -> str | None:
    if card is None:
        return "That player doesn't exist."
    if economy.AUCTION_LOCK:
        return "The Live Auction is running. The market opens again when it ends."
    if economy.is_myplayer_key(card["playername_key"]):
        return economy.MYP_MSG
    if card_db.is_event_disabled(card):
        return "This card's event is switched off, so it can't be traded right now."
    return None


def _run(fn):
    """One transaction. _Stop -> nothing is changed, the reason goes back to the player."""
    try:
        with economy._tx() as conn:
            _ensure(conn)
            return {"ok": True, **fn(conn)}
    except _Stop as e:
        return {"ok": False, "error": str(e)}


# ── buying ────────────────────────────────────────────────────────────────────
def _shop_sells(card) -> bool:
    import market_switch
    return card_db.is_obtainable(card) and market_switch.is_open()


@economy._tagged("market")
def buy_now(user_id, key: str, shown: int) -> dict:
    """Buy at once. `shown` = the price the player saw; a higher price is refused, a lower one is used."""
    import market_switch
    uid, card = int(user_id), card_db.get_card(key)
    bad = _refuse(card)
    if bad:
        return {"ok": False, "error": bad}
    if not market_switch.is_open():
        return {"ok": False, "error": "The market is closed right now."}
    key, market_price, shop = card["playername_key"], price_of(card), _shop_sells(card)

    def go(conn):
        _check(card, uid, conn)
        order = _best_sell(conn, key, uid, market_price if shop else None)
        if order is None and not shop:
            raise _Stop("Nobody is selling this card right now. Place an order and you get it when someone does.")
        deal = int(order["price"]) if order is not None else market_price
        if deal > int(shown):
            raise _Stop("The price just changed. Look at the new price and try again.")
        if economy._squad_count(conn, uid) >= economy._limit(conn, uid):
            raise _Stop("Your squad is full. Sell a player first.")
        if int(conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()["purse"]) < deal:
            raise _Stop("Not enough coins.")
        economy._apply_coins(conn, uid, -deal, f"Bought {key}")
        fills = [_settle_sale(conn, order, deal)] if order is not None else []
        _deliver(conn, uid, key, deal, _order_pct(conn, int(order["id"])) if order is not None else BOUGHT_PCT)
        return {"price": deal, "from_player": order is not None, "fills": fills}
    return _run(go)


def _open_count(conn, uid: int) -> int:
    return int(conn.execute("SELECT COUNT(*) FROM market_orders WHERE user_id = ? AND status = 'open'", (uid,)).fetchone()[0])


def _new_order(conn, uid: int, key: str, side: str, price: int) -> int:
    if _open_count(conn, uid) >= MAX_OPEN_ORDERS:
        raise _Stop(f"You already have {MAX_OPEN_ORDERS} open orders. Cancel one first.")
    now = time.time()
    _touch(conn, key)
    return int(conn.execute("INSERT INTO market_orders (user_id, player_key, side, price, created, expires) VALUES (?, ?, ?, ?, ?, ?)",
                            (uid, key, side, price, now, now + ORDER_HOURS * 3600)).lastrowid)


def _in_window(card, price: int) -> str | None:
    lo, hi = window(card)
    return None if lo <= price <= hi else f"The price must be between {lo:,} and {hi:,} coins right now."


def place_buy(user_id, key: str, price: int) -> dict:
    """Buy order. {"ok", "filled": True, "price"} when it could be filled at once, else {"ok", "order"}."""
    import market_switch
    uid, card, price = int(user_id), card_db.get_card(key), int(price)
    bad = _refuse(card) or (None if market_switch.is_open() else "The market is closed right now.") or _in_window(card, price)
    if bad:
        return {"ok": False, "error": bad}
    key = card["playername_key"]
    with economy._tx() as conn:
        _ensure(conn)
        cheaper = _best_sell(conn, key, uid, price)
    if cheaper is not None or (_shop_sells(card) and price >= price_of(card)):
        res = buy_now(uid, key, price)
        return {**res, "filled": True} if res["ok"] else res

    def go(conn):
        _check(card, uid, conn)
        if int(conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()["purse"]) < price:
            raise _Stop("Not enough coins.")
        oid = _new_order(conn, uid, key, "buy", price)
        economy._apply_coins(conn, uid, -price, f"Market: buy order #{oid} for {key}")
        return {"filled": False, "order": oid, "price": price}
    return _run(economy._tagged("market")(go))


# ── selling ───────────────────────────────────────────────────────────────────
@economy._tagged("market")
def place_sell(user_id, key: str, price: int) -> dict:
    """List one copy. Sold at once if someone's buy order is at or above the price."""
    uid, card, price = int(user_id), card_db.get_card(key), int(price)
    bad = _refuse(card) or (None if card_db.is_sellable(card) else economy.UNSELLABLE_MSG) or _in_window(card, price)
    if bad:
        return {"ok": False, "error": bad}
    key = card["playername_key"]

    def go(conn):
        _check(card, uid, conn)
        qty = economy._own_qty(conn, uid, key)
        if qty <= 0:
            raise _Stop("You don't own that player.")
        if qty == 1 and conn.execute("SELECT 1 FROM xi WHERE user_id = ? AND player_key = ?", (uid, key)).fetchone():
            raise _Stop("This player is in your XI. Take him out of the XI first.")
        if economy._squad_count(conn, uid) <= economy.MIN_SQUAD:
            raise _Stop(f"You must keep at least {economy.MIN_SQUAD} players.")
        oid = _new_order(conn, uid, key, "sell", price)
        economy._remove_copies(conn, uid, key, 1)
        lot = conn.execute("SELECT id FROM market_lots WHERE user_id = ? AND player_key = ? AND used IS NULL ORDER BY pct DESC, ts LIMIT 1", (uid, key)).fetchone()
        if lot:
            conn.execute("UPDATE market_lots SET used = ?, used_ts = 0 WHERE id = ?", (f"order:{oid}", lot["id"]))
        other = conn.execute("SELECT * FROM market_orders WHERE player_key = ? AND side = 'buy' AND status = 'open' AND price >= ? "
                             "AND user_id != ? AND expires > ? ORDER BY price DESC, id LIMIT 1", (key, price, uid, time.time())).fetchone()
        if other is None:
            return {"sold": False, "order": oid, "price": price, "fills": []}
        deal = int(other["price"])
        mine = conn.execute("SELECT * FROM market_orders WHERE id = ?", (oid,)).fetchone()
        sale = _settle_sale(conn, mine, deal)
        _close(conn, int(other["id"]), "done", deal)
        where = _deliver(conn, int(other["user_id"]), key, deal, _order_pct(conn, oid))
        return {"sold": True, "price": deal, "net": sale["net"],
                "fills": [{"user": int(other["user_id"]), "side": "buy", "key": key, "price": deal, "where": where}]}
    return _run(go)


def quote(user_id, keys: list[str]) -> list[dict]:
    """What the bot pays now for these cards (a key twice = two copies):
    [{"key", "value", "pct", "lot"}]. Better price for market cards older than HOLD_HOURS."""
    uid, now = int(user_id), time.time()
    cards = card_db.get_cards(list(set(keys)))
    with economy._tx() as conn:
        _ensure(conn)
        left = BOUGHT_PER_DAY - int(conn.execute("SELECT COUNT(*) FROM market_lots WHERE user_id = ? AND used LIKE 'sell:%' AND used_ts >= ?",
                                                 (uid, now - DAY)).fetchone()[0])
        lots: dict[str, list] = {}
        for r in conn.execute("SELECT id, player_key, price, pct FROM market_lots WHERE user_id = ? AND used IS NULL AND ts <= ? ORDER BY pct DESC, price DESC, id",
                              (uid, now - HOLD_HOURS * 3600)):
            lots.setdefault(r["player_key"], []).append(r)
    out: list = [None] * len(keys)
    # the dearest cards use the daily places first
    for i in sorted(range(len(keys)), key=lambda i: -price_of(cards[keys[i]])):
        key, p, lot = keys[i], price_of(cards[keys[i]]), None
        if left > 0 and lots.get(key):
            lot = lots[key].pop(0)
            left -= 1
        value, pct = p * FREE_PCT // 100, FREE_PCT
        if lot:
            pct = int(lot["pct"])
            value = max(value, min(p * pct // 100, int(lot["price"])))
        out[i] = {"key": key, "value": value, "pct": pct, "lot": int(lot["id"]) if lot else None}
    return out


def quick_sell(user_id, items: list[dict], bench_order: list[str]) -> dict:
    """Sell to the bot at the prices of an earlier quote(). Refused if a price or a card changed since."""
    uid = int(user_id)
    keys = [i["key"] for i in items]
    cards = card_db.get_cards(list(set(keys)))
    if len(cards) != len(set(keys)):
        return {"ok": False, "error": "Your squad changed. Please try again."}
    for c in cards.values():
        if economy.AUCTION_LOCK or economy.is_myplayer_key(c["playername_key"]):
            return {"ok": False, "error": _refuse(c)}
    if quote(uid, keys) != items:
        return {"ok": False, "error": "The price just changed. Look at the new price and try again."}

    def book_it(conn):
        _ensure(conn)
        tag, now = economy._TAG.get(), time.time()
        for i in items:
            if i["lot"] and conn.execute("UPDATE market_lots SET used = ?, used_ts = ? WHERE id = ? AND used IS NULL",
                                         (tag, now, i["lot"])).rowcount != 1:
                raise _Stop("The price just changed. Look at the new price and try again.")
            _trade(conn, uid, i["key"], "sell", i["value"], 1.0 if i["lot"] else .5)
    try:
        err, total = economy.sell_cards(uid, [(i["key"], i["value"]) for i in items], bench_order, extra=book_it)
    except _Stop as e:
        err, total = str(e), 0
    return {"ok": False, "error": err} if err else {"ok": True, "total": total}


def undo_sale(conn, tag: str) -> None:
    """rcundo took a quick sell back: the lots are unsold again and the sale is no demand any more."""
    _ensure(conn)
    conn.execute("UPDATE market_lots SET used = NULL, used_ts = NULL WHERE used = ?", (tag,))
    conn.execute("DELETE FROM market_trades WHERE tag = ?", (tag,))


# ── orders ────────────────────────────────────────────────────────────────────
@economy._tagged("market")
def cancel(user_id, order_id: int) -> dict:
    def go(conn):
        if economy.AUCTION_LOCK:
            raise _Stop("The Live Auction is running. The market opens again when it ends.")
        r = conn.execute("SELECT * FROM market_orders WHERE id = ? AND user_id = ? AND status = 'open'",
                         (int(order_id), int(user_id))).fetchone()
        if r is None:
            raise _Stop("That order is not open any more.")
        _return_order(conn, r, "cancelled")
        return {"side": r["side"], "key": r["player_key"], "price": int(r["price"])}
    return _run(go)


def my_orders(user_id) -> list[dict]:
    with economy._tx() as conn:
        _ensure(conn)
        return [dict(r) for r in conn.execute("SELECT * FROM market_orders WHERE user_id = ? AND status = 'open' ORDER BY id DESC",
                                              (int(user_id),))]


@economy._tagged("market")
def expire_due() -> list[dict]:
    """Close orders that ran out of time. Returns them (for the private message)."""
    if economy.AUCTION_LOCK:
        return []
    with economy._tx() as conn:
        _ensure(conn)
        ids = [int(r["id"]) for r in conn.execute("SELECT id FROM market_orders WHERE status = 'open' AND expires <= ?", (time.time(),))]
    out = []
    for i in ids:                                        # one by one: a locked player must not stop the others
        try:
            with economy._tx() as conn:
                r = conn.execute("SELECT * FROM market_orders WHERE id = ? AND status = 'open'", (i,)).fetchone()
                if r is not None:
                    _return_order(conn, r, "expired")
                    out.append({"user": int(r["user_id"]), "side": r["side"], "key": r["player_key"], "price": int(r["price"]), "expired": True})
        except Exception as e:
            print(f"[market] order {i} not closed: {type(e).__name__}: {e}")
    return out


# ── price refresh ─────────────────────────────────────────────────────────────
def _net_demand(conn, key: str, now: float) -> float:
    want: dict[int, dict[str, float]] = {}
    for r in conn.execute("SELECT user_id, side, MAX(weight) AS w FROM market_trades WHERE player_key = ? AND ts >= ? GROUP BY user_id, side",
                          (key, now - DEMAND_HOURS * 3600)):
        want.setdefault(int(r["user_id"]), {})[r["side"]] = float(r["w"])
    for r in conn.execute("SELECT DISTINCT user_id, side FROM market_orders WHERE player_key = ? AND status = 'open' AND created <= ?",
                          (key, now - ORDER_MIN_AGE)):
        want.setdefault(int(r["user_id"]), {})[r["side"]] = 1.0
    return sum(v.get("buy", 0) - v.get("sell", 0) for v in want.values())


def next_factor(f: float, net: float) -> float:
    if abs(net) >= MIN_NET:
        f *= 1 + max(-MAX_STEP, min(MAX_STEP, STEP * net))
    elif f > 1:
        f = max(1.0, f - DRIFT)
    elif f < 1:
        f = min(1.0, f + DRIFT)
    return round(max(FLOOR, min(CEIL, f)), 5)


@economy._tagged("market")
def refresh_due(now: float | None = None) -> dict:
    """Move the price of every card whose time has come, then let the bot fill buy orders that the new
    price reaches. {"changed": n, "fills": [...]}"""
    if economy.AUCTION_LOCK:
        return {"changed": 0, "fills": []}
    now = now or time.time()
    prices = _load_factors()
    changed, fills = 0, []
    with economy._tx() as conn:
        _ensure(conn)
        due = [(r["player_key"], float(r["factor"])) for r in
               conn.execute("SELECT player_key, factor FROM market_price WHERE next_refresh <= ?", (now,))]
        new = {}
        for key, f in due:
            net = _net_demand(conn, key, now)
            nf = next_factor(f, net)
            if nf == f == 1.0 and not net and conn.execute(
                    "SELECT 1 FROM market_orders WHERE player_key = ? AND status = 'open'", (key,)).fetchone() is None:
                conn.execute("DELETE FROM market_price WHERE player_key = ?", (key,))      # quiet again
                continue
            if nf != f:
                changed += 1
                conn.execute("INSERT INTO market_history (player_key, ts, factor) VALUES (?, ?, ?)", (key, now, nf))
            conn.execute("UPDATE market_price SET factor = ?, next_refresh = ? WHERE player_key = ?",
                         (nf, now + _rng.uniform(*REFRESH_HOURS) * 3600, key))
            new[key] = nf
        conn.execute("DELETE FROM market_history WHERE ts < ?", (now - 30 * DAY,))
        conn.execute("DELETE FROM market_trades WHERE ts < ?", (now - 30 * DAY,))
    prices.update(new)
    for key in new:
        fills += _fill_from_shop(key)
    return {"changed": changed, "fills": fills}


def _fill_from_shop(key: str) -> list[dict]:
    card = card_db.get_card(key)
    if card is None or _refuse(card) or not _shop_sells(card):
        return []
    price, out = price_of(card), []
    with economy._tx() as conn:
        ids = [int(r["id"]) for r in conn.execute("SELECT id FROM market_orders WHERE player_key = ? AND side = 'buy' AND status = 'open' "
                                                  "AND price >= ? AND expires > ? ORDER BY id", (key, price, time.time()))]
    for i in ids:
        try:
            with economy._tx() as conn:
                r = conn.execute("SELECT * FROM market_orders WHERE id = ? AND status = 'open'", (i,)).fetchone()
                if r is None:
                    continue
                uid = int(r["user_id"])
                if int(r["price"]) > price:
                    economy._apply_coins(conn, uid, int(r["price"]) - price, f"Market: cheaper deal, order #{i}")
                _close(conn, i, "done", price)
                where = _deliver(conn, uid, key, price)
            out.append({"user": uid, "side": "buy", "key": key, "price": price, "where": where})
        except Exception as e:
            print(f"[market] order {i} not filled: {type(e).__name__}: {e}")
    return out


# ── reading (for the pictures) ────────────────────────────────────────────────
def _factor_at(hist: list[tuple[float, float]], t: float, first: float = 1.0) -> float:
    f = first
    for ts, v in hist:
        if ts > t:
            break
        f = v
    return f


def _history(conn, key: str) -> list[tuple[float, float]]:
    return [(float(r["ts"]), float(r["factor"])) for r in
            conn.execute("SELECT ts, factor FROM market_history WHERE player_key = ? ORDER BY ts", (key,))]


def _series(hist, days: float, n: int, now: float, base: int, current: float) -> list[int]:
    out = [round(base * _factor_at(hist, now - days * DAY * (1 - i / (n - 1)))) for i in range(n)]
    out[-1] = round(base * current)
    return out


def _counts(conn, key: str) -> dict:
    """buyers / sellers: different players with an open order or a deal in the last 24 hours (what moves the price)."""
    now = time.time()
    n = {s: int(conn.execute("SELECT COUNT(*) FROM (SELECT user_id FROM market_orders WHERE player_key = ? AND side = ? AND status = 'open' "
                             "AND expires > ? UNION SELECT user_id FROM market_trades WHERE player_key = ? AND side = ? AND ts >= ?)",
                             (key, s, now, key, s, now - DAY)).fetchone()[0]) for s in ("buy", "sell")}
    r = {s: conn.execute("SELECT MIN(price) AS lo, MAX(price) AS hi FROM market_orders WHERE player_key = ? "
                         "AND side = ? AND status = 'open' AND expires > ?", (key, s, now)).fetchone() for s in ("buy", "sell")}
    return {"buyers": n["buy"], "best_buy": r["buy"]["hi"], "sellers": n["sell"], "best_sell": r["sell"]["lo"]}


def view(key: str, user_id: int = 0) -> dict | None:
    """Everything the card page shows."""
    card = card_db.get_card(key)
    if card is None:
        return None
    key, now, f = card["playername_key"], time.time(), factor(card["playername_key"])
    base, price, shop = squad_logic.base_price(card), price_of(card), _shop_sells(card)
    with economy._tx() as conn:
        _ensure(conn)
        hist, book = _history(conn, key), _counts(conn, key)
        order = _best_sell(conn, key, int(user_id), price if shop else None)
        sold = int(conn.execute("SELECT COUNT(*) FROM market_trades WHERE player_key = ? AND side = 'buy' AND ts >= ?",
                                (key, now - 7 * DAY)).fetchone()[0])
        owned = economy._own_qty(conn, int(user_id), key) if user_id else 0
        pct = _order_pct(conn, int(order["id"])) if order is not None else BOUGHT_PCT
    lo, hi = window(card)
    now_price = int(order["price"]) if order is not None else price if shop else None
    return {"card": card, "price": price, "pct": (f / _factor_at(hist, now - DAY) - 1) * 100, "low": lo, "high": hi,
            "history": _series(hist, 7, 85, now, base, f), "sold": sold, "owned": owned, "buy_now": now_price, "sell_pct": pct, **book}


def _row(conn, card, now: float) -> dict:
    key = card["playername_key"]
    f, hist = factor(key), _history(conn, key)
    return {"card": card, "name": card["playername"], "ovr": int(card["ovr"]), "price": price_of(card),
            "pct": (f / _factor_at(hist, now - DAY) - 1) * 100, "history": _series(hist, 1, 14, now, squad_logic.base_price(card), f),
            **_counts(conn, key)}


def movers(n: int = 5) -> tuple[list[dict], list[dict]]:
    """Cards that went up / down most in the last 24 hours."""
    _load_factors()                                      # never inside an open transaction
    now = time.time()
    with economy._tx() as conn:
        _ensure(conn)
        keys = [r["player_key"] for r in conn.execute("SELECT DISTINCT player_key FROM market_history WHERE ts >= ?", (now - DAY,))]
        cards = card_db.get_cards(keys) if keys else {}
        rows = [_row(conn, c, now) for c in cards.values() if not card_db.is_event_disabled(c)]
    up = sorted((r for r in rows if r["pct"] >= .05), key=lambda r: -r["pct"])
    down = sorted((r for r in rows if r["pct"] <= -.05), key=lambda r: r["pct"])
    return up[:n], down[:n]


def most_traded(n: int = 5) -> tuple[list[dict], list[dict]]:
    """Cards bought / sold by the most different players in the last 7 days."""
    _load_factors()
    now, out = time.time(), []
    with economy._tx() as conn:
        _ensure(conn)
        for side in ("buy", "sell"):
            rows = conn.execute("SELECT player_key, COUNT(DISTINCT user_id) AS n FROM market_trades WHERE side = ? AND ts >= ? "
                                "GROUP BY player_key ORDER BY n DESC, MAX(price) DESC LIMIT ?", (side, now - 7 * DAY, n * 3)).fetchall()
            cards = card_db.get_cards([r["player_key"] for r in rows]) if rows else {}
            got = [{**_row(conn, cards[r["player_key"]], now), "players": int(r["n"])} for r in rows
                   if r["player_key"] in cards and not card_db.is_event_disabled(cards[r["player_key"]])]
            out.append(got[:n])
    return out[0], out[1]
