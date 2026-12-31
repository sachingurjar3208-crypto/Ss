"""Team OVR edge: the team with the higher OVR wins about 80% of its matches.

Same rule for every user, in friendly and tournament matches. On every ball the stronger team scores a little
more and loses fewer wickets (and the weaker team the other way round). Better cards already win more often by
themselves, so the extra help is biggest at a small OVR lead and fades out when the gap is large: the result is
about 80% for every lead (a gap of 10 or more wins a little more often, from the cards alone). Equal teams: 50-50.
Leaderboard top (friendly matches only, never ranked or tournament): a team whose OVR equals the No. 1 OVR of
`rclb ovr` wins about 95% against a team below it. Every user who reaches that OVR has it; top v top is 50-50.
Not used against ranked bots: their strength is already set by the rank tier (ranked.py).

Tune it here: a bigger STRENGTH = the stronger team wins more often. STRENGTH = 0 switches it off.
"""
from __future__ import annotations

import math
import time

STRENGTH = 1.0
RUN = 0.050        # runs change by about 5% per point of the edge
WICKET = 0.070     # wickets by about 7%
FULL_AT = 1.0      # the help is reached in full at this OVR lead (less below it)
EDGE = 3.0         # size of the help at that lead
FADE = 0.40        # help lost with every further point of OVR lead
TOP_EDGE = 6.0     # the same two numbers for a leaderboard-top team in a friendly match (about 95%)
TOP_FADE = 0.45
TOP_CACHE = 600    # seconds until the top OVR of the leaderboard is worked out again
_top = [0.0, 0]


def team_ovr(team) -> float:
    """Exact average OVR of the XI (not rounded)."""
    players = team.get("players", []) if isinstance(team, dict) else list(team or [])
    vals = [float(p.get("ovr") or 0) for p in players if isinstance(p, dict)]
    return sum(vals) / len(vals) if vals else 0.0


def top_ovr() -> int:
    """OVR of the No. 1 team on `rclb ovr` (0 = unknown). Reads the database: call it in a thread."""
    if _top[1] and time.time() - _top[0] < TOP_CACHE:
        return _top[1]
    try:
        import economy
        import security
        import squad_logic as sl
        best = 0
        for u in economy.list_users():
            if not security.is_banned(u["user_id"]):
                cards = sl.xi_cards(u["user_id"])
                if len(cards) == economy.XI_SIZE:
                    best = max(best, sl.average_ovr(cards))
        _top[:] = [time.time(), best]
    except Exception as e:
        print(f"[ovr edge] top OVR: {type(e).__name__}: {e}")
    return _top[1]


def top_match(game) -> bool:
    """True when one side has the leaderboard-top OVR and the other side is below it (friendly matches only)."""
    top = game.__dict__.get("top_ovr") or 0
    if not top or getattr(game, "ranked", False) or game.__dict__.get("tournament"):
        return False
    a, b = round(team_ovr(game.get_batting_team())), round(team_ovr(game.get_bowling_team()))
    return a != b and max(a, b) >= top


def gap(game) -> float:
    """Batting team's OVR minus the bowling team's (0 = no edge in this match). Never raises."""
    try:
        bots = getattr(game, "bot_ids", None) or ()
        if (getattr(game, "is_bot_match", False) or game.batting_user_id in bots
                or game.bowling_user_id in bots):
            return 0.0
        a, b = team_ovr(game.get_batting_team()), team_ovr(game.get_bowling_team())
        return a - b if a and b else 0.0
    except Exception as e:
        print(f"[ovr edge] skipped: {type(e).__name__}: {e}")
        return 0.0


def apply(w: dict, diff: float, overs=5, top: bool = False) -> None:
    """Change the outcome weights in place. diff = batting team OVR - bowling team OVR.
    Longer matches add the edge up over more balls, so each ball gets less of it (10 overs x0.71, 20 overs x0.5)."""
    if not diff or not STRENGTH:
        return
    size = abs(diff)
    full, fade = (TOP_EDGE, TOP_FADE) if top else (EDGE, FADE)
    help_ = full * min(1.0, size / FULL_AT) - fade * max(0.0, size - FULL_AT)
    if help_ <= 0:
        return
    edge = math.copysign(help_, diff) * STRENGTH
    edge *= min(1.0, math.sqrt(5 / max(1.0, float(overs or 5))))
    for k, share in (("1", 0.5), ("2", 0.7), ("3", 0.7), ("4", 1.0), ("6", 1.0)):
        if k in w:
            w[k] *= math.exp(RUN * edge * share)
    if "0" in w:
        w["0"] *= math.exp(-RUN * edge * 0.5)
    if "W" in w:
        w["W"] *= math.exp(-WICKET * edge)
