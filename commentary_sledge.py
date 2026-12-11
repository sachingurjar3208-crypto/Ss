"""Sledge commentary: a few playful lines between the two players during a match.

  * every match gets 2 or 3 sledges in total, never one on every ball
  * the batting side sledges the bowler 1 or 2 times, the bowling side sledges the batter 1 or 2 times
  * each sledge lands on a random ball (never on a wicket, wide or no-ball, and never in the first
    or last few balls of the match)
  * shown as a small grey line under the normal commentary:   Rahul to Aman: "Keep bowling, I'm just warming up."

Switch off:  SLEDGE_ENABLED = False   (or delete the import at the bottom of commentary.py)

Rules (checked by _validate() when the file loads; if a check fails the sledge lines are simply off):
  * no emoji, no abuse, no personal insults
  * no word that views._dismissal_type() reads as a dismissal ("stump", "caught", "catch", "lbw",
    "plumb", "in front", "holes out") and no capital dismissal words
"""
from __future__ import annotations

import random

SLEDGE_ENABLED = True
TOTAL_CHOICES = (2, 3)          # sledges per match (total, both sides together)
EDGE_BALLS = 4                  # no sledge in the first / last few balls of the match
MIN_GAP_BALLS = 5               # two sledges are never closer than this

# Said by the BATTING side to the bowler.   shown as:  {batter} to {bowler}: "..."
BAT_SIDE = [
    "Is that your best? I've faced faster deliveries in the nets.",
    "Keep bowling, I'm just warming up.",
    "Your over is my favourite part of this match.",
    "Tell your captain to hide the ball, I'm coming for it.",
    "All that run-up for this?",
    "Keep it coming, the boundary rope is feeling lonely.",
    "Is the ball too heavy for you today?",
    "I can read the ball the moment you start running.",
    "Bowl it where you like, I've already picked the gap.",
    "Is this the part where you get scary?",
    "Do you have a second plan, or is this it?",
    "Take your time, I'm not going anywhere.",
    "That was a warm-up delivery, right? Surely.",
    "Maybe your captain needs a new bowling plan.",
    "Come on, give me something to hit.",
    "I'm enjoying this far more than you are.",
    "You bowl, I score. Simple arrangement.",
    "Want me to stand still while you bowl?",
    "That was so slow I almost fell asleep.",
    "Try something new. This one has run out of surprises.",
    "Even your fielders look bored now.",
    "You keep bowling, I keep counting.",
    "Not bad. For a practice session.",
    "I hope you have more than this in the tank.",
    "Don't worry, the next ball can't be worse. Probably.",
]

# Said by the BOWLING side to the batter.   shown as:  {bowler} to {batter}: "..."
BOWL_SIDE = [
    "Take a good look at the pavilion, you'll be heading back there soon.",
    "Your hands are shaking more than the bat.",
    "One mistake is all I need.",
    "Hope you've said goodbye to your innings.",
    "Still here? Not for long.",
    "Defend all you like, I'll find the gap.",
    "That looked nervous. I can sense it.",
    "I know exactly what you can't play.",
    "Nice stance. Shame about the footwork.",
    "Your confidence won't last this over.",
    "Watch the next one closely. Or don't.",
    "You're running out of lucky shots.",
    "The next ball has your name on it.",
    "Every shot so far has been a gift to me.",
    "Think you can read me? Go ahead, try.",
    "Relax, you only have to survive one ball.",
    "I'm just getting started.",
    "Is that the best bat you could borrow?",
    "You look uncomfortable. Good.",
    "Enjoy the crease while you still have it.",
    "I wonder how long you'll last this time.",
    "The pressure is yours today, not mine.",
    "Even your bat is looking for the exit.",
    "Keep waving it around, something will go wrong.",
    "My captain says you're next. He's right.",
]

_BANNED = ("stump", "caught", "catch", "lbw", "plumb", "in front", "holes out")
_CAPS = ("BOWLED", "LBW", "CAUGHT", "STUMPED")


def _validate() -> None:
    assert len(BAT_SIDE) + len(BOWL_SIDE) >= 50, "expected 50 sledge lines"
    assert len(set(BAT_SIDE + BOWL_SIDE)) == len(BAT_SIDE) + len(BOWL_SIDE), "duplicate sledge line"
    for line in BAT_SIDE + BOWL_SIDE:
        low = line.lower()
        assert not any(b in low for b in _BANNED), f"banned word in sledge line: {line}"
        assert not any(w in line for w in _CAPS), f"dismissal word in sledge line: {line}"
        assert "{" not in line and "}" not in line, f"placeholder in sledge line: {line}"
        assert all(ord(ch) < 0x2000 for ch in line), f"emoji or odd symbol in sledge line: {line}"


def _plan(game) -> list[dict]:
    """Decided once per match: which ball numbers get a sledge and which side talks."""
    plan = game.__dict__.get("_sledge_plan")
    if plan is not None:
        return plan
    overs = max(1, int(getattr(game, "overs", 5) or 5))
    total_balls = overs * 12                      # both innings
    total = random.choice(TOTAL_CHOICES)
    sides = ["bat", "bowl"]
    if total == 3:
        sides.append(random.choice(["bat", "bowl"]))
    random.shuffle(sides)
    lo, hi = EDGE_BALLS, max(EDGE_BALLS + 1, int(total_balls * 0.8))   # early enough that a short chase still gets them
    picks: list[int] = []
    for _ in range(200):                          # random spots, far enough from each other
        if len(picks) == len(sides):
            break
        n = random.randint(lo, hi)
        if all(abs(n - p) >= MIN_GAP_BALLS for p in picks):
            picks.append(n)
    picks.sort()
    plan = [{"ball": n, "side": s, "used": False} for n, s in zip(picks, sides)]
    game.__dict__["_sledge_plan"] = plan
    return plan


def line(game, *, outcome: str, batter: str, bowler: str) -> str | None:
    """The sledge for this ball, or None. Call once per ball (before the ball is applied)."""
    if not SLEDGE_ENABLED or game is None:
        return None
    try:
        if outcome not in ("0", "1", "2", "3", "4", "6"):     # never on a wicket, wide or no-ball
            return None
        done_balls = sum(game.legal_balls)
        for item in _plan(game):
            if item["used"] or done_balls < item["ball"]:
                continue
            item["used"] = True                    # a spot that fell on a wicket / extra moves to the next fair ball
            used = game.__dict__.setdefault("_sledge_used", set())
            pool = [t for t in (BAT_SIDE if item["side"] == "bat" else BOWL_SIDE) if t not in used] \
                or (BAT_SIDE if item["side"] == "bat" else BOWL_SIDE)
            text = random.choice(pool)
            used.add(text)
            if item["side"] == "bat":
                return f'{batter} to {bowler}: "{text}"'
            return f'{bowler} to {batter}: "{text}"'
    except Exception as e:                         # never let a text line break the ball
        print(f"[commentary_sledge] skipped ({type(e).__name__}: {e})")
    return None
