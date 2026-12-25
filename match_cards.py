"""The pictures shown between overs (and at big moments) of a match: one TV style for all of them.

draw(kind, data) -> io.BytesIO (JPEG 1200x675). match_show.py decides WHICH picture comes and collects its data.

Every data dict may have:
  "team": "Rohan XI", "score": "48/1", "overs": "4.0"      small score line at the top
  "theme": (style, image bytes)                             rcsb match theme (own background + accent colour)
Players come as ("cut", image) = a photo without background, ("card", image) = the whole card, or None.
The scenes in match_art/ (bat, stumps, stadium, pitch, ground ...) are 3D pictures made for this bot.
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
RED, BLUE = (255, 72, 72), (66, 135, 255)
BAT, BOWL, GOLD, HEAT = (118, 178, 255), (255, 122, 96), (236, 208, 158), (255, 184, 84)
# scene -> (accent colour, how dark the text side is, where the picture starts to open up 0..1)
SCENES = {"bat": (BAT, 225, 0.30), "stumps": (BOWL, 225, 0.30), "sky": (BAT, 200, 0.26), "seam": (GOLD, 214, 0.34),
          "seam_red": (BOWL, 214, 0.34), "lights": (GOLD, 215, 0.46), "lights_blue": (BAT, 225, 0.30),
          "lights_gold": (HEAT, 225, 0.30), "lights_split": (GOLD, 0, 0.0), "ground": (BAT, 225, 0.30), "pitch": (BOWL, 225, 0.30)}
SKY_BALL = (587, 219, 28)                                # x, y, radius of the ball in sky.jpg

# cameras of the two measured 3D scenes (metres -> picture)
GROUND = ((1.125, 0.185048, -0.172712, 42.659813), (0.0, 1.364637, 1.462111, 8.18782), (0, 0, 0, 0), (0.0, 0.731055, -0.682318, 168.532608))
PITCH = ((1.28125, 0.211945, -0.158029, 0.58601), (0.0, 1.361535, 1.826059, -18.965385), (0, 0, 0, 0), (0.0, 0.801685, -0.597747, 2.216587))


def _see(cam, x, y, z):
    q = [r[0] * x + r[1] * y + r[2] * z + r[3] for r in cam]
    return (q[0] / q[3] * 0.5 + 0.5) * W, (0.5 - q[1] / q[3] * 0.5) * H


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

    def __init__(self, scene: str, data: dict):
        self.acc = SCENES[scene][0]
        self.scene, self.themed = scene, False
        self.img = _background(scene, data, self)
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
            ImageDraw.Draw(m).ellipse(q, fill=0 if box_w else 255, outline=255 if box_w else None, width=int(box_w * s))
            self.img.paste(col, (x0, y0), m.resize((n, n), Image.LANCZOS))
        self.d = ImageDraw.Draw(self.img)

    def line(self, pts, fill, width=3, alpha=255, s=3):
        pad = int(width) + 3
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
        """What this picture is about, then the score. The same place on every picture."""
        self.box(M, 44, M + 6, 74, 3, self.acc)
        x = M + 20 + self.label(M + 20, 68, kicker, WHITE, 25)
        if data.get("score"):
            x += 26
            self.d.line((x, 48, x, 72), fill=LINE, width=2)
            x += 22
            x += self.text(x, 69, data["score"], "head", 30, WHITE) + 10
            self.text(x, 68, f"({data.get('overs', '')})", "text", 25, GREY)

    def hero(self, player, cx, h=630, max_w=620, name="", light=None):
        """The player himself, standing in the scene. Without a cut-out photo: his card."""
        light = light or self.acc
        kind, pic = player if player else (None, None)
        if kind != "cut":
            ch = int(min(h * 0.78, max_w * 1.05))
            self.card(pic, cx, 325 if self.scene == "lights_split" else H - 40 - ch / 2 if h < 600 else 372, ch, 5 if cx > W / 2 else -5, name)
            return
        k = h / pic.height
        if pic.height > pic.width * 1.55:                # full body: come closer, his legs go out of the picture
            k = min(k * 1.5, max_w * 0.74 / pic.width)
        k = min(k, max_w / pic.width)
        w, hh = max(1, round(pic.width * k)), max(1, round(pic.height * k))
        im = pic.resize((w, hh), Image.LANCZOS)
        top = max(H - hh, H - h) if hh > h else H - hh + 4
        im = im.crop((0, 0, w, min(hh, H - top)))
        hh = im.height
        rgb, a = im.convert("RGB").filter(ImageFilter.UnsharpMask(1.6, 55, 2)), im.getchannel("A")
        x, y, pad = int(cx - w / 2), int(top), 90
        big = Image.new("L", (w + 2 * pad, hh + 2 * pad), 0)
        big.paste(a, (pad, pad))
        small = big.resize((big.width // 4, big.height // 4), Image.BILINEAR)
        glow = small.filter(ImageFilter.GaussianBlur(8.5)).resize(big.size, Image.BILINEAR)
        dark = small.filter(ImageFilter.GaussianBlur(3)).resize(big.size, Image.BILINEAR)
        self.img.paste(tuple(int(v * 0.9) for v in light), (x - pad, y - pad), glow.point(lambda v: int(v * 0.50)))
        self.img.paste((0, 0, 0), (x - pad - 10, y - pad + 14), dark.point(lambda v: int(v * 0.45)))
        # light of the scene on his edges
        inner = a.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.BoxBlur(6))
        edge = ImageChops.multiply(ImageChops.subtract(a, inner).point(lambda v: min(255, int(v * 0.95))), a)
        rgb = Image.composite(ImageChops.screen(rgb, Image.new("RGB", rgb.size, light)), rgb, edge)
        self.img.paste(rgb, (x, y), a)
        f = _foot(w + 240)
        self.img.paste(INK, (x - 120, H - f.height), f)
        self.d = ImageDraw.Draw(self.img)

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


@lru_cache(maxsize=32)
def _foot(w: int, h: int = 170) -> Image.Image:
    """Soft dark mist where the player leaves the picture."""
    up, side = Image.new("L", (1, h)), Image.new("L", (w, 1))
    for i in range(h):
        up.putpixel((0, i), int(240 * (i / h) ** 1.5))
    for i in range(w):
        side.putpixel((i, 0), int(255 * min(1, i / 110, (w - i) / 110)))
    return ImageChops.multiply(up.resize((w, h)), side.resize((w, h)))


@lru_cache(maxsize=14)
def _raw(scene: str) -> Image.Image:
    try:
        return ImageOps.fit(Image.open(ART / f"{scene}.jpg").convert("RGB"), (W, H), Image.LANCZOS)
    except Exception as e:
        print(f"[match cards] scene {scene} missing: {type(e).__name__}: {e}")
        return Image.new("RGB", (W, H), tuple(int(v * 0.16) for v in SCENES[scene][0]))


@lru_cache(maxsize=14)
def _plain(scene: str) -> Image.Image:
    return _shade(_raw(scene), scene)


def _shade(im, scene):
    """Dark behind the text, open where the scene and the player are."""
    _, alpha, start = SCENES[scene]
    im = im.copy()
    if scene == "lights_split":
        im.paste(INK, (0, 0), Image.new("L", (W, H), 60))
        c = Image.new("L", (W, 1))
        for x in range(W):
            c.putpixel((x, 0), int(205 * math.exp(-((x / W - 0.5) / 0.16) ** 2)))
        im.paste(INK, (0, 0), c.resize((W, H)))
    else:
        r = Image.new("L", (W, 1))
        for x in range(W):
            t = x / W
            r.putpixel((x, 0), int(alpha if t < start else max(0, alpha * (1 - (t - start) / 0.42))))
        im.paste(INK, (0, 0), r.resize((W, H)))
    top = Image.new("L", (1, H))
    for y in range(H):
        top.putpixel((0, y), int(max(0, 150 * (1 - y / 140))))
    im.paste(INK, (0, 0), top.resize((W, H)))
    return im


def _background(scene, data, page):
    th = data.get("theme")
    if th and th[0] and th[1]:
        try:
            import match_theme
            pal = match_theme.palette(th[0])
            page.acc = pal["line"]
            if scene not in ("ground", "pitch"):         # those two are measured pictures: they always stay
                page.themed = True
                return _shade(match_theme.backdrop(th[1], (W, H), blur=1.5, dark=0.22, tint=pal["tint"]), scene)
        except Exception as e:
            print(f"[match cards] theme skipped: {type(e).__name__}: {e}")
    return _plain(scene).copy()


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
    """The normal scoreboard, with the star of the over."""
    p = Page("seam", d)
    p.hero(d.get("hero"), 935, 612, 560, short(d.get("hero_name", "")))
    p.header(f"End of over {d['over']}", {})
    p.text(M, 158, d["team"], "head", 50, WHITE, max_w=560)
    p.text(M - 6, 318, d["score"], "big", 168 if len(d["score"]) < 6 else 140)
    p.label(M, 366, f"{d['overs']} of {d['total_overs']} overs", GREY, 25)
    n = len(d["balls"])
    r = 25 if n <= 8 else (20 if n <= 10 else 17)
    x = p.balls(M, 424, d["balls"], r, 10)
    p.text(x + 6, 437, d["over_runs"], "head", 38, p.acc)
    y = 506
    for nm, r_, b_, on in d["batters"][:2]:
        p.text(M, y, short(nm), "text", 32, WHITE if on else GREY, max_w=300)
        p.text(M + 372, y + 1, r_, "head", 38, WHITE, "rs")
        p.text(M + 382, y, b_, "text", 25, GREY)
        y += 45
    p.d.line((M, 571, M + 470, 571), fill=LINE, width=2)
    if d.get("bowler"):
        nm, o_, r_, w_ = d["bowler"]
        fig = f"{w_}/{r_}"
        p.text(M, 614, short(nm), "text", 32, WHITE, max_w=372 - _len(fig, "head", 38) - 16)
        p.text(M + 372, 615, fig, "head", 38, p.acc, "rs")
        p.text(M + 382, 614, o_, "text", 25, GREY)
    p.text(M, 655, d["line"], "text", 24, GREY, max_w=560)
    return p


def batter(d):
    p = Page("bat", d)
    p.hero(d.get("card"), 945, 636, 620, short(d["name"]))
    p.header(d.get("kicker", "At the crease"), d)
    p.text(M, 178, short(d["name"]), "head", 56, WHITE, max_w=540)
    r = str(d["runs"])
    size = 232 if len(r) < 3 else 178
    w = p.text(M - 8, 400, r, "big", size)
    p.text(M + w + 14, 340, "runs", "text", 40, GREY)
    p.text(M + w + 14, 396, f"off {d['balls']}", "head", 46, p.acc)
    p.stats(M, 506, [("Fours", d["fours"]), ("Sixes", d["sixes"]), ("Strike rate", f"{_rate(d['runs'], d['balls'], 100):.1f}")])
    p.box(M, 588, M + 460, 598, 5, LINE)
    p.box(M, 588, M + max(10, 460 * min(1, d["share"] / 100)), 598, 5, p.acc)
    p.text(M, 634, f"{d['share']}% of the team's runs", "text", 27, GREY)
    return p


def bowler(d):
    p = Page("stumps", d)
    p.hero(d.get("card"), 940, 636, 600, short(d["name"]))
    p.header(d.get("kicker", "With the ball"), d)
    p.text(M, 178, short(d["name"]), "head", 56, WHITE, max_w=560)
    t = f"{d['wickets']}/{d['runs']}"
    p.text(M - 8, 384, t, "big", _fit(t, "big", 212, 480))
    p.stats(M, 488, [("Overs", d["spell"]), ("Economy", f"{_rate(d['runs'], d['balls'], 6):.1f}"), ("Dots", d["dots"])])
    p.label(M, 580, "Last over", GREY, 21)
    n = len(d["last"])
    p.balls(M, 622, d["last"], 25 if n <= 8 else 19, 11)
    return p


def hattrick(d):
    p = Page("stumps", d)
    p.hero(d.get("card"), 960, 636, 560, short(d["name"]))
    p.header("Two in two", d)
    p.text(M - 4, 250, "HAT-TRICK", "big", 96)
    p.text(M - 4, 350, "BALL", "big", 96, p.acc)
    p.text(M, 428, f"{short(d['name'])} is one ball away", "text", 33, WHITE, max_w=580)
    p.label(M, 506, "Already gone", GREY, 21)
    for i, v in enumerate(d["victims"][-2:]):
        p.dot(M + 9, 544 + 54 * i, 9, RED)
        p.text(M + 34, 556 + 54 * i, short(v), "text", 36, WHITE, max_w=480)
    return p


# batter at (0, 0) facing the camera, right handed: off side = left, straight = towards us, behind = far end
SIDE = {"Straight": -90, "Off Side": 180, "Leg Side": 0, "Behind": 90}


def wagon(d):
    p = Page("ground", d)
    small = (190, 200, 214)
    for side, runs, seed in sorted(d["shots"], key=lambda s: s[1]):
        rng = random.Random(seed)
        a = math.radians(SIDE.get(side, -90) + rng.uniform(-37, 37))
        r = 70 if runs >= 4 else rng.uniform(22, 38) + 5 * (runs - 1)
        if runs == 6:
            r = rng.uniform(76, 84)
        x, y, up = r * math.cos(a), r * math.sin(a), {6: rng.uniform(22, 32), 4: 1.2}.get(runs, 0.5)
        q = [_see(GROUND, x * t, y * t, up * 4 * t * (1 - t) + 0.4) for t in [i / 24 for i in range(25)]]
        if runs == 6:
            p.line([_see(GROUND, 0, 0, 0.2), _see(GROUND, x * 0.88, y * 0.88, 0.2)], (0, 0, 0), 4, 90, 2)
        col, wd = {6: (WHITE, 5), 4: (p.acc, 4)}.get(runs, (small, 2))
        if runs >= 4:
            p.line(q, INK, wd + 3, 110, 2)
        p.line(q, col, wd, 255 if runs >= 4 else 190, 2)
        if runs >= 4:
            p.dot(*q[-1], 8, col, INK, 2)
    p.header("Wagon wheel", d)
    p.text(M, 178, short(d["name"]), "head", 56, WHITE, max_w=430)
    p.text(M, 232, f"{d['runs']} off {d['balls']}", "text", 36, GREY)
    y = 318
    for lab, n, col in (("Sixes", d["sixes"], WHITE), ("Fours", d["fours"], p.acc), ("Ones, twos, threes", d["small"], (150, 162, 186))):
        p.box(M, y - 20, M + 44, y - 12, 4, col)
        p.text(M + 64, y, lab, "text", 31, WHITE)
        p.text(M + 366, y + 1, n, "head", 36, WHITE, "rs")
        y += 58
    side, pct = d["best"]
    p.label(M, 552, "Favourite area", GREY, 21)
    w = p.text(M, 606, {"Leg Side": "Leg side", "Off Side": "Off side", "Straight": "Down the ground", "Behind": "Behind"}[side], "head", 40, WHITE)
    p.text(M + w + 24, 606, f"{pct}%", "head", 40, p.acc)
    return p


# name, from, to (metres down the pitch, the batter is at 20), colour
ZONES = (("Short", 8.5, 12.6, (255, 214, 120)), ("Good length", 12.6, 15.4, (255, 122, 96)),
         ("Full", 15.4, 18.2, (118, 190, 255)), ("Yorker", 18.2, 20.0, (210, 140, 255)))


def pitchmap(d):
    p = Page("pitch", d)
    for nm, a, b, c in ZONES:
        q = [_see(PITCH, x, y, 0.03) for x, y in ((-1.5, a), (1.5, a), (1.5, b), (-1.5, b))]
        p.shape(q, c, 78)
        p.line(q[:2], c, 2)
        x, y = _see(PITCH, -1.5, (a + b) / 2, 0)
        p.label(x - 20, y + 7, nm, WHITE, 20, "rs")
    marks = []
    for zone, res, seed in d["dots_on"]:
        rng = random.Random(seed)
        z = next(z for z in ZONES if z[0] == zone)
        marks.append((z[1] + (z[2] - z[1]) * rng.uniform(0.14, 0.88), max(-1.2, min(1.2, rng.gauss(0.05, 0.42))), res))
    for y, x, res in sorted(marks, key=lambda m: (m[2] == "W", -m[0])):
        X, Y = _see(PITCH, x, y, 0.05)
        c = {"W": RED, "4": BLUE, "6": BLUE}.get(res, WHITE)
        s = 13 + (20 - y) * 0.35
        p.dot(X + 2, Y + 4, s, (20, 14, 8))
        p.dot(X, Y, s, c, INK if c == WHITE else WHITE, 2)
    p.header("Pitch map", d)
    p.text(M, 178, short(d["name"]), "head", 56, WHITE, max_w=440)
    p.text(M, 232, f"{d['wickets']}/{d['runs']} in {d['spell']} overs", "text", 36, GREY)
    y, tot = 322, max(1, sum(d["zones"].values()))
    for nm, _, _, c in ZONES:
        n = d["zones"].get(nm, 0)
        p.text(M, y, nm, "text", 31, WHITE)
        p.text(M + 380, y + 1, f"{round(100 * n / tot)}%", "head", 34, WHITE, "rs")
        p.box(M, y + 14, M + 380, y + 22, 4, LINE)
        if n:
            p.box(M, y + 14, M + max(8, 380 * n / tot), y + 22, 4, c)
        y += 64
    x = M
    for lab, col in (("Wicket", RED), ("Boundary", BLUE), ("Other", WHITE)):
        p.dot(x + 10, 616, 10, col, WHITE, 2)
        x += 32 + p.text(x + 30, 625, lab, "text", 25, GREY) + 28
    return p


def partnership(d):
    p = Page("lights_blue", d)
    a, b = d["pair"][0], d["pair"][1]
    p.hero(b[3], 1000, 540, 400, short(b[0]))
    p.hero(a[3], 785 if a[3] and a[3][0] == "cut" else 838, 560, 400, short(a[0]))
    p.header("Partnership", d)
    r = str(d["runs"])
    w = p.text(M - 8, 306, r, "big", 232 if len(r) < 3 else 178)
    p.text(M + w + 14, 246, "runs", "text", 40, GREY)
    p.text(M + w + 14, 302, f"off {d['balls']}", "head", 46, p.acc)
    y, top = 404, max(1, max(x[1] for x in d["pair"]))
    for i, (nm, r_, b_, _) in enumerate(d["pair"]):
        ww = _len(f" ({b_})", "text", 28)
        p.text(M, y, short(nm), "text", 36, WHITE, max_w=460 - ww - _len(str(r_), "head", 42) - 16)
        p.text(M + 460, y, f" ({b_})", "text", 28, GREY, "rs")
        p.text(M + 460 - ww, y + 1, r_, "head", 42, WHITE, "rs")
        p.box(M, y + 20, M + 460, y + 32, 6, LINE)
        p.box(M, y + 20, M + max(12, 460 * r_ / top), y + 32, 6, p.acc if i == 0 else WHITE)
        y += 104
    p.text(M, 626, f"Run rate {_rate(d['runs'], d['balls'], 6):.1f}", "text", 28, GREY)
    return p


def six(d):
    p = Page("sky", d)
    if not p.themed:
        bx, by, r = SKY_BALL
        n = 30
        q = [(bx - (bx - 20) * i / n, by + 470 * (i / n) ** 1.7) for i in range(n + 1)]
        for i in range(n):
            p.line([q[i], q[i + 1]], (170, 208, 255), max(2, int(15 * (1 - i / n))), int(150 * (1 - i / n) ** 1.3) + 8, 2)
        m = Image.new("L", (r * 2 + 8, r * 2 + 8), 0)
        ImageDraw.Draw(m).ellipse((4, 4, r * 2 + 3, r * 2 + 3), fill=255)
        box = (bx - r - 4, by - r - 4)
        p.img.paste(_raw("sky").crop((*box, box[0] + m.width, box[1] + m.height)), box, m.filter(ImageFilter.GaussianBlur(1)))
        p.d = ImageDraw.Draw(p.img)
    p.hero(d.get("card"), 945, 600, 540, short(d["name"]))
    p.header("Biggest six so far", d)
    size = 250 if d["metres"] < 100 else 196
    w = p.text(M - 8, 430, d["metres"], "big", size)
    p.text(M + w + 12, 428, "metres", "head", 44, p.acc)
    p.text(M, 520, short(d["name"]), "head", 50, WHITE, max_w=580)
    p.text(M, 574, f"off {short(d['bowler'])}, over {d['over']}", "text", 33, GREY, max_w=580)
    return p


def speed(d):
    p = Page("seam_red", d)
    p.hero(d.get("card"), 955, 620, 540, short(d["name"]))
    p.header("Speed gun", d)
    p.text(M, 172, short(d["name"]), "head", 52, WHITE, max_w=580)
    w = p.text(M - 6, 314, f"{d['top']:.1f}", "big", 150)
    p.text(M + w + 10, 312, "km/h", "head", 40, p.acc)
    p.label(M, 362, "Fastest ball of the over", GREY, 22)
    vals = d["speeds"][:8]
    lo, hi = min(v for v, _ in vals) - 12, max(v for v, _ in vals)
    y, step = 420, min(42, 222 / max(1, len(vals)))
    for i, (v, nm) in enumerate(vals):
        best = v == hi
        p.text(M, y + 9, i + 1, "text", 24, GREY)
        p.box(M + 34, y - 8, M + 334, y + 8, 8, LINE, 150)
        p.box(M + 34, y - 8, M + 34 + max(16, 300 * (v - lo) / (hi - lo + 1e-6)), y + 8, 8, p.acc if best else WHITE)
        p.text(M + 350, y + 9, f"{v:.0f}", "head", 26, p.acc if best else WHITE)
        p.text(M + 412, y + 9, nm, "text", 23, GREY, max_w=170)
        y += step
    return p


CHART_R = 780            # the charts end here, the player stands to the right


def _axes(p, x0, y0, x1, y1, xmax, ymax):
    step = next(s for s in (5, 10, 20, 25, 50, 100) if ymax / s <= 5)
    v = 0
    while v <= ymax:
        y = y1 - (y1 - y0) * v / ymax
        p.d.line((x0, y, x1, y), fill=(58, 64, 82) if v else LINE, width=2)
        p.text(x0 - 12, y + 8, v, "text", 23, GREY, "rs")
        v += step
    _overs_row(p, x0, x1, y1 + 34, xmax)


def _overs_row(p, x0, x1, y, total):
    k = 1 if total <= 10 else 2
    for o in range(k, total + 1, k):
        p.text(x0 + (x1 - x0) * o / total, y, o, "text", 23, GREY, "ms")
    p.label(x0, y + 36, "Overs", GREY, 19)


def manhattan(d):
    p = Page("lights", d)
    p.hero(d.get("hero"), 985, 600, 420, short(d.get("hero_name", "")))
    p.header("Runs in every over", d)
    hist = d["history"]
    best = max(hist, key=lambda h: h[0])[0]
    p.stats(M, 172, [("Best over", best), ("Average", f"{sum(a for a, _ in hist) / len(hist):.1f}"), ("Wickets", sum(b for _, b in hist))], 52, 50)
    x0, x1, top, base = M, CHART_R, 262, 590
    slots = max(len(hist), min(int(d["total_overs"]), 20), 5)
    shown = hist[-20:]
    sw = (x1 - x0) / slots
    bw = min(sw * 0.64, 70)
    peak = max(10, max(a for a, _ in shown))
    off = len(hist) - len(shown)
    for i in range(slots):
        cx = x0 + sw * (i + 0.5)
        if slots <= 10 or i % 2 == 1:
            p.text(cx, base + 34, i + 1 + off, "text", 23, GREY, "ms")
        if i >= len(shown):
            p.box(cx - bw / 2, base - 4, cx + bw / 2, base, 2, LINE)
            continue
        a, wk = shown[i]
        h = max(5, (base - top - 58) * a / peak)
        last = i == len(shown) - 1
        p.box(cx - bw / 2, base - h, cx + bw / 2, base, min(6, h / 2), p.acc if last else (226, 231, 242), 255 if last else 220)
        p.text(cx, base - h - 9, a, "head", 30 if slots <= 10 else 19, WHITE, "ms")
        r = 7 if slots <= 10 else 5
        for k in range(min(4, wk)):
            p.dot(cx, base - h - (48 if slots <= 10 else 34) - k * (r * 2 + 3), r, RED)
    return p


def worm(d):
    """Runs of both innings, over by over. a = first innings, b = now."""
    p = Page("lights", d)
    p.hero(d.get("hero"), 1000, 600, 400, short(d.get("hero_name", "")))
    p.header("The race", d)
    a, b, lead = d["a"], d["b"], d["lead"]
    t = f"{abs(lead)} {'run' if abs(lead) == 1 else 'runs'} {'ahead' if lead > 0 else 'behind'}" if lead else "Dead level"
    p.text(M, 172, t, "big", 62, WHITE, max_w=CHART_R - M)
    x0, y0, x1, y1 = M + 52, 276, CHART_R, 560
    total = int(d["total_overs"])
    ymax = max(a[-1][0], b[-1][0], 10) * 1.10
    _axes(p, x0, y0, x1, y1, total, ymax)
    X = lambda o: x0 + (x1 - x0) * o / total
    Y = lambda r: y1 - (y1 - y0) * r / ymax
    grey = (200, 206, 220)
    for pts, col, wd in ((a, grey, 5), (b, p.acc, 8)):
        p.line([(x0, y1)] + [(X(i + 1), Y(r)) for i, (r, _) in enumerate(pts)], col, wd)
        for i, (r, wk) in enumerate(pts):
            for k in range(wk):
                p.dot(X(i + 1), Y(r) - k * 16, 8, RED, INK, 3)
    p.dot(X(len(b)), Y(b[-1][0]), 12, p.acc, WHITE, 4)
    x = M
    for nm, col in ((d["name_b"], p.acc), (d["name_a"], grey)):
        p.box(x, 218, x + 36, 226, 4, col)
        x += 50 + p.text(x + 50, 233, nm, "text", 30, WHITE, max_w=240) + 36
    return p


def chance(d):
    p = Page("lights", d)
    p.hero(d.get("hero"), 1000, 600, 400, short(d.get("hero_name", "")))
    p.header("Win chance", d)
    now = round(d["points"][-1] * 100)
    w = p.text(M - 6, 226, f"{now}%", "big", 124)
    p.text(M + w + 18, 180, d["name_b"], "head", 36, WHITE, max_w=CHART_R - M - w - 18)
    p.text(M + w + 18, 224, f"{d['name_a']}  {100 - now}%", "text", 30, GREY, max_w=CHART_R - M - w - 18)
    x0, y0, x1, y1 = M, 290, CHART_R, 566
    total = int(d["total_overs"])
    mid = (y0 + y1) / 2
    q = [(x0 + (x1 - x0) * i / total, y1 - (y1 - y0) * v) for i, v in enumerate(d["points"])]
    p.shape([(q[0][0], mid)] + q + [(q[-1][0], mid)], p.acc, 80)
    for y in (y0, y1):
        p.d.line((x0, y, x1, y), fill=(58, 64, 82), width=2)
    for x in range(x0, x1 - 8, 22):
        p.d.line((x, mid, x + 11, mid), fill=LINE, width=2)
    p.line(q, p.acc, 7)
    p.dot(*q[-1], 12, WHITE, p.acc, 5)
    _overs_row(p, x0, x1, y1 + 34, total)
    return p


def phases(d):
    p = Page("lights", d)
    p.header("Match phases", d)
    n, gap = len(d["phases"]), 28
    cw = (W - 2 * M - gap * (n - 1)) / n
    top = max(0.1, max(_rate(q[2], q[4], 6) for q in d["phases"]))
    for i, (nm, span, runs, wk, balls) in enumerate(d["phases"]):
        x = M + i * (cw + gap)
        p.glass(x, 124, x + cw, 604)
        p.label(x + 34, 178, nm, p.acc, 24)
        p.text(x + 34, 220, span, "text", 28, GREY)
        if not balls:
            p.text(x + 34, 380, "Next up", "head", 46, GREY)
            continue
        t = f"{runs}/{wk}"
        p.text(x + 30, 380, t, "big", _fit(t, "big", 120, cw - 60))
        p.text(x + 34, 470, f"{_rate(runs, balls, 6):.1f}", "head", 48, WHITE)
        p.label(x + 34, 506, "Run rate", GREY, 20)
        p.box(x + 34, 548, x + cw - 34, 558, 5, LINE)
        p.box(x + 34, 548, x + 34 + max(10, (cw - 68) * _rate(runs, balls, 6) / top), 558, 5, p.acc)
    return p


def wickets(d):
    p = Page("stumps", d)
    dark = Image.new("L", (W, 1))
    for x in range(W):
        dark.putpixel((x, 0), int(185 * max(0, min(1, (860 - x) / 160))))
    p.img.paste(INK, (0, 0), dark.resize((W, H)))        # the list runs over the stumps: keep it readable
    p.hero(d.get("hero"), 985, 620, 430, short(d.get("hero_name", "")))
    p.header("Fall of wickets", d)
    rows = d["falls"][-10:]
    step = min(92, 540 / max(1, len(rows)))
    k = min(1.0, step / 92 + 0.10)
    first, x1, y = len(d["falls"]) - len(rows), 720, 124 + step / 2
    for i, (runs, nm, how, over) in enumerate(rows):
        r = 22 * k
        p.dot(M + r, y, r, RED)
        p.d.text((M + r, y + 1), str(first + i + 1), font=_f("head", int(24 * k)), fill=WHITE, anchor="mm")
        yy = y + 12 * k
        p.text(M + 150 * k, yy, runs, "head", int(40 * k), WHITE, "rs")
        p.text(M + 172 * k, yy, short(nm), "text", int(34 * k), WHITE, max_w=x1 - 200 - M - 172 * k)
        p.text(x1 - 78, yy, how, "text", int(26 * k), GREY, "rs")
        p.text(x1, yy, over, "text", int(26 * k), GREY, "rs")
        if i < len(rows) - 1:
            p.d.line((M, y + step / 2, x1, y + step / 2), fill=(58, 60, 74), width=2)
        y += step
    return p


def _versus(d, left, right, kicker):
    p = Page("lights_split", d)
    l, r = (BAT, BOWL) if not p.themed else (p.acc, WHITE)
    p.hero(left[1], 205, 540, 390, short(left[0]), l)
    p.hero(right[1], W - 205, 540, 390, short(right[0]), r)
    p.header(kicker, d)
    return p


def compare(d):
    """Both teams after the same number of overs, each with its best batter."""
    a, b = d["a"], d["b"]
    p = _versus(d, d["hero_b"], d["hero_a"], f"After {d['over']} {'over' if d['over'] == 1 else 'overs'}")
    cx, lead = W / 2, b[1] - a[1]
    p.text(cx, 306, abs(lead) if lead else "LEVEL", "big", (190 if abs(lead) < 100 else 150) if lead else 96, WHITE, "ms")
    if lead:
        p.text(cx, 360, f"{'run' if abs(lead) == 1 else 'runs'} {'ahead' if lead > 0 else 'behind'}", "head", 42, p.acc if lead > 0 else BOWL, "ms")
    p.text(cx, 440, f"Need {d['need']}", "text", 34, WHITE, "ms")
    p.text(cx, 482, f"from {d['left']} {'ball' if d['left'] == 1 else 'balls'}", "text", 34, GREY, "ms")
    for x, an, (nm, r, w), lab in ((M, "ls", b, "Now"), (W - M, "rs", a, "First innings")):
        p.text(x, 594, nm, "text", 30, WHITE, an, max_w=420)
        p.text(x, 646, f"{r}/{w}", "head", 52, WHITE, an)
        ww = _len(f"{r}/{w}", "head", 52) + 14
        p.label(x + (ww if an == "ls" else -ww), 645, lab, GREY, 19, an)
    return p


def h2h(d):
    p = _versus(d, d["bat"], d["bowl"], "Head to head")
    cx, r = W / 2, str(d["runs"])
    p.text(cx, 300, r, "big", 190 if len(r) < 3 else 160, WHITE, "ms")
    p.label(cx, 342, "Run" if d["runs"] == 1 else "Runs", GREY, 25, "ms")
    y = 410
    for lab, v, c in (("Balls", d["balls"], WHITE), ("Fours and sixes", d["bounds"], WHITE), ("Out", d["outs"], RED if d["outs"] else WHITE)):
        p.text(cx - 150, y, lab, "text", 29, GREY)
        p.text(cx + 150, y + 1, v, "head", 34, c, "rs")
        p.d.line((cx - 150, y + 18, cx + 150, y + 18), fill=LINE, width=2)
        y += 56
    p.text(M, 644, short(d["bat"][0]), "head", 34, WHITE, max_w=470)
    p.text(W - M, 644, short(d["bowl"][0]), "head", 34, WHITE, "rs", max_w=470)
    return p


def need(d):
    p = Page("lights_gold", d)
    p.hero(d.get("hero"), 955, 612, 500, short(d.get("hero_name", "")))
    p.header(d.get("kicker", "The chase"), d)
    n = str(d["need"])
    w = p.text(M - 12, 408, n, "big", 320 if len(n) < 3 else 210)
    p.text(M, 466, "run needed" if d["need"] == 1 else "runs needed", "head", 42)
    bx = max(M + w + 44, 400)
    p.text(bx, 262, "from", "text", 40, (225, 228, 236))
    p.text(bx - 4, 408, d["balls"], "big", 150 if d["balls"] < 10 else 110, p.acc)
    p.text(bx, 466, "ball" if d["balls"] == 1 else "balls", "head", 42, p.acc)
    if d.get("win") is not None:
        c = round(d["win"] * 100)
        p.box(M, 556, 640, 576, 10, WHITE)
        p.box(M, 556, M + max(20, 580 * d["win"]), 576, 10, p.acc)
        p.text(M, 624, f"{d['name_b']}  {c}%", "text", 30, WHITE, max_w=440)
        p.text(640, 624, f"{100 - c}%", "text", 30, WHITE, "rs")
    return p


def turning(d):
    p = Page("lights_gold", d)
    nm, pic = d["hero"] if d.get("hero") else ("", None)
    p.hero(pic, 955, 620, 520, short(nm))
    p.header("Turning point", d)
    p.text(M - 4, 250, f"OVER {d['over']}", "big", 118)
    p.text(M, 322, d["line"], "head", 42, p.acc, max_w=600)
    n = len(d["balls"])
    p.balls(M, 392, d["balls"], 30 if n <= 7 else 22, 12 if n <= 7 else 9)
    for i, (t, a, b) in enumerate(d["swing"]):
        y = 496 + i * 72
        p.text(M, y, t, "text", 32, WHITE, max_w=280)
        p.text(M + 370, y, f"{a}%", "head", 36, GREY, "rs")
        p.line([(M + 390, y - 12), (M + 430, y - 12)], GREY, 4)
        p.shape([(M + 428, y - 22), (M + 444, y - 12), (M + 428, y - 2)], GREY)
        p.text(M + 556, y, f"{b}%", "head", 42, p.acc if b > a else WHITE, "rs")
    p.label(M, 622, "Win chance before and after the over", GREY, 20)
    return p


KINDS = {f.__name__: f for f in (score, batter, bowler, hattrick, wagon, partnership, six, pitchmap, speed, manhattan, worm,
                                 chance, phases, wickets, compare, need, h2h, turning)}


def draw(kind: str, data: dict) -> io.BytesIO:
    p = KINDS[kind](data)
    buf = io.BytesIO()
    p.img.save(buf, "JPEG", quality=90, subsampling=0)
    buf.seek(0)
    return buf
