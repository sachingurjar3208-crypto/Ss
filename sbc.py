"""Squad Building Challenges (SBC): rules and database (no Discord code here).

An admin makes an SBC with /sbc create and adds requirements with /sbc require (sbc_cog.py).
A player hands in some of their cards; if the cards meet EVERY requirement the cards are taken
away and the reward is paid, all in ONE database transaction (nothing can half-happen).

Requirement types (rtype):
    avg_ovr        average OVR of the handed-in cards is at least `value`
    min_ovr_each   every card has OVR >= value
    max_ovr_each   every card has OVR <= value
    count_ovr      at least `value` cards with OVR >= `ovr`            (e.g. 3 cards of 95+)
    event          at least `value` cards of event / card theme `text` (event_key or s2_theme)
    role           at least `value` cards of role `text` (BAT / AR / WK / BOWL)
    country        at least `value` cards of country `text`
    player         at least `value` copies of the exact card `text` (a player key, e.g. the base Virat Kohli card)
    any_event      at least `value` cards that belong to ANY event, with OVR exactly `ovr`
                   (text "min" = OVR `ovr` or higher instead of exactly)
An SBC can also cost coins (sbc.cost_coins): taken in the same transaction as the cards.
The same card can't be handed in twice unless you own 2 copies of it.

Rewards (reward_type): coins | rcp | vouchers | pack | card
    coins / rcp / vouchers : reward_qty = the amount
    pack                   : reward_value = pack type (squad_logic.PACKS key), reward_qty = how many
    card                   : reward_value = player key, reward_qty is 1
"""
from __future__ import annotations

import time

import card_db
import economy
import squad_logic as sl

RTYPES = ("avg_ovr", "min_ovr_each", "max_ovr_each", "count_ovr", "event", "role", "country", "player", "any_event")
REWARD_TYPES = ("coins", "rcp", "vouchers", "pack", "card")
ROLES = ("BAT", "AR", "WK", "BOWL")
MAX_SLOTS = 25            # most cards one SBC can ask for (a modal and a select menu hold 25)
MAX_REQS = 15             # most requirements one SBC can have


# ── Database ─────────────────────────────────────────────────────────────────

def _ensure(conn) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS sbc (
        id           INTEGER PRIMARY KEY AUTOINCREMENT,
        name         TEXT    NOT NULL,
        description  TEXT    NOT NULL DEFAULT '',
        slots        INTEGER NOT NULL,
        reward_type  TEXT    NOT NULL,
        reward_value TEXT    NOT NULL DEFAULT '',
        reward_qty   INTEGER NOT NULL DEFAULT 1,
        cost_coins   INTEGER NOT NULL DEFAULT 0,
        repeat_limit INTEGER NOT NULL DEFAULT 1,
        total_limit  INTEGER NOT NULL DEFAULT 0,
        ends_at      REAL    NOT NULL DEFAULT 0,
        enabled      INTEGER NOT NULL DEFAULT 1,
        created_at   REAL    NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sbc_req (
        id      INTEGER PRIMARY KEY AUTOINCREMENT,
        sbc_id  INTEGER NOT NULL,
        rtype   TEXT    NOT NULL,
        value   INTEGER NOT NULL DEFAULT 0,
        ovr     INTEGER NOT NULL DEFAULT 0,
        text    TEXT    NOT NULL DEFAULT '')""")
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(sbc)")}
    if "cost_coins" not in cols:
        conn.execute("ALTER TABLE sbc ADD COLUMN cost_coins INTEGER NOT NULL DEFAULT 0")
    conn.execute("""CREATE TABLE IF NOT EXISTS sbc_done (
        user_id INTEGER NOT NULL,
        sbc_id  INTEGER NOT NULL,
        times   INTEGER NOT NULL DEFAULT 0,
        last_ts REAL    NOT NULL DEFAULT 0,
        PRIMARY KEY (user_id, sbc_id))""")


def ensure_tables() -> None:
    with economy._tx() as conn:
        _ensure(conn)


def create(name: str, description: str, slots: int, reward_type: str, reward_value: str, reward_qty: int,
           repeat_limit: int, total_limit: int, ends_at: float, cost_coins: int = 0) -> int:
    with economy._tx() as conn:
        _ensure(conn)
        cur = conn.execute(
            "INSERT INTO sbc (name, description, slots, reward_type, reward_value, reward_qty, repeat_limit, "
            "total_limit, ends_at, enabled, created_at, cost_coins) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
            (name, description, int(slots), reward_type, reward_value, int(reward_qty), int(repeat_limit),
             int(total_limit), float(ends_at), time.time(), int(cost_coins)))
        return int(cur.lastrowid)


def get(sbc_id: int) -> dict | None:
    with economy._tx() as conn:
        _ensure(conn)
        row = conn.execute("SELECT * FROM sbc WHERE id = ?", (int(sbc_id),)).fetchone()
        if row is None:
            return None
        out = dict(row)
        out["reqs"] = [dict(r) for r in conn.execute(
            "SELECT * FROM sbc_req WHERE sbc_id = ? ORDER BY id", (int(sbc_id),))]
        out["completed"] = int(conn.execute(
            "SELECT COALESCE(SUM(times), 0) AS n FROM sbc_done WHERE sbc_id = ?", (int(sbc_id),)).fetchone()["n"])
        return out


def list_all(only_open: bool = False, user_id: int | None = None) -> list[dict]:
    """All SBCs (newest first). only_open = enabled and not expired. With user_id each row gets
    "my_times" = how often that user finished it."""
    now = time.time()
    with economy._tx() as conn:
        _ensure(conn)
        rows = [dict(r) for r in conn.execute("SELECT * FROM sbc ORDER BY id DESC")]
        done = {}
        if user_id is not None:
            done = {int(r["sbc_id"]): int(r["times"]) for r in conn.execute(
                "SELECT sbc_id, times FROM sbc_done WHERE user_id = ?", (int(user_id),))}
        totals = {int(r["sbc_id"]): int(r["n"]) for r in conn.execute(
            "SELECT sbc_id, SUM(times) AS n FROM sbc_done GROUP BY sbc_id")}
        for r in rows:
            r["my_times"] = done.get(int(r["id"]), 0)
            r["completed"] = totals.get(int(r["id"]), 0)
            r["reqs"] = []
    if only_open:
        rows = [r for r in rows if is_open(r)]
    return rows


def is_open(s: dict) -> bool:
    if not int(s["enabled"]):
        return False
    if float(s["ends_at"]) and time.time() >= float(s["ends_at"]):
        return False
    if int(s["total_limit"]) and int(s.get("completed", 0)) >= int(s["total_limit"]):
        return False
    return True


def add_req(sbc_id: int, rtype: str, value: int, ovr: int, text: str) -> tuple[int | None, str | None]:
    """(requirement id, None) or (None, error)."""
    with economy._tx() as conn:
        _ensure(conn)
        if conn.execute("SELECT 1 FROM sbc WHERE id = ?", (int(sbc_id),)).fetchone() is None:
            return None, "No SBC with that id."
        n = conn.execute("SELECT COUNT(*) AS n FROM sbc_req WHERE sbc_id = ?", (int(sbc_id),)).fetchone()["n"]
        if n >= MAX_REQS:
            return None, f"An SBC can have at most {MAX_REQS} requirements."
        cur = conn.execute("INSERT INTO sbc_req (sbc_id, rtype, value, ovr, text) VALUES (?, ?, ?, ?, ?)",
                           (int(sbc_id), rtype, int(value), int(ovr), text))
        return int(cur.lastrowid), None


def remove_req(sbc_id: int, req_id: int) -> bool:
    with economy._tx() as conn:
        _ensure(conn)
        return conn.execute("DELETE FROM sbc_req WHERE id = ? AND sbc_id = ?",
                            (int(req_id), int(sbc_id))).rowcount > 0


def set_enabled(sbc_id: int, enabled: bool) -> bool:
    with economy._tx() as conn:
        _ensure(conn)
        return conn.execute("UPDATE sbc SET enabled = ? WHERE id = ?",
                            (1 if enabled else 0, int(sbc_id))).rowcount > 0


def delete(sbc_id: int) -> bool:
    with economy._tx() as conn:
        _ensure(conn)
        conn.execute("DELETE FROM sbc_req WHERE sbc_id = ?", (int(sbc_id),))
        conn.execute("DELETE FROM sbc_done WHERE sbc_id = ?", (int(sbc_id),))
        return conn.execute("DELETE FROM sbc WHERE id = ?", (int(sbc_id),)).rowcount > 0


# ── Text of requirements / rewards ───────────────────────────────────────────

def req_text(r: dict) -> str:
    t, v = r["rtype"], int(r["value"])
    if t == "avg_ovr":
        return f"Team average OVR: {v}+"
    if t == "min_ovr_each":
        return f"Every card {v}+ OVR"
    if t == "max_ovr_each":
        return f"Every card {v} OVR or lower"
    if t == "count_ovr":
        return f"At least {v} card(s) with {int(r['ovr'])}+ OVR"
    if t == "event":
        return f"At least {v} card(s) from: {r['text']}"
    if t == "role":
        return f"At least {v} {r['text'].upper()} card(s)"
    if t == "country":
        return f"At least {v} card(s) from {r['text']}"
    if t == "player":
        c = card_db.get_card(r["text"])
        return f"{v}x {c['playername'] if c else r['text']} card"
    if t == "any_event":
        o = int(r["ovr"])
        return f"{v}x event card, {o}+ OVR" if r["text"] == "min" else f"{v}x event card, exactly {o} OVR"
    return t


def reward_text(s: dict) -> str:
    import emojis
    t, v, q = s["reward_type"], s["reward_value"], int(s["reward_qty"])
    if t == "coins":
        return f"{economy.fmt_coins(q)}"
    if t == "rcp":
        return f"{q:,} {emojis.RCP} RCP"
    if t == "vouchers":
        return f"{q:,} Draft Voucher(s)"
    if t == "pack":
        spec = sl.PACKS.get(v, {})
        return f"{q}x {spec.get('emoji', '')} {spec.get('label', v)}".replace("  ", " ")
    if t == "card":
        c = card_db.get_card(v)
        return f"{c['playername']} ({c['ovr']} OVR)" if c else str(v)
    return t


# ── Checking handed-in cards ─────────────────────────────────────────────────

def _matches_group(card, text: str) -> bool:
    text = (text or "").strip().lower()
    ev = str(card_db._rget(card, "event_key") or "").strip().lower()
    th = str(card_db._rget(card, "s2_theme") or "").strip().lower()
    return text in (ev, th)


def check(cards: list, s: dict) -> list[tuple[bool, str]]:
    """[(passed, text)] for the card count and every requirement of SBC `s` (cards = card rows)."""
    out: list[tuple[bool, str]] = []
    n, need = len(cards), int(s["slots"])
    out.append((n == need, f"Hand in exactly {need} card(s)  ({n}/{need})"))
    ovrs = [int(c["ovr"]) for c in cards]
    for r in s["reqs"]:
        t, v = r["rtype"], int(r["value"])
        if t == "avg_ovr":
            avg = sum(ovrs) / len(ovrs) if ovrs else 0
            ok, extra = avg >= v, f"  (yours: {avg:.1f})"
        elif t == "min_ovr_each":
            ok, extra = bool(ovrs) and min(ovrs) >= v, ""
        elif t == "max_ovr_each":
            ok, extra = bool(ovrs) and max(ovrs) <= v, ""
        elif t == "count_ovr":
            have = sum(1 for o in ovrs if o >= int(r["ovr"]))
            ok, extra = have >= v, f"  ({have}/{v})"
        elif t == "event":
            have = sum(1 for c in cards if _matches_group(c, r["text"]))
            ok, extra = have >= v, f"  ({have}/{v})"
        elif t == "role":
            have = sum(1 for c in cards if card_db.effective_role(c) == r["text"].upper())
            ok, extra = have >= v, f"  ({have}/{v})"
        elif t == "country":
            have = sum(1 for c in cards if str(card_db._rget(c, "country") or "").strip().lower()
                       == r["text"].strip().lower())
            ok, extra = have >= v, f"  ({have}/{v})"
        elif t == "player":
            have = sum(1 for c in cards if c["playername_key"] == r["text"].strip().lower())
            ok, extra = have >= v, f"  ({have}/{v})"
        elif t == "any_event":
            o = int(r["ovr"])
            have = sum(1 for c in cards if str(card_db._rget(c, "event_key") or "").strip()
                       and (int(c["ovr"]) >= o if r["text"] == "min" else int(c["ovr"]) == o))
            ok, extra = have >= v, f"  ({have}/{v})"
        else:
            ok, extra = True, ""
        out.append((bool(ok), req_text(r) + extra))
    return out


def open_error(s: dict, user_id: int) -> str | None:
    """Why this user can't do the SBC right now (not open, already done), else None."""
    if not int(s["enabled"]):
        return "This SBC is switched off."
    if float(s["ends_at"]) and time.time() >= float(s["ends_at"]):
        return "This SBC has ended."
    if int(s["total_limit"]) and int(s.get("completed", 0)) >= int(s["total_limit"]):
        return "This SBC is fully claimed."
    with economy._tx() as conn:
        _ensure(conn)
        row = conn.execute("SELECT times FROM sbc_done WHERE user_id = ? AND sbc_id = ?",
                           (int(user_id), int(s["id"]))).fetchone()
    done = int(row["times"]) if row else 0
    if int(s["repeat_limit"]) and done >= int(s["repeat_limit"]):
        return "You already completed this SBC."
    return None


# ── Completing (cards out, reward in, ONE transaction) ───────────────────────

@economy._tagged("sbc")
def complete(user_id, sbc_id: int, keys: list[str], bench_order: list[str]) -> dict:
    """Take `keys` (player keys, a key twice = 2 copies) and pay the reward.
    bench_order = the user's other cards, best OVR first: they refill XI spots that open up.
    Returns {"ok": True, "reward": text} or {"ok": False, "error": text}."""
    if economy.AUCTION_LOCK:
        return {"ok": False, "error": economy.AUCTION_LOCK_MSG}
    uid = int(user_id)
    with economy._tx() as conn:
        _ensure(conn)
        s = conn.execute("SELECT * FROM sbc WHERE id = ?", (int(sbc_id),)).fetchone()
        if s is None:
            return {"ok": False, "error": "This SBC no longer exists."}
        s = dict(s)
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return {"ok": False, "error": "You need to debut first."}
        s["completed"] = int(conn.execute("SELECT COALESCE(SUM(times), 0) AS n FROM sbc_done WHERE sbc_id = ?",
                                          (s["id"],)).fetchone()["n"])
        if not int(s["enabled"]):
            return {"ok": False, "error": "This SBC is switched off."}
        if float(s["ends_at"]) and time.time() >= float(s["ends_at"]):
            return {"ok": False, "error": "This SBC has ended."}
        if int(s["total_limit"]) and s["completed"] >= int(s["total_limit"]):
            return {"ok": False, "error": "This SBC is fully claimed."}
        row = conn.execute("SELECT times FROM sbc_done WHERE user_id = ? AND sbc_id = ?", (uid, s["id"])).fetchone()
        times = int(row["times"]) if row else 0
        if int(s["repeat_limit"]) and times >= int(s["repeat_limit"]):
            return {"ok": False, "error": "You already completed this SBC."}
        if len(keys) != int(s["slots"]):
            return {"ok": False, "error": "Wrong number of cards."}
        want: dict[str, int] = {}
        for k in keys:
            if economy.is_myplayer_key(k):
                return {"ok": False, "error": economy.MYP_MSG}
            want[k] = want.get(k, 0) + 1
        for k, n in want.items():
            if economy._own_qty(conn, uid, k) < n:
                return {"ok": False, "error": "Your squad changed. Please hand the cards in again."}
        cost = int(s.get("cost_coins") or 0)
        if cost:
            have = int(conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()["purse"])
            if have < cost:
                return {"ok": False, "error": f"You need {economy.fmt_coins(cost)} for this SBC."}
        # reward that can fail is checked BEFORE any card is taken
        rt, rv, rq = s["reward_type"], s["reward_value"], int(s["reward_qty"])
        if rt == "pack" and rv not in sl.PACKS:
            return {"ok": False, "error": "The reward pack doesn't exist any more. Nothing was taken."}
        if rt == "card" and (economy._event_disabled(rv) or card_db.get_card(rv) is None):
            return {"ok": False, "error": "The reward card isn't available right now. Nothing was taken."}

        freed: list[int] = []
        for k, n in want.items():
            slot = economy._remove_copies(conn, uid, k, n)
            if slot is not None:
                freed.append(slot)
        for slot in sorted(freed):               # best remaining bench players take the free XI spots
            for cand in bench_order:
                if economy._own_qty(conn, uid, cand) <= 0:
                    continue
                in_xi = conn.execute("SELECT 1 FROM xi WHERE user_id = ? AND player_key = ?", (uid, cand)).fetchone()
                if not in_xi and not economy._xi_has_group(conn, uid, cand):
                    conn.execute("INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)", (uid, slot, cand))
                    break

        why = f"SBC #{s['id']} {s['name']}"[:100]
        if cost:
            economy._apply_coins(conn, uid, -cost, why)
        if rt == "coins":
            economy._apply_coins(conn, uid, rq, why)
        elif rt == "rcp":
            economy._ensure_rcp_tables(conn)
            economy._rcp_change(conn, uid, rq, why)
        elif rt == "vouchers":
            economy._voucher_change(conn, uid, rq, why)
        elif rt == "pack":
            conn.execute("INSERT INTO packs (user_id, pack_type, qty) VALUES (?, ?, ?) "
                         "ON CONFLICT(user_id, pack_type) DO UPDATE SET qty = qty + excluded.qty", (uid, rv, rq))
        elif rt == "card":
            economy._add_copy(conn, uid, rv)
        conn.execute("INSERT INTO sbc_done (user_id, sbc_id, times, last_ts) VALUES (?, ?, 1, ?) "
                     "ON CONFLICT(user_id, sbc_id) DO UPDATE SET times = times + 1, last_ts = excluded.last_ts",
                     (uid, s["id"], time.time()))
    return {"ok": True, "reward": reward_text(s)}
