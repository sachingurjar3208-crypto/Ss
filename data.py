import random

# ── Match condition pools ─────────────────────────────────────────────────────

VENUES = [
    ("Wankhede Stadium",              "Mumbai, India"),
    ("Eden Gardens",                  "Kolkata, India"),
    ("M. Chinnaswamy Stadium",        "Bengaluru, India"),
    ("Narendra Modi Stadium",         "Ahmedabad, India"),
    ("Melbourne Cricket Ground",      "Melbourne, Australia"),
    ("Sydney Cricket Ground",         "Sydney, Australia"),
    ("Adelaide Oval",                 "Adelaide, Australia"),
    ("Lord's Cricket Ground",         "London, England"),
    ("Edgbaston",                     "Birmingham, England"),
    ("Old Trafford",                  "Manchester, England"),
    ("Headingley",                    "Leeds, England"),
    ("Newlands",                      "Cape Town, South Africa"),
    ("SuperSport Park",               "Centurion, South Africa"),
    ("National Stadium",              "Karachi, Pakistan"),
    ("Gaddafi Stadium",               "Lahore, Pakistan"),
    ("Sharjah Cricket Stadium",       "Sharjah, UAE"),
    ("Dubai International Stadium",   "Dubai, UAE"),
    ("R. Premadasa Stadium",          "Colombo, Sri Lanka"),
    ("Shere Bangla National Stadium", "Dhaka, Bangladesh"),
    ("Sabina Park",                   "Kingston, West Indies"),
]

# ── Stadium details ───────────────────────────────────────────────────────────
# Each stadium has: location, soil, stadium type and a GIF.
# Built-in values are below; the owner can change them (or add new stadiums)
# with /stadium_edit — those changes are saved in the database and win over
# the built-in values.
#
# STADIUM TYPE → effect on the match, only GROUND_EFFECT_PCT (15%), never more:
#   "spinner"     → wickets from spinners +15%, from pace deliveries -15%
#   "pacer"       → wickets from pace deliveries +15%, from spinners -15%
#   "medium_pace" → wickets from seam/swing/length deliveries (Swing, Good
#                   Length, Full) +15%; nothing else changes
#   "batting"     → fours/sixes +15%, wickets -15%
GROUND_EFFECT_PCT = 15

STADIUM_TYPES = {          # key -> label shown to users
    "spinner":     "Spinner",
    "medium_pace": "Medium Pace",
    "pacer":       "Pacer",
    "batting":     "Batting",
}

# Soil list for /stadium_edit (Discord allows max 25 choices).
SOIL_TYPES = [
    "Black Soil", "Red Soil", "Mixed (Black & Red)", "Clay", "Brown Clay",
    "Loam", "Sandy Loam", "Sandy", "Alluvial", "Laterite", "Silt",
    "Compacted Clay Loam", "Drop-in Pitch", "Rocky / Hard Ground", "Chalky",
]

# Built-in type per venue (change anything with /stadium_edit).
VENUE_TYPES = {
    "Wankhede Stadium":              "batting",
    "Eden Gardens":                  "medium_pace",
    "M. Chinnaswamy Stadium":        "batting",
    "Narendra Modi Stadium":         "batting",
    "Melbourne Cricket Ground":      "pacer",
    "Sydney Cricket Ground":         "spinner",
    "Adelaide Oval":                 "batting",
    "Lord's Cricket Ground":         "pacer",
    "Edgbaston":                     "pacer",
    "Old Trafford":                  "medium_pace",
    "Headingley":                    "pacer",
    "Newlands":                      "pacer",
    "SuperSport Park":               "pacer",
    "National Stadium":              "batting",
    "Gaddafi Stadium":               "batting",
    "Sharjah Cricket Stadium":       "spinner",
    "Dubai International Stadium":   "spinner",
    "R. Premadasa Stadium":          "spinner",
    "Shere Bangla National Stadium": "spinner",
    "Sabina Park":                   "pacer",
}

# Soil is only filled in where it is well known; the rest is set with /stadium_edit.
VENUE_SOILS = {
    "Wankhede Stadium":         "Red Soil",
    "Narendra Modi Stadium":    "Mixed (Black & Red)",
    "Melbourne Cricket Ground": "Drop-in Pitch",
    "Adelaide Oval":            "Drop-in Pitch",
}

# The pitch report text always matches the stadium type.
PITCH_REPORTS_BY_TYPE = {
    "batting":     ["Hard & Flat", "Batting Paradise"],
    "pacer":       ["Green & Lively", "Fresh & Bouncy"],
    "medium_pace": ["Damp & Seaming", "Two-Paced Track", "Soft & Slow"],
    "spinner":     ["Dry & Dusty", "Cracked & Turning", "Sandy & Abrasive"],
}

# Default stadium GIFs (direct links).
STADIUM_GIFS = {
    "Narendra Modi Stadium": "https://media.giphy.com/media/iDiekmNhPy45LYW4sN/giphy.gif",
}


# Ready-made stadium intro GIFs (stadium_gifs/<slug>.gif), shown when a ranked match is found.
# They are made once with tools/stadium_intro.py; the bot only sends the saved file (no drawing, no RAM spike).
import os as _os
STADIUM_INTRO_DIR = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "stadium_gifs")


def stadium_intro_path(venue: str, pitch_type: str | None = None) -> str | None:
    """Path of the venue's intro GIF, or None. If the owner changed the stadium's type
    with /stadium_edit, the GIF's built-in pitch label would be wrong, so it is skipped."""
    if not venue:
        return None
    if pitch_type and VENUE_TYPES.get(venue) and pitch_type != VENUE_TYPES[venue]:
        return None
    slug = "".join(c if c.isalnum() else "_" for c in venue.lower()).strip("_").replace("__", "_")
    path = _os.path.join(STADIUM_INTRO_DIR, slug + ".gif")
    return path if _os.path.isfile(path) else None

def get_all_stadiums() -> list[dict]:
    """Every stadium as {name, location, soil, type, gif_url}: built-ins merged
    with the owner's changes from the database (plus any stadium added by the owner)."""
    merged: dict[str, dict] = {}
    for name, loc in VENUES:
        merged[name] = {
            "name": name, "location": loc,
            "soil": VENUE_SOILS.get(name),
            "type": VENUE_TYPES.get(name, "medium_pace"),
            "gif_url": STADIUM_GIFS.get(name),
        }
    try:
        import media
        rows = media.list_stadium_rows()
        for row in rows:
            cur = merged.setdefault(row["name"], {
                "name": row["name"], "location": None, "soil": None,
                "type": "medium_pace", "gif_url": None,
            })
            if row.get("location"):     cur["location"] = row["location"]
            if row.get("soil"):         cur["soil"] = row["soil"]
            if row.get("stadium_type"): cur["type"] = row["stadium_type"]
            # gif_url: a link = use it, "" = GIF was removed on purpose (no GIF,
            # not even the built-in default), NULL = never touched.
            if row.get("gif_url") is not None:
                cur["gif_url"] = row["gif_url"] or None
        # older GIFs saved with media.set_stadium_gif()
        touched = {r["name"] for r in rows if r.get("gif_url") is not None}
        for old in media.list_stadium_gifs():
            if old["venue_name"] in merged and old["venue_name"] not in touched:
                merged[old["venue_name"]]["gif_url"] = old["gif_url"]
    except Exception:
        pass
    return list(merged.values())


def find_stadium(name: str) -> dict | None:
    for st in get_all_stadiums():
        if st["name"].lower() == name.strip().lower():
            return st
    return None


WEATHER_CONDITIONS = [
    ("Clear Skies",    ""),
    ("Partly Cloudy",  ""),
    ("Overcast",       ""),
    ("Hot & Sunny",    ""),
    ("Light Breeze",   ""),
    ("Humid & Heavy",  ""),
    ("Hazy Sunshine",  ""),
]

UMPIRES = [
    "Aleem Dar",
    "Kumar Dharmasena",
    "Paul Reiffel",
    "Rod Tucker",
    "Marais Erasmus",
    "Michael Gough",
    "Richard Illingworth",
    "Joel Wilson",
    "Chris Gaffaney",
    "Nitin Menon",
    "Adrian Holdstock",
    "Paul Wilson",
]

CROWD_MOODS = [
    "Electric",
    "Buzzing",
    "Explosive",
    "Roaring",
    "Tense",
    "Wild",
    "Deafening",
    "Fully Packed",
    "On Their Feet",
    "Absolutely Rocking",
]


def random_match_conditions() -> dict:
    allst = get_all_stadiums()
    # only stadiums that have a ready-made intro GIF (stadium_gifs/); if none, use every stadium
    with_gif = [s for s in allst if stadium_intro_path(s["name"], s["type"])]
    st = random.choice(with_gif or allst)
    pitch_type = st["type"] if st["type"] in STADIUM_TYPES else "medium_pace"
    weather_label, weather_emoji = random.choice(WEATHER_CONDITIONS)
    return {
        "venue":         st["name"],
        "location":      st["location"] or "Unknown",
        "soil":          st["soil"],
        "pitch":         random.choice(PITCH_REPORTS_BY_TYPE[pitch_type]),
        "pitch_type":    pitch_type,
        "gif_url":       st["gif_url"],
        "weather":       weather_label,
        "weather_emoji": weather_emoji,
        "temperature":   random.randint(10, 35),   # sunshine / heat, always 10-35 °C
        "umpire":        random.choice(UMPIRES),
        "crowd":         random.choice(CROWD_MOODS),
    }


TOSS_HEAD_EMOJI = "<:cs_head:1503331241133342864>"
TOSS_TAIL_EMOJI = "<:cs_tail:1503331245281513533>"

# Match timeline emojis. Change TIMELINE_THEME and restart the bot to switch:
#   "winter" = Winter Wonder ice emojis,  "normal" = the old emojis (kept below, nothing deleted)
TIMELINE_THEME = "christmas"     # "winter" again after Christmas

TIMELINE_EMOJIS_NORMAL = {
    "0":    "<:28397:1557661636293169213>",
    "1":    "<:28389:1557661683474898965>",
    "2":    "<:28391:1557661645097148477>",
    "3":    "<:28393:1557661641644974170>",
    "4":    "<a:Four:1557661723056537620>",
    "6":    "<a:Six:1557661715867373599>",
    "W":    "<a:Wicket:1557661698410815488>",
    "NB":   "<a:Noball:1557661688432693248>",
    "NB+1": "<a:Noball:1557661688432693248>",
    "Wd":   "<:28395:1557661638772138064>",
}
NOT_OUT_EMOJI_NORMAL = "<:notout:1559153832435523624>"

TIMELINE_EMOJIS_WINTER = {
    "0":    "<:w_0:1574282600686559353>",
    "1":    "<:w_1:1574282604763422851>",
    "2":    "<:w_2:1574282608156606564>",
    "3":    "<:w_3:1574282611570774156>",
    "4":    "<a:w_four:1574282619829493911>",   # old animated Four was <a:Four:1557661723056537620>
    "6":    "<a:w_six:1574282633955774534>",    # old animated Six  was <a:Six:1557661715867373599>
    "W":    "<a:w_wicket:1574282640926838906>",
    "NB":   "<:w_noball:1574282623298310194>",
    "NB+1": "<:w_noball:1574282623298310194>",
    "Wd":   "<:w_wide:1574282644877738055>",
}
NOT_OUT_EMOJI_WINTER = "<:w_notout:1574282626762809374>"

TIMELINE_EMOJIS_CHRISTMAS = {
    "0":    "<:x_0:1582370633470312598>",
    "1":    "<:x_1:1582370637723467796>",
    "2":    "<:x_2:1582370641087172670>",
    "3":    "<:x_3:1582370644023181455>",
    "4":    "<:x_four:1582370647789801472>",
    "6":    "<:x_six:1582370658233356318>",
    "W":    "<:x_wicket:1582370661383405608>",
    "NB":   "<:x_noball:1582370651627462949>",
    "NB+1": "<:x_noball:1582370651627462949>",
    "Wd":   "<:x_wide:1582370664466227340>",
}
NOT_OUT_EMOJI_CHRISTMAS = "<:x_notout:1582370654844493875>"

_TL_SETS = {"normal": (TIMELINE_EMOJIS_NORMAL, NOT_OUT_EMOJI_NORMAL),
            "winter": (TIMELINE_EMOJIS_WINTER, NOT_OUT_EMOJI_WINTER),
            "christmas": (TIMELINE_EMOJIS_CHRISTMAS, NOT_OUT_EMOJI_CHRISTMAS)}
TIMELINE_EMOJIS = dict(_TL_SETS.get(TIMELINE_THEME, _TL_SETS["normal"])[0])
NOT_OUT_EMOJI   = _TL_SETS.get(TIMELINE_THEME, _TL_SETS["normal"])[1]
ALL_NOT_OUT_EMOJIS = {NOT_OUT_EMOJI_NORMAL, NOT_OUT_EMOJI_WINTER, NOT_OUT_EMOJI_CHRISTMAS}

LBW_EMOJI     = "<a:LBW:1558777617434419240>"

BOWLING_TYPE_ICON = {
    "Fast":         "",
    "Medium Pacer": "",
    "Off Spin":     "",
    "Leg Spin":     "",
    "Orthodox":     "",
}

# Button label → internal delivery name
DELIVERY_BUTTON_MAP = {
    # Fast
    "Inswing":  "Swing",
    "Outswing": "Swing",
    "Slow":     "Good Length",
    "Fast":     "Fast",
    "Bouncer":  "Bouncer",
    "Good":     "Good Length",
    "Full":     "Full",
    "Yorker":   "Yorker",
    # Off Spin
    "Offspin":  "Off Break",
    "Carrom":   "Carrom Ball",
    "Arm Ball": "Arm Ball",
    "Doosra":   "Doosra",
    "Topspin":  "Top Spin",
    # Leg Spin
    "Legspin":  "Leg Break",
    "Googly":   "Googly",
    "Flipper":  "Flipper",
    "Drifter":  "Drift Ball",
    "Slider":   "Slider",
    # Orthodox / Medium Pacer
    "Top Spinner": "Top Spinner",
    "Good Length": "Good Length",
}

SHOT_BUTTON_MAP = {
    "Drive":  "Drive",
    "Loft":   "Lofted",
    "Flick":  "Flick",
    "Defend": "Defend",
    "Sweep":  "Sweep",
    "Cut":    "Cut",
    "Leave":  "Defend",
    "Pull":   "Pull",
    "Scoop":  "Reverse-Sweep",
}

BALL_SPEEDS = {
    "Inswing":    (120, 138),
    "Outswing":   (122, 140),
    "Slow":       (100, 118),
    "Fast":       (135, 150),
    "Bouncer":    (135, 150),
    "Good":       (125, 140),
    "Full":       (126, 138),
    "Yorker":     (138, 148),
    "Offspin":    (85,  98),
    "Carrom":     (85,  96),
    "Arm Ball":   (88,  98),
    "Doosra":     (88, 100),
    "Topspin":    (85,  96),
    "Legspin":    (82,  95),
    "Googly":     (82,  92),
    "Flipper":    (88,  98),
    "Drifter":    (82,  95),
    "Slider":     (83,  95),
    "Swing":       (120, 135),
    "Good Length": (125, 140),
    "Off Break":   (85,  98),
    "Carrom Ball": (85,  96),
    "Top Spin":    (85,  96),
    "Drift Ball":  (82,  95),
    "Leg Break":   (82,  95),
    "Top Spinner": (83,  96),
}

BALL_DESCRIPTIONS = {
    "Inswing":    "inswinging delivery",
    "Outswing":   "outswinging delivery",
    "Slow":       "off-pace delivery",
    "Fast":       "rapid delivery",
    "Bouncer":    "throat-high bouncer",
    "Good":       "good length delivery",
    "Full":       "over-pitched delivery",
    "Yorker":     "toe crusher",
    "Offspin":    "off break",
    "Carrom":     "carrom ball",
    "Arm Ball":   "undercutter",
    "Doosra":     "reverse turn",
    "Topspin":    "dipper",
    "Legspin":    "leg break",
    "Googly":     "mystery turn",
    "Flipper":    "flipper",
    "Drifter":    "floater",
    "Slider":     "zooter",
    "Cutter":     "cutter",
    "Slower":     "off-pace delivery",
    "Swing":       "swinging delivery",
    "Good Length": "good length delivery",
    "Off Break":   "off-break",
    "Carrom Ball": "carrom ball",
    "Top Spin":    "top-spinner",
    "Drift Ball":  "drifting delivery",
    "Leg Break":   "leg-break",
    "Top Spinner": "dipper",
}

SHOT_DESCRIPTIONS = {
    "Drive":         "drives",
    "Lofted":        "smashes",
    "Defend":        "blocks",
    "Sweep":         "sweeps",
    "Cut":           "upper-cuts",
    "Pull":          "hooks",
    "Reverse-Sweep": "laps",
}

# Fast bowler two-stage button groups
FAST_STAGE1 = ["Outswing", "Inswing", "Fast", "Slow"]
FAST_STAGE2 = ["Bouncer", "Full", "Good", "Yorker"]

# Medium pacer — same two-stage flow as the fast bowler (row 1 first, then row 2)
MEDIUM_STAGE1 = ["Outswing", "Inswing", "Cutter", "Slower"]
MEDIUM_STAGE2 = ["Bouncer", "Full", "Good Length", "Yorker"]   # Bouncer · Over Pitch · Good · Toe Crusher
MEDIUM_PACER_SPEED = (110, 135)    # km/h — every medium-pacer delivery is random in this range

OFF_SPIN_BUTTONS  = ["Offspin", "Carrom", "Arm Ball", "Doosra", "Topspin"]
LEG_SPIN_BUTTONS  = ["Legspin", "Googly", "Flipper", "Drifter", "Slider"]
ORTHODOX_BUTTONS  = ["Legspin", "Arm Ball", "Top Spinner", "Carrom", "Slider"]   # Legspin key = stock ball turning away

BOWLING_BUTTONS = {
    "Fast":         FAST_STAGE2,   # used for spin, fast uses two-stage
    "Medium Pacer": MEDIUM_STAGE2,
    "Off Spin":     OFF_SPIN_BUTTONS,
    "Leg Spin":     LEG_SPIN_BUTTONS,
    "Orthodox":     ORTHODOX_BUTTONS,
}

# Two-stage (pace) bowlers: bowling_type -> (stage-1 buttons, stage-2 buttons)
TWO_STAGE_BUTTONS = {
    "Fast":         (FAST_STAGE1, FAST_STAGE2),
    "Medium Pacer": (MEDIUM_STAGE1, MEDIUM_STAGE2),
}
# Single-step (spin) bowlers: bowling_type -> buttons
SPIN_BUTTONS_BY_TYPE = {
    "Off Spin": OFF_SPIN_BUTTONS,
    "Leg Spin": LEG_SPIN_BUTTONS,
    "Orthodox": ORTHODOX_BUTTONS,
}


# Text shown ON the delivery buttons. Display only: the game logic (shot guide, matchups,
# playstyles, commentary) keeps using the original names above, so nothing else changes.
# Buttons not listed here show their normal name.
BUTTON_DISPLAY: dict[str, dict[str, str]] = {
    # Display names only (easy to understand): the engine keeps the original keys
    # (shot guide, matchups, the 2-per-over limits).
    # Pace = row 1 what the ball does, row 2 where it lands.
    "Fast": {
        "Outswing": "Swing Away", "Inswing": "Swing In", "Fast": "Full Pace", "Slow": "Slow Ball",
        "Bouncer": "Bouncer", "Good": "Good Length", "Full": "Full", "Yorker": "Yorker",
    },
    "Medium Pacer": {
        "Outswing": "Swing Away", "Inswing": "Swing In", "Cutter": "Cutter", "Slower": "Slow Ball",
        "Bouncer": "Bouncer", "Good Length": "Good Length", "Full": "Full", "Yorker": "Yorker",
    },
    "Off Spin": {
        "Offspin": "Off Break (In)", "Carrom": "Carrom Ball", "Arm Ball": "Arm Ball (Straight)",
        "Doosra": "Doosra (Away)", "Topspin": "Topspinner",
    },
    "Leg Spin": {
        "Legspin": "Leg Break (Away)", "Googly": "Googly (In)", "Flipper": "Flipper (Low)",
        "Drifter": "Flighted", "Slider": "Slider (Quick)",
        "Topspin": "Topspinner",   # not a button; practice CPU sometimes bowls it
    },
    "Orthodox": {
        "Legspin": "Stock Ball (Away)", "Arm Ball": "Arm Ball (Straight)", "Top Spinner": "Topspinner",
        "Carrom": "Carrom Ball", "Slider": "Slider (Quick)",
    },
}


def button_label(bowling_type, key: str) -> str:
    """The name to print on a bowler's delivery button (falls back to the original name)."""
    return BUTTON_DISPLAY.get(bowling_type, {}).get(key, key)


def delivery_label(bowling_type, stage1: str, button: str) -> str:
    """Full delivery name for messages, e.g. "Inswing Toe Crusher" (display names)."""
    parts = [button_label(bowling_type, stage1)] if stage1 else []
    parts.append(button_label(bowling_type, button))
    return " ".join(p for p in parts if p)


# ── Limited deliveries: max N per over (key = original button name) ─────────
#   Yorker  -> "Toe Crusher"  (Fast + Medium Pacer)
#   Bouncer -> Fast + Medium Pacer
#   Googly  -> "Mystery Turn" (Leg Spin)
# Only legal balls count (a wide or no ball does not).
# Once the limit is reached the button turns grey for the rest of that over.
LIMITED_DELIVERIES: dict[str, int] = {
    "Yorker": 2,
    "Bouncer": 2,
    "Googly": 2,
}

# Mystery Turn (Googly button) effect, applied in logic.calculate_outcome
MYSTERY_TURN_BUTTON          = "Googly"
MYSTERY_TURN_BOUNDARY_MULT   = 0.70   # 4 and 6 chance 30% kam
MYSTERY_TURN_WICKET_MULT     = 1.10   # wicket chance 10% zyada


def is_two_stage(bowling_type) -> bool:
    return bowling_type in TWO_STAGE_BUTTONS


def get_two_stage_buttons(bowling_type) -> tuple[list, list]:
    return TWO_STAGE_BUTTONS.get(bowling_type, TWO_STAGE_BUTTONS["Fast"])


def get_spin_buttons(bowling_type) -> list:
    return SPIN_BUTTONS_BY_TYPE.get(bowling_type, LEG_SPIN_BUTTONS)

BATTING_BUTTONS = ["Drive", "Loft", "Flick", "Pull", "Cut", "Sweep", "Scoop", "Defend", "Leave"]

# Text shown ON the batting buttons. Display only: the logic keeps the original
# names above (shot guide, matchups, autoplay). Shots not listed keep their name.
BAT_DISPLAY: dict[str, str] = {
    "Drive":  "Cover",
    "Loft":   "Hit",
    "Scoop":  "Lap",
    # Flick, Cut, Pull, Sweep, Defend, Leave -> same naam
}


def bat_label(key: str) -> str:
    """The name to print on a batting button (falls back to the original name)."""
    return BAT_DISPLAY.get(key, key)

# ── Two-step direction batting ─────────────────────────────────────────────
# key -> (arrow, display name). Rename shots only through this dict.
DIRECTIONS: dict[str, tuple[str, str]] = {
    "UL": ("↖", "Third Man"), "U": ("↑", "Behind"),    "UR": ("↗", "Fine Leg"),
    "L":  ("←", "Point"),     "C": ("●", "Defend"),     "R":  ("→", "Square Leg"),
    "DL": ("↙", "Cover"),     "D": ("↓", "Straight"),   "DR": ("↘", "Mid-wicket"),
}
# Reverse lookup: display name -> key (used to resolve a stored direction
# name back to its grid key, e.g. for the loft risk table below).
DIRECTIONS_BY_NAME: dict[str, str] = {name: key for key, (_arrow, name) in DIRECTIONS.items()}

# Delivery types classified as spin — the single source of truth (logic.py
# imports this instead of keeping its own copy).
SPIN_DELIVERIES = {
    "Off Break", "Doosra", "Carrom Ball", "Arm Ball", "Top Spin",
    "Drift Ball", "Leg Break", "Googly", "Flipper", "Top Spinner", "Slider",
}


def translate_shot(height: str, direction_key: str, delivery_internal: str) -> str:
    """(height, direction, delivery) -> one of the existing BATTING_BUTTONS.

    height          "Loft" | "Ground"
    direction_key   one of the DIRECTIONS keys above
    delivery_internal  the bowler's internal delivery name (e.g. "Yorker",
                        "Off Break") — only used to tell pace from spin for
                        the Square Leg / Mid-wicket split.
    """
    if direction_key == "C":
        return "Defend"
    if height == "Loft":
        return "Loft"
    is_spin = delivery_internal in SPIN_DELIVERIES
    if direction_key == "D":
        return "Drive"
    if direction_key == "DL":
        return "Drive"
    if direction_key == "L":
        return "Cut"
    if direction_key == "UL":
        return "Cut"
    if direction_key == "U":
        return "Scoop"
    if direction_key == "UR":
        return "Flick"
    if direction_key == "R":
        return "Sweep" if is_spin else "Pull"
    if direction_key == "DR":
        return "Sweep" if is_spin else "Flick"
    return "Defend"  # unreachable with a valid key — safe fallback


# ── Direction + Intent batting (the batting buttons) ────────────────────────
# Row 1: where to hit.  Row 2: how hard.  The pair becomes one of BATTING_BUTTONS,
# so the shot guide, matchups and commentary keep working unchanged.
BAT_DIRECTIONS = ["Off Side", "Straight", "Leg Side", "Behind"]
# What the player SEES on the direction buttons and in commentary. The keys above stay the
# internal names everywhere else (intent_to_shot, autoplay, bots); only the text changes here.
BAT_DIRECTION_LABEL = {"Off Side": "Cover", "Straight": "Straight", "Leg Side": "Mid-wicket", "Behind": "Behind"}


def dir_label(key: str) -> str:
    """The name to show for a batting direction (falls back to the original name)."""
    return BAT_DIRECTION_LABEL.get(key, key)


# internal intent keys (logic.py uses them) in button order; the button text comes from BAT_INTENT_LABEL
BAT_INTENTS = ["Hit", "Loft", "Block", "Push"]
BAT_INTENT_LABEL = {"Hit": "Drive", "Loft": "Loft", "Block": "Block", "Push": "Flick"}
# ── Which real shot a (direction, intent) becomes, from the ball that was bowled ────────────
# The batter picks WHERE (Cover / Straight / Mid-wicket / Behind) and HOW (Drive / Loft / Block /
# Flick). The ball decides the stroke, like in real cricket: a short ball through the off side is
# a Cut, a full one a Drive; a short ball to the leg side is a Pull, a full one a Flick; spinners
# get swept. So the perfect shot for each ball (FAST_SHOT_GUIDE / SPIN_SHOT_GUIDE) is found by
# reading the ball and picking the right direction, never handed out by the game.
#   Block -> Defend.   Loft -> Loft (over the keeper: Scoop / Lap).
#   Drive / Flick -> the ground stroke below (Drive = hit hard, Flick = placed: see logic INTENT_MULT).
_PACE_SHORT = ("Bouncer", "Good", "Good Length")          # back-foot lengths
# Spin deliveries (button keys): which ones are short / turning away (cut), full / flighted (drive),
# into the pads (sweep / flick) or short into the body (pull).
_SPIN_CUT = {"Legspin", "Googly", "Carrom", "Doosra", "Top Spinner", "Topspin", "Leg cutter", "Knuckle", "Slider", "Flipper"}
_SPIN_PULL = {"Googly", "Top Spinner", "Topspin", "Knuckle"}
_SPIN_SWEEP = {"Drifter", "Slider", "Offspin", "Off cutter"}


# ── Perfect DIRECTIONS for every ball (Direction + Intent batting) ─────────────────────────
# Real cricket, right-hand batter: the outswinger is played through the OFF side, the inswinger
# through the LEG side, bouncers are pulled or cut, yorkers are blocked or dug out, spin that turns
# away is cut / driven through cover, spin that turns in is swept / flicked to leg.
# Every ball has 1-2 perfect directions (G = on the ground: Drive or Flick, L = Loft, B = Block),
# and over all balls Cover, Straight and Mid-wicket are perfect about equally often.
_C, _S, _M, _BH = "Off Side", "Straight", "Leg Side", "Behind"
DIRECTION_GUIDE: dict = {
    # fast bowler: (first button, length)
    # fast bowler: (first button, length). Mod list (Dec 2026): 3 perfect shots per ball.
    # G = on the ground (Drive or Flick), L = Loft, B = Block (any direction).
    ("Outswing", "Yorker"):  {("*", "B"), (_C, "G"), (_S, "G")},    # dig out, drive to cover / straight
    ("Outswing", "Good"):    {("*", "B"), (_C, "G"), (_BH, "G")},   # block, punch to cover, late cut
    ("Outswing", "Full"):    {(_C, "G"), (_S, "G"), (_S, "L")},     # cover drive, straight drive, straight six
    ("Outswing", "Bouncer"): {("*", "B"), (_BH, "L"), (_C, "L")},   # duck / upper cut / over point
    ("Inswing", "Yorker"):   {("*", "B"), (_M, "G"), (_S, "G")},    # flick off the toes
    ("Inswing", "Good"):     {("*", "B"), (_M, "G"), (_S, "G")},
    ("Inswing", "Full"):     {(_M, "G"), (_S, "G"), (_M, "L")},     # flick, straight drive, over mid-wicket
    ("Inswing", "Bouncer"):  {("*", "B"), (_M, "L"), (_M, "G")},    # hook / pull
    ("Slow", "Yorker"):      {("*", "B"), (_M, "G"), (_S, "G")},
    ("Slow", "Good"):        {(_S, "L"), (_S, "G"), (_M, "G")},     # wait, hit it back over his head
    ("Slow", "Full"):        {(_C, "G"), (_S, "L"), (_M, "G")},
    ("Slow", "Bouncer"):     {("*", "B"), (_M, "L"), (_M, "G"), (_BH, "L")},
    ("Fast", "Yorker"):      {("*", "B"), (_M, "G"), (_S, "G")},
    ("Fast", "Good"):        {("*", "B"), (_C, "G"), (_M, "G")},
    ("Fast", "Full"):        {(_S, "G"), (_C, "G"), (_M, "L")},
    ("Fast", "Bouncer"):     {("*", "B"), (_BH, "L"), (_M, "L"), (_M, "G")},
    # medium pacer
    ("Cutter", "Bouncer"):      {(_M, "G")},
    ("Cutter", "Good Length"):  {(_C, "G"), (_BH, "G")},   # late cut the cutter
    ("Cutter", "Full"):         {(_S, "G")},
    ("Cutter", "Yorker"):       {("*", "B"), (_M, "G")},
    ("Slower", "Bouncer"):      {(_M, "L")},
    ("Slower", "Good Length"):  {(_S, "L")},
    ("Slower", "Full"):         {(_C, "L"), (_S, "G")},
    ("Slower", "Yorker"):       {("*", "B"), (_S, "G")},
    # spinners (delivery button key)
    "Offspin":     {(_M, "G"), (_S, "L")},      # turns in: sweep / flick, or over long-on
    "Doosra":      {(_C, "G"), (_S, "G")},      # turns away
    "Carrom":      {(_C, "G"), (_S, "G")},      # turns away: cover or straight (behind is risky v spin)
    "Arm Ball":    {(_S, "G"), (_S, "L")},      # goes straight on
    "Topspin":     {(_S, "G")},                 # dips and bounces: play it straight
    "Legspin":     {(_C, "G"), (_C, "L")},      # turns away: cut, or over cover
    "Googly":      {(_M, "G"), (_M, "L")},      # turns in: pull / slog-sweep
    "Flipper":     {("*", "B"), (_S, "G")},     # skids low: block or straight
    "Drifter":     {(_S, "L"), (_M, "G")},      # flighted: down the ground, or sweep
    "Slider":      {(_S, "G"), (_C, "G")},
    "Top Spinner": {(_S, "G")},
    "Off cutter":  {(_S, "G"), (_M, "G")},
    "Leg cutter":  {(_C, "G"), (_BH, "G")},
    "Knuckle":     {(_S, "L"), (_M, "L")},
}
_INTENT_KIND = {"Hit": "G", "Push": "G", "Loft": "L", "Block": "B"}


def direction_guide_key(stage1: str, delivery_button: str):
    """The DIRECTION_GUIDE key for this ball (fast / medium: (stage1, length); spin: the button)."""
    if stage1:
        key = (stage1, delivery_button)
        if key not in DIRECTION_GUIDE and delivery_button == "Good Length":
            key = (stage1, "Good")
        return key
    return delivery_button


def is_perfect_direction(guide_key, direction: str, intent: str) -> bool | None:
    """True / False from DIRECTION_GUIDE, or None if this ball has no entry (then the old guide decides)."""
    spots = DIRECTION_GUIDE.get(guide_key)
    if spots is None:
        return None
    kind = _INTENT_KIND.get(intent, "G")
    if kind == "B":
        return ("*", "B") in spots
    return (direction, kind) in spots


def is_perfect_combo(direction: str, intent: str, shot: str, recommended: list | None) -> bool:
    """A (direction, intent) is a PERFECT shot when its stroke is one of the ball's perfect shots,
    played to the natural area: a glance / late cut behind is a safe touch but never the perfect
    shot, and a lofted perfect shot goes down the ground or over mid-wicket (not inside-out)."""
    if shot not in (recommended or []):
        return False
    if direction == "Behind" and intent != "Block":
        return False
    if intent == "Loft" and direction not in ("Straight", "Leg Side"):
        return False
    return True


def _is_spin_button(delivery_button: str, delivery_internal: str) -> bool:
    return delivery_internal in SPIN_DELIVERIES or delivery_button in (
        _SPIN_CUT | _SPIN_PULL | _SPIN_SWEEP | {"Drifter", "Arm Ball", "Flipper", "Off cutter"})


def intent_to_shot(direction: str, intent: str, delivery_button: str, delivery_internal: str,
                   recommended: list | None = None) -> str:
    """(direction, intent, ball) -> a BATTING_BUTTONS key (see the table above).
    `recommended` is ignored on purpose: the ball, not the guide, decides the stroke."""
    if intent == "Block":
        return "Defend"
    if intent == "Loft":
        return "Scoop" if direction == "Behind" else "Loft"
    b = delivery_button or ""
    if _is_spin_button(b, delivery_internal):
        if direction == "Off Side":
            return "Cut" if b in _SPIN_CUT else "Drive"
        if direction == "Leg Side":
            if b in _SPIN_PULL:
                return "Pull"
            return "Sweep" if b in _SPIN_SWEEP else "Flick"
        if direction == "Behind":
            return "Cut" if b in _SPIN_CUT else "Flick"
        return "Drive"
    short = b in _PACE_SHORT
    if direction == "Off Side":
        return "Cut" if short else "Drive"
    if direction == "Leg Side":
        return "Pull" if short else "Flick"
    if direction == "Behind":
        return "Cut" if short else "Flick"          # upper / late cut, or a glance off the pads
    return "Drive"                                   # straight


# ── Shot guide ────────────────────────────────────────────────────────────────
# Maps delivery combination → list of recommended shot BUTTON labels.
# Using a recommended shot lowers wicket chance and boosts boundaries.

# Fast bowler: (stage1_choice, stage2_button) → recommended shots
FAST_SHOT_GUIDE: dict[tuple[str, str], list[str]] = {
    # PERFECT shots for every pace ball: 3 shots (2 where the ball is really hard).
    # A perfect shot has a good chance of runs, fours AND sixes and a lower wicket chance
    # (see PERFECT_BONUS in logic.py). The player is never told which they are.
    # Yorkers — Drive vs Yorker is (bat:0.5, wkt:2.0) in MATCHUP_MATRIX, the worst possible
    # pairing. Only Flick and Defend are sensible for every variant (2 perfect shots).
    ("Fast",     "Yorker"):  ["Flick", "Defend"],
    ("Slow",     "Yorker"):  ["Flick", "Defend"],
    ("Inswing",  "Yorker"):  ["Flick", "Defend"],
    ("Outswing", "Yorker"):  ["Flick", "Defend"],
    # Full
    ("Fast",     "Full"):    ["Drive", "Flick", "Loft"],
    ("Slow",     "Full"):    ["Drive", "Loft", "Flick"],
    ("Inswing",  "Full"):    ["Flick", "Drive", "Loft"],
    ("Outswing", "Full"):    ["Drive", "Cut", "Loft"],
    # Good Length
    ("Fast",     "Good"):    ["Drive", "Pull", "Loft"],
    ("Slow",     "Good"):    ["Cut", "Pull", "Loft"],
    ("Inswing",  "Good"):    ["Flick", "Pull", "Drive"],
    ("Outswing", "Good"):    ["Cut", "Loft"],
    # Bouncer
    ("Fast",     "Bouncer"): ["Pull", "Cut"],
    ("Slow",     "Bouncer"): ["Pull", "Loft", "Cut"],
    ("Inswing",  "Bouncer"): ["Pull", "Loft", "Cut"],
    ("Outswing", "Bouncer"): ["Cut", "Pull"],
}

# Spinner: delivery_button → recommended shots
SPIN_SHOT_GUIDE: dict[str, list[str]] = {
    # PERFECT shots for every spin ball: 3 shots each (picked from MATCHUP_MATRIX + cricket sense).
    # Leg Spin
    "Legspin":  ["Cut", "Loft", "Drive"],
    "Googly":   ["Pull", "Loft", "Cut"],
    "Flipper":  ["Flick", "Drive", "Cut"],
    "Drifter":  ["Sweep", "Flick", "Loft"],
    "Slider":   ["Sweep", "Flick", "Cut"],
    # Orthodox
    "Top Spinner": ["Cut", "Pull", "Flick"],
    # Off Spin
    "Offspin":  ["Sweep", "Flick", "Loft"],
    "Carrom":   ["Flick", "Cut", "Loft"],
    "Arm Ball": ["Drive", "Flick", "Loft"],
    "Doosra":   ["Cut", "Loft", "Flick"],
    "Topspin":  ["Cut", "Pull", "Loft"],
    # Cutters / Knuckle (fast bowler special)
    "Off cutter": ["Drive", "Sweep", "Flick"],
    "Leg cutter": ["Cut", "Loft"],
    "Knuckle":    ["Pull", "Loft", "Cut"],
}

# Medium pacer: (stage1_choice, stage2_button) → recommended shots.
# Outswing / Inswing behave like the fast bowler's; Cutter and Slower are the slower variations.
MEDIUM_SHOT_GUIDE: dict[tuple[str, str], list[str]] = {
    ("Cutter", "Yorker"):       ["Flick", "Defend"],
    ("Cutter", "Full"):         ["Drive", "Flick", "Sweep"],
    ("Cutter", "Good Length"):  ["Cut", "Pull", "Flick"],
    ("Cutter", "Bouncer"):      ["Loft", "Pull", "Cut"],
    ("Slower", "Yorker"):       ["Flick", "Defend"],
    ("Slower", "Full"):         ["Drive", "Loft", "Flick"],
    ("Slower", "Good Length"):  ["Cut", "Pull", "Flick"],
    ("Slower", "Bouncer"):      ["Pull", "Loft", "Cut"],
}
for (_s1, _s2), _shots in list(FAST_SHOT_GUIDE.items()):
    if _s1 in ("Outswing", "Inswing"):
        MEDIUM_SHOT_GUIDE[(_s1, "Good Length" if _s2 == "Good" else _s2)] = list(_shots)
FAST_SHOT_GUIDE.update(MEDIUM_SHOT_GUIDE)   # views look everything up in FAST_SHOT_GUIDE

FAST_MYSTERY_POOL     = ["Fast", "Swing", "Yorker", "Bouncer", "Good Length", "Full"]
OFF_SPIN_MYSTERY_POOL = ["Off Break", "Doosra", "Carrom Ball", "Arm Ball", "Top Spin"]
LEG_SPIN_MYSTERY_POOL = ["Drift Ball", "Leg Break", "Googly", "Flipper", "Top Spinner", "Slider"]

ORTHODOX_MYSTERY_POOL = ["Arm Ball", "Top Spinner", "Doosra", "Carrom Ball", "Slider"]

MYSTERY_POOL = {
    "Fast":         FAST_MYSTERY_POOL,
    "Medium Pacer": FAST_MYSTERY_POOL,
    "Off Spin":     OFF_SPIN_MYSTERY_POOL,
    "Leg Spin":     LEG_SPIN_MYSTERY_POOL,
    "Orthodox":     ORTHODOX_MYSTERY_POOL,
}

COUNTRY_FLAGS = {
    "India":        "🇮🇳",
    "Australia":    "🇦🇺",
    "England":      "🏴󠁧󠁢󠁥󠁮󠁧󠁿",
    "Pakistan":     "🇵🇰",
    "South Africa": "🇿🇦",
    "New Zealand":  "🇳🇿",
    "West Indies":  "🌴",
    "Bangladesh":   "🇧🇩",
    "Sri Lanka":    "🇱🇰",
    "Afghanistan":  "🇦🇫",
    "Zimbabwe":     "🇿🇼",
    "Ireland":      "🇮🇪",
}

SAMPLE_TEAMS = {
    "India": {
        "name": "India",
        "ovr": 90,
        "chem": 94,
        "players": [
            {"name": "Rohit Sharma",     "country": "India", "ovr": 92, "bat": 95, "bowl": 45, "bowling_type": "Fast",     "role": "Batter",      "card": ""},
            {"name": "Virat Kohli",      "country": "India", "ovr": 94, "bat": 97, "bowl": 40, "bowling_type": None,       "role": "Batter",      "card": ""},
            {"name": "Shubman Gill",     "country": "India", "ovr": 88, "bat": 90, "bowl": 28, "bowling_type": None,       "role": "Batter",      "card": ""},
            {"name": "Suryakumar Yadav", "country": "India", "ovr": 91, "bat": 93, "bowl": 22, "bowling_type": None,       "role": "Batter",      "card": ""},
            {"name": "Rishabh Pant",     "country": "India", "ovr": 88, "bat": 90, "bowl": 15, "bowling_type": None,       "role": "WK",          "card": ""},
            {"name": "Hardik Pandya",    "country": "India", "ovr": 87, "bat": 82, "bowl": 84, "bowling_type": "Fast",     "role": "All-Rounder", "card": ""},
            {"name": "Ravindra Jadeja",  "country": "India", "ovr": 89, "bat": 78, "bowl": 88, "bowling_type": "Off Spin", "role": "All-Rounder", "card": ""},
            {"name": "Kuldeep Yadav",    "country": "India", "ovr": 83, "bat": 38, "bowl": 87, "bowling_type": "Leg Spin", "role": "Bowler",      "card": ""},
            {"name": "Jasprit Bumrah",   "country": "India", "ovr": 92, "bat": 28, "bowl": 96, "bowling_type": "Fast",     "role": "Bowler",      "card": ""},
            {"name": "Mohammed Siraj",   "country": "India", "ovr": 84, "bat": 25, "bowl": 85, "bowling_type": "Fast",     "role": "Bowler",      "card": ""},
            {"name": "Yuzvendra Chahal", "country": "India", "ovr": 82, "bat": 22, "bowl": 84, "bowling_type": "Leg Spin", "role": "Bowler",      "card": ""},
        ],
    },
    "Australia": {
        "name": "Australia",
        "ovr": 89,
        "chem": 91,
        "players": [
            {"name": "David Warner",   "country": "Australia", "ovr": 91, "bat": 93, "bowl": 42, "bowling_type": None,       "role": "Batter",      "card": ""},
            {"name": "Travis Head",    "country": "Australia", "ovr": 89, "bat": 91, "bowl": 50, "bowling_type": "Off Spin", "role": "Batter",      "card": ""},
            {"name": "Steve Smith",    "country": "Australia", "ovr": 92, "bat": 94, "bowl": 55, "bowling_type": "Leg Spin", "role": "Batter",      "card": ""},
            {"name": "Glenn Maxwell",  "country": "Australia", "ovr": 88, "bat": 86, "bowl": 80, "bowling_type": "Off Spin", "role": "All-Rounder", "card": ""},
            {"name": "Matthew Wade",   "country": "Australia", "ovr": 82, "bat": 80, "bowl": 15, "bowling_type": None,       "role": "WK",          "card": ""},
            {"name": "Cameron Green",  "country": "Australia", "ovr": 84, "bat": 80, "bowl": 82, "bowling_type": "Fast",     "role": "All-Rounder", "card": ""},
            {"name": "Pat Cummins",    "country": "Australia", "ovr": 90, "bat": 60, "bowl": 93, "bowling_type": "Fast",     "role": "Bowler",      "card": ""},
            {"name": "Mitchell Starc", "country": "Australia", "ovr": 89, "bat": 42, "bowl": 91, "bowling_type": "Fast",     "role": "Bowler",      "card": ""},
            {"name": "Adam Zampa",     "country": "Australia", "ovr": 84, "bat": 28, "bowl": 85, "bowling_type": "Leg Spin", "role": "Bowler",      "card": ""},
            {"name": "Josh Hazlewood", "country": "Australia", "ovr": 87, "bat": 22, "bowl": 88, "bowling_type": "Fast",     "role": "Bowler",      "card": ""},
            {"name": "Nathan Lyon",    "country": "Australia", "ovr": 84, "bat": 35, "bowl": 85, "bowling_type": "Off Spin", "role": "Bowler",      "card": ""},
        ],
    },
}


def resolve_delivery(button_label: str, bowling_type: str) -> str:
    if button_label == "Mystery":
        pool = MYSTERY_POOL.get(bowling_type, FAST_MYSTERY_POOL)
        return random.choice(pool)
    return DELIVERY_BUTTON_MAP.get(button_label, button_label)


def get_delivery_speed(button_label: str, bowling_type: str | None = None) -> tuple:
    """(min, max) km/h for a delivery. Medium pacers are always 110-135 km/h."""
    if bowling_type == "Medium Pacer":
        return MEDIUM_PACER_SPEED
    return BALL_SPEEDS.get(button_label, (100, 140))


def get_delivery_description(button_label: str, internal: str) -> str:
    if button_label == "Mystery":
        return BALL_DESCRIPTIONS.get(internal, internal.lower())
    return BALL_DESCRIPTIONS.get(button_label, button_label.lower())
