"""The Transfer Market was taken off again. Its open orders still hold coins and cards:
give everything back once at the start. An order that was returned is closed, so a second start does nothing."""
from __future__ import annotations

import time

import card_db
import economy


@economy._tagged("market")
def refund_open_orders() -> dict[int, dict]:
    """{user_id: {"coins": total, "cards": [name, ...]}} of what was returned now."""
    out: dict[int, dict] = {}
    with economy._tx() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'market_orders'").fetchone() is None:
            return out
        ids = [int(r["id"]) for r in conn.execute("SELECT id FROM market_orders WHERE status = 'open' ORDER BY id")]
    for i in ids:                                        # one by one: a problem with one order must not stop the others
        try:
            with economy._tx() as conn:
                r = conn.execute("SELECT * FROM market_orders WHERE id = ? AND status = 'open'", (i,)).fetchone()
                if r is None:
                    continue
                uid, key, price = int(r["user_id"]), r["player_key"], int(r["price"])
                if r["side"] == "buy":
                    economy._apply_coins(conn, uid, price, f"Market closed: order #{i}, coins back")
                elif economy._squad_count(conn, uid) < economy._limit(conn, uid):
                    economy._add_copy(conn, uid, key)
                else:
                    economy._pending_add(conn, uid, key, "market return")
                conn.execute("UPDATE market_orders SET status = 'cancelled', closed = ? WHERE id = ?", (time.time(), i))
            got = out.setdefault(uid, {"coins": 0, "cards": []})
            if r["side"] == "buy":
                got["coins"] += price
            else:
                card = card_db.get_card(key)
                got["cards"].append(card["playername"] if card else key)
        except Exception as e:
            print(f"[market] order {i} not returned: {type(e).__name__}: {e}")
    print(f"[market] returned to {len(out)} players: {sum(v['coins'] for v in out.values()):,} coins, "
          f"{sum(len(v['cards']) for v in out.values())} cards")
    return out
