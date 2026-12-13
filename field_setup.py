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
# Tuned so the default fields leave the match's runs and wickets about where they were.
CUT_OFF_FOUR = 0.25      # a four into a zone with a boundary rider becomes 2
RING_STOP_FOUR = 0.06    # a ground four into a zone with only ring fielders becomes 1
CATCH_ON_ROPE = 0.05     # a six into a zone with a boundary rider is caught
SAVE_SINGLE = 0.10       # a single into a zone with a ring fielder becomes a dot
GAP_SINGLE = 0.48        # a single into a zone with no ring fielder becomes 2
DEEP_TWO = 0.18          # a two into a zone with a boundary rider becomes 1
GAP_TWO = 0.36           # a two into a zone with no boundary rider races away for 4
DEEP_THREE = 0.50        # a three with a boundary rider there becomes 2
SLIP_EDGE = 0.005        # per slip-cordon fielder: a dot (edge) carries and is caught (pace only)
OPEN_EDGE = 0.025        # no slip/gully/third man at all: a dot (edge) runs away for 4 (pace only)

_EDGE_SHOTS = ("Drive", "Cut", "Lofted")


def _short(name: str) -> str:
    parts = str(name).split()
    return parts[-1] if parts else str(name)


def _clean_name(name: str) -> str:
    """'Virat Kohli (TOTY)' -> 'Virat Kohli' for commentary."""
    s = str(name)
    i = s.rfind(" (")
    return s[:i] if i > 0 and s.endswith(")") else s


@dataclass
class FieldEvent:
    outcome: str                 # possibly changed outcome
    line: str = ""               # one commentary line ("" = nothing to say)
    catch: bool = False          # the field turned this ball into a catch (no DRS for it)
    zone: str = ""
    kind: str = ""               # commentary wicket kind for a catch: caught_deep / caught_slip


def apply(lf: LiveField | None, outcome: str, shot_internal: str, delivery_internal: str,
          bowling_type: str | None, *, free_hit: bool = False, zone: str | None = None,
          rng=random) -> FieldEvent:
    """Let the field change this ball's result a little. Never touches wides / no-balls / wickets
    the engine already gave, and never makes a catch on a free hit.
    `zone` = where the batter aimed (direction grid); without it the shot's usual areas are used."""
    if lf is None or outcome not in ("0", "1", "2", "3", "4", "6") or shot_internal in (None, "", "Leave"):
        return FieldEvent(outcome)
    zone = zone if zone in ZONES else pick_zone(shot_internal, rng)   # the batter's own direction wins
    in_zone = lf.by_zone().get(zone, [])
    deep = [s for s in in_zone if is_deep(s)]
    ring = [s for s in in_zone if not is_deep(s)]
    pace = bowling_type not in SPIN_TYPES

    def who(spots):
        s = rng.choice(spots)
        return s, _clean_name(_name(lf.spots[s]))

    if outcome == "6" and deep and not free_hit and rng.random() < CATCH_ON_ROPE:
        s, n = who(deep)
        return FieldEvent("W", f"Taken on the rope! {n} holds it at {s}.", catch=True, zone=zone, kind="caught_deep")
    if outcome == "4":
        if deep and rng.random() < CUT_OFF_FOUR:
            s, n = who(deep)
            return FieldEvent("2", f"{n} cuts it off at {s}. Two runs.", zone=zone)
        if not deep and ring and shot_internal != "Lofted" and rng.random() < RING_STOP_FOUR:
            s, n = who(ring)
            return FieldEvent("1", f"Great stop by {n} at {s}. Just a single.", zone=zone)
    if outcome == "3" and deep and rng.random() < DEEP_THREE:
        s, n = who(deep)
        return FieldEvent("2", f"Quick work by {n} at {s} keeps it to two.", zone=zone)
    if outcome == "2":
        if deep and rng.random() < DEEP_TWO:
            s, n = who(deep)
            return FieldEvent("1", f"{n} is quick to it at {s}. One run.", zone=zone)
        if not deep and shot_internal != "Defend" and rng.random() < GAP_TWO:
            return FieldEvent("4", f"No one in the deep at {zone}! It races away for four.", zone=zone)
    if outcome == "1":
        if ring and rng.random() < SAVE_SINGLE:
            s, n = who(ring)
            return FieldEvent("0", f"{n} at {s} saves the single.", zone=zone)
        if not ring and shot_internal != "Defend" and rng.random() < GAP_SINGLE:
            return FieldEvent("2", f"Placed into the gap at {zone}. They come back for two.", zone=zone)
    if outcome == "0" and pace and shot_internal in _EDGE_SHOTS:
        cordon = [s for s in lf.spots if s in SLIP_SPOTS]
        if cordon and not free_hit and rng.random() < SLIP_EDGE * len(cordon):
            s, n = who(cordon)
            return FieldEvent("W", f"Edged and taken! {n} at {s}.", catch=True, zone="Third Man", kind="caught_slip")
        open_edge = not cordon and not any(zone_of(s) == "Third Man" for s in lf.spots)
        if open_edge and rng.random() < OPEN_EDGE:
            return FieldEvent("4", "Outside edge, and no slip, no third man. It runs away for four.", zone="Third Man")
    return FieldEvent(outcome, zone=zone)
