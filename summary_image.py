"""Match summary image (drawn by tv_cards.summary_card).

    jpeg_bytes = generate_summary_card({
        "match_id": 194897, "venue": "National Stadium, Karachi",
        "team1": {"name": ..., "runs": 207, "wickets": 8, "overs": "20.0", "max_overs": "20",
                  "batters": [(name, runs, balls, not_out), ...],      # that team's top batters
                  "bowlers": [(name, wickets, runs, overs), ...]},     # that team's top bowlers
        "team2": {... same ...},
        "result": "TEAM X WON BY 1 RUN", "potm": "Jacques Kallis", "potm_line": "82 (47) and 2/18",
    }, style)
team1 = batted first, team2 = batted second. style = a theme of STYLES, or None for the normal look.
"""
from __future__ import annotations

import tv_cards

# the rcsb themes: key -> name shown to players (colours: match_theme.PALETTES, scene: tv_art/<key>.jpg)
STYLES = {
    "halloween": {"label": "Halloween"},
    "diwali": {"label": "Diwali"},
    "christmas": {"label": "Christmas"},
    "winter": {"label": "Winter Wonder"},
}


def generate_summary_card(data: dict, style: str | None = None, *_unused) -> bytes:
    return tv_cards.summary_card(data, style if style in STYLES else None)
