"""Hidden real-life powers (separate from playstyles, never shown to players).

A card of MIN_OVR or more plays a little like the real cricketer: Chris Gayle hits more sixes, Rahul Dravid is
harder to get out, Lasith Malinga's yorkers take more wickets. Who has what: real_power_data.py.

logic.calculate_outcome calls apply() with the weights of the ball, after its own limits, so the power always works.
REAL_POWER_ON = False switches everything off. The numbers below are for strength 1 / 2 / 3.
"""
from __future__ import annotations

import re

REAL_POWER_ON = True
MIN_OVR = 80
UNIT = {1: 0.10, 2: 0.17, 3: 0.25}
RUNS = ("1", "2", "3", "4", "6")
MAX_BAT_WKT, MAX_BOWL_WKT = 0.60, 1.60       # all powers of one player together: wicket chance at most x0.60 / x1.60
MAX_RUN, MIN_RUN = 1.60, 0.62                # ... and any kind of run at most x1.60 / x0.62

# word -> (what it is, when it works, {result: change at full unit})
BAT = {
    "six":   ("Sixes",                    lambda c: True,                     {"6": 1.25, "1": -0.2}),
    "wall":  ("Hard to get out",          lambda c: True,                     {"W": -0.95, "6": -0.5}),
    "rot":   ("Strike rotation",          lambda c: True,                     {"0": -0.6, "1": 0.45, "2": 0.6}),
    "pp":    ("Fast start (powerplay)",   lambda c: c["phase"] == "powerplay", {"4": 1.1, "6": 1.1, "0": -0.3}),
    "death": ("Finisher (last overs)",    lambda c: c["phase"] == "death",     {"4": 1.2, "6": 1.5, "2": 0.6, "W": -0.4}),
    "chase": ("Chasing",                  lambda c: c["innings"] == 2,         {"1": 0.3, "2": 0.4, "4": 0.6, "6": 0.5, "W": -0.5}),
    "set":   ("Big innings once set",     lambda c: c["faced"] >= 12,          {"4": 1.1, "6": 1.0, "W": -0.6}),
    "off":   ("Cover / off side",         lambda c: c["dir"] == "Off Side",    {"4": 1.5, "2": 0.5, "W": -0.7}),
    "str":   ("Down the ground",          lambda c: c["dir"] == "Straight",    {"4": 1.4, "6": 0.8, "W": -0.7}),
    "leg":   ("Mid-wicket / leg side",    lambda c: c["dir"] == "Leg Side",    {"4": 1.4, "6": 0.8, "W": -0.7}),
    "beh":   ("Behind the wicket (360)",  lambda c: c["dir"] == "Behind",      {"4": 1.6, "6": 1.0, "W": -1.0}),
    "short": ("Pull / short ball",        lambda c: c["len"] == "short",       {"4": 1.5, "6": 1.5, "W": -1.2}),
    "spin":  ("Against spin",             lambda c: c["kind"] == "spin",       {"4": 0.9, "6": 1.0, "W": -0.5}),
    "pace":  ("Against pace",             lambda c: c["kind"] == "pace",       {"4": 0.8, "6": 0.8, "W": -0.3}),
}
BOWL = {
    "wkt":  ("Wicket taker",              lambda c: True,                     {"W": 0.8}),
    "eco":  ("Hard to score off",         lambda c: True,                     {"1": -0.3, "2": -0.4, "4": -0.6, "6": -0.6, "0": 0.3}),
    "new":  ("New ball",                  lambda c: c["phase"] == "powerplay", {"W": 1.1, "4": -0.4, "6": -0.4}),
    "mid":  ("Middle overs",              lambda c: c["phase"] == "middle",    {"W": 1.0, "4": -0.4, "6": -0.4}),
    "dth":  ("Last overs",                lambda c: c["phase"] == "death",     {"W": 0.8, "4": -0.8, "6": -0.9}),
    "prt":  ("Breaks partnerships",       lambda c: c["pship"] >= 20,          {"W": 1.3}),
    "yrk":  ("Yorkers",                   lambda c: c["len"] == "yorker",      {"W": 1.4, "4": -0.9, "6": -1.0}),
    "bnc":  ("Bouncers",                  lambda c: c["kind"] == "pace" and c["len"] == "short", {"W": 1.4, "4": -0.6, "6": -0.6}),
    "exp":  ("Real pace",                 lambda c: c["kind"] == "pace" and c["move"] == "pace", {"W": 1.2, "4": -0.5, "0": 0.4}),
    "swg":  ("Swing",                     lambda c: c["kind"] == "pace" and c["move"] in ("away", "in") and c["len"] != "short",
             {"W": 1.1, "4": -0.4, "6": -0.5}),
    "seam": ("Good length, seam",         lambda c: c["kind"] == "pace" and c["len"] == "good", {"W": 1.2, "4": -0.6, "6": -0.7}),
    "slo":  ("Slower balls",              lambda c: c["slow"],                 {"W": 1.2, "4": -0.5, "6": -0.9}),
    "turn": ("Big turn",                  lambda c: c["kind"] == "spin" and c["move"] in ("away", "in"), {"W": 1.0, "4": -0.3, "6": -0.3}),
    "goo":  ("Googly / doosra / carrom",  lambda c: c["myst"],                 {"W": 1.3, "4": -0.7, "6": -0.7}),
    "flat": ("Slider / flipper / arm ball / top-spinner",
             lambda c: c["kind"] == "spin" and c["move"] in ("straight", "skid", "bounce"), {"W": 1.3, "4": -0.5, "6": -0.5}),
}


def key(name) -> str:
    """Card name -> player: no (S1) / (TOTY) tag, lower case."""
    t = re.sub(r"\([^)]*\)", " ", str(name or "").lower())
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def _load() -> dict:
    import real_power_data
    out = {}
    for line in real_power_data.DATA.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, *sides = [p.strip() for p in line.split("|")]
        sides += [""] * (2 - len(sides))
        got = []
        for text, table in zip(sides, (BAT, BOWL)):
            words = [(w[:-1], int(w[-1])) for w in text.split() if w != "-"]
            bad = [w for w, s in words if w not in table or s not in UNIT]
            if bad:
                raise ValueError(f"real_power_data: {name}: unknown power {bad}")
            got.append(tuple(words))
        out[key(name)] = tuple(got)
    return out


try:
    PLAYERS = _load()
except Exception as e:                       # a typing mistake in the list must never stop the bot
    print(f"[real power] OFF, list not loaded: {type(e).__name__}: {e}")
    PLAYERS = {}


def powers(name, ovr=None) -> tuple:
    """((batting powers), (bowling powers)) of a card, () () when it has none."""
    try:
        if ovr is not None and int(ovr) < MIN_OVR:
            return (), ()
    except (TypeError, ValueError):
        pass
    return PLAYERS.get(key(name), ((), ()))


def _multipliers(words, table, ctx) -> dict:
    m = {}
    for word, strength in words:
        _, when, change = table[word]
        if when(ctx):
            for k, v in change.items():
                m[k] = m.get(k, 1.0) * max(0.05, 1 + v * UNIT[strength])
    return m


def apply(w: dict, batter=None, bowler=None, *, phase="middle", innings=1, faced=0, partnership=0,
          direction=None, ball=None, spin=False) -> None:
    """Change the weights of this ball in place. batter / bowler = the player dicts of the match."""
    if not REAL_POWER_ON:
        return
    ball = ball or {}
    kind = ball.get("kind") or ("spin" if spin else "pace")
    move = ball.get("move", "")
    ctx = {"phase": phase, "innings": innings, "faced": faced if faced < 999 else 0, "pship": partnership,
           "dir": direction or "", "kind": kind, "len": ball.get("len", "") if kind == "pace" else "",
           "move": move, "slow": move in ("slow", "flight") or ball.get("s1") in ("Cutter", "Slower"),
           "myst": bool(ball.get("mystery"))}
    if batter:
        m = _multipliers(powers(batter.get("name"), batter.get("ovr"))[0], BAT, ctx)
        for k, v in m.items():
            w[k] = w[k] * (max(MAX_BAT_WKT, v) if k == "W" else max(MIN_RUN, min(MAX_RUN, v)))
    if bowler:
        m = _multipliers(powers(bowler.get("name"), bowler.get("ovr"))[1], BOWL, ctx)
        for k, v in m.items():
            w[k] = w[k] * (min(MAX_BOWL_WKT, v) if k == "W" else max(MIN_RUN, min(MAX_RUN, v)))
