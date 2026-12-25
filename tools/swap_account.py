"""Give a player's whole account to his other Discord id (when he can't use the old one any more).

  venv/bin/python tools/swap_account.py OLD_ID NEW_ID            # only shows both accounts, changes nothing
  systemctl stop ssbot
  venv/bin/python tools/swap_account.py OLD_ID NEW_ID --apply
  systemctl start ssbot

It is a swap: everything of OLD goes to NEW (cards, XI, coins, RCP, vouchers, rank, stats, tournament place), and what
NEW had goes to OLD. Nothing is mixed or deleted, and running it again with the two ids the other way round puts it all back.
Not moved: bans, invites and vote records, they stay with the Discord id. Copies of the databases are kept first.
"""
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("RC_ROOT") or Path(__file__).resolve().parent.parent)
NAMES = ("economy.db", "cards.db")
STAY = {"bans", "invite_joins", "invite_rewards", "command_usage", "ranked_admin_log", "vote_claims", "undo_meta", "undo_done"}


def q(name):
    return '"' + name.replace('"', '""') + '"'


def tables(c):
    return [r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")
            if r[0] not in STAY]


def places(c, ids):
    """(table, column, rows) for every column that holds one of the ids, alone or inside a JSON text."""
    out = []
    for t in tables(c):
        for col in [r[1] for r in c.execute(f"PRAGMA table_info({q(t)})")]:
            k = q(col)
            exact = c.execute(f"SELECT COUNT(*) FROM {q(t)} WHERE typeof({k}) IN ('integer','text') AND CAST({k} AS TEXT) IN (?,?)",
                              [str(i) for i in ids]).fetchone()[0]
            if exact:
                out.append((t, col, exact, False))
            if col.endswith("_json"):
                n = c.execute(f"SELECT COUNT(*) FROM {q(t)} WHERE instr({k}, ?) OR instr({k}, ?)", [str(i) for i in ids]).fetchone()[0]
                if n:
                    out.append((t, col, n, True))
    return out


def one(c, sql, *a):
    try:
        r = c.execute(sql, a).fetchone()
        return r[0] if r and r[0] is not None else 0
    except sqlite3.Error:
        return "?"


def show(c, uid, label):
    print(f"\n{label}  {uid}")
    row = None
    try:
        cur = c.execute("SELECT * FROM users WHERE user_id=?", (uid,))
        row = cur.fetchone()
        cols = [d[0] for d in cur.description]
    except sqlite3.Error:
        cols = []
    if row is None:
        print("  no account in the bot")
    else:
        d = dict(zip(cols, row))
        print(f"  team: {d.get('team_name')} | coins: {d.get('purse', 0):,}")
    print("  cards:", one(c, "SELECT SUM(qty) FROM owned WHERE user_id=?", uid),
          "| in XI:", one(c, "SELECT COUNT(*) FROM xi WHERE user_id=?", uid),
          "| RCP:", one(c, "SELECT amount FROM rcp_wallet WHERE user_id=?", uid),
          "| vouchers:", one(c, "SELECT amount FROM vouchers WHERE user_id=?", uid),
          "| ranked stars:", one(c, "SELECT stars FROM ranked_players WHERE user_id=?", uid))
    print("  banned in the bot:", "YES" if banned(c, uid) else "no",
          "| premium:", "yes" if one(c, "SELECT COUNT(*) FROM premium_users WHERE user_id=?", uid) else "no")
    for r in _try(c, "SELECT m.id, m.stage, m.status, m.slot_ts FROM tourney_matches m WHERE m.status NOT IN ('done') AND (m.p1=? OR m.p2=?)", uid, uid):
        print("  open tournament match:", r[1], r[2], time.strftime("%d %b %H:%M", time.gmtime((r[3] or 0) + 19800)), "IST")


def _try(c, sql, *a):
    try:
        return c.execute(sql, a).fetchall()
    except sqlite3.Error:
        return []


def banned(c, uid):
    return bool(_try(c, "SELECT 1 FROM bans WHERE user_id=?", uid) or _try(c, "SELECT 1 FROM users WHERE user_id=? AND banned=1", uid))


def main():
    ids = [a for a in sys.argv[1:] if a.isdigit()]
    if len(ids) != 2 or ids[0] == ids[1] or not all(15 <= len(i) <= 20 for i in ids):
        sys.exit(__doc__)
    old, new = map(int, ids)
    apply = "--apply" in sys.argv
    files = [ROOT / n for n in NAMES if (ROOT / n).exists()]
    if not files or files[0].name != "economy.db":
        sys.exit(f"economy.db not found in {ROOT}")
    if apply and not os.environ.get("RC_ROOT"):
        if subprocess.run(["systemctl", "is-active", "--quiet", "ssbot"]).returncode == 0:
            sys.exit("The bot is still running. First: systemctl stop ssbot")

    conns = [sqlite3.connect(str(f), timeout=20, isolation_level=None) for f in files]
    show(conns[0], old, "OLD")
    show(conns[0], new, "NEW")
    both = _try(conns[0], "SELECT a.tid FROM tourney_players a JOIN tourney_players b ON a.tid=b.tid JOIN tourney t ON t.id=a.tid "
                          "WHERE a.user_id=? AND b.user_id=? AND t.status NOT IN ('done','cancelled')", old, new)
    if both:
        print("\nWARNING: both ids are in the same running tournament. That is not allowed to be mixed.")
    if one(conns[0], "SELECT COUNT(*) FROM users WHERE user_id=?", old) != 1:
        sys.exit("\nThe OLD id has no account. Are the ids the right way round?")
    if banned(conns[0], old) or banned(conns[0], new):
        sys.exit("\nOne of the ids is banned in the bot. An account of a banned player is not moved.")
    found = [(c, f, places(c, (old, new))) for c, f in zip(conns, files)]
    print("\nPlaces to change:", sum(len(p) for _, _, p in found), "| rows:", sum(x[2] for _, _, p in found for x in p))
    if not apply:
        print("\nNothing was changed. To do it: stop the bot, then run again with --apply")
        return
    if both:
        sys.exit("Stopped.")

    keep = ROOT / f"before_swap_{time.strftime('%Y%m%d_%H%M%S')}"
    keep.mkdir()
    for c, f in zip(conns, files):
        b = sqlite3.connect(str(keep / f.name))
        c.backup(b)
        b.close()

    try:
        for c, _, _ in found:
            c.execute("PRAGMA foreign_keys = OFF")
            c.execute("BEGIN IMMEDIATE")
        for c, f, pl in found:
            for t, col, n, js in pl:
                k, tb = q(col), q(t)
                if js:
                    c.execute(f"UPDATE {tb} SET {k}=replace(replace(replace({k}, ?, '@@swap@@'), ?, ?), '@@swap@@', ?) "
                              f"WHERE instr({k}, ?) OR instr({k}, ?)", (str(old), str(new), str(old), str(new), str(old), str(new)))
                    continue
                for a, b in ((old, -old), (new, old), (-old, new)):      # over a free number, so no key ever clashes
                    c.execute(f"UPDATE {tb} SET {k}=? WHERE typeof({k})='integer' AND {k}=?", (b, a))
                    c.execute(f"UPDATE {tb} SET {k}=? WHERE typeof({k})='text' AND {k}=?", (str(b), str(a)))
        for c, f, _ in found:
            if c.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise RuntimeError(f"{f.name}: check failed")
        for c, _, _ in found:
            c.execute("COMMIT")
    except Exception as e:
        for c, _, _ in found:
            try:
                c.execute("ROLLBACK")
            except sqlite3.Error:
                pass
        sys.exit(f"Failed, nothing was changed: {type(e).__name__}: {e}")
    print(f"\nDONE. Copies from before: {keep.name}/")
    show(conns[0], old, "OLD now")
    show(conns[0], new, "NEW now")
    print("\nStart the bot: systemctl start ssbot")


main()
