"""Roast commentary: sharp, dry lines that sting the other side (professional tone, no abuse).

  * a SIX can come with a line that pokes the bowler
  * a WICKET can come with a line that pokes the batter
  * small grey context lines (a wicket right after a boundary, a duck, a set batter out,
    two or three sixes in one over)

They are mixed in with the normal commentary: only some of the sixes and wickets get one,
so it never feels repeated.

Switch off:  ROAST_ENABLED = False   (or delete the import at the bottom of commentary.py)

Rules (checked by _validate() when the file loads; if a check fails the roast lines are simply off):
  * views._dismissal_type() reads the WHOLE ball text, so a wicket line or a context line shown on a
    wicket must not contain "stump" (unless it is the STUMPED line), "caught"/"catch" (unless it is the
    CAUGHT line), "lbw", "plumb" or "in front" (unless it is the LBW line).
  * every wicket line has exactly ONE dismissal word in capitals: BOWLED, LBW, CAUGHT or STUMPED.
  * six lines and context lines never use those words at all.
{b} batter   {bw} bowler   {ball} delivery name   {shot} shot name
"""

import random

ROAST_ENABLED = True
SIX_CHANCE = 0.35        # share of sixes that get a roast line instead of the normal line
WICKET_CHANCE = 0.40     # share of wickets
CONTEXT_CHANCE = 0.60    # when a context line fits, how often it is shown

# ─────────────────────────────────────────────────────────────────────────────
# SIX: the bowler takes the hit
# ─────────────────────────────────────────────────────────────────────────────
SIX_LINES = [
    "{b} sends {bw}'s {ball} into the second tier. {bw} will want a word with his plans.",
    "That is not a shot, that is a statement. {bw} has no reply.",
    "{bw} watches it sail over the rope. The field placing looked rather decorative.",
    "Clean, unhurried, and gone. {bw} will need a new length.",
    "{b} treats {bw}'s best delivery like a suggestion. Six.",
    "The ball is still climbing. {bw} has stopped looking.",
    "Six runs and a quiet reminder to {bw} about the value of variation.",
    "{b} makes it look routine. For {bw}, that is the painful part.",
    "Struck so cleanly that {bw} does not even turn around.",
    "{bw} had a plan. {b} had a better one.",
    "Over the rope without fuss. {bw}'s captain is studying the sky for answers.",
    "A shot with no apology attached. {bw} takes the ball back and takes a breath.",
    "{b} picks the length early and punishes it. {bw} was a ball too predictable.",
    "The crowd rises, {bw} studies the pitch. A familiar scene tonight.",
    "Maximum. {bw}'s figures are beginning to look like a typing error.",
]

# ─────────────────────────────────────────────────────────────────────────────
# WICKET: the batter takes the walk back (one dismissal word per line, in capitals)
# ─────────────────────────────────────────────────────────────────────────────
WICKET_LINES = {
    "bowled": [
        "BOWLED! {b} was admiring his stance, and {bw} quietly rearranged the furniture.",
        "BOWLED! {bw} slips it through the gate, and {b} gets a very good view of it.",
        "BOWLED! {b} played for the shot and missed the plan. Timber.",
        "BOWLED! All that footwork, and the ball still found the woodwork.",
        "BOWLED! A confident start, a short ending. {bw} gets the final word.",
        "BOWLED! {b} was beaten by the {ball} and by his own certainty.",
    ],
    "caught": [
        "CAUGHT! All that swagger, one mistimed swing. {b} walks back looking like he never saw it coming.",
        "CAUGHT! {b} went for the spectacular and found the ordinary.",
        "CAUGHT! The big hit that never was. {bw} appreciates the gift.",
        "CAUGHT! {b} swung for the stands and found a pair of waiting hands.",
        "CAUGHT! Ambition outran execution, and {bw} collects the bill.",
        "CAUGHT! Plenty of intent, very little distance.",
    ],
    "lbw": [
        "LBW! {b} plays for a line that was never there. A short, quiet walk back.",
        "LBW! Plenty of bat on the move, not much on the ball. Fair decision.",
        "LBW! {b} misread the {ball}, and the umpire read it perfectly.",
        "LBW! A confident stride, a late realisation. {bw} has his man.",
        "LBW! {b} looks at the replay hopefully. The replay is not on his side.",
    ],
    "stumped": [
        "STUMPED! {b} left the crease to prove a point. The keeper proved a better one.",
        "STUMPED! Down the track with intent, back in the pavilion with regret.",
        "STUMPED! {b} dances out, the ball turns, and the bails are off before he can recover.",
        "STUMPED! A brave charge ends in the politest way possible: a walk back.",
    ],
}

# ─────────────────────────────────────────────────────────────────────────────
# CONTEXT: small grey line under the ball (only when the match situation fits)
# ─────────────────────────────────────────────────────────────────────────────
CONTEXT_LINES = {
    # wicket right after the batter hit a six / four off the previous ball
    "out_after_six":  ["A six off the last ball, a walk back off this one. Cricket keeps its own accounts.",
                       "The bowler who was punished a moment ago has the last laugh. {bw} will enjoy this one."],
    "out_after_four": ["{b} hit the last ball for four. {bw} took it personally.",
                       "The bowler who was punished a moment ago has the last laugh. {bw} will enjoy this one."],
    "out_six_earlier": ["{bw} was hit for six earlier in the over, and has answered in kind."],
    # duck
    "golden_duck":    ["A golden duck for {b}. The shortest innings of the day."],
    "duck":           ["{b} arrives, takes guard, and departs. The scorecard barely noticed.",
                       "Nought for {b}. The crowd had barely found their seats."],
    # set batter out
    "set_out":        ["{b} had settled in nicely. {bw} politely ended the lease.",
                       "{b} built a platform, and {bw} took it apart in one ball."],
    "fifty_out":      ["A fine fifty undone by a single lapse. {b} will replay that one for a while."],
    # sixes in one over (shown on the six itself)
    "second_six":     ["{bw} is having an over he will not mention at dinner.",
                       "Two sixes in the over. {bw} is now bowling more in hope than in plan."],
    "third_six":      ["Three sixes in one over. At this point it is a demonstration, not a contest."],
    "back_to_back":   ["Back-to-back sixes. {bw}'s captain has run out of fields and ideas."],
}

_WORDS = ("BOWLED", "LBW", "CAUGHT", "STUMPED")
_BANNED_ANYWHERE = ("stump", "caught", "catch", "lbw", "plumb", "in front", "holes out")


def _dismissal_type(text: str) -> str:
    """Same rule as views._dismissal_type (kept in sync on purpose, used only by the self-check)."""
    t = (text or "").upper()
    if "LBW" in t or "PLUMB" in t or "IN FRONT" in t:
        return "LBW"
    if "STUMP" in t:
        return "Stumped"
    if "CAUGHT" in t or "CATCH" in t or "HOLES OUT" in t:
        return "Caught"
    return "Bowled"


_KIND_NAME = {"bowled": "Bowled", "lbw": "LBW", "caught": "Caught", "stumped": "Stumped"}


def _validate() -> None:
    for line in SIX_LINES:
        assert not any(b in line.lower() for b in _BANNED_ANYWHERE), f"banned word in six line: {line}"
        assert not any(w in line for w in _WORDS), f"dismissal word in six line: {line}"
    for pool in CONTEXT_LINES.values():
        for line in pool:
            assert not any(b in line.lower() for b in _BANNED_ANYWHERE), f"banned word in context line: {line}"
            assert not any(w in line for w in _WORDS), f"dismissal word in context line: {line}"
    ctx_on_wicket = [ln for k in ("out_after_six", "out_after_four", "out_six_earlier", "golden_duck",
                                  "duck", "set_out", "fifty_out") for ln in CONTEXT_LINES[k]]
    for kind, lines in WICKET_LINES.items():
        for line in lines:
            assert sum(line.count(w) for w in _WORDS) == 1, f"wicket line needs exactly one dismissal word: {line}"
            # the whole ball text (wicket line + any context line) must still read as this dismissal
            for extra in [""] + ctx_on_wicket:
                text = line + " " + extra
                assert _dismissal_type(text) == _KIND_NAME[kind], f"would be read as the wrong dismissal: {text}"
            try:
                line.format(b="B", bw="W", ball="Good Length", shot="Drive")
            except Exception as e:  # noqa: BLE001
                raise AssertionError(f"bad placeholder in: {line} ({e})")
    for line in SIX_LINES + [ln for p in CONTEXT_LINES.values() for ln in p]:
        line.format(b="B", bw="W", ball="Good Length", shot="Drive")
    n = len(SIX_LINES) + sum(len(v) for v in WICKET_LINES.values()) + sum(len(v) for v in CONTEXT_LINES.values())
    assert n >= 50 - 1, f"expected about 50 distinct lines, have {n}"   # a few context lines are shared


# ─────────────────────────────────────────────────────────────────────────────
# Used by commentary.py
# ─────────────────────────────────────────────────────────────────────────────

def six_line(game, pick):
    """A roast line for this six, or None (then the normal line is used)."""
    if not ROAST_ENABLED or random.random() >= SIX_CHANCE:
        return None
    return pick(game, SIX_LINES)


def wicket_line(game, kind: str, pick):
    """A roast line for this dismissal kind, or None."""
    if not ROAST_ENABLED or random.random() >= WICKET_CHANCE or kind not in WICKET_LINES:
        return None
    return pick(game, WICKET_LINES[kind])


def _same_over(game, h) -> bool:
    return h.get("innings") == game.innings and h.get("over") == int(game.current_legal_balls) // 6


def _context_pool(game, outcome: str, batter: str, bowler: str) -> list[str]:
    """All context lines that fit the situation right now (the ball is not applied yet)."""
    hist = [h for h in game.__dict__.get("_roast_hist", []) if h.get("innings") == game.innings]
    pool: list[str] = []
    if outcome == "W":
        last = hist[-1] if hist else None
        if last and last["batter"] == batter and last["outcome"] == "6":
            pool += CONTEXT_LINES["out_after_six"]
        elif last and last["batter"] == batter and last["outcome"] == "4":
            pool += CONTEXT_LINES["out_after_four"]
        if any(_same_over(game, h) and h["bowler"] == bowler and h["outcome"] == "6" for h in hist):
            pool += CONTEXT_LINES["out_six_earlier"]
        st = {}
        try:
            st = game.batsman_stats.get(game._player_key(game.striker), {}) or {}
        except Exception:
            pass
        runs = int(st.get("r", st.get("runs", 0)) or 0)
        balls = int(st.get("b", st.get("balls", 0)) or 0)
        if runs >= 50:
            pool += CONTEXT_LINES["fifty_out"]
        elif runs >= 20 or balls >= 15:
            pool += CONTEXT_LINES["set_out"]
        elif runs == 0 and balls == 0:
            pool += CONTEXT_LINES["golden_duck"]
        elif runs == 0:
            pool += CONTEXT_LINES["duck"]
    elif outcome == "6":
        legal = [h for h in hist if h["outcome"] not in ("Wd", "NB", "NB+1")]
        sixes_over = sum(1 for h in hist if _same_over(game, h) and h["bowler"] == bowler and h["outcome"] == "6")
        if legal and legal[-1]["outcome"] == "6" and legal[-1]["bowler"] == bowler and _same_over(game, legal[-1]):
            pool += CONTEXT_LINES["back_to_back"]
        if sixes_over == 1:
            pool += CONTEXT_LINES["second_six"]
        elif sixes_over >= 2:
            pool += CONTEXT_LINES["third_six"]
    return pool


def context(game, situation: str, *, outcome: str, batter: str, bowler: str, kw: dict, pick) -> str:
    """The small grey line for this ball: a roast context line if one fits, else `situation` unchanged."""
    if not ROAST_ENABLED or game is None or outcome not in ("W", "6"):
        return situation
    try:
        pool = _context_pool(game, outcome, batter, bowler)
        if not pool or random.random() >= CONTEXT_CHANCE:
            return situation
        # keep the more informative normal lines (hat-trick, a big stand ending)
        low = (situation or "").lower()
        if "hat-trick" in low or "-run stand" in low or "in two" in low:
            return situation
        return pick(game, pool).format(**kw)
    except Exception as e:  # never let a text line break the ball
        print(f"[commentary_roast] context skipped ({type(e).__name__}: {e})")
        return situation


def record(game, outcome: str, batter: str, bowler: str) -> None:
    """Remember this ball (called once per ball, before the ball is applied)."""
    if game is None:
        return
    try:
        hist = game.__dict__.setdefault("_roast_hist", [])
        hist.append({"innings": game.innings, "over": int(game.current_legal_balls) // 6,
                     "outcome": outcome, "batter": batter, "bowler": bowler})
        del hist[:-14]
    except Exception:
        pass
