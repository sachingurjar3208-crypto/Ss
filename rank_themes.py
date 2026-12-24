"""Anime style themes for a player's place on the ranked leaderboard (`rcranktop`).

Every player picks one with `rcranktheme`; it is saved in user_prefs ("rank_theme").
Players who never picked one get a theme based on their ID, so the board always looks alive.
Pictures: rank_themes/<key>_tall.jpg (800x1120, top 3), <key>_wide.jpg (2256x184, places 4-10)
and, if something sits in FRONT of the profile picture (dragon head, fox ears), <key>_front.png (800x1120).
To add a theme: add the pictures and one line in THEMES.
"""
from __future__ import annotations

from pathlib import Path

import economy

DIR = Path(__file__).with_name("rank_themes")
PREF = "rank_theme"

# key: (name, accent colour, short text for the menu)
THEMES: dict[str, tuple[str, tuple[int, int, int], str]] = {
    "thunder": ("Thunder Dragon", (130, 165, 255), "A blue dragon wrapped around you"),
    "inferno": ("Phoenix", (255, 110, 40), "Wings of fire open behind you"),
    "sakura":  ("Fox Spirit", (255, 150, 200), "Fox ears, nine tails, cherry blossoms"),
    "ronin":   ("Lone Ronin", (255, 140, 70), "Two crossed katanas, red sunset"),
    "neon":    ("Cyber Oni", (255, 80, 190), "Neon horns over a rainy city"),
    "galaxy":  ("Cosmic Koi", (170, 120, 255), "Two koi swimming through space"),
    "sky":     ("Angel", (90, 190, 255), "White wings and a halo in the sky"),
    "manga":   ("Manga Impact", (255, 60, 75), "Black and white action page"),
}


def label(key: str) -> str:
    return THEMES[key][0]


def accent(key: str) -> tuple[int, int, int]:
    return THEMES[key][1]


def default_for(user_id) -> str:
    keys = list(THEMES)
    return keys[(int(user_id) >> 22) % len(keys)]


def chosen(user_id) -> str | None:
    """The theme this player picked, None when he never picked one."""
    key = economy.get_pref(user_id, PREF)
    return key if key in THEMES else None


def theme_of(user_id) -> str:
    return chosen(user_id) or default_for(user_id)


def choose(user_id, key: str) -> bool:
    if key not in THEMES:
        return False
    economy.set_pref(user_id, PREF, key)
    return True
