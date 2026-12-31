"""Coins, owned player cards, playing XI, packs and bans (economy.db).

This is also the module views.py already looks for: it calls
add_coins(), get_balance(), fmt_coins() and reward_match_winner() from here
(e.g. the fine for leaving a match, and the coins for winning one).

SAFETY RULES used everywhere in this file
- Every query is parameterised (no string-built SQL), so names typed by users
  can never change a query.
- Every change that touches more than one row runs inside ONE transaction
  opened with BEGIN IMMEDIATE. SQLite lets only one such writer in at a time,
  so two people (or one person spamming a command) can never double-spend
  coins or duplicate a card.
- Coins are integers, capped at MAX_PURSE, and spending checks the balance
  inside the same statement that deducts it.
"""

from __future__ import annotations

import contextvars
import secrets
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).parent / "economy.db"

# ── Tunable numbers ──────────────────────────────────────────────────────────
START_PURSE   = 50_000
MAX_PURSE     = 2_000_000_000
DAILY_BASE    = 5_000
# Streak bonus (daily only): paid on every 7th streak day (7, 14, 21 ...) on top of the
# normal daily coins. Every 50th day is a milestone: 3x the bonus at 50, 6x at 100, 9x at 150 ...
STREAK_BONUS          = 10_000
STREAK_EVERY          = 7
STREAK_MILESTONE_EVERY = 50
STREAK_MILESTONE_MULT  = 3      # per STREAK_MILESTONE_EVERY days
WEEKLY_REWARD = 30_000
WEEKLY_VOUCHERS = 5      # every weekly claim also gives this many vouchers
STREAK_VOUCHERS = 3      # vouchers on every 7th daily-streak day (7, 14, 21 ...). No vouchers on other days.
MONTHLY_REWARD = 100_000
LOSS_REWARD_PER_OVER = 150       # loser gets overs x this, but only in matches of LOSS_MIN_OVERS or more
LOSS_MIN_OVERS       = 10        # (10 overs = 1,500 ... 20 overs = 3,000; under 10 overs = nothing)
MATCH_REWARD_DAILY_CAP   = 10   # rewarded matches per player per 24h
MATCH_REWARD_PER_OPP_CAP = 3    # ... and against the same opponent per 24h (stops alt-account farming)
MIN_SQUAD     = 0                # cards a user must keep (0 = they may sell everything, XI too)
SQUAD_MAX     = 500              # a squad can hold this many cards (copies of the same card count too)
SQUAD_MAX_PREMIUM = 700          # ... and this many for Premium members (premium_users table)
TRADE_FEE     = 5_000            # coins EACH of the two players pays for every completed trade
WIN_REWARD_PER_OVER = 1_000      # match win = overs x this (1 over = 1,000 ... 20 overs = 20,000)
XI_SIZE       = 11
IMPACT_SUBS_MAX = 4              # how many bench players a team can nominate as Impact Player subs

DAY = 86_400
COOLDOWNS = {"daily": DAY, "weekly": 7 * DAY, "monthly": 30 * DAY}
MONTHLY_UNLOCK_AFTER_DEBUT = 30 * DAY   # monthly reward opens 1 month after debut

# Every daily / weekly / monthly claim also gives one player card. Its OVR is rolled
# from the odds below (chance out of 100,000), then a random card of that OVR is given.
REWARD_ODDS_TOTAL = 100_000
# Daily chance for every rare OVR, out of 100,000. Edit these numbers to change the odds.
# 80-99 together = 2,000 (2%, about 1 daily in 50).
DAILY_RARE_ODDS = {
    99: 1, 98: 2, 97: 3, 96: 4, 95: 5, 94: 7, 93: 9, 92: 11, 91: 13, 90: 15,
    89: 25, 88: 40, 87: 60, 86: 90, 85: 130, 84: 180, 83: 250, 82: 330, 81: 390, 80: 435,
}
# weekly / monthly are built from the older (higher) daily table, so they stay as they were
_WEEKLY_MONTHLY_BASE = {
    99: 1, 98: 5, 97: 9, 96: 12, 95: 15, 94: 20, 93: 25, 92: 28, 91: 33, 90: 35,
    89: 80, 88: 120, 87: 180, 86: 420, 85: 880, 84: 1600, 83: 2400, 82: 4000, 81: 6000, 80: 12000,
}
DAILY_75_79 = 20_000                       # (old) 75-79 together; daily is now always 75+, 75-79 = everything below 80
WEEKLY_MULT, MONTHLY_MULT = 2, 4           # weekly = daily x2, monthly = weekly x2


def _build_odds() -> dict:
    """{kind: [(lo, hi, chance), ...]}. Whatever is left of the 100,000 goes to the
    LOWEST band, so every rare chance stays exactly as written above."""
    daily = [(o, o, c) for o, c in DAILY_RARE_ODDS.items()]      # 75-79 gets the rest (daily is always 75+)
    weekly = [(o, o, c * WEEKLY_MULT) for o, c in _WEEKLY_MONTHLY_BASE.items() if o >= 84]
    monthly = [(o, o, c * MONTHLY_MULT) for o, c in _WEEKLY_MONTHLY_BASE.items() if o >= 89]
    out = {}
    for kind, bands, low in (("daily", daily, (75, 79)), ("weekly", weekly, (83, 83)), ("monthly", monthly, (88, 88))):
        rest = REWARD_ODDS_TOTAL - sum(c for _, _, c in bands)
        out[kind] = bands + [(low[0], low[1], max(0, rest))]
    return out


REWARD_ODDS = _build_odds()
# Lowest / highest OVR each reward can give (for help texts).
REWARD_CARD_OVR = {k: (min(b[0] for b in v), max(b[1] for b in v)) for k, v in REWARD_ODDS.items()}


def pick_reward_band(kind: str, ovrs_available) -> tuple[int, int] | None:
    """Roll the OVR band for a daily/weekly/monthly card. Bands with no card in the game
    are skipped (their chance is shared by the others). None = no card in any band."""
    have = set(int(o) for o in ovrs_available)
    bands = [(lo, hi, c) for lo, hi, c in REWARD_ODDS[kind] if c > 0 and any(lo <= o <= hi for o in have)]
    if not bands:
        return None
    roll = _rng.uniform(0, sum(c for _, _, c in bands))
    for lo, hi, c in bands:
        roll -= c
        if roll <= 0:
            return lo, hi
    return bands[-1][0], bands[-1][1]

_rng = secrets.SystemRandom()


def streak_bonus(streak: int) -> int:
    """Extra coins for reaching `streak` days in a row (0 on ordinary days)."""
    if streak > 0 and streak % STREAK_MILESTONE_EVERY == 0:
        return STREAK_BONUS * STREAK_MILESTONE_MULT * (streak // STREAK_MILESTONE_EVERY)
    if streak > 0 and streak % STREAK_EVERY == 0:
        return STREAK_BONUS
    return 0


def fmt_coins(n: int) -> str:
    return f"{short_coins(n)} <:rccoin:1571431001006284816>"


from coinfmt import short_coins  # noqa: E402  (shared helper)


# ── Live Auction lock ───────────────────────────────────────────────────────
# True while a Live Auction runs (auction_cog sets it). Selling, trading and the
# daily / weekly / monthly coin claims are paused, so nobody can raise coins mid-auction.
AUCTION_LOCK = False


# ── Undo support ──────────────────────────────────────────────────────────────
# Every card that enters or leaves a squad (or the waiting list) is written to card_log, every pack
# change to pack_log (by a database trigger), and coin rows carry the action's tag. That history lets
#   rcundo           a player take back their LAST sell within UNDO_SELL_SECONDS (coins go back too), and
#   admin undo       the owner roll a player back to an earlier time.
# While the owner's undo runs, that player is LOCKED: any coin / card / voucher change for them fails
# (so nothing can be sold, spent or moved in between, from any command, button or chat bid).
UNDO_SELL_SECONDS = 300
_TAG: contextvars.ContextVar = contextvars.ContextVar("econ_tag", default=None)
UNDO_LOCK: dict[int, float] = {}          # user_id -> lock expiry (time.time())


class UndoLocked(Exception):
    """Raised inside a transaction when a locked player's coins / cards / vouchers would change."""
    def __init__(self):
        super().__init__("Your account is being checked by the owner. Try again in a minute.")


def is_undo_locked(user_id) -> bool:
    exp = UNDO_LOCK.get(int(user_id))
    if exp is None:
        return False
    if exp < time.time():
        UNDO_LOCK.pop(int(user_id), None)
        return False
    return True


def _guard(uid: int) -> None:
    tag = _TAG.get() or ""
    if not tag.startswith("undo") and is_undo_locked(uid):
        raise UndoLocked()


_UNDO_READY = False


def _ensure_undo_tables(conn) -> None:
    global _UNDO_READY
    if _UNDO_READY:
        return
    conn.execute("CREATE TABLE IF NOT EXISTS card_log (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                 "player_key TEXT NOT NULL, delta INTEGER NOT NULL, place TEXT NOT NULL, tag TEXT, ts REAL NOT NULL, "
                 "undone INTEGER NOT NULL DEFAULT 0)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_card_log_user ON card_log (user_id, ts)")
    conn.execute("CREATE TABLE IF NOT EXISTS pack_log (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                 "pack_type TEXT NOT NULL, delta INTEGER NOT NULL, ts REAL NOT NULL, undone INTEGER NOT NULL DEFAULT 0)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_pack_log_user ON pack_log (user_id, ts)")
    conn.execute("CREATE TABLE IF NOT EXISTS undo_meta (key TEXT PRIMARY KEY, value TEXT)")
    conn.execute("CREATE TABLE IF NOT EXISTS undo_done (tag TEXT PRIMARY KEY, ts REAL NOT NULL)")
    conn.execute("INSERT OR IGNORE INTO undo_meta (key, value) VALUES ('history_since', ?)", (str(time.time()),))
    for table in ("ledger", "voucher_log"):
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if not cols:
            continue
        if "tag" not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN tag TEXT")
        if "undone" not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN undone INTEGER NOT NULL DEFAULT 0")
    # packs are changed from many files: a trigger logs every change wherever it comes from
    conn.execute("""CREATE TRIGGER IF NOT EXISTS trg_pack_ins AFTER INSERT ON packs BEGIN
                    INSERT INTO pack_log (user_id, pack_type, delta, ts)
                    VALUES (NEW.user_id, NEW.pack_type, NEW.qty, (julianday('now') - 2440587.5) * 86400.0); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS trg_pack_upd AFTER UPDATE OF qty ON packs WHEN NEW.qty != OLD.qty BEGIN
                    INSERT INTO pack_log (user_id, pack_type, delta, ts)
                    VALUES (NEW.user_id, NEW.pack_type, NEW.qty - OLD.qty, (julianday('now') - 2440587.5) * 86400.0); END""")
    conn.execute("""CREATE TRIGGER IF NOT EXISTS trg_pack_del AFTER DELETE ON packs BEGIN
                    INSERT INTO pack_log (user_id, pack_type, delta, ts)
                    VALUES (OLD.user_id, OLD.pack_type, -OLD.qty, (julianday('now') - 2440587.5) * 86400.0); END""")
    _UNDO_READY = True


def _tagged(prefix: str):
    """Give every coin / card row written by this action one shared tag (sell:abc123, trade:...)."""
    def wrap(fn):
        def inner(*a, **kw):
            if _TAG.get():                                   # already inside a tagged action
                return fn(*a, **kw)
            token = _TAG.set(f"{prefix}:{secrets.token_hex(6)}")
            try:
                return fn(*a, **kw)
            finally:
                _TAG.reset(token)
        inner.__name__, inner.__doc__ = fn.__name__, fn.__doc__
        return inner
    return wrap


def _log_card(conn, uid: int, key: str, delta: int, place: str) -> None:
    if not delta:
        return
    _ensure_undo_tables(conn)
    conn.execute("INSERT INTO card_log (user_id, player_key, delta, place, tag, ts) VALUES (?, ?, ?, ?, ?, ?)",
                 (uid, key, int(delta), place, _TAG.get(), time.time()))
AUCTION_LOCK_MSG = "The Live Auction is running. Selling, trading and coin claims are paused until it ends."


# ── Connection / transaction helpers ────────────────────────────────────────

def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)  # manual transactions
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    if not _MIGRATED:
        _migrate(conn)
    return conn


_MIGRATED = False


def _migrate(conn: sqlite3.Connection) -> None:
    """One-time upgrades of old databases (run on the first connection):
    owned.qty / pending_cards.qty = copies of the same card (duplicates are kept now),
    premium_users = who gets the bigger squad limit."""
    global _MIGRATED
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(owned)")}
        if not cols:
            return                                   # fresh database: init_economy_db creates everything
        if "qty" not in cols:
            conn.execute("ALTER TABLE owned ADD COLUMN qty INTEGER NOT NULL DEFAULT 1")
        pcols = {r[1] for r in conn.execute("PRAGMA table_info(pending_cards)")}
        if pcols and "qty" not in pcols:
            conn.execute("ALTER TABLE pending_cards ADD COLUMN qty INTEGER NOT NULL DEFAULT 1")
        conn.execute("CREATE TABLE IF NOT EXISTS premium_users (user_id INTEGER PRIMARY KEY, ts REAL NOT NULL)")
        _MIGRATED = True
    except sqlite3.Error as e:
        print(f"[economy] migration skipped for now: {e}")


@contextmanager
def _tx():
    """One atomic transaction: everything inside is saved together or not at all."""
    conn = _conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    finally:
        conn.close()


def _uid(user_id) -> int:
    return int(user_id)


def init_economy_db() -> None:
    conn = _conn()
    try:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id         INTEGER PRIMARY KEY,
                team_name       TEXT    NOT NULL,
                purse           INTEGER NOT NULL DEFAULT 0,
                captain_key     TEXT,
                starter_claimed INTEGER NOT NULL DEFAULT 0,
                last_daily      REAL    NOT NULL DEFAULT 0,
                daily_streak    INTEGER NOT NULL DEFAULT 0,
                last_weekly     REAL    NOT NULL DEFAULT 0,
                last_monthly    REAL    NOT NULL DEFAULT 0,
                banned          INTEGER NOT NULL DEFAULT 0,
                ban_reason      TEXT,
                created_at      REAL    NOT NULL
            );
            CREATE TABLE IF NOT EXISTS owned (
                user_id     INTEGER NOT NULL,
                player_key  TEXT    NOT NULL,
                acquired_at REAL    NOT NULL,
                qty         INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (user_id, player_key)
            );
            CREATE TABLE IF NOT EXISTS xi (
                user_id    INTEGER NOT NULL,
                slot       INTEGER NOT NULL CHECK (slot BETWEEN 1 AND 11),
                player_key TEXT    NOT NULL,
                PRIMARY KEY (user_id, slot),
                UNIQUE (user_id, player_key)
            );
            CREATE TABLE IF NOT EXISTS packs (
                user_id   INTEGER NOT NULL,
                pack_type TEXT    NOT NULL,
                qty       INTEGER NOT NULL DEFAULT 0 CHECK (qty >= 0),
                PRIMARY KEY (user_id, pack_type)
            );
            CREATE TABLE IF NOT EXISTS bans (
                user_id INTEGER PRIMARY KEY,
                reason  TEXT,
                ts      REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reward_log (
                user_id INTEGER NOT NULL,
                opp_id  INTEGER NOT NULL,
                ts      REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_reward_log ON reward_log (user_id, ts);
            CREATE TABLE IF NOT EXISTS ledger (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       INTEGER NOT NULL,
                delta         INTEGER NOT NULL,
                reason        TEXT,
                balance_after INTEGER NOT NULL,
                ts            REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_ledger_user ON ledger (user_id, ts);
            CREATE TABLE IF NOT EXISTS impact_subs (
                user_id    INTEGER NOT NULL,
                slot       INTEGER NOT NULL CHECK (slot BETWEEN 1 AND 4),
                player_key TEXT    NOT NULL,
                PRIMARY KEY (user_id, slot),
                UNIQUE (user_id, player_key)
            );
            CREATE TABLE IF NOT EXISTS pending_cards (
                user_id    INTEGER NOT NULL,
                player_key TEXT    NOT NULL,
                source     TEXT,
                ts         REAL    NOT NULL,
                qty        INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (user_id, player_key)
            );
            CREATE TABLE IF NOT EXISTS premium_users (
                user_id INTEGER PRIMARY KEY,
                ts      REAL    NOT NULL
            );
            CREATE TABLE IF NOT EXISTS vouchers (
                user_id INTEGER PRIMARY KEY,
                amount  INTEGER NOT NULL DEFAULT 0 CHECK (amount >= 0)
            );
            CREATE TABLE IF NOT EXISTS voucher_log (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id       INTEGER NOT NULL,
                delta         INTEGER NOT NULL,
                reason        TEXT,
                balance_after INTEGER NOT NULL,
                ts            REAL    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_voucher_log_user ON voucher_log (user_id, ts);
            CREATE TABLE IF NOT EXISTS draft_pity (
                user_id INTEGER PRIMARY KEY,
                since_a INTEGER NOT NULL DEFAULT 0 CHECK (since_a >= 0)
            );
            """
        )
        global _MIGRATED
        _MIGRATED = False
        _migrate(conn)
    finally:
        conn.close()


def _ensure_impact_subs_table(conn: sqlite3.Connection) -> None:
    """Defensive: create the table on first use too, in case
    init_economy_db() wasn't run for this deployment."""
    conn.execute(
        """CREATE TABLE IF NOT EXISTS impact_subs (
            user_id    INTEGER NOT NULL,
            slot       INTEGER NOT NULL CHECK (slot BETWEEN 1 AND 4),
            player_key TEXT    NOT NULL,
            PRIMARY KEY (user_id, slot),
            UNIQUE (user_id, player_key)
        )"""
    )


def _sync_impact_subs_with_xi(conn: sqlite3.Connection, uid: int) -> None:
    """A player who just entered the XI can't still be a bench sub — drop
    them from the Impact Player subs list if they're there."""
    _ensure_impact_subs_table(conn)
    xi = set(_xi_rows(conn, uid).values())
    if not xi:
        return
    subs = conn.execute("SELECT player_key FROM impact_subs WHERE user_id = ?", (uid,)).fetchall()
    for r in subs:
        if r["player_key"] in xi:
            conn.execute(
                "DELETE FROM impact_subs WHERE user_id = ? AND player_key = ?", (uid, r["player_key"])
            )


# ── Users ───────────────────────────────────────────────────────────────────

def get_user(user_id) -> sqlite3.Row | None:
    conn = _conn()
    try:
        return conn.execute("SELECT * FROM users WHERE user_id = ?", (_uid(user_id),)).fetchone()
    finally:
        conn.close()


def user_exists(user_id) -> bool:
    return get_user(user_id) is not None


def create_user(user_id, team_name: str) -> bool:
    """Register a new player. Returns False if they already debuted."""
    with _tx() as conn:
        cur = conn.execute(
            "INSERT OR IGNORE INTO users (user_id, team_name, purse, created_at) VALUES (?, ?, ?, ?)",
            (_uid(user_id), team_name, START_PURSE, time.time()),
        )
        if cur.rowcount == 0:
            return False
        conn.execute(
            "INSERT INTO ledger (user_id, delta, reason, balance_after, ts) VALUES (?, ?, ?, ?, ?)",
            (_uid(user_id), START_PURSE, "Debut bonus", START_PURSE, time.time()),
        )
        return True


def set_team_name(user_id, team_name: str) -> None:
    with _tx() as conn:
        conn.execute("UPDATE users SET team_name = ? WHERE user_id = ?", (team_name, _uid(user_id)))


# -- Favourite player shown on rcprofile (rcfavourite) --
def _ensure_favourite(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS profile_favourite (user_id INTEGER PRIMARY KEY, player_key TEXT NOT NULL)")


def get_favourite(user_id) -> str | None:
    conn = _conn()
    try:
        _ensure_favourite(conn)
        r = conn.execute("SELECT player_key FROM profile_favourite WHERE user_id = ?", (_uid(user_id),)).fetchone()
        return r["player_key"] if r else None
    finally:
        conn.close()


def set_favourite(user_id, player_key: str | None) -> None:
    with _tx() as conn:
        _ensure_favourite(conn)
        if player_key:
            conn.execute("INSERT INTO profile_favourite (user_id, player_key) VALUES (?, ?) "
                         "ON CONFLICT(user_id) DO UPDATE SET player_key = excluded.player_key",
                         (_uid(user_id), player_key))
        else:
            conn.execute("DELETE FROM profile_favourite WHERE user_id = ?", (_uid(user_id),))


def list_users() -> list[sqlite3.Row]:
    conn = _conn()
    try:
        return conn.execute("SELECT * FROM users").fetchall()
    finally:
        conn.close()


# ── Coins ───────────────────────────────────────────────────────────────────

def get_balance(user_id) -> int:
    row = get_user(user_id)
    return int(row["purse"]) if row else 0


def _apply_coins(conn: sqlite3.Connection, uid: int, amount: int, reason: str) -> int | None:
    """Add (or subtract) coins inside an open transaction. Returns the new
    balance, or None if the user doesn't exist."""
    row = conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()
    if row is None:
        return None
    _guard(uid)
    _ensure_undo_tables(conn)
    new_balance = min(MAX_PURSE, int(row["purse"]) + int(amount))
    conn.execute("UPDATE users SET purse = ? WHERE user_id = ?", (new_balance, uid))
    conn.execute(
        "INSERT INTO ledger (user_id, delta, reason, balance_after, ts, tag) VALUES (?, ?, ?, ?, ?, ?)",
        (uid, int(amount), (reason or "")[:120], new_balance, time.time(), _TAG.get()),
    )
    return new_balance


def add_coins(user_id, amount: int, reason: str = "") -> int:
    """Add coins (negative amount = fine; the balance may go below zero).
    Returns the new balance, or 0 if the user has not debuted."""
    with _tx() as conn:
        result = _apply_coins(conn, _uid(user_id), int(amount), reason)
        return 0 if result is None else result


def win_reward_for(overs) -> int:
    """Coins for winning a match: 1,000 per over (1 over = 1,000 ... 20 overs = 20,000)."""
    try:
        return max(0, int(overs)) * WIN_REWARD_PER_OVER
    except (TypeError, ValueError):
        return 0


def loss_reward_for(overs) -> int:
    """Coins the LOSER gets: nothing under LOSS_MIN_OVERS overs, otherwise 150 per over
    (10 overs = 1,500, 15 overs = 2,250, 20 overs = 3,000)."""
    try:
        o = int(overs)
    except (TypeError, ValueError):
        return 0
    return o * LOSS_REWARD_PER_OVER if o >= LOSS_MIN_OVERS else 0


def reward_match_winner(winner_id, loser_id, overs: int = 0) -> None:
    """Called by views.py when a match finishes. The winner gets win_reward_for(overs);
    the loser loss_reward_for(overs). Coins are paid only up to
    MATCH_REWARD_DAILY_CAP matches a day, and MATCH_REWARD_PER_OPP_CAP per
    opponent, so two accounts can't farm coins by playing each other."""
    w, l = _uid(winner_id), _uid(loser_id)
    if w == l:
        return
    since = time.time() - DAY
    with _tx() as conn:
        for uid, opp, amount, reason in ((w, l, win_reward_for(overs), f"Match win ({int(overs)} over(s))"), (l, w, loss_reward_for(overs), "Match played")):
            total = conn.execute(
                "SELECT COUNT(*) AS n FROM reward_log WHERE user_id = ? AND ts > ?", (uid, since)
            ).fetchone()["n"]
            pair = conn.execute(
                "SELECT COUNT(*) AS n FROM reward_log WHERE user_id = ? AND opp_id = ? AND ts > ?",
                (uid, opp, since),
            ).fetchone()["n"]
            if amount <= 0:   # nothing to pay (e.g. loser of a short match): don't use up a daily slot
                continue
            if total >= MATCH_REWARD_DAILY_CAP or pair >= MATCH_REWARD_PER_OPP_CAP:
                continue
            conn.execute("INSERT INTO reward_log (user_id, opp_id, ts) VALUES (?, ?, ?)", (uid, opp, time.time()))
            _apply_coins(conn, uid, amount, reason)
        conn.execute("DELETE FROM reward_log WHERE ts < ?", (time.time() - 3 * DAY,))


# ── Squad limit + duplicates ────────────────────────────────────────────────
# A squad holds up to SQUAD_MAX cards (SQUAD_MAX_PREMIUM for Premium). The SAME card can be
# owned more than once (owned.qty = copies), but the XI can never hold two cards of the same
# real player (see _xi_has_group), so a copy always waits on the bench.
# A card that is a DUPLICATE, or that arrives while the squad is full, is NOT added straight
# away: it waits in `pending_cards` until the player chooses keep / sell / replace
# (see resolve_pending). Nothing is ever lost or auto-sold.

def _ensure_pending_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS pending_cards (
            user_id    INTEGER NOT NULL,
            player_key TEXT    NOT NULL,
            source     TEXT,
            ts         REAL    NOT NULL,
            qty        INTEGER NOT NULL DEFAULT 1,
            PRIMARY KEY (user_id, player_key)
        )"""
    )


def _squad_count(conn: sqlite3.Connection, uid: int) -> int:
    return int(conn.execute("SELECT COALESCE(SUM(qty), 0) AS n FROM owned WHERE user_id = ?", (uid,)).fetchone()["n"])


def _limit(conn: sqlite3.Connection, uid: int) -> int:
    """Squad limit of this user: SQUAD_MAX_PREMIUM for Premium members, else SQUAD_MAX."""
    try:
        row = conn.execute("SELECT 1 FROM premium_users WHERE user_id = ?", (uid,)).fetchone()
    except sqlite3.Error:
        row = None
    return SQUAD_MAX_PREMIUM if row is not None else SQUAD_MAX


def squad_limit(user_id) -> int:
    conn = _conn()
    try:
        return _limit(conn, _uid(user_id))
    finally:
        conn.close()


def set_premium(user_id, premium: bool) -> None:
    """Called by the bot when the Premium role is given / taken (and at start-up)."""
    with _tx() as conn:
        if premium:
            conn.execute("INSERT OR IGNORE INTO premium_users (user_id, ts) VALUES (?, ?)", (_uid(user_id), time.time()))
        else:
            conn.execute("DELETE FROM premium_users WHERE user_id = ?", (_uid(user_id),))


def sync_premium(user_ids) -> int:
    """Replace the whole Premium list (start-up scan of the role). Returns how many."""
    ids = {int(u) for u in user_ids}
    with _tx() as conn:
        conn.execute("DELETE FROM premium_users")
        now = time.time()
        for u in ids:
            conn.execute("INSERT INTO premium_users (user_id, ts) VALUES (?, ?)", (u, now))
    return len(ids)


def _own_qty(conn: sqlite3.Connection, uid: int, key: str) -> int:
    row = conn.execute("SELECT qty FROM owned WHERE user_id = ? AND player_key = ?", (uid, key)).fetchone()
    return int(row["qty"]) if row else 0


def _pending_qty(conn: sqlite3.Connection, uid: int, key: str) -> int:
    _ensure_pending_table(conn)
    row = conn.execute("SELECT qty FROM pending_cards WHERE user_id = ? AND player_key = ?", (uid, key)).fetchone()
    return int(row["qty"]) if row else 0


def _pending_total(conn: sqlite3.Connection, uid: int) -> int:
    _ensure_pending_table(conn)
    return int(conn.execute("SELECT COALESCE(SUM(qty), 0) AS n FROM pending_cards WHERE user_id = ?",
                            (uid,)).fetchone()["n"])


def _holds(conn: sqlite3.Connection, uid: int, key: str) -> bool:
    """Owns the card, or it is waiting in their pending list."""
    return _own_qty(conn, uid, key) > 0 or _pending_qty(conn, uid, key) > 0


def _pending_add(conn: sqlite3.Connection, uid: int, key: str, source: str) -> None:
    _guard(uid)
    _ensure_pending_table(conn)
    _log_card(conn, uid, key, 1, "pending")
    conn.execute(
        "INSERT INTO pending_cards (user_id, player_key, source, ts, qty) VALUES (?, ?, ?, ?, 1) "
        "ON CONFLICT(user_id, player_key) DO UPDATE SET qty = qty + 1",
        (uid, key, source, time.time()),
    )


def _pending_take(conn: sqlite3.Connection, uid: int, key: str) -> bool:
    """Remove ONE waiting copy. False if none is waiting."""
    q = _pending_qty(conn, uid, key)
    if q <= 0:
        return False
    _guard(uid)
    _log_card(conn, uid, key, -1, "pending")
    if q > 1:
        conn.execute("UPDATE pending_cards SET qty = qty - 1 WHERE user_id = ? AND player_key = ?", (uid, key))
    else:
        conn.execute("DELETE FROM pending_cards WHERE user_id = ? AND player_key = ?", (uid, key))
    return True


def _add_copy(conn: sqlite3.Connection, uid: int, key: str, fill_xi: bool = True) -> bool:
    """Add one card to the squad. A copy of a card already owned just raises qty (and stays on the
    bench). Returns True if it was a NEW card (a new owned row)."""
    _guard(uid)
    _log_card(conn, uid, key, 1, "squad")
    if _own_qty(conn, uid, key) > 0:
        conn.execute("UPDATE owned SET qty = qty + 1 WHERE user_id = ? AND player_key = ?", (uid, key))
        return False
    conn.execute("INSERT INTO owned (user_id, player_key, acquired_at, qty) VALUES (?, ?, ?, 1)",
                 (uid, key, time.time()))
    if fill_xi:
        _fill_empty_slots(conn, uid, [key])
    return True


def _wild(conn, uid: int, key: str | None, delta: int) -> None:
    """Keep bet.py's count of caught copies right (key None = the account is wiped). Never raises."""
    try:
        import bet
        bet.wild_clear(conn, uid) if key is None else bet.wild_change(conn, uid, key, delta)
    except Exception as e:
        print(f"[bet] count skipped: {type(e).__name__}: {e}")


def _remove_copies(conn: sqlite3.Connection, uid: int, key: str, n: int = 1) -> int | None:
    """Remove `n` copies of a card. Only when the LAST copy goes is the card taken out of the XI,
    the captaincy and the impact subs. Returns the XI slot that became free, or None."""
    q = _own_qty(conn, uid, key)
    if q <= 0:
        return None
    _guard(uid)
    _log_card(conn, uid, key, -min(int(n), q), "squad")
    _wild(conn, uid, key, -min(int(n), q))
    if q > n:
        conn.execute("UPDATE owned SET qty = qty - ? WHERE user_id = ? AND player_key = ?", (int(n), uid, key))
        return None
    slot_row = conn.execute("SELECT slot FROM xi WHERE user_id = ? AND player_key = ?", (uid, key)).fetchone()
    conn.execute("DELETE FROM xi WHERE user_id = ? AND player_key = ?", (uid, key))
    conn.execute("DELETE FROM owned WHERE user_id = ? AND player_key = ?", (uid, key))
    conn.execute("UPDATE users SET captain_key = NULL WHERE user_id = ? AND captain_key = ?", (uid, key))
    _ensure_impact_subs_table(conn)
    conn.execute("DELETE FROM impact_subs WHERE user_id = ? AND player_key = ?", (uid, key))
    return int(slot_row["slot"]) if slot_row is not None else None


def _event_disabled(key: str) -> bool:
    """True if this card belongs to an event that was switched off (/eventdisable):
    nobody may be given it. Never raises (a card-database hiccup must not break the economy)."""
    try:
        import card_db
        return bool(card_db.key_event_disabled(key))
    except Exception as e:
        print(f"[events] disabled-event check failed: {type(e).__name__}: {e}")
        return False


MYP_MSG = "🔒 That's a **My Player** card. It stays with its owner forever: it can't be sold, traded, bought or given."


def is_myplayer_key(key) -> bool:
    """Private Premium "My Player" card (card_db key myp_<user id>)."""
    return str(key or "").strip().lower().startswith("myp_")


UNSELLABLE_MSG = "🔒 That card is **unsellable**. It can't be sold."


def _unsellable(key: str) -> bool:
    """True when the owner marked this card unsellable (/editcard sellable:False)."""
    try:
        import card_db
        row = card_db.get_card(key)
        return row is not None and not card_db.is_sellable(row)
    except Exception as e:
        print(f"[sell] sellable check failed: {type(e).__name__}: {e}")
        return False


def _not_for_sale(key: str) -> str | None:
    """Reason a card can't be BOUGHT in the shop (event disabled / obtainable = False), else None."""
    try:
        import card_db
        row = card_db.get_card(key)
        if row is None:
            return None
        if card_db.is_event_disabled(row):
            return "This player belongs to a disabled event and can't be given to anyone right now."
        if not card_db.is_obtainable(row):
            return "This player can't be bought. It isn't available in the shop."
    except Exception as e:
        print(f"[events] shop check failed: {type(e).__name__}: {e}")
    return None


# Start of the `source` text of cards that are always free (never packs, passes, drafts, store, auction, market)
FREE_CARD_SOURCES = ("daily reward", "weekly reward", "monthly reward", "rcclaim", "top.gg vote", "ranked", "redeem",
                     "tournament", "message reward")


def _grant(conn: sqlite3.Connection, uid: int, key: str, source: str, allow_disabled: bool = False) -> str:
    """Give one card. Returns "added", "pending" or "blocked" (disabled event: nobody gets it).
    "pending" = the card waits for the player's choice (keep / sell / replace): it is a
    DUPLICATE of a card they already have, or their squad is full. Never auto-sold."""
    if is_myplayer_key(key) or (not allow_disabled and _event_disabled(key)):
        return "blocked"
    if str(source).lower().startswith(FREE_CARD_SOURCES):    # nobody can buy these: the card may be used in rcbet
        _wild(conn, uid, key, 1)
    if _holds(conn, uid, key) or _squad_count(conn, uid) >= _limit(conn, uid):
        _pending_add(conn, uid, key, source)
        return "pending"
    _add_copy(conn, uid, key)
    return "added"


def squad_count(user_id) -> int:
    conn = _conn()
    try:
        return _squad_count(conn, _uid(user_id))
    finally:
        conn.close()


def pending_info(user_id, key: str) -> dict:
    """For the keep / sell / replace prompt: {"owned": copies already owned, "waiting": copies
    waiting, "count": squad size, "limit": squad limit, "room": True if one more fits}."""
    uid = _uid(user_id)
    conn = _conn()
    try:
        n, lim = _squad_count(conn, uid), _limit(conn, uid)
        return {"owned": _own_qty(conn, uid, key), "waiting": _pending_qty(conn, uid, key),
                "count": n, "limit": lim, "room": n < lim}
    finally:
        conn.close()


def get_pending(user_id) -> list[str]:
    """Player keys waiting for the user's decision (oldest first)."""
    conn = _conn()
    try:
        _ensure_pending_table(conn)
        rows = conn.execute(
            "SELECT player_key FROM pending_cards WHERE user_id = ? ORDER BY ts", (_uid(user_id),)
        ).fetchall()
        return [r["player_key"] for r in rows]
    finally:
        conn.close()


def resolve_pending(user_id, new_key: str, action: str, replace_key: str | None = None,
                    new_value: int = 0, old_value: int = 0) -> str | None:
    """Decide what happens to ONE waiting copy of a card. None on success, else an error text.

    action "sell":    the waiting card is sold for `new_value` coins.
    action "keep":    it joins the squad (a duplicate stays on the bench) if the squad has room.
    action "replace": ONE copy of `replace_key` (one of the user's cards) is sold for `old_value`
                      coins and the waiting card takes its place (and its XI spot, if that freed up).
    """
    if AUCTION_LOCK and action in ("sell", "replace"):
        return AUCTION_LOCK_MSG
    uid = _uid(user_id)
    if action == "sell" and _unsellable(new_key):
        return UNSELLABLE_MSG
    if action == "replace" and replace_key and _unsellable(replace_key):
        return UNSELLABLE_MSG
    with _tx() as conn:
        if _pending_qty(conn, uid, new_key) <= 0:
            return "That card is no longer waiting."
        if action == "sell":
            _pending_take(conn, uid, new_key)
            _wild(conn, uid, new_key, -1)
            _apply_coins(conn, uid, int(new_value), f"Sold {new_key} (waiting card)")
            return None
        if action == "keep":
            lim = _limit(conn, uid)
            if _squad_count(conn, uid) >= lim:
                return f"Your squad is full ({lim}/{lim}). Sell it or replace a player."
            _pending_take(conn, uid, new_key)
            _add_copy(conn, uid, new_key)
            return None
        if action == "replace":
            if not replace_key or _own_qty(conn, uid, replace_key) <= 0:
                return "You don't own the player you picked to replace."
            freed = _remove_copies(conn, uid, replace_key, 1)
            _pending_take(conn, uid, new_key)
            if _add_copy(conn, uid, new_key, fill_xi=False) and freed is not None \
                    and not _xi_has_group(conn, uid, new_key):
                conn.execute("INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)", (uid, freed, new_key))
            _apply_coins(conn, uid, int(old_value), f"Sold {replace_key} (replaced)")
            return None
        return "Unknown choice."


# ── Rewards (daily / weekly / monthly) ──────────────────────────────────────

# ── owner-set reward: the next daily/weekly/monthly gives this exact card (once) ──
def _ensure_force_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS reward_force (
               user_id    INTEGER NOT NULL,
               kind       TEXT    NOT NULL,
               player_key TEXT    NOT NULL,
               set_by     INTEGER,
               ts         REAL    NOT NULL,
               PRIMARY KEY (user_id, kind)
           )"""
    )


OPEN_REWARD_USER = 0   # user_id 0 = "whoever claims this reward first gets the card"


FORCE_KINDS = ("daily", "weekly", "monthly", "claim")   # "claim" = rcclaim


def _take_forced(conn: sqlite3.Connection, uid: int, kind: str) -> str | None:
    """The owner-set card for this claim (the user's own first, then the open one), removed
    in the SAME transaction, so it is given only once and to only one person."""
    _ensure_force_table(conn)
    for who in (uid, OPEN_REWARD_USER):
        row = conn.execute("SELECT player_key FROM reward_force WHERE user_id = ? AND kind = ?", (who, kind)).fetchone()
        if row:
            conn.execute("DELETE FROM reward_force WHERE user_id = ? AND kind = ?", (who, kind))
            return row["player_key"]
    return None


def set_forced_reward(user_id, kind: str, player_key: str, set_by: int | None = None) -> None:
    """The user's NEXT `kind` claim gives `player_key` (one time, then it is removed).
    kind "pack:<pack key>" = the next pack of that type the user opens (e.g. "pack:wbbl26")."""
    if kind not in FORCE_KINDS and not kind.startswith("pack:"):
        raise ValueError("unknown reward kind")
    with _tx() as conn:
        _ensure_force_table(conn)
        conn.execute("INSERT OR REPLACE INTO reward_force (user_id, kind, player_key, set_by, ts) VALUES (?, ?, ?, ?, ?)",
                     (_uid(user_id), kind, player_key.strip().lower(), set_by, time.time()))


def clear_forced_reward(user_id, kind: str) -> bool:
    with _tx() as conn:
        _ensure_force_table(conn)
        return conn.execute("DELETE FROM reward_force WHERE user_id = ? AND kind = ?", (_uid(user_id), kind)).rowcount > 0


def get_forced_reward(user_id, kind: str) -> str | None:
    with _tx() as conn:
        _ensure_force_table(conn)
        row = conn.execute("SELECT player_key FROM reward_force WHERE user_id = ? AND kind = ?",
                           (_uid(user_id), kind)).fetchone()
        return row["player_key"] if row else None


def claim_reward(user_id, kind: str, card_pool: list[str] | None = None,
                 dupe_values: dict[str, int] | None = None) -> dict:
    """Claim a daily/weekly/monthly reward atomically: coins + one random card
    from `card_pool` (player keys already filtered to the right ovr range).
    A card the user already owns is skipped if they have any unowned one left in
    the pool; otherwise it turns into coins using `dupe_values`.
    Returns {"ok": True, "coins", "base", "bonus", "balance", "streak",
             "card": key|None, "dupe": bool, "refund": n, "pending": bool (squad full),
             "vouchers": n (weekly: 5, daily: 3 on every 7th streak day, else 0)}
    or {"ok": False, "wait": seconds_left}."""
    if kind not in COOLDOWNS:
        raise ValueError("unknown reward kind")
    if AUCTION_LOCK:
        return {"ok": False, "wait": 0, "auction": True}
    uid = _uid(user_id)
    col = f"last_{kind}"  # column name comes from the fixed COOLDOWNS keys, never from user input
    now = time.time()
    with _tx() as conn:
        row = conn.execute("SELECT * FROM users WHERE user_id = ?", (uid,)).fetchone()
        if row is None:
            return {"ok": False, "wait": 0, "missing": True}
        if kind == "monthly":
            unlock_left = MONTHLY_UNLOCK_AFTER_DEBUT - (now - float(row["created_at"]))
            if unlock_left > 0:
                return {"ok": False, "wait": int(unlock_left) + 1, "locked": True}
        left = COOLDOWNS[kind] - (now - float(row[col]))
        if left > 0:
            return {"ok": False, "wait": int(left) + 1}
        streak = int(row["daily_streak"])
        base, bonus = 0, 0
        if kind == "daily":
            # Next claim must come within 24h after the 24h cooldown ends, else the streak restarts at 1.
            last = float(row["last_daily"])
            streak = streak + 1 if last > 0 and now - last <= 2 * DAY else 1
            base, bonus = DAILY_BASE, streak_bonus(streak)
            conn.execute("UPDATE users SET daily_streak = ? WHERE user_id = ?", (streak, uid))
        elif kind == "weekly":
            base = WEEKLY_REWARD
        else:
            base = MONTHLY_REWARD
        coins = base + bonus
        conn.execute(f"UPDATE users SET {col} = ? WHERE user_id = ?", (now, uid))
        balance = _apply_coins(conn, uid, coins, f"{kind} reward" + (f" (streak {streak} bonus)" if bonus else ""))
        # Vouchers (same transaction as the claim: both happen or neither does).
        vouchers = 0
        if kind == "weekly":
            vouchers = WEEKLY_VOUCHERS
            _voucher_change(conn, uid, vouchers, "Weekly reward")
        elif kind == "daily" and streak > 0 and streak % STREAK_EVERY == 0:
            vouchers = STREAK_VOUCHERS
            _voucher_change(conn, uid, vouchers, f"Daily streak {streak}")
        card_key, dupe, refund, pending = None, False, 0, False
        pool = list(card_pool or [])
        forced = _take_forced(conn, uid, kind)
        if forced:   # owner-set card (see /rewardset)
            _ensure_pending_table(conn)
            card_key = forced
            pending = _grant(conn, uid, card_key, f"{kind} reward", allow_disabled=True) == "pending"
        elif pool:
            _ensure_pending_table(conn)
            owned = {r["player_key"] for r in conn.execute("SELECT player_key FROM owned WHERE user_id = ?", (uid,))}
            owned |= {r["player_key"] for r in conn.execute("SELECT player_key FROM pending_cards WHERE user_id = ?", (uid,))}
            fresh = [k for k in pool if k not in owned]
            if fresh:
                card_key = _rng.choice(fresh)
                pending = _grant(conn, uid, card_key, f"{kind} reward") == "pending"
            else:   # every card of the range is owned already: a duplicate, the player decides
                card_key = _rng.choice(pool)
                pending = _grant(conn, uid, card_key, f"{kind} reward") == "pending"
        return {"ok": True, "coins": coins, "base": base, "bonus": bonus, "balance": balance,
                "streak": streak, "card": card_key, "dupe": dupe, "refund": refund, "pending": pending,
                "vouchers": vouchers}


# ── rcclaim: a free random card every hour ──────────────────────────────────
# Cooldown: 60 min for normal users, 35 min for Premium (the cog picks which).
CLAIM_COOLDOWN = 60 * 60
CLAIM_COOLDOWN_PREMIUM = 35 * 60

# 60-75 OVR cards share the leftover chance and are picked at random (no table needed).
CLAIM_LOW_RANGE = (60, 75)

# Chance in % for every higher OVR. Edit these numbers to change the odds.
# 76-83: the higher the OVR, the lower the chance.  84-88: fixed rare chances.
# Everything that is NOT listed here (the rest of the 100%) gives a 60-75 card.
# 80-88 together = 2% (about 1 claim in 50).
CLAIM_RARITY = {
    76: 10.0, 77: 7.0, 78: 5.0, 79: 3.5, 80: 0.6, 81: 0.45, 82: 0.35, 83: 0.25,
    84: 0.15, 85: 0.10, 86: 0.06, 87: 0.03, 88: 0.01,
}


def _ensure_claim_column(conn: sqlite3.Connection) -> None:
    """Adds users.last_claim on old databases (init_economy_db isn't run at start-up)."""
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
    if "last_claim" not in cols:
        conn.execute("ALTER TABLE users ADD COLUMN last_claim REAL NOT NULL DEFAULT 0")


def _roll_claim_ovr() -> int | None:
    """Returns the OVR that was rolled (76-88), or None = a 60-75 card."""
    r = _rng.random() * 100
    acc = 0.0
    for ovr, pct in sorted(CLAIM_RARITY.items()):
        acc += pct
        if r < acc:
            return ovr
    return None


def _claim_pool(by_ovr: dict[int, list[str]], ovr: int | None) -> list[str]:
    """Cards for the rolled OVR. If there are no cards at that OVR yet, step down to the
    next lower rated one (never below 76), then to the 60-75 group."""
    if ovr is not None:
        for o in range(ovr, CLAIM_LOW_RANGE[1], -1):
            if by_ovr.get(o):
                return list(by_ovr[o])
    lo, hi = CLAIM_LOW_RANGE
    return [k for o in range(lo, hi + 1) for k in by_ovr.get(o, [])]


# ── small per-user preferences (e.g. Premium XI background on/off) ─────────
def _ensure_prefs(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS user_prefs (user_id TEXT NOT NULL, key TEXT NOT NULL, "
                 "value TEXT, PRIMARY KEY (user_id, key))")


def get_pref(user_id, key: str, default: str | None = None) -> str | None:
    with _tx() as conn:
        _ensure_prefs(conn)
        row = conn.execute("SELECT value FROM user_prefs WHERE user_id = ? AND key = ?", (_uid(user_id), key)).fetchone()
    return row["value"] if row else default


def set_pref(user_id, key: str, value: str | None) -> None:
    with _tx() as conn:
        _ensure_prefs(conn)
        if value is None:
            conn.execute("DELETE FROM user_prefs WHERE user_id = ? AND key = ?", (_uid(user_id), key))
        else:
            conn.execute("INSERT INTO user_prefs (user_id, key, value) VALUES (?, ?, ?) "
                         "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value", (_uid(user_id), key, value))


def claim_card(user_id, cooldown: int, by_ovr: dict[int, list[str]],
               dupe_values: dict[str, int] | None = None) -> dict:
    """rcclaim: one random card, once per `cooldown` seconds, all in one transaction.

    `by_ovr` maps OVR -> player keys. A card the user already has is skipped when
    an unowned one exists at the rolled OVR; otherwise it turns into coins
    (`dupe_values`). Squad full (25) -> the card waits in pending_cards, so the
    sell / replace buttons appear.
    Returns {"ok": True, "card", "ovr", "dupe", "refund", "pending", "balance"}
    or {"ok": False, "wait": seconds} / {"ok": False, "missing": True} / {"ok": False, "empty": True}."""
    uid = _uid(user_id)
    now = time.time()
    with _tx() as conn:
        _ensure_claim_column(conn)
        row = conn.execute("SELECT purse, last_claim FROM users WHERE user_id = ?", (uid,)).fetchone()
        if row is None:
            return {"ok": False, "missing": True, "wait": 0}
        left = cooldown - (now - float(row["last_claim"]))
        if left > 0:
            return {"ok": False, "wait": int(left) + 1}
        forced = _take_forced(conn, uid, "claim")
        if forced:   # owner-set card (see /rewardset)
            _ensure_pending_table(conn)
            pending = _grant(conn, uid, forced, "rcclaim", allow_disabled=True) == "pending"
            conn.execute("UPDATE users SET last_claim = ? WHERE user_id = ?", (now, uid))
            return {"ok": True, "card": forced, "dupe": False, "refund": 0, "pending": pending, "balance": int(row["purse"])}
        pool = _claim_pool(by_ovr, _roll_claim_ovr())
        if not pool:
            return {"ok": False, "empty": True, "wait": 0}   # no cards exist: cooldown NOT used
        _ensure_pending_table(conn)
        owned = {r["player_key"] for r in conn.execute("SELECT player_key FROM owned WHERE user_id = ?", (uid,))}
        owned |= {r["player_key"] for r in conn.execute("SELECT player_key FROM pending_cards WHERE user_id = ?", (uid,))}
        fresh = [k for k in pool if k not in owned]
        balance = int(row["purse"])
        dupe, refund, pending = False, 0, False
        if fresh:
            key = _rng.choice(fresh)
            pending = _grant(conn, uid, key, "rcclaim") == "pending"
        else:   # all owned already: a duplicate, the player decides (keep / sell / replace)
            key = _rng.choice(pool)
            pending = _grant(conn, uid, key, "rcclaim") == "pending"
        conn.execute("UPDATE users SET last_claim = ? WHERE user_id = ?", (now, uid))
        return {"ok": True, "card": key, "dupe": dupe, "refund": refund, "pending": pending, "balance": balance}


# ── rccd: read-only snapshot of every claim cooldown ─────────────────────────

def reward_cooldowns(user_id, premium: bool = False) -> dict | None:
    """For `rccd`: seconds left on daily / weekly / monthly / rcclaim, without
    touching anything (pure read, no transaction). None if the user hasn't
    debuted. `monthly_locked` is the extra wait before the monthly reward
    unlocks at all (1 month after debut) and is separate from `monthly`."""
    uid = _uid(user_id)
    conn = _conn()
    try:
        _ensure_claim_column(conn)
        row = conn.execute(
            "SELECT last_daily, last_weekly, last_monthly, last_claim, created_at "
            "FROM users WHERE user_id = ?", (uid,),
        ).fetchone()
    finally:
        conn.close()
    if row is None:
        return None
    now = time.time()

    def left(col: str, cooldown: int) -> int:
        return max(0, int(cooldown - (now - float(row[col]))) )

    claim_cooldown = CLAIM_COOLDOWN_PREMIUM if premium else CLAIM_COOLDOWN
    return {
        "daily": left("last_daily", COOLDOWNS["daily"]),
        "weekly": left("last_weekly", COOLDOWNS["weekly"]),
        "monthly": left("last_monthly", COOLDOWNS["monthly"]),
        "monthly_locked": max(0, int(MONTHLY_UNLOCK_AFTER_DEBUT - (now - float(row["created_at"])))),
        "claim": left("last_claim", claim_cooldown),
        "claim_cooldown": claim_cooldown,
    }


# ── Owned cards ─────────────────────────────────────────────────────────────

def owned_keys(user_id) -> list[str]:
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT player_key FROM owned WHERE user_id = ? ORDER BY acquired_at", (_uid(user_id),)
        ).fetchall()
        return [r["player_key"] for r in rows]
    finally:
        conn.close()


def owned_counts(user_id) -> dict[str, int]:
    """{player_key: copies} of everything the user owns."""
    conn = _conn()
    try:
        return {r["player_key"]: int(r["qty"]) for r in conn.execute(
            "SELECT player_key, qty FROM owned WHERE user_id = ?", (_uid(user_id),))}
    finally:
        conn.close()


def owns(user_id, player_key: str) -> bool:
    conn = _conn()
    try:
        return conn.execute(
            "SELECT 1 FROM owned WHERE user_id = ? AND player_key = ?", (_uid(user_id), player_key)
        ).fetchone() is not None
    finally:
        conn.close()


def _xi_rows(conn: sqlite3.Connection, uid: int) -> dict[int, str]:
    rows = conn.execute("SELECT slot, player_key FROM xi WHERE user_id = ?", (uid,)).fetchall()
    return {r["slot"]: r["player_key"] for r in rows}


DUPLICATE_PLAYER_MSG = "XI me ek player ka sirf ek hi card ho sakta hai. Pehle uska doosra card bench karo."


def _group_of(key: str) -> str:
    """Real-player identity of a card key (see card_db.group_key). Never raises."""
    try:
        import card_db
        return card_db.group_key_of(key)
    except Exception as e:
        print(f"[xi-group] lookup failed: {type(e).__name__}: {e}")
        return str(key).strip().lower()


def _xi_has_group(conn: sqlite3.Connection, uid: int, key: str, ignore: tuple = ()) -> bool:
    """True if the XI already holds ANOTHER card of the same real player as `key`.
    `ignore` = card keys that are leaving the XI right now (so they don't count)."""
    g = _group_of(key)
    for k in _xi_rows(conn, uid).values():
        if k == key or k in ignore:
            continue
        if _group_of(k) == g:
            return True
    return False


def _fill_empty_slots(conn: sqlite3.Connection, uid: int, keys: list[str]) -> None:
    """Put new players into the first empty XI slots, the rest stay on the bench.
    A card whose real player is already in the XI stays on the bench."""
    for key in keys:
        taken = _xi_rows(conn, uid)
        free = [s for s in range(1, XI_SIZE + 1) if s not in taken]
        if not free:
            break
        if _xi_has_group(conn, uid, key):
            continue
        conn.execute("INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)", (uid, free[0], key))


# ── XI / captain ────────────────────────────────────────────────────────────

def get_xi(user_id) -> dict[int, str]:
    """{slot: player_key} for slots 1..11 (a slot can be missing)."""
    conn = _conn()
    try:
        return _xi_rows(conn, _uid(user_id))
    finally:
        conn.close()


def set_full_xi(user_id, keys: list[str]) -> bool:
    """Replace the whole XI with `keys` (in batting order). All must be owned.
    Keys are matched ignoring case/spaces, and the key actually stored in
    `owned` is what goes into the XI."""
    uid = _uid(user_id)
    norm = [str(k).strip().lower() for k in keys]
    if len(keys) > XI_SIZE or len(set(norm)) != len(norm):
        return False
    with _tx() as conn:
        owned = {
            str(r["player_key"]).strip().lower(): r["player_key"]
            for r in conn.execute("SELECT player_key FROM owned WHERE user_id = ?", (uid,))
        }
        stored = []
        for k in norm:
            if k not in owned:
                return False
            stored.append(owned[k])
        groups = [_group_of(k) for k in stored]
        if len(set(groups)) != len(groups):
            return False   # two cards of the same real player in one XI
        conn.execute("DELETE FROM xi WHERE user_id = ?", (uid,))
        for slot, k in enumerate(stored, start=1):
            conn.execute("INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)", (uid, slot, k))
        cap = conn.execute("SELECT captain_key FROM users WHERE user_id = ?", (uid,)).fetchone()
        if cap is not None and cap["captain_key"] not in stored:
            conn.execute("UPDATE users SET captain_key = NULL WHERE user_id = ?", (uid,))
        _sync_impact_subs_with_xi(conn, uid)
        return True


def swap_players(user_id, key_a: str, key_b: str) -> str | None:
    """Swap two owned players. Both in XI -> they trade batting positions.
    One in XI, one on the bench -> the bench player takes the XI spot.
    Returns None on success or an error message."""
    uid = _uid(user_id)
    if key_a == key_b:
        return "Pick two different players."
    with _tx() as conn:
        for k in (key_a, key_b):
            if conn.execute("SELECT 1 FROM owned WHERE user_id = ? AND player_key = ?", (uid, k)).fetchone() is None:
                return "You don't own one of those players."
        xi = _xi_rows(conn, uid)
        slot_of = {v: s for s, v in xi.items()}
        sa, sb = slot_of.get(key_a), slot_of.get(key_b)
        if sa is None and sb is None:
            return "Both players are on the bench — at least one must be in your XI."
        # bench card coming in must not clash with another card of the same real player
        if (sa is None) != (sb is None):
            incoming, outgoing = (key_a, key_b) if sa is None else (key_b, key_a)
            if _xi_has_group(conn, uid, incoming, ignore=(outgoing,)):
                return DUPLICATE_PLAYER_MSG
        # Remove first, then re-insert, so the UNIQUE(player_key) rule never trips halfway.
        if sa is not None:
            conn.execute("DELETE FROM xi WHERE user_id = ? AND slot = ?", (uid, sa))
        if sb is not None:
            conn.execute("DELETE FROM xi WHERE user_id = ? AND slot = ?", (uid, sb))
        if sa is not None:
            conn.execute("INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)", (uid, sa, key_b))
        if sb is not None:
            conn.execute("INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)", (uid, sb, key_a))
        cap = conn.execute("SELECT captain_key FROM users WHERE user_id = ?", (uid,)).fetchone()
        if cap is not None and cap["captain_key"] in (key_a, key_b):
            # If the captain just moved to the bench, the captaincy is cleared.
            new_xi = set(_xi_rows(conn, uid).values())
            if cap["captain_key"] not in new_xi:
                conn.execute("UPDATE users SET captain_key = NULL WHERE user_id = ?", (uid,))
        _sync_impact_subs_with_xi(conn, uid)
        return None


def set_captain(user_id, player_key: str) -> str | None:
    uid = _uid(user_id)
    with _tx() as conn:
        if player_key not in _xi_rows(conn, uid).values():
            return "Your captain must be in your playing XI."
        conn.execute("UPDATE users SET captain_key = ? WHERE user_id = ?", (player_key, uid))
        return None


# ── Buying / selling / packs / starter ──────────────────────────────────────

def buy_card(user_id, player_key: str, price: int) -> str | None:
    """Buy one card. Returns None on success or an error message."""
    uid = _uid(user_id)
    if is_myplayer_key(player_key):
        return MYP_MSG
    blocked = _not_for_sale(player_key)
    if blocked:
        return blocked
    with _tx() as conn:
        row = conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()
        if row is None:
            return "You haven't debuted yet."
        lim = _limit(conn, uid)
        if _squad_count(conn, uid) >= lim:
            return f"Your squad is full ({lim}/{lim}). Sell a player first."
        if int(row["purse"]) < price:
            return "Not enough coins."
        _apply_coins(conn, uid, -price, f"Bought {player_key}")
        _add_copy(conn, uid, player_key)          # buying a card you own = one more copy (bench)
        return None


@_tagged("sell")
def sell_card(user_id, player_key: str, value: int, replacement_key: str | None) -> str | None:
    """Sell ONE copy of a card for `value` coins. If that was the last copy and the card was in
    the XI, the `replacement_key` (a bench player) takes its batting spot."""
    if AUCTION_LOCK:
        return AUCTION_LOCK_MSG
    if is_myplayer_key(player_key):
        return MYP_MSG
    if _unsellable(player_key):
        return UNSELLABLE_MSG
    uid = _uid(user_id)
    with _tx() as conn:
        if _own_qty(conn, uid, player_key) <= 0:
            return "You don't own that player."
        if _squad_count(conn, uid) <= MIN_SQUAD:
            return f"You must keep at least {MIN_SQUAD} players."
        freed = _remove_copies(conn, uid, player_key, 1)
        if freed is not None and replacement_key and replacement_key != player_key:
            ok = _own_qty(conn, uid, replacement_key) > 0
            in_xi = conn.execute(
                "SELECT 1 FROM xi WHERE user_id = ? AND player_key = ?", (uid, replacement_key)
            ).fetchone()
            if ok and not in_xi and not _xi_has_group(conn, uid, replacement_key):
                conn.execute("INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)",
                             (uid, freed, replacement_key))
        _apply_coins(conn, uid, value, f"Sold {player_key}")
        return None


@_tagged("sell")
def sell_cards(user_id, items: list[tuple[str, int]], bench_order: list[str]) -> tuple[str | None, int]:
    """Sell many cards in ONE transaction (all or nothing). XI players can be sold too.

    items       -> [(player_key, coins), ...]  (the same key twice = sell 2 copies)
    bench_order -> the user's remaining cards, best OVR first. Slots that open
                   up in the XI are refilled from this list.
    Returns (error, total_coins). error is None on success.
    """
    if AUCTION_LOCK:
        return AUCTION_LOCK_MSG, 0
    uid = _uid(user_id)
    if not items:
        return "Nothing to sell.", 0
    if any(is_myplayer_key(k) for k, _ in items):
        return MYP_MSG, 0
    if any(_unsellable(k) for k in {k for k, _ in items}):
        return UNSELLABLE_MSG, 0
    want: dict[str, int] = {}
    for k, _ in items:
        want[k] = want.get(k, 0) + 1
    with _tx() as conn:
        for k, n in want.items():
            if _own_qty(conn, uid, k) < n:
                return "Your squad changed. Please run the command again.", 0
        if _squad_count(conn, uid) - len(items) < MIN_SQUAD:
            return f"You must keep at least {MIN_SQUAD} players.", 0
        freed_slots: list[int] = []
        for k, n in want.items():
            slot = _remove_copies(conn, uid, k, n)
            if slot is not None:
                freed_slots.append(slot)
        # best remaining bench players take the vacated XI spots
        for slot in sorted(freed_slots):
            for cand in bench_order:
                if _own_qty(conn, uid, cand) <= 0:
                    continue
                in_xi = conn.execute(
                    "SELECT 1 FROM xi WHERE user_id = ? AND player_key = ?", (uid, cand)
                ).fetchone()
                if not in_xi and not _xi_has_group(conn, uid, cand):
                    conn.execute(
                        "INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)", (uid, slot, cand)
                    )
                    break
        total = sum(int(v) for _, v in items)
        _apply_coins(conn, uid, total, f"Multi sell ({len(items)} cards)")
        return None, total


def add_pack(user_id, pack_type: str, qty: int = 1) -> None:
    with _tx() as conn:
        conn.execute(
            "INSERT INTO packs (user_id, pack_type, qty) VALUES (?, ?, ?) "
            "ON CONFLICT(user_id, pack_type) DO UPDATE SET qty = qty + excluded.qty",
            (_uid(user_id), pack_type, int(qty)),
        )


def remove_pack(user_id, pack_type: str, qty: int | None = None) -> int:
    """(Admin) Take packs away. qty=None removes every pack of that type.
    Returns how many were actually removed (never goes below zero)."""
    uid = _uid(user_id)
    with _tx() as conn:
        row = conn.execute(
            "SELECT qty FROM packs WHERE user_id = ? AND pack_type = ?", (uid, pack_type)
        ).fetchone()
        have = int(row["qty"]) if row else 0
        take = have if qty is None else min(have, int(qty))
        if take > 0:
            conn.execute(
                "UPDATE packs SET qty = qty - ? WHERE user_id = ? AND pack_type = ?",
                (take, uid, pack_type),
            )
        return take


def get_packs(user_id) -> dict[str, int]:
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT pack_type, qty FROM packs WHERE user_id = ? AND qty > 0", (_uid(user_id),)
        ).fetchall()
        return {r["pack_type"]: int(r["qty"]) for r in rows}
    finally:
        conn.close()


# -- Packs switched OFF by an admin (`admin pack off <pack>`): still listed in rcpack, can't be bought --
def _ensure_pack_off(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS pack_off (pack_type TEXT PRIMARY KEY, since REAL NOT NULL)")


def packs_off() -> set[str]:
    """Pack keys that are currently switched off for buying."""
    conn = _conn()
    try:
        _ensure_pack_off(conn)
        return {r["pack_type"] for r in conn.execute("SELECT pack_type FROM pack_off")}
    finally:
        conn.close()


def is_pack_off(pack_type: str) -> bool:
    return str(pack_type).strip().lower() in packs_off()


def set_pack_off(pack_type: str, off: bool) -> bool:
    """Switch a pack off (True) or back on (False). Returns True if something changed."""
    key = str(pack_type).strip().lower()
    with _tx() as conn:
        _ensure_pack_off(conn)
        if off:
            cur = conn.execute("INSERT OR IGNORE INTO pack_off (pack_type, since) VALUES (?, ?)",
                               (key, time.time()))
        else:
            cur = conn.execute("DELETE FROM pack_off WHERE pack_type = ?", (key,))
        return cur.rowcount > 0


def buy_pack(user_id, pack_type: str, price: int) -> str | None:
    uid = _uid(user_id)
    with _tx() as conn:
        _ensure_pack_off(conn)
        if conn.execute("SELECT 1 FROM pack_off WHERE pack_type = ?", (str(pack_type).lower(),)).fetchone():
            return "This pack is turned off right now."
        row = conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()
        if row is None:
            return "You haven't debuted yet."
        if int(row["purse"]) < price:
            return "Not enough coins."
        _apply_coins(conn, uid, -price, f"Bought {pack_type} pack")
        conn.execute(
            "INSERT INTO packs (user_id, pack_type, qty) VALUES (?, ?, 1) "
            "ON CONFLICT(user_id, pack_type) DO UPDATE SET qty = qty + 1",
            (uid, pack_type),
        )
        return None


def open_pack(user_id, pack_type: str, keys: list[str], dupe_values: dict[str, int],
              forced: tuple | None = None) -> dict | str:
    """Use up one pack and hand over `keys`. Duplicates (and cards that don't fit) wait in
    pending_cards for the player's choice (`dupe_values` is no longer used). Returns {"new": [...], "pending": [...] (squad
    was full: waiting for sell/replace), "dupes": [...], "refund": n} or an error message."""
    uid = _uid(user_id)
    with _tx() as conn:
        cur = conn.execute(
            "UPDATE packs SET qty = qty - 1 WHERE user_id = ? AND pack_type = ? AND qty > 0",
            (uid, pack_type),
        )
        if cur.rowcount == 0:
            return "You don't have that pack."
        if forced:
            # the owner-set card (/rewardset) is used now, in the same transaction: given only once.
            # forced = (owner row: this user or OPEN_REWARD_USER, card key)
            _ensure_force_table(conn)
            gone = conn.execute("DELETE FROM reward_force WHERE user_id = ? AND kind = ? AND player_key = ?",
                                (_uid(forced[0]) if forced[0] else 0, f"pack:{pack_type}", forced[1])).rowcount
            if gone == 0:
                raise RuntimeError("forced card already used")   # someone else took the open one: roll back
        new, pending, dupes, refund = [], [], [], 0
        for k in keys:
            # duplicates are no longer sold automatically: they wait for keep / sell / replace
            status = _grant(conn, uid, k, f"{pack_type} pack")
            if status == "added":
                new.append(k)
            elif status == "pending":
                pending.append(k)
        return {"new": new, "pending": pending, "dupes": dupes, "refund": refund}


# ── Vouchers & Draft ─────────────────────────────────────────────────────────
# Safety rules (same style as coins):
#  * vouchers are integers that can NEVER go below 0 (DB CHECK + checked inside
#    the transaction), and are capped at MAX_VOUCHERS.
#  * a draft takes the vouchers, rolls the cards, hands them over and moves the
#    "guarantee" counter in ONE transaction: a crash or a button spam can never
#    give a card without paying, or charge without giving.
#  * every change is written to voucher_log (who, how many, why).

MAX_VOUCHERS = 1_000_000


def _ensure_draft_tables(conn: sqlite3.Connection) -> None:
    """Create the voucher/draft tables on first use. The live database was made
    before these existed and init_economy_db() is not run at start-up, so every
    voucher function makes sure they are there (cheap, safe to repeat, and uses
    plain execute() so it never ends a running transaction)."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS vouchers ("
        "user_id INTEGER PRIMARY KEY, amount INTEGER NOT NULL DEFAULT 0 CHECK (amount >= 0))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS voucher_log ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, delta INTEGER NOT NULL, "
        "reason TEXT, balance_after INTEGER NOT NULL, ts REAL NOT NULL)"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_voucher_log_user ON voucher_log (user_id, ts)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS draft_pity ("
        "user_id INTEGER PRIMARY KEY, since_a INTEGER NOT NULL DEFAULT 0 CHECK (since_a >= 0))"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS draft_pool_cards ("
        "player_key TEXT PRIMARY KEY, pool TEXT NOT NULL CHECK (pool IN ('A','B')), "
        "weight REAL NOT NULL CHECK (weight > 0))"
    )
    # Draft events (Halloween Draft ...): see draft_event.py
    conn.execute(
        "CREATE TABLE IF NOT EXISTS draft_event ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, event_key TEXT NOT NULL, name TEXT NOT NULL, "
        "theme TEXT NOT NULL DEFAULT 'default', start_ts REAL NOT NULL, end_ts REAL NOT NULL, "
        "active INTEGER NOT NULL DEFAULT 1, created_by INTEGER NOT NULL DEFAULT 0, "
        "pity_every INTEGER NOT NULL DEFAULT 50, odds_a REAL NOT NULL DEFAULT 3, "
        "c_min INTEGER NOT NULL DEFAULT 60, c_max INTEGER NOT NULL DEFAULT 79)"
    )
    if "odds_b" not in {r["name"] for r in conn.execute("PRAGMA table_info(draft_event)")}:
        conn.execute("ALTER TABLE draft_event ADD COLUMN odds_b REAL")      # NULL = the normal Pool B chance
    conn.execute("CREATE INDEX IF NOT EXISTS idx_draft_event_key ON draft_event (event_key, id)")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS draft_event_bg ("
        "event_key TEXT PRIMARY KEY, data BLOB NOT NULL, ts REAL NOT NULL)"
    )
    conn.execute(
        "CREATE TABLE IF NOT EXISTS draft_event_cards ("
        "event_key TEXT NOT NULL, player_key TEXT NOT NULL, "
        "pool TEXT NOT NULL CHECK (pool IN ('A','B')), weight REAL NOT NULL CHECK (weight > 0), "
        "PRIMARY KEY (event_key, player_key))"
    )
    if "auto" not in {r["name"] for r in conn.execute("PRAGMA table_info(draft_event_cards)")}:
        # auto = 1: picked by the bot (random Pool B), 0 = added by an admin with /pool add
        conn.execute("ALTER TABLE draft_event_cards ADD COLUMN auto INTEGER NOT NULL DEFAULT 0")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS draft_event_pity ("
        "event_id INTEGER NOT NULL, user_id INTEGER NOT NULL, "
        "since_a INTEGER NOT NULL DEFAULT 0 CHECK (since_a >= 0), PRIMARY KEY (event_id, user_id))"
    )
    # Pool B guarantee counter ("drafts since the last Pool B card"), added later
    for tbl in ("draft_pity", "draft_event_pity"):
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({tbl})")}
        if "since_b" not in cols:
            conn.execute(f"ALTER TABLE {tbl} ADD COLUMN since_b INTEGER NOT NULL DEFAULT 0")


def ensure_draft_tables() -> None:
    conn = _conn()
    try:
        _ensure_draft_tables(conn)
    finally:
        conn.close()


def get_vouchers(user_id) -> int:
    conn = _conn()
    try:
        _ensure_draft_tables(conn)
        row = conn.execute("SELECT amount FROM vouchers WHERE user_id = ?", (_uid(user_id),)).fetchone()
        return int(row["amount"]) if row else 0
    finally:
        conn.close()


def _voucher_change(conn: sqlite3.Connection, uid: int, delta: int, reason: str) -> int:
    """Add/remove vouchers inside an open transaction. Never below 0, never above MAX_VOUCHERS."""
    _ensure_draft_tables(conn)
    _guard(uid)
    _ensure_undo_tables(conn)
    row = conn.execute("SELECT amount FROM vouchers WHERE user_id = ?", (uid,)).fetchone()
    cur = int(row["amount"]) if row else 0
    new = max(0, min(MAX_VOUCHERS, cur + int(delta)))
    conn.execute(
        "INSERT INTO vouchers (user_id, amount) VALUES (?, ?) "
        "ON CONFLICT(user_id) DO UPDATE SET amount = excluded.amount",
        (uid, new),
    )
    conn.execute(
        "INSERT INTO voucher_log (user_id, delta, reason, balance_after, ts, tag) VALUES (?, ?, ?, ?, ?, ?)",
        (uid, new - cur, (reason or "")[:120], new, time.time(), _TAG.get()),
    )
    return new


def add_vouchers(user_id, amount: int, reason: str = "") -> int | None:
    """Give vouchers. Returns the new amount, or None if the user hasn't debuted."""
    uid = _uid(user_id)
    amount = int(amount)
    if amount <= 0:
        return None
    with _tx() as conn:
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return None
        return _voucher_change(conn, uid, amount, reason)


def remove_vouchers(user_id, amount: int, reason: str = "") -> tuple[int, int] | None:
    """Take vouchers away (stops at 0). Returns (removed, new_amount) or None if the user hasn't debuted."""
    uid = _uid(user_id)
    amount = int(amount)
    if amount <= 0:
        return None
    with _tx() as conn:
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return None
        row = conn.execute("SELECT amount FROM vouchers WHERE user_id = ?", (uid,)).fetchone()
        cur = int(row["amount"]) if row else 0
        new = _voucher_change(conn, uid, -amount, reason)
        return cur - new, new


def pool_set(pool: str, player_key: str, weight: float) -> None:
    """Put a card in Pool A or B with its chance (a card lives in ONE pool; adding again
    updates it / moves it)."""
    with _tx() as conn:
        _ensure_draft_tables(conn)
        conn.execute(
            "INSERT INTO draft_pool_cards (player_key, pool, weight) VALUES (?, ?, ?) "
            "ON CONFLICT(player_key) DO UPDATE SET pool = excluded.pool, weight = excluded.weight",
            (player_key.strip().lower(), pool, float(weight)),
        )


def pool_remove(player_key: str) -> str | None:
    """Take a card out of its pool. Returns the pool it was in, or None if it wasn't in one."""
    with _tx() as conn:
        _ensure_draft_tables(conn)
        row = conn.execute(
            "SELECT pool FROM draft_pool_cards WHERE player_key = ?", (player_key.strip().lower(),)
        ).fetchone()
        if row is None:
            return None
        conn.execute("DELETE FROM draft_pool_cards WHERE player_key = ?", (player_key.strip().lower(),))
        return row["pool"]


def pool_cards(pool: str | None = None) -> list[tuple[str, str, float]]:
    """[(pool, player_key, weight)] for Pool A / B (or one of them)."""
    conn = _conn()
    try:
        _ensure_draft_tables(conn)
        if pool:
            rows = conn.execute(
                "SELECT pool, player_key, weight FROM draft_pool_cards WHERE pool = ?", (pool,)
            ).fetchall()
        else:
            rows = conn.execute("SELECT pool, player_key, weight FROM draft_pool_cards").fetchall()
        return [(r["pool"], r["player_key"], float(r["weight"])) for r in rows]
    finally:
        conn.close()


def get_draft_pity(user_id) -> int:
    """How many drafts since the user's last Pool A card."""
    conn = _conn()
    try:
        _ensure_draft_tables(conn)
        row = conn.execute("SELECT since_a FROM draft_pity WHERE user_id = ?", (_uid(user_id),)).fetchone()
        return int(row["since_a"]) if row else 0
    finally:
        conn.close()


def _ensure_draft_force_table(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS draft_force "
                 "(user_id INTEGER NOT NULL, event_key TEXT NOT NULL, "
                 "player_key TEXT NOT NULL, ts REAL, "
                 "PRIMARY KEY (user_id, event_key))")


def _take_draft_force(conn, uid, event_key):
    """One-time owner-set card for a user's next draft (event_key "main" = the normal draft).
    The user's own setting is used first, then the open one (user_id 0 = first person who
    drafts). It is removed in the SAME transaction, so it is given only once."""
    _ensure_draft_force_table(conn)
    q = "WHERE user_id = ? AND event_key = ?"
    for who in (uid, OPEN_REWARD_USER):
        row = conn.execute("SELECT player_key FROM draft_force " + q, (who, event_key)).fetchone()
        if row is not None:
            conn.execute("DELETE FROM draft_force " + q, (who, event_key))
            return ("A", row["player_key"])
    return None


def set_forced_draft(user_id, event_key: str, player_key: str) -> None:
    """The user's NEXT draft of `event_key` gives `player_key` (one time). user_id 0 = open."""
    with _tx() as conn:
        _ensure_draft_force_table(conn)
        conn.execute("INSERT OR REPLACE INTO draft_force (user_id, event_key, player_key, ts) VALUES (?, ?, ?, ?)",
                     (_uid(user_id), event_key, player_key.strip().lower(), time.time()))


def clear_forced_draft(user_id, event_key: str) -> bool:
    with _tx() as conn:
        _ensure_draft_force_table(conn)
        return conn.execute("DELETE FROM draft_force WHERE user_id = ? AND event_key = ?",
                            (_uid(user_id), event_key)).rowcount > 0


def get_forced_draft(user_id, event_key: str) -> str | None:
    with _tx() as conn:
        _ensure_draft_force_table(conn)
        row = conn.execute("SELECT player_key FROM draft_force WHERE user_id = ? AND event_key = ?",
                           (_uid(user_id), event_key)).fetchone()
        return row["player_key"] if row else None


def draft_spin(user_id, count: int, cost_each: int, pity_at: int, roll_fn, dupe_value_fn,
               event_id: int | None = None, pity_b_at: int = 0) -> dict | str:
    """Run `count` drafts in ONE transaction. Returns a dict or an error text.

    roll_fn(force_a: bool, force_b: bool) -> (pool_letter, player_key) | None   (picks one card)
    pity_b_at: every Nth draft since the last Pool B card is a guaranteed Pool B card (0 = off).
    dupe_value_fn(player_key) -> coins given back if the card is a duplicate

    Counter: every draft adds 1 to since_a. When it reaches `pity_at` that draft
    is a guaranteed Pool A card. Any Pool A card (lucky or guaranteed) resets it.
    Result: {"results": [{"pool","key","status","refund"}], "refund": n,
             "vouchers": left, "pity": counter}

    event_id: None = the normal draft. A number = a draft EVENT run (draft_event.py): it must
    still be running (checked inside the transaction) and it has its own Pool A counter.
    """
    uid = _uid(user_id)
    count = int(count)
    cost = int(cost_each) * count
    if count <= 0 or cost <= 0:
        return "Invalid draft."
    with _tx() as conn:
        _ensure_draft_tables(conn)
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return "You haven't debuted yet."
        tag = ""
        if event_id is not None:
            erow = conn.execute(
                "SELECT event_key FROM draft_event WHERE id = ? AND active = 1 AND end_ts > ?",
                (int(event_id), time.time()),
            ).fetchone()
            if erow is None:
                return "This draft event has ended."
            tag = f" [{erow['event_key']}]"
        # Squad limit: every pack can add one card, so the squad (owned + cards already
        # waiting) must have room for ALL packs. Checked before anything is charged.
        lim = _limit(conn, uid)
        held = _squad_count(conn, uid) + _pending_total(conn, uid)
        if held + count > lim:
            need = held + count - lim
            return (
                f"Your squad limit is {lim}. You have {held} card(s) (with waiting cards) and this opens "
                f"{count} pack(s). You need to sell at least {need} card(s) first (`rcsell` / `rcpending`)."
            )
        row = conn.execute("SELECT amount FROM vouchers WHERE user_id = ?", (uid,)).fetchone()
        have = int(row["amount"]) if row else 0
        if have < cost:
            return f"Not enough vouchers (need {cost}, you have {have})."
        if event_id is None:
            prow = conn.execute("SELECT since_a, since_b FROM draft_pity WHERE user_id = ?", (uid,)).fetchone()
        else:
            prow = conn.execute(
                "SELECT since_a, since_b FROM draft_event_pity WHERE event_id = ? AND user_id = ?",
                (int(event_id), uid),
            ).fetchone()
        since = int(prow["since_a"]) if prow else 0
        since_b = int(prow["since_b"]) if prow else 0

        left = _voucher_change(conn, uid, -cost, f"Draft x{count}{tag}")
        results, seen, total_refund = [], set(), 0
        for _ in range(count):
            since += 1
            since_b += 1
            force_a = since >= int(pity_at)
            force_b = (not force_a) and int(pity_b_at) > 0 and since_b >= int(pity_b_at)
            rolled = _take_draft_force(conn, uid, tag.strip().strip("[]") or "main")
            if rolled is None:
                rolled = roll_fn(force_a, force_b)
            if rolled is None:
                # nothing could be rolled (no cards in game) -> undo everything
                raise sqlite3.Error("draft roll failed")
            pool, key = rolled
            if pool == "A":
                since = 0
            elif pool == "B":
                since_b = 0
            # a duplicate waits for keep / sell / replace (never sold automatically)
            status = _grant(conn, uid, key, f"Draft pool {pool}{tag}", allow_disabled=pool in ("A", "B"))
            seen.add(key)
            refund = 0
            results.append({"pool": pool, "key": key, "status": status, "refund": refund})
        if total_refund:
            _apply_coins(conn, uid, total_refund, f"Duplicate refund (draft x{count}{tag})")
        if event_id is None:
            conn.execute(
                "INSERT INTO draft_pity (user_id, since_a, since_b) VALUES (?, ?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET since_a = excluded.since_a, since_b = excluded.since_b",
                (uid, since, since_b),
            )
        else:
            conn.execute(
                "INSERT INTO draft_event_pity (event_id, user_id, since_a, since_b) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(event_id, user_id) DO UPDATE SET since_a = excluded.since_a, since_b = excluded.since_b",
                (int(event_id), uid, since, since_b),
            )
        return {"results": results, "refund": total_refund, "vouchers": left, "pity": since, "pity_b": since_b}


def claim_starter(user_id, keys: list[str], xi_order: list[str]) -> str | None:
    """Give the one-time starter squad and set the XI. None on success."""
    uid = _uid(user_id)
    with _tx() as conn:
        row = conn.execute("SELECT starter_claimed FROM users WHERE user_id = ?", (uid,)).fetchone()
        if row is None:
            return "You haven't debuted yet."
        if row["starter_claimed"]:
            return "You already claimed your starter pack."
        have = {r["player_key"] for r in conn.execute("SELECT player_key FROM owned WHERE user_id = ?", (uid,))}
        incoming = [k for k in dict.fromkeys(keys) if k not in have]
        lim = _limit(conn, uid)
        held = _squad_count(conn, uid)
        if held + len(incoming) > lim:
            return (
                f"Your squad would go over {lim} players. "
                f"Sell {held + len(incoming) - lim} player(s) first, then try again."
            )
        now = time.time()
        for k in keys:
            cur = conn.execute(
                "INSERT OR IGNORE INTO owned (user_id, player_key, acquired_at) VALUES (?, ?, ?)", (uid, k, now)
            )
            if cur.rowcount:
                _log_card(conn, uid, k, 1, "squad")
        conn.execute("DELETE FROM xi WHERE user_id = ?", (uid,))
        seen_groups: set[str] = set()
        slot = 0
        for k in xi_order[:XI_SIZE]:
            g = _group_of(k)
            if g in seen_groups:
                continue
            seen_groups.add(g)
            slot += 1
            conn.execute("INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)", (uid, slot, k))
        conn.execute("UPDATE users SET starter_claimed = 1 WHERE user_id = ?", (uid,))
        return None


def reset_cooldowns(user_id, starter: bool = False, weekly: bool = False, daily: bool = False) -> dict | None:
    """Owner tool (/cooldown reset). Clears the chosen cooldowns for one user.
    None if the user hasn't debuted. Otherwise {"starter", "weekly", "daily"} -> True if reset.

    - starter: lets the user claim rcstarterpack again.
    - weekly:  rcweekly is available right now.
    - daily:   rcdaily is available right now. The streak is KEPT: the 24h cooldown is
               ended but the claim still falls inside the 48h streak window.
    """
    uid = _uid(user_id)
    done = {"starter": False, "weekly": False, "daily": False}
    with _tx() as conn:
        row = conn.execute("SELECT last_daily FROM users WHERE user_id = ?", (uid,)).fetchone()
        if row is None:
            return None
        if starter:
            conn.execute("UPDATE users SET starter_claimed = 0 WHERE user_id = ?", (uid,))
            done["starter"] = True
        if weekly:
            conn.execute("UPDATE users SET last_weekly = 0 WHERE user_id = ?", (uid,))
            done["weekly"] = True
        if daily:
            last = float(row["last_daily"])
            if last > 0:   # never claimed before = nothing to reset (and no streak to lose)
                conn.execute(
                    "UPDATE users SET last_daily = ? WHERE user_id = ?",
                    (min(last, time.time() - DAY - 1), uid),
                )
            done["daily"] = True
    return done


# ── Trading ─────────────────────────────────────────────────────────────────

@_tagged("trade")
def execute_trade(a_id, a_key: str, b_id, b_key: str, fee: int = TRADE_FEE) -> str | None:
    """Swap one player each between two users, atomically. Both players pay `fee`
    coins (every trade, always). Everything is re-checked inside the transaction,
    so a stale or forged request fails."""
    if AUCTION_LOCK:
        return AUCTION_LOCK_MSG
    a, b = _uid(a_id), _uid(b_id)
    if a == b:
        return "You can't trade with yourself."
    if is_myplayer_key(a_key) or is_myplayer_key(b_key):
        return MYP_MSG
    if _event_disabled(a_key) or _event_disabled(b_key):
        return "A card of a disabled event can't be traded right now."
    with _tx() as conn:
        if _own_qty(conn, a, a_key) <= 0 or _own_qty(conn, b, b_key) <= 0:
            return "One of the players is no longer available."
        for u in (a, b):
            row = conn.execute("SELECT purse FROM users WHERE user_id = ?", (u,)).fetchone()
            if row is None or int(row["purse"]) < fee:
                return f"<@{u}> doesn't have the {short_coins(fee)} coins needed for the trade fee."
        for u in (a, b):
            _apply_coins(conn, u, -fee, "Trade fee")
        for u, out_k, in_k in ((a, a_key, b_key), (b, b_key, a_key)):
            freed = _remove_copies(conn, u, out_k, 1)       # one copy leaves
            # the card that comes in: one more copy if they already have it (stays on the bench)
            if _add_copy(conn, u, in_k, fill_xi=False) and freed is not None and not _xi_has_group(conn, u, in_k):
                conn.execute("INSERT INTO xi (user_id, slot, player_key) VALUES (?, ?, ?)", (u, freed, in_k))
        return None


# ── Owner tools: bans and gifts ─────────────────────────────────────────────

def set_banned(user_id, banned: bool, reason: str | None = None) -> bool:
    """Ban or unban a user (works even if they never debuted)."""
    uid = _uid(user_id)
    with _tx() as conn:
        if banned:
            conn.execute(
                "INSERT OR REPLACE INTO bans (user_id, reason, ts) VALUES (?, ?, ?)",
                (uid, (reason or "")[:200], time.time()),
            )
        else:
            conn.execute("DELETE FROM bans WHERE user_id = ?", (uid,))
        return True


def banned_ids() -> set[int]:
    conn = _conn()
    try:
        return {int(r["user_id"]) for r in conn.execute("SELECT user_id FROM bans")}
    finally:
        conn.close()


def give_card(user_id, player_key: str) -> bool:
    uid = _uid(user_id)
    if is_myplayer_key(player_key):
        return False
    if _event_disabled(player_key):
        return False   # the card's event is disabled: nobody gets it (the cogs explain this to the admin)
    with _tx() as conn:
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return False
        if _squad_count(conn, uid) >= _limit(conn, uid):
            return False   # squad is full
        _add_copy(conn, uid, player_key)    # already owned = one more copy on the bench
        return True


def reset_all_cards(user_id) -> int:
    """(Admin) Remove every card the user owns, clear their XI and captain.
    Coins and team name are kept. Returns how many cards were removed."""
    uid = _uid(user_id)
    with _tx() as conn:
        n = _squad_count(conn, uid)
        conn.execute("DELETE FROM owned WHERE user_id = ?", (uid,))
        _wild(conn, uid, None, 0)
        conn.execute("DELETE FROM xi WHERE user_id = ?", (uid,))
        conn.execute("UPDATE users SET captain_key = NULL WHERE user_id = ?", (uid,))
        _ensure_impact_subs_table(conn)
        conn.execute("DELETE FROM impact_subs WHERE user_id = ?", (uid,))
        return int(n)


def reset_everything(user_id) -> dict:
    """(Admin) Full wipe of a user's economy and collection: coins set to 0,
    every card and pack removed, XI / captain / impact subs / pending cards cleared.
    The debut is undone too (the user row is deleted), so the user can type rcdebut
    again and gets a fresh team, the starting purse and a new debut pack. Ban state
    lives in its own table and is kept. Returns {"cards": n, "coins": old_purse}."""
    uid = _uid(user_id)
    with _tx() as conn:
        row = conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()
        old = int(row["purse"]) if row else 0
        n = _squad_count(conn, uid)
        conn.execute("DELETE FROM owned WHERE user_id = ?", (uid,))
        _wild(conn, uid, None, 0)
        conn.execute("DELETE FROM xi WHERE user_id = ?", (uid,))
        _ensure_impact_subs_table(conn)
        conn.execute("DELETE FROM impact_subs WHERE user_id = ?", (uid,))
        _ensure_pending_table(conn)
        conn.execute("DELETE FROM pending_cards WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM packs WHERE user_id = ?", (uid,))
        _ensure_draft_tables(conn)
        conn.execute("DELETE FROM vouchers WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM draft_pity WHERE user_id = ?", (uid,))
        conn.execute("DELETE FROM draft_event_pity WHERE user_id = ?", (uid,))
        if old:
            conn.execute(
                "INSERT INTO ledger (user_id, delta, reason, balance_after, ts) VALUES (?, ?, ?, 0, ?)",
                (uid, -old, "Admin full reset", time.time()),
            )
        conn.execute("DELETE FROM users WHERE user_id = ?", (uid,))   # un-debut: rcdebut works again
        return {"cards": int(n), "coins": old}


def top_users(limit: int = 20, by: str = "coins") -> list[dict]:
    """(Admin) Top users with their purse and card count.
    by = "coins" or "cards". Each row: user_id, team_name, purse, cards."""
    order = "cards DESC, u.purse DESC" if by == "cards" else "u.purse DESC, cards DESC"
    conn = _conn()
    try:
        rows = conn.execute(
            "SELECT u.user_id, u.team_name, u.purse, "
            "(SELECT COALESCE(SUM(o.qty), 0) FROM owned o WHERE o.user_id = u.user_id) AS cards "
            f"FROM users u ORDER BY {order} LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def economy_snapshot() -> list[dict]:
    """(Admin) Every user with purse + the list of player keys they own.
    Each row: user_id, team_name, purse, keys (list[str], lower-case)."""
    conn = _conn()
    try:
        users = conn.execute("SELECT user_id, team_name, purse FROM users").fetchall()
        owned: dict = {}
        for r in conn.execute("SELECT user_id, player_key FROM owned").fetchall():
            owned.setdefault(r["user_id"], []).append(str(r["player_key"]).strip().lower())
        return [
            {"user_id": u["user_id"], "team_name": u["team_name"], "purse": int(u["purse"]),
             "keys": owned.get(u["user_id"], [])}
            for u in users
        ]
    finally:
        conn.close()


# ── Impact Player subs (bench players nominated for in-match substitution) ──

def get_impact_subs(user_id) -> dict[int, str]:
    """{slot: player_key} for this user's nominated Impact Player subs (1..4)."""
    conn = _conn()
    try:
        _ensure_impact_subs_table(conn)
        rows = conn.execute(
            "SELECT slot, player_key FROM impact_subs WHERE user_id = ?", (_uid(user_id),)
        ).fetchall()
        return {r["slot"]: r["player_key"] for r in rows}
    finally:
        conn.close()


def add_impact_sub(user_id, player_key: str) -> str | None:
    """Nominate an owned, bench (not in XI) player as an Impact Player sub.
    Returns None on success or an error message."""
    uid = _uid(user_id)
    with _tx() as conn:
        _ensure_impact_subs_table(conn)
        if conn.execute("SELECT 1 FROM owned WHERE user_id = ? AND player_key = ?", (uid, player_key)).fetchone() is None:
            return "You don't own that player."
        xi = set(_xi_rows(conn, uid).values())
        if player_key in xi:
            return "That player is in your playing XI — Impact subs must come from the bench."
        existing = conn.execute(
            "SELECT slot, player_key FROM impact_subs WHERE user_id = ?", (uid,)
        ).fetchall()
        if any(r["player_key"] == player_key for r in existing):
            return "That player is already on your Impact subs list."
        if len(existing) >= IMPACT_SUBS_MAX:
            return f"You can only nominate {IMPACT_SUBS_MAX} subs — remove one first with `rcsubs remove`."
        taken_slots = {r["slot"] for r in existing}
        slot = next(s for s in range(1, IMPACT_SUBS_MAX + 1) if s not in taken_slots)
        conn.execute(
            "INSERT INTO impact_subs (user_id, slot, player_key) VALUES (?, ?, ?)", (uid, slot, player_key)
        )
        return None


def remove_impact_sub(user_id, player_key: str) -> str | None:
    uid = _uid(user_id)
    with _tx() as conn:
        _ensure_impact_subs_table(conn)
        got = conn.execute(
            "DELETE FROM impact_subs WHERE user_id = ? AND player_key = ?", (uid, player_key)
        )
        if got.rowcount == 0:
            return "That player isn't on your Impact subs list."
        return None


def clear_impact_subs(user_id) -> None:
    uid = _uid(user_id)
    with _tx() as conn:
        _ensure_impact_subs_table(conn)
        conn.execute("DELETE FROM impact_subs WHERE user_id = ?", (uid,))


# ── RCP (premium currency, bought with real money via staff) ─────────────────
# Staff adds RCP with `admin rcp give`; players spend it in rcstore and the Signature Box (rcbox).
# Every change is written to rcp_log, and each purchase is ONE transaction:
# RCP is never taken without the item being given, or the other way round.

RCP_PREMIUM_MONTHLY = 500            # free RCP for Premium members, once every 30 days
RCP_PREMIUM_EVERY = 30 * DAY


def _ensure_rcp_tables(conn) -> None:
    """RCP lives in the Signature Box wallet (rcp_wallet / rcp_log, see sigbox.py): ONE balance for
    the store and the box. An `rcp` table from the first store version is merged into it once."""
    conn.execute("CREATE TABLE IF NOT EXISTS rcp_wallet (user_id INTEGER PRIMARY KEY, amount INTEGER NOT NULL DEFAULT 0 "
                 "CHECK (amount >= 0))")
    conn.execute("CREATE TABLE IF NOT EXISTS rcp_log (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, "
                 "delta INTEGER NOT NULL, reason TEXT, balance_after INTEGER NOT NULL, ts REAL NOT NULL)")
    conn.execute("CREATE TABLE IF NOT EXISTS rcp_premium (user_id INTEGER PRIMARY KEY, last_grant REAL NOT NULL DEFAULT 0, "
                 "expires REAL NOT NULL DEFAULT 0)")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(rcp_premium)")}
    if "staff_role" not in cols:
        # 1 = the member already had a staff-given Premium role when they bought Premium with RCP:
        # when the RCP time ends the bot must NOT remove that role.
        conn.execute("ALTER TABLE rcp_premium ADD COLUMN staff_role INTEGER NOT NULL DEFAULT 0")
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='rcp'").fetchone():
        for r in conn.execute("SELECT user_id, amount FROM rcp WHERE amount > 0").fetchall():
            conn.execute("INSERT INTO rcp_wallet (user_id, amount) VALUES (?, ?) "
                         "ON CONFLICT(user_id) DO UPDATE SET amount = amount + excluded.amount",
                         (int(r["user_id"]), int(r["amount"])))
        conn.execute("DROP TABLE rcp")


def _rcp_change(conn, uid: int, delta: int, reason: str) -> int:
    row = conn.execute("SELECT amount FROM rcp_wallet WHERE user_id = ?", (uid,)).fetchone()
    cur = int(row["amount"]) if row else 0
    new = max(0, cur + int(delta))
    conn.execute("INSERT INTO rcp_wallet (user_id, amount) VALUES (?, ?) "
                 "ON CONFLICT(user_id) DO UPDATE SET amount = excluded.amount", (uid, new))
    conn.execute("INSERT INTO rcp_log (user_id, delta, reason, balance_after, ts) VALUES (?, ?, ?, ?, ?)",
                 (uid, new - cur, (reason or "")[:120], new, time.time()))
    return new


def get_rcp(user_id) -> int:
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        row = conn.execute("SELECT amount FROM rcp_wallet WHERE user_id = ?", (_uid(user_id),)).fetchone()
        return int(row["amount"]) if row else 0


def add_rcp(user_id, amount: int, reason: str = "") -> int | None:
    """Give RCP. Returns the new balance, or None if the user hasn't debuted."""
    uid, amount = _uid(user_id), int(amount)
    if amount <= 0:
        return None
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return None
        return _rcp_change(conn, uid, amount, reason)


def remove_rcp(user_id, amount: int, reason: str = "") -> tuple[int, int] | None:
    """Take RCP away (stops at 0). Returns (removed, new_balance) or None if the user hasn't debuted."""
    uid, amount = _uid(user_id), int(amount)
    if amount <= 0:
        return None
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return None
        row = conn.execute("SELECT amount FROM rcp_wallet WHERE user_id = ?", (uid,)).fetchone()
        cur = int(row["amount"]) if row else 0
        new = _rcp_change(conn, uid, -amount, reason)
        return cur - new, new


def rcp_buy(user_id, cost: int, item: str, give: str, qty: int = 1) -> dict:
    """Spend RCP on an in-game item in ONE transaction.
    give = "vouchers" (adds qty vouchers) or "pack:<type>" (adds qty packs) or "none" (role items:
    the cog gives the role and calls rcp_refund if that fails).
    Returns {"ok": True, "balance": n} or {"ok": False, "reason": "debut"|"funds", "balance": n}."""
    uid, cost = _uid(user_id), int(cost)
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return {"ok": False, "reason": "debut", "balance": 0}
        row = conn.execute("SELECT amount FROM rcp_wallet WHERE user_id = ?", (uid,)).fetchone()
        have = int(row["amount"]) if row else 0
        if have < cost:
            return {"ok": False, "reason": "funds", "balance": have}
        new = _rcp_change(conn, uid, -cost, f"buy {item}")
        if give == "vouchers":
            _voucher_change(conn, uid, int(qty), f"RCP store: {item}")
        elif give.startswith("pack:"):
            conn.execute("INSERT INTO packs (user_id, pack_type, qty) VALUES (?, ?, ?) "
                         "ON CONFLICT(user_id, pack_type) DO UPDATE SET qty = qty + excluded.qty",
                         (uid, give[5:], int(qty)))
        elif give == "drinks":   # My Player Energy Drinks (user_prefs "myp_drinks")
            _ensure_prefs(conn)
            row = conn.execute("SELECT value FROM user_prefs WHERE user_id = ? AND key = 'myp_drinks'",
                               (uid,)).fetchone()
            try:
                cur = int(row["value"]) if row else 0
            except ValueError:
                cur = 0
            conn.execute("INSERT INTO user_prefs (user_id, key, value) VALUES (?, 'myp_drinks', ?) "
                         "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value", (uid, str(cur + int(qty))))
        return {"ok": True, "balance": new}


def rcp_refund(user_id, amount: int, item: str) -> int:
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        return _rcp_change(conn, _uid(user_id), int(amount), f"refund {item}")


def rcp_premium_bonus(user_id) -> int:
    """Give the monthly Premium RCP if 30 days passed since the last one. Returns RCP given (0 = not due)."""
    uid, now = _uid(user_id), time.time()
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return 0
        row = conn.execute("SELECT last_grant FROM rcp_premium WHERE user_id = ?", (uid,)).fetchone()
        if row and now - float(row["last_grant"]) < RCP_PREMIUM_EVERY:
            return 0
        conn.execute("INSERT INTO rcp_premium (user_id, last_grant) VALUES (?, ?) "
                     "ON CONFLICT(user_id) DO UPDATE SET last_grant = excluded.last_grant", (uid, now))
        _rcp_change(conn, uid, RCP_PREMIUM_MONTHLY, "Premium monthly RCP")
        return RCP_PREMIUM_MONTHLY


def rcp_premium_extend(user_id, days: int = 30, had_staff_role: bool = False) -> float:
    """Premium bought with RCP: push its end date (stacks on top of a running one). Returns the new end time.
    had_staff_role = the member already had the Premium role from staff (and no RCP time running):
    remembered, so the bot never removes that role when the RCP time ends."""
    uid, now = _uid(user_id), time.time()
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        row = conn.execute("SELECT expires, staff_role FROM rcp_premium WHERE user_id = ?", (uid,)).fetchone()
        running = bool(row) and float(row["expires"]) > now
        start = float(row["expires"]) if running else now
        end = start + days * DAY
        staff = int(row["staff_role"]) if (row and running) else int(bool(had_staff_role))
        conn.execute("INSERT INTO rcp_premium (user_id, expires, staff_role) VALUES (?, ?, ?) "
                     "ON CONFLICT(user_id) DO UPDATE SET expires = excluded.expires, staff_role = excluded.staff_role",
                     (uid, end, staff))
        return end


def rcp_premium_expired() -> list[int]:
    """Users whose RCP-bought Premium has ended AND whose role came only from RCP (role should be removed).
    A member who also had a staff-given role keeps it. Clears the end date of everyone whose time ended."""
    now = time.time()
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        rows = conn.execute("SELECT user_id, staff_role FROM rcp_premium WHERE expires > 0 AND expires <= ?",
                            (now,)).fetchall()
        ended = [int(r["user_id"]) for r in rows]
        if ended:
            conn.executemany("UPDATE rcp_premium SET expires = 0, staff_role = 0 WHERE user_id = ?", [(i,) for i in ended])
        return [int(r["user_id"]) for r in rows if not int(r["staff_role"])]


def rcp_premium_end(user_id) -> float:
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        row = conn.execute("SELECT expires FROM rcp_premium WHERE user_id = ?", (_uid(user_id),)).fetchone()
        return float(row["expires"]) if row else 0.0


# ── Undo ─────────────────────────────────────────────────────────────────────
def undo_history_since() -> float:
    """Time the card history started (an undo can't reach further back)."""
    with _tx() as conn:
        _ensure_undo_tables(conn)
        row = conn.execute("SELECT value FROM undo_meta WHERE key = 'history_since'").fetchone()
        return float(row["value"]) if row else time.time()


def undo_last_sell(user_id) -> dict:
    """Player undo: take back the LAST sell (one rcsell / rcms) made in the last UNDO_SELL_SECONDS.
    The cards come back to the bench and exactly the coins that sell paid are taken away.
    {"ok": True, "cards": [keys], "coins": n} or {"ok": False, "reason": none|auction|coins|squad, ...}"""
    uid, now = _uid(user_id), time.time()
    if AUCTION_LOCK:
        return {"ok": False, "reason": "auction"}
    with _tx() as conn:
        _ensure_undo_tables(conn)
        row = conn.execute(
            "SELECT tag, MAX(ts) AS t FROM card_log WHERE user_id = ? AND tag LIKE 'sell:%' AND undone = 0 AND ts >= ? "
            "GROUP BY tag ORDER BY t DESC LIMIT 1", (uid, now - UNDO_SELL_SECONDS)).fetchone()
        if not row or not row["tag"]:
            return {"ok": False, "reason": "none"}
        tag = row["tag"]
        if conn.execute("SELECT 1 FROM undo_done WHERE tag = ?", (tag,)).fetchone():
            return {"ok": False, "reason": "none"}
        cards = conn.execute("SELECT player_key, delta FROM card_log WHERE user_id = ? AND tag = ? AND undone = 0 "
                             "AND delta < 0", (uid, tag)).fetchall()
        coins = int(conn.execute("SELECT COALESCE(SUM(delta), 0) FROM ledger WHERE user_id = ? AND tag = ? AND undone = 0",
                                 (uid, tag)).fetchone()[0])
        purse = int(conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()["purse"])
        if purse < coins:
            return {"ok": False, "reason": "coins", "need": coins, "have": purse}
        back = sum(-int(r["delta"]) for r in cards)
        if _squad_count(conn, uid) + back > _limit(conn, uid):
            return {"ok": False, "reason": "squad", "limit": _limit(conn, uid)}
        token = _TAG.set(f"undo:{tag}")
        try:
            keys = []
            for r in cards:
                for _ in range(-int(r["delta"])):
                    _add_copy(conn, uid, r["player_key"], fill_xi=False)
                    keys.append(r["player_key"])
            if coins:
                _apply_coins(conn, uid, -coins, "Undo sell")
        finally:
            _TAG.reset(token)
        conn.execute("UPDATE card_log SET undone = 1 WHERE user_id = ? AND tag = ?", (uid, tag))
        conn.execute("UPDATE ledger SET undone = 1 WHERE user_id = ? AND tag = ?", (uid, tag))
        conn.execute("INSERT INTO undo_done (tag, ts) VALUES (?, ?)", (tag, now))
        return {"ok": True, "cards": keys, "coins": coins}


def _undo_rows(conn, uid: int, since: float) -> dict:
    """Everything that changed for this player since `since` and can be reversed.
    Trades are left out (the other player is involved) and listed separately; earlier undos are left out."""
    cards = conn.execute("SELECT id, player_key, delta, place, tag, ts FROM card_log WHERE user_id = ? AND ts >= ? "
                         "AND undone = 0 AND COALESCE(tag, '') NOT LIKE 'undo%' ORDER BY id DESC", (uid, since)).fetchall()
    coins = conn.execute("SELECT id, delta, reason, tag FROM ledger WHERE user_id = ? AND ts >= ? AND undone = 0 "
                         "AND COALESCE(tag, '') NOT LIKE 'undo%'", (uid, since)).fetchall()
    vouchers = conn.execute("SELECT id, delta, tag FROM voucher_log WHERE user_id = ? AND ts >= ? AND undone = 0 "
                            "AND COALESCE(tag, '') NOT LIKE 'undo%'", (uid, since)).fetchall()
    packs = conn.execute("SELECT id, pack_type, delta FROM pack_log WHERE user_id = ? AND ts >= ? AND undone = 0 "
                         "ORDER BY id DESC", (uid, since)).fetchall()
    trade = lambda r: (r["tag"] or "").startswith("trade:")
    return {"cards": [r for r in cards if not trade(r)], "coins": [r for r in coins if not trade(r)],
            "vouchers": [r for r in vouchers if not trade(r)], "packs": list(packs),
            "trades": sorted({r["tag"] for r in cards if trade(r)} | {r["tag"] for r in coins if trade(r)})}


def undo_preview(user_id, since: float) -> dict:
    uid = _uid(user_id)
    with _tx() as conn:
        _ensure_undo_tables(conn)
        rows = _undo_rows(conn, uid, since)
        gained, lost = {}, {}
        for r in rows["cards"]:
            d = gained if int(r["delta"]) > 0 else lost
            d[r["player_key"]] = d.get(r["player_key"], 0) + abs(int(r["delta"]))
        packs = {}
        for r in rows["packs"]:
            packs[r["pack_type"]] = packs.get(r["pack_type"], 0) + int(r["delta"])
        partners = []
        for t in rows["trades"]:
            other = conn.execute("SELECT DISTINCT user_id FROM card_log WHERE tag = ? AND user_id != ?", (t, uid)).fetchall()
            partners += [int(o["user_id"]) for o in other]
        purse = int(conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()["purse"])
        return {"gained": gained, "lost": lost,
                "coins": sum(int(r["delta"]) for r in rows["coins"]),
                "vouchers": sum(int(r["delta"]) for r in rows["vouchers"]),
                "packs": {k: v for k, v in packs.items() if v}, "trades": len(rows["trades"]),
                "trade_partners": sorted(set(partners)), "purse": purse}


def undo_apply(user_id, since: float, by: int) -> dict:
    """Owner undo: reverse every card / coin / voucher / pack change of this player since `since`
    (newest first), in ONE transaction. Trades are not touched. Coins may go below zero (a debt that
    blocks spending) so coins already spent can't be kept. Returns what happened."""
    uid, now = _uid(user_id), time.time()
    tag = f"undo:{by}:{secrets.token_hex(4)}"
    token = _TAG.set(tag)
    try:
        with _tx() as conn:
            _ensure_undo_tables(conn)
            rows = _undo_rows(conn, uid, since)
            removed, returned, missing = [], [], []
            for r in rows["cards"]:                       # newest first
                key, d = r["player_key"], int(r["delta"])
                if d > 0:                                 # the card came in: take it out again
                    for _ in range(d):
                        if _own_qty(conn, uid, key) > 0:
                            _remove_copies(conn, uid, key, 1)
                            removed.append(key)
                        elif _pending_take(conn, uid, key):
                            removed.append(key)
                        else:
                            missing.append(key)
                else:                                     # the card went out: give it back (bench / waiting)
                    for _ in range(-d):
                        if r["place"] == "pending":
                            _pending_add(conn, uid, key, "undo")
                        else:
                            _add_copy(conn, uid, key, fill_xi=False)
                        returned.append(key)
            coins = sum(int(r["delta"]) for r in rows["coins"])
            if coins:
                row = conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()
                new = int(row["purse"]) - coins
                conn.execute("UPDATE users SET purse = ? WHERE user_id = ?", (new, uid))
                conn.execute("INSERT INTO ledger (user_id, delta, reason, balance_after, ts, tag) VALUES (?, ?, ?, ?, ?, ?)",
                             (uid, -coins, "Owner undo", new, now, tag))
            vouchers = sum(int(r["delta"]) for r in rows["vouchers"])
            if vouchers:
                _voucher_change(conn, uid, -vouchers, "Owner undo")
            for r in rows["packs"]:                       # pack_log rows written by this undo are skipped below
                d = int(r["delta"])
                if d > 0:
                    conn.execute("UPDATE packs SET qty = MAX(0, qty - ?) WHERE user_id = ? AND pack_type = ?",
                                 (d, uid, r["pack_type"]))
                elif d < 0:
                    conn.execute("INSERT INTO packs (user_id, pack_type, qty) VALUES (?, ?, ?) "
                                 "ON CONFLICT(user_id, pack_type) DO UPDATE SET qty = qty + excluded.qty",
                                 (uid, r["pack_type"], -d))
            conn.execute("DELETE FROM packs WHERE user_id = ? AND qty <= 0", (uid,))
            ids = lambda key: [(int(r["id"]),) for r in rows[key]]
            conn.executemany("UPDATE card_log SET undone = 1 WHERE id = ?", ids("cards"))
            conn.executemany("UPDATE ledger SET undone = 1 WHERE id = ?", ids("coins"))
            conn.executemany("UPDATE voucher_log SET undone = 1 WHERE id = ?", ids("vouchers"))
            conn.executemany("UPDATE pack_log SET undone = 1 WHERE id = ?", ids("packs"))
            # this undo's own pack changes must never be undone by a later undo
            conn.execute("UPDATE pack_log SET undone = 1 WHERE user_id = ? AND ts >= ?", (uid, now - 1))
            purse = int(conn.execute("SELECT purse FROM users WHERE user_id = ?", (uid,)).fetchone()["purse"])
            return {"removed": removed, "returned": returned, "missing": missing, "coins": -coins,
                    "vouchers": -vouchers, "trades": len(rows["trades"]), "purse": purse}
    finally:
        _TAG.reset(token)


# ── My Player energy drinks (Premium) ────────────────────────────────────
# Kept in user_prefs ("myp_drinks"). rcdaily +1, rcweekly +20 (Premium only, see economy_cog).

def myp_drinks(user_id) -> int:
    try:
        return int(get_pref(user_id, "myp_drinks", "0") or 0)
    except ValueError:
        return 0


def myp_add_drinks(user_id, n: int) -> int:
    """Add (or with n < 0 remove) drinks atomically. Never below 0. Returns the new total."""
    uid = _uid(user_id)
    with _tx() as conn:
        _ensure_prefs(conn)
        row = conn.execute("SELECT value FROM user_prefs WHERE user_id = ? AND key = 'myp_drinks'",
                           (uid,)).fetchone()
        try:
            cur = int(row["value"]) if row else 0
        except ValueError:
            cur = 0
        new = max(0, cur + int(n))
        conn.execute("INSERT INTO user_prefs (user_id, key, value) VALUES (?, 'myp_drinks', ?) "
                     "ON CONFLICT(user_id, key) DO UPDATE SET value = excluded.value", (uid, str(new)))
    return new


def myp_spend_drinks(user_id, n: int) -> bool:
    """Take `n` drinks if the user has them (all or nothing)."""
    uid = _uid(user_id)
    with _tx() as conn:
        _ensure_prefs(conn)
        row = conn.execute("SELECT value FROM user_prefs WHERE user_id = ? AND key = 'myp_drinks'",
                           (uid,)).fetchone()
        try:
            cur = int(row["value"]) if row else 0
        except ValueError:
            cur = 0
        if cur < n:
            return False
        conn.execute("UPDATE user_prefs SET value = ? WHERE user_id = ? AND key = 'myp_drinks'",
                     (str(cur - n), uid))
    return True


def myp_grant(user_id, key: str) -> None:
    """Put the user's own My Player card in their squad (always fits; it may go one over the limit)."""
    uid = _uid(user_id)
    with _tx() as conn:
        if _own_qty(conn, uid, key) <= 0:
            _add_copy(conn, uid, key)


# ── Star Pass bought with RCP (one row per user per season; the role ends with the season) ──

def _ensure_pass_buys(conn) -> None:
    conn.execute("CREATE TABLE IF NOT EXISTS rcp_pass_buy (user_id INTEGER NOT NULL, season_id INTEGER NOT NULL, "
                 "role_id INTEGER NOT NULL, cost INTEGER NOT NULL, ends_at REAL NOT NULL, ts REAL NOT NULL, "
                 "removed INTEGER NOT NULL DEFAULT 0, PRIMARY KEY (user_id, season_id))")


def rcp_buy_pass(user_id, cost: int, season_id: int, role_id: int, ends_at: float, item: str) -> dict:
    """Charge RCP for one Star Pass season and record it, in ONE transaction. The same season can
    never be bought twice (primary key), even with two clicks at the same moment.
    Returns {"ok": True, "balance": n} or {"ok": False, "reason": "debut"|"funds"|"owned", "balance": n}."""
    uid, cost = _uid(user_id), int(cost)
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        _ensure_pass_buys(conn)
        if conn.execute("SELECT 1 FROM users WHERE user_id = ?", (uid,)).fetchone() is None:
            return {"ok": False, "reason": "debut", "balance": 0}
        row = conn.execute("SELECT amount FROM rcp_wallet WHERE user_id = ?", (uid,)).fetchone()
        have = int(row["amount"]) if row else 0
        if conn.execute("SELECT 1 FROM rcp_pass_buy WHERE user_id = ? AND season_id = ?",
                        (uid, int(season_id))).fetchone():
            return {"ok": False, "reason": "owned", "balance": have}
        if have < cost:
            return {"ok": False, "reason": "funds", "balance": have}
        new = _rcp_change(conn, uid, -cost, f"buy {item}")
        conn.execute("INSERT INTO rcp_pass_buy (user_id, season_id, role_id, cost, ends_at, ts) VALUES (?, ?, ?, ?, ?, ?)",
                     (uid, int(season_id), int(role_id), cost, float(ends_at), time.time()))
        return {"ok": True, "balance": new}


def rcp_pass_undo(user_id, season_id: int, cost: int, item: str) -> int:
    """The role could not be given: give the RCP back and forget the purchase."""
    uid = _uid(user_id)
    with _tx() as conn:
        _ensure_rcp_tables(conn)
        _ensure_pass_buys(conn)
        conn.execute("DELETE FROM rcp_pass_buy WHERE user_id = ? AND season_id = ?", (uid, int(season_id)))
        return _rcp_change(conn, uid, int(cost), f"refund {item}")


def rcp_pass_bought(user_id, season_id: int) -> bool:
    with _tx() as conn:
        _ensure_pass_buys(conn)
        return conn.execute("SELECT 1 FROM rcp_pass_buy WHERE user_id = ? AND season_id = ?",
                            (_uid(user_id), int(season_id))).fetchone() is not None


def rcp_pass_ended() -> list[tuple[int, int, int]]:
    """[(user_id, season_id, role_id)] of bought passes whose season is over (time up or ended by staff)
    and whose role was not taken back yet."""
    with _tx() as conn:
        _ensure_pass_buys(conn)
        rows = conn.execute(
            "SELECT b.user_id, b.season_id, b.role_id FROM rcp_pass_buy b "
            "LEFT JOIN starpass_season s ON s.id = b.season_id "
            "WHERE b.removed = 0 AND (b.ends_at <= ? OR s.id IS NULL OR s.active = 0 OR s.end_ts <= ?)",
            (time.time(), time.time())).fetchall()
    return [(int(r["user_id"]), int(r["season_id"]), int(r["role_id"])) for r in rows]


def rcp_pass_mark_removed(user_id, season_id: int) -> None:
    with _tx() as conn:
        _ensure_pass_buys(conn)
        conn.execute("UPDATE rcp_pass_buy SET removed = 1 WHERE user_id = ? AND season_id = ?",
                     (_uid(user_id), int(season_id)))


def rcp_pass_role_still_active(user_id, role_id: int) -> bool:
    """True if the user bought another season that uses the same role and is still running."""
    with _tx() as conn:
        _ensure_pass_buys(conn)
        return conn.execute(
            "SELECT 1 FROM rcp_pass_buy b JOIN starpass_season s ON s.id = b.season_id "
            "WHERE b.user_id = ? AND b.role_id = ? AND b.removed = 0 AND b.ends_at > ? AND s.active = 1 AND s.end_ts > ?",
            (_uid(user_id), int(role_id), time.time(), time.time())).fetchone() is not None
