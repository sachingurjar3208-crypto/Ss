"""Team OVR edge: the team with the higher OVR wins most of the time.

Same rule for every user, in friendly and tournament matches. On every ball the stronger team scores a little
more and loses fewer wickets (and the weaker team the other way round); the bigger the OVR gap, the bigger the
help. Not used against ranked bots: their strength is already set by the rank tier (ranked.py).

Tune it here: a bigger RUN / WICKET number = the stronger team wins more often. STRENGTH = 0 switches it off.
"""
from __future__ import annotations

import math

STRENGTH = 1.0
RUN = 0.050        # runs change by about 5% per point of the edge
WICKET = 0.070     # wickets by about 7%
BASE = 1.5         # even a 1 OVR lead is felt (reached in full at a gap of 1)
MAX_EDGE = 7.0     # bigger gaps do not grow any more, so scores stay believable


def team_ovr(team) -> float:
    """Exact average OVR of the XI (not rounded)."""
    players = team.get("players", []) if isinstance(team, dict) else list(team or [])
    vals = [float(p.get("ovr") or 0) for p in players if isinstance(p, dict)]
    return sum(vals) / len(vals) if vals else 0.0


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


def apply(w: dict, diff: float, overs=5) -> None:
    """Change the outcome weights in place. diff = batting team OVR - bowling team OVR.
    Longer matches add the edge up over more balls, so each ball gets less of it (10 overs x0.71, 20 overs x0.5)."""
    if not diff or not STRENGTH:
        return
    size = abs(diff)
    edge = math.copysign(min(MAX_EDGE, size + BASE * min(1.0, size)), diff) * STRENGTH
    edge *= min(1.0, math.sqrt(5 / max(1.0, float(overs or 5))))
    for k, share in (("1", 0.5), ("2", 0.7), ("3", 0.7), ("4", 1.0), ("6", 1.0)):
        if k in w:
            w[k] *= math.exp(RUN * edge * share)
    if "0" in w:
        w["0"] *= math.exp(-RUN * edge * 0.5)
    if "W" in w:
        w["W"] *= math.exp(-WICKET * edge)
