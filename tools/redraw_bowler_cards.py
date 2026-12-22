"""Redraw the image of every bowler card (BOWL / LBOWL / RBOWL), so the new bowling-type icon
(Fast / Medium / Off Spin / Leg Spin / Orthodox) shows on the card.

  venv/bin/python tools/redraw_bowler_cards.py && systemctl restart ssbot
"""
import asyncio
import os
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import card_db  # noqa: E402
from cardmaker_cog import _regenerate_silently  # noqa: E402


async def main():
    con = sqlite3.connect(card_db.DB_PATH)
    names = [r[0] for r in con.execute(
        "SELECT playername FROM cards WHERE UPPER(COALESCE(role,'')) IN ('BOWL','LBOWL','RBOWL')")]
    ok = 0
    for i, n in enumerate(names, 1):
        try:
            ok += 1 if await _regenerate_silently(n) else 0
        except Exception as e:
            print("  failed:", n, e)
        if i % 20 == 0:
            print(f"  {i}/{len(names)}")
    print(f"Done: {ok}/{len(names)} bowler cards redrawn.")


asyncio.run(main())
