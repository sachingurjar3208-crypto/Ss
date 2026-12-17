"""Add the 300 bulk players (tools/bulk_players_data.py) as cards with a faceless mannequin photo.

    python3 tools/bulk_players.py                      # dry run: shows what would be added
    python3 tools/bulk_players.py --apply              # adds the cards + draws their images
    python3 tools/bulk_players.py --apply --background "Name"   # pick the card background
    python3 tools/bulk_players.py --undo               # removes bulk cards that NOBODY owns yet

Men get mannequins/men.png, women get mannequins/women.png. These cards show their name when
they spawn and never appear in Guess the Cricketer. Giving one a real photo with /editcard
makes it a normal card. Cards that already exist (same name) are skipped.
Run it while the bot is running or stopped; restart is not needed (packs/spawns read the DB).
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sqlite3
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))
os.chdir(ROOT)

try:
    import aiohttp  # noqa: F401  (card images need it: run with the bot's venv python)
except ImportError:
    print("Run this with the bot's Python:  venv/bin/python tools/bulk_players.py ...")
    sys.exit(1)
import card_db                      # noqa: E402
from card_countries import resolve_country   # noqa: E402
import bulk_players_data as D       # noqa: E402

BULK_CREATOR = 0                    # created_by marker for these cards
ECONOMY_DB = ROOT / "economy.db"


def stats(ovr: int, role: str) -> tuple[int, int]:
    """Bat / Bowl from OVR and role (same idea as a real card: the main skill = OVR)."""
    if role == "BAT":
        return ovr, max(15, round(ovr * 0.30))
    if role == "WK":
        return ovr, 10
    if role == "BOWL":
        return max(15, round(ovr * 0.40)), ovr
    return ovr - 2, ovr - 2          # AR


def default_background() -> str | None:
    """The background most normal (non-event) cards use."""
    rows = [c for c in card_db.list_all_cards() if not c["event_key"] and not card_db.is_mannequin(c)]
    cnt = Counter(c["background"] for c in rows if c["background"])
    for name, _ in cnt.most_common():
        if card_db.get_background(name) is not None:
            return name
    names = card_db.list_backgrounds()
    return names[0] if names else None


async def draw(name: str) -> bool:
    from card_image import generate_card_image
    card = card_db.get_card(name)
    bg = card_db.get_background(card["background"])
    try:
        buf = await generate_card_image(card, bg["local_path"] if bg is not None else "")
        out = card_db.GENERATED_DIR / f"{name.strip().lower().replace(' ', '_')}.png"
        out.write_bytes(buf.getvalue())
        card_db.set_card_image_path(name, str(out))
        return True
    except Exception as e:
        print(f"   ! image failed for {name}: {type(e).__name__}: {e}")
        return False


def owned_keys() -> set[str]:
    try:
        c = sqlite3.connect(ECONOMY_DB)
        keys = {r[0] for r in c.execute("SELECT DISTINCT player_key FROM owned WHERE qty > 0")}
        try:
            keys |= {r[0] for r in c.execute("SELECT DISTINCT player_key FROM xi")}
        except sqlite3.Error:
            pass
        return keys
    except sqlite3.Error as e:
        print(f"Could not read economy.db ({e}); refusing to delete anything.")
        sys.exit(1)


def undo() -> None:
    owned = owned_keys()
    names = {r[0].lower() for r in D.MEN + D.WOMEN}
    gone = kept = 0
    for c in card_db.list_all_cards():
        k = c["playername_key"]
        if k not in names or not card_db.is_mannequin(c) or c["created_by"] != BULK_CREATOR:
            continue
        if k in owned:
            kept += 1
            continue
        card_db.delete_card(c["playername"])
        if c["image_path"] and os.path.exists(c["image_path"]):
            os.remove(c["image_path"])
        gone += 1
    print(f"Removed {gone} bulk cards. Kept {kept} that someone already owns.")


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--undo", action="store_true")
    ap.add_argument("--background")
    a = ap.parse_args()
    card_db.init_card_db()
    if a.undo:
        undo()
        return
    for f in ("men.png", "women.png"):
        if not (ROOT / "mannequins" / f).exists():
            print(f"Missing mannequins/{f}. Run git pull first.")
            return
    bg = a.background or default_background()
    if not bg or card_db.get_background(bg) is None:
        print(f"Background '{bg}' not found. Pick one: {', '.join(card_db.list_backgrounds())}")
        return
    todo, skip, redraw = [], [], []
    for gender, rows in (("men", D.MEN), ("women", D.WOMEN)):
        for r in rows:
            c = card_db.get_card(r[0])
            if c is None:
                todo.append((gender, r))
            else:
                skip.append((gender, r))
                if card_db.is_mannequin(c) and not (c["image_path"] and os.path.exists(c["image_path"])):
                    redraw.append(r[0])      # added earlier but its picture was never drawn
    print(f"Background: {bg}")
    print(f"To add: {len(todo)}  (men {sum(1 for g, _ in todo if g == 'men')}, "
          f"women {sum(1 for g, _ in todo if g == 'women')})   Already exist (skipped): {len(skip)}")
    for _, r in skip:
        print(f"   skip: {r[0]}")
    if not a.apply:
        for g, (name, ovr, role, country, bt, hand) in todo[:10]:
            b1, b2 = stats(ovr, role)
            print(f"   {name} | {ovr} | {role} | {country} | bat {b1} bowl {b2} | {bt or '-'} | {g}")
        print("Dry run only. Add --apply to create the cards.")
        return
    for name in redraw:
        print(f"   drawing missing image: {name} -> {'ok' if await draw(name) else 'failed'}")
    ok = 0
    for i, (g, (name, ovr, role, country, bt, hand)) in enumerate(todo, 1):
        cn = resolve_country(country)
        bat, bowl = stats(ovr, role)
        card_db.create_card(
            playername=name, displayname=name,
            foreground_link=card_db.MANNEQUIN_MEN if g == "men" else card_db.MANNEQUIN_WOMEN,
            background=bg, ovr=ovr, bat=bat, bowl=bowl, country=cn[0], country_emoji=cn[1],
            created_by=BULK_CREATOR, role=role, batting_hand=hand,
            bowling_type=bt if role in ("BOWL", "AR") else None,
        )
        card_db.set_card_style(name, "style2")
        card_db.set_style2_options(name, bg=bg)
        if await draw(name):
            ok += 1
        if i % 25 == 0 or i == len(todo):
            print(f"   {i}/{len(todo)} done")
    print(f"Added {len(todo)} cards ({ok} images drawn).")


if __name__ == "__main__":
    asyncio.run(main())
