"""Playstyle badges: one metal hexagon per playstyle and level, drawn by the bot itself.

    get_badge("Swing Master", 3)  -> PIL RGBA image (384 x 384) or None for an unknown playstyle

Levels (the match power lives in logic.PLAYSTYLE_LEVEL_POWER):
    1 = SILVER       (half power)
    2 = GOLD         (normal power, also every card without a level)
    3 = GOLDEN PINK  (1.5x power, rose-gold with sparkles)

Every badge is a brushed-metal hexagon with a dark engraved icon. Badges are drawn once and
saved in playstyle_badges/ (a cache, safe to delete: they are redrawn on the next card).
To change a design, edit its icon function below and delete the cache folder.
"""
from __future__ import annotations

import math
import threading
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

CACHE_DIR = Path(__file__).parent / "playstyle_badges"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
OUT = 384                      # card logos are drawn ~200 px, so 384 is plenty
S = 1024                       # drawing size (2x supersampling)
C = S / 2
_LOCK = threading.Lock()
_MEM: dict = {}

LEVEL_NAMES = {1: "Silver", 2: "Gold", 3: "Golden Pink"}

METALS = {
    1: {"rim": ((238, 241, 247), (112, 118, 132)), "face": ((226, 231, 239), (146, 154, 170)),
        "sheen": (255, 255, 255), "edge": (88, 94, 108), "lo": (255, 255, 255), "hi": (40, 44, 54)},
    2: {"rim": ((255, 236, 160), (150, 98, 20)), "face": ((246, 206, 96), (198, 140, 34)),
        "sheen": (255, 244, 200), "edge": (120, 78, 14), "lo": (255, 236, 170), "hi": (60, 40, 8)},
    3: {"rim": ((255, 222, 214), (170, 82, 104)), "face": ((250, 200, 196), (214, 120, 146)),
        "sheen": (255, 240, 214), "edge": (128, 52, 76), "lo": (255, 232, 228), "hi": (80, 24, 44)},
}


# ── geometry helpers ─────────────────────────────────────────────────────

def _hexagon(r, cx=C, cy=C):
    return [(cx + r * math.cos(math.radians(-90 + 60 * i)), cy + r * math.sin(math.radians(-90 + 60 * i)))
            for i in range(6)]


def _poly_mask(pts):
    m = Image.new("L", (S, S), 0)
    ImageDraw.Draw(m).polygon(pts, fill=255)
    return m


def _rot(pts, ang_deg, cx, cy):
    a = math.radians(ang_deg)
    ca, sa = math.cos(a), math.sin(a)
    return [(cx + (x - cx) * ca - (y - cy) * sa, cy + (x - cx) * sa + (y - cy) * ca) for x, y in pts]


def _lin_grad(c1, c2, angle=45):
    row = Image.new("RGB", (S * 2, 1))
    for x in range(S * 2):
        t = x / (S * 2 - 1)
        row.putpixel((x, 0), tuple(int(c1[i] + (c2[i] - c1[i]) * t) for i in range(3)))
    big = row.resize((S * 2, S * 2)).rotate(-angle, resample=Image.BILINEAR)
    return big.crop((S // 2, S // 2, S // 2 + S, S // 2 + S))


def _line(d, p1, p2, w):
    d.line((p1, p2), fill=255, width=int(w))
    for (x, y) in (p1, p2):
        d.ellipse((x - w / 2, y - w / 2, x + w / 2, y + w / 2), fill=255)


def _ring(d, cx, cy, r, w):
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    d.ellipse((cx - r + w, cy - r + w, cx + r - w, cy + r - w), fill=0)


# ── icon parts (all draw WHITE on an "L" mask) ───────────────────────────

def _ball(m, cx, cy, r, tilt=-35):
    """Solid ball with its seam + stitches cut out."""
    d = ImageDraw.Draw(m)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    a = math.radians(tilt)

    def rp(x, y):
        return (cx + x * math.cos(a) - y * math.sin(a), cy + x * math.sin(a) + y * math.cos(a))
    gap = r * 0.11
    for off in (-gap, gap):
        pts = [rp(off + r * 0.05 * math.cos((i / 40 - .5) * 2.2), (i / 40 - 0.5) * 2 * r * 1.02) for i in range(41)]
        d.line(pts, fill=0, width=max(3, int(r * 0.07)))
    for k in range(-8, 9):
        y = k / 9 * r * 0.88
        for off in (-gap, gap):
            d.line((rp(off, y), rp(off * 1.9, y + r * 0.03)), fill=0, width=max(2, int(r * 0.035)))


def _swoosh(m, cx, cy, R, a0, a1, wmax):
    """Tapered curved trail from angle a0 to a1 (degrees) around (cx, cy)."""
    d = ImageDraw.Draw(m)
    outer, inner = [], []
    n = 120
    for i in range(n + 1):
        t = i / n
        ang = math.radians(a0 + (a1 - a0) * t)
        w = 4 + wmax * math.sin(math.pi * min(1, t * 1.15)) ** 0.9
        rr = R + 20 * math.sin(math.pi * t)
        outer.append((cx + (rr + w / 2) * math.cos(ang), cy + (rr + w / 2) * math.sin(ang)))
        inner.append((cx + (rr - w / 2) * math.cos(ang), cy + (rr - w / 2) * math.sin(ang)))
    d.polygon(outer + inner[::-1], fill=255)


def _speed_lines(m, x, y, n=3, length=180, gap=70, w=24):
    d = ImageDraw.Draw(m)
    for i in range(n):
        l = length * (1 - 0.18 * abs(i - (n - 1) / 2))
        yy = y + (i - (n - 1) / 2) * gap
        _line(d, (x - l, yy + 10), (x, yy), w * (1 - 0.15 * abs(i - (n - 1) / 2)))


def _bat(m, cx, cy, length, width, angle, broken=False):
    """Cricket bat (blade + handle) centred at (cx, cy), rotated by angle (deg, 0 = handle up)."""
    blade_l = length * 0.68
    handle_l = length * 0.32
    top = cy - length / 2
    blade = [(cx - width / 2, top + handle_l), (cx + width / 2, top + handle_l),
             (cx + width / 2, top + length - width * 0.25), (cx, top + length),
             (cx - width / 2, top + length - width * 0.25)]
    handle = [(cx - width * 0.16, top), (cx + width * 0.16, top),
              (cx + width * 0.16, top + handle_l + 4), (cx - width * 0.16, top + handle_l + 4)]
    mask = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(mask)
    d.polygon(_rot(blade, angle, cx, cy), fill=255)
    d.polygon(_rot(handle, angle, cx, cy), fill=255)
    # groove down the blade
    g = [(cx - width * 0.05, top + handle_l + 30), (cx + width * 0.05, top + handle_l + 30),
         (cx + width * 0.05, top + length - 60), (cx - width * 0.05, top + length - 60)]
    d.polygon(_rot(g, angle, cx, cy), fill=0)
    if broken:   # a zig-zag gap across the blade
        yb = top + handle_l + blade_l * 0.42
        zig = [(cx - width, yb - 20), (cx - width * 0.25, yb + 22), (cx + width * 0.2, yb - 24),
               (cx + width, yb + 14), (cx + width, yb + 74), (cx + width * 0.2, yb + 36),
               (cx - width * 0.25, yb + 82), (cx - width, yb + 40)]
        d.polygon(_rot(zig, angle, cx, cy), fill=0)
    return ImageChops.lighter(m, mask)


def _crown(m, cx, cy, w):
    d = ImageDraw.Draw(m)
    h = w * 0.55
    pts = [(cx - w / 2, cy + h / 2), (cx - w / 2, cy - h / 2 + 10), (cx - w / 4, cy),
           (cx, cy - h / 2 - 10), (cx + w / 4, cy), (cx + w / 2, cy - h / 2 + 10), (cx + w / 2, cy + h / 2)]
    d.polygon(pts, fill=255)
    for (x, y) in ((cx - w / 2, cy - h / 2 + 4), (cx, cy - h / 2 - 16), (cx + w / 2, cy - h / 2 + 4)):
        d.ellipse((x - 14, y - 14, x + 14, y + 14), fill=255)


def _stumps(m, cx, base, h, gap=58, w=30):
    d = ImageDraw.Draw(m)
    for i in (-1, 0, 1):
        x = cx + i * gap
        d.rounded_rectangle((x - w / 2, base - h, x + w / 2, base), radius=8, fill=255)
    d.rounded_rectangle((cx - gap - w / 2, base - h - 26, cx - 4, base - h - 10), radius=6, fill=255)
    d.rounded_rectangle((cx + 4, base - h - 26, cx + gap + w / 2, base - h - 10), radius=6, fill=255)


def _arrow_head(d, tip, ang_deg, size):
    a = math.radians(ang_deg)
    p1 = (tip[0] - size * math.cos(a - 0.5), tip[1] - size * math.sin(a - 0.5))
    p2 = (tip[0] - size * math.cos(a + 0.5), tip[1] - size * math.sin(a + 0.5))
    d.polygon([tip, p1, p2], fill=255)


def _arc_arrow(m, cx, cy, r, a0, a1, w, head=70):
    """Thick arc from a0 to a1 (degrees, clockwise) with an arrow head at a1."""
    d = ImageDraw.Draw(m)
    d.arc((cx - r, cy - r, cx + r, cy + r), a0, a1, fill=255, width=int(w))
    a = math.radians(a1)
    tip_r = r - w / 2
    tip = (cx + tip_r * math.cos(a), cy + tip_r * math.sin(a))
    _arrow_head(d, (tip[0] - 20 * math.sin(a), tip[1] + 20 * math.cos(a)), a1 + 90, head)


def _font(size):
    for f in ("display_bold.ttf", "name_font.ttf", "label.ttf"):
        p = Path(__file__).with_name(f)
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                pass
    return ImageFont.load_default()


# ── one icon per playstyle ───────────────────────────────────────────────

def _i_swing_master(m):
    _ball(m, C + 70, C - 20, 165)
    _swoosh(m, C + 55, C - 10, 225, 165, -50, 46)
    _speed_lines(m, C - 150, C - 40)


def _i_swing_king(m):
    _ball(m, C + 60, C + 40, 150)
    _swoosh(m, C + 45, C + 50, 205, 170, -40, 40)
    _crown(m, C - 20, C - 230, 230)


def _i_yorker_king(m):
    _stumps(m, C - 30, C + 230, 300)
    _ball(m, C + 150, C + 175, 72)
    _crown(m, C - 30, C - 215, 220)


def _i_lethal_pace(m):
    d = ImageDraw.Draw(m)
    bolt = [(C + 40, C - 300), (C - 150, C + 20), (C - 20, C + 20), (C - 90, C + 300),
            (C + 150, C - 50), (C + 20, C - 50), (C + 110, C - 300)]
    d.polygon(bolt, fill=255)
    _speed_lines(m, C - 170, C - 150, n=3, length=150, gap=55, w=20)


def _i_breakthrough(m):
    m.paste(_bat(m, C - 60, C + 40, 560, 120, -40))
    d = ImageDraw.Draw(m)
    bx, by = C + 120, C - 150
    for k in range(10):
        a = math.radians(k * 36 + 10)
        r1, r2 = 70, 190 if k % 2 == 0 else 140
        p1 = (bx + r1 * math.cos(a - 0.12), by + r1 * math.sin(a - 0.12))
        p2 = (bx + r2 * math.cos(a), by + r2 * math.sin(a))
        p3 = (bx + r1 * math.cos(a + 0.12), by + r1 * math.sin(a + 0.12))
        d.polygon([p1, p2, p3], fill=255)
    d.ellipse((bx - 50, by - 50, bx + 50, by + 50), fill=255)


def _i_aggressive(m):
    d = ImageDraw.Draw(m)
    for (x, h, w) in ((C - 150, 300, 120), (C, 400, 150), (C + 150, 300, 120)):   # three flames
        base = C + 260
        pts = []
        for i in range(41):
            t = i / 40
            y = base - h * t
            half = w / 2 * math.sin(math.pi * (1 - t) ** 0.7) * (1 - t * 0.2)
            pts.append((x + half + 18 * math.sin(t * 6), y))
        for i in range(40, -1, -1):
            t = i / 40
            y = base - h * t
            half = w / 2 * math.sin(math.pi * (1 - t) ** 0.7) * (1 - t * 0.2)
            pts.append((x - half + 18 * math.sin(t * 6), y))
        d.polygon(pts, fill=255)
    m.paste(ImageChops.subtract(m, _bat(Image.new("L", (S, S), 0), C, C - 30, 520, 150, 25).filter(ImageFilter.MaxFilter(25))))
    m.paste(_bat(m, C, C - 30, 520, 120, 25))


def _i_balanced(m):
    d = ImageDraw.Draw(m)
    d.rounded_rectangle((C - 18, C - 230, C + 18, C + 230), radius=10, fill=255)
    d.rounded_rectangle((C - 140, C + 210, C + 140, C + 250), radius=12, fill=255)
    _line(d, (C - 250, C - 170), (C + 250, C - 170), 30)
    d.ellipse((C - 34, C - 214, C + 34, C - 146), fill=255)
    for sx in (-1, 1):
        x = C + sx * 230
        _line(d, (x, C - 170), (x - 90, C + 30), 10)
        _line(d, (x, C - 170), (x + 90, C + 30), 10)
        d.chord((x - 120, C - 50, x + 120, C + 110), 0, 180, fill=255)


def _i_anchor(m):
    d = ImageDraw.Draw(m)
    _ring(d, C, C - 230, 60, 28)
    d.rounded_rectangle((C - 22, C - 175, C + 22, C + 230), radius=10, fill=255)
    _line(d, (C - 150, C - 110), (C + 150, C - 110), 36)
    d.arc((C - 260, C - 60, C + 260, C + 260), 20, 160, fill=255, width=40)
    for sx in (-1, 1):
        tip = (C + sx * 245, C + 160 - 60)
        _arrow_head(d, (tip[0] + sx * 10, tip[1] - 30), -90 + sx * -30, 90)


def _i_low_batting(m):
    m.paste(_bat(m, C, C, 660, 170, 30, broken=True))


def _i_low_bowling(m):
    _ball(m, C, C - 110, 150)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle((C - 30, C + 50, C + 30, C + 200), radius=10, fill=255)
    d.polygon([(C - 110, C + 170), (C + 110, C + 170), (C, C + 300)], fill=255)


def _i_cover_drive(m):
    m.paste(_bat(m, C - 110, C + 20, 520, 115, -35))
    d = ImageDraw.Draw(m)
    _arc_arrow(m, C - 40, C + 40, 300, 200, 320, 34, head=80)
    _ball(m, C + 220, C - 210, 62)


def _i_chase_master(m):
    d = ImageDraw.Draw(m)
    for r in (300, 200, 100):
        _ring(d, C, C, r, 46)
    d.ellipse((C - 40, C - 40, C + 40, C + 40), fill=255)
    _line(d, (C + 30, C - 30), (C + 300, C - 300), 30)
    for k in (0, 1):   # fletching
        off = 70 + k * 50
        d.polygon([(C + 230 - k * 40, C - 230 + k * 40), (C + 230 - k * 40 + 70, C - 230 + k * 40 - 10),
                   (C + 230 - k * 40 + 10, C - 230 + k * 40 - 70)], fill=255)


def _i_early_breaker(m):
    d = ImageDraw.Draw(m)
    hz = C + 120
    d.pieslice((C - 200, hz - 200, C + 200, hz + 200), 180, 360, fill=255)
    for k in range(7):
        a = math.radians(190 + k * 26.6)
        _line(d, (C + 245 * math.cos(a), hz + 245 * math.sin(a)), (C + 320 * math.cos(a), hz + 320 * math.sin(a)), 30)
    d.rounded_rectangle((C - 330, hz + 30, C + 330, hz + 66), radius=14, fill=255)
    d.rounded_rectangle((C - 220, hz + 110, C + 220, hz + 140), radius=12, fill=255)


def _i_googly_master(m):
    _ball(m, C, C, 170, tilt=20)
    _arc_arrow(m, C, C, 285, 200, 330, 36, head=80)
    _arc_arrow(m, C, C, 285, 20, 150, 36, head=80)


def _i_mr360(m):
    _arc_arrow(m, C, C, 310, -60, 250, 46, head=100)
    d = ImageDraw.Draw(m)
    d.text((C, C + 10), "360", font=_font(250), fill=255, anchor="mm")


def _i_mystery(m):
    """A hand-drawn question mark (the bundled fonts have no '?')."""
    d = ImageDraw.Draw(m)
    cx, cy, r, w = C, C - 130, 160, 74
    d.arc((cx - r, cy - r, cx + r, cy + r), 185, 410, fill=255, width=w)
    a = math.radians(410)
    end = (cx + (r - w / 2) * math.cos(a), cy + (r - w / 2) * math.sin(a))
    _line(d, end, (C, C + 70), w)
    _line(d, (C, C + 70), (C, C + 120), w)
    d.ellipse((C - 50, C + 190, C + 50, C + 290), fill=255)


def _i_spell_finisher(m):
    d = ImageDraw.Draw(m)
    d.rounded_rectangle((C - 200, C - 300, C + 200, C - 260), radius=14, fill=255)
    d.rounded_rectangle((C - 200, C + 260, C + 200, C + 300), radius=14, fill=255)
    glass = [(C - 160, C - 250), (C + 160, C - 250), (C + 30, C - 10), (C + 30, C + 10),
             (C + 160, C + 250), (C - 160, C + 250), (C - 30, C + 10), (C - 30, C - 10)]
    d.polygon(glass, fill=255)
    inner_top = [(C - 110, C - 215), (C + 110, C - 215), (C + 14, C - 30), (C - 14, C - 30)]
    d.polygon(inner_top, fill=0)
    d.polygon([(C - 110, C + 215), (C + 110, C + 215), (C, C + 110)], fill=0)
    d.polygon([(C - 80, C + 200), (C + 80, C + 200), (C, C + 130)], fill=255)   # sand at the bottom
    d.polygon([(C - 60, C - 200), (C + 60, C - 200), (C, C - 120)], fill=255)   # sand left at the top


def _i_mind_games(m):
    d = ImageDraw.Draw(m)
    pts = []
    for i in range(400):
        t = i / 399
        a = t * math.pi * 6.2
        r = 20 + 290 * t
        pts.append((C + r * math.cos(a), C + r * math.sin(a)))
    for a, b in zip(pts, pts[1:]):
        _line(d, a, b, 34)


def _i_accumulator(m):
    """Bar chart that keeps growing + an arrow going up: builds a long innings."""
    d = ImageDraw.Draw(m)
    base = C + 250
    w, gap = 110, 40
    x0 = C - (4 * w + 3 * gap) / 2
    for i, h in enumerate((150, 260, 370, 480)):
        x = x0 + i * (w + gap)
        d.rounded_rectangle((x, base - h, x + w, base), radius=18, fill=255)
    _line(d, (C - 300, C + 40), (C + 230, C - 290), 40)
    _arrow_head(d, (C + 270, C - 320), -32, 120)


def _i_blitz(m):
    """Lightning bolt with speed lines: explosive start."""
    d = ImageDraw.Draw(m)
    bolt = [(C + 70, C - 330), (C - 170, C + 40), (C - 10, C + 40), (C - 90, C + 340),
            (C + 190, C - 70), (C + 30, C - 70), (C + 150, C - 330)]
    d.polygon(bolt, fill=255)
    _speed_lines(m, C - 150, C + 150, n=3, length=170, gap=80, w=30)


def _i_disruptor(m):
    """A ball smashing through a chain (the partnership) that breaks apart."""
    d = ImageDraw.Draw(m)
    for cx, ang in ((C - 190, -18), (C + 190, 18)):
        link = Image.new("L", (S, S), 0)
        ld = ImageDraw.Draw(link)
        ld.rounded_rectangle((cx - 150, C + 60, cx + 150, C + 230), radius=85, outline=255, width=46)
        link = link.rotate(ang, center=(cx, C + 145), resample=Image.BICUBIC)
        m.paste(255, (0, 0), link)
    for ang in (-150, -30, 200, -20 + 360):             # impact sparks around the ball
        a = math.radians(ang)
        _line(d, (C + 205 * math.cos(a), C - 150 + 205 * math.sin(a)),
              (C + 280 * math.cos(a), C - 150 + 280 * math.sin(a)), 24)
    _ball(m, C, C - 150, 160, tilt=-25)


def _i_maestro(m):
    """Crossed bat and ball under a crown: the complete all-rounder."""
    m.paste(_bat(m, C - 40, C + 70, 560, 120, -38))
    _ball(m, C + 175, C + 160, 115, tilt=-20)
    _crown(m, C, C - 255, 330)


# ── older engine playstyles (added to cards later) ───────────────────────

def _i_centurion(m):
    """A crown over '100'."""
    d = ImageDraw.Draw(m)
    _crown(m, C, C - 190, 330)
    d.text((C, C + 110), "100", font=_font(330), fill=255, anchor="mm")


def _i_finisher(m):
    """Chequered flag on a pole: finishes the job."""
    d = ImageDraw.Draw(m)
    d.rounded_rectangle((C - 250, C - 300, C - 210, C + 320), radius=14, fill=255)
    x0, y0, cw, ch = C - 210, C - 290, 92, 80
    d.rectangle((x0, y0, x0 + cw * 5, y0 + ch * 4), fill=255)
    for r in range(4):
        for c in range(5):
            if (r + c) % 2:
                d.rectangle((x0 + c * cw + 8, y0 + r * ch + 8, x0 + (c + 1) * cw - 8, y0 + (r + 1) * ch - 8), fill=0)


def _i_opener(m):
    """Bat with a big '1': first in."""
    m.paste(_bat(m, C - 120, C + 20, 600, 130, -20))
    d = ImageDraw.Draw(m)
    d.text((C + 190, C - 30), "1", font=_font(380), fill=255, anchor="mm")


def _i_power_hitter(m):
    """A big '6' with the ball flying away over the rope."""
    d = ImageDraw.Draw(m)
    d.text((C - 120, C + 70), "6", font=_font(520), fill=255, anchor="mm")
    bx, by, br = C + 190, C - 200, 105
    _ball(m, bx, by, br)
    ux, uy, nx, ny = -0.70, 0.71, 0.71, 0.70
    for off, ln, w in ((0, 190, 34), (-80, 135, 24), (80, 135, 24)):
        x0, y0 = bx + ux * (br + 36) + nx * off, by + uy * (br + 36) + ny * off
        d.line((x0, y0, x0 + ux * ln, y0 + uy * ln), fill=255, width=w)


def _i_pinch_hitter(m):
    """A rocket taking off."""
    d = ImageDraw.Draw(m)
    body = [(C, C - 330), (C + 95, C - 170), (C + 95, C + 130), (C - 95, C + 130), (C - 95, C - 170)]
    d.polygon(_rot(body, 35, C, C), fill=255)
    for sx in (-1, 1):
        fin = [(C + sx * 95, C + 20), (C + sx * 190, C + 160), (C + sx * 95, C + 130)]
        d.polygon(_rot(fin, 35, C, C), fill=255)
    cx, cy = _rot([(C, C - 120)], 35, C, C)[0]
    d.ellipse((cx - 45, cy - 45, cx + 45, cy + 45), fill=0)
    fx, fy = _rot([(C, C + 210)], 35, C, C)[0]
    flame = [(fx, fy + 120), (fx - 60, fy - 40), (fx + 60, fy - 40)]
    d.polygon(_rot(flame, 35, fx, fy), fill=255)


def _i_clinical(m):
    """Crosshair: precise, no wasted balls."""
    d = ImageDraw.Draw(m)
    _ring(d, C, C, 270, 44)
    _ring(d, C, C, 130, 34)
    for a, b in (((C, C - 330), (C, C - 170)), ((C, C + 170), (C, C + 330)),
                 ((C - 330, C), (C - 170, C)), ((C + 170, C), (C + 330, C))):
        _line(d, a, b, 40)
    d.ellipse((C - 34, C - 34, C + 34, C + 34), fill=255)


def _i_clutch(m):
    """Stopwatch: delivers when time is running out."""
    d = ImageDraw.Draw(m)
    _ring(d, C, C + 40, 270, 48)
    d.rounded_rectangle((C - 60, C - 320, C + 60, C - 250), radius=16, fill=255)
    d.rounded_rectangle((C - 22, C - 260, C + 22, C - 220), radius=8, fill=255)
    d.pieslice((C - 200, C - 160, C + 200, C + 240), -90, -10, fill=255)
    _line(d, (C, C + 40), (C, C - 140), 30)


def _i_match_winner(m):
    """Trophy cup with two handles."""
    d = ImageDraw.Draw(m)
    d.pieslice((C - 200, C - 400, C + 200, C + 40), 0, 180, fill=255)
    d.rectangle((C - 200, C - 300, C + 200, C - 180), fill=255)
    for sx in (-1, 1):
        cx = C + sx * 215
        d.ellipse((cx - 90, C - 290, cx + 90, C - 90), outline=255, width=36)
    d.rectangle((C - 200, C - 300, C + 200, C - 180), fill=255)
    d.pieslice((C - 200, C - 400, C + 200, C + 40), 0, 180, fill=255)
    d.rectangle((C - 36, C + 30, C + 36, C + 170), fill=255)
    d.rounded_rectangle((C - 170, C + 170, C + 170, C + 230), radius=16, fill=255)
    d.rounded_rectangle((C - 220, C + 240, C + 220, C + 310), radius=18, fill=255)


def _i_chaser(m):
    """Double chevron racing forward."""
    d = ImageDraw.Draw(m)
    for dx in (-150, 110):
        pts = [(C + dx - 90, C - 260), (C + dx + 30, C - 260), (C + dx + 200, C),
               (C + dx + 30, C + 260), (C + dx - 90, C + 260), (C + dx + 80, C)]
        d.polygon(pts, fill=255)


def _i_death_bowler(m):
    """Skull."""
    d = ImageDraw.Draw(m)
    d.ellipse((C - 240, C - 300, C + 240, C + 140), fill=255)
    d.rounded_rectangle((C - 150, C + 40, C + 150, C + 250), radius=40, fill=255)
    for sx in (-1, 1):
        d.ellipse((C + sx * 105 - 75, C - 120, C + sx * 105 + 75, C + 20), fill=0)
    d.polygon([(C, C + 40), (C - 40, C + 110), (C + 40, C + 110)], fill=0)
    for k in (-80, 0, 80):
        d.rectangle((C + k - 12, C + 170, C + k + 12, C + 250), fill=0)


def _i_powerplay_bowler(m):
    """Ball with a lightning bolt: strikes in the powerplay."""
    _ball(m, C - 70, C + 60, 190)
    d = ImageDraw.Draw(m)
    bolt = [(C + 210, C - 330), (C + 60, C - 80), (C + 160, C - 80), (C + 70, C + 150),
            (C + 300, C - 130), (C + 200, C - 130), (C + 310, C - 330)]
    d.polygon(bolt, fill=255)


def _i_spin_wizard(m):
    """Wizard hat with a star and a spin swirl."""
    d = ImageDraw.Draw(m)
    d.polygon([(C - 40, C - 340), (C + 200, C + 120), (C - 240, C + 120)], fill=255)
    d.ellipse((C - 320, C + 80, C + 280, C + 200), fill=255)
    star = []
    for i in range(10):
        r = 70 if i % 2 == 0 else 30
        a = math.radians(-90 + i * 36)
        star.append((C - 20 + r * math.cos(a), C - 30 + r * math.sin(a)))
    d.polygon(star, fill=0)
    _arc_arrow(m, C, C + 140, 330, 20, 160, 30, head=70)


def _i_bouncer_specialist(m):
    """Short ball path bouncing up steeply."""
    d = ImageDraw.Draw(m)
    _line(d, (C - 320, C - 120), (C - 40, C + 230), 40)
    _line(d, (C - 40, C + 230), (C + 210, C - 200), 40)
    _arrow_head(d, (C + 250, C - 270), -60, 120)
    d.rounded_rectangle((C - 340, C + 260, C + 340, C + 300), radius=14, fill=255)
    _ball(m, C - 40, C + 175, 70)


def _i_economical(m):
    """Padlock: runs locked up."""
    d = ImageDraw.Draw(m)
    d.arc((C - 170, C - 330, C + 170, C + 10), 180, 360, fill=255, width=60)
    d.rectangle((C - 170, C - 170, C - 110, C - 40), fill=255)
    d.rectangle((C + 110, C - 170, C + 170, C - 40), fill=255)
    d.rounded_rectangle((C - 260, C - 50, C + 260, C + 310), radius=50, fill=255)
    d.ellipse((C - 50, C + 50, C + 50, C + 150), fill=0)
    d.polygon([(C - 30, C + 120), (C + 30, C + 120), (C + 45, C + 230), (C - 45, C + 230)], fill=0)


def _i_wicket_hunter(m):
    """Stumps inside a crosshair."""
    d = ImageDraw.Draw(m)
    _ring(d, C, C, 320, 40)
    for a, b in (((C, C - 360), (C, C - 250)), ((C, C + 250), (C, C + 360)),
                 ((C - 360, C), (C - 250, C)), ((C + 250, C), (C + 360, C))):
        _line(d, a, b, 36)
    _stumps(m, C, C + 190, 330, gap=70, w=40)


def _i_cheatcode(m):
    """Code brackets  < / >  with a bat as the slash: the batter who breaks the game."""
    d = ImageDraw.Draw(m)
    _line(d, (C - 200, C - 190), (C - 360, C), 62)
    _line(d, (C - 360, C), (C - 200, C + 190), 62)
    _line(d, (C + 200, C - 190), (C + 360, C), 62)
    _line(d, (C + 360, C), (C + 200, C + 190), 62)
    m.paste(_bat(m, C, C, 500, 110, -65))


def _i_genius(m):
    """Light bulb with a cricket ball inside: the bowler who plans every over."""
    d = ImageDraw.Draw(m)
    _ring(d, C, C - 80, 250, 46)
    d.rounded_rectangle((C - 120, C + 160, C + 120, C + 220), radius=20, fill=255)
    d.rounded_rectangle((C - 100, C + 240, C + 100, C + 290), radius=20, fill=255)
    d.rounded_rectangle((C - 60, C + 310, C + 60, C + 350), radius=18, fill=255)
    _ball(m, C, C - 80, 120)
    for k in range(5):                      # rays
        a = math.radians(-160 + k * 35)
        _line(d, (C + 300 * math.cos(a), C - 80 + 300 * math.sin(a)),
              (C + 380 * math.cos(a), C - 80 + 380 * math.sin(a)), 36)


def _i_overdrive(m):
    """Three rising arrows over a power bolt: CheatCode at full throttle."""
    d = ImageDraw.Draw(m)
    for k, y in enumerate((C - 330, C - 150, C + 30)):
        w = 250 - k * 30
        d.polygon([(C, y), (C + w, y + 190), (C + w, y + 290), (C, y + 100), (C - w, y + 290), (C - w, y + 190)], fill=255)
    d.rounded_rectangle((C - 60, C + 250, C + 60, C + 360), radius=24, fill=255)


ICONS = {
    "Overdrive": _i_overdrive,
    "CheatCode": _i_cheatcode,
    "Genius": _i_genius,
    "Accumulator": _i_accumulator,
    "Blitz": _i_blitz,
    "Disruptor": _i_disruptor,
    "Maestro": _i_maestro,
    "Swing Master": _i_swing_master,
    "Swing King": _i_swing_king,
    "Yorker King": _i_yorker_king,
    "Lethal Pace": _i_lethal_pace,
    "Breakthrough": _i_breakthrough,
    "Aggressive": _i_aggressive,
    "Balanced": _i_balanced,
    "Anchor": _i_anchor,
    "Low Batting Quality": _i_low_batting,
    "Low Bowling Quality": _i_low_bowling,
    "Cover Drive Specialist": _i_cover_drive,
    "Chase Master": _i_chase_master,
    "Early Breaker": _i_early_breaker,
    "Googly Master": _i_googly_master,
    "Mr360": _i_mr360,
    "Mystery": _i_mystery,
    "Spell Finisher": _i_spell_finisher,
    "Mind Games": _i_mind_games,
    "Centurion": _i_centurion,
    "Finisher": _i_finisher,
    "Opener": _i_opener,
    "Power Hitter": _i_power_hitter,
    "Pinch Hitter": _i_pinch_hitter,
    "Clinical": _i_clinical,
    "Clutch": _i_clutch,
    "Match Winner": _i_match_winner,
    "Chaser": _i_chaser,
    "Death Bowler": _i_death_bowler,
    "Powerplay Bowler": _i_powerplay_bowler,
    "Spin Wizard": _i_spin_wizard,
    "Bouncer Specialist": _i_bouncer_specialist,
    "Economical": _i_economical,
    "Wicket Hunter": _i_wicket_hunter,
}


# ── the badge ────────────────────────────────────────────────────────────

def _sparkle(d, x, y, r, col):
    d.polygon([(x, y - r), (x + r * 0.22, y - r * 0.22), (x + r, y), (x + r * 0.22, y + r * 0.22),
               (x, y + r), (x - r * 0.22, y + r * 0.22), (x - r, y), (x - r * 0.22, y - r * 0.22)], fill=col)


GEM_OUT = [(C - 330, C - 300), (C + 330, C - 300), (C + 440, C - 110), (C, C + 420), (C - 440, C - 110)]
GEM_INN = [(C + (x - C) * 0.80, C + (y - C) * 0.80 - 14) for x, y in GEM_OUT]
GEM = {   # hi, mid, lo, dark outline, engraved ink
    1: ((255, 255, 255), (186, 194, 208), (96, 104, 120), (40, 44, 54), (30, 34, 44)),
    2: ((255, 244, 190), (226, 178, 70), (140, 92, 20), (52, 36, 10), (38, 28, 10)),
    3: ((255, 236, 230), (232, 150, 168), (146, 60, 88), (66, 22, 38), (60, 20, 34)),
}


def _grad(c1, c2, p1, p2):
    import numpy as np
    yy, xx = np.mgrid[0:S, 0:S].astype("float32")
    vx, vy = p2[0] - p1[0], p2[1] - p1[1]
    t = np.clip(((xx - p1[0]) * vx + (yy - p1[1]) * vy) / (vx * vx + vy * vy), 0, 1)[..., None]
    col = np.array(c1, "float32") * (1 - t) + np.array(c2, "float32") * t
    return Image.fromarray(col.astype("uint8")).convert("RGBA")


def _render(name: str, level: int) -> Image.Image:
    """Gem crest badge (wide top, pointed bottom): faceted metal rim, polished face, engraved icon."""
    import numpy as np
    hi, mid, lo, dark, ink = GEM[level]
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    sh = _poly_mask([(x + 10, y + 18) for x, y in GEM_OUT]).filter(ImageFilter.GaussianBlur(20))
    img.paste((0, 0, 0, 255), (0, 0), sh.point(lambda v: int(v * 0.5)))
    shades = [hi, mid, lo, lo, mid]                         # light from the top left
    for i in range(5):
        a, b = GEM_OUT[i], GEM_OUT[(i + 1) % 5]
        c, d = GEM_INN[(i + 1) % 5], GEM_INN[i]
        g = _grad(shades[i], lo if shades[i] == mid else mid, a, c)
        g.putalpha(_poly_mask([a, b, c, d]).filter(ImageFilter.GaussianBlur(0.8)))
        img.alpha_composite(g)
    d = ImageDraw.Draw(img)
    for i in range(5):
        d.line([GEM_OUT[i], GEM_INN[i]], fill=hi + (150,), width=3)
    d.line(GEM_OUT + [GEM_OUT[0]], fill=dark + (255,), width=5)
    table = _poly_mask(GEM_INN).filter(ImageFilter.GaussianBlur(1.0))
    face = _grad(hi, lo, (C - 300, C - 320), (C + 260, C + 330))
    face.putalpha(table)
    img.alpha_composite(face)
    yy, xx = np.mgrid[0:S, 0:S].astype("float32")
    for off, w, k in ((-120, 60, 0.55), (40, 26, 0.35)):    # polished sheen bands
        u = (xx - C) * 0.8 + (yy - C) * 0.6 - off
        band = Image.fromarray((np.exp(-(u / w) ** 2) * k * 255).astype("uint8"))
        sheen = Image.new("RGBA", (S, S), (255, 255, 240, 0))
        sheen.putalpha(ImageChops.multiply(band, table))
        img.alpha_composite(sheen)
    d.line(GEM_INN + [GEM_INN[0]], fill=lo + (220,), width=4)
    # engraved icon: the old icon art, scaled into the face
    full = Image.new("L", (S, S), 0)
    ICONS[name](full)
    k = 0.68
    icon = full.transform((S, S), Image.AFFINE, (1 / k, 0, C - C / k, 0, 1 / k, C - (C - 24) / k), Image.BICUBIC)
    icon = ImageChops.multiply(icon, table.filter(ImageFilter.MinFilter(15)))
    rim = ImageChops.subtract(icon.transform((S, S), Image.AFFINE, (1, 0, -5, 0, 1, -5)), icon)
    for col, m in ((hi, rim.filter(ImageFilter.GaussianBlur(1))), (ink, icon.filter(ImageFilter.GaussianBlur(0.8))),
                   (mid, ImageChops.subtract(icon, icon.filter(ImageFilter.MinFilter(9))).point(lambda v: int(v * 0.35)))):
        lay = Image.new("RGBA", (S, S), col + (0,))
        lay.putalpha(m)
        img.alpha_composite(lay)
    if level == 3:   # Golden Pink: a few sparkles on the rim
        for (x, y, r) in ((C + 300, C - 290, 40), (C - 410, C - 120, 30), (C + 200, C + 230, 24)):
            _sparkle(d, x, y, r, (255, 250, 240, 255))
    return img.resize((OUT, OUT), Image.LANCZOS)


def _slug(name: str) -> str:
    return name.strip().lower().replace(" ", "_")


def canonical(name: str | None) -> str | None:
    if not name:
        return None
    low = {k.lower(): k for k in ICONS}
    return low.get(str(name).strip().lower())


def get_badge(name: str | None, level: int | None) -> Image.Image | None:
    """The badge image for a playstyle at a level (None level = Gold). None if unknown."""
    key = canonical(name)
    if key is None:
        return None
    lvl = level if level in (1, 2, 3) else 2
    ck = (key, lvl)
    hit = _MEM.get(ck)
    if hit is not None:
        return hit.copy()
    path = CACHE_DIR / f"{_slug(key)}_L{lvl}_gem.png"   # _gem: new design, old cache files are ignored
    with _LOCK:
        try:
            if path.exists():
                img = Image.open(path).convert("RGBA")
            else:
                img = _render(key, lvl)
                img.quantize(colors=256, method=Image.FASTOCTREE, dither=Image.NONE).save(path, "PNG", optimize=True)
        except Exception as e:
            print(f"[playstyle badge] {key} L{lvl} failed: {type(e).__name__}: {e}")
            return None
    if len(_MEM) > 60:
        _MEM.clear()
    _MEM[ck] = img
    return img.copy()


if __name__ == "__main__":     # python playstyle_badges.py  -> draws every badge into the cache
    for n in ICONS:
        for lv in (1, 2, 3):
            get_badge(n, lv)
    print("done:", len(ICONS) * 3, "badges in", CACHE_DIR)
