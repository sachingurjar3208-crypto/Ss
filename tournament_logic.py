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

import itertools
import random
import unicodedata
import re
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
SLOTS = [(10, 0), (19, 0)]                 # match times every day (IST, earliest first): 10:00 AM and 7:00 PM
SLOTS_TEXT = "10:00 - 10:30 AM and 7:00 - 7:30 PM IST"      # the same for players (30 minutes to be there)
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

BIG_TABLE = 16       # one table with this many players sends its top 8 to the Quarter-Finals


def group_ok(size: int, k: int) -> bool:
    """A group of `size` players can give everybody exactly k matches."""
    if size < k + 1 or size < 3:
        return False
    return size % 2 == 0 or size == k + 1      # odd group only works as a full round-robin


def plan_format(n: int, k: int) -> tuple[int, int] | None:
    """Best (players_used, group_count) for n joined players and k group matches each.
    Prefers using everybody and more groups; if the numbers don't fit, the last joiners wait out.
    Top 2 of every group go through. A single group sends its top 4 (top 8 from 16 players up); with three groups
    the best 8 of all players go through, whatever their group."""
    for used in range(min(n, MAX_PLAYERS), MIN_PLAYERS - 1, -1):
        for g in (4, 3, 2, 1):
            if used % g:
                continue
            if group_ok(used // g, k):
                return used, g
    return None


def matchdays_for(size: int, k: int) -> int:
    return k if size % 2 == 0 else size


# Tournament id -> players (joined names) the owner wants in one and the same group.
SAME_GROUP = {7: ("LongLiveTheKing", "Navalur Super Kings", "Psycho", "lord")}


def _plain(name: str) -> str:
    return "".join(ch for ch in unicodedata.normalize("NFKC", name or "").casefold() if ch.isalnum())


def same_group_ids(tid: int, names: dict[int, str]) -> list[int]:
    want = {_plain(n) for n in SAME_GROUP.get(tid, ())}
    return [u for u, n in names.items() if _plain(n) in want]


def draw_groups(ids: list[int], g: int, rng: random.Random | None = None, together: list[int] | None = None) -> dict[str, list[int]]:
    """Completely random draw (strong and weak teams can share a group). Players in `together` land in the same,
    randomly chosen group."""
    rng = rng or random.SystemRandom()
    ids = list(ids)
    rng.shuffle(ids)
    size = len(ids) // g
    keep = [i for i in ids if i in set(together or ())][:size]
    if len(keep) > 1:
        rest = [i for i in ids if i not in keep]
        at = rng.randrange(g) * size
        block = keep + rest[at:at + size - len(keep)]
        rng.shuffle(block)
        ids = rest[:at] + block + rest[at + size - len(keep):]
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

def slot_after(ts: float) -> float:
    """The first match time later than ts (10 AM -> 7 PM the same day -> 10 AM the next day ...)."""
    d = datetime.fromtimestamp(ts, IST)
    while True:
        for h, m in SLOTS:
            x = d.replace(hour=h, minute=m, second=0, microsecond=0).timestamp()
            if x > ts:
                return x
        d = (d + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)


FIRST_GAP_HOURS = 2.0      # the draw has to be at least this long before the first matches


def next_slot_after(now_ts: float, min_gap_hours: float = FIRST_GAP_HOURS) -> float:
    """Match time of matchday 1: the first slot at least min_gap_hours after the draw."""
    return slot_after(now_ts + min_gap_hours * 3600 - 1)


def group_slots(first_ts: float, rounds: int) -> list[float]:
    """Match times of matchday 1, 2, 3 ... (two a day)."""
    out = [first_ts]
    while len(out) < rounds:
        out.append(slot_after(out[-1]))
    return out


def next_day_slot(prev_slot_ts: float, now_ts: float, min_gap_hours: float = 3.0) -> float:
    """Match time of the stage after one that was played at prev_slot_ts (at least min_gap_hours from now)."""
    return slot_after(max(prev_slot_ts, now_ts + min_gap_hours * 3600 - 1))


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


def qualify_count(g: int, tid: int = 0, size: int = 0) -> int:
    """How many players of each group (of `size` players) go through."""
    if g == 1 and size >= BIG_TABLE:
        return 8
    return 4 if g == 1 or (g == 2 and tid in TOP4_TOURNAMENTS) else 2


def qualify_text(g: int, tid: int = 0, size: int = 0) -> str:
    if g == 1:
        n = qualify_count(1, tid, size)
        return f"The top {n} of the points table go to the {'Quarter' if n == 8 else 'Semi'}-Finals."
    if g == 3:
        return "The best 8 of all players (points, then NRR, all groups together) go to the Quarter-Finals."
    return f"Top {qualify_count(g, tid)} of each group go to the knockouts."


def overall_top(tables: list[tuple[str, list[dict]]], count: int = 8) -> list[int]:
    """The best `count` players of all groups together (points, NRR, wins), best first."""
    rows = [r for _, rs in tables for r in rs]
    rows.sort(key=lambda r: (r["disq"], -r["pts"], -r["nrr"], -r["w"], r["id"]))
    return [r["id"] for r in rows[:count]]


def three_group_quarters(tables: list[tuple[str, list[dict]]]) -> tuple[list[tuple[int, int]], list[int]]:
    """Three groups: (the four Quarter-Finals, the eight players best first). 1 v 8, 4 v 5, 2 v 7, 3 v 6, changed
    only as much as needed so that group-mates don't meet."""
    s = overall_top(tables)
    grp = {r["id"]: g for g, rs in tables for r in rs}
    high, want = [s[0], s[3], s[1], s[2]], [s[7], s[4], s[6], s[5]]
    low = min(itertools.permutations(want), key=lambda o: (sum(grp[a] == grp[b] for a, b in zip(high, o)),
                                                           sum(abs(s.index(a) - s.index(b)) for a, b in zip(o, want))))
    return list(zip(high, low)), s


def qualifiers(rows: list[dict], count: int) -> list[int]:
    """Top `count` ids; players who were disqualified (2 no-shows) can't qualify unless there is no one else."""
    clean = [r["id"] for r in rows if not r["disq"]]
    rest = [r["id"] for r in rows if r["disq"]]
    return (clean + rest)[:count]


# ── knockouts ────────────────────────────────────────────────────────────────

def knockout_stage_name(g: int, pairs: int = 0) -> str:
    return "QF" if g in (3, 4) or pairs == 4 else "SF"


def knockout_pairs(g: int, quals: dict[str, list[int]]) -> list[tuple[int, int]]:
    """First knockout stage. quals = {group name: [1st, 2nd]} (one group: {"Thor": [1st,2nd,3rd,4th]}).
    Winner of a group meets the runner-up of ANOTHER group, so nobody meets a group-mate early."""
    names = list(quals)
    if g == 1:
        q = quals[names[0]]
        if len(q) >= 8:                          # one big table: 1 v 8, 4 v 5, 2 v 7, 3 v 6
            return [(q[0], q[7]), (q[3], q[4]), (q[1], q[6]), (q[2], q[5])]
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
