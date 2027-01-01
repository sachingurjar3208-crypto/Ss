import math
import random
from data import DELIVERY_BUTTON_MAP, SHOT_BUTTON_MAP

# Playstyle "narratives" chosen on a player's card (/cardmaker, /editcard,
# /setplaystylelogo) are looked up by player name and switched on here.
# If the card database can't be read, matches simply run without them.
try:
    from card_db import get_player_narratives
except Exception:  # pragma: no cover - never let a card problem break a match
    def get_player_narratives(name):
        return []


def player_attributes(player) -> list:
    """Attributes for one player dict: any set on the dict itself plus the
    narratives on that player's card (matched by name)."""
    attrs = list(player.get("attributes") or [])
    name = player.get("name")
    if name:
        try:
            attrs += [a for a in get_player_narratives(name) if a not in attrs]
        except Exception:
            pass
    return attrs

# Perfect shot v a stronger bowler: this share of his rating edge (above 85 / the batter) is ignored.
PERFECT_BOWL_DAMP = 0.5
PERFECT_DOT_MULT = 0.82    # ...and fewer dot balls on that perfect shot

# Extra wickets (Dec 2026): +20% when the bowler is as good as / better than the batter,
# fading to +0% when the batter is 15+ points better (an 80 bowler doesn't keep removing a 99 batter).
WKT_BOOST = 0.20
WKT_BOOST_FADE = 15

# Wide chance by the bowler's BOWL rating (see the end of calculate_outcome).
WIDE_BASE = 0.025     # at 85 bowl
WIDE_STEP = 0.0008    # per bowl point
WIDE_MIN, WIDE_MAX = 0.010, 0.045

BASE_WEIGHTS = {
    "0": 35, "1": 22, "2": 10, "3": 3,
    "4": 11, "6": 5, "W": 8, "Wd": 4, "NB": 2,
}

MATCHUP_MATRIX = {
    # Fast deliveries
    ("Fast",        "Drive"):         {"bat": 1.2, "wkt": 0.9},
    ("Fast",        "Pull"):          {"bat": 0.8, "wkt": 1.3},
    ("Fast",        "Cut"):           {"bat": 1.0, "wkt": 1.0},
    ("Fast",        "Sweep"):         {"bat": 0.5, "wkt": 1.6},
    ("Fast",        "Lofted"):        {"bat": 1.3, "wkt": 1.4},
    ("Fast",        "Flick"):         {"bat": 1.1, "wkt": 0.9},
    ("Fast",        "Defend"):        {"bat": 0.3, "wkt": 0.5},
    ("Fast",        "Reverse-Sweep"): {"bat": 0.7, "wkt": 1.6},
    ("Swing",       "Drive"):         {"bat": 0.7, "wkt": 1.6},
    ("Swing",       "Pull"):          {"bat": 0.7, "wkt": 1.3},
    ("Swing",       "Cut"):           {"bat": 0.8, "wkt": 1.4},
    ("Swing",       "Sweep"):         {"bat": 0.6, "wkt": 1.4},
    ("Swing",       "Lofted"):        {"bat": 0.9, "wkt": 1.8},
    ("Swing",       "Flick"):         {"bat": 1.2, "wkt": 0.8},
    ("Swing",       "Defend"):        {"bat": 0.4, "wkt": 0.6},
    ("Swing",       "Reverse-Sweep"): {"bat": 0.5, "wkt": 1.8},
    ("Yorker",      "Drive"):         {"bat": 0.5, "wkt": 2.0},
    ("Yorker",      "Pull"):          {"bat": 0.3, "wkt": 2.5},
    ("Yorker",      "Cut"):           {"bat": 0.4, "wkt": 2.0},
    ("Yorker",      "Sweep"):         {"bat": 0.4, "wkt": 1.8},
    ("Yorker",      "Lofted"):        {"bat": 0.3, "wkt": 2.5},
    ("Yorker",      "Flick"):         {"bat": 0.9, "wkt": 1.2},
    ("Yorker",      "Defend"):        {"bat": 0.6, "wkt": 0.7},
    ("Yorker",      "Reverse-Sweep"): {"bat": 0.5, "wkt": 2.0},
    ("Bouncer",     "Drive"):         {"bat": 0.3, "wkt": 2.5},
    ("Bouncer",     "Pull"):          {"bat": 1.9, "wkt": 0.6},
    ("Bouncer",     "Cut"):           {"bat": 1.2, "wkt": 0.8},
    ("Bouncer",     "Sweep"):         {"bat": 0.4, "wkt": 2.0},
    ("Bouncer",     "Lofted"):        {"bat": 0.7, "wkt": 1.6},
    ("Bouncer",     "Flick"):         {"bat": 0.4, "wkt": 2.0},
    ("Bouncer",     "Defend"):        {"bat": 0.4, "wkt": 0.8},
    ("Bouncer",     "Reverse-Sweep"): {"bat": 0.3, "wkt": 2.5},
    ("Good Length", "Drive"):         {"bat": 1.0, "wkt": 1.0},
    ("Good Length", "Pull"):          {"bat": 0.7, "wkt": 1.2},
    ("Good Length", "Cut"):           {"bat": 0.8, "wkt": 1.1},
    ("Good Length", "Sweep"):         {"bat": 0.7, "wkt": 1.2},
    ("Good Length", "Lofted"):        {"bat": 1.2, "wkt": 1.3},
    ("Good Length", "Flick"):         {"bat": 0.9, "wkt": 1.0},
    ("Good Length", "Defend"):        {"bat": 0.4, "wkt": 0.5},
    ("Good Length", "Reverse-Sweep"): {"bat": 0.6, "wkt": 1.5},
    ("Full",        "Drive"):         {"bat": 1.9, "wkt": 0.5},
    ("Full",        "Pull"):          {"bat": 0.6, "wkt": 1.4},
    ("Full",        "Cut"):           {"bat": 0.8, "wkt": 1.1},
    ("Full",        "Sweep"):         {"bat": 0.8, "wkt": 1.1},
    ("Full",        "Lofted"):        {"bat": 1.8, "wkt": 1.0},
    ("Full",        "Flick"):         {"bat": 1.7, "wkt": 0.6},
    ("Full",        "Defend"):        {"bat": 0.3, "wkt": 0.4},
    ("Full",        "Reverse-Sweep"): {"bat": 0.5, "wkt": 1.6},
    # Off Spin
    ("Off Break",   "Drive"):         {"bat": 0.8, "wkt": 1.4},
    ("Off Break",   "Pull"):          {"bat": 0.6, "wkt": 1.4},
    ("Off Break",   "Cut"):           {"bat": 0.7, "wkt": 1.3},
    ("Off Break",   "Sweep"):         {"bat": 1.7, "wkt": 0.5},
    ("Off Break",   "Lofted"):        {"bat": 1.3, "wkt": 1.2},
    ("Off Break",   "Flick"):         {"bat": 1.1, "wkt": 0.9},
    ("Off Break",   "Defend"):        {"bat": 0.4, "wkt": 0.6},
    ("Off Break",   "Reverse-Sweep"): {"bat": 1.4, "wkt": 0.7},
    ("Doosra",      "Drive"):         {"bat": 0.7, "wkt": 1.5},
    ("Doosra",      "Pull"):          {"bat": 0.6, "wkt": 1.5},
    ("Doosra",      "Cut"):           {"bat": 0.7, "wkt": 1.4},
    ("Doosra",      "Sweep"):         {"bat": 0.5, "wkt": 2.0},
    ("Doosra",      "Lofted"):        {"bat": 1.0, "wkt": 1.4},
    ("Doosra",      "Flick"):         {"bat": 0.8, "wkt": 1.3},
    ("Doosra",      "Defend"):        {"bat": 0.5, "wkt": 0.8},
    ("Doosra",      "Reverse-Sweep"): {"bat": 1.5, "wkt": 0.8},
    ("Carrom Ball", "Drive"):         {"bat": 0.8, "wkt": 1.3},
    ("Carrom Ball", "Pull"):          {"bat": 0.7, "wkt": 1.3},
    ("Carrom Ball", "Cut"):           {"bat": 0.9, "wkt": 1.2},
    ("Carrom Ball", "Sweep"):         {"bat": 0.9, "wkt": 1.3},
    ("Carrom Ball", "Lofted"):        {"bat": 1.1, "wkt": 1.3},
    ("Carrom Ball", "Flick"):         {"bat": 1.0, "wkt": 1.0},
    ("Carrom Ball", "Defend"):        {"bat": 0.4, "wkt": 0.7},
    ("Carrom Ball", "Reverse-Sweep"): {"bat": 1.1, "wkt": 1.2},
    ("Arm Ball",    "Drive"):         {"bat": 1.2, "wkt": 0.9},
    ("Arm Ball",    "Pull"):          {"bat": 0.7, "wkt": 1.3},
    ("Arm Ball",    "Cut"):           {"bat": 0.8, "wkt": 1.2},
    ("Arm Ball",    "Sweep"):         {"bat": 0.6, "wkt": 1.5},
    ("Arm Ball",    "Lofted"):        {"bat": 1.2, "wkt": 1.2},
    ("Arm Ball",    "Flick"):         {"bat": 1.1, "wkt": 0.9},
    ("Arm Ball",    "Defend"):        {"bat": 0.4, "wkt": 0.6},
    ("Arm Ball",    "Reverse-Sweep"): {"bat": 0.7, "wkt": 1.5},
    ("Top Spin",    "Drive"):         {"bat": 0.7, "wkt": 1.4},
    ("Top Spin",    "Pull"):          {"bat": 0.7, "wkt": 1.3},
    ("Top Spin",    "Cut"):           {"bat": 0.7, "wkt": 1.3},
    ("Top Spin",    "Sweep"):         {"bat": 0.8, "wkt": 1.3},
    ("Top Spin",    "Lofted"):        {"bat": 0.9, "wkt": 1.5},
    ("Top Spin",    "Flick"):         {"bat": 0.9, "wkt": 1.1},
    ("Top Spin",    "Defend"):        {"bat": 0.5, "wkt": 0.7},
    ("Top Spin",    "Reverse-Sweep"): {"bat": 1.0, "wkt": 1.3},
    # Leg Spin
    ("Drift Ball",  "Drive"):         {"bat": 0.9, "wkt": 1.1},
    ("Drift Ball",  "Pull"):          {"bat": 0.7, "wkt": 1.2},
    ("Drift Ball",  "Cut"):           {"bat": 0.8, "wkt": 1.2},
    ("Drift Ball",  "Sweep"):         {"bat": 1.2, "wkt": 0.9},
    ("Drift Ball",  "Lofted"):        {"bat": 1.0, "wkt": 1.2},
    ("Drift Ball",  "Flick"):         {"bat": 1.1, "wkt": 0.9},
    ("Drift Ball",  "Defend"):        {"bat": 0.4, "wkt": 0.7},
    ("Drift Ball",  "Reverse-Sweep"): {"bat": 0.8, "wkt": 1.4},
    ("Leg Break",   "Drive"):         {"bat": 0.7, "wkt": 1.4},
    ("Leg Break",   "Pull"):          {"bat": 0.6, "wkt": 1.4},
    ("Leg Break",   "Cut"):           {"bat": 1.4, "wkt": 0.7},
    ("Leg Break",   "Sweep"):         {"bat": 0.7, "wkt": 1.4},
    ("Leg Break",   "Lofted"):        {"bat": 1.1, "wkt": 1.3},
    ("Leg Break",   "Flick"):         {"bat": 0.8, "wkt": 1.2},
    ("Leg Break",   "Defend"):        {"bat": 0.4, "wkt": 0.7},
    ("Leg Break",   "Reverse-Sweep"): {"bat": 0.8, "wkt": 1.5},
    ("Googly",      "Drive"):         {"bat": 0.6, "wkt": 1.8},
    ("Googly",      "Pull"):          {"bat": 0.6, "wkt": 1.6},
    ("Googly",      "Cut"):           {"bat": 0.7, "wkt": 1.5},
    ("Googly",      "Sweep"):         {"bat": 0.5, "wkt": 2.1},
    ("Googly",      "Lofted"):        {"bat": 0.9, "wkt": 1.6},
    ("Googly",      "Flick"):         {"bat": 0.7, "wkt": 1.5},
    ("Googly",      "Defend"):        {"bat": 0.5, "wkt": 0.8},
    ("Googly",      "Reverse-Sweep"): {"bat": 1.7, "wkt": 0.6},
    ("Flipper",     "Drive"):         {"bat": 0.7, "wkt": 1.6},
    ("Flipper",     "Pull"):          {"bat": 0.5, "wkt": 1.8},
    ("Flipper",     "Cut"):           {"bat": 0.6, "wkt": 1.5},
    ("Flipper",     "Sweep"):         {"bat": 0.5, "wkt": 2.0},
    ("Flipper",     "Lofted"):        {"bat": 0.6, "wkt": 1.8},
    ("Flipper",     "Flick"):         {"bat": 0.7, "wkt": 1.4},
    ("Flipper",     "Defend"):        {"bat": 0.5, "wkt": 0.9},
    ("Flipper",     "Reverse-Sweep"): {"bat": 0.7, "wkt": 1.7},
    ("Top Spinner", "Drive"):         {"bat": 0.7, "wkt": 1.5},
    ("Top Spinner", "Pull"):          {"bat": 0.7, "wkt": 1.4},
    ("Top Spinner", "Cut"):           {"bat": 0.8, "wkt": 1.3},
    ("Top Spinner", "Sweep"):         {"bat": 0.8, "wkt": 1.4},
    ("Top Spinner", "Lofted"):        {"bat": 0.9, "wkt": 1.5},
    ("Top Spinner", "Flick"):         {"bat": 0.9, "wkt": 1.2},
    ("Top Spinner", "Defend"):        {"bat": 0.5, "wkt": 0.8},
    ("Top Spinner", "Reverse-Sweep"): {"bat": 1.0, "wkt": 1.4},
    ("Slider",      "Drive"):         {"bat": 0.9, "wkt": 1.2},
    ("Slider",      "Pull"):          {"bat": 0.7, "wkt": 1.3},
    ("Slider",      "Cut"):           {"bat": 0.8, "wkt": 1.2},
    ("Slider",      "Sweep"):         {"bat": 1.4, "wkt": 0.7},
    ("Slider",      "Lofted"):        {"bat": 1.0, "wkt": 1.2},
    ("Slider",      "Flick"):         {"bat": 1.1, "wkt": 0.9},
    ("Slider",      "Defend"):        {"bat": 0.4, "wkt": 0.7},
    ("Slider",      "Reverse-Sweep"): {"bat": 0.9, "wkt": 1.3},
}

# ── Shot profile + perfect-shot bonus (single-click batting buttons) ─────────
# Multipliers on the ball weights, per internal shot name. Nothing here is a ground-only or
# air-only shot: Drive / Flick / Cut / Pull / Sweep all keep a real chance of 4 AND 6.
SHOT_PROFILE = {
    "Drive":         {"4": 1.10},
    "Flick":         {"1": 1.20, "2": 1.20, "4": 0.95, "6": 0.80, "W": 0.80},   # safe, rotates the strike
    "Cut":           {"4": 1.10, "6": 1.05},
    "Pull":          {"6": 1.50, "W": 1.10},                                    # risky, big sixes
    "Sweep":         {"1": 1.10, "2": 1.10, "6": 1.10, "W": 1.05},
    "Lofted":        {"6": 3.20, "1": 0.65, "2": 0.65, "3": 0.65, "0": 1.15, "W": 1.50},   # all-in
    "Reverse-Sweep": {"4": 1.10, "6": 1.30, "W": 1.20},
    "Defend":        {"W": 0.30},                                               # the safest shot (~3% out)
}

# A direction that is not the perfect one for the ball: mostly dots and 1-2-3, rarely out.
OFF_TARGET_MULT = {"0": 1.15, "1": 1.30, "2": 1.25, "3": 1.20, "4": 0.55, "6": 0.50}
# A top bowler (better than 85 and better than the batter) dries up runs and takes more wickets.
# edge = bowl - max(85, bat), 0..20. 85 v 85 and a batter as good as the bowler are unchanged.
BOWL_EDGE_RUNS = 0.007   # runs x exp(-0.007*edge)
BOWL_EDGE_DOTS = 0.004   # dots x exp(+0.004*edge)
BOWL_EDGE_WKT  = 0.010   # wickets x exp(+0.010*edge)
OFF_TARGET_WKT = 0.55            # applied at the very end (after the wicket cap) so it always counts

# ── Rating scale (see calculate_outcome) ──────────────────────────────────────
# Each bat / bowl point above or below 85 changes the batter's / bowler's factor by about
# 2.5% / 3.1%. Dec 2026: raised from 1.3% / 1.7% so a better card is felt (85 -> 99 bat
# = ~+39 runs in 20 overs instead of ~+18; 90 v 85 team wins ~85%, was ~74%).
# 85 v 85 plays exactly as before. Ratings above RATING_CAP count as RATING_CAP.
BAT_SLOPE = 0.025
BOWL_SLOPE = 0.031
RATING_CAP = 130
RATING_ANCHOR_BAT = math.exp(15 * 0.025)     # the old factor at 85, so 85 v 85 is unchanged
RATING_ANCHOR_BOWL = math.exp(15 * 0.032)

# Longer matches: wickets per ball go down so a 20-over innings usually lasts 20 overs.
LENGTH_WKT_PER_OVER = 0.028      # -2.8% per over above 5
LENGTH_WKT_MIN = 0.58


def length_wicket_factor(total_overs) -> float:
    try:
        ov = int(total_overs or 20)
    except (TypeError, ValueError):
        ov = 20
    return max(LENGTH_WKT_MIN, min(1.0, 1.0 - LENGTH_WKT_PER_OVER * (ov - 5)))


# A "perfect" shot (listed in the shot guide for the ball): never worse than neutral, plus
PERFECT_MATCHUP_FLOOR = 1.00     # bat multiplier is at least this
PERFECT_WKT_CEIL      = 1.00     # wicket multiplier is at most this
PERFECT_BONUS = {"W": 0.70, "4": 1.30, "6": 1.25, "run": 1.12, "0": 0.90}

ATTR_EFFECTS = {
    # ── Batting ──────────────────────────────────────────────────────────────
    "Finisher":         {"death_bat_mult":  1.20},  # +20% scoring in death overs
    "Aggressive":       {"boundary_mult":   1.25,   # +25% 4s/6s overall
                         "dot_reduce":      0.90},  # -10% dot balls
    "Anchor":           {"wkt_reduce":      0.65},  # -35% wicket chance
    "Opener":           {"pp_bat_mult":     1.15},  # +15% scoring in powerplay
    "Power Hitter":     {"boundary_mult":   1.25,   # +25% 4s/6s
                         "six_mult":        1.25,   # extra six boost
                         "wkt_increase":    1.15},  # slightly higher risk
    "Clinical":         {"dot_reduce":      0.85,   # -15% dot balls
                         "single_mult":     1.20},  # +20% singles/rotation
    "Chase Master":     {"chase_bat_mult":  1.25},  # +25% scoring when chasing
    "Centurion":        {"fifty_bat_mult":  1.10},  # +10% after scoring 50+ runs
    # ── Bowling ──────────────────────────────────────────────────────────────
    "Death Bowler":     {"death_wkt_mult":  1.20,   # +20% wickets in death
                         "death_run_reduce":0.88},  # -12% runs in death
    "Powerplay Bowler": {"pp_wkt_mult":     1.15},  # +15% wickets in powerplay
    "Spin Wizard":      {"spin_wkt_mult":   1.40},  # +40% wickets with spin deliveries
    "Yorker King":      {"yorker_wkt_mult": 1.30},  # +30% wickets on yorker
    "Swing King":       {"swing_wkt_mult":  1.25},  # +25% wickets on swing (old Swing Master numbers)
    "Swing Master":     {"swing_wkt_mult":  1.15,   # +15% wickets on swing deliveries
                         "swing_six_mult":  0.60},  # sixes ~40% rarer against swing deliveries
    "Bouncer Specialist":{"bouncer_wkt_mult":1.25}, # +25% wickets on bouncer
    "Economical":       {"run_reduce":      0.85},  # -15% runs given per over
    # ── All-rounder / Legacy ─────────────────────────────────────────────────
    "Match Winner":     {"death_bat_mult":  1.10,   # +10% batting in last 5 overs
                         "death_wkt_mult":  1.10},  # +10% wickets in last 5 overs
    "Wicket Hunter":    {"wkt_mult":        1.35},  # +35% wickets all the time
    "Pinch Hitter":     {"boundary_mult":   1.25,
                         "wkt_increase":    1.25},
    "Clutch":           {"clutch_bat_mult": 1.30},
    "Chaser":           {"chase_bat_mult":  1.20},
    # ── Card narratives ──────────────────────────────────────────────────────
    # (Aggressive, Chase Master and Yorker King are defined above; "Swing King"
    #  is an alias of "Swing Master"; "Balanced" is intentionally neutral.)
    "Lethal Pace":      {"pace_wkt_mult":   1.25,   # +25% wickets off pace deliveries
                         "pace_run_reduce": 0.92,   # -8% 1s/2s/3s/4s off pace deliveries
                         "pace_six_mult":   1.15},  # +15% sixes conceded off pace deliveries
    "Cover Drive Specialist": {"drive_four_mult":   1.40,   # +40% fours when driving
                               "drive_run_mult":    1.10},  # +10% 1s/2s/3s when driving (no wicket-chance change)
    "Low Batting Quality":    {"four_mult":   0.20,   # fours ~80% rarer
                               "six_mult":    0.08,   # sixes ~92% rarer
                               "rotate_mult": 1.30},  # more 1s/2s/3s instead
    "Low Bowling Quality":    {"six_mult":     1.80,   # sixes far easier to hit
                               "four_mult":    1.40,
                               "wkt_reduce":   0.30,   # wickets very unlikely
                               "six_cap_mult": 2.6},   # lifts the six-weight cap (normally 2.0)
    # ── New playstyles ───────────────────────────────────────────────────────
    "Early Breaker":   {"early_wkt_mult":   1.30},  # +30% wickets in the first overs of the match
    "Googly Master":   {"googly_wkt_mult":  1.35},  # +35% wickets on Googly and Leg Break
    "Mr360":           {"four_mult":        1.25,   # +25% fours on 360-style shots
                        "six_mult":         1.15},  # +15% sixes on 360-style shots (no wicket-chance change)
    "Mystery":         {"wkt_mult":         1.30,   # +30% wickets on Mystery-button deliveries
                        "boundary_reduce":  0.92},  # -8% fours/sixes against them
    "Spell Finisher":  {"wkt_mult":         1.25,   # +25% wickets in the bowler's final over(s)
                        "run_reduce":       0.90},  # -10% runs in the bowler's final over(s)
    "Mind Games":      {"wkt_mult":         1.25},  # +25% wickets when the delivery type changes
    # ── Playstyles added Nov 2026 ────────────────────────────────────────────
    # Accumulator (bat): the longer he bats, the better. Grows from 0 to full at 30 balls faced.
    "Accumulator":     {"acc_run_mult":     1.15,   # up to +15% 1s/2s/3s/4s/6s
                        "acc_wkt_reduce":   0.85},  # up to -15% wicket chance
    # Blitz (bat): fast start, a big strike rate in the powerplay only.
    "Blitz":           {"pp_boundary_mult": 1.25,   # +25% fours/sixes in the powerplay
                        "pp_dot_reduce":    0.85},  # -15% dot balls in the powerplay
    # Disruptor (bowl): partnership breaker.
    "Disruptor":       {"partner_wkt_mult": 1.20},  # +20% wickets when the partnership is 30+ runs
    # Maestro (all-rounder): a little better at both, all match long.
    "Maestro":         {"allround_bat_mult": 1.08,  # batting: +8% 1s/2s/3s/4s/6s
                        "allround_wkt_mult": 1.08}, # bowling: +8% wickets
    # Elite Spell: only the bowlers of the hardest ranked BOTS get this (ranked.py). Never shown to users.
    "Elite Spell":     {"run_reduce":       0.84,   # -16% 1s/2s/3s/4s
                        "six_reduce":       0.65,   # sixes 35% rarer
                        "wkt_mult":         1.20,   # +20% wickets
                        "wkt_cap_add":      0.045}, # and the wicket limit is a little higher against them
    # CheatCode (bat). Silver / Gold: a strong hitter. Golden Pink (L3, 1.5x) switches on the
    # cheat mode (cheatcode_plan): 0-3 sixes and 1-2 fours an over at random, ~95% not out.
    "CheatCode":       {"boundary_mult":    1.50,   # +50% fours / sixes
                        "six_mult":         1.40,   # extra sixes
                        "wkt_reduce":       0.60,   # -40% wicket chance
                        "dot_reduce":       0.80},  # -20% dot balls
    # Overdrive (bat): only together with CheatCode. These numbers are for CheatCode at Silver / Gold;
    # the Golden Pink cheat mode uses the OVERDRIVE plans instead.
    "Overdrive":       {"boundary_mult":    1.15,   # +15% fours / sixes
                        "wkt_reduce":       0.85},  # -15% wicket chance
    # Genius (bowl). The over plan (2 wickets + 2 dots, 85% of overs) runs in views.py;
    # these numbers are the everyday edge on the other balls.
    "Genius":          {"wkt_mult":         1.20,   # +20% wickets
                        "run_reduce":       0.90},  # -10% runs
    # Breakthrough (Maxwell / Russell / Pollard type game changer). Never shown to users.
    "Breakthrough":    {"chase_six_mult":   1.30,   # +30% sixes while chasing (2nd innings)
                        "chase_death_mult": 1.30,   # +30% 1s/2s/3s/4s in the last overs of a chase (match winner)
                        "wkt_increase":     1.05},  # +5% wicket chance (high risk, high reward)
}

# Names a card can carry that the engine knows under another name.
_ATTR_ALIASES: dict[str, str] = {}   # (Swing King used to alias Swing Master; they are separate now)

# ── Playstyle levels ─────────────────────────────────────────────────────────
# The numbers in ATTR_EFFECTS are the GOLD level (L2). Silver (L1) gets half of the
# benefit, Golden Pink (L3) 1.5x. Only the GOOD side of a playstyle scales; its
# drawback (e.g. Lethal Pace's extra sixes, Power Hitter's extra risk) stays the same.
PLAYSTYLE_LEVEL_POWER = {1: 0.5, 2: 1.0, 3: 1.5}
_NO_LEVELS = {"Low Batting Quality", "Low Bowling Quality", "Balanced"}   # negative / neutral: never scaled


def _beneficial(key: str, value: float, side: str) -> bool:
    """Is this multiplier GOOD for the player who owns the playstyle?
    Batter: fewer wickets / dots, more runs.  Bowler: more wickets, fewer runs."""
    if side == "bat":
        lower_is_good = ("wkt" in key) or ("dot" in key)
    else:
        lower_is_good = "wkt" not in key
    return value < 1 if lower_is_good else value > 1


def _scaled_effects(levels: dict | None, side: str) -> dict:
    """ATTR_EFFECTS with every levelled playstyle's benefit scaled by its level."""
    if not levels:
        return ATTR_EFFECTS
    out = dict(ATTR_EFFECTS)
    for name, lvl in levels.items():
        name = _ATTR_ALIASES.get(name, name)
        factor = PLAYSTYLE_LEVEL_POWER.get(lvl, 1.0)
        if factor == 1.0 or name in _NO_LEVELS or name not in ATTR_EFFECTS:
            continue
        out[name] = {k: (1 + (v - 1) * factor if _beneficial(k, v, side) else v)
                     for k, v in ATTR_EFFECTS[name].items()}
    return out


def player_attr_levels(player) -> dict:
    """{playstyle: level} from the player's card (empty = everything at Gold)."""
    name = player.get("name") if isinstance(player, dict) else None
    if not name:
        return {}
    try:
        from card_db import get_player_playstyle_levels
        return get_player_playstyle_levels(name)
    except Exception:
        return {}

# Delivery types classified as spin
_SPIN_DELIVERIES = {
    "Off Break", "Doosra", "Carrom Ball", "Arm Ball", "Top Spin",
    "Drift Ball", "Leg Break", "Googly", "Flipper", "Top Spinner", "Slider",
}
_SWING_DELIVERIES  = {"Swing", "In Swinger", "Out Swinger", "Reverse Swing"}
_YORKER_DELIVERIES = {"Yorker", "Yorker Full Toss"}
_PACE_DELIVERIES   = {"Swing", "Good Length", "Fast", "Bouncer", "Full", "Yorker"}
_BOUNCER_DELIVERIES = {"Bouncer", "Short Ball"}
_SEAM_DELIVERIES   = {"Swing", "In Swinger", "Out Swinger", "Good Length", "Full"}
_GOOGLY_DELIVERIES = {"Googly", "Leg Break"}
_SHOTS_360         = {"Sweep", "Reverse-Sweep", "Flick", "Lofted"}

# ── Phase modifiers ──────────────────────────────────────────────────────────
# Each phase tweaks boundary/wicket/six weights independently.
PHASE_MODIFIERS = {
    "powerplay": {
        "4":  1.30,   # more fours — field restrictions
        "6":  1.15,   # slightly more sixes
        "W":  0.85,   # fewer wickets — batsmen on top
        "0":  0.90,
    },
    "middle": {
        # baseline — no change
    },
    "death": {
        "6":  1.45,   # big hits attempted
        "4":  1.15,
        "W":  1.25,   # more wickets — pressure shots
        "0":  1.10,   # more dot balls too (yorkers/bouncers)
        "1":  0.85,
        "2":  0.80,   # twos rare in death — batsmen swing for boundaries
    },
}


# CheatCode L3 (Golden Pink). Each over he faces gets a random plan:
#   sixes: 1st 80%, then a 2nd 60%, then a 3rd 30%     (0-3 a over, usually 1-2)
#   fours: 1st 90%, then a 2nd 50%                       (usually 1-2)
#   the other balls: dot / single / two (no forced single on the last ball, so he can lose the strike)
# Wicket chance is tiny: about 95% not out over a 5-over innings.
CHEAT_SIX_CHAIN = (0.80, 0.60, 0.30)
CHEAT_FOUR_CHAIN = (0.90, 0.50)
CHEAT_OTHER = (("0", 35), ("1", 45), ("2", 20))
# Overdrive (second slot, works only together with CheatCode): bigger over plans by its level (Silver / Gold /
# Golden Pink), about 18 / 20 / 22 runs an over instead of 17, and the Genius plan beats him less often.
OVERDRIVE = {1: ((0.90, 0.68, 0.38), (0.90, 0.55), (("0", 30), ("1", 47), ("2", 23))),
             2: ((0.96, 0.74, 0.44), (0.93, 0.58), (("0", 25), ("1", 49), ("2", 26))),
             3: ((1.00, 0.80, 0.50), (0.95, 0.60), (("0", 20), ("1", 50), ("2", 30)))}
OVERDRIVE_GENIUS = {1: 0.43, 2: 0.37, 3: 0.30}     # chance that a planned Genius wicket still gets him (0.5 without it)
CHEAT_WICKET = 0.0017       # per ball (~95% not out over 30 balls)


def _chain(probs) -> int:
    n = 0
    for p in probs:
        if random.random() < p:
            n += 1
        else:
            break
    return n


def cheatcode_plan(first_ball: int, overdrive: int = 0) -> dict:
    """Plan for the rest of this over, from the first ball he faces in it (0-5)."""
    balls = list(range(first_ball, 6))
    random.shuffle(balls)
    six, four, other = OVERDRIVE.get(overdrive, (CHEAT_SIX_CHAIN, CHEAT_FOUR_CHAIN, CHEAT_OTHER))
    sixes, fours = _chain(six), _chain(four)
    plan = {}
    for b in balls[:sixes]:
        plan[b] = "6"
    for b in balls[sixes:sixes + fours]:
        plan[b] = "4"
    vals, wts = zip(*other)
    for b in balls[sixes + fours:]:
        plan[b] = random.choices(vals, weights=wts, k=1)[0]
    return plan


def cheatcode_ball(ball_in_over: int = 0, batter_runs: int = 0, plan: dict | None = None) -> str:
    if random.random() < CHEAT_WICKET:
        return "W"
    plan = plan if plan is not None else cheatcode_plan(ball_in_over)
    return plan.get(ball_in_over, "1")


# ── Realistic shot table (Direction + Shot buttons) ─────────────────────────────
# real_shots.py gives, for this ball and this shot, the wicket % and the run pattern at 85 v 85.
# Everything else the engine already did (ratings, phase, new batter, chase, playstyles ...)
# is kept: it is measured against a plain 85 v 85 ball and applied on top.
_REAL_RUNS = ("0", "1", "2", "3", "4", "6")
REAL_SCALE_W = 1.5       # global tuning knobs (1.0 = the table as written). Dec 2026: 1.5 -> ~6 wickets in 20 overs (was ~4), same for every skill / OVR
REAL_SCALE_RUNS = 1.0
_REAL_BASE: dict | None = None


def _real_baseline() -> dict:
    global _REAL_BASE
    if _REAL_BASE is None:
        _REAL_BASE, _ = calculate_outcome("Good Length", "Drive", 85, 85, total_overs=5, current_over=2,
                                          intent="Hit", real_ball={"base": True}, _weights_only=True)
    return _REAL_BASE


def _apply_real_shot(w: dict, ball: dict, direction: str | None, intent: str | None) -> None:
    import real_shots as RS
    if not ball or "base" in ball or not intent:
        return
    B = _real_baseline()
    bs = sum(B[k] for k in _REAL_RUNS)
    s = sum(w[k] for k in _REAL_RUNS)
    if s <= 0 or bs <= 0:
        return
    d = direction or RS.STRAIGHT
    prof = RS.run_profile(ball, d, intent)
    # context: how this ball's situation differs from a plain 85 v 85 ball (per outcome)
    shape = {k: prof.get(k, 0) * ((w[k] / s) / (B[k] / bs) if B[k] > 0 else 1.0) for k in _REAL_RUNS}
    for k in ("1", "2", "3", "4", "6"):
        shape[k] *= REAL_SCALE_RUNS
    tot = sum(shape.values())
    if tot > 0:
        for k in _REAL_RUNS:
            w[k] = s * shape[k] / tot
    ctx = (w["W"] / s) / (B["W"] / bs) if B["W"] > 0 else 1.0
    p = min(0.5, RS.wicket_pct(ball, d, intent) / 100.0 * REAL_SCALE_W)
    w["W"] = (p / (1 - p)) * ctx * s


# ── No long streaks ──────────────────────────────────────────────────────────────
# Every ball used to be rolled on its own, so 4-5 wickets in a row were possible. Now the wicket chance
# drops right after a wicket, a fourth wicket in an over is impossible, and a weak batter (tailender)
# looks for singles and twos instead of only missing or getting out.
STREAK_WKT = {0: 1.0, 1: 0.55, 2: 0.20}      # wickets on the balls just before -> wicket chance x this (3+ = 0)
OVER_WKT_MAX = 3
STREAK_DOT = {2: 0.80, 3: 0.55, 4: 0.40, 5: 0.35}     # balls without a run just before -> dot chance x this (6+ = 0.10)
STREAK_HIT = {3: 0.70, 4: 0.50}              # fours / sixes in a row -> four and six chance x this (5+ = 0.35)
EXTRA_AGAIN = 0.20                           # wide / no ball right after one -> chance x this
OVER_EXTRA_MAX = 2                           # no third wide / no ball in an over
TAIL_BAT, TAIL_FULL = 75, 40                 # the tail rule starts below 75 bat, full effect at 40
TAIL_ROTATE = 0.35                           # share of a tailender's dots that become a single / a two
TAIL_WKT = 0.85


def _steady(w: dict, bat: int, wkt_row: int, over_wkts: int, defend: bool, dot_row: int = 0, hit_row: int = 0) -> None:
    """Change the weights for the rules above. What a wicket, dot or boundary loses goes to singles and twos."""
    tail = max(0.0, min(1.0, (TAIL_BAT - bat) / (TAIL_BAT - TAIL_FULL)))
    keep = STREAK_WKT.get(max(0, wkt_row), 0.0) * (1 - (1 - TAIL_WKT) * tail)
    if over_wkts >= OVER_WKT_MAX:
        keep = 0.0
    lost = w["W"] * (1 - keep)
    w["W"] -= lost
    if not defend and tail > 0:
        move = w["0"] * TAIL_ROTATE * tail
        w["0"] -= move
        lost += move
    if not defend and dot_row >= 2:                      # a batter who blocks on purpose may play a maiden
        move = w["0"] * (1 - STREAK_DOT.get(dot_row, 0.10))
        w["0"] -= move
        lost += move
    if hit_row >= 3:
        for k in ("4", "6"):
            move = w[k] * (1 - STREAK_HIT.get(hit_row, 0.35))
            w[k] -= move
            lost += move
    w["1"] += lost * 0.75
    w["2"] += lost * 0.25


def calculate_outcome(
    delivery_internal: str,
    shot_internal: str,
    bowler_bowl: int,
    batsman_bat: int,
    bowler_attrs: list | None = None,
    batsman_attrs: list | None = None,
    innings: int = 1,
    current_over: int = 0,
    rrr: float = 0.0,
    balls_since_wicket: int = 999,
    partnership_runs: int = 0,
    is_recommended_shot: bool = False,
    guide_entry_exists: bool = False,
    total_overs: int = 20,
    ground_type: str | None = None,
    delivery_button: str | None = None,
    prev_delivery: str | None = None,
    bowler_balls_done: int = 0,
    bowler_max_balls: int = 0,
    bowler_levels: dict | None = None,
    batsman_levels: dict | None = None,
    intent: str | None = None,
    off_target: bool = False,
    ball_in_over: int = 0,
    batter_runs: int = 0,
    cheat_plan: dict | None = None,
    direction: str | None = None,
    real_ball: dict | None = None,
    batter: dict | None = None,
    bowler: dict | None = None,
    wkt_row: int = 0,
    over_wkts: int = 0,
    dot_row: int = 0,
    hit_row: int = 0,
    extra_row: int = 0,
    over_extras: int = 0,
    _weights_only: bool = False,
) -> tuple[str, bool]:
    """
    Simulate a single ball outcome.

    Extra parameters vs original:
      rrr               – required run rate (innings 2 only); drives chase pressure
      balls_since_wicket– balls the batter on strike has faced this innings; <8 = new bat vulnerability
      partnership_runs  – runs in current partnership; ≥30 = momentum boost
      total_overs       – match length; used to scale phase boundaries so that
                          short matches (e.g. 5-over) still have a death phase.
      delivery_button   – button the bowler pressed (e.g. "Mystery")
      prev_delivery     – internal delivery type of the previous ball (None at start)
      bowler_balls_done – legal balls this bowler has already bowled
      bowler_max_balls  – this bowler's max balls in the match (overs/5 rule)
      wkt_row, over_wkts– wickets on the balls just before / already in this over (_steady)
      dot_row, hit_row  – balls without a run / fours and sixes just before this ball
      extra_row, over_extras – wides and no balls just before / already in this over
    """
    bowler_attrs  = [_ATTR_ALIASES.get(a, a) for a in (bowler_attrs  or [])]
    batsman_attrs = [_ATTR_ALIASES.get(a, a) for a in (batsman_attrs or [])]

    # ── CHEATCODE at Golden Pink (L3): cheat mode, nothing else matters ──────
    if "CheatCode" in batsman_attrs and (batsman_levels or {}).get("CheatCode", 2) >= 3:
        return cheatcode_ball(ball_in_over, batter_runs, cheat_plan), False
    # playstyle levels (Silver / Gold / Golden Pink): batter and bowler each get their own numbers
    AE_BAT  = _scaled_effects(batsman_levels, "bat")
    AE_BOWL = _scaled_effects(bowler_levels, "bowl")

    m = MATCHUP_MATRIX.get((delivery_internal, shot_internal), {"bat": 1.0, "wkt": 1.0})
    # A PERFECT shot (one of the 2-3 the shot guide lists for this delivery) is never worse than
    # neutral: a bad matchup number can no longer make the recommended shot a bad choice.
    if is_recommended_shot and shot_internal != "Defend":
        m = {"bat": max(m["bat"], PERFECT_MATCHUP_FLOOR), "wkt": min(m["wkt"], PERFECT_WKT_CEIL)}
    if real_ball is not None:   # realistic shot table decides the shot itself (real_shots.py)
        m = {"bat": 1.0, "wkt": 1.0}

    # ── Bat / Bowl rating scaling ─────────────────────────────────────────────
    # Ratings DIRECTLY drive the result and every single point counts
    # (OVR is intentionally NOT used here). The factors are exponential, so
    # each extra bat/bowl point is worth roughly +2.5-3% on top of the last one:
    #   bat 70 -> 1.00 | 85 -> ~1.45 | 86 -> ~1.49 | 95 -> ~1.9 | 50 -> ~0.6 | 30 -> ~0.37
    # A weak batter scores slowly and gets many dots, a weak bowler almost never
    # takes a wicket, a strong bowler squeezes runs, a strong batter survives longer.
    # Re-anchored at 85 (a typical card) with gentler slopes: an 85 v 85 match plays exactly as
    # before, but a rating gap counts less, so a 5-10 OVR weaker team can still win with good shots.
    batsman_bat = min(batsman_bat, RATING_CAP)
    bowler_bowl = min(bowler_bowl, RATING_CAP)
    _bowl_rating = bowler_bowl                    # the real rating (wides use it)
    _perfect_edge = False
    # PERFECT shot v a much stronger bowler: the right shot takes away part of his edge
    # (99 bowl v 80 bat, perfect cover drive: ~33% dots, ~4.5% out instead of ~43% / ~6%).
    if (real_ball is not None and "base" not in real_ball and intent and intent != "Block"
            and bowler_bowl > max(85, batsman_bat)):
        import real_shots as _RS
        if _RS.is_ideal(real_ball, direction or _RS.STRAIGHT, intent):
            bowler_bowl = bowler_bowl - PERFECT_BOWL_DAMP * (bowler_bowl - max(85, batsman_bat))
            _perfect_edge = True
    bat_factor  = min(3.0,  max(0.08, RATING_ANCHOR_BAT * math.exp((batsman_bat - 85) * BAT_SLOPE)))
    wkt_factor  = min(3.0,  max(0.08, RATING_ANCHOR_BOWL * math.exp((bowler_bowl - 85) * BOWL_SLOPE)))
    # a good bowler also dries up the scoring, a poor one gets hit more
    run_squeeze = min(1.40, max(0.55, wkt_factor ** -0.45))
    # sixes need a bad ball: a top bowler gives away far fewer of them, a weak one more
    six_squeeze = min(1.25, max(0.55, wkt_factor ** -0.30))
    # batting skill makes it harder to get out
    bat_safety  = min(1.6,  max(0.65, bat_factor ** -0.40))

    w = dict(BASE_WEIGHTS)

    # Runs: all scoring chances scale with bat ability (and shrink vs a good bowler).
    # Boundaries react a bit more strongly to bat ability than singles/twos.
    for k in ("1", "2", "3"):
        w[k] = max(0.05, w[k] * m["bat"] * bat_factor * run_squeeze)
    for k in ("4", "6"):
        w[k] = max(0.02, w[k] * m["bat"] * (bat_factor ** 1.25) * run_squeeze)
    w["6"] = max(0.02, w["6"] * six_squeeze)

    # Dot balls: inverse of bat — weak batters face far more dots
    w["0"] = max(1.0, w["0"] / bat_factor / run_squeeze)

    # Wickets: scale with bowl ability (and fall for better batters)
    w["W"] = max(0.03, w["W"] * m["wkt"] * wkt_factor * bat_safety)

    # ── Phase modifiers ──────────────────────────────────────────────────────
    # BUG FIX #2: thresholds were hardcoded for 20-over matches (powerplay <6,
    # death >=15), so in a 5-over match the death phase never triggered and
    # Finisher/Clutch attributes were permanently dead.
    # Now thresholds scale proportionally with total_overs so every match
    # length has a meaningful powerplay (~30%), middle, and death (~25%) phase.
    _pp_end    = max(1, round(total_overs * 0.30))   # e.g. 20ov→6, 10ov→3, 5ov→2
    _death_start = max(_pp_end + 1, round(total_overs * 0.75))  # e.g. 20ov→15, 10ov→8, 5ov→4
    if current_over < _pp_end:
        phase = "powerplay"
    elif current_over < _death_start:
        phase = "middle"
    else:
        phase = "death"

    for key, mult in PHASE_MODIFIERS.get(phase, {}).items():
        if key in w:
            w[key] = max(0.03, w[key] * mult)

    # ── New-batsman vulnerability (first 8 balls) ────────────────────────────
    if balls_since_wicket < 8:
        # Scale: ball 0 = +40% wicket, ball 7 = +5%, linear decay
        vuln = 1.40 - (balls_since_wicket * 0.05)
        w["W"] = w["W"] * vuln

    # ── Partnership momentum (30+ run stand) ────────────────────────────────
    if partnership_runs >= 30:
        momentum = min(1.20, 1.05 + (partnership_runs - 30) * 0.002)  # caps at +20%
        for k in ("1", "2", "3", "4", "6"):
            w[k] = w[k] * momentum

    # ── Chase pressure (innings 2 only) ─────────────────────────────────────
    if innings == 2 and rrr > 0:
        if rrr > 12:
            # Panic mode: the batter swings more, but it costs far more wickets. The six bonus is small
            # on purpose: in short matches the RRR is nearly always above 12, and a big bonus made
            # chasing easier than batting first.
            w["6"]  = w["6"]  * 1.10
            w["4"]  = w["4"]  * 1.05
            w["W"]  = w["W"]  * 1.40
            w["0"]  = w["0"]  * 1.15
        elif rrr < 6:
            # Coasting: more singles/twos, fewer wickets, fewer boundaries
            w["1"]  = w["1"]  * 1.25
            w["2"]  = w["2"]  * 1.15
            w["W"]  = w["W"]  * 0.75
            w["6"]  = w["6"]  * 0.80

    # ── Batsman attribute effects ────────────────────────────────────────────

    # FINISHER: +scoring in death overs
    if "Finisher" in batsman_attrs and current_over >= _death_start:
        mult = AE_BAT["Finisher"]["death_bat_mult"]
        for k in ("1","2","3","4","6"): w[k] = w[k] * mult

    # AGGRESSIVE: +boundaries, -dots
    if "Aggressive" in batsman_attrs:
        bm = AE_BAT["Aggressive"]["boundary_mult"]
        w["4"] = w["4"] * bm; w["6"] = w["6"] * bm
        w["0"] = w["0"] * AE_BAT["Aggressive"]["dot_reduce"]

    # ANCHOR: -wicket chance
    if "Anchor" in batsman_attrs:
        w["W"] = w["W"] * AE_BAT["Anchor"]["wkt_reduce"]

    # OPENER: +scoring in powerplay
    if "Opener" in batsman_attrs and phase == "powerplay":
        mult = AE_BAT["Opener"]["pp_bat_mult"]
        for k in ("1","2","3","4","6"): w[k] = w[k] * mult

    # POWER HITTER: +boundaries, +sixes, slightly higher risk
    if "Power Hitter" in batsman_attrs:
        bm = AE_BAT["Power Hitter"]["boundary_mult"]
        w["4"] = w["4"] * bm
        w["6"] = w["6"] * bm * AE_BAT["Power Hitter"]["six_mult"]
        w["W"] = w["W"] * AE_BAT["Power Hitter"]["wkt_increase"]

    # CLINICAL: -dots, +singles/rotation
    if "Clinical" in batsman_attrs:
        w["0"] = w["0"] * AE_BAT["Clinical"]["dot_reduce"]
        sm = AE_BAT["Clinical"]["single_mult"]
        w["1"] = w["1"] * sm; w["2"] = w["2"] * sm

    # ACCUMULATOR: grows with the balls he has faced (full effect at 30 balls)
    if "Accumulator" in batsman_attrs:
        acc = AE_BAT["Accumulator"]
        ramp = min(1.0, max(0, balls_since_wicket) / 30) if balls_since_wicket < 999 else 0.0
        rm = 1 + (acc["acc_run_mult"] - 1) * ramp
        for k in ("1", "2", "3", "4", "6"): w[k] = w[k] * rm
        w["W"] = w["W"] * (1 + (acc["acc_wkt_reduce"] - 1) * ramp)

    # BLITZ: more boundaries, fewer dots, powerplay only
    if "Blitz" in batsman_attrs and phase == "powerplay":
        bz = AE_BAT["Blitz"]
        w["4"] = w["4"] * bz["pp_boundary_mult"]; w["6"] = w["6"] * bz["pp_boundary_mult"]
        w["0"] = w["0"] * bz["pp_dot_reduce"]

    # MAESTRO (batting side)
    if "Maestro" in batsman_attrs:
        mm = AE_BAT["Maestro"]["allround_bat_mult"]
        for k in ("1", "2", "3", "4", "6"): w[k] = w[k] * mm

    # CHASE MASTER / CHASER: +scoring when chasing (innings 2).
    # "Chaser" is the legacy name for "Chase Master" — they are mutually
    # exclusive. If a player somehow has both (old data), only the stronger
    # "Chase Master" multiplier is applied so they never stack (x1.38).
    if innings == 2:
        if "Chase Master" in batsman_attrs:
            mult = AE_BAT["Chase Master"]["chase_bat_mult"]
            for k in ("1","2","3","4","6"): w[k] = w[k] * mult
        elif (
            "Chaser" in batsman_attrs
            and (rrr > 7 or current_over >= max(1, round(total_overs * 0.50)))
        ):
            # Legacy attribute — only fires when "Chase Master" is absent.
            mult = AE_BAT["Chaser"]["chase_bat_mult"]
            for k in ("1","2","3","4","6"): w[k] = w[k] * mult

    # CENTURION: +scoring after 50 runs (track via balls_since_wicket as proxy for set batsman)
    if "Centurion" in batsman_attrs and balls_since_wicket >= 30:
        mult = AE_BAT["Centurion"]["fifty_bat_mult"]
        for k in ("1","2","3","4","6"): w[k] = w[k] * mult

    # PINCH HITTER: +boundaries, higher risk
    if "Pinch Hitter" in batsman_attrs:
        bm = AE_BAT["Pinch Hitter"]["boundary_mult"]
        w["4"] = w["4"] * bm; w["6"] = w["6"] * bm
        w["W"] = w["W"] * AE_BAT["Pinch Hitter"]["wkt_increase"]

    # CLUTCH: big boost in final overs of a chase
    _clutch_over = max(_death_start, round(total_overs * 0.85))
    if "Clutch" in batsman_attrs and innings == 2 and current_over >= _clutch_over:
        mult = AE_BAT["Clutch"]["clutch_bat_mult"]
        for k in ("1","2","3","4","6"): w[k] = w[k] * mult

    # MATCH WINNER: +batting in last 5 overs
    if "Match Winner" in batsman_attrs and current_over >= _death_start:
        mult = AE_BAT["Match Winner"]["death_bat_mult"]
        for k in ("1","2","3","4","6"): w[k] = w[k] * mult

    # COVER DRIVE SPECIALIST: better outcomes whenever the drive is played
    if "Cover Drive Specialist" in batsman_attrs and shot_internal == "Drive":
        cd = AE_BAT["Cover Drive Specialist"]
        w["4"] = w["4"] * cd["drive_four_mult"]
        for k in ("1", "2", "3"): w[k] = w[k] * cd["drive_run_mult"]

    # LOW BATTING QUALITY: almost no fours/sixes, mostly 1-2-3 runs
    if "Low Batting Quality" in batsman_attrs:
        lb = AE_BAT["Low Batting Quality"]
        w["4"] = w["4"] * lb["four_mult"]
        w["6"] = w["6"] * lb["six_mult"]
        for k in ("1", "2", "3"): w[k] = w[k] * lb["rotate_mult"]

    # BREAKTHROUGH: game changer. More sixes + a finishing push in a chase, but a bit riskier.
    if "Breakthrough" in batsman_attrs:
        bt = AE_BAT["Breakthrough"]
        w["W"] = w["W"] * bt["wkt_increase"]
        if innings == 2:
            w["6"] = w["6"] * bt["chase_six_mult"]
            if current_over >= _death_start:
                for k in ("1", "2", "3", "4"): w[k] = w[k] * bt["chase_death_mult"]

    # MR360: better outcomes on Sweep / Reverse-Sweep / Flick / Lofted shots
    if "Mr360" in batsman_attrs and shot_internal in _SHOTS_360:
        m360 = AE_BAT["Mr360"]
        w["4"] = w["4"] * m360["four_mult"]
        w["6"] = w["6"] * m360["six_mult"]

    # CHEATCODE (Silver / Gold): a strong hitter, much harder to get out
    if "CheatCode" in batsman_attrs:
        cc = AE_BAT["CheatCode"]
        w["4"] = w["4"] * cc["boundary_mult"]
        w["6"] = w["6"] * cc["boundary_mult"] * cc["six_mult"]
        w["W"] = w["W"] * cc["wkt_reduce"]
        w["0"] = w["0"] * cc["dot_reduce"]
        if "Overdrive" in batsman_attrs:
            od = AE_BAT["Overdrive"]
            w["4"] = w["4"] * od["boundary_mult"]
            w["6"] = w["6"] * od["boundary_mult"]
            w["W"] = w["W"] * od["wkt_reduce"]

    # ── Bowler attribute effects ─────────────────────────────────────────────

    # GENIUS: everyday edge (the 2-wickets-2-dots over plan is in views.py)
    if "Genius" in bowler_attrs:
        w["W"] = w["W"] * AE_BOWL["Genius"]["wkt_mult"]
        for k in ("1", "2", "3", "4", "6"): w[k] = w[k] * AE_BOWL["Genius"]["run_reduce"]

    # WICKET HUNTER: +wickets always
    if "Wicket Hunter" in bowler_attrs:
        w["W"] = w["W"] * AE_BOWL["Wicket Hunter"]["wkt_mult"]

    # SPIN WIZARD: +wickets on spin deliveries
    if "Spin Wizard" in bowler_attrs and delivery_internal in _SPIN_DELIVERIES:
        w["W"] = w["W"] * AE_BOWL["Spin Wizard"]["spin_wkt_mult"]

    # DEATH BOWLER: +wickets and -runs in death overs
    if "Death Bowler" in bowler_attrs and current_over >= _death_start:
        w["W"] = w["W"] * AE_BOWL["Death Bowler"]["death_wkt_mult"]
        rr = AE_BOWL["Death Bowler"]["death_run_reduce"]
        for k in ("1","2","3","4","6"): w[k] = w[k] * rr

    # POWERPLAY BOWLER: +wickets in powerplay
    if "Powerplay Bowler" in bowler_attrs and phase == "powerplay":
        w["W"] = w["W"] * AE_BOWL["Powerplay Bowler"]["pp_wkt_mult"]

    # YORKER KING: +wickets on yorker deliveries
    if "Yorker King" in bowler_attrs and delivery_internal in _YORKER_DELIVERIES:
        w["W"] = w["W"] * AE_BOWL["Yorker King"]["yorker_wkt_mult"]

    # SWING MASTER: +wickets on swing deliveries
    if "Swing Master" in bowler_attrs and delivery_internal in _SWING_DELIVERIES:
        w["W"] = w["W"] * AE_BOWL["Swing Master"]["swing_wkt_mult"]
        w["6"] = max(0.02, w["6"] * AE_BOWL["Swing Master"]["swing_six_mult"])

    # SWING KING: +wickets on swing deliveries
    if "Swing King" in bowler_attrs and delivery_internal in _SWING_DELIVERIES:
        w["W"] = w["W"] * AE_BOWL["Swing King"]["swing_wkt_mult"]

    # BOUNCER SPECIALIST: +wickets on bouncers
    if "Bouncer Specialist" in bowler_attrs and delivery_internal in _BOUNCER_DELIVERIES:
        w["W"] = w["W"] * AE_BOWL["Bouncer Specialist"]["bouncer_wkt_mult"]

    # ECONOMICAL: -runs given per over
    if "Economical" in bowler_attrs:
        rr = AE_BOWL["Economical"]["run_reduce"]
        for k in ("1","2","3","4","6"): w[k] = w[k] * rr

    # MATCH WINNER: +wickets in death overs
    if "Match Winner" in bowler_attrs and current_over >= _death_start:
        w["W"] = w["W"] * AE_BOWL["Match Winner"]["death_wkt_mult"]

    # LETHAL PACE: more wickets and fewer runs off pace deliveries
    if "Lethal Pace" in bowler_attrs and delivery_internal in _PACE_DELIVERIES:
        lp = AE_BOWL["Lethal Pace"]
        w["W"] = w["W"] * lp["pace_wkt_mult"]
        for k in ("1", "2", "3", "4"): w[k] = w[k] * lp["pace_run_reduce"]
        w["6"] = w["6"] * lp["pace_six_mult"]

    # EARLY BREAKER: +wickets in the first overs of the match
    # (first 3 overs of a 20-over game; scaled down for shorter matches)
    _early_end = max(1, min(3, round(total_overs * 0.15)))
    if "Early Breaker" in bowler_attrs and current_over < _early_end:
        w["W"] = w["W"] * AE_BOWL["Early Breaker"]["early_wkt_mult"]

    # GOOGLY MASTER: +wickets on Googly and Leg Break
    if "Googly Master" in bowler_attrs and delivery_internal in _GOOGLY_DELIVERIES:
        w["W"] = w["W"] * AE_BOWL["Googly Master"]["googly_wkt_mult"]

    # MYSTERY: +wickets (and slightly fewer boundaries) when the Mystery button is used
    if "Mystery" in bowler_attrs and delivery_button == "Mystery":
        my = AE_BOWL["Mystery"]
        w["W"] = w["W"] * my["wkt_mult"]
        w["4"] = w["4"] * my["boundary_reduce"]
        w["6"] = w["6"] * my["boundary_reduce"]

    # MIND GAMES: +wickets when this delivery type differs from the previous ball
    if (
        "Mind Games" in bowler_attrs
        and prev_delivery
        and delivery_internal != prev_delivery
    ):
        w["W"] = w["W"] * AE_BOWL["Mind Games"]["wkt_mult"]

    # DISRUPTOR: partnership breaker (30+ run stand)
    if "Disruptor" in bowler_attrs and partnership_runs >= 30:
        w["W"] = w["W"] * AE_BOWL["Disruptor"]["partner_wkt_mult"]

    # MAESTRO (bowling side)
    if "Maestro" in bowler_attrs:
        w["W"] = w["W"] * AE_BOWL["Maestro"]["allround_wkt_mult"]

    # SPELL FINISHER: better bowling in the bowler's own last over(s).
    #   max 1 over  -> that over | max 2 overs -> last 1 | max 3 overs -> last 1
    #   max 4 overs -> last 2    (first overs of the spell stay normal)
    if "Spell Finisher" in bowler_attrs and bowler_max_balls > 0:
        _quota_overs = max(1, bowler_max_balls // 6)
        _final_overs = 2 if _quota_overs >= 4 else 1
        _bowler_over = bowler_balls_done // 6          # 0-based over of this spell
        if _bowler_over >= _quota_overs - _final_overs:
            sf = AE_BOWL["Spell Finisher"]
            w["W"] = w["W"] * sf["wkt_mult"]
            for k in ("1", "2", "3", "4", "6"): w[k] = w[k] * sf["run_reduce"]

    # ELITE SPELL (hard ranked bots only): tighter, fewer sixes, more wickets
    _wkt_cap_add = 0.0
    if "Elite Spell" in bowler_attrs:
        es = AE_BOWL["Elite Spell"]
        for k in ("1", "2", "3", "4"): w[k] = w[k] * es["run_reduce"]
        w["6"] = w["6"] * es["six_reduce"]
        w["W"] = w["W"] * es["wkt_mult"]
        _wkt_cap_add = es["wkt_cap_add"]

    # LOW BOWLING QUALITY: sixes/fours are easy, wickets very unlikely
    _six_cap_mult = 2.0
    if "Low Bowling Quality" in bowler_attrs:
        lq = AE_BOWL["Low Bowling Quality"]
        w["6"] = w["6"] * lq["six_mult"]
        w["4"] = w["4"] * lq["four_mult"]
        w["W"] = max(0.15, w["W"] * lq["wkt_reduce"])
        _six_cap_mult = lq["six_cap_mult"]

    # Breakthrough in a chase: lift the six cap by the same 30% so the bonus isn't swallowed
    # when the death-over / chase-pressure multipliers are already stacked.
    if "Breakthrough" in batsman_attrs and innings == 2:
        _six_cap_mult = _six_cap_mult * AE_BAT["Breakthrough"]["chase_six_mult"]

    # ── Hard cap on stacked six weight ───────────────────────────────────────
    # Even with every multiplier firing, six weight can't exceed 2× its
    # post-bat_factor baseline. Prevents pathological stacking when an
    # elite batter with Power Hitter + Pinch Hitter faces a weak bowler
    # in the powerplay/death.
    _six_cap = BASE_WEIGHTS["6"] * (bat_factor ** 1.25) * _six_cap_mult
    if w["6"] > _six_cap:
        w["6"] = _six_cap

    # Split no-balls deterministically into a 70:30 NB vs NB+1 ratio.
    # ~30% of no-balls also score a single off the free hit (NB+1), the rest
    # are pure no-balls. Replaces a per-call random coin flip that confused
    # the global wicket cap and made the distribution non-deterministic.
    if w.get("NB", 0) > 0:
        nb_total = w["NB"]
        w["NB"]   = nb_total * 0.70
        w["NB+1"] = nb_total * 0.30

    # ── Recommended shot bonus / wrong-shot penalty ───────────────────────────
    # A recommended shot slightly reduces wicket risk and boosts boundaries.
    # A poor shot choice increases wicket risk (on top of matchup matrix effect).
    # NOTE: the penalty only fires when a guide entry exists for this delivery
    # but the batter chose outside it.  When no entry exists (delivery not in
    # FAST_SHOT_GUIDE / SPIN_SHOT_GUIDE), is_recommended_shot arrives as False
    # but we treat it as neutral — no bonus, no penalty — to avoid punishing
    # batters for combinations the guide intentionally does not cover.
    if real_ball is not None:
        if _weights_only:
            return dict(w), False
        _apply_real_shot(w, real_ball, direction, intent)
        if _perfect_edge:
            w["0"] = w["0"] * PERFECT_DOT_MULT
        # A few more wickets overall (+WKT_BOOST), but NOT for a weak bowler against a much better
        # batter: the boost fades out as the batter gets WKT_BOOST_FADE points better than the bowler.
        _gap = batsman_bat - _bowl_rating
        _boost = WKT_BOOST * max(0.0, min(1.0, 1 - _gap / WKT_BOOST_FADE))
        w["W"] = w["W"] * (1 + _boost)
    elif is_recommended_shot:
        # PERFECT shot: fewer wickets, more fours / sixes AND more runs on the ball.
        w["W"] = max(0.03, w["W"] * PERFECT_BONUS["W"])
        w["4"] = w["4"] * PERFECT_BONUS["4"]
        w["6"] = w["6"] * PERFECT_BONUS["6"]
        for k in ("1", "2", "3"):
            w[k] = w[k] * PERFECT_BONUS["run"]
        w["0"] = max(1.0, w["0"] * PERFECT_BONUS["0"])
    elif guide_entry_exists:
        # Guide covered this delivery but batter ignored it → wrong-shot penalty
        w["W"] = w["W"] * 1.25

    # ── Batting intent (Direction + Intent buttons): three clearly different plans ──
    # Push  = safe: singles and twos, a rare four, NO six, few wickets.
    # Hit   = along the ground: fours, few sixes, normal risk.
    # Loft = all-in: lots of sixes, more misses (dots) and a lot more wickets.
    INTENT_MULT = {
        "Push":  {"0": 0.9, "1": 1.45, "2": 1.3, "3": 1.0, "4": 0.40, "6": 0.0,  "W": 0.55},
        "Hit":   {"0": 1.0, "1": 0.95, "2": 1.0, "3": 1.0, "4": 1.20, "6": 0.40, "W": 1.0},
        "Loft": {"0": 1.15, "1": 0.5, "2": 0.55, "3": 0.6, "4": 1.0, "6": 2.9, "W": 1.6},
        # Block = Defend: the safe one (~3% out). Fours / sixes / threes are blocked below.
        "Block": {"W": 0.30},
    }
    for k, m in (INTENT_MULT.get(intent or "", {}) if real_ball is None else {}).items():
        if k in w:
            w[k] *= m

    # ── Off-target direction (Direction + Intent batting) ─────────────────────
    # The batter picked a direction that is not the perfect one for this ball: he still gets
    # bat on it most of the time. Fewer boundaries, fewer wickets, mostly dots and 1-2-3.
    if off_target and intent and intent != "Block" and real_ball is None:
        for k, m in OFF_TARGET_MULT.items():
            if k in w:
                w[k] *= m

    # ── Shot profile (single-click batting buttons) ───────────────────────────
    # Every shot can give runs, fours AND sixes; what differs is how much and how risky.
    # (Used whenever no old-style intent is passed, i.e. the Drive / Loft / Flick ... buttons.)
    if not intent and real_ball is None:
        for k, m in SHOT_PROFILE.get(shot_internal, {}).items():
            if k in w:
                w[k] *= m

    # ── Final six limit ──────────────────────────────────────────────────────
    # However many playstyles, phases and the Loft intent stack up, a six can never be more
    # than about 1 ball in 4 (a weak "Low Bowling Quality" bowler is the one exception).
    if "Low Bowling Quality" not in bowler_attrs:
        _others = sum(v for k, v in w.items() if k != "6")
        w["6"] = min(w["6"], _others * 0.32)                 # 0.32 / 1.32 ≈ 24%

    # ── DEFEND is a defensive shot: it can NEVER give a 4, a 6 or a 3 ────────
    # (a defended ball only dies for 0 / a quick single / 2, or the batter is
    #  beaten). Boundaries stay impossible no matter what playstyles stack up.
    if shot_internal == "Defend":
        w["4"] = 0.0
        w["6"] = 0.0
        w["3"] = 0.0

    # ── Global wicket cap ─────────────────────────────────────────────────────
    # No matter how stacked the multipliers get, P(W) cannot exceed ~14%.
    # This keeps good-stats players from losing wickets on every single ball.
    # A lofted shot is a real gamble, so its cap is higher (~19%): going over the top every ball
    # must cost wickets, like in real cricket.
    other_total = sum(v for k, v in w.items() if k != "W")
    _lofting = intent == "Loft" or (not intent and shot_internal == "Lofted")
    _wkt_cap = (0.235 if _lofting else 0.165) + _wkt_cap_add   # ≈ 19% lofted, ≈ 14% otherwise
    w["W"] = min(w["W"], other_total * _wkt_cap)

    # ── Stadium effect — only GROUND_EFFECT_PCT (15%) ────────────────────────
    # Applied AFTER the global wicket cap so the full 15% always shows up.
    if ground_type in ("batting", "pacer", "spinner", "medium_pace"):
        from data import GROUND_EFFECT_PCT
        up   = 1.0 + GROUND_EFFECT_PCT / 100.0
        down = 1.0 - GROUND_EFFECT_PCT / 100.0
        is_spin_ball = delivery_internal in _SPIN_DELIVERIES
        if ground_type == "batting":
            w["4"] = w["4"] * up
            w["6"] = w["6"] * up
            w["W"] = w["W"] * down
        elif ground_type == "pacer":
            w["W"] = w["W"] * (down if is_spin_ball else up)
        elif ground_type == "spinner":
            w["W"] = w["W"] * (up if is_spin_ball else down)
        elif ground_type == "medium_pace":
            if delivery_internal in _SEAM_DELIVERIES:
                w["W"] = w["W"] * up

    # ── MYSTERY TURN (Googly button) ─────────────────────────────────────────
    # 4 / 6 chance 30% kam, wicket chance 10% zyada. Applied AFTER the global
    # wicket cap (like the stadium effect) so the full effect always shows up.
    from data import (MYSTERY_TURN_BUTTON, MYSTERY_TURN_BOUNDARY_MULT,
                      MYSTERY_TURN_WICKET_MULT)
    if delivery_button == MYSTERY_TURN_BUTTON:
        w["4"] = w["4"] * MYSTERY_TURN_BOUNDARY_MULT
        w["6"] = w["6"] * MYSTERY_TURN_BOUNDARY_MULT
        w["W"] = w["W"] * MYSTERY_TURN_WICKET_MULT

    # ── Hidden real-life powers (real_power.py): after the caps, so they always show ──
    if batter or bowler:
        try:
            import real_power
            real_power.apply(w, batter, bowler, phase=phase, innings=innings, faced=balls_since_wicket,
                             partnership=partnership_runs, direction=direction, ball=real_ball,
                             spin=delivery_internal in _SPIN_DELIVERIES)
        except Exception as e:
            print(f"[real power] skipped: {type(e).__name__}: {e}")

    # ── Match length: wickets fall less often in longer matches ──────────────
    # Without this a 20-over innings was all out about 9 times in 10 (around over 14).
    # 5 overs = unchanged, 10 = x0.86, 20 = x0.58, so a full innings usually lasts.
    w["W"] = w["W"] * length_wicket_factor(total_overs)
    _edge = max(0.0, min(20.0, bowler_bowl - max(85, batsman_bat)))
    if _edge > 0:
        _rm = math.exp(-BOWL_EDGE_RUNS * _edge)
        for k in ("1", "2", "3", "4", "6"):
            w[k] = w[k] * _rm
        w["0"] = w["0"] * math.exp(BOWL_EDGE_DOTS * _edge)
        w["W"] = w["W"] * math.exp(BOWL_EDGE_WKT * _edge)
    if off_target and intent and intent != "Block" and real_ball is None:
        w["W"] = w["W"] * OFF_TARGET_WKT

    _steady(w, batsman_bat, wkt_row, over_wkts, shot_internal == "Defend", dot_row, hit_row)

    # ── Wides / no-balls follow the bowler's BOWL rating ─────────────────────
    # 85 bowl = 2.5% wides; every point lower +0.08%, every point higher -0.08% (1%..4.5%).
    # No-balls are half of that. A weak bowler sprays a few more, a top bowler hardly any.
    _wd = max(WIDE_MIN, min(WIDE_MAX, WIDE_BASE - (_bowl_rating - 85) * WIDE_STEP))
    _rest = sum(v for k, v in w.items() if k not in ("Wd", "NB", "NB+1"))
    _nb_keys = [k for k in ("NB", "NB+1") if k in w]
    _nb_old = sum(w[k] for k in _nb_keys)
    _ex = _wd * 1.5
    if over_extras >= OVER_EXTRA_MAX:
        _ex = 0.0
    elif extra_row:
        _ex *= EXTRA_AGAIN
    _scale = _rest * _ex / max(1e-9, 1 - _ex)
    if "Wd" in w:
        w["Wd"] = _scale * (2 / 3)
    for k in _nb_keys:
        w[k] = (_scale / 3) * (w[k] / _nb_old if _nb_old else 1 / len(_nb_keys))

    outcome = random.choices(list(w.keys()), weights=list(w.values()), k=1)[0]
    is_extra = outcome in ("Wd", "NB", "NB+1")
    return outcome, is_extra
    