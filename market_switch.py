"""Owner switches of the Transfer Market (rcmarketswitch), saved in the economy database.
    is_open()      buying and buy orders
    quick_open()   Quick Sell to the bot"""
from __future__ import annotations

import economy

_TABLES = {"open": "market_switch", "quick": "market_switch_quick"}
_state: dict[str, bool] = {}


def _ensure(conn, table: str) -> None:
    conn.execute(f"CREATE TABLE IF NOT EXISTS {table} (id INTEGER PRIMARY KEY CHECK (id = 1), open INTEGER NOT NULL)")


def _get(name: str) -> bool:
    if name not in _state:
        try:
            with economy._tx() as conn:
                _ensure(conn, _TABLES[name])
                r = conn.execute(f"SELECT open FROM {_TABLES[name]} WHERE id = 1").fetchone()
            _state[name] = bool(r[0]) if r else True
        except Exception as e:                    # a broken setting must never block the market
            print(f"[market] could not read the switch: {type(e).__name__}: {e}")
            return True
    return _state[name]


def _set(name: str, value: bool) -> None:
    with economy._tx() as conn:
        _ensure(conn, _TABLES[name])
        conn.execute(f"INSERT OR REPLACE INTO {_TABLES[name]} (id, open) VALUES (1, ?)", (1 if value else 0,))
    _state[name] = bool(value)


def is_open() -> bool:
    return _get("open")


def set_open(value: bool) -> None:
    _set("open", value)


def quick_open() -> bool:
    return _get("quick")


def set_quick(value: bool) -> None:
    _set("quick", value)
