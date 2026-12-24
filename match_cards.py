"""The pictures shown between overs (and at big moments) of a match: one clean TV style for all of them.

draw(kind, data) -> io.BytesIO (JPEG 1200x675). match_show.py decides WHICH picture comes and collects its data.

Every data dict may have:
  "team": "Rohan XI", "score": "48/1", "overs": "4.0"      small score line at the top right
  "theme": (style, image bytes)                             rcsb match theme (own background + accent colour)
Cards of players are PIL images ("card") or None.
"""
from __future__ import annotations

import io
import math
import random
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

ART = Path(__file__).with_name("match_art")
W, H, M = 1200, 675, 60
FILENAME = "match.jpg"
INK, WHITE, GREY, LINE = (7, 9, 15), (255, 255, 255), (176, 184, 202), (92, 100, 122)
RED = (255, 72, 72)
# look -> background picture, accent colour
LOOKS = {"bat": (118, 178, 255), "bowl": (255, 122, 96), "match": (236, 208, 158), "heat": (255, 184, 84)}


# ── text ─────────────────────────────────────────────────────────────────────

@lru_cache(maxsize=256)
def _f(name: str, size: int):
    try:
        return ImageFont.truetype(str(ART / f"{name}.ttf"), size)
    except Exception:
        return ImageFont.load_default(size=size)


def _len(t, name, size):
    return _f(name, size).getlength(str(t))


def _fit(t, name, size, max_w, low=18):
    while size > low and _len(t, name, size) > max_w:
        size -= 1
    return size


def _cut(t, name, size, max_w):
    t = str(t)
    if _len(t, name, size) <= max_w:
        return t
    while t and _len(t + "...", name, size) > max_w:
        t = t[:-1]
    return t.rstrip() + "..."


class Page:
    """A picture with small drawing helpers. x, y are pixels, anchors like Pillow ('ls' = left, baseline)."""

    def __init__(self, look: str, data: dict, calm: bool = False):
        self.acc = LOOKS[look]
        self.img = _background(look, calm, data)
        th = data.get("theme")
        if th and th[0] and th[1]:
            try:
                import match_theme
                self.acc = match_theme.palette(th[0])["hi"]
            except Exception:
                pass
        self.d = ImageDraw.Draw(self.img)

    def text(self, x, y, t, font="text", size=30, fill=WHITE, anchor="ls", max_w=None, track=0):
        t = str(t)
        if max_w:
            size = _fit(t, font, size, max_w, max(18, int(size * 0.62)))
            t = _cut(t, font, size, max_w)
        if track:                                        # spaced capitals for small labels
            f = _f(font, size)
            w = sum(f.getlength(c) + track for c in t) - track
            x0 = x - w if anchor[0] == "r" else (x - w / 2 if anchor[0] == "m" else x)
            for c in t:
                self.d.text((x0, y), c, font=f, fill=fill, anchor="l" + anchor[1])
                x0 += f.getlength(c) + track
            return w
        self.d.text((x, y), t, font=_f(font, size), fill=fill, anchor=anchor)
        return _len(t, font, size)

    def label(self, x, y, t, fill=GREY, size=23, anchor="ls"):
        return self.text(x, y, str(t).upper(), "label", size, fill, anchor, track=1.6)

    def shape(self, pts, fill, alpha=255, s=3):
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        x0, y0, x1, y1 = math.floor(min(xs)), math.floor(min(ys)), math.ceil(max(xs)) + 1, math.ceil(max(ys)) + 1
        m = Image.new("L", ((x1 - x0) * s, (y1 - y0) * s), 0)
        ImageDraw.Draw(m).polygon([((x - x0) * s, (y - y0) * s) for x, y in pts], fill=alpha)
        self.img.paste(fill, (x0, y0), m.resize((x1 - x0, y1 - y0), Image.LANCZOS))
        self.d = ImageDraw.Draw(self.img)

    def box(self, x0, y0, x1, y1, r, fill, alpha=255, outline=None, width=2, s=3):
        w, h = int(x1 - x0), int(y1 - y0)
        if w <= 0 or h <= 0:
            return
        r = min(r, w / 2, h / 2)
        m = Image.new("L", (w * s, h * s), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w * s - 1, h * s - 1), r * s, fill=alpha)
        self.img.paste(fill, (int(x0), int(y0)), m.resize((w, h), Image.LANCZOS))
        if outline:
            m = Image.new("L", (w * s, h * s), 0)
            ImageDraw.Draw(m).rounded_rectangle((0, 0, w * s - 1, h * s - 1), r * s, outline=255, width=width * s)
            self.img.paste(outline, (int(x0), int(y0)), m.resize((w, h), Image.LANCZOS))
        self.d = ImageDraw.Draw(self.img)

    def glass(self, x0, y0, x1, y1, r=26):
        """Dark see-through panel with a soft edge."""
        part = self.img.crop((int(x0), int(y0), int(x1), int(y1))).filter(ImageFilter.GaussianBlur(14))
        m = Image.new("L", (part.width * 3, part.height * 3), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, m.width - 1, m.height - 1), r * 3, fill=255)
        self.img.paste(Image.blend(part, Image.new("RGB", part.size, INK), 0.66), (int(x0), int(y0)), m.resize(part.size, Image.LANCZOS))
        self.box(x0, y0, x1, y1, r, WHITE, 0, tuple(int(v * 0.32 + 30) for v in self.acc), 2)

    def dot(self, x, y, r, fill=None, outline=None, width=3, s=4):
        n = int(r * 2 + 4)
        x0, y0 = int(x - n / 2), int(y - n / 2)
        c = ((x - x0) * s, (y - y0) * s)
        for col, box_w in ((fill, 0), (outline, width)):
            if col is None:
                continue
            m = Image.new("L", (n * s, n * s), 0)
            q = (c[0] - r * s, c[1] - r * s, c[0] + r * s, c[1] + r * s)
            ImageDraw.Draw(m).ellipse(q, fill=0 if box_w else 255, outline=255 if box_w else None, width=box_w * s)
            self.img.paste(col, (x0, y0), m.resize((n, n), Image.LANCZOS))
        self.d = ImageDraw.Draw(self.img)

    def line(self, pts, fill, width=3, alpha=255, s=3):
        pad = width + 3
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        x0, y0 = int(min(xs)) - pad, int(min(ys)) - pad
        w, h = int(max(xs)) + pad - x0, int(max(ys)) + pad - y0
        m = Image.new("L", (w * s, h * s), 0)
        q = [((x - x0) * s, (y - y0) * s) for x, y in pts]
        d = ImageDraw.Draw(m)
        d.line(q, fill=alpha, width=int(width * s), joint="curve")
        for x, y in (q[0], q[-1]):
            d.ellipse((x - width * s / 2, y - width * s / 2, x + width * s / 2, y + width * s / 2), fill=alpha)
        self.img.paste(fill, (x0, y0), m.resize((w, h), Image.LANCZOS))
        self.d = ImageDraw.Draw(self.img)

    def card(self, pic, cx, cy, h, angle=5.0, name=""):
        """A player card, tilted, with a deep shadow."""
        if pic is None:
            pic = _blank_card(name, self.acc)
        k = h / pic.height
        c = pic.convert("RGBA").resize((max(1, round(pic.width * k)), h), Image.LANCZOS)
        pad = Image.new("RGBA", (c.width + 8, c.height + 8), (0, 0, 0, 0))
        pad.paste(c, (4, 4))
        c = pad.rotate(angle, Image.BICUBIC, expand=True)
        x, y = int(cx - c.width / 2), int(cy - c.height / 2)
        a = Image.new("L", (c.width + 160, c.height + 160), 0)
        a.paste(c.getchannel("A"), (80, 80))
        self.img.paste((0, 0, 0), (x - 92, y - 56), a.filter(ImageFilter.GaussianBlur(26)).point(lambda v: int(v * 0.78)))
        self.img.paste((0, 0, 0), (x - 84, y - 74), a.filter(ImageFilter.GaussianBlur(6)).point(lambda v: int(v * 0.5)))
        self.img.paste(c, (x, y), c)
        self.d = ImageDraw.Draw(self.img)

    # ── shared pieces ────────────────────────────────────────────────────────

    def header(self, kicker, data):
        """Small title on the left, the score on the right. The same on every picture."""
        self.box(M, 44, M + 6, 74, 3, self.acc)
        self.label(M + 20, 68, kicker, WHITE, 25)
        if data.get("score"):
            x = W - M
            x -= self.text(x, 68, f"({data.get('overs', '')})", "text", 26, GREY, "rs") + 12
            x -= self.text(x, 69, data["score"], "head", 34, WHITE, "rs") + 16
            self.text(x, 68, data.get("team", ""), "text", 26, GREY, "rs", max_w=300)

    def stats(self, x, y, items, gap=46, size=44):
        """Row of number-over-label pairs."""
        for i, (lab, val) in enumerate(items):
            w = max(self.text(x, y, val, "head", size), self.label(x, y + 34, lab, GREY, 20))
            x += w + gap
            if i < len(items) - 1:
                self.d.line((x - gap / 2, y - size * 0.72, x - gap / 2, y + 32), fill=LINE, width=2)

    def balls(self, x, y, balls, r=27, gap=12, max_n=11):
        """This over: ring = run, blue/accent = four, white = six, red = wicket, small dot = no run."""
        for b in [str(q) for q in balls][-max_n:]:
            big = "text" if len(b) > 1 else "head"
            if b == "0":
                self.dot(x + r, y, r, None, LINE, 3)
                self.dot(x + r, y, 5, GREY)
            else:
                fill, ink = {"W": (RED, WHITE), "6": (WHITE, INK), "4": (self.acc, INK)}.get(b, (None, WHITE))
                self.dot(x + r, y, r, fill, None if fill else GREY, 3)
                t = "NB" if b.startswith("NB") else b.upper()
                self.d.text((x + r, y + 1), t, font=_f(big, int(r * (1.02 if len(t) < 2 else 0.72))), fill=ink, anchor="mm")
            x += 2 * r + gap
        return x


@lru_cache(maxsize=10)
def _plain(look: str, calm: bool) -> Image.Image:
    try:
        im = ImageOps.fit(Image.open(ART / f"{look}.jpg").convert("RGB"), (W, H), Image.LANCZOS)
    except Exception as e:
        print(f"[match cards] background {look} missing: {type(e).__name__}: {e}")
        im = Image.new("RGB", (W, H), tuple(int(v * 0.16) for v in LOOKS[look]))
    return _shade(im, calm)


def _shade(im, calm):
    ramp = Image.new("L", (W, 1))
    for x in range(W):
        t = x / W
        a = 214 if t < 0.34 else (214 - (t - 0.34) / 0.36 * 176 if t < 0.70 else 38)
        ramp.putpixel((x, 0), int(max(a, 206 - 26 * t) if calm else a))
    im = im.copy()
    im.paste(INK, (0, 0), ramp.resize((W, H)))
    top = Image.new("L", (1, H))
    for y in range(H):
        top.putpixel((0, y), int(max(0, 165 * (1 - y / 150), 120 * (y - 520) / 155)))
    im.paste(INK, (0, 0), top.resize((W, H)))
    return im


def _background(look, calm, data):
    th = data.get("theme")
    if th and th[0] and th[1]:
        try:
            import match_theme
            return _shade(match_theme.backdrop(th[1], (W, H), blur=7, dark=0.30, tint=match_theme.palette(th[0])["tint"]), calm)
        except Exception as e:
            print(f"[match cards] theme skipped: {type(e).__name__}: {e}")
    return _plain(look, calm).copy()


def _blank_card(name, acc):
    im = Image.new("RGBA", (450, 598), (0, 0, 0, 0))
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, 449, 597), 30, fill=255)
    g = Image.new("RGB", (1, 598))
    for y in range(598):
        g.putpixel((0, y), tuple(int(v * (0.42 - 0.30 * y / 598)) for v in acc))
    im.paste(g.resize(im.size), (0, 0), m)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((3, 3, 446, 594), 28, outline=acc, width=4)
    ini = "".join(w[0] for w in str(name).split()[:2] if w[0].isalnum()).upper() or "?"
    d.text((225, 270), ini, font=_f("big", 150), fill=WHITE, anchor="mm")
    n = str(name)
    d.text((225, 500), _cut(n, "head", 36, 390), font=_f("head", 36), fill=WHITE, anchor="mm")
    return im


def short(name: str) -> str:
    """'Virat Kohli (S1)' -> 'Virat Kohli' (the edition only takes space on these pictures)."""
    n = str(name)
    return n.split(" (")[0].strip() or n


def _rate(a, b, k=1.0):
    return a * k / b if b else 0.0


# ── the pictures ─────────────────────────────────────────────────────────────

def score(d):
    """The normal scoreboard."""
    p = Page("match", d)
    p.box(M, 44, M + 6, 74, 3, p.acc)
    p.label(M + 20, 68, f"End of over {d['over']}", WHITE, 25)
    p.text(M, 158, d["team"], "head", 50, WHITE, max_w=520)
    w = p.text(M - 6, 318, d["score"], "big", 168 if len(d["score"]) < 6 else 140)
    p.label(M, 366, f"{d['overs']} of {d['total_overs']} overs", GREY, 25)
    p.label(M, 440, "This over", GREY, 22)
    n = len(d["balls"])
    r = 27 if n <= 7 else (23 if n <= 8 else 18)
    x = p.balls(M, 482, d["balls"], r, 11 if r > 20 else 8)
    p.text(x + 8, 495, d["over_runs"], "head", 38, p.acc)
    p.stats(M, 594, d["stats"], 44, 38)

    x0, x1 = 660, W - M
    p.glass(x0, 112, x1, 616)
    p.label(x0 + 34, 160, "Batting", GREY, 21)
    y = 208
    for nm, r_, b_, on in d["batters"][:2]:
        if on:
            p.dot(x0 + 42, y - 13, 7, p.acc)
        p.text(x0 + 64, y, short(nm), "text", 34, WHITE if on else GREY, max_w=238)
        p.text(x1 - 98, y + 1, r_, "head", 42, WHITE, "rs")
        p.text(x1 - 88, y, b_, "text", 27, GREY)
        y += 62
    p.d.line((x0 + 34, 296, x1 - 34, 296), fill=LINE, width=2)
    p.label(x0 + 34, 342, "Bowling", GREY, 21)
    if d.get("bowler"):
        nm, o_, r_, w_ = d["bowler"]
        p.text(x0 + 34, 392, short(nm), "text", 34, WHITE, max_w=x1 - 98 - _len(f"{w_}/{r_}", "head", 42) - 18 - (x0 + 34))
        p.text(x1 - 98, 393, f"{w_}/{r_}", "head", 42, WHITE, "rs")
        p.text(x1 - 88, 392, o_, "text", 27, GREY)
    p.d.line((x0 + 34, 424, x1 - 34, 424), fill=LINE, width=2)
    _bars(p, d["history"], d["total_overs"], x0 + 34, x1 - 34, 458, 584, small=True)
    return p


def _bars(p, hist, total, x0, x1, top, base, small=False):
    hist = [(int(a), int(b)) for a, b in hist][-20:]
    slots = max(len(hist), min(int(total or 5), 20), 5)
    sw = (x1 - x0) / slots
    bw = min(sw * 0.62, 54 if small else 78)
    peak = max(10, max((a for a, _ in hist), default=10))
    room = 26 if small else 40
    for i in range(slots):
        cx = x0 + sw * (i + 0.5)
        if i >= len(hist):
            p.box(cx - bw / 2, base - 4, cx + bw / 2, base, 2, LINE)
            continue
        a, wk = hist[i]
        h = max(5, (base - top - room - 18) * a / peak)
        last = i == len(hist) - 1
        p.box(cx - bw / 2, base - h, cx + bw / 2, base, min(6, h / 2), p.acc if last else (222, 227, 238), 255 if last else 205)
        if slots <= (8 if small else 20):
            p.text(cx, base - h - 9, a, "head", 22 if small else (32 if slots <= 10 else 22), WHITE, "ms")
        for k in range(min(4, wk)):
            r = 6 if slots <= 10 else 4
            p.dot(cx, base - h - (room + 8 if slots <= (8 if small else 20) else 10) - k * (r * 2 + 3), r, RED)


def batter(d):
    p = Page("bat", d)
    p.header(d.get("kicker", "At the crease"), d)
    p.text(M, 178, short(d["name"]), "head", 60, WHITE, max_w=600)
    r = str(d["runs"])
    w = p.text(M - 8, 400, r, "big", 232 if len(r) < 3 else 200)
    p.text(M + w + 14, 340, "runs", "text", 40, GREY)
    p.text(M + w + 14, 396, f"off {d['balls']}", "head", 46, p.acc)
    p.stats(M, 506, [("Fours", d["fours"]), ("Sixes", d["sixes"]), ("Strike rate", f"{_rate(d['runs'], d['balls'], 100):.1f}"), ("Dots", d["dots"])])
    if d.get("share"):
        p.box(M, 588, M + 560, 598, 5, LINE)
        p.box(M, 588, M + max(10, 560 * min(1, d["share"] / 100)), 598, 5, p.acc)
        p.text(M, 634, f"{d['share']}% of the team's runs", "text", 27, GREY)
    p.card(d.get("card"), 940, 372, 500, 5, short(d["name"]))
    return p


def bowler(d):
    p = Page("bowl", d)
    p.header(d.get("kicker", "With the ball"), d)
    p.text(M, 178, short(d["name"]), "head", 60, WHITE, max_w=600)
    p.text(M - 8, 384, f"{d['wickets']}/{d['runs']}", "big", 212 if len(f"{d['wickets']}/{d['runs']}") < 5 else 172)
    p.stats(M, 488, [("Overs", d["spell"]), ("Economy", f"{_rate(d['runs'], d['balls'], 6):.1f}"), ("Dots", d["dots"]), ("Maidens", d["maidens"])])
    p.label(M, 580, "Last over", GREY, 21)
    n = len(d["last"])
    p.balls(M, 622, d["last"], 25 if n <= 8 else 20, 11)
    p.card(d.get("card"), 940, 372, 500, 5, short(d["name"]))
    return p


def hattrick(d):
    p = Page("bowl", d)
    p.header("Two in two", d)
    p.text(M - 4, 236, "HAT-TRICK", "big", 104, WHITE, max_w=640)
    p.text(M - 4, 344, "BALL", "big", 104, p.acc)
    p.text(M, 424, f"{short(d['name'])} is one ball away", "text", 36, WHITE, max_w=620)
    p.label(M, 500, "Already gone", GREY, 21)
    y = 550
    for v in d["victims"][-2:]:
        p.dot(M + 9, y - 12, 9, RED)
        p.text(M + 34, y, short(v), "text", 36, WHITE, max_w=560)
        y += 54
    p.card(d.get("card"), 950, 372, 500, 5, short(d["name"]))
    return p


def _ground(p, cx, cy, r):
    """Cricket ground from above: rope, 30 yard circle, pitch."""
    p.dot(cx, cy, r, tuple(int(v * 0.22 + 8) for v in p.acc))
    m = Image.new("L", (r * 2, r * 2), 0)
    ImageDraw.Draw(m).ellipse((0, 0, r * 2 - 1, r * 2 - 1), fill=255)
    bands = Image.new("L", (r * 2, r * 2), 0)
    bd = ImageDraw.Draw(bands)
    for i in range(0, 12, 2):
        bd.rectangle((i * r / 6, 0, (i + 1) * r / 6, r * 2), fill=16)
    p.img.paste(WHITE, (cx - r, cy - r), ImageChops.multiply(bands, m))
    p.dot(cx, cy, r, None, (225, 230, 240), 4)
    p.dot(cx, cy, int(r * 0.50), None, (128, 138, 162), 2)
    p.box(cx - 11, cy - 42, cx + 11, cy + 42, 3, (214, 196, 160))
    p.d.line((cx - 11, cy - 30, cx + 11, cy - 30), fill=INK, width=2)
    p.d.line((cx - 11, cy + 30, cx + 11, cy + 30), fill=INK, width=2)


# the batter stands at the top end and faces down, right handed: off side = left of the picture
SIDE = {"Straight": 90, "Off Side": 180, "Leg Side": 0, "Behind": 270}


def wagon(d):
    p = Page("bat", d, calm=True)
    p.header("Wagon wheel", d)
    cx, cy, r = 868, 384, 252
    _ground(p, cx, cy, r)
    for i, (side, runs, seed) in enumerate(sorted(d["shots"], key=lambda s: s[1])):
        rng = random.Random(seed)
        a = math.radians(SIDE.get(side, 90) + rng.uniform(-36, 36))
        k = {6: 1.0, 4: 1.0}.get(runs, rng.uniform(0.34, 0.56) + 0.12 * (runs - 1))
        x, y = cx + r * k * math.cos(a), (cy - 30) + (r * k) * math.sin(a)
        dx, dy = x - cx, y - cy
        q = math.hypot(dx, dy)
        if q > r or runs >= 4:                           # boundaries end exactly on the rope
            x, y = cx + dx / q * r, cy + dy / q * r
        col, wd = {6: (WHITE, 6), 4: (p.acc, 5)}.get(runs, ((130, 142, 170), 3))
        p.line([(cx, cy - 30), (x, y)], col, wd)
        if runs >= 4:
            p.dot(x, y, 8, col)
    p.dot(cx, cy - 30, 7, WHITE)
    for t, x, y, an in (("OFF", cx - r - 16, cy + 8, "rs"), ("LEG", cx + r + 14, cy + 8, "ls")):
        p.label(x, y, t, GREY, 20, an)
    p.text(M, 178, short(d["name"]), "head", 56, WHITE, max_w=440)
    p.text(M, 232, f"{d['runs']} off {d['balls']}", "text", 36, GREY)
    y = 318
    for lab, n, col in (("Sixes", d["sixes"], WHITE), ("Fours", d["fours"], p.acc), ("Ones, twos, threes", d["small"], (130, 142, 170))):
        p.box(M, y - 20, M + 44, y - 12, 4, col)
        p.text(M + 64, y, lab, "text", 31, WHITE)
        p.text(M + 440, y + 1, n, "head", 36, WHITE, "rs")
        y += 58
    if d.get("best"):
        side, pct = d["best"]
        p.label(M, 552, "Favourite area", GREY, 21)
        p.text(M, 606, {"Leg Side": "Leg side", "Off Side": "Off side", "Straight": "Down the ground", "Behind": "Behind the wicket"}[side], "head", 40, WHITE)
        p.text(M + 440, 606, f"{pct}%", "head", 40, p.acc, "rs")
    return p


def partnership(d):
    p = Page("bat", d)
    p.header("Partnership", d)
    r = str(d["runs"])
    w = p.text(M - 8, 306, r, "big", 232 if len(r) < 3 else 200)
    p.text(M + w + 14, 246, "runs", "text", 40, GREY)
    p.text(M + w + 14, 302, f"off {d['balls']}", "head", 46, p.acc)
    y = 404
    top = max(1, max(x[1] for x in d["pair"]))
    for i, (nm, r_, b_, _) in enumerate(d["pair"]):
        p.text(M, y, short(nm), "text", 36, WHITE, max_w=380)
        ww = _len(f" ({b_})", "text", 28)
        p.text(M + 520, y, f" ({b_})", "text", 28, GREY, "rs")
        p.text(M + 520 - ww, y + 1, r_, "head", 42, WHITE, "rs")
        p.box(M, y + 20, M + 520, y + 32, 6, LINE)
        p.box(M, y + 20, M + max(12, 520 * r_ / top), y + 32, 6, p.acc if i == 0 else WHITE)
        y += 104
    p.text(M, 626, f"Run rate {_rate(d['runs'], d['balls'], 6):.1f}", "text", 28, GREY)
    p.card(d["pair"][1][3], 1000, 350, 404, 9, short(d["pair"][1][0]))
    p.card(d["pair"][0][3], 836, 404, 432, -5, short(d["pair"][0][0]))
    return p


def six(d):
    p = Page("bat", d)
    p.header("Biggest six so far", d)
    w = p.text(M - 8, 330, d["metres"], "big", 250 if d["metres"] < 100 else 186)
    p.text(M + w + 14, 328, "metres", "head", 46, p.acc)
    p.text(M, 416, short(d["name"]), "head", 50, WHITE, max_w=590)
    p.text(M, 466, f"off {short(d['bowler'])}, over {d['over']}", "text", 33, GREY, max_w=590)
    x0, x1, base = M + 6, M + 580, 618
    k = min(1.0, d["metres"] / 110)
    pts = [(x0 + (x1 - x0) * k * t, base - 110 * k * 4 * t * (1 - t) * (1 - 0.18 * t)) for t in [i / 40 for i in range(41)]]
    p.d.line((x0, base, x1, base), fill=LINE, width=3)
    p.line(pts, p.acc, 5)
    p.dot(*pts[-1], 11, WHITE)
    p.dot(*pts[0], 7, p.acc)
    p.card(d.get("card"), 950, 372, 500, 5, short(d["name"]))
    return p


ZONES = [("Short", 0.10, 0.36), ("Good length", 0.36, 0.60), ("Full", 0.60, 0.82), ("Yorker", 0.82, 0.965)]


def pitchmap(d):
    p = Page("bowl", d, calm=True)
    p.header("Pitch map", d)
    # pitch seen from the bowler's end: far end small, the batter's end... drawn towards the viewer
    tx, bx, ty, by, cx = 92, 196, 116, 640, 900

    def at(u, v):                                       # u -1..1 across, v 0 far .. 1 near
        w = tx + (bx - tx) * v
        return cx + u * w, ty + (by - ty) * (v ** 1.12)
    p.shape([at(-1, 0), at(1, 0), at(1, 1), at(-1, 1)], (186, 160, 118))
    for i, (nm, a, b) in enumerate(ZONES):
        n = d["zones"].get(nm, 0)
        p.shape([at(-1, a), at(1, a), at(1, b), at(-1, b)], (150, 122, 82) if i % 2 else (166, 138, 96))
        y = (at(0, a)[1] + at(0, b)[1]) / 2 + 8
        p.label(at(-1, (a + b) / 2)[0] - 22, y, nm, WHITE if n else GREY, 21, "rs")
    for v in (0.06, 0.94):
        p.line([at(-1.0, v), at(1.0, v)], WHITE, 3)
    for u in (-0.10, 0, 0.10):
        x, y = at(u, 0.985)
        p.box(x - 4, y - 62, x + 4, y, 3, WHITE)
    for zone, res, seed in d["dots_on"]:
        rng = random.Random(seed)
        z = next(z for z in ZONES if z[0] == zone)
        x, y = at(rng.gauss(0.05, 0.26) * 0.9, z[1] + (z[2] - z[1]) * rng.uniform(0.18, 0.86))
        col = {"W": RED, "4": (22, 92, 224), "6": (22, 92, 224)}.get(res, WHITE)
        p.dot(x, y + 3, 14, (60, 44, 24))
        p.dot(x, y, 14, col, INK if col == WHITE else WHITE, 2)
    p.text(M, 178, short(d["name"]), "head", 56, WHITE, max_w=460)
    p.text(M, 232, f"{d['wickets']}/{d['runs']} in {d['spell']} overs", "text", 36, GREY)
    y = 322
    tot = max(1, sum(d["zones"].values()))
    for nm, _, _ in ZONES:
        n = d["zones"].get(nm, 0)
        p.text(M, y, nm, "text", 31, WHITE)
        p.text(M + 400, y + 1, f"{round(100 * n / tot)}%", "head", 34, WHITE, "rs")
        p.box(M, y + 14, M + 400, y + 22, 4, LINE)
        if n:
            p.box(M, y + 14, M + max(8, 400 * n / tot), y + 22, 4, p.acc)
        y += 64
    x = M
    for lab, col in (("Wicket", RED), ("Boundary", (22, 92, 224)), ("Other", WHITE)):
        p.dot(x + 10, 616, 10, col, WHITE, 2)
        x += 32 + p.text(x + 30, 625, lab, "text", 25, GREY) + 28
    return p


def speed(d):
    p = Page("bowl", d)
    p.header("Speed gun", d)
    p.text(M, 178, short(d["name"]), "head", 56, WHITE, max_w=600)
    w = p.text(M - 6, 320, f"{d['top']:.1f}", "big", 156)
    p.text(M + w + 12, 318, "km/h", "head", 42, p.acc)
    p.label(M, 366, "Fastest ball of the over", GREY, 23)
    vals = d["speeds"][:8]
    lo, hi = min(v for v, _ in vals) - 12, max(v for v, _ in vals)
    y, step = 424, min(42, 216 / max(1, len(vals)))
    for i, (v, nm) in enumerate(vals):
        best = v == hi
        p.text(M, y + 9, i + 1, "text", 24, GREY)
        full = 330
        p.box(M + 36, y - 8, M + 36 + full, y + 8, 8, LINE, 150)
        p.box(M + 36, y - 8, M + 36 + max(16, full * (v - lo) / (hi - lo + 1e-6)), y + 8, 8, p.acc if best else WHITE)
        p.text(M + 384, y + 9, f"{v:.0f}", "head", 26, p.acc if best else WHITE)
        p.text(M + 446, y + 9, nm, "text", 23, GREY, max_w=170)
        y += step
    p.card(d.get("card"), 950, 372, 500, 5, short(d["name"]))
    return p


def _axes(p, x0, y0, x1, y1, xmax, ymax, unit="over"):
    step = next(s for s in (5, 10, 20, 25, 50, 100) if ymax / s <= 5)
    v = 0
    while v <= ymax:
        y = y1 - (y1 - y0) * v / ymax
        p.d.line((x0, y, x1, y), fill=(52, 58, 74) if v else LINE, width=2)
        p.text(x0 - 14, y + 8, v, "text", 23, GREY, "rs")
        v += step
    k = 1 if xmax <= 10 else 2
    for o in range(k, xmax + 1, k):
        p.text(x0 + (x1 - x0) * o / xmax, y1 + 34, o, "text", 23, GREY, "ms")
    p.label(x1, y1 + 66, "Overs", GREY, 19, "rs")


def manhattan(d):
    p = Page("match", d, calm=True)
    p.header("Runs in every over", d)
    best = max(range(len(d["history"])), key=lambda i: d["history"][i][0])
    tot = sum(a for a, _ in d["history"])
    p.stats(M, 172, [("Best over", f"{d['history'][best][0]}"), ("Average", f"{tot / len(d['history']):.1f}"), ("Wickets", sum(b for _, b in d["history"]))], 52, 50)
    x0, x1, top, base = M, W - M, 262, 590
    _bars(p, d["history"], d["total_overs"], x0, x1, top, base)
    slots = max(len(d["history"]), min(int(d["total_overs"]), 20), 5)
    off = len(d["history"]) - len(d["history"][-20:])
    for i in range(slots):
        p.text(x0 + (x1 - x0) * (i + 0.5) / slots, base + 36, i + 1 + off, "text", 24, GREY, "ms")
    return p


def worm(d):
    """Runs of both innings, over by over. a = first innings, b = now."""
    p = Page("match", d, calm=True)
    p.header("The race", d)
    a, b = d["a"], d["b"]
    x0, y0, x1, y1 = M + 62, 210, W - M - 20, 556
    total = int(d["total_overs"])
    ymax = max(a[-1][0], b[-1][0], 10) * 1.10
    _axes(p, x0, y0, x1, y1, total, ymax)
    X = lambda o: x0 + (x1 - x0) * o / total
    Y = lambda r: y1 - (y1 - y0) * r / ymax
    for pts, col, wd in ((a, (200, 206, 220), 5), (b, p.acc, 8)):
        q = [(x0, y1)] + [(X(i + 1), Y(r)) for i, (r, _) in enumerate(pts)]
        p.line(q, col, wd)
        for i, (r, wk) in enumerate(pts):
            for k in range(wk):
                p.dot(X(i + 1), Y(r) - k * 17, 9, RED, INK, 3)
    lead = d["lead"]
    x = M
    for nm, col in ((d["name_b"], p.acc), (d["name_a"], (200, 206, 220))):
        p.box(x, 144, x + 40, 152, 4, col)
        x += 54 + p.text(x + 54, 159, nm, "text", 32, WHITE, max_w=280) + 40
    p.text(W - M, 160, f"{abs(lead)} {'run' if abs(lead) == 1 else 'runs'} {'ahead' if lead > 0 else 'behind'}" if lead else "Dead level",
           "head", 38, p.acc, "rs")
    ex, ey = X(len(b)), Y(b[-1][0])
    p.dot(ex, ey, 12, p.acc, WHITE, 4)
    return p


def chance(d):
    p = Page("match", d, calm=True)
    p.header("Win chance", d)
    now = round(d["points"][-1] * 100)
    w = p.text(M - 6, 236, f"{now}%", "big", 132)
    p.text(M + w + 18, 190, d["name_b"], "head", 38, WHITE, max_w=330)
    p.text(M + w + 18, 234, "to win", "text", 32, GREY)
    p.text(W - M, 236, f"{100 - now}%", "head", 64, GREY, "rs")
    p.text(W - M - _len(f"{100 - now}%", "head", 64) - 18, 232, d["name_a"], "text", 32, GREY, "rs", max_w=240)
    x0, y0, x1, y1 = M, 290, W - M, 580
    total = int(d["total_overs"])
    mid = (y0 + y1) / 2
    X = lambda o: x0 + (x1 - x0) * o / total
    Y = lambda v: y1 - (y1 - y0) * v
    pts = [(X(i), Y(v)) for i, v in enumerate(d["points"])]
    fill = [(pts[0][0], mid)] + pts + [(pts[-1][0], mid)]
    p.shape(fill, p.acc, 70)
    for x in range(int(x0) + 10, int(x1) - 10, 22):
        p.d.line((x, mid, x + 11, mid), fill=LINE, width=2)
    p.line(pts, p.acc, 7)
    p.dot(*pts[-1], 12, WHITE, p.acc, 5)
    k = 1 if total <= 10 else 2
    for o in range(k, total + 1, k):
        p.text(X(o) - (10 if o == total else 0), y1 + 36, o, "text", 23, GREY, "ms")
    p.label(x1, y1 + 66, "Overs", GREY, 19, "rs")
    return p


def phases(d):
    p = Page("match", d, calm=True)
    p.header("Match phases", d)
    n = len(d["phases"])
    gap = 28
    cw = (W - 2 * M - gap * (n - 1)) / n
    for i, (nm, span, runs, wk, balls) in enumerate(d["phases"]):
        x = M + i * (cw + gap)
        p.glass(x, 124, x + cw, 604)
        p.label(x + 34, 178, nm, p.acc, 24)
        p.text(x + 34, 220, span, "text", 28, GREY)
        if balls:
            t = f"{runs}/{wk}"
            p.text(x + 30, 380, t, "big", _fit(t, "big", 120, cw - 60))
            p.text(x + 34, 470, f"{_rate(runs, balls, 6):.1f}", "head", 48, WHITE)
            p.label(x + 34, 506, "Run rate", GREY, 20)
            top = max(0.1, max(_rate(q[2], q[4], 6) for q in d["phases"]))
            p.box(x + 34, 548, x + cw - 34, 558, 5, LINE)
            p.box(x + 34, 548, x + 34 + max(10, (cw - 68) * _rate(runs, balls, 6) / top), 558, 5, p.acc)
        else:
            p.text(x + 34, 380, "Next up", "head", 46, GREY)
    return p


def wickets(d):
    p = Page("bowl", d, calm=True)
    p.header("Fall of wickets", d)
    rows = d["falls"][-10:]
    two = len(rows) > 5
    cols = [rows[:5], rows[5:]] if two else [rows]
    cw = (W - 2 * M - (36 if two else 0)) / len(cols)
    first = len(d["falls"]) - len(rows)
    for c, part in enumerate(cols):
        x = M + c * (cw + 36)
        y = 172
        for i, (runs, nm, how, over) in enumerate(part):
            k = first + c * 5 + i + 1
            p.glass(x, y - 46, x + cw, y + 40, 18)
            p.dot(x + 44, y - 3, 23, RED)
            p.d.text((x + 44, y - 2), str(k), font=_f("head", 25), fill=WHITE, anchor="mm")
            p.text(x + 88, y + 10, runs, "head", 42, WHITE)
            nx = x + 88 + max(84, _len(str(runs), "head", 42) + 24)
            p.text(nx, y + 9, short(nm), "text", 33, WHITE, max_w=(x + cw - 100) - nx - (190 if not two else 0))
            if not two:
                p.text(x + cw - 130, y + 9, how, "text", 28, GREY, "rs")
            p.text(x + cw - 28, y + 9, over, "text", 28, GREY, "rs")
            y += 100
    return p


def compare(d):
    """Both teams after the same number of overs."""
    p = Page("match", d, calm=True)
    p.header(f"After {d['over']} {'over' if d['over'] == 1 else 'overs'}", d)
    a, b = d["a"], d["b"]
    mid = W / 2
    lead = b[1] - a[1]
    for (nm, r, wk), x, an, on in ((b, M, "l", True), (a, W - M, "r", False)):
        p.text(x, 192, nm, "head", 44, p.acc if on else GREY, an + "s", max_w=440)
        p.text(x + (-6 if an == "l" else 6), 356, f"{r}/{wk}", "big", 158 if max(len(str(b[1])), len(str(a[1]))) < 3 else 128, WHITE if on else (206, 212, 226), an + "s")
        p.label(x, 402, "Now" if on else "First innings", GREY, 22, an + "s")
    p.d.line((mid, 150, mid, 410), fill=LINE, width=2)
    t = (f"{abs(lead)} {'run' if abs(lead) == 1 else 'runs'} {'ahead' if lead > 0 else 'behind'}") if lead else "Dead level"
    top = max(a[1], b[1], 1)
    p.box(M, 454, W - M, 468, 7, LINE, 130)
    k = 0.5 + 0.5 * max(-1, min(1, lead / max(12, top * 0.5)))
    p.box(min(mid, M + (W - 2 * M) * k), 454, max(mid, M + (W - 2 * M) * k), 468, 7, p.acc if lead >= 0 else RED)
    p.dot(M + (W - 2 * M) * k, 461, 15, WHITE)
    p.text(mid, 560, t, "big", 68, WHITE, "ms")
    p.text(mid, 616, d["need"], "text", 34, GREY, "ms")
    return p


def need(d):
    p = Page("heat", d)
    p.img.paste(INK, (0, 0), Image.new("L", (W, H), 70))
    p.header(d.get("kicker", "The chase"), d)
    n = str(d["need"])
    size = 330 if len(n) < 3 else 250
    w = p.text(M - 12, 408, n, "big", size)
    p.text(M, 466, "run needed" if d["need"] == 1 else "runs needed", "head", 42, WHITE)
    bx = max(M + w + 54, 520)
    p.text(bx, 262, "from", "text", 40, GREY)
    bw = p.text(bx - 4, 408, d["balls"], "big", 150, p.acc)
    p.text(bx, 466, "ball" if d["balls"] == 1 else "balls", "head", 42, p.acc)
    x = max(bx + max(bw, 150) + 64, 800)
    if x + 200 <= W - M:
        p.glass(x - 34, 196, W - M, 482)
    y = 256
    for nm, r_, b_, on in d["batters"][:2]:
        if x + 200 > W - M:
            break
        p.text(x, y, short(nm), "text", 32, WHITE if on else GREY, max_w=W - M - x - 24)
        p.text(x, y + 50, f"{r_}", "head", 44, WHITE)
        p.text(x + _len(str(r_), "head", 44) + 10, y + 50, f"({b_})", "text", 28, GREY)
        y += 118
    if d.get("win") is not None:
        c = round(d["win"] * 100)
        p.box(M, 556, W - M, 576, 10, WHITE)
        p.box(M, 556, M + max(20, (W - 2 * M) * d["win"]), 576, 10, p.acc)
        p.text(M, 624, f"{d['name_b']}  {c}%", "text", 30, WHITE, max_w=480)
        p.text(W - M, 624, f"{100 - c}%  {d['name_a']}", "text", 30, WHITE, "rs", max_w=480)
    return p


def h2h(d):
    p = Page("match", d, calm=True)
    p.header("Head to head", d)
    p.card(d["bat"][1], 216, 368, 420, 5, short(d["bat"][0]))
    p.card(d["bowl"][1], W - 216, 368, 420, -5, short(d["bowl"][0]))
    cx = W / 2
    r = str(d["runs"])
    p.text(cx, 306, r, "big", 190 if len(r) < 3 else 160, WHITE, "ms")
    p.label(cx, 348, "Run" if d["runs"] == 1 else "Runs", GREY, 25, "ms")
    y = 414
    for lab, v, c in (("Balls", d["balls"], WHITE), ("Fours and sixes", d["bounds"], WHITE), ("Out", d["outs"], RED if d["outs"] else WHITE)):
        p.text(cx - 150, y, lab, "text", 29, GREY)
        p.text(cx + 150, y + 1, v, "head", 34, c, "rs")
        p.d.line((cx - 150, y + 18, cx + 150, y + 18), fill=LINE, width=2)
        y += 56
    p.text(216, 632, short(d["bat"][0]), "text", 29, WHITE, "ms", max_w=330)
    p.text(W - 216, 632, short(d["bowl"][0]), "text", 29, WHITE, "ms", max_w=330)
    return p


def turning(d):
    p = Page("heat", d)
    p.header("Turning point", d)
    p.text(M - 4, 250, f"OVER {d['over']}", "big", 128)
    p.text(M, 322, d["line"], "head", 44, p.acc, max_w=620)
    n = len(d["balls"])
    p.balls(M, 392, d["balls"], 30 if n <= 7 else 23, 12)
    for i, (nm, a, b) in enumerate(d["swing"]):
        y = 496 + i * 72
        p.text(M, y, nm, "text", 32, WHITE, max_w=300)
        p.text(M + 390, y, f"{a}%", "head", 36, GREY, "rs")
        p.line([(M + 410, y - 12), (M + 452, y - 12)], GREY, 4)
        p.shape([(M + 450, y - 22), (M + 466, y - 12), (M + 450, y - 2)], GREY)
        p.text(M + 580, y, f"{b}%", "head", 42, p.acc if b > a else WHITE, "rs")
    p.label(M, 622, "Win chance before and after the over", GREY, 20)
    if d.get("hero"):
        p.card(d["hero"][1], 950, 372, 500, 5, short(d["hero"][0]))
    return p


KINDS = {f.__name__: f for f in (score, batter, bowler, hattrick, wagon, partnership, six, pitchmap, speed, manhattan, worm,
                                 chance, phases, wickets, compare, need, h2h, turning)}


def draw(kind: str, data: dict) -> io.BytesIO:
    p = KINDS[kind](data)
    buf = io.BytesIO()
    p.img.save(buf, "JPEG", quality=90, subsampling=0)
    buf.seek(0)
    return buf
