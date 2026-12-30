"""Owner tool for show matches (`rcclutch`, owner_tools_cog.py): one side gets a helping hand for the rest of
the match. Every ball is rolled a few times by the normal engine and the best roll for that side counts, more
often the more it is behind. Nothing impossible happens: a chase that is out of reach is still lost.

Never in ranked or tournament matches: those pay stars, RCP and season rewards to real players.
"""
from __future__ import annotations

_WORTH = {"W": -5, "0": 0, "1": 1, "Wd": 1.5, "2": 2, "NB": 2, "NB+1": 2.5, "3": 3, "4": 4, "6": 6}


def allowed(game) -> bool:
    return not (getattr(game, "ranked", False) or game.__dict__.get("tournament"))


def rolls(game, batting: bool) -> int:
    """How many times this ball is rolled (1 = a normal ball)."""
    if game.innings == 1 and not game.__dict__.get("so_active"):
        return 2
    if game.innings == 1:
        return 3
    need = game.target_runs - game.current_runs
    left = max(1, game.balls_remaining())
    rate = need * 6 / left
    if batting:
        n = 1 if rate <= 5 else 2 if rate <= 8 else 3 if rate <= 11 else 4 if rate <= 15 else 6
        return n + (1 if game.current_wickets >= 6 else 0)
    return 1 if rate >= 18 else 2 if rate >= 13 else 3 if rate >= 9 else 4 if rate >= 5 else 6


def steer(game, outcome: str, roll) -> str:
    uid = game.__dict__.get("comeback_uid")
    if not uid or not allowed(game):
        return outcome
    batting = game.batting_user_id == uid
    got = [outcome] + [roll() for _ in range(rolls(game, batting) - 1)]
    return (max if batting else min)(got, key=lambda o: _WORTH.get(o, 0))
