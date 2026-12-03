"""TOTY card design (theme "toty"): royal blue + polished gold, straight rectangle.

Entry point: build(card_row, fg_image, role) -> io.BytesIO (PNG, 1037 x 1517).
Panel look: DEFAULT_STYLE (below) picks one of six panel styles; the TOTY wordmark comes from toty_logo.png
(keep it next to this file).
Called from card_style2 / card_full for every card whose s2_theme is "toty".

Look: the card's own background full-bleed (set with /cardstats background:..., /cardbg or the event
background; a card with none uses the classic template background, and a built-in blue + gold
backdrop if even that is missing), the player cutout fading into a dark navy foot, a dark glass
stats panel with a gold edge (it blurs and darkens what is behind it, so any text baked into the
background never shows through the numbers), gold name / numbers, OVR in a gold hexagon, a gold
double border. Static layers are built once per process; only the player and the text change.
"""
from __future__ import annotations

import io
import math
import random
import threading
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps

import card_image as ci
import card_winter as cw
from card_narratives import ROLE_CARD_WORD

W, H = ci.CANVAS_W, ci.CANVAS_H            # 1037 x 1517
NAVY = (5, 12, 40)
GOLD = (236, 190, 86)
GOLD_HI = (255, 236, 168)
GOLD_MID = (240, 198, 96)
GOLD_DK = (168, 118, 36)
PALE = (214, 226, 250)                     # small labels
FOOT_FROM = 960                            # the dark foot starts here and gets darker towards the bottom
FOOT_ALPHA = 175

LOGO_FILE = Path(__file__).with_name("toty_logo.png")   # the metallic TOTY wordmark (transparent PNG)

TAG_TEXT = "TOTY"
TAG_SUB = "TEAM OF THE YEAR"

_LOGO: list = []
_LOCK = threading.Lock()
_STATIC: dict = {}


# ── small helpers ────────────────────────────────────────────────────────────
def _gold_gradient(size, top=(255, 242, 190), mid=(250, 214, 112), bot=(226, 172, 66)):
    w, h = size
    col = Image.new("RGB", (1, max(2, h)))
    for y in range(col.height):
        t = y / (col.height - 1)
        if t < 0.45:
            a, b, k = top, mid, t / 0.45
        else:
            a, b, k = mid, bot, (t - 0.45) / 0.55
        col.putpixel((0, y), tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3)))
    return col.resize((max(1, w), max(2, h)), Image.BILINEAR).convert("RGBA")


def _gold_text(comp, xy, text, fnt, anchor="mm", stroke=3, glow=9, glow_alpha=0.65):
    """Text filled with a gold gradient, a dark outline and a soft gold glow."""
    d0 = ImageDraw.Draw(comp)
    x0, y0, x1, y1 = (int(v) for v in d0.textbbox(xy, text, font=fnt, anchor=anchor, stroke_width=stroke))
    pad = glow * 3 + 6
    ox, oy = x0 - pad, y0 - pad
    w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text((xy[0] - ox, xy[1] - oy), text, font=fnt, fill=255, anchor=anchor)
    halo = Image.new("RGBA", (w, h), GOLD + (0,))
    halo.putalpha(mask.filter(ImageFilter.GaussianBlur(glow)).point(lambda v: int(v * glow_alpha)))
    cw._paste(comp, halo, (ox, oy))
    if stroke:
        edge = mask.filter(ImageFilter.MaxFilter(2 * stroke + 1))
        dark = Image.new("RGBA", (w, h), NAVY + (0,))
        dark.putalpha(edge.point(lambda v: int(v * 0.95)))
        cw._paste(comp, dark, (ox, oy))
    fill = _gold_gradient((w, h))
    fill.putalpha(mask)
    cw._paste(comp, fill, (ox, oy))


def _hex_points(cx, cy, r):
    return [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a)))
            for a in (-90, -30, 30, 90, 150, 210)]


def _radial(size, center, radius, color, power=2.0):
    return cw._radial(size, center, radius, color, power)


# ── static layers ────────────────────────────────────────────────────────────
def _fallback_bg() -> Image.Image:
    """Built-in blue + gold backdrop (only when the card has no background at all)."""
    g = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / (H - 1)
        if t < 0.55:
            a, b, k = (6, 16, 62), (14, 52, 140), t / 0.55
        else:
            a, b, k = (14, 52, 140), (4, 10, 36), (t - 0.55) / 0.45
        g.putpixel((0, y), tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3)))
    bg = g.resize((W, H)).convert("RGBA")
    rnd = random.Random(21)
    bg.alpha_composite(_radial((W, H), (360, 470), 640, (70, 130, 255), 1.7))
    bg.alpha_composite(_radial((W, H), (360, 470), 280, (170, 210, 255), 2.2))
    arcs = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ad = ImageDraw.Draw(arcs)
    for i in range(9):                                       # gold orbit rings around the glow
        r = 190 + i * 62
        ad.ellipse((360 - r, 470 - r * 0.78, 360 + r, 470 + r * 0.78), outline=GOLD + (rnd.randint(90, 190),),
                   width=rnd.choice([2, 3, 5]))
    arcs = arcs.rotate(-18, center=(360, 470), resample=Image.BICUBIC)
    bg.alpha_composite(arcs.filter(ImageFilter.GaussianBlur(5)))
    bg.alpha_composite(arcs)
    dust = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dust)
    for _ in range(170):
        x, y = rnd.uniform(0, W), rnd.uniform(0, H * 0.78)
        r = rnd.choice([1.2, 1.8, 2.6, 3.4])
        dd.ellipse((x - r, y - r, x + r, y + r), fill=GOLD_HI + (rnd.randint(110, 230),))
    bg.alpha_composite(dust.filter(ImageFilter.GaussianBlur(0.8)))
    return bg


def _logo():
    """The TOTY wordmark, cropped to its pixels; None if the file is missing (the panel then stays plain)."""
    if not _LOGO:
        try:
            im = Image.open(LOGO_FILE).convert("RGBA")
            bb = im.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()
            _LOGO.append(im.crop(bb) if bb else im)
        except Exception as e:
            print(f"[card_toty] logo skipped ({type(e).__name__}: {e})")
            _LOGO.append(None)
    return _LOGO[0]


def _sparkle(draw, cx, cy, r, alpha):
    """Four-point gold star."""
    pts = [(cx, cy - r), (cx + r * 0.22, cy - r * 0.22), (cx + r, cy), (cx + r * 0.22, cy + r * 0.22),
           (cx, cy + r), (cx - r * 0.22, cy + r * 0.22), (cx - r, cy), (cx - r * 0.22, cy - r * 0.22)]
    draw.polygon(pts, fill=GOLD_HI + (alpha,))


# ── panel styles ─────────────────────────────────────────────────────────────
# Every number below is measured from the panel's own top edge. The panel always ends at H - 52.
PANEL_BOTTOM = H - 52
STYLES = {
    # 1 - one clean rounded glass box, thin gold edge, wordmark between two gold rules
    "glass": dict(label="Clean Glass", top=1048, mx=52, blur=24, tint=(5, 12, 46, 180), shine=True,
                  name=64, role=114, logo_y=172, logo_h=66, rule_y=172, stats=300, lab=80,
                  brackets=False, sparkles=True),
    # 2 - gold plate: thick gold frame, cut corners
    "plate": dict(label="Gold Plate", top=1040, mx=48, blur=26, tint=(4, 10, 40, 214), shine=False,
                  name=72, role=122, logo_y=180, logo_h=66, rule_y=180, stats=304, lab=80,
                  brackets=False, sparkles=True),
    # 3 - no box: the card's foot melts into navy, gold hairline at the bottom
    "fade": dict(label="Fade Out", top=1000, mx=30, blur=20, tint=(3, 9, 36, 205), shine=False,
                 name=112, role=162, logo_y=222, logo_h=70, rule_y=222, stats=350, lab=80,
                 brackets=False, sparkles=True),
    # 4 - separate tiles: name plate on top, three stat tiles below
    "tiles": dict(label="Stat Tiles", top=1040, mx=52, blur=22, tint=(6, 14, 52, 190), shine=True,
                  name=52, role=98, logo_y=160, logo_h=54, rule_y=160, stats=318, lab=84,
                  brackets=False, sparkles=False),
    # 5 - gold ribbon with the name, glass panel under it
    "ribbon": dict(label="Gold Ribbon", top=1034, mx=52, blur=24, tint=(5, 12, 46, 190), shine=True,
                   name=50, role=132, logo_y=192, logo_h=64, rule_y=192, stats=322, lab=82,
                   brackets=False, sparkles=True),
    # 6 - art-deco panel, the wordmark sits in a tab that rises out of the top edge
    "crest": dict(label="Deco Crest", body_top=76, tab=(262, 206), top=982, mx=52, blur=24, tint=(5, 12, 46, 190), shine=True,
                  name=142, role=192, logo_y=50, logo_h=44, rule_y=242, stats=378, lab=80,
                  brackets=False, sparkles=True),
}
STYLES.update({
    # compact family: name sits ABOVE the panel (on the player), the panel holds only the stats (~315 px tall)
    # 7 - wordmark in a tab rising out of the top edge, role under the name
    "compact": dict(label="Compact Tab", top=1096, mx=52, blur=24, tint=(5, 12, 46, 205), shine=True,
                    body_top=64, tab=(240, 196), name=-80, role=-38, logo_y=35, logo_h=44, rule_y=None,
                    stats=189, lab=80, sparkles=False, seps=True, scrim=(985, 1096), name_w=W - 150),
    # 8 - role pill on the top edge, wordmark + gold rules inside the panel
    "cpill": dict(label="Compact Pill", top=1132, mx=52, blur=24, tint=(5, 12, 46, 205), shine=True,
                  body_top=18, pill=True, name=-72, role=None, logo_y=78, logo_h=50, rule_y=78,
                  stats=182, lab=80, sparkles=False, seps=False, scrim=(990, 1130), name_w=W - 150),
    # 9 - like 8, but the name is on a gold ribbon above the panel
    "cribbon": dict(label="Compact Ribbon", top=1044, mx=52, blur=24, tint=(5, 12, 46, 205), shine=True,
                    body_top=106, pill=True, ribbon=(0, 72), name=36, role=None, logo_y=166, logo_h=50,
                    rule_y=166, stats=270, lab=80, sparkles=False, seps=False, name_w=800),
})
DEFAULT_STYLE = "cribbon"        # glass / plate / fade / tiles / ribbon / crest


def _mask(size, painter, ss=3):
    """Anti-aliased L mask: painter(draw, s) draws in panel pixels multiplied by s."""
    w, h = size
    m = Image.new("L", (w * ss, h * ss), 0)
    painter(ImageDraw.Draw(m), ss)
    return m.resize((w, h), Image.LANCZOS)


def _erode(mask, k):
    """Shrink a mask by k px; the border is padded with 0 so edges that touch the image border erode too."""
    if k <= 0:
        return mask
    pad = ImageOps.expand(mask, k + 1, fill=0)
    return pad.filter(ImageFilter.MinFilter(2 * k + 1)).crop((k + 1, k + 1, k + 1 + mask.width, k + 1 + mask.height))


def _edges(mask, thick=3, inner=True, glow=7):
    """Gold gradient outline along the inside of a mask, a faint inner line and a soft glow."""
    pw, ph = mask.size
    gold = _gold_gradient((pw, ph))
    lay = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    out = ImageChops.subtract(mask, _erode(mask, thick))
    g = gold.copy()
    g.putalpha(out)
    if glow:
        lay.alpha_composite(g.filter(ImageFilter.GaussianBlur(glow)))
    lay.alpha_composite(g)
    if inner:
        line = ImageChops.subtract(_erode(mask, thick + 6), _erode(mask, thick + 7))
        g2 = gold.copy()
        g2.putalpha(line.point(lambda v: int(v * 0.45)))
        lay.alpha_composite(g2)
    return lay


def _chamfer(pw, ph, c, s):
    return [(c * s, 0), ((pw - c) * s, 0), (pw * s - 1, c * s), (pw * s - 1, (ph - c) * s),
            ((pw - c) * s, ph * s - 1), (c * s, ph * s - 1), (0, (ph - c) * s), (0, c * s)]


def _ribbon_art(pw, ph, y0, y1):
    """Brushed-gold ribbon with swallow-tail ends; -> (RGBA art incl. soft shadow, mask)."""
    n, mid = 30, (y0 + y1) // 2

    def rib(d, s):
        d.polygon([(0, y0 * s), (pw * s - 1, y0 * s), ((pw - n) * s, mid * s), (pw * s - 1, y1 * s),
                   (0, y1 * s), (n * s, mid * s)], fill=255)
    rm = _mask((pw, ph), rib)
    band = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    band.paste(_gold_gradient((pw, y1 - y0), top=(255, 246, 204), mid=(246, 204, 100), bot=(176, 124, 38)), (0, y0))
    band.putalpha(rm)
    inner = ImageChops.subtract(_erode(rm, 6), _erode(rm, 7))
    il = Image.new("RGBA", (pw, ph), (96, 60, 10, 0))
    il.putalpha(inner.point(lambda v: int(v * 0.65)))
    edge = ImageChops.subtract(rm, _erode(rm, 2))
    el = Image.new("RGBA", (pw, ph), (255, 244, 200, 0))
    el.putalpha(edge)
    sh = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    sh.putalpha(rm.filter(ImageFilter.GaussianBlur(7)).point(lambda v: int(v * 0.55)))
    art = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    for layer in (sh, band, il, el):
        art.alpha_composite(layer)
    return art, rm


def _pill_art(pw, ph, cx, cy, w, h):
    """Gold role pill sitting on the panel's top edge; -> (RGBA art, mask)."""
    r = h // 2

    def paint(d, s):
        d.rounded_rectangle(((cx - w // 2) * s, (cy - h // 2) * s, (cx + w // 2) * s, (cy + h // 2) * s), r * s, fill=255)
    m = _mask((pw, ph), paint)
    art = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    sh = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    sh.putalpha(m.filter(ImageFilter.GaussianBlur(6)).point(lambda v: int(v * 0.6)))
    box = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    cw._paste(box, _gold_gradient((pw, h), top=(255, 246, 204), mid=(246, 204, 100), bot=(190, 138, 46)),
              (0, cy - h // 2))
    box.putalpha(m)
    edge = ImageChops.subtract(m, _erode(m, 2))
    el = Image.new("RGBA", (pw, ph), (255, 246, 214, 0))
    el.putalpha(edge)
    for layer in (sh, box, el):
        art.alpha_composite(layer)
    return art, m


def _build_shape(key, pw, ph):
    """-> (glass_mask, clip_mask, art_layer) for one panel style (before wordmark / sparkles)."""
    S = STYLES[key]
    full = Image.new("L", (pw, ph), 255)
    if key == "glass":
        m = _mask((pw, ph), lambda d, s: d.rounded_rectangle((0, 0, pw * s - 1, ph * s - 1), 30 * s, fill=255))
        return m, m, _edges(m, 3)
    if key == "plate":
        m = _mask((pw, ph), lambda d, s: d.polygon(_chamfer(pw, ph, 34, s), fill=255))
        art = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        gold = _gold_gradient((pw, ph), top=(255, 240, 186), mid=(236, 188, 82), bot=(176, 124, 40))
        ring = ImageChops.subtract(m, _erode(m, 8))
        g = gold.copy()
        g.putalpha(ring)
        art.alpha_composite(g.filter(ImageFilter.GaussianBlur(8)))
        art.alpha_composite(g)
        line = ImageChops.subtract(_erode(m, 14), _erode(m, 15))
        g2 = _gold_gradient((pw, ph))
        g2.putalpha(line.point(lambda v: int(v * 0.8)))
        art.alpha_composite(g2)
        bev = ImageChops.subtract(_erode(m, 8), _erode(m, 9))        # dark bevel line inside the frame
        bd = Image.new("RGBA", (pw, ph), (60, 36, 6, 0))
        bd.putalpha(bev.point(lambda v: int(v * 0.7)))
        art.alpha_composite(bd)
        return m, m, art
    if key == "fade":
        col = Image.new("L", (1, ph))
        for y in range(ph):
            t = min(1.0, y / 120.0)
            col.putpixel((0, y), int(255 * t * t * (3 - 2 * t)))
        m = col.resize((pw, ph))
        art = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        d = ImageDraw.Draw(art)
        yb = ph - 5
        for a, b in ((60, pw // 2 - 70), (pw // 2 + 70, pw - 60)):
            d.line([(a, yb), (b, yb)], fill=GOLD + (230,), width=2)
        for x in (60, pw - 60, pw // 2 - 70, pw // 2 + 70):
            d.polygon([(x, yb - 6), (x + 6, yb), (x, yb + 6), (x - 6, yb)], fill=GOLD_HI + (255,))
        glow = art.filter(ImageFilter.GaussianBlur(6))
        out = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        out.alpha_composite(glow)
        out.alpha_composite(art)
        return m, full, out
    if key == "tiles":
        cols = [pw * f for f in (1 / 6, 3 / 6, 5 / 6)]
        tw, top_y = 282, (214, 192, 214)

        def paint(d, s):
            d.rounded_rectangle((120 * s, 0, (pw - 120) * s, 118 * s), 32 * s, fill=255)
            for c, ty in zip(cols, top_y):
                d.rounded_rectangle(((c - tw / 2) * s, ty * s, (c + tw / 2) * s, (ph - 1) * s), 28 * s, fill=255)
        m = _mask((pw, ph), paint)
        art = _edges(m, 3, inner=False)
        mid = _mask((pw, ph), lambda d, s: d.rounded_rectangle(((cols[1] - tw / 2) * s, top_y[1] * s,
                                                               (cols[1] + tw / 2) * s, (ph - 1) * s), 28 * s, fill=255))
        wash = _radial((pw, ph), (cols[1], ph - 40), 230, GOLD, 1.5)      # the OVR tile glows gold from below
        wash.putalpha(ImageChops.multiply(wash.getchannel("A").point(lambda v: int(v * 0.42)), mid))
        art.alpha_composite(wash)
        return m, full, art
    if key == "ribbon":
        def glass(d, s):
            d.rounded_rectangle((0, 66 * s, pw * s - 1, ph * s - 1), 30 * s, fill=255)
        gm = _mask((pw, ph), glass)
        art = _edges(gm, 3)
        rart, rm = _ribbon_art(pw, ph, 8, 84)
        art.alpha_composite(rart)
        return gm, ImageChops.lighter(gm, rm), art
    if key in ("cpill", "cribbon"):
        bt = S["body_top"]
        gm = _mask((pw, ph), lambda d, s: d.rounded_rectangle((0, bt * s, pw * s - 1, ph * s - 1), 30 * s, fill=255))
        art = _edges(gm, 3)
        clip = gm
        if key == "cribbon":
            rart, rm = _ribbon_art(pw, ph, *S["ribbon"])
            art.alpha_composite(rart)
            clip = ImageChops.lighter(gm, rm)
        pillart, pm = _pill_art(pw, ph, pw // 2, bt, 196, 40)
        art.alpha_composite(pillart)
        return gm, ImageChops.lighter(clip, pm), art
    if key in ("crest", "compact"):
        def paint(d, s):
            c, cx, top = 34, pw // 2, S["body_top"]
            bh, th = S["tab"]
            pts = [(c, top), (cx - bh, top), (cx - th, 4), (cx + th, 4), (cx + bh, top), (pw - c, top),
                   (pw - 1, top + c), (pw - 1, ph - c), (pw - c, ph - 1), (c, ph - 1), (0, ph - c), (0, top + c)]
            d.polygon([(x * s, y * s) for x, y in pts], fill=255)
        m = _mask((pw, ph), paint)
        return m, m, _edges(m, 3, inner=False)
    raise KeyError(key)


def _build_panel(key) -> dict:
    S = STYLES[key]
    pw, ph = W - 2 * S["mx"], PANEL_BOTTOM - S["top"]
    glass, clip, art = _build_shape(key, pw, ph)
    emb = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    mx = pw // 2
    ly = S["logo_y"]
    glow_l = _radial((pw, ph), (mx, ly), 300, (46, 96, 230), 2.2)      # sits under the edges / pill / ribbon
    glow_l.putalpha(ImageChops.multiply(glow_l.getchannel("A"), clip))
    d = ImageDraw.Draw(emb)
    logo = _logo()
    half = 34
    if logo is not None:
        lh = S["logo_h"]
        lw = round(logo.width * lh / logo.height)
        mark = ImageEnhance.Brightness(logo.resize((lw, lh), Image.LANCZOS)).enhance(1.35)
        ga = Image.new("L", (lw + 80, lh + 80), 0)
        ga.paste(mark.getchannel("A"), (40, 40))
        halo = Image.new("RGBA", ga.size, GOLD + (0,))
        halo.putalpha(ga.filter(ImageFilter.GaussianBlur(12)).point(lambda v: int(v * 0.55)))
        cw._paste(emb, halo, (mx - lw // 2 - 40, ly - lh // 2 - 40))
        cw._paste(emb, mark, (mx - lw // 2, ly - lh // 2))
        if S["rule_y"] == ly:
            half = lw // 2 + 26
    ry, e = S["rule_y"], 90
    if ry is not None:
        if ry != ly:                                                   # divider with a diamond in the middle
            half = 24
            d.polygon([(mx, ry - 8), (mx + 8, ry), (mx, ry + 8), (mx - 8, ry)], fill=GOLD + (255,))
        for a, b in ((e, mx - half), (mx + half, pw - e)):
            d.line([(a, ry), (b, ry)], fill=GOLD + (175, ), width=2)
        for x in (e, pw - e):
            d.polygon([(x, ry - 6), (x + 6, ry), (x, ry + 6), (x - 6, ry)], fill=GOLD + (255,))
        for x in (mx - half, mx + half):
            if ry == ly:
                d.polygon([(x, ry - 5), (x + 5, ry), (x, ry + 5), (x - 5, ry)], fill=GOLD_HI + (255,))
    if S.get("seps"):                                                  # thin vertical dividers between the stats
        y_a, y_b = S["stats"] - 66, S["stats"] + S["lab"] + 22
        for x in (pw / 3, pw * 2 / 3):
            for yy in range(int(y_a), int(y_b)):
                t = (yy - y_a) / (y_b - y_a)
                d.point((x, yy), fill=GOLD + (int(150 * math.sin(math.pi * t)),))
    if S["sparkles"]:
        rnd = random.Random(7)
        for _ in range(26):
            x, y = rnd.uniform(40, pw - 40), rnd.uniform(24, ph - 24)
            if (ry is not None and abs(y - ry) < 36) or abs(y - ly) < 48:
                continue
            top_zone = S["role"] + 22 if (S.get("role") or 0) > 0 else S.get("body_top", 0) + 40
            if y < top_zone and abs(x - mx) < 330:
                continue                                             # name / role / pill area
            if y > S["stats"] - 120 and (abs(x - mx) < 150 or abs(x - pw / 6) < 90 or abs(x - pw * 5 / 6) < 90):
                continue                                             # stats stay clean
            if rnd.random() < 0.35:
                _sparkle(d, x, y, rnd.choice([6, 8, 11]), rnd.randint(120, 220))
            else:
                r = rnd.choice([1.2, 1.8, 2.4])
                d.ellipse((x - r, y - r, x + r, y + r), fill=GOLD_HI + (rnd.randint(90, 200),))
    emb.putalpha(ImageChops.multiply(emb.getchannel("A"), clip))
    deco = glow_l
    deco.alpha_composite(art)
    deco.alpha_composite(emb)
    shine = None
    if S["shine"]:
        sh = Image.new("L", (pw, ph), 0)
        sd = ImageDraw.Draw(sh)
        for y in range(ph):
            sd.line([(0, y), (pw, y)], fill=int(46 * (1 - y / ph) ** 2.2))
        shine = Image.new("RGBA", (pw, ph), (255, 244, 214, 0))
        shine.putalpha(sh)
    return {"glass": glass, "deco": deco, "shine": shine, "pw": pw, "ph": ph}


_PANELS: dict = {}


def _panel(key) -> dict:
    if key not in _PANELS:
        with _LOCK:
            if key not in _PANELS:
                _PANELS[key] = _build_panel(key)
    return _PANELS[key]


def _build_static() -> dict:
    foot = Image.new("L", (1, H - FOOT_FROM))
    for y in range(foot.height):
        t = y / (foot.height - 1)
        foot.putpixel((0, y), int(FOOT_ALPHA * t ** 1.3))
    foot_l = Image.new("RGBA", (W, H), NAVY + (0,))
    foot_a = Image.new("L", (W, H), 0)
    foot_a.paste(foot.resize((W, foot.height)), (0, FOOT_FROM))
    foot_l.putalpha(foot_a)

    vig = _radial((W, H), (W // 2, H // 2), 1050, (0, 0, 0), 1.0).getchannel("A")
    vig_l = Image.new("RGBA", (W, H), NAVY + (0,))
    vig_l.putalpha(vig.point(lambda v: int((255 - v) * 0.40)))

    frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rectangle((13, 13, W - 14, H - 14), outline=GOLD + (255,), width=4)
    fd.rectangle((26, 26, W - 27, H - 27), outline=GOLD + (130,), width=1)
    for cx, cy, sx, sy in ((13, 13, 1, 1), (W - 14, 13, -1, 1), (13, H - 14, 1, -1), (W - 14, H - 14, -1, -1)):
        fd.line([(cx, cy + sy * 46), (cx, cy), (cx + sx * 46, cy)], fill=GOLD_HI + (255,), width=6)
    frame_glow = frame.filter(ImageFilter.GaussianBlur(5))

    noise = Image.effect_noise((W, H), 26).convert("RGBA")
    noise.putalpha(14)
    return {"foot": foot_l, "vig": vig_l, "frame": frame, "frame_glow": frame_glow, "noise": noise}


def _static() -> dict:
    if not _STATIC:
        with _LOCK:
            if not _STATIC:
                _STATIC.update(_build_static())
    return _STATIC


_FALLBACK: list = []


def _background(card_row) -> Image.Image:
    """The card's own background; else the classic template background; else the built-in backdrop."""
    try:
        import card_full as cf
        img = cf._card_bg(card_row)
        if img is None:
            name = ci._col(card_row, "background")
            img = cf._bg_image(name) if name else None
        if img is not None:
            return img.convert("RGBA").copy()
    except Exception as e:
        print(f"[card_toty] background skipped ({type(e).__name__}: {e})")
    if not _FALLBACK:
        _FALLBACK.append(_fallback_bg())
    return _FALLBACK[0].copy()


def _player_look(player):
    x = ImageEnhance.Color(player.convert("RGB")).enhance(1.10)
    return ImageEnhance.Contrast(x).enhance(1.06)


# ── the card ─────────────────────────────────────────────────────────────────
def build(card_row, fg_image, role, style=None) -> io.BytesIO:
    key = style if style in STYLES else DEFAULT_STYLE
    S = STYLES[key]
    st = _static()
    pn = _panel(key)
    comp = _background(card_row)
    if comp.size != (W, H):
        comp = cw._cover(comp, W, H).convert("RGBA")
    ovr = str(int(card_row["ovr"] or 0))
    bat, bowl = int(card_row["bat"] or 0), int(card_row["bowl"] or 0)

    # player: natural colours, fading into the dark foot (his legs end up behind the glass panel)
    if fg_image is not None:
        try:
            player, pos = cw._place_player(card_row, fg_image)
            pad = 40
            padded = Image.new("RGBA", (player.width + 2 * pad, player.height + 2 * pad), (0, 0, 0, 0))
            padded.paste(player, (pad, pad))
            player, pos = padded, (pos[0] - pad, pos[1] - pad)
            a = player.getchannel("A")
            fade = Image.new("L", player.size, 255)
            fd = ImageDraw.Draw(fade)
            f0 = cw.PLAYER_BOTTOM - 330 - pos[1]
            f1 = cw.PLAYER_BOTTOM - 50 - pos[1]
            for y in range(max(0, f0), player.height):
                t = min(1.0, (y - f0) / max(1, f1 - f0))
                fd.line([(0, y), (player.width, y)], fill=int(255 * (1 - t) ** 1.4))
            graded = _player_look(player).convert("RGBA")
            graded.putalpha(ImageChops.multiply(a, fade))
            cw._paste(comp, graded, pos)
        except Exception as e:
            print(f"[card_toty] player skipped ({type(e).__name__}: {e})")

    comp.alpha_composite(st["foot"])
    comp.alpha_composite(st["vig"])
    if S.get("scrim"):                       # dark gradient so a name that sits above the panel stays readable
        a0, b0 = S["scrim"]
        ramp = Image.new("L", (1, b0 - a0))
        for y in range(b0 - a0):
            ramp.putpixel((0, y), int(165 * (y / (b0 - a0 - 1)) ** 1.3))
        sm = Image.new("L", (W, H), 0)
        sm.paste(ramp.resize((W, b0 - a0)), (0, a0))
        sm.paste(165, (0, b0, W, H))
        sl = Image.new("RGBA", (W, H), NAVY + (0,))
        sl.putalpha(sm)
        comp.alpha_composite(sl)

    # glass panel: blur + darken what is behind it (hides any text baked into the background)
    x0, y0, pw, ph = S["mx"], S["top"], pn["pw"], pn["ph"]
    x1 = x0 + pw
    region = comp.crop((x0, y0, x1, y0 + ph)).filter(ImageFilter.GaussianBlur(S["blur"]))
    region.alpha_composite(Image.new("RGBA", region.size, S["tint"]))
    if pn["shine"] is not None:
        region.alpha_composite(pn["shine"])
    comp.paste(region, (x0, y0), pn["glass"])
    comp.alpha_composite(pn["deco"], (x0, y0))                    # edges, TOTY wordmark, rules, sparkles

    # name + role line
    d = ImageDraw.Draw(comp)
    cx = W // 2
    name = str(card_row["displayname"] or "").strip().upper()
    if name:
        nf = cw._fit(d, name, "cinzel.ttf", 66, S.get("name_w", pw - 100))
        if S.get("ribbon") or key == "ribbon":                    # dark name stamped on the gold ribbon
            d.text((cx + 1, y0 + S["name"] + 2), name, font=nf, fill=(255, 244, 200, 160), anchor="mm")
            d.text((cx, y0 + S["name"]), name, font=nf, fill=(10, 20, 62, 255), anchor="mm")
        else:
            _gold_text(comp, (cx, y0 + S["name"]), name, nf, stroke=3 if S.get("scrim") else 2, glow=9)
    role_word = ROLE_CARD_WORD.get(str(role or "").upper(), str(role or "").upper())
    country = str(ci._col(card_row, "country", "") or "").strip().upper()
    d = ImageDraw.Draw(comp)
    if S.get("pill"):                                             # role in the gold pill on the panel's top edge
        if role_word:
            d.text((cx, y0 + S["body_top"] + 1), role_word, font=cw._fit(d, role_word, ci.FONT_LABEL, 26, 160),
                   fill=(10, 20, 62, 255), anchor="mm")
    elif S.get("role") is not None:
        sub = "  ·  ".join(x for x in (role_word, country) if x)
        if sub:
            d.text((cx, y0 + S["role"]), sub, font=cw._fit(d, sub, ci.FONT_LABEL, 28, pw - 120),
                   fill=PALE + (255,), anchor="mm")

    # stats: the higher side first (batter: BATTING left), OVR plain in the middle
    role_u = str(role or "").upper()
    if role_u in ("BOWL", "LBOWL", "RBOWL"):
        is_batter = False
    elif role_u in ("BAT", "WK"):
        is_batter = True
    else:
        is_batter = bat >= bowl
    left = ("BATTING", str(bat)) if is_batter else ("BOWLING", str(bowl))
    right = ("BOWLING", str(bowl)) if is_batter else ("BATTING", str(bat))
    sy = y0 + S["stats"]
    cols = [x0 + pw * f for f in (1 / 6, 3 / 6, 5 / 6)]
    num_f, lab_f = cw._font(ci.FONT_DISPLAY_BOLD, 100), cw._font(ci.FONT_LABEL, 29)
    ovr_f = cw._font(ci.FONT_DISPLAY_BOLD, 118 if len(ovr) < 3 else 96)
    for (lab, val), c in ((left, cols[0]), (right, cols[2])):
        _gold_text(comp, (c, sy), val, num_f, stroke=3, glow=10)
        ImageDraw.Draw(comp).text((c, sy + S["lab"]), lab, font=lab_f, fill=PALE + (255,), anchor="mm")
    _gold_text(comp, (cols[1], sy - 4), ovr, ovr_f, stroke=3, glow=12, glow_alpha=0.8)
    ImageDraw.Draw(comp).text((cols[1], sy + S["lab"]), "OVR", font=lab_f, fill=PALE + (255,), anchor="mm")

    # role icon (bat / ball / gloves, from role_icons.py) left of the OVR number, flag right of it
    try:
        import role_icons
        icon = role_icons.get_icon(ci._col(card_row, "role") or role, ci._col(card_row, "bowling_type"))
        if icon is not None:
            ci._draw_logo(comp, icon, (int(cols[1] - 148), int(sy - 4)), 0, 0, 100, box=88)
    except Exception as e:
        print(f"[card_toty] role icon skipped ({type(e).__name__}: {e})")
    try:
        flag = ci._load_country_logo(ci._col(card_row, "country"))
        if flag is not None:
            ci._draw_logo(comp, flag, (int(cols[1] + 148), int(sy - 4)), 0, 0, 100, box=68)
    except Exception as e:
        print(f"[card_toty] flag skipped ({type(e).__name__}: {e})")

    # top: brand (left), TOTY tag (right), playstyle badges
    _top(comp, card_row)

    comp.alpha_composite(st["frame_glow"])
    comp.alpha_composite(st["frame"])
    comp.alpha_composite(st["noise"])

    buf = io.BytesIO()
    comp.convert("RGB").save(buf, format="PNG")
    buf.seek(0)
    return buf


def _top(comp, card_row):
    import card_full as cf
    x, y, size = 56, 52, 96
    try:
        lg = cf._brand_logo()
        if lg is not None:
            halo = Image.new("RGBA", comp.size, (0, 0, 0, 0))
            ImageDraw.Draw(halo).ellipse((x - 8, y - 8, x + size + 8, y + size + 8), fill=GOLD + (150,))
            comp.alpha_composite(halo.filter(ImageFilter.GaussianBlur(10)))
            del halo
            ImageDraw.Draw(comp).ellipse((x - 4, y - 4, x + size + 4, y + size + 4), outline=GOLD_HI + (255,), width=3)
            comp.alpha_composite(lg.resize((size, size), Image.LANCZOS), (x, y))
        d = ImageDraw.Draw(comp)
        tx = x + size + 16
        d.text((tx, y + 36), "RUSH", font=cw._font(ci.FONT_DISPLAY_BOLD, 40), fill=(255, 255, 255, 255), anchor="lm")
        d.text((tx, y + 72), "CRICKET", font=cw._font(ci.FONT_LABEL, 26), fill=GOLD_HI + (255,), anchor="lm")
    except Exception as e:
        print(f"[card_toty] brand skipped ({type(e).__name__}: {e})")

    _gold_text(comp, (W - 62, 84), TAG_TEXT, cw._font("cinzel.ttf", 58), anchor="rm", stroke=2, glow=8)
    ImageDraw.Draw(comp).text((W - 62, 128), TAG_SUB, font=cw._font(ci.FONT_LABEL, 22),
                              fill=GOLD_HI + (255,), anchor="rm")

    for slot, cxy in ((1, (x + size // 2, y + size + 80)), (2, (W - 62 - 52, 232))):
        try:
            badge = ci._load_playstyle_badge(card_row, slot)
            if badge is None:
                continue
            glow = Image.new("RGBA", comp.size, (0, 0, 0, 0))
            ImageDraw.Draw(glow).ellipse((cxy[0] - 52, cxy[1] - 52, cxy[0] + 52, cxy[1] + 52), fill=GOLD + (95,))
            comp.alpha_composite(glow.filter(ImageFilter.GaussianBlur(16)))
            del glow
            ci._draw_logo(comp, badge, cxy, 0, 0, 100, box=104)
        except Exception as e:
            print(f"[card_toty] badge {slot} skipped ({type(e).__name__}: {e})")
