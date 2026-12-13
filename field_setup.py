"""Field setup for matches: positions, ready-made formations, the real T20 fielding rules,
which player stands where, and the small effect the field has on each ball.

Everything here is plain data + pure functions (no Discord). field_ui.py has the buttons,
field_image.py draws the wagon wheel.

Field layout (right-hand batter, like the whole engine): the batter is in the middle,
the keeper above (angle 90), the bowler below (angle 270). OFF side = left, LEG side = right.
Angles are in degrees, 0 = square on the leg side, counter-clockwise. `r` is the distance
from the bat as a share of the boundary (0.6 = the 30-yard circle).

Real rules used (ICC T20 playing conditions, clause 28):
  * Powerplay: max 2 fielders outside the 30-yard circle. After it: max 5.
  * Max 5 fielders on the leg side.
  * Max 2 fielders behind square on the leg side (keeper not counted).
The powerplay is the first 30% of the overs (6 of 20, 2 of 5), the same split the ball engine
(logic.py) uses for its powerplay phase.

The field changes the result of a ball only a little, and only where it makes cricket sense:
  a boundary rider can cut a four off or hold a catch on the rope, a ring fielder saves the
  single, an empty area lets the ball race away, slips catch edges. Over a whole match the
  default fields leave runs and wickets about where they were (see tests in tmp_test).
"""
from __future__ import annotations

import random
from dataclasses import dataclass

# ── Positions ─────────────────────────────────────────────────────────────────
# name -> (angle, r). Keeper and Bowler are fixed spots and never picked by the user.
POSITIONS: dict[str, tuple[float, float]] = {
    "Keeper":           (90, 0.10),
    "Bowler":           (270, 0.30),
    "Slip":             (116, 0.16),
    "2nd Slip":         (124, 0.19),
    "Gully":            (142, 0.21),
    "Leg Slip":         (66, 0.16),
    "Short Leg":        (14, 0.15),
    "Silly Point":      (194, 0.15),
    "Short Third":      (132, 0.42),
    "Short Fine":       (48, 0.42),
    "Point":            (180, 0.42),
    "Cover":            (212, 0.42),
    "Extra Cover":      (234, 0.42),
    "Mid-off":          (252, 0.42),
    "Mid-on":           (288, 0.42),
    "Short Mid-wicket": (330, 0.26),
    "Mid-wicket":       (322, 0.42),
    "Square Leg":       (0, 0.42),
    "Third Man":        (135, 0.90),
    "Deep Point":       (175, 0.90),
    "Deep Cover":       (222, 0.90),
    "Long-off":         (254, 0.92),
    "Long-on":          (286, 0.92),
    "Cow Corner":       (302, 0.92),
    "Deep Mid-wicket":  (318, 0.90),
    "Deep Square":      (0, 0.90),
    "Fine Leg":         (45, 0.90),
}
FIXED = ("Keeper", "Bowler")
PICKABLE = [p for p in POSITIONS if p not in FIXED]          # 25 = one Discord select menu
CIRCLE_R = 0.60                                               # the 30-yard circle

# Close catchers: the "attacking" spots (slip cordon, bat-pad).
SLIP_SPOTS = ("Slip", "2nd Slip", "Gully")


def is_deep(pos: str) -> bool:
    return POSITIONS[pos][1] > CIRCLE_R


def is_leg_side(pos: str) -> bool:
    a = POSITIONS[pos][0] % 360
    return a < 90 or a > 270


def is_behind_square_leg(pos: str) -> bool:
    a = POSITIONS[pos][0] % 360
    return 0 < a < 90


# ── Zones (the 8 directions a shot can go, same as the batting wagon wheel) ────
ZONES: dict[str, float] = {
    "Behind": 90, "Third Man": 135, "Point": 180, "Cover": 225,
    "Straight": 270, "Mid-wicket": 315, "Square Leg": 0, "Fine Leg": 45,
}


def zone_of(pos: str) -> str:
    a = POSITIONS[pos][0] % 360
    return min(ZONES, key=lambda z: min(abs(a - ZONES[z]), 360 - abs(a - ZONES[z])))


# Where each engine shot usually goes (weights). Unknown shots: anywhere in front.
SHOT_ZONES: dict[str, dict[str, int]] = {
    "Drive":         {"Cover": 45, "Straight": 35, "Point": 10, "Mid-wicket": 10},
    "Lofted":        {"Straight": 40, "Mid-wicket": 30, "Cover": 20, "Square Leg": 10},
    "Cut":           {"Point": 55, "Third Man": 35, "Cover": 10},
    "Pull":          {"Square Leg": 45, "Mid-wicket": 40, "Fine Leg": 15},
    "Flick":         {"Mid-wicket": 45, "Square Leg": 30, "Fine Leg": 25},
    "Sweep":         {"Square Leg": 50, "Fine Leg": 30, "Mid-wicket": 20},
    "Reverse-Sweep": {"Third Man": 45, "Behind": 35, "Point": 20},
    "Defend":        {"Straight": 50, "Cover": 25, "Mid-wicket": 25},
}
_FRONT = {"Cover": 30, "Straight": 30, "Mid-wicket": 30, "Point": 5, "Square Leg": 5}


# Batting direction grid key (data.DIRECTIONS) -> zone. "C" (Defend) has no zone of its own.
DIRECTION_ZONE = {"UL": "Third Man", "U": "Behind", "UR": "Fine Leg", "L": "Point", "R": "Square Leg",
                  "DL": "Cover", "D": "Straight", "DR": "Mid-wicket"}


def pick_zone(shot_internal: str, rng=random) -> str:
    w = SHOT_ZONES.get(shot_internal, _FRONT)
    return rng.choices(list(w), weights=list(w.values()), k=1)[0]


# ── Formations ────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class Formation:
    key: str
    name: str
    blurb: str
    spots: tuple[str, ...]       # exactly 9 (keeper + bowler are extra)


FORMATIONS: dict[str, Formation] = {f.key: f for f in (
    Formation("pp_attack",   "Powerplay Attack",   "New ball: 2 slips + gully, hunt the edge",
              ("Slip", "2nd Slip", "Gully", "Point", "Cover", "Mid-off", "Mid-on", "Square Leg", "Fine Leg")),
    Formation("pp_standard", "Powerplay Standard", "The usual powerplay field for pace",
              ("Slip", "Point", "Cover", "Mid-off", "Mid-on", "Mid-wicket", "Square Leg", "Third Man", "Fine Leg")),
    Formation("pp_square",   "Powerplay Square",   "Point and square leg on the rope",
              ("Slip", "Short Third", "Cover", "Mid-off", "Mid-on", "Mid-wicket", "Short Fine", "Deep Point", "Deep Square")),
    Formation("offside_trap", "Off-side Trap",     "Five in the ring on the off side",
              ("Short Third", "Point", "Cover", "Extra Cover", "Mid-off", "Mid-on", "Short Fine", "Deep Square", "Long-on")),
    Formation("balanced",    "Balanced",           "Middle overs, all areas covered",
              ("Point", "Cover", "Mid-off", "Mid-on", "Mid-wicket", "Square Leg", "Third Man", "Fine Leg", "Long-on")),
    Formation("spin_contain", "Spin Contain",      "Stop the big hits off the spinner",
              ("Point", "Cover", "Mid-off", "Mid-on", "Short Fine", "Deep Cover", "Long-on", "Deep Mid-wicket", "Deep Square")),
    Formation("spin_attack", "Spin Attack",        "Catchers round the bat",
              ("Slip", "Silly Point", "Short Leg", "Point", "Cover", "Mid-off", "Mid-on", "Deep Mid-wicket", "Long-on")),
    Formation("death_yorker", "Death Yorker",      "Yorkers and slower balls, 5 on the rope",
              ("Short Third", "Cover", "Mid-off", "Mid-on", "Deep Point", "Long-on", "Deep Mid-wicket", "Deep Square", "Fine Leg")),
    Formation("death_bouncer", "Death Bouncer",    "Short-ball plan, square and fine on the rope",
              ("Point", "Cover", "Mid-off", "Mid-on", "Third Man", "Deep Square", "Fine Leg", "Deep Mid-wicket", "Long-off")),
    Formation("wide_yorker", "Wide Yorker",        "Bowl wide outside off, pack the off side",
              ("Point", "Cover", "Mid-off", "Mid-on", "Short Fine", "Third Man", "Deep Point", "Deep Cover", "Long-off")),
    Formation("save_single", "Save the Single",    "Everyone in the ring",
              ("Short Third", "Point", "Cover", "Extra Cover", "Mid-off", "Mid-on", "Mid-wicket", "Square Leg", "Short Fine")),
    Formation("tail_hunt",   "Tail-ender Hunt",    "Catchers in for a weak batter",
              ("Slip", "2nd Slip", "Gully", "Short Leg", "Point", "Mid-off", "Mid-on", "Mid-wicket", "Fine Leg")),
)}
CUSTOM = "custom"
SPIN_TYPES = ("Off Spin", "Leg Spin", "Orthodox")


# ── Phase + rules ─────────────────────────────────────────────────────────────
def powerplay_overs(total_overs: int) -> int:
    return max(1, round(int(total_overs or 20) * 0.30))


def death_start(total_overs: int) -> int:
    pp = powerplay_overs(total_overs)
    return max(pp + 1, round(int(total_overs or 20) * 0.75))


def phase_of(over_index: int, total_overs: int) -> str:
    if over_index < powerplay_overs(total_overs):
        return "powerplay"
    if over_index < death_start(total_overs):
        return "middle"
    return "death"


def max_outside(phase: str) -> int:
    return 2 if phase == "powerplay" else 5


def check_spots(spots, phase: str) -> str | None:
    """None if these 9 spots are legal right now, else a short reason for the player."""
    spots = list(spots)
    if len(spots) != 9 or len(set(spots)) != 9 or any(s not in POSITIONS or s in FIXED for s in spots):
        return "A field needs 9 different fielders (keeper and bowler are extra)."
    out = sum(is_deep(s) for s in spots)
    if out > max_outside(phase):
        when = "in the powerplay" if phase == "powerplay" else "after the powerplay"
        return f"Only {max_outside(phase)} fielders can be outside the 30-yard circle {when} (you have {out})."
    leg = sum(is_leg_side(s) for s in spots)
    if leg > 5:
        return f"Only 5 fielders are allowed on the leg side (you have {leg})."
    bsq = sum(is_behind_square_leg(s) for s in spots)
    if bsq > 2:
        return f"Only 2 fielders are allowed behind square on the leg side (you have {bsq})."
    return None


def legal_formations(phase: str) -> list[Formation]:
    return [f for f in FORMATIONS.values() if check_spots(f.spots, phase) is None]


def auto_formation(phase: str, bowling_type: str | None) -> str:
    spin = bowling_type in SPIN_TYPES
    if phase == "powerplay":
        return "pp_square" if spin else "pp_standard"
    if phase == "middle":
        return "spin_contain" if spin else "balanced"
    return "spin_contain" if spin else "death_yorker"


# ── Who stands where ──────────────────────────────────────────────────────────
def _name(p) -> str:
    return str(p.get("name", "")) if isinstance(p, dict) else str(getattr(p, "name", p) or "")


def _role(p) -> str:
    return str((p.get("role") if isinstance(p, dict) else getattr(p, "role", "")) or "")


def _num(p, key, default=0) -> int:
    v = p.get(key, default) if isinstance(p, dict) else getattr(p, key, default)
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def find_keeper(players: list):
    """The XI's wicketkeeper (role WK). Fallback: the weakest bowler (for the picture only)."""
    for p in players:
        if _role(p).upper() == "WK":
            return p
    return min(players, key=lambda p: _num(p, "bowl"), default=None)


def _fill_order(spots) -> list[str]:
    """Close catchers first, then the ring, then the boundary."""
    return sorted(spots, key=lambda s: (0 if POSITIONS[s][1] < 0.3 else 1 if not is_deep(s) else 2, s))


def _btype(p):
    if p is None:
        return None
    return p.get("bowling_type") if isinstance(p, dict) else getattr(p, "bowling_type", None)


def _player_rank(p) -> tuple:
    """Who gets the close / ring spots first: batters and keepers-in-waiting (sharp hands),
    then all-rounders, then bowlers (bowlers go to the boundary, as in real cricket)."""
    order = {"Batter": 0, "WK": 0, "All-Rounder": 1, "Bowler": 2}
    return (order.get(_role(p), 1), -_num(p, "bat"), _name(p))


def auto_assign(spots, fielders: list) -> dict[str, str]:
    """{spot: player name} for these spots, best catchers close in, bowlers in the deep."""
    people = sorted(fielders, key=_player_rank)
    out: dict[str, str] = {}
    for spot, p in zip(_fill_order(spots), people):
        out[spot] = _name(p)
    return out


@dataclass
class FieldPlan:
    """What the bowling captain chose. `assign` is {spot: player name} (9 entries)."""
    mode: str = "auto"                 # "auto" = follows the phase and bowler type, "manual" = fixed by the user
    formation: str = "pp_standard"     # a FORMATIONS key or CUSTOM
    assign: dict | None = None


def _plans(game) -> dict:
    d = game.__dict__.get("_field_plans")
    if d is None:
        d = {}
        game.__dict__["_field_plans"] = d
    return d


def get_plan(game, uid: int) -> FieldPlan:
    plans = _plans(game)
    plan = plans.get(uid)
    if plan is None:
        plan = FieldPlan()
        plans[uid] = plan
    return plan


def set_plan(game, uid: int, plan: FieldPlan) -> None:
    _plans(game)[uid] = plan


def current_phase(game) -> str:
    over = int(getattr(game, "current_legal_balls", 0) or 0) // 6
    return phase_of(over, getattr(game, "overs", 20))


@dataclass
class LiveField:
    """The field as it stands for the next ball."""
    formation: str
    name: str
    mode: str
    phase: str
    spots: dict          # {spot: player dict}   9 fielders
    keeper: object
    bowler: object

    def by_zone(self) -> dict[str, list[str]]:
        out: dict[str, list[str]] = {z: [] for z in ZONES}
        for s in self.spots:
            out[zone_of(s)].append(s)
        return out

    def outside(self) -> int:
        return sum(is_deep(s) for s in self.spots)


def resolve(game, uid: int | None = None, plan: FieldPlan | None = None) -> LiveField | None:
    """The live field of the side that is bowling (or of `uid`). None if it can't be built.
    `plan` = use this plan instead of the saved one (the field editor's draft)."""
    try:
        uid = uid if uid is not None else game.bowling_user_id
        team = game.teams.get(uid, {}) if hasattr(game, "teams") else {}
        players = list(team.get("players", []) if isinstance(team, dict) else team or [])
    except Exception:
        return None
    if len(players) < 3:
        return None
    phase = current_phase(game)
    bowler = game.current_bowler if uid == getattr(game, "bowling_user_id", None) else None
    bname = _name(bowler) if bowler is not None else ""
    keeper = find_keeper([p for p in players if _name(p) != bname]) or players[0]
    kname = _name(keeper)
    fielders = [p for p in players if _name(p) not in (bname, kname)]
    by_name = {_name(p): p for p in fielders}

    plan = plan if plan is not None else get_plan(game, uid)
    if plan.mode == "auto" or plan.formation not in FORMATIONS and plan.formation != CUSTOM:
        fkey = auto_formation(phase, _btype(bowler))
        spots = list(FORMATIONS[fkey].spots)
        assign = auto_assign(spots, fielders)
        mode = "auto"
    else:
        fkey = plan.formation
        assign = dict(plan.assign or {})
        if not assign and fkey in FORMATIONS:
            assign = auto_assign(FORMATIONS[fkey].spots, fielders)
        # a manual field that is not legal any more (should not happen: rules only relax) -> auto
        if check_spots(list(assign), phase) is not None:
            fkey = auto_formation(phase, _btype(bowler))
            assign = auto_assign(FORMATIONS[fkey].spots, fielders)
        mode = "manual"

    # Players change: this over's bowler leaves his spot, last over's bowler takes it.
    spots_named: dict[str, dict] = {}
    used = set()
    for spot, nm in assign.items():
        if nm in by_name and nm not in used:
            spots_named[spot] = by_name[nm]
            used.add(nm)
    free_people = sorted([p for n, p in by_name.items() if n not in used], key=_player_rank)
    free_spots = _fill_order([s for s in assign if s not in spots_named])
    for spot, p in zip(free_spots, free_people):
        spots_named[spot] = p
    name = FORMATIONS[fkey].name if fkey in FORMATIONS else "Custom Field"
    return LiveField(fkey, name, mode, phase, spots_named, keeper, bowler)


def plan_from_live(lf: LiveField) -> FieldPlan:
    """A manual plan that freezes exactly this field (the editor starts from it)."""
    return FieldPlan("manual", lf.formation, {s: _name(p) for s, p in lf.spots.items()})


def matching_formation(spots) -> str:
    """The formation key with exactly these spots, else CUSTOM."""
    want = set(spots)
    for k, f in FORMATIONS.items():
        if set(f.spots) == want:
            return k
    return CUSTOM


def fielder_names(game, uid: int) -> list[str]:
    lf = resolve(game, uid)
    return [_name(p) for p in lf.spots.values()] if lf else []


def short_label(lf: LiveField) -> str:
    """One line for the delivery announcement, e.g. 'Field: Powerplay Standard · 2 on the rope'."""
    n = lf.outside()
    return f"Field: {lf.name} · {n} on the rope"


# ── Effect on the ball ────────────────────────────────────────────────────────
# Tuned so the default fields leave the match's runs and wickets about where they were
# (tests in tmp_test: within about 2% runs / 3% wickets). The field decides WHO stops or
# catches the ball and HOW the runs come, and adds a little risk and reward:
#   ground shot -> a ring fielder saves runs, a gap gives extra runs, the commentary names him
#   lofted shot -> a boundary rider can catch it (the man next door too, a bit less often),
#                  a power hitter clears an open area for six more often
#   lofted over the keeper ("Behind") -> six, 1-3 runs, or caught at third man / fine leg
CUT_OFF_FOUR = 0.25      # ground four into a zone with a boundary rider -> 2
RING_STOP_FOUR = 0.06    # ground four, only ring fielders there -> 1
SAVE_SINGLE = 0.10       # single into a zone with a ring fielder -> dot
GAP_SINGLE = 0.48        # single into a zone with no ring fielder -> 2   (not for Defend)
DEEP_TWO = 0.18          # two into a zone with a boundary rider -> 1
GAP_TWO = 0.36           # two into a zone with no boundary rider -> 4    (not for Defend)
DEEP_THREE = 0.50        # three with a boundary rider there -> 2
SLIP_EDGE = 0.005        # per slip-cordon fielder: a dot (edge) carries and is caught (pace only)
OPEN_EDGE = 0.025        # no slip, gully or third man: a dot (edge) runs away for 4 (pace only)
NAME_FIELDER = 0.65      # a ground ball that goes to a fielder: how often the commentary names him

LOFT_CATCH_SIX = 0.06    # lofted six into a zone with a boundary rider -> caught
LOFT_CATCH_FOUR = 0.05   # lofted four into a zone with a boundary rider -> caught (miscued)
LOFT_CUT_FOUR = 0.20     # lofted four, boundary rider there -> 2 (he gets round)
NEIGHBOUR_CATCH = 0.025  # lofted six/four, no rider there but one in the next zone -> he runs and catches it
DROP_CHANCE = 0.015      # a rope chance goes down instead -> 1 run
POWER_SIX_MAX = 0.18     # lofted four into an OPEN zone -> six, more for a strong batter
POWER_SIX_FROM = 80      # bat rating where the power bonus starts (+1.2% per point above, max POWER_SIX_MAX)

BEHIND_SIX = 0.45        # lofted over the keeper, engine said four -> six
BEHIND_RUNS = ((1, 15), (2, 30), (3, 10))   # ... else this many runs (weights): the man in the deep gets round
BEHIND_CATCH = 0.10      # lofted over the keeper, engine said six -> caught at third man / fine leg (if one is back)

# Swing wickets: a GOOD pace bowler who picks Swing Away / Swing In can find the edge or hit the pad
# on a ball the engine called a dot or a single. Only from bowl 85 up, more for better bowlers.
SWING_FROM = 84          # bowl rating where it starts
SWING_PER_POINT = 0.0016 # +0.16% per bowl point above SWING_FROM ...
SWING_MAX = 0.025        # ... up to 2.5% a ball
SWING_NEW_BALL = 1.3     # powerplay: the new ball swings more
SWING_SPECIALIST = 1.3   # "Swing King" / "Swing Master" playstyle
AWAY_RISKY = ("Drive", "Cut", "Lofted")             # chasing the outswinger: edge
IN_RISKY = ("Flick", "Pull", "Sweep", "Lofted", "Reverse-Sweep")   # across the line to the inswinger: pad / stumps
BEATEN_LINE = 3.0        # how much more often the commentary says "beaten" without a wicket

_EDGE_SHOTS = ("Drive", "Cut", "Lofted")
_ZONE_ORDER = ["Square Leg", "Fine Leg", "Behind", "Third Man", "Point", "Cover", "Straight", "Mid-wicket"]


def neighbours(zone: str) -> list[str]:
    i = _ZONE_ORDER.index(zone)
    return [_ZONE_ORDER[(i - 1) % 8], _ZONE_ORDER[(i + 1) % 8]]


def _short(name: str) -> str:
    parts = str(name).split()
    return parts[-1] if parts else str(name)


def _clean_name(name: str) -> str:
    """'Virat Kohli (TOTY)' -> 'Virat Kohli' for commentary."""
    s = str(name)
    i = s.rfind(" (")
    return s[:i] if i > 0 and s.endswith(")") else s


# ── Commentary lines ({f} fielder surname, {pos} his spot, {zone} the area, {r} runs) ─────
LINES: dict[str, list[str]] = {
    "dot_ring": [
        "Punched straight to {f} at {pos}. No run.",
        "Firmly hit, but {f} at {pos} is right there. Dot ball.",
        "{f} gets down well at {pos} and stops it. No run.",
        "Straight to {f} at {pos}. They stay put.",
        "Well hit, but it finds {f} at {pos}. Nothing doing.",
    ],
    "saved_single": [
        "{f} swoops in from {pos} and the single is gone.",
        "Quick hands from {f} at {pos}. They think about the run and say no.",
        "{f} attacks the ball at {pos}. No single there.",
    ],
    "single_ring": [
        "Pushed towards {f} at {pos} and they scamper through for one.",
        "Worked to {f} at {pos}. Easy single.",
        "Tapped towards {pos}, {f} fields, and they take one.",
        "Dropped in front of {f} at {pos}, sharp running, one run.",
    ],
    "single_deep": [
        "Hit down to {f} at {pos}. Just the one.",
        "Into the deep, {f} mops up at {pos}. Single.",
    ],
    "two_deep": [
        "{f} chases it down at {pos}. They come back for two.",
        "Placed wide of {f} at {pos}, good running, two.",
    ],
    "deep_two_to_one": [
        "{f} is quick off the mark at {pos}. Only one.",
        "{f} cuts the angle at {pos}, they have to settle for a single.",
    ],
    "deep_three": [
        "Flat throw from {f} at {pos}. They settle for two.",
    ],
    "cut_off_four": [
        "{f} slides at {pos} and keeps it to two. Brilliant effort!",
        "Hit well, but {f} runs across from {pos} and cuts it off. Two.",
        "Looked like four all the way, then {f} at {pos} dives and saves two.",
    ],
    "ring_stop_four": [
        "Full-length dive by {f} at {pos}! Saves three, just a single.",
    ],
    "gap_single": [
        "Placed into the gap at {zone}. They come back for two.",
        "Nobody at {zone}, so they push hard for two.",
    ],
    "gap_four": [
        "Through the gap at {zone}, no one in the deep. Four!",
        "Finds the gap at {zone} and it races away. Four!",
    ],
    "catch_deep": [
        "CAUGHT! {f} settles under it at {pos}. Gone!",
        "CAUGHT on the rope! {f} at {pos} holds a good one.",
        "CAUGHT! It hangs up there forever and {f} takes it at {pos}.",
        "CAUGHT! Did not get all of it, {f} at {pos} says thank you.",
    ],
    "catch_neighbour": [
        "CAUGHT! {f} runs a long way from {pos} and takes a stunner!",
        "CAUGHT! {f} covers so much ground from {pos}. What a catch!",
    ],
    "catch_slip": [
        "CAUGHT! Thick edge, {f} at {pos} takes it low.",
        "CAUGHT in the cordon! {f} at {pos} makes no mistake.",
    ],
    "dropped": [
        "DROPPED! {f} at {pos} gets both hands to it and spills it. One run.",
        "Put down! {f} at {pos} cannot hold on. They scramble a single.",
    ],
    "loft_six_over": [
        "Lofted over {f} at {pos}, and that is SIX!",
        "Clean strike, {f} at {pos} can only watch it sail over. SIX!",
    ],
    "loft_four_over": [
        "Over {f} at {pos}, one bounce and into the rope. Four.",
        "Lifted over the head of {f} at {pos}. Four.",
    ],
    "loft_four_past_deep": [
        "Just wide of {f} at {pos}, and it beats him to the rope. Four.",
        "{f} at {pos} runs hard but cannot get there. Four.",
    ],
    "power_six": [
        "Nobody back at {zone} and he goes all the way. SIX!",
        "Pure power! Over {zone} and into the crowd. SIX!",
    ],
    "loft_cut_four": [
        "In the air towards {pos}, {f} gets round and holds them to two.",
    ],
    "behind_six": [
        "Ramped over the keeper! That goes all the way. SIX!",
        "Cheeky! Paddled over the keeper's head for SIX!",
    ],
    "behind_runs": [
        "Ramped over the keeper, {f} at {pos} gets round to it. {r}.",
        "Over the keeper's head, {f} hunts it down at {pos}. {r}.",
    ],
    "behind_runs_open": [
        "Ramped over the keeper, nobody behind. {r}.",
    ],
    "behind_catch": [
        "CAUGHT! Top edge over the keeper, {f} at {pos} runs in and takes it.",
        "CAUGHT! He tried the ramp, {f} at {pos} was waiting for it.",
    ],
    "swing_keeper": [
        "CAUGHT behind! Shapes away late, the faintest edge, and {f} takes it.",
        "CAUGHT! Lovely outswinger, a thin nick, {f} behind the stumps does the rest.",
        "CAUGHT behind! Draws him into the drive, it moves away, and {f} gloves it.",
    ],
    "swing_slip": [
        "CAUGHT at {pos}! The outswinger takes the edge and {f} holds on.",
        "CAUGHT! Pitched up, swings away, edged, and {f} at {pos} takes a sharp one.",
        "CAUGHT in the slips! Classic outswing bowling, {f} at {pos} makes no mistake.",
    ],
    "swing_edge_four": [
        "Edged! It flies through where second slip would be. Four, lucky.",
        "Outside edge, but nobody in the slips. It runs away for four.",
    ],
    "swing_edge_safe": [
        "Edged! It falls just short of the fielder. Survives.",
        "Thick edge, but it drops safely. Lucky batter.",
    ],
    "swing_beaten": [
        "Beaten! Shapes away late and misses the outside edge.",
        "Lovely ball, swings away, he is groping for it and misses.",
        "Too good! It moves late and beats the bat.",
    ],
    "swing_lbw": [
        "LBW! Swings back in late and traps him right in front.",
        "PLUMB! Late inswing, struck on the pad in front of middle. Out LBW.",
        "LBW! He plays across the line and the inswinger hits him on the knee roll.",
    ],
    "swing_bowled": [
        "BOWLED! Through the gate, the inswinger crashes into the stumps.",
        "BOWLED! Big inswing, he plays all around it and the stumps are a mess.",
        "BOWLED! Swings in late, beats the inside edge and hits middle stump.",
    ],
    "swing_pad": [
        "Swings back in and hits the pad. Big appeal, but it was going down leg.",
        "Struck on the pad by the inswinger! The umpire says no, missing leg.",
    ],
    "edge_four": [
        "Outside edge, no slip, no third man. It runs away for four.",
    ],
}
_RUN_WORD = {1: "One run", 2: "Two runs", 3: "Three runs"}


@dataclass
class FieldEvent:
    outcome: str                 # possibly changed outcome
    line: str = ""               # the commentary line for this ball ("" = normal commentary)
    catch: bool = False          # the field turned this ball into a catch (no DRS for it)
    zone: str = ""
    kind: str = ""               # commentary wicket kind for a catch: caught_deep / caught_slip


def apply(lf: LiveField | None, outcome: str, shot_internal: str, delivery_internal: str,
          bowling_type: str | None, *, free_hit: bool = False, zone: str | None = None,
          bat: int = 80, swing: str | None = None, bowl: int = 80, swing_specialist: bool = False,
          rng=random) -> FieldEvent:
    """Let the field shape this ball. Never touches wides / no-balls / wickets the engine already
    gave, and never makes a catch on a free hit.
    `zone` = where the batter aimed (direction grid); without it the shot's usual areas are used.
    `bat`  = the striker's batting rating (power hitters clear open areas more often).
    `swing` = the pace bowler's first button ("Outswing" / "Inswing"), `bowl` his rating:
              a good swing bowler can find the edge (outswing) or the pad / stumps (inswing)."""
    if lf is None or outcome not in ("0", "1", "2", "3", "4", "6") or shot_internal in (None, "", "Leave"):
        return FieldEvent(outcome)
    zone = zone if zone in ZONES else pick_zone(shot_internal, rng)
    byz = lf.by_zone()
    in_zone = byz.get(zone, [])
    deep = [s for s in in_zone if is_deep(s)]
    ring = [s for s in in_zone if not is_deep(s)]
    near_deep = [s for z in neighbours(zone) for s in byz.get(z, []) if is_deep(s)]
    pace = bowling_type not in SPIN_TYPES
    loft = shot_internal == "Lofted"
    defend = shot_internal == "Defend"

    def ev(new, key, spots=None, catch=False, kind="", r=0):
        f = pos = ""
        if spots:
            sp = rng.choice(spots)
            f, pos = _short(_clean_name(_name(lf.spots[sp]))), sp.lower()
        line = rng.choice(LINES[key]).format(f=f, pos=pos, zone=zone.lower(), r=_RUN_WORD.get(r, ""))
        return FieldEvent(new, line, catch=catch, zone=zone, kind=kind)

    # ── swing: a good bowler beats the bat on a ball the engine called a dot or a single ─────
    sw = _swing_event(lf, outcome, shot_internal, swing, bowl, swing_specialist, pace, free_hit, ev, rng)
    if sw is not None:
        return sw

    # ── lofted over the keeper (ramp / scoop in the air) ─────────────────────
    if loft and zone == "Behind":
        if outcome == "6":
            if near_deep and not free_hit and rng.random() < BEHIND_CATCH:
                return ev("W", "behind_catch", near_deep, catch=True, kind="caught_deep")
            return ev("6", "behind_six")
        if outcome == "4":
            if rng.random() < BEHIND_SIX:
                return ev("6", "behind_six")
            runs = rng.choices([r for r, _ in BEHIND_RUNS], weights=[w for _, w in BEHIND_RUNS], k=1)[0]
            if near_deep:
                return ev(str(runs), "behind_runs", near_deep, r=runs)
            return ev(str(runs), "behind_runs_open", r=runs)
        return FieldEvent(outcome, zone=zone)

    # ── lofted shots ─────────────────────────────────────────────────────────
    if loft and outcome in ("4", "6"):
        if deep and not free_hit:
            p_catch = LOFT_CATCH_SIX if outcome == "6" else LOFT_CATCH_FOUR
            roll = rng.random()
            if roll < p_catch:
                return ev("W", "catch_deep", deep, catch=True, kind="caught_deep")
            if roll < p_catch + DROP_CHANCE:
                return ev("1", "dropped", deep)
        elif near_deep and not free_hit and rng.random() < NEIGHBOUR_CATCH:
            return ev("W", "catch_neighbour", near_deep, catch=True, kind="caught_deep")
        if outcome == "4":
            if deep and rng.random() < LOFT_CUT_FOUR:
                return ev("2", "loft_cut_four", deep)
            if not deep:
                p_six = min(POWER_SIX_MAX, max(0.0, (int(bat or 0) - POWER_SIX_FROM) * 0.012))
                if rng.random() < p_six:
                    return ev("6", "power_six")
            if rng.random() < NAME_FIELDER:
                if deep:
                    return ev("4", "loft_four_past_deep", deep)
                if ring:
                    return ev("4", "loft_four_over", ring)
            return FieldEvent("4", zone=zone)
        if in_zone and rng.random() < NAME_FIELDER:
            return ev("6", "loft_six_over", in_zone)
        return FieldEvent("6", zone=zone)

    # ── ground shots ─────────────────────────────────────────────────────────
    if outcome == "6" and deep and not free_hit and rng.random() < LOFT_CATCH_SIX / 2:
        return ev("W", "catch_deep", deep, catch=True, kind="caught_deep")
    if outcome == "4":
        if deep and rng.random() < CUT_OFF_FOUR:
            return ev("2", "cut_off_four", deep)
        if not deep and ring and rng.random() < RING_STOP_FOUR:
            return ev("1", "ring_stop_four", ring)
    if outcome == "3" and deep and rng.random() < DEEP_THREE:
        return ev("2", "deep_three", deep)
    if outcome == "2":
        if deep and rng.random() < DEEP_TWO:
            return ev("1", "deep_two_to_one", deep)
        if not deep and not defend and rng.random() < GAP_TWO:
            return ev("4", "gap_four")
        if deep and rng.random() < NAME_FIELDER:
            return ev("2", "two_deep", deep)
    if outcome == "1":
        if ring and rng.random() < SAVE_SINGLE:
            return ev("0", "saved_single", ring)
        if not ring and not defend and rng.random() < GAP_SINGLE:
            return ev("2", "gap_single")
        if ring and rng.random() < NAME_FIELDER:
            return ev("1", "single_ring", ring)
        if deep and rng.random() < NAME_FIELDER:
            return ev("1", "single_deep", deep)
    if outcome == "0":
        if pace and shot_internal in _EDGE_SHOTS:
            cordon = [s for s in lf.spots if s in SLIP_SPOTS]
            if cordon and not free_hit and rng.random() < SLIP_EDGE * len(cordon):
                return ev("W", "catch_slip", cordon, catch=True, kind="caught_slip")
            open_edge = not cordon and not any(zone_of(s) == "Third Man" for s in lf.spots)
            if open_edge and rng.random() < OPEN_EDGE:
                return ev("4", "edge_four")
        if ring and not defend and rng.random() < NAME_FIELDER * 0.6:
            return ev("0", "dot_ring", ring)
    return FieldEvent(outcome, zone=zone)


def _swing_chance(bowl: int, phase: str, specialist: bool) -> float:
    p = min(SWING_MAX, max(0.0, (int(bowl or 0) - SWING_FROM) * SWING_PER_POINT))
    if phase == "powerplay":
        p *= SWING_NEW_BALL
    if specialist:
        p *= SWING_SPECIALIST
    return p


def _swing_event(lf, outcome, shot, swing, bowl, specialist, pace, free_hit, ev, rng):
    """Edge to the keeper / slips (outswing) or LBW / bowled (inswing), or a 'beaten' line."""
    if not pace or outcome not in ("0", "1") or swing not in ("Outswing", "Inswing"):
        return None
    p = _swing_chance(bowl, lf.phase, specialist)
    if p <= 0:
        return None
    if swing == "Outswing":
        p *= 1.5 if shot in AWAY_RISKY else (0.5 if shot == "Defend" else 0.8)
        roll = rng.random()
        if roll < p and not free_hit:
            cordon = [s for s in lf.spots if s in SLIP_SPOTS]
            r2 = rng.random()
            if r2 < 0.45 and lf.keeper is not None:                    # thin edge to the keeper
                f = _short(_clean_name(_name(lf.keeper)))
                return FieldEvent("W", rng.choice(LINES["swing_keeper"]).format(f=f, pos="keeper", zone="", r=""),
                                  catch=True, zone="Behind", kind="caught_slip")
            if cordon:                                                  # thicker edge to the slips
                return ev("W", "swing_slip", cordon, catch=True, kind="caught_slip")
            if r2 < 0.75:                                               # no slip there: lucky
                return ev("4", "swing_edge_four")
            return ev(outcome, "swing_edge_safe")
        if outcome == "0" and roll < p * (1 + BEATEN_LINE):
            return ev("0", "swing_beaten")
        return None
    # Inswing
    p *= 1.5 if shot in IN_RISKY else (0.6 if shot == "Defend" else 1.0)
    roll = rng.random()
    if roll < p and not free_hit:
        if rng.random() < 0.6:
            return FieldEvent("W", rng.choice(LINES["swing_lbw"]), zone="Straight", kind="lbw")
        return FieldEvent("W", rng.choice(LINES["swing_bowled"]), zone="Straight", kind="bowled")
    if outcome == "0" and roll < p * 2:
        return ev("0", "swing_pad")
    return None
