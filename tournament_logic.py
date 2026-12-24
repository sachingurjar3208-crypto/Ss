"""Tournament logic with NO Discord and NO database (so it can be tested on its own).

  parse_deadline("3d")          -> seconds
  plan_format(n, k)             -> (players_used, group_count)  or None
  draw_groups(ids, g, rng)      -> {"Thor": [ids], "Loki": [ids]}
  group_rounds(ids, k)          -> list of rounds, each round = [(a, b), ...]
  standings(ids, results)       -> sorted table rows (points, NRR ...)
  knockout_pairs(g, qualifiers) -> first knockout stage pairs

Group stage rule: every player plays exactly `k` group matches, never the same opponent twice,
and (in a group with an even number of players) one match on EVERY matchday, so nobody waits.
"""
from __future__ import annotations

import random
import re
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
SLOT_HOUR, SLOT_MINUTE = 19, 0             # every match day opens at 7:00 PM IST
GROUP_NAMES = ["Thor", "Loki", "Odin", "Freya"]
MIN_PLAYERS, MAX_PLAYERS = 4, 32
MAX_GROUP_MATCHES = 10

WIN_POINTS, TIE_POINTS = 2, 1


# ── input ────────────────────────────────────────────────────────────────────

def parse_deadline(text: str) -> int | None:
    """'3d' / '12h' / '90m' / '1d12h' -> seconds (None if it can't be read)."""
    text = (text or "").strip().lower().replace(" ", "")
    if not text:
        return None
    total, pos = 0, 0
    for m in re.finditer(r"(\d+)([dhm])", text):
        if m.start() != pos:
            return None
        n = int(m.group(1))
        total += n * {"d": 86400, "h": 3600, "m": 60}[m.group(2)]
        pos = m.end()
    if pos != len(text) or total <= 0:
        return None
    return total


# ── format ───────────────────────────────────────────────────────────────────

def group_ok(size: int, k: int) -> bool:
    """A group of `size` players can give everybody exactly k matches."""
    if size < k + 1 or size < 3:
        return False
    return size % 2 == 0 or size == k + 1      # odd group only works as a full round-robin


def plan_format(n: int, k: int) -> tuple[int, int] | None:
    """Best (players_used, group_count) for n joined players and k group matches each.
    Prefers using everybody and more groups; if the numbers don't fit, the last joiners wait out.
    Top 2 of every group go through (a single group sends its top 4)."""
    for used in range(min(n, MAX_PLAYERS), MIN_PLAYERS - 1, -1):
        for g in (4, 2, 1):
            if used % g:
                continue
            if group_ok(used // g, k):
                return used, g
    return None


def matchdays_for(size: int, k: int) -> int:
    return k if size % 2 == 0 else size


def draw_groups(ids: list[int], g: int, rng: random.Random | None = None) -> dict[str, list[int]]:
    """Completely random draw (strong and weak teams can share a group)."""
    rng = rng or random.SystemRandom()
    ids = list(ids)
    rng.shuffle(ids)
    size = len(ids) // g
    return {GROUP_NAMES[i]: ids[i * size:(i + 1) * size] for i in range(g)}


def group_rounds(ids: list[int], k: int) -> list[list[tuple[int, int]]]:
    """Circle-method round robin, first rounds only. Even group: k rounds, everyone plays every round.
    Odd group (size == k+1): all `size` rounds, everyone rests exactly once."""
    players = list(ids)
    if len(players) % 2:
        players.append(None)
    n = len(players)
    rounds: list[list[tuple[int, int]]] = []
    arr = players[:]
    for _ in range(n - 1):
        pairs = []
        for i in range(n // 2):
            a, b = arr[i], arr[n - 1 - i]
            if a is not None and b is not None:
                pairs.append((a, b) if len(rounds) % 2 == 0 else (b, a))
        rounds.append(pairs)
        arr = [arr[0]] + [arr[-1]] + arr[1:-1]
    return rounds[:matchdays_for(len(ids), k)]


# ── time ─────────────────────────────────────────────────────────────────────

def slot_ts_for(day: datetime) -> float:
    """Unix time of 7:15 PM IST on the given date."""
    d = day.astimezone(IST)
    return d.replace(hour=SLOT_HOUR, minute=SLOT_MINUTE, second=0, microsecond=0).timestamp()


SAME_DAY_GAP_HOURS = 2.0   # draw at least 2 hours before 7:00 PM (i.e. by 5 PM) -> first matches the SAME evening


def next_slot_after(now_ts: float, min_gap_hours: float = 3.0, same_day_gap_hours: float | None = SAME_DAY_GAP_HOURS) -> float:
    """First match day after the draw: today 7:00 PM IST if it is at least same_day_gap_hours away,
    else the next 7:00 PM on a later day that is at least min_gap_hours away."""
    now = datetime.fromtimestamp(now_ts, IST)
    if same_day_gap_hours is not None:
        today = slot_ts_for(now)
        if today - now_ts >= same_day_gap_hours * 3600:
            return today
    day = now + timedelta(days=1)
    ts = slot_ts_for(day)
    while ts - now_ts < min_gap_hours * 3600:
        day += timedelta(days=1)
        ts = slot_ts_for(day)
    return ts


def next_day_slot(prev_slot_ts: float, now_ts: float, min_gap_hours: float = 3.0) -> float:
    """Slot for the stage after one that was played at prev_slot_ts."""
    ts = slot_ts_for(datetime.fromtimestamp(prev_slot_ts, IST) + timedelta(days=1))
    while ts - now_ts < min_gap_hours * 3600:
        ts = slot_ts_for(datetime.fromtimestamp(ts, IST) + timedelta(days=1))
    return ts


# ── standings ────────────────────────────────────────────────────────────────

def standings(ids: list[int], results: list[dict], disq: set[int] | None = None) -> list[dict]:
    """results: finished GROUP matches
        {p1, p2, winner (id or None for a tie), walkover (bool), double_loss (bool),
         p1_runs, p1_balls, p2_runs, p2_balls}
    Walkovers give points but never touch NRR. Sorted: points, NRR, wins."""
    disq = disq or set()
    t = {i: {"id": i, "p": 0, "w": 0, "l": 0, "t": 0, "pts": 0,
             "rf": 0, "bf": 0, "ra": 0, "ba": 0, "disq": i in disq} for i in ids}
    for r in results:
        a, b = r["p1"], r["p2"]
        if a not in t or b not in t:
            continue
        for who in (a, b):
            t[who]["p"] += 1
        win = r.get("winner")
        if r.get("double_loss"):                 # nobody turned up: both lose, no points
            for who in (a, b):
                t[who]["l"] += 1
            continue
        if win is None:
            for who in (a, b):
                t[who]["t"] += 1
                t[who]["pts"] += TIE_POINTS
        else:
            lose = b if win == a else a
            t[win]["w"] += 1
            t[win]["pts"] += WIN_POINTS
            t[lose]["l"] += 1
        if not r.get("walkover") and r.get("p1_balls") and r.get("p2_balls"):
            t[a]["rf"] += r["p1_runs"]; t[a]["bf"] += r["p1_balls"]
            t[a]["ra"] += r["p2_runs"]; t[a]["ba"] += r["p2_balls"]
            t[b]["rf"] += r["p2_runs"]; t[b]["bf"] += r["p2_balls"]
            t[b]["ra"] += r["p1_runs"]; t[b]["ba"] += r["p1_balls"]
    rows = list(t.values())
    for row in rows:
        f = (row["rf"] / (row["bf"] / 6)) if row["bf"] else 0.0
        a = (row["ra"] / (row["ba"] / 6)) if row["ba"] else 0.0
        row["nrr"] = round(f - a, 3)
    rows.sort(key=lambda r: (-r["pts"], -r["nrr"], -r["w"], r["id"]))
    return rows


# Tournaments (by id) where two groups send their top 4 to Quarter-Finals instead of top 2 to Semi-Finals.
TOP4_TOURNAMENTS = {5}


def qualify_count(g: int, tid: int = 0) -> int:
    """How many players of each group go through."""
    return 4 if g == 1 or (g == 2 and tid in TOP4_TOURNAMENTS) else 2


def qualifiers(rows: list[dict], count: int) -> list[int]:
    """Top `count` ids; players who were disqualified (2 no-shows) can't qualify unless there is no one else."""
    clean = [r["id"] for r in rows if not r["disq"]]
    rest = [r["id"] for r in rows if r["disq"]]
    return (clean + rest)[:count]


# ── knockouts ────────────────────────────────────────────────────────────────

def knockout_stage_name(g: int, pairs: int = 0) -> str:
    return "QF" if g == 4 or pairs == 4 else "SF"


def knockout_pairs(g: int, quals: dict[str, list[int]]) -> list[tuple[int, int]]:
    """First knockout stage. quals = {group name: [1st, 2nd]} (one group: {"Thor": [1st,2nd,3rd,4th]}).
    Winner of a group meets the runner-up of ANOTHER group, so nobody meets a group-mate early."""
    names = list(quals)
    if g == 1:
        q = quals[names[0]]
        return [(q[0], q[3]), (q[1], q[2])]
    if g == 2:
        a, b = quals[names[0]], quals[names[1]]
        if len(a) >= 4 and len(b) >= 4:          # top 4 of both groups: Quarter-Finals
            return [(a[0], b[3]), (b[1], a[2]), (b[0], a[3]), (a[1], b[2])]
        return [(a[0], b[1]), (b[0], a[1])]
    a, b, c, d = (quals[n] for n in names[:4])
    return [(a[0], b[1]), (c[0], d[1]), (b[0], a[1]), (d[0], c[1])]


def next_round_pairs(winners: list[int]) -> list[tuple[int, int]]:
    """Winners of bracket slots 0,1,2,3.. meet in order: (0 v 1), (2 v 3)."""
    return [(winners[i], winners[i + 1]) for i in range(0, len(winners) - 1, 2)]
