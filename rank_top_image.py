"""Leaderboard image for `rcranktop` (1200 wide): every player in his own anime theme.

generate_rank_top(players, season_text) -> image bytes (JPEG)
generate_preview(player, rank)          -> image bytes, the theme preview of `rcranktheme`

players = list of dicts, best first:
    {"name": str, "tier": "Gold", "stars": 120, "wins": 30, "losses": 10, "avatar": bytes | None, "theme": "sakura"}

Top 3: tall panels with a big profile picture. Places 4-10: wide slanted strips.
"""
from __future__ import annotations

import io
import math
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

import rank_themes as rt

_HERE = Path(__file__).parent
_NAME, _NUM, _LAB = _HERE / "name_font.ttf", _HERE / "display_bold.ttf", _HERE / "label.ttf"
W = 1200
FILENAME = "ranktop.jpg"
INK, WHITE, SOFT = (9, 8, 20), (255, 255, 255), (214, 218, 238)
GOLD, SILVER, BRONZE = (255, 204, 72), (222, 230, 244), (240, 150, 88)
MEDAL = [GOLD, SILVER, BRONZE]
TIER_COLORS = {
    "Bronze": (232, 160, 98), "Silver": (214, 222, 236), "Gold": (255, 208, 80),
    "Platinum": (110, 214, 255), "Legendary": (255, 146, 70), "Ruby": (255, 92, 124),
}


@lru_cache(maxsize=128)
def _f(path: Path, size: int):
    try:
        return ImageFont.truetype(str(path), size)
    except Exception:
        return ImageFont.load_default(size=size)


def _fit(text: str, path: Path, size: int, max_w: float):
    while size > 14 and _f(path, size).getlength(text) > max_w:
        size -= 1
    return _f(path, size)


def _short(text: str, font, max_w: float) -> str:
    """Last safety for very long names: cut with dots."""
    if font.getlength(text) <= max_w:
        return text
    while text and font.getlength(text + "...") > max_w:
        text = text[:-1]
    return text + "..."


@lru_cache(maxsize=48)
def _art(key: str, kind: str, w: int, h: int) -> Image.Image:
    try:
        im = Image.open(rt.DIR / f"{key}_{kind}.jpg").convert("RGB")
        return ImageOps.fit(im, (w, h), Image.LANCZOS, centering=(0.5, 0.35))
    except Exception as e:
        print(f"[ranktop] theme picture missing: {key} {kind} ({type(e).__name__}: {e})")
        c = rt.accent(key) if key in rt.THEMES else (90, 90, 140)
        return Image.new("RGB", (w, h), tuple(int(v * 0.4) for v in c))


@lru_cache(maxsize=24)
def _front(key: str, w: int, h: int) -> Image.Image | None:
    """The part of a theme that sits in front of the profile picture (may be missing)."""
    path = rt.DIR / f"{key}_front.png"
    if not path.exists():
        return None
    try:
        return Image.open(path).convert("RGBA").resize((w, h), Image.LANCZOS)
    except Exception as e:
        print(f"[ranktop] {path.name}: {type(e).__name__}: {e}")
        return None


def _poly_mask(w: int, h: int, pts, s: int = 3) -> Image.Image:
    m = Image.new("L", (w * s, h * s), 0)
    ImageDraw.Draw(m).polygon([(x * s, y * s) for x, y in pts], fill=255)
    return m.resize((w, h), Image.LANCZOS)


def _outline(img, pts, col, width: int, s: int = 3):
    """Smooth outline of a shape (points in image coordinates)."""
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    x0, y0 = int(min(xs)) - width - 2, int(min(ys)) - width - 2
    w, h = int(max(xs)) + width + 3 - x0, int(max(ys)) + width + 3 - y0
    m = Image.new("L", (w * s, h * s), 0)
    q = [((x - x0) * s, (y - y0) * s) for x, y in pts]
    ImageDraw.Draw(m).line(q + [q[0], q[1]], fill=255, width=width * s, joint="curve")
    img.paste(col, (x0, y0), m.resize((w, h), Image.LANCZOS))


def _star(img, cx: float, cy: float, r: float, col, edge=None):
    s = 4
    n = int(r * 2 + 8)
    x0, y0 = int(cx - n / 2), int(cy - n / 2)

    def draw(rad, c):
        m = Image.new("L", (n * s, n * s), 0)
        pts = [((cx - x0 + (rad if i % 2 == 0 else rad * 0.47) * math.cos(math.radians(-90 + i * 36))) * s,
                (cy - y0 + (rad if i % 2 == 0 else rad * 0.47) * math.sin(math.radians(-90 + i * 36))) * s) for i in range(10)]
        ImageDraw.Draw(m).polygon(pts, fill=255)
        img.paste(c, (x0, y0), m.resize((n, n), Image.LANCZOS))
    if edge:
        draw(r + 3, edge)
    draw(r, col)


def _face(p: dict, d: int) -> Image.Image:
    if p.get("avatar"):
        try:
            return ImageOps.fit(Image.open(io.BytesIO(p["avatar"])).convert("RGB"), (d, d), Image.LANCZOS)
        except Exception:
            pass
    im = Image.new("RGB", (d, d), tuple(int(v * 0.35) for v in rt.accent(p["theme"])))
    ImageDraw.Draw(im).text((d // 2, d // 2), (p["name"] or "?")[:1].upper(), font=_f(_NAME, int(d * 0.55)), fill=WHITE, anchor="mm")
    return im


def _avatar(img, p: dict, cx: int, cy: int, r: int, ring: int, col, glow=None):
    s = 3
    if glow:
        g = Image.new("L", (r * 4, r * 4), 0)
        ImageDraw.Draw(g).ellipse((r - ring * 2, r - ring * 2, r * 3 + ring * 2, r * 3 + ring * 2), fill=235)
        img.paste(glow, (cx - r * 2, cy - r * 2), g.filter(ImageFilter.GaussianBlur(r // 6)))

    def disc(rad, c):
        m = Image.new("L", (rad * 2 * s, rad * 2 * s), 0)
        ImageDraw.Draw(m).ellipse((0, 0, rad * 2 * s - 1, rad * 2 * s - 1), fill=255)
        m = m.resize((rad * 2, rad * 2), Image.LANCZOS)
        img.paste(c, (cx - rad, cy - rad), m)
    disc(r + ring + 4, INK)
    disc(r + ring, col)
    disc(r + 3, INK)
    disc(r, _face(p, r * 2))


def _shade(img, box, mask, stops, col=INK):
    """Dark gradient inside a shape. stops = [(0..1 position, alpha)], left to right or (vertical) top to bottom."""
    x, y, w, h, vertical = box
    n = h if vertical else w
    line = Image.new("L", (1, n) if vertical else (n, 1))
    for i in range(n):
        t = i / max(1, n - 1)
        a = stops[-1][1]
        for (p0, a0), (p1, a1) in zip(stops, stops[1:]):
            if p0 <= t <= p1:
                a = a0 + (a1 - a0) * (t - p0) / max(1e-6, p1 - p0)
                break
        line.putpixel((0, i) if vertical else (i, 0), int(a))
    img.paste(col, (x, y), ImageChops.multiply(line.resize((w, h)), mask))


def _winrate(p) -> int:
    t = p["wins"] + p["losses"]
    return round(100 * p["wins"] / t) if t else 0


def _italic(img, x, cy, text, size, fill, edge=INK, stroke=6, k=0.16, anchor="l"):
    """Slanted, thick outlined text (rank numbers and the title). Returns its width."""
    f = _f(_NUM, size)
    w, h = int(f.getlength(text) + size * 0.6 + stroke * 2), int(size * 1.5)
    out = Image.new("L", (w, h), 0)
    ins = Image.new("L", (w, h), 0)
    pos = (stroke + 4, h // 2)
    ImageDraw.Draw(out).text(pos, text, font=f, fill=255, stroke_width=stroke, stroke_fill=255, anchor="lm")
    ImageDraw.Draw(ins).text(pos, text, font=f, fill=255, anchor="lm")
    m = (1, k, -k * h * 0.5 - size * 0.12, 0, 1, 0)
    out, ins = (q.transform((w, h), Image.AFFINE, m, Image.BICUBIC) for q in (out, ins))
    x0 = int(x if anchor == "l" else x - w)
    img.paste(edge, (x0 + 3, int(cy - h / 2) + 5), out)
    img.paste(edge, (x0, int(cy - h / 2)), out)
    if isinstance(fill, list):                       # two colours, top to bottom
        g = Image.new("RGB", (1, h))
        for i in range(h):
            t = min(1, max(0, (i - h * 0.25) / (h * 0.5)))
            g.putpixel((0, i), tuple(int(a + (b - a) * t) for a, b in zip(*fill)))
        fill = g.resize((w, h))
    img.paste(fill, (x0, int(cy - h / 2)), ins)
    return w


def _panel(img, p: dict, rank: int, x: int, y: int, w: int, sl: int = 26):
    """Tall panel for places 1-3."""
    med, acc = MEDAL[rank - 1], rt.accent(p["theme"])
    big = rank == 1
    k, h = w / 400, round(w * 1.4)                   # same shape as the pictures, so nothing is cut off
    pts = [(sl, 0), (w - 1, 0), (w - 1 - sl, h - 1), (0, h - 1)]
    mask = _poly_mask(w, h, pts)
    sh = Image.new("L", (w + 80, h + 80), 0)
    sh.paste(mask, (40, 40))
    img.paste(acc if big else (0, 0, 0), (x - 40, y - 40 + (0 if big else 10)),
              sh.filter(ImageFilter.GaussianBlur(22 if big else 12)).point(lambda v: int(v * 0.75)))
    img.paste(_art(p["theme"], "tall", w, h), (x, y), mask)
    _shade(img, (x, y, w, h, True), mask, [(0, 0), (0.58, 0), (0.72, 190), (1, 245)])
    r = int(89 * k)
    cx = x + w // 2
    _avatar(img, p, cx, y + int(h * 0.385), r, int(9 * k), med)
    _outline(img, [(x + a, y + b) for a, b in pts], INK, 12)
    _outline(img, [(x + a, y + b) for a, b in pts], med, 6)
    front = _front(p["theme"], w, h)
    if front is not None:                            # on top of the picture and the frame
        img.paste(front, (x, y), front)
    _italic(img, x + sl - 12, y + int(50 * k), str(rank), int(100 * k), [WHITE, med], stroke=int(8 * k))
    d = ImageDraw.Draw(img)
    f = _fit(p["name"], _NAME, int(44 * k), w - 70)
    d.text((cx, y + h * 0.735), _short(p["name"], f, w - 60), font=f, fill=WHITE, anchor="mm", stroke_width=4, stroke_fill=INK)
    sf = _f(_NUM, int(76 * k))
    s = str(p["stars"])
    tw = sf.getlength(s)
    sy = y + h * 0.838
    _star(img, cx - tw / 2 - 14 * k, sy - 2, 25 * k, GOLD, INK)
    d.text((cx + 26 * k, sy), s, font=sf, fill=(255, 226, 120), anchor="mm", stroke_width=4, stroke_fill=INK)
    a, b = p["tier"].upper(), f"{p['wins']}W  {p['losses']}L  {_winrate(p)}%"
    lf = _f(_LAB, int(27 * k))
    gap = 16 * k
    x0 = cx - (lf.getlength(a) + gap + lf.getlength(b)) / 2 - 6
    d.text((x0, y + h * 0.937), a, font=lf, fill=TIER_COLORS.get(p["tier"], GOLD), anchor="lm", stroke_width=2, stroke_fill=INK)
    d.text((x0 + lf.getlength(a) + gap, y + h * 0.937), b, font=lf, fill=WHITE, anchor="lm", stroke_width=2, stroke_fill=INK)


def _strip(img, p: dict, rank: int, x: int, y: int, w: int, h: int, sl: int = 24):
    """Wide strip for places 4-10."""
    acc = rt.accent(p["theme"])
    pts = [(sl, 0), (w - 1, 0), (w - 1 - sl, h - 1), (0, h - 1)]
    mask = _poly_mask(w, h, pts)
    img.paste(_art(p["theme"], "wide", w, h), (x, y), mask)
    _shade(img, (x, y, w, h, False), mask, [(0, 235), (0.30, 210), (0.46, 14), (0.60, 10), (0.74, 200), (1, 238)])
    _outline(img, [(x + a, y + b) for a, b in pts], INK, 7)
    _outline(img, [(x + a, y + b) for a, b in pts], acc, 3)
    cy = y + h // 2
    n = str(rank)
    _italic(img, x + (30 if len(n) == 1 else 14), cy, n, 60, [WHITE, acc], stroke=5)
    _avatar(img, p, x + 156, cy, 33, 4, acc)
    d = ImageDraw.Draw(img)
    f = _fit(p["name"], _NAME, 34, 330)
    d.text((x + 212, cy - 15), _short(p["name"], f, 330), font=f, fill=WHITE, anchor="lm", stroke_width=3, stroke_fill=INK)
    d.text((x + 212, cy + 22), p["tier"].upper(), font=_f(_LAB, 25), fill=TIER_COLORS.get(p["tier"], GOLD), anchor="lm",
           stroke_width=2, stroke_fill=INK)
    d.text((x + w - 290, cy - 13), f"{_winrate(p)}% WIN", font=_f(_LAB, 32), fill=WHITE, anchor="mm", stroke_width=2, stroke_fill=INK)
    d.text((x + w - 290, cy + 20), f"{p['wins']}W  {p['losses']}L", font=_f(_LAB, 25), fill=SOFT, anchor="mm", stroke_width=2, stroke_fill=INK)
    d.text((x + w - 88, cy + 1), str(p["stars"]), font=_f(_NUM, 58), fill=(255, 226, 120), anchor="rm", stroke_width=4, stroke_fill=INK)
    _star(img, x + w - 58, cy - 2, 19, GOLD, INK)


@lru_cache(maxsize=4)
def _page(h: int) -> Image.Image:
    """Night-blue manga page: dots that fade out and a few speed lines."""
    s = 2
    img = Image.new("RGB", (W, h), (13, 11, 30))
    top = Image.new("L", (1, h))
    for y in range(h):
        top.putpixel((0, y), int(150 * max(0, 1 - y / (h * 0.55))))
    img.paste((56, 34, 120), (0, 0), top.resize((W, h)))
    dots = Image.new("L", (W * s, h * s), 0)
    d = ImageDraw.Draw(dots)
    step = 22
    for j, y in enumerate(range(0, h + step, step // 2)):
        r = 7.0 * max(0.0, 1 - y / (h * 0.34)) + 6.0 * max(0.0, (y - h * 0.80) / (h * 0.2))
        if r > 0.6:
            for x in range(0 if j % 2 else step // 2, W + step, step):
                d.ellipse(((x - r) * s, (y - r) * s, (x + r) * s, (y + r) * s), fill=34)
    img.paste((150, 120, 255), (0, 0), dots.resize((W, h), Image.LANCZOS))
    lines = Image.new("L", (W, h), 0)
    d = ImageDraw.Draw(lines)
    for i in range(18):
        x = -200 + i * 97 + (i * 53) % 41
        d.polygon([(x, h), (x + h * 0.42, 0), (x + h * 0.42 + 3 + (i * 7) % 16, 0), (x + 2, h)], fill=16)
    img.paste((190, 170, 255), (0, 0), lines.filter(ImageFilter.GaussianBlur(0.8)))
    return img


def _jpeg(img) -> bytes:
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92, subsampling=0)
    return buf.getvalue()


def _clean(p: dict) -> dict:
    p = dict(p)
    if p.get("theme") not in rt.THEMES:
        p["theme"] = next(iter(rt.THEMES))
    return p


def generate_rank_top(players: list[dict], season_text: str = "", footer: str = "rcranktheme  to choose your own theme") -> bytes:
    players = [_clean(p) for p in players]
    rows = players[3:]
    top_y, big_h, sh, gap = 160, 594, 94, 12
    y_rows = top_y + big_h + 34
    h = y_rows + len(rows) * (sh + gap) + 62
    img = _page(h).copy()
    _italic(img, 34, 70, "RANKED TOP 10", 92, [WHITE, (190, 170, 255)], stroke=9)
    d = ImageDraw.Draw(img)
    if season_text:
        parts = season_text.upper().split(" ENDS ")
        if len(parts) == 2:
            d.text((W - 44, 46), f"{parts[0]} ENDS", font=_f(_LAB, 28), fill=SOFT, anchor="rm", stroke_width=3, stroke_fill=INK)
            d.text((W - 44, 88), parts[1], font=_f(_NUM, 46), fill=GOLD, anchor="rm", stroke_width=5, stroke_fill=INK)
        else:
            d.text((W - 44, 70), season_text.upper(), font=_f(_LAB, 30), fill=GOLD, anchor="rm", stroke_width=3, stroke_fill=INK)
    spots = {2: (30, top_y + 82, 366), 3: (804, top_y + 82, 366), 1: (388, top_y, 424)}
    for rank in (2, 3, 1):
        if len(players) >= rank:
            _panel(img, players[rank - 1], rank, *spots[rank])
    y = y_rows
    for i, p in enumerate(rows):
        _strip(img, p, i + 4, 30, y, W - 60, sh)
        y += sh + gap
    ImageDraw.Draw(img).text((W / 2, h - 34), footer, font=_f(_LAB, 28), fill=SOFT, anchor="mm")
    return _jpeg(img)


def generate_preview(player: dict, rank: int = 0) -> bytes:
    """How this theme looks for this player: top 3 panel on the left, the strip on the right."""
    p = _clean(player)
    img = _page(560).copy()
    _panel(img, p, 1, 34, 24, 366)
    d = ImageDraw.Draw(img)
    _italic(img, 440, 104, rt.label(p["theme"]).upper(), 78, [WHITE, rt.accent(p["theme"])], stroke=8)
    d.text((452, 168), rt.THEMES[p["theme"]][2], font=_f(_LAB, 32), fill=SOFT, anchor="lm")
    d.text((452, 262), "TOP 3", font=_f(_LAB, 28), fill=GOLD, anchor="lm")
    d.text((452, 298), "Big panel with your profile picture", font=_f(_LAB, 28), fill=WHITE, anchor="lm")
    d.text((452, 366), "PLACES 4 TO 10", font=_f(_LAB, 28), fill=GOLD, anchor="lm")
    strip = _page(560).crop((0, 400, W, 494))
    _strip(strip, p, rank if 4 <= rank <= 10 else 4, 30, 0, W - 60, 94)
    s = strip.crop((26, 0, W - 26, 94)).resize((742, 61), Image.LANCZOS)
    img.paste(s, (434, 400))
    return _jpeg(img)
