"""Realistic shot table for the Direction + Shot batting buttons.

For EVERY ball (pace: what it does x where it lands, spin: the button) and EVERY shot
(Cover / Straight / Mid-wicket / Behind  x  Drive / Loft / Flick, or Block) this file decides,
like real cricket:

  * how good the shot is for that ball:  ideal / ok / poor / wrong
      ideal = the ball's perfect shot (data.DIRECTION_GUIDE, so the balance between the
              directions stays exactly as before)
      ok    = a sensible shot, just not the best one
      poor  = risky (lofting a good length ball, cutting a skidder ...)
      wrong = against the movement / across the line (flicking an outswinger, driving
              a bouncer straight, slogging a yorker)
  * the wicket chance (at 85 bat v 85 bowl; the engine still moves it with the ratings,
    phase, new batter, pitch, playstyles ...)
  * HOW the batter gets out (edge to slip / keeper, caught in the air, bowled, lbw, stumped)
  * what the runs look like (a drive = fours, a loft = sixes, a flick = singles, a block = dots)

Numbers are per ball. A real T20 is about 1 wicket every 20 balls (5%).
The batter is always right-handed (faces to the left), so "away" = towards the off side.
"""
from __future__ import annotations

import random

# ── the buttons (internal names used by views / data) ──────────────────────────
OFF, STRAIGHT, LEG, BEHIND = "Off Side", "Straight", "Leg Side", "Behind"   # Cover / Straight / Mid-wicket / Behind
HIT, LOFT, PUSH, BLOCK = "Hit", "Loft", "Push", "Block"                     # Drive / Loft / Flick / Block

# ── what the ball does ──────────────────────────────────────────────────────────
PACE_MOVE = {"Outswing": "away", "Cutter": "away", "Inswing": "in", "Fast": "pace", "Slow": "slow", "Slower": "slow"}
PACE_LEN = {"Bouncer": "short", "Good": "good", "Good Length": "good", "Full": "full", "Yorker": "yorker"}
SPIN_MOVE = {
    "Offspin": "in", "Googly": "in", "Doosra": "away", "Carrom": "away", "Legspin": "away",
    "Arm Ball": "straight", "Slider": "straight", "Flipper": "skid", "Topspin": "bounce",
    "Top Spinner": "bounce", "Drifter": "flight", "Off cutter": "in", "Leg cutter": "away", "Knuckle": "slow",
}
MYSTERY = {"Googly", "Doosra", "Carrom"}     # the batter often doesn't read these

# Where a shot naturally goes for each movement: 2 = with the ball, 1 = fine, 0 = risky, -1 = against it
_PACE_FIT = {
    "away":  {OFF: 2, BEHIND: 2, STRAIGHT: 1, LEG: -1},    # drive / cut / late cut; flicking it = edge
    "in":    {LEG: 2, BEHIND: 2, STRAIGHT: 1, OFF: -1},    # flick / on-drive / glance; driving it = lbw / bowled
    "pace":  {STRAIGHT: 2, OFF: 1, LEG: 1, BEHIND: 0},
    "slow":  {STRAIGHT: 2, OFF: 1, LEG: 1, BEHIND: 0},
}
_SPIN_FIT = {
    # Behind (sweep fine / late cut / reverse) against spin is very risky on every ball.
    "away":     {OFF: 2, STRAIGHT: 2, LEG: -1, BEHIND: -1},  # leg break / doosra: cover or straight; mid-wicket = edge
    "in":       {LEG: 2, STRAIGHT: 2, OFF: -1, BEHIND: -1},  # off break / googly: mid-wicket or straight; cover = bowled
    "straight": {STRAIGHT: 2, OFF: 1, LEG: 1, BEHIND: -1},
    "skid":     {STRAIGHT: 2, OFF: 0, LEG: 0, BEHIND: -1},   # low: cut / pull / glance are dangerous
    "bounce":   {STRAIGHT: 2, OFF: 0, LEG: 0, BEHIND: -1},   # top-spinner: dips + bounces, play it straight
    "flight":   {STRAIGHT: 2, LEG: 1, OFF: 1, BEHIND: -1},
    "slow":     {STRAIGHT: 2, OFF: 1, LEG: 1, BEHIND: -1},
}

# ── wicket chance (%) at 85 v 85, by shot and how good it is ────────────────────
WICKET_PCT = {
    HIT:  {"ideal": 3.5, "ok": 5.0, "poor": 7.5, "wrong": 11.0},
    PUSH: {"ideal": 3.0, "ok": 4.0, "poor": 7.0, "wrong": 11.5},
    LOFT: {"ideal": 7.0, "ok": 9.5, "poor": 12.0, "wrong": 14.0},   # Dec 2026: was 5 / 8 / 11 / 14, a perfect loft every ball was the best plan
}
BLOCK_PCT = {"short": 1.5, "good": 2.5, "full": 2.5, "yorker": 3.5, "spin": 2.5, "skid": 3.5}

# ── what the runs look like (share of the balls the batter is NOT out) ──────────
RUN_PROFILE = {
    (HIT, "ideal"):  {"0": 28, "1": 28, "2": 12, "3": 2, "4": 23, "6": 7},
    (HIT, "ok"):     {"0": 28, "1": 36, "2": 13, "3": 2, "4": 16, "6": 5},
    (HIT, "poor"):   {"0": 46, "1": 31, "2": 11, "3": 2, "4": 8, "6": 2},
    (HIT, "wrong"):  {"0": 52, "1": 34, "2": 14, "3": 0, "4": 0, "6": 0},   # wrong shot: out or 0-1-2, never a boundary
    (LOFT, "ideal"): {"0": 33, "1": 16, "2": 11, "3": 2, "4": 17, "6": 21},
    (LOFT, "ok"):    {"0": 32, "1": 26, "2": 11, "3": 2, "4": 15, "6": 14},
    (LOFT, "poor"):  {"0": 46, "1": 25, "2": 10, "3": 2, "4": 10, "6": 7},
    (LOFT, "wrong"): {"0": 55, "1": 30, "2": 15, "3": 0, "4": 0, "6": 0},
    (PUSH, "ideal"): {"0": 26, "1": 46, "2": 17, "3": 3, "4": 7, "6": 1},
    (PUSH, "ok"):    {"0": 27, "1": 48, "2": 16, "3": 2, "4": 6, "6": 1},
    (PUSH, "poor"):  {"0": 46, "1": 37, "2": 11, "3": 2, "4": 3, "6": 1},
    (PUSH, "wrong"): {"0": 50, "1": 38, "2": 12, "3": 0, "4": 0, "6": 0},
    (BLOCK, "-"):    {"0": 72, "1": 22, "2": 6, "3": 0, "4": 0, "6": 0},
}

_WORSE = {"ideal": "ok", "ok": "poor", "poor": "wrong", "wrong": "wrong"}


def ball_of(bowling_type: str, stage1: str, button: str) -> dict:
    """What the ball is: {'kind': 'pace'/'spin', 'move', 'len', 'mystery', 'key'}."""
    if stage1:   # fast / medium pacer: two buttons
        return {"kind": "pace", "move": PACE_MOVE.get(stage1, "pace"), "len": PACE_LEN.get(button, "good"),
                "mystery": False, "s1": stage1, "btn": button}
    return {"kind": "spin", "move": SPIN_MOVE.get(button, "straight"), "len": "spin",
            "mystery": button in MYSTERY, "s1": "", "btn": button}


def _ideal(ball: dict, direction: str, intent: str) -> bool:
    import data
    key = data.direction_guide_key(ball["s1"], ball["btn"])
    res = data.is_perfect_direction(key, direction, intent)
    return bool(res)


def tier(ball: dict, direction: str, intent: str) -> str:
    """ideal / ok / poor / wrong (Block -> '-')."""
    if intent == BLOCK:
        return "-"
    # A flick (wrists, closing the face) against a ball moving AWAY is playing across the line:
    # outside edge to the slips or a leading edge in the air. Only a soft dab behind is fine.
    if intent == PUSH and ball["move"] == "away" and direction != BEHIND:
        return "wrong" if direction == LEG else "poor"
    if _ideal(ball, direction, intent):
        return "ideal"
    # Bouncer: the pull / hook (Mid-wicket Drive or Loft) is always the right shot
    if ball["kind"] == "pace" and ball["len"] == "short" and direction == LEG and intent in (HIT, LOFT):
        return "ideal"
    if ball["kind"] == "pace":
        fit = _PACE_FIT[ball["move"]][direction]
        ln = ball["len"]
        if ln == "short":       # bouncer: pull / hook / cut / upper cut; never straight
            fit = {STRAIGHT: -1, LEG: 2 if ball["move"] != "away" else 1,
                   OFF: 1 if ball["move"] == "away" else 0, BEHIND: 1}[direction]
        elif ln == "yorker":    # at the toes: only straight or a dab behind is safe
            fit = {STRAIGHT: 1, BEHIND: 1}.get(direction, min(fit, 0))
        t = {2: "ok", 1: "ok", 0: "poor", -1: "wrong"}[fit]
        if intent == LOFT and ln in ("good", "yorker"):          # lofting a good length / yorker
            t = _WORSE[t] if t != "wrong" else t
        if intent == LOFT and ball["move"] == "slow" and t == "ok":  # through the shot too early
            t = "poor"
        return t
    fit = _SPIN_FIT[ball["move"]][direction]
    # Spin: only a shot WITH the turn is "ok"; a neutral one is "poor" (was "ok", so spin felt random)
    t = {2: "ok", 1: "poor", 0: "poor", -1: "wrong"}[fit]
    if fit == 1 and intent == PUSH:                            # a soft push with a neutral angle is fine
        t = "ok"
    if intent == LOFT and ball["move"] in ("bounce", "skid", "flight"):   # attacking a top-spinner / flighted ball
        t = _WORSE[t]
    if ball["mystery"] and intent in (HIT, PUSH):              # did not read it
        t = _WORSE[t]
    return t


def is_ideal(ball: dict, direction: str, intent: str) -> bool:
    """The PERFECT shot for this ball (green in the guide, what a good bot plays)."""
    return intent != BLOCK and tier(ball, direction, intent) == "ideal" or (
        intent == BLOCK and _ideal(ball, direction, intent))


def wicket_pct(ball: dict, direction: str, intent: str) -> float:
    if intent == BLOCK:
        ln = ball["len"] if ball["kind"] == "pace" else ("skid" if ball["move"] == "skid" else "spin")
        return BLOCK_PCT.get(ln, 2.5)
    t = tier(ball, direction, intent)
    p = WICKET_PCT.get(intent, WICKET_PCT[HIT])[t]
    if direction == LEG and ball["move"] == "away" and t == "wrong":
        p *= 0.75         # across the line to Mid-wicket: risky, but not a near-certain wicket
    if ball["kind"] == "pace" and ball["len"] == "yorker" and t != "ideal":
        p += 1.0          # a yorker is hard to get bat on
    return p


def run_profile(ball: dict, direction: str, intent: str) -> dict:
    if intent == BLOCK:
        return RUN_PROFILE[(BLOCK, "-")]
    t = tier(ball, direction, intent)
    prof = dict(RUN_PROFILE.get((intent, t), RUN_PROFILE[(HIT, t)]))
    if ball["kind"] == "pace" and ball["len"] == "yorker":    # hard to hit a yorker for a boundary
        prof["4"] *= 0.6
        prof["6"] *= 0.5
    if direction == BEHIND:                                    # behind: fine glances, no sixes over the keeper (mostly)
        prof["6"] *= 0.5
    return prof


# ── how the batter gets out ─────────────────────────────────────────────────────
# "edge" = caught by the keeper / slips, "air" = caught in the air (skied / in the deep)
def dismissal_weights(ball: dict, direction: str, intent: str) -> dict:
    mv, ln = ball["move"], ball["len"]
    spin = ball["kind"] == "spin"
    if intent == BLOCK:
        w = {"bowled": 40, "lbw": 35, "edge": 25}
    elif ln == "yorker":
        w = {"bowled": 50, "lbw": 40, "edge": 5, "air": 5}
    elif ln == "short":
        w = {"air": 80, "edge": 15, "bowled": 5}
    elif intent == LOFT:
        w = {"air": 75, "edge": 10, "bowled": 10, "lbw": 5}
    elif direction == BEHIND:
        w = {"edge": 55, "air": 25, "bowled": 15, "lbw": 5}
    elif mv == "away":
        w = ({"edge": 55, "air": 25, "bowled": 15, "lbw": 5} if direction == LEG       # across the line
             else {"edge": 60, "air": 15, "bowled": 15, "lbw": 10})
    elif mv == "in":
        w = ({"lbw": 40, "bowled": 35, "edge": 10, "air": 15} if direction in (OFF, STRAIGHT)
             else {"air": 40, "lbw": 30, "bowled": 15, "edge": 15})
    elif mv in ("skid", "straight"):
        w = {"lbw": 40, "bowled": 35, "edge": 15, "air": 10}
    else:
        w = {"edge": 35, "air": 35, "bowled": 15, "lbw": 15}
    if spin and intent in (LOFT, HIT) and direction in (STRAIGHT, LEG, OFF) and ln != "short":
        w["stumped"] = 20 if intent == LOFT else 10                # down the track, beaten
    return w


def dismissal(ball: dict, direction: str, intent: str) -> str:
    """One of: edge, air, bowled, lbw, stumped."""
    w = dismissal_weights(ball, direction, intent)
    kinds, ws = zip(*w.items())
    return random.choices(kinds, weights=ws, k=1)[0]
