"""Test match data: the two fixed teams, rules, rewards, sledge lines and GIF names.

Change ratings, rewards or rules here; nothing else needs to move.
Bowling types use the bot's own names (Fast, Medium Pacer, Off Spin, Leg Spin, Orthodox).
"""
from __future__ import annotations

# ── Teams ────────────────────────────────────────────────────────────────────
# key, name, role, bat, bowl, ovr, bowling type (None = never bowls)
def _p(key, name, role, bat, bowl, ovr, btype):
    return {"key": key, "name": name, "role": role, "bat": bat, "bowl": bowl, "ovr": ovr, "bowling_type": btype}


TEAMS = {
    "india": {
        "name": "India", "short": "IND", "captain": "gill", "keeper": "pant",
        "players": [
            _p("jaiswal", "Yashasvi Jaiswal", "Batter", 94, 40, 94, "Leg Spin"),
            _p("rahul", "KL Rahul", "Batter", 94, 30, 94, None),
            _p("padikkal", "Devdutt Padikkal", "Batter", 82, 30, 82, "Off Spin"),
            _p("gill", "Shubman Gill", "Batter", 90, 30, 90, None),
            _p("pant", "Rishabh Pant", "Wicketkeeper", 89, 25, 89, None),
            _p("sundar", "Washington Sundar", "All-rounder", 82, 85, 84, "Off Spin"),
            _p("jurel", "Dhruv Jurel", "Batter", 89, 25, 89, None),
            _p("akashdeep", "Akash Deep", "Bowler", 60, 79, 79, "Fast"),
            _p("kamboj", "Anshul Kamboj", "All-rounder", 65, 78, 78, "Medium Pacer"),
            _p("bumrah", "Jasprit Bumrah", "Bowler", 56, 99, 99, "Fast"),
            _p("brar", "Gurnoor Brar", "Bowler", 55, 76, 76, "Fast"),
        ],
        "impact": [
            _p("jadeja", "Ravindra Jadeja", "All-rounder", 93, 96, 95, "Orthodox"),
            _p("siraj", "Mohammed Siraj", "Bowler", 55, 93, 93, "Fast"),
        ],
    },
    "australia": {
        "name": "Australia", "short": "AUS", "captain": "cummins", "keeper": "carey",
        "players": [
            _p("head", "Travis Head", "Batter", 89, 45, 89, "Off Spin"),
            _p("renshaw", "Matt Renshaw", "Batter", 82, 40, 82, "Off Spin"),
            _p("clayton", "Jack Clayton", "Batter", 80, 30, 80, None),
            _p("smith", "Steven Smith", "Batter", 99, 45, 99, "Leg Spin"),
            _p("green", "Cameron Green", "All-rounder", 90, 86, 90, "Fast"),
            _p("inglis", "Josh Inglis", "Batter", 85, 25, 85, None),
            _p("carey", "Alex Carey", "Wicketkeeper", 82, 25, 82, None),
            _p("cummins", "Pat Cummins", "Bowler", 65, 96, 96, "Fast"),
            _p("starc", "Mitchell Starc", "Bowler", 68, 99, 99, "Fast"),
            _p("rocchiccioli", "Corey Rocchiccioli", "Bowler", 55, 78, 78, "Off Spin"),
            _p("boland", "Scott Boland", "Bowler", 52, 94, 94, "Fast"),
        ],
        "impact": [
            _p("hazlewood", "Josh Hazlewood", "Bowler", 60, 96, 96, "Fast"),
            _p("neser", "Michael Neser", "All-rounder", 73, 92, 86, "Fast"),
        ],
    },
}
TEAM_ALIASES = {"india": "india", "ind": "india", "australia": "australia", "aus": "australia", "aussie": "australia"}


def all_players() -> dict[str, dict]:
    out = {}
    for tk, t in TEAMS.items():
        for p in t["players"] + t["impact"]:
            out[p["key"]] = dict(p, team=tk)
    return out


PLAYERS = all_players()

# ── Rules ────────────────────────────────────────────────────────────────────
DAYS = 5
OVERS_PER_DAY = 40
LUNCH_AFTER, TEA_AFTER = 13, 26        # overs into the day
FOLLOW_ON_LEAD = 150
NEW_BALL_OVERS = 80                    # per innings
NEW_BALL_BOOST_OVERS = 10              # pace gets a lift for this many overs after it
IMPACT_USES = 2                        # per team, whole Test
MIN_MATCHES_TO_PLAY = 50               # normal matches a player must have played first
WICKET_DAMP = 0.62                     # share of engine wickets turned into a play-and-miss (Test tempo)
BOUNDARY_DAMP = 0.35                   # share of fours/sixes cut off in the deep (a 4 -> 1-2, a 6 -> 4)
EXTRA_DAMP = 0.50                      # share of wides / no-balls turned into dots
PAUSE_AFTER_SECONDS = 600              # nobody presses for 10 min -> match pauses
FORFEIT_AFTER_SECONDS = 24 * 3600      # a ready call left unanswered this long -> forfeit
ABANDON_AFTER_SECONDS = 72 * 3600      # nobody comes back at all -> abandoned, no rewards
AUTO_BALL_DELAY = 1.3                  # seconds between balls in Auto Over

# Pitch by day: (pace bonus, spin bonus) added to the bowler's rating
PITCH = {1: (3, -3), 2: (1, 0), 3: (0, 2), 4: (-2, 4), 5: (-3, 6)}
PITCH_TEXT = {1: "Fresh pitch, the new ball will swing.", 2: "Good batting day.",
              3: "The pitch is starting to turn.", 4: "Cracks are opening up, spinners are in the game.",
              5: "Fifth-day pitch. Every ball is a test."}

# ── Rewards ──────────────────────────────────────────────────────────────────
REWARD_WIN = {"packs": {"legendary": 5}, "vouchers": 15}
REWARD_DRAW = {"packs": {"legendary": 2}, "vouchers": 3}
REWARD_FORFEIT_HALF = {"packs": {"legendary": 2}, "vouchers": 7}
REWARD_WEEK_SECONDS = 7 * 24 * 3600    # one rewarded Test per player per week, one per pair per week

# ── GIFs ─────────────────────────────────────────────────────────────────────
# Put the files in test_gifs/ with these names. A missing file = text only.
# Per team (india_..., australia_...):
TEAM_GIFS = ("sledge_bowling", "sledge_keeping", "sledge_fielding", "sledge_batting", "reply", "sendoff",
             "batting_intro", "bowling_intro", "injury", "impact")
# Shared:
COMMON_GIFS = ("day_start", "lunch_tea", "stumps", "declared", "drawn", "victory")
SLEDGE_GIF_EVERY = 3                   # every 3rd sledge gets its GIF (reply / send-off always do)

# ── Sledging ─────────────────────────────────────────────────────────────────
SLEDGE_GAP_OVERS = (4, 5)              # one sledge every 4-5 overs, at random
UMPIRE_WARNING_AT = 7                  # sledges by one side in one day before the umpire steps in
SLEDGE_WINDOW_BALLS = 3                # a reply / send-off must come within this many balls

# Words that are spoken by a role, never put in a real player's mouth.
SLEDGES = {
    "sledge_bowling": [
        "Defend all you like. I'll still get you before Tea.",
        "That's a lovely leave. Want to try it for another session?",
        "Nice and patient. Let's see how patient you are after twenty more.",
        "Every ball in the same spot. Your move.",
        "You can't leave them all day, mate.",
        "That one kissed the edge of your confidence.",
        "I'm going to bowl here until you get bored.",
        "Are you batting or just waiting for the new ball?",
        "Go on, have a swing. I dare you.",
        "Nothing to drive here. Nothing at all.",
        "Bit of movement there. Feel that?",
        "I've got all day. Have you?",
        "Big score yesterday. Different day today.",
        "One more like that and you're on your way.",
        "You looked comfortable an over ago. Not now.",
        "Keep blocking. The scoreboard isn't moving.",
    ],
    "sledge_keeping": [
        "Pads, pads, pads. Ever heard of a bat?",
        "Twenty dots in a row. Someone's nervous.",
        "He's not going anywhere, boys. Just keep it tight.",
        "Watch the feet. They've stopped moving.",
        "Squeezing the handle a bit hard there?",
        "Keep it coming, this one's thinking too much.",
        "Lovely shape. Shame about the shot.",
        "He's looking at the scoreboard again.",
        "Right on the money. He's got nothing.",
        "Easy, easy. He'll give us one soon.",
        "That's three swings and three misses.",
        "Don't worry mate, it's only a Test match.",
        "Bowled, bowler. He's all over the place.",
        "Big gap behind you. Go on, try it.",
        "Same ball again. He hasn't worked it out.",
        "He wants a single so badly.",
    ],
    "sledge_fielding": [
        "Another hour of this? Sure, we've got all day.",
        "Get him on strike, he's the nervous one.",
        "That one was in the air for a long time.",
        "Plenty of fielders in front of you. Keep trying.",
        "Fourth slip is waiting. Don't keep him waiting.",
        "He hasn't hit one off the middle all morning.",
        "Bring the field in, he's not going to score.",
        "Quiet out here. Must be the pressure.",
        "Let's see you hit it past me.",
        "Shall we get a chair for him? He's staying a while.",
        "That's the edge we want. Next time.",
        "He's playing for a draw on day one.",
        "Short leg is close enough to hear him breathe.",
        "Hands are going hard. Here it comes.",
        "That would have carried. One more.",
        "Big partnership. Feels like one of you is due.",
    ],
    "sledge_batting": [
        "Is that your stock ball? Bring the next one.",
        "Keep it there. I'll keep putting it away.",
        "Your field looks tired. So do you.",
        "All that run-up for this?",
        "Maybe ask for a new ball. This one's mine.",
        "Fine leg is getting a lot of exercise today.",
        "I've seen quicker at net practice.",
        "Going to need a new plan, captain.",
        "Another bouncer? Sure, I like those.",
        "You bowl, I'll count the boundaries.",
        "Thanks for the width.",
        "Is that the spinner? I thought it was a drinks break.",
        "That one is still travelling.",
        "Keep talking. The scoreboard is talking louder.",
        "Long day for you, huh?",
        "You'll be bowling to me after Tea too.",
    ],
    "reply": [
        "That's the answer. Straight back over his head!",
        "He heard every word, and that is his reply.",
        "Talk all you want. That one is going for four.",
        "Silenced. That went to the rope in a flash.",
        "Message delivered, straight down the ground.",
        "The batter answers back, and how!",
        "So much for the chat. That's a boundary.",
        "Words from the field, runs from the bat.",
    ],
    "sendoff": [
        "Talked the talk, walked the walk. Off you go.",
        "He promised it, and he delivered it.",
        "The send-off says it all. Big moment.",
        "All that chat, and the bowler gets the last word.",
        "He called it a ball ago. Wicket!",
        "That's how you finish a conversation.",
        "Pressure built, pressure paid. Gone!",
        "The bowler points to the pavilion. That's out.",
    ],
    "day5": [
        "Fifth day pitch, mate. Every ball's a lottery now.",
        "Two sessions to survive. Feels long, doesn't it?",
        "Rough outside off. You can hear it calling.",
        "One wicket and the whole thing opens up.",
        "Footmarks everywhere. Good luck with this one.",
        "Last day, tired legs, turning ball.",
    ],
}
UMPIRE_WARNING_LINES = [
    "The umpire walks over for a quiet word. That's enough chat for now.",
    "Umpire steps in between them. Play on, gentlemen.",
    "Final warning from the umpire. Keep it about cricket.",
]
ROLE_LABEL = {"sledge_bowling": "bowler", "sledge_keeping": "keeper", "sledge_fielding": "slip",
              "sledge_batting": "batter", "day5": "fielder"}
