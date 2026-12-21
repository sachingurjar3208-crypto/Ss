"""Redraw the image of every card that has a playstyle, so the new badge design / new
playstyles show on the card. Run on the VPS with the bot's venv:

  venv/bin/python tools/redraw_playstyle_cards.py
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
        "SELECT playername FROM cards WHERE COALESCE(playstyle1,'') != '' OR COALESCE(playstyle2,'') != ''")]
    ok = 0
    for i, n in enumerate(names, 1):
        if await _regenerate_silently(n):
            ok += 1
        else:
            print("  failed:", n)
        if i % 10 == 0:
            print(f"  {i}/{len(names)}")
    print(f"Done: {ok}/{len(names)} cards redrawn. Restart the bot: systemctl restart ssbot")


asyncio.run(main())
