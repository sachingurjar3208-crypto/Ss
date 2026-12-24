"""Which picture comes after an over? Keeps a small log of every ball and picks the most interesting picture.

views.py calls
    note(game, ...)          every ball, just before the score is updated
    undo_wicket(game, nb)    a review turned an OUT into not out
    over_picture(game)       at the end of an over  -> BytesIO or None
    hattrick_picture(game)   after a wicket, when the bowler is on a hat-trick -> BytesIO or None
    turning_picture(game)    after the match, when one over changed it -> BytesIO or None
The pictures themselves are drawn in match_cards.py.

Order: something special happened (two wickets, fifty, big over, last over ...) -> that picture.
Nothing special -> the pictures take turns, and the same one never comes twice in a row.
"""
from __future__ import annotations

import random
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops

import match_cards

PACE = ("Fast", "Medium Pacer")
LENGTH = {"Bouncer": "Short", "Good": "Good length", "Good Length": "Good length", "Full": "Full", "Yorker": "Yorker"}
MOVE_NAME = {"Outswing": "Swing away", "Inswing": "Swing in", "Slow": "Slower ball", "Slower": "Slower ball", "Cutter": "Cutter"}
SHOT_SIDE = {"Cut": "Off Side", "Reverse-Sweep": "Off Side", "Pull": "Leg Side", "Sweep": "Leg Side", "Flick": "Leg Side",
             "Drive": "Straight", "Lofted": "Straight", "Scoop": "Behind"}
BIG_OVER = 18            # runs in one over
BIG_SIX = 92             # metres


# ── the log ──────────────────────────────────────────────────────────────────

def _log(game) -> list[dict]:
    return game.__dict__.setdefault("ball_log", [])


def note(game, *, batter: str, bowler: str, outcome: str, stage1: str = "", button: str = "", btype: str = "",
         speed: float = 0.0, shot: str = "", direction: str | None = None, how: str = "", bat_rating: int = 80) -> None:
    """One ball, before add_runs() / add_wicket(). Never breaks the match."""
    try:
        log = _log(game)
        so = bool(game.__dict__.get("so_active"))
        inn = game.innings
        if inn == 2 and not so and not game.__dict__.get("_win_points"):
            from moments import chase_win_probability
            p = chase_win_probability(game)
            game.__dict__["_win_points"] = [0.5 if p is None else float(p)]
        off = int(outcome) if outcome.isdigit() else (1 if outcome == "NB+1" else 0)
        metres = 0
        if outcome == "6":
            metres = int(min(112, max(68, random.gauss(78 + (min(105, bat_rating) - 75) * 0.35, 8))))
        log.append({
            "inn": inn, "so": so, "over": game.current_legal_balls // 6, "ball": game.current_over_balls + 1,
            "bat": batter, "bowl": bowler, "out": outcome, "off": off,
            "runs": off + (1 if outcome in ("Wd", "NB", "NB+1") else 0),
            "pace": btype in PACE, "len": LENGTH.get(button) if btype in PACE else None,
            "name": MOVE_NAME.get(stage1) or LENGTH.get(button) or button, "speed": float(speed or 0),
            "side": direction or SHOT_SIDE.get(shot, "Straight"), "how": how, "metres": metres, "id": len(log) + 1,
        })
    except Exception as e:
        print(f"[match show] ball not noted: {type(e).__name__}: {e}")


def undo_wicket(game, no_ball: bool = False) -> None:
    """The review was right: that ball was a dot, or a no-ball."""
    try:
        for b in reversed(_log(game)):
            if b["out"] == "W":
                b["out"], b["how"] = ("NB", "") if no_ball else ("0", "")
                b["runs"] = 1 if no_ball else 0
                return
    except Exception as e:
        print(f"[match show] undo skipped: {type(e).__name__}: {e}")


# ── reading the log ──────────────────────────────────────────────────────────

LEGAL = lambda b: b["out"] not in ("Wd", "NB", "NB+1")
FACED = lambda b: b["out"] != "Wd"


def _inn(game, inn=None):
    inn = inn or game.innings
    return [b for b in _log(game) if b["inn"] == inn and not b["so"]]


def _overs(balls) -> list[tuple[int, int]]:
    out: dict[int, list[int]] = {}
    for b in balls:
        o = out.setdefault(b["over"], [0, 0])
        o[0] += b["runs"]
        o[1] += b["out"] == "W"
    return [tuple(out.get(i, (0, 0))) for i in range(max(out, default=-1) + 1)]


def _totals(overs):
    r = w = 0
    out = []
    for a, b in overs:
        r, w = r + a, w + b
        out.append((r, w))
    return out


def _bat(balls, name):
    q = [b for b in balls if b["bat"] == name and FACED(b)]
    return {"runs": sum(b["off"] for b in q), "balls": len(q), "fours": sum(b["out"] == "4" for b in q),
            "sixes": sum(b["out"] == "6" for b in q), "dots": sum(b["out"] in ("0", "W") for b in q), "q": q}


def _bowl(balls, name):
    q = [b for b in balls if b["bowl"] == name]
    legal = sum(LEGAL(b) for b in q)
    per: dict[int, list] = {}
    for b in q:
        per.setdefault(b["over"], []).append(b)
    maidens = sum(1 for v in per.values() if sum(LEGAL(b) for b in v) == 6 and sum(b["runs"] for b in v) == 0)
    return {"runs": sum(b["runs"] for b in q), "wickets": sum(b["out"] == "W" for b in q), "balls": legal,
            "dots": sum(b["out"] in ("0", "W") for b in q), "maidens": maidens, "spell": f"{legal // 6}.{legal % 6}", "q": q}


def _pair_runs(balls, a, b):
    """The stand since the last wicket: [(name, runs, balls), ...]."""
    last = max((i for i, x in enumerate(balls) if x["out"] == "W"), default=-1)
    q = balls[last + 1:]
    rows = []
    for n in (a, b):
        z = [x for x in q if x["bat"] == n and FACED(x)]
        rows.append((n, sum(x["off"] for x in z), len(z)))
    return sum(x["runs"] for x in q), sum(LEGAL(x) for x in q), rows


@lru_cache(maxsize=40)
def _cut(path: str, stamp: float):
    """A card's photo without its background, ready to stand in a scene. None = not a real cut-out."""
    im = Image.open(path).convert("RGBA")
    im.thumbnail((1400, 1400), Image.LANCZOS)
    box = im.getchannel("A").point(lambda v: 255 if v >= 60 else 0).getbbox()
    if not box or box[2] - box[0] < 120 or box[3] - box[1] < 160:
        return None
    im = im.crop(box)
    im.thumbnail((1000, 1000), Image.LANCZOS)
    a = im.getchannel("A")
    solid = sum(a.histogram()[128:]) / (im.width * im.height)
    if solid > 0.93:                                       # a full picture, not a player on his own
        return None
    # the photo itself was cut off at the top or a side: let that edge fade instead of a hard line
    soft = a.copy()
    for side in ("left", "right", "top"):
        line = {"left": (2, 0, 3, im.height), "right": (im.width - 3, 0, im.width - 2, im.height), "top": (0, 2, im.width, 3)}[side]
        h = a.crop(line).histogram()
        if sum(h[128:]) / max(1, sum(h)) > 0.06:
            n = 34
            ramp = Image.new("L", (n, 1))
            for i in range(n):
                ramp.putpixel((i, 0), int(255 * i / n))
            m = Image.new("L", im.size, 255)
            if side == "left":
                m.paste(ramp.resize((n, im.height)), (0, 0))
            elif side == "right":
                m.paste(ramp.transpose(Image.FLIP_LEFT_RIGHT).resize((n, im.height)), (im.width - n, 0))
            else:
                m.paste(ramp.rotate(-90, expand=True).resize((im.width, n)), (0, 0))
            soft = ImageChops.multiply(soft, m)
    im.putalpha(soft)
    return im


def _photo(row):
    """("cut", photo) / ("card", card picture) / None for one card."""
    import card_cache
    import card_db
    keys = row.keys()
    try:
        link = str(row["foreground_link"] or "") if "foreground_link" in keys else ""
        if link and not card_db.is_mannequin(row):
            if link.startswith("local:"):
                path = Path(__file__).parent / link[6:]
            else:
                import card_image
                path = card_image._foreground_file(link)
            if path.exists():
                im = _cut(str(path), path.stat().st_mtime)
                if im is not None:
                    return "cut", im
    except Exception as e:
        print(f"[match show] photo skipped: {type(e).__name__}: {e}")
    path = row["image_path"] if "image_path" in keys else None
    pic = card_cache.load_rgba(path) if path else None
    return ("card", pic) if pic is not None else None


def _pics(names) -> dict:
    """{name: ("cut", photo) / ("card", picture) / None}"""
    out = {n: None for n in names if n}
    try:
        import card_db
        rows = card_db.get_cards(list(out))
        for n in out:
            row = rows.get(n.strip().lower())
            out[n] = _photo(row) if row is not None else None
    except Exception as e:
        print(f"[match show] cards skipped: {type(e).__name__}: {e}")
    return out


def _name(p) -> str:
    if not p:
        return ""
    return str(p.get("name", "")) if isinstance(p, dict) else str(getattr(p, "name", p))


def _teams(game):
    return str(game.get_batting_team().get("name", "Batting")), str(game.get_bowling_team().get("name", "Bowling"))


def _head(game) -> dict:
    theme = None
    try:
        import match_theme
        theme = match_theme.theme_for(game)
    except Exception:
        pass
    return {"team": _teams(game)[0], "score": f"{game.current_runs}/{game.current_wickets}", "overs": game.overs_str(), "theme": theme}


def _runs_word(n):
    return f"{n} run" if n == 1 else f"{n} runs"


# ── every picture's data. Each returns (kind, data) or None when there is nothing to show ────────────

class Over:
    """Everything about the match right after an over."""

    def __init__(self, game):
        self.g, self.balls = game, _inn(game)
        self.no = game.current_legal_balls // 6                       # overs done
        self.last = [b for b in self.balls if b["over"] == self.no - 1]
        self.overs = _overs(self.balls)
        self.bowler = self.last[-1]["bowl"] if self.last else (getattr(game, "last_over_bowler", None) or "")
        self.a, self.b = _name(game.striker), _name(game.non_striker)
        self.at = [n for n in (self.a, self.b) if n]
        self.team, self.other = _teams(game)
        self.total = int(game.overs)
        self.over_runs = sum(b["runs"] for b in self.last)
        self.left = max(0, self.total * 6 - game.current_legal_balls)
        self.need = max(0, (game.target() or 0) - game.current_runs) if game.innings == 2 else None

    def before(self, name):
        return _bat([b for b in self.balls if b["over"] < self.no - 1], name)["runs"]

    # special moments
    def m_need(self):
        if self.need and 0 < self.left <= 6:
            return self.need_data("Last over")

    def m_bowler(self):
        q = _bowl(self.last, self.bowler)
        kicker = None
        if q["wickets"] >= 2:
            kicker = f"{q['wickets']} wickets in the over"
        elif q["maidens"]:
            kicker = "Wicket maiden" if q["wickets"] else "Maiden over"
        return self.bowler_data(kicker) if kicker else None

    def m_batter(self):
        for n in self.at:
            now, was = _bat(self.balls, n)["runs"], self.before(n)
            for mark, t in ((150, "150 up"), (100, "Hundred up"), (50, "Fifty up")):
                if was < mark <= now:
                    return self.batter_data(n, t)
        for n in self.at:
            now = _bat(self.balls, n)["runs"]
            for mark, t in ((100, "a hundred"), (50, "fifty")):
                if mark - 5 <= now < mark:
                    return self.batter_data(n, f"{_runs_word(mark - now)} from {t}")

    def m_big(self):
        if self.over_runs >= BIG_OVER:
            top = max({b["bat"] for b in self.last}, key=lambda n: _bat(self.last, n)["runs"])
            if top in self.at:
                return self.batter_data(top, f"{self.over_runs} off the over")

    def m_stand(self):
        run, _, _ = _pair_runs(self.balls, self.a, self.b)
        before = [b for b in self.balls if b["over"] < self.no - 1]
        was = 0 if any(b["out"] == "W" for b in self.last) else _pair_runs(before, self.a, self.b)[0]
        marks = (30, 50, 100, 150) if self.total <= 10 else (50, 100, 150)
        return self.stand_data() if any(was < m <= run for m in marks) else None

    def m_six(self):
        big = [b for b in self.last if b["metres"] >= BIG_SIX]
        if big:
            b = max(big, key=lambda x: x["metres"])
            if b["metres"] == max(x["metres"] for x in _log(self.g) if not x["so"]):
                return "six", {"metres": b["metres"], "name": b["bat"], "bowler": b["bowl"], "over": b["over"] + 1, "cards": [b["bat"]]}

    def star(self):
        """Who stands next to the plain scoreboard: the bowler after a wicket, else the batter of the over."""
        if any(b["out"] == "W" for b in self.last) or not self.at:
            return self.bowler
        return max(self.at, key=lambda n: (_bat(self.last, n)["runs"], _bat(self.balls, n)["runs"]))

    def top(self, balls=None):
        """Best batter of an innings (this one: he must still be in, if anybody is)."""
        q = self.balls if balls is None else balls
        names = (self.at if balls is None else None) or {b["bat"] for b in q}
        return max(names, key=lambda n: _bat(q, n)["runs"], default="")

    # take turns
    def score(self):
        g = self.g
        runs, _, _ = _pair_runs(self.balls, self.a, self.b)
        if self.need is not None:
            line = f"Need {self.need} from {self.left} {'ball' if self.left == 1 else 'balls'}   |   Rate needed {g.rrr():.2f}"
        else:
            line = f"Run rate {g.crr():.2f}   |   Projected {g.projected()}   |   Partnership {runs}"
        bt = []
        for n in (self.a, self.b):
            if n:
                q = _bat(self.balls, n)
                bt.append((n, q["runs"], q["balls"], n == self.a))
        q = _bowl(self.balls, self.bowler)
        return "score", {"over": self.no, "total_overs": self.total, "balls": [b["out"] for b in self.last], "over_runs": self.over_runs,
                         "batters": bt, "bowler": (self.bowler, q["spell"], q["runs"], q["wickets"]) if self.bowler else None,
                         "line": line, "hero_name": self.star()}

    def batter_data(self, n, kicker="At the crease"):
        q = _bat(self.balls, n)
        tot = max(1, self.g.current_runs)
        return "batter", {**{k: q[k] for k in ("runs", "balls", "fours", "sixes", "dots")}, "name": n, "kicker": kicker,
                          "share": round(100 * q["runs"] / tot), "cards": [n]}

    def bowler_data(self, kicker="With the ball"):
        q = _bowl(self.balls, self.bowler)
        return "bowler", {**{k: q[k] for k in ("runs", "wickets", "balls", "dots", "maidens", "spell")}, "name": self.bowler,
                          "kicker": kicker, "last": [b["out"] for b in self.last], "cards": [self.bowler]}

    def stand_data(self):
        run, bl, rows = _pair_runs(self.balls, self.a, self.b)
        rows = sorted(rows, key=lambda r: -r[1])
        return "partnership", {"runs": run, "balls": bl, "rows": rows, "cards": [r[0] for r in rows]}

    def need_data(self, kicker="The chase"):
        bt = [(n, _bat(self.balls, n)["runs"], _bat(self.balls, n)["balls"], n == self.a) for n in self.at]
        pts = self.g.__dict__.get("_win_points") or [None]
        return "need", {"need": self.need, "balls": self.left, "batters": bt, "win": pts[-1], "name_a": self.other, "name_b": self.team, "kicker": kicker, "hero_name": self.a or self.b}

    def batter(self):
        best = max(self.at, key=lambda n: _bat(self.balls, n)["runs"], default=None)
        return self.batter_data(best) if best and _bat(self.balls, best)["runs"] >= 15 else None

    def bowling(self):
        return self.bowler_data() if _bowl(self.balls, self.bowler)["wickets"] else None

    def stand(self):
        return self.stand_data() if self.a and self.b and _pair_runs(self.balls, self.a, self.b)[0] >= 20 else None

    def wagon(self):
        best = max(self.at, key=lambda n: len([b for b in _bat(self.balls, n)["q"] if b["off"]]), default=None)
        if not best:
            return None
        q = _bat(self.balls, best)
        shots = [(b["side"], b["off"], b["id"]) for b in q["q"] if b["off"]]
        if len(shots) < 6 or q["fours"] + q["sixes"] < 2:
            return None
        by: dict[str, int] = {}
        for s, r, _ in shots:
            by[s] = by.get(s, 0) + r
        side = max(by, key=by.get)
        return "wagon", {"name": best, "runs": q["runs"], "balls": q["balls"], "fours": q["fours"], "sixes": q["sixes"],
                         "small": len(shots) - q["fours"] - q["sixes"], "shots": shots, "best": (side, round(100 * by[side] / q["runs"]))}

    def pitchmap(self):
        q = _bowl(self.balls, self.bowler)
        z = [b for b in q["q"] if b["len"]]
        if len(z) < 6:                                     # only for pace: a spinner's buttons don't say where it lands
            return None
        zones: dict[str, int] = {}
        for b in z:
            zones[b["len"]] = zones.get(b["len"], 0) + 1
        return "pitchmap", {"name": self.bowler, "wickets": q["wickets"], "runs": q["runs"], "spell": q["spell"], "zones": zones,
                            "dots_on": [(b["len"], b["out"], b["id"]) for b in z]}

    def speed(self):
        v = [(round(b["speed"], 1), b["name"]) for b in self.last if b["speed"] and b["pace"]]
        if len(v) < 4:
            return None
        return "speed", {"name": self.bowler, "top": max(x for x, _ in v), "speeds": v, "cards": [self.bowler]}

    def manhattan(self):
        return ("manhattan", {"history": self.overs, "total_overs": self.total, "hero_name": self.top()}) if len(self.overs) >= 3 else None

    def phases(self):
        n = self.total
        if n < 6:
            return None
        pp = max(1, round(n * 0.30))                       # same phases as the match engine
        dt = max(pp + 1, round(n * 0.75))
        if self.no <= pp:
            return None
        rows = []
        for nm, a, b in (("Powerplay", 0, pp), ("Middle", pp, dt), ("Death", dt, n)):
            q = [x for x in self.balls if a <= x["over"] < b]
            span = f"Overs {a + 1} to {b}" if b - a > 1 else f"Over {b}"
            rows.append((nm, span, sum(x["runs"] for x in q), sum(x["out"] == "W" for x in q), sum(LEGAL(x) for x in q)))
        return "phases", {"phases": rows}

    def wickets(self):
        r, out = 0, []
        for b in self.balls:
            r += b["runs"]
            if b["out"] == "W":
                out.append((r, b["bat"], b["how"] or "Out", f"{b['over']}.{b['ball']}"))
        if len(out) < 3:
            return None
        best = max({b["bowl"] for b in self.balls}, key=lambda n: _bowl(self.balls, n)["wickets"])
        return "wickets", {"falls": out, "hero_name": best}

    def compare(self):
        if self.need is None:
            return None
        t = _totals(_overs(_inn(self.g, 1)))
        if not t:
            return None
        a = t[min(self.no, len(t)) - 1]
        return "compare", {"over": self.no, "a": (self.other, *a), "b": (self.team, self.g.current_runs, self.g.current_wickets),
                           "need": self.need, "left": self.left, "heroes": (self.top([x for x in _inn(self.g, 1)]), self.top())}

    def worm(self):
        if self.need is None or self.no < 2:
            return None
        oa, ob = _overs(_inn(self.g, 1)), self.overs
        if not oa:
            return None
        cum = lambda o: [(r, w) for (r, _), (_, w) in zip(_totals(o), o)]
        a, b = cum(oa), cum(ob)
        return "worm", {"total_overs": self.total, "a": a, "b": b, "lead": b[-1][0] - a[min(self.no, len(a)) - 1][0], "name_a": self.other, "name_b": self.team, "hero_name": self.top()}

    def chance(self):
        pts = self.g.__dict__.get("_win_points") or []
        if self.need is None or len(pts) < 3:
            return None
        return "chance", {"points": pts, "total_overs": self.total, "name_a": self.other, "name_b": self.team, "hero_name": self.top()}

    def h2h(self):
        best = None
        for n in self.at:
            q = [b for b in self.balls if b["bat"] == n and b["bowl"] == self.bowler and FACED(b)]
            if len(q) >= 5 and (best is None or len(q) > len(best[1])):
                best = (n, q)
        if not best:
            return None
        n, q = best
        return "h2h", {"pair": (n, self.bowler), "runs": sum(b["off"] for b in q), "balls": len(q),
                       "bounds": sum(b["out"] in ("4", "6") for b in q), "outs": sum(b["out"] == "W" for b in q), "cards": [n, self.bowler]}


MOMENTS = ("m_need", "m_batter", "m_bowler", "m_big", "m_six", "m_stand")
TURNS = {1: ("score", "speed", "wagon", "stand", "bowling", "manhattan", "h2h", "batter", "pitchmap", "phases", "wickets"),
         2: ("score", "compare", "worm", "speed", "chance", "wagon", "h2h", "stand", "bowling", "batter", "pitchmap", "phases", "wickets", "manhattan")}
SAME = {"bowling": "bowler", "stand": "partnership"}      # method name -> picture name


def choose(game):
    """(kind, data) for the over that just ended."""
    o = Over(game)
    if not o.last:
        return None
    if o.need is not None:
        from moments import chase_win_probability
        pts = game.__dict__.setdefault("_win_points", [0.5])
        p = chase_win_probability(game)
        while len(pts) < o.no:
            pts.append(pts[-1])
        if len(pts) == o.no:
            pts.append(pts[-1] if p is None else float(p))
    seen: list[str] = game.__dict__.setdefault("_shown", [])      # pictures so far, this match
    prev = seen[-1] if seen else None
    pick = None
    for m in MOMENTS:
        hit = getattr(o, m)()
        if hit and (hit[0] != prev or m == "m_need"):
            pick = hit
            break
    if pick is None:
        this = [s for s in game.__dict__.setdefault("_shown_inn", {}).get(game.innings, [])]
        if "score" not in this[-3:] and prev != "score":          # the plain scoreboard at least every 4th over
            pick = o.score()
        else:
            order = TURNS[2 if o.need is not None else 1]
            best = None
            for i, m in enumerate(order):
                k = SAME.get(m, m)
                if k == prev:
                    continue
                rank = (this.count(k), i)
                if best is not None and rank >= best[0]:
                    continue
                hit = getattr(o, m)()
                if hit:
                    best = (rank, hit)
            pick = best[1] if best else o.score()
    seen.append(pick[0])
    game.__dict__.setdefault("_shown_inn", {}).setdefault(game.innings, []).append(pick[0])
    return pick


def _finish(game, kind, data):
    data = {**_head(game), **data}
    names = list(data.pop("cards", [])) + [data.get("hero_name")] + list(data.get("heroes", ()))
    pics = _pics([n for n in names if n])
    if kind == "partnership":
        data["pair"] = [(n, r, b, pics.get(n)) for n, r, b in data.pop("rows")]
    elif kind == "h2h":
        a, b = data.pop("pair")
        data["bat"], data["bowl"] = (a, pics.get(a)), (b, pics.get(b))
    elif kind == "turning":
        data["hero"] = (data["hero"], pics.get(data["hero"])) if data.get("hero") else None
    elif kind == "compare":
        a, b = data.pop("heroes")
        data["hero_a"], data["hero_b"] = (a, pics.get(a)), (b, pics.get(b))
    elif data.get("hero_name"):
        data["hero"] = pics.get(data["hero_name"])
    elif pics:
        data["card"] = next(iter(pics.values()))
    return match_cards.draw(kind, data)


def over_picture(game):
    pick = choose(game)
    if pick is None:
        return None
    try:
        return _finish(game, *pick)
    except Exception as e:                                # a special picture failed: the plain one still comes
        print(f"[match show] {pick[0]} failed: {type(e).__name__}: {e}")
        return _finish(game, *Over(game).score())


def hattrick_picture(game):
    """The bowler has taken two in two: his next ball is a hat-trick ball."""
    try:
        w = [b for b in _inn(game) if b["out"] == "W"]
        if game.__dict__.get("so_active") or not w:
            return None
        name = w[-1]["bowl"]
        mine = [b for b in _inn(game) if b["bowl"] == name and LEGAL(b)]
        if len(mine) < 2 or [b["out"] for b in mine[-2:]] != ["W", "W"] or (len(mine) > 2 and mine[-3]["out"] == "W"):
            return None
        done = game.__dict__.setdefault("_hat_shown", set())
        if mine[-1]["id"] in done:
            return None
        bowled = sum(LEGAL(b) for b in mine)
        if bowled >= game.max_bowler_balls():              # no ball left for him
            return None
        done.add(mine[-1]["id"])
        return _finish(game, "hattrick", {"name": name, "victims": [b["bat"] for b in mine[-2:]], "cards": [name]})
    except Exception as e:
        print(f"[match show] hat-trick picture skipped: {type(e).__name__}: {e}")
        return None


def turning_picture(game, min_swing: float = 0.28):
    """The over of the chase that changed the win chance the most."""
    try:
        pts = list(game.__dict__.get("_win_points") or [])
        balls = _inn(game, 2)
        overs = _overs(balls)
        if len(pts) < 2 or len(overs) < 2 or game.innings != 2:
            return None
        won = game.runs[1] > game.runs[0]
        if game.runs[1] == game.runs[0]:
            return None
        pts = pts[:len(overs)] + [1.0 if won else 0.0]
        i = max(range(len(overs)), key=lambda k: (pts[k + 1] - pts[k]) * (1 if won else -1))
        a, b = pts[i], pts[i + 1]
        if (b - a) * (1 if won else -1) < min_swing:
            return None
        q = [x for x in balls if x["over"] == i]
        if won:
            hero = max({x["bat"] for x in q}, key=lambda n: _bat(q, n)["runs"])
        else:
            hero = q[-1]["bowl"]
        r, w = overs[i]
        bat, bowl = _teams(game)
        line = f"{_runs_word(r)}, " + ("no wicket" if not w else f"{w} {'wicket' if w == 1 else 'wickets'}")
        pa, pb = round(a * 100), round(b * 100)
        return _finish(game, "turning", {"over": i + 1, "line": line, "balls": [x["out"] for x in q], "hero": hero, "cards": [hero],
                                         "swing": [(bat, pa, pb), (bowl, 100 - pa, 100 - pb)]})
    except Exception as e:
        print(f"[match show] turning point skipped: {type(e).__name__}: {e}")
        return None
