"""Fix wrong roles / bowling types / swapped stats on some cards (checked against real cricket).

  venv/bin/python tools/fix_roles.py            # dry run: shows what would change
  venv/bin/python tools/fix_roles.py --apply    # backs up, applies, redraws those card images
  venv/bin/python tools/fix_roles.py --undo     # puts back the backup (and redraws)

Backup file: roles_backup.json (next to the bot). Restart the bot after --apply / --undo.
"""
import asyncio
import json
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import card_db  # noqa: E402

BACKUP = os.path.join(ROOT, "roles_backup.json")
COLS = ("role", "bowling_type", "bat", "bowl")

# card name -> the columns to change
PLAN = {
    # spin type
    "Abhishek Sharma": {"bowling_type": "Orthodox"},
    "Abhishek Sharma (S1)": {"bowling_type": "Orthodox"},
    "Akeal hosein": {"bowling_type": "Orthodox"},
    "Krunal Pandya": {"bowling_type": "Orthodox"},
    "Rachin Ravindra": {"bowling_type": "Orthodox"},
    "Shakib Al Hasan": {"bowling_type": "Orthodox"},
    "Sophie Molineux (WW)": {"bowling_type": "Orthodox"},
    "Mitchell Santner (WW)": {"bowling_type": "Orthodox"},
    "Rashid Khan (TOTY)": {"bowling_type": "Leg Spin"},
    "Dewald Brevis": {"bowling_type": "Leg Spin"},
    "Usama Mir": {"bowling_type": "Leg Spin"},
    "Sunil Narine": {"bowling_type": "Off Spin"},
    "Harry Tector": {"bowling_type": "Off Spin"},
    "Michael Leask": {"bowling_type": "Off Spin"},
    "Simi Singh": {"bowling_type": "Off Spin"},
    "Shafali Verma": {"bowling_type": "Off Spin"},
    "Charli Knott (WBBL26)": {"bowling_type": "Off Spin"},
    "JJ Smit": {"bowling_type": "Medium Pacer"},
    # bowlers with no bowling type
    "Glenn McGrath": {"bowling_type": "Fast"},
    "Jasprit Bumrah (TOTY)": {"bowling_type": "Fast"},
    "Jawagal Srinath": {"bowling_type": "Fast"},
    "Kartik Tyagi": {"bowling_type": "Fast"},
    "Kartik Tyagi (DW)": {"bowling_type": "Fast"},
    "Lockie ferguson": {"bowling_type": "Fast"},
    "Pat Cummins": {"bowling_type": "Fast"},
    "Stuart Broad": {"bowling_type": "Fast"},
    "Waqar Younis (S1)": {"bowling_type": "Fast"},
    "Pramod Madushan": {"bowling_type": "Fast"},
    "Richard Ngarava": {"bowling_type": "Fast"},
    "Ben dwarshuis": {"bowling_type": "Fast"},
    "Mukesh Kumar": {"bowling_type": "Fast"},
    "Marco Jansen (UTOTY)": {"bowling_type": "Fast"},
    "Ben stokes": {"bowling_type": "Fast"},
    "Imran khan (S1)": {"bowling_type": "Fast"},
    "Kapil dev": {"bowling_type": "Fast"},
    "Marcus stoinis": {"bowling_type": "Medium Pacer"},
    "Nitish Kumar Reddy": {"bowling_type": "Medium Pacer"},
    "Mohinder Amarnath": {"bowling_type": "Medium Pacer"},
    "Pooja vastrakar": {"bowling_type": "Medium Pacer"},
    "Renuka Singh": {"bowling_type": "Medium Pacer"},
    "Sneh rana": {"bowling_type": "Off Spin"},
    "Vipraj Nigam": {"bowling_type": "Leg Spin"},
    "Garfield sobers": {"bowling_type": "Medium Pacer"},
    # role / stats
    "Ben Duckett": {"role": "BAT"},
    "Alick Athanaze": {"bat": 75, "bowl": 30},
}


def _conn():
    c = sqlite3.connect(card_db.DB_PATH)
    c.row_factory = sqlite3.Row
    return c


async def _redraw(names):
    try:
        from cardmaker_cog import _regenerate_silently
    except Exception as e:
        print(f"Card images not redrawn ({type(e).__name__}: {e}). Use /cardmaker regen if needed.")
        return
    ok = 0
    for n in names:
        try:
            if await _regenerate_silently(n):
                ok += 1
        except Exception as e:
            print(f"  redraw failed: {n} ({e})")
    print(f"Card images redrawn: {ok}/{len(names)}")


def main():
    con = _conn()
    if "--undo" in sys.argv:
        if not os.path.exists(BACKUP):
            sys.exit("No backup found.")
        old = json.load(open(BACKUP))
        for key, vals in old.items():
            con.execute(f"UPDATE cards SET {', '.join(c + '=?' for c in COLS)}, updated_at=? WHERE playername_key=?",
                        [vals[c] for c in COLS] + [time.time(), key])
        con.commit()
        names = [r["playername"] for r in con.execute(
            f"SELECT playername FROM cards WHERE playername_key IN ({','.join('?' * len(old))})", list(old))]
        print(f"Restored {len(old)} cards from the backup.")
        asyncio.run(_redraw(names))
        print("Restart the bot: systemctl restart ssbot")
        return

    apply = "--apply" in sys.argv
    backup, todo, missing = {}, [], []
    for name, changes in PLAN.items():
        row = con.execute("SELECT * FROM cards WHERE playername_key=?", (name.lower(),)).fetchone()
        if row is None:
            missing.append(name)
            continue
        diff = {c: v for c, v in changes.items() if str(row[c]) != str(v)}
        if not diff:
            continue
        backup[row["playername_key"]] = {c: row[c] for c in COLS}
        todo.append((row["playername"], row["playername_key"], diff))
        print(f"  {row['playername']}: " + ", ".join(f"{c} {row[c]} -> {v}" for c, v in diff.items()))
    if missing:
        print("Not found:", ", ".join(missing))
    print(f"{len(todo)} cards to change.")
    if not apply:
        print("Dry run. Run again with --apply to save.")
        return
    if os.path.exists(BACKUP):          # keep the very first backup, add only new cards to it
        old = json.load(open(BACKUP))
        for k, v in old.items():
            backup[k] = v
    json.dump(backup, open(BACKUP, "w"), indent=1)
    for _, key, diff in todo:
        con.execute(f"UPDATE cards SET {', '.join(c + '=?' for c in diff)}, updated_at=? WHERE playername_key=?",
                    list(diff.values()) + [time.time(), key])
    con.commit()
    print(f"Done: {len(todo)} cards. Backup: {BACKUP}")
    asyncio.run(_redraw([n for n, _, _ in todo]))
    print("Restart the bot: systemctl restart ssbot")


main()
