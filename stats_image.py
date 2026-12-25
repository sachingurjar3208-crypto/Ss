"""On-strike / new batter / current bowler banners with ALL-TIME career stats (drawn by tv_cards.stat_banner).

views.py calls generate_bat_card() / generate_bowl_card() and sends the JPEG bytes as a discord.File.
"""
from __future__ import annotations

import tv_cards


def _fmt_int(n) -> str:
    return str(int(n or 0))


def _bat_cells(c: dict):
    inns = int(c.get("bat_inns", 0) or 0)
    dismissals = inns - int(c.get("not_outs", 0) or 0)
    balls = int(c.get("balls", 0) or 0)
    runs = int(c.get("runs", 0) or 0)
    avg = f"{runs / dismissals:.1f}" if dismissals > 0 else "-"
    sr = f"{runs / balls * 100:.1f}" if balls else "-"
    hs = _fmt_int(c.get("highest")) if inns else "-"
    return [
        ("INN", _fmt_int(inns), False),
        ("RUNS", _fmt_int(runs), True),
        ("AVG", avg, False),
        ("S/R", sr, False),
        ("H/S", hs, False),
        ("50s", _fmt_int(c.get("fifties")), False),
        ("100s", _fmt_int(c.get("hundreds")), False),
    ]


def _bowl_cells(c: dict):
    inns = int(c.get("bowl_inns", 0) or 0)
    balls = int(c.get("balls_bowled", 0) or 0)
    conc = int(c.get("runs_conceded", 0) or 0)
    wk = int(c.get("wickets", 0) or 0)
    avg = f"{conc / wk:.1f}" if wk else "-"
    econ = f"{conc / (balls / 6):.1f}" if balls else "-"
    sr = f"{balls / wk:.1f}" if wk else "-"
    best = f"{c.get('best_w', 0)}/{c.get('best_r', 0)}" if c.get("best_w") else "-"
    return [
        ("INN", _fmt_int(inns), False),
        ("WKTS", _fmt_int(wk), True),
        ("AVG", avg, False),
        ("ECON", econ, False),
        ("S/R", sr, False),
        ("5W", _fmt_int(c.get("five_fers")), False),
        ("BEST", best, False),
    ]


def _render(tag: str, name: str, status: str, cells, theme=None) -> bytes:
    return tv_cards.stat_banner(tag, name, status, cells, theme[0] if theme else None)


def generate_bat_card(name: str, stats: dict | None, card_image_bytes=None, status: str = "", theme=None) -> bytes:
    return _render("BATTER", name, status, _bat_cells(stats or {}), theme)


def generate_bowl_card(name: str, stats: dict | None, card_image_bytes=None, status: str = "CURRENT BOWLER",
                       theme=None) -> bytes:
    return _render("BOWLER", name, status, _bowl_cells(stats or {}), theme)
