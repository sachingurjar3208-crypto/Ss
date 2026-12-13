"""Draws the live field: a wagon-wheel ground with every fielder shown as a small card.

render(live_field, team_name) -> PNG bytes. Pillow only (no extra packages), about 0.2 s.
Pictures are cached by the exact field, so showing the same field again costs nothing.
"""
from __future__ import annotations

import io
import math
from collections import OrderedDict
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import field_setup as fs

_HERE = Path(__file__).parent
W = 1000                 # final width
FIELD_TOP = 150          # ground starts below the header
R = 392                  # boundary radius (final pixels)
CX, CY = W // 2, FIELD_TOP + 450
H = FIELD_TOP + 930
SS = 2                   # supersampling for smooth circles

CARD_W = 58              # small card width
_GOLD = (255, 204, 51)
_WHITE = (255, 255, 255)
_LEG = (120, 200, 255)

_thumb_cache: "OrderedDict[str, Image.Image]" = OrderedDict()
_png_cache: "OrderedDict[tuple, bytes]" = OrderedDict()
_THUMB_MAX = 250
_PNG_MAX = 60


def _font(size: int, bold: bool = True):
    for name in (("label.ttf", "name_font.ttf") if bold else ("name_font.ttf", "label.ttf")):
        p = _HERE / name
        if p.exists():
            try:
                return ImageFont.truetype(str(p), size)
            except Exception:
                continue
    try:
        return ImageFont.truetype("DejaVuSans-Bold.ttf", size)
    except Exception:
        return ImageFont.load_default()


def _safe(text: str) -> str:
    return str(text).replace("’", "'")


def _disp_r(r: float) -> float:
    """Picture only: the ring and close catchers are pushed out a little so the cards fit."""
    return r * 0.93 if r > fs.CIRCLE_R else 0.13 + r * 0.92


def _pt(angle: float, r: float, scale: float = 1.0) -> tuple[float, float]:
    a = math.radians(angle)
    return (CX + math.cos(a) * R * r) * scale, (CY - math.sin(a) * R * r) * scale


# ── ground (drawn once, cached) ───────────────────────────────────────────────
_ground_cache: Image.Image | None = None


def _ground() -> Image.Image:
    global _ground_cache
    if _ground_cache is not None:
        return _ground_cache.copy()
    s = SS
    img = Image.new("RGB", (W * s, H * s), (10, 18, 14))
    d = ImageDraw.Draw(img)
    # soft vertical background gradient
    for y in range(0, H * s, 4):
        t = y / (H * s)
        d.rectangle((0, y, W * s, y + 4), fill=(int(14 - 6 * t), int(26 - 12 * t), int(19 - 8 * t)))
    cx, cy, r = CX * s, CY * s, R * s
    d.ellipse((cx - r * 1.045, cy - r * 1.045, cx + r * 1.045, cy + r * 1.045), fill=(236, 236, 228))  # rope
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(34, 112, 52))
    # mowing stripes
    stripes = Image.new("L", img.size, 0)
    sd = ImageDraw.Draw(stripes)
    step = int(r / 6)
    for i in range(-8, 9, 2):
        x0 = cx + i * step
        sd.rectangle((x0, cy - r, x0 + step, cy + r), fill=16)
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).ellipse((cx - r, cy - r, cx + r, cy + r), fill=255)
    stripes = Image.composite(stripes, Image.new("L", img.size, 0), mask)
    img = Image.composite(Image.new("RGB", img.size, (60, 150, 80)), img, stripes)
    d = ImageDraw.Draw(img)
    # zone spokes
    for z, a in fs.ZONES.items():
        b = a + 22.5
        x, y = _pt(b, 1.0, s)
        _dashed(d, (cx, cy), (x, y), (110, 170, 125), 2 * s, 18 * s, 14 * s)
    # 30-yard circle (dashed)
    cr = r * fs.CIRCLE_R
    n = 72
    for i in range(n):
        if i % 2:
            continue
        a0, a1 = 360 * i / n, 360 * (i + 1) / n
        d.arc((cx - cr, cy - cr, cx + cr, cy + cr), a0, a1, fill=(255, 255, 255), width=3 * s)
    # pitch
    pw, ph = r * 0.07, r * 0.34
    d.rectangle((cx - pw / 2, cy - r * 0.05, cx + pw / 2, cy - r * 0.05 + ph), fill=(204, 178, 122))
    for yy in (cy, cy + ph - r * 0.1):
        d.line((cx - pw * 0.8, yy, cx + pw * 0.8, yy), fill=(255, 255, 255), width=2 * s)
    img = img.resize((W, H), Image.LANCZOS)
    d = ImageDraw.Draw(img)
    # zone names on the rope
    f = _font(24)
    for z, a in fs.ZONES.items():
        x, y = _pt(a, 1.10)
        _text(d, (x, y), z.upper(), f, _GOLD, stroke=3)
    fo = _font(26)
    _text(d, (CX - R + 10, H - 26), "OFF SIDE", fo, _WHITE, anchor="lm", stroke=3)
    _text(d, (CX + R - 10, H - 26), "LEG SIDE", fo, _LEG, anchor="rm", stroke=3)
    _ground_cache = img
    return img.copy()


def _dashed(d, p0, p1, fill, width, dash, gap):
    x0, y0 = p0
    x1, y1 = p1
    L = math.hypot(x1 - x0, y1 - y0)
    if L <= 0:
        return
    ux, uy = (x1 - x0) / L, (y1 - y0) / L
    t = 0.0
    col = fill[:3]
    while t < L:
        t2 = min(L, t + dash)
        d.line((x0 + ux * t, y0 + uy * t, x0 + ux * t2, y0 + uy * t2), fill=col, width=width)
        t = t2 + gap


def _text(d, xy, text, font, fill, anchor="mm", stroke=0):
    d.text(xy, _safe(text), font=font, fill=fill, anchor=anchor, stroke_width=stroke, stroke_fill=(8, 12, 10))


# ── cards ─────────────────────────────────────────────────────────────────────
def _card_path(player) -> str | None:
    name = fs._name(player)
    try:
        import card_db
        row = card_db.get_card(name)
        return row["image_path"] if row is not None else None
    except Exception:
        return None


def _thumb(player) -> Image.Image:
    path = _card_path(player)
    key = path or f"none:{fs._name(player)}"
    hit = _thumb_cache.get(key)
    if hit is not None:
        _thumb_cache.move_to_end(key)
        return hit
    img = None
    if path:
        try:
            # Read the card straight from disk and shrink it (fast, and writes nothing).
            with Image.open(path) as full:
                full.draft("RGB", (CARD_W * 3, CARD_W * 5))      # JPEG: decode at a smaller size
                full = full.convert("RGBA")
                h = round(full.height * CARD_W / full.width)
                img = full.resize((CARD_W, h), Image.LANCZOS)
        except Exception as e:
            print(f"[field_image] card skipped for {fs._name(player)}: {type(e).__name__}: {e}")
    if img is None:
        img = _blank_card(player)
    _thumb_cache[key] = img
    if len(_thumb_cache) > _THUMB_MAX:
        _thumb_cache.popitem(last=False)
    return img


def _blank_card(player) -> Image.Image:
    h = round(CARD_W * 1.46)
    img = Image.new("RGBA", (CARD_W, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((0, 0, CARD_W - 1, h - 1), radius=8, fill=(40, 52, 70), outline=(200, 210, 230), width=2)
    initials = "".join(w[0] for w in fs._clean_name(fs._name(player)).split()[:2]).upper() or "?"
    _text(d, (CARD_W / 2, h / 2), initials, _font(24), _WHITE)
    return img


def _relax(items: list[dict]) -> None:
    """Push overlapping cards apart a little (close catchers stand next to each other)."""
    for _ in range(80):
        moved = False
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                dx, dy = b["x"] - a["x"], b["y"] - a["y"]
                ox = (a["w"] + b["w"]) / 2 + 4 - abs(dx)
                oy = (a["h"] + b["h"]) / 2 + 4 - abs(dy)
                if ox > 0 and oy > 0:
                    moved = True
                    if ox < oy:
                        push = ox / 2 * (1 if dx >= 0 else -1)
                        a["x"] -= push * (0 if a["fixed"] else 1)
                        b["x"] += push * (0 if b["fixed"] else 1)
                    else:
                        push = oy / 2 * (1 if dy >= 0 else -1)
                        a["y"] -= push * (0 if a["fixed"] else 1)
                        b["y"] += push * (0 if b["fixed"] else 1)
        if not moved:
            break


# ── render ────────────────────────────────────────────────────────────────────
def _cache_key(lf: fs.LiveField, team_name: str) -> tuple:
    return (lf.name, lf.phase, team_name,
            tuple(sorted((s, fs._name(p)) for s, p in lf.spots.items())),
            fs._name(lf.keeper), fs._name(lf.bowler) if lf.bowler is not None else "")


def render(lf: fs.LiveField, team_name: str = "") -> bytes:
    key = _cache_key(lf, team_name)
    hit = _png_cache.get(key)
    if hit is not None:
        _png_cache.move_to_end(key)
        return hit

    img = _ground().convert("RGBA")
    d = ImageDraw.Draw(img)

    # header
    _text(d, (W / 2, 50), f"FIELD  ·  {lf.name.upper()}", _font(54), _GOLD, stroke=2)
    phase = {"powerplay": "POWERPLAY", "middle": "MIDDLE OVERS", "death": "DEATH OVERS"}.get(lf.phase, "")
    sub = "  ·  ".join(x for x in (_safe(team_name).upper()[:28], phase,
                                    f"{lf.outside()} ON THE ROPE", "AUTO" if lf.mode == "auto" else "SET BY CAPTAIN") if x)
    _text(d, (W / 2, 104), sub, _font(26), (225, 235, 228), stroke=2)

    # people: 9 fielders + keeper + bowler
    items = []
    people = [(s, p, False) for s, p in lf.spots.items()]
    if lf.keeper is not None:
        people.append(("Keeper", lf.keeper, True))
    if lf.bowler is not None:
        people.append(("Bowler", lf.bowler, True))
    for spot, p, fixed in people:
        th = _thumb(p)
        ang, rr = fs.POSITIONS[spot]
        x, y = _pt(ang, _disp_r(rr))
        label = fs._short(fs._clean_name(fs._name(p))).upper()[:12]
        lw = d.textlength(_safe(label), font=_font(17)) + 16
        items.append({"spot": spot, "p": p, "img": th, "label": label, "x": x, "y": y,
                      "w": max(th.width, lw), "h": th.height + 32,
                      "fixed": spot == "Bowler"})
    _relax(items)

    shadow = Image.new("RGBA", img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    for it in items:
        x0, y0 = it["x"] - it["w"] / 2, it["y"] - it["h"] / 2
        sd.rounded_rectangle((x0 + 3, y0 + 5, x0 + it["w"] + 3, y0 + it["img"].height + 5), radius=8, fill=(0, 0, 0, 150))
    shadow = shadow.filter(ImageFilter.GaussianBlur(5))
    img = Image.alpha_composite(img, shadow)
    d = ImageDraw.Draw(img)

    fname = _font(17)
    fpos = _font(12, bold=False)
    for it in items:
        th = it["img"]
        x0 = round(it["x"] - th.width / 2)
        y0 = round(it["y"] - it["h"] / 2)
        img.alpha_composite(th, (x0, y0))
        deep = it["spot"] in fs.POSITIONS and fs.is_deep(it["spot"])
        col = (77, 191, 255) if it["spot"] in fs.FIXED else ((255, 140, 40) if deep else _GOLD)
        label = it["label"]
        ty = y0 + th.height + 11
        tw = d.textlength(_safe(label), font=fname)
        d.rounded_rectangle((it["x"] - tw / 2 - 7, ty - 10, it["x"] + tw / 2 + 7, ty + 10), radius=9,
                            fill=(12, 16, 14, 235), outline=col, width=2)
        _text(d, (it["x"], ty), label, fname, _WHITE)
        _text(d, (it["x"], ty + 19), it["spot"], fpos, col, stroke=2)

    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG")
    data = out.getvalue()
    _png_cache[key] = data
    if len(_png_cache) > _PNG_MAX:
        _png_cache.popitem(last=False)
    return data


# ── post-match wagon wheel ────────────────────────────────────────────────────
_WW_COLORS = {1: (235, 235, 235), 2: (255, 214, 64), 3: (255, 150, 40), 4: (64, 170, 255), 6: (255, 64, 96)}
_WW_LEN = {1: 0.36, 2: 0.58, 3: 0.76, 4: 1.0, 6: 1.10}
_WW_WIDTH = {1: 2, 2: 3, 3: 3, 4: 4, 6: 5}


def _ww_panel(img, cx, cy, r, shots, title, sub, rng):
    s = SS
    big = Image.new("RGBA", (int(r * 2.9) * s, int(r * 2.9) * s), (0, 0, 0, 0))
    bcx = bcy = big.width // 2
    d = ImageDraw.Draw(big)
    R2 = r * s
    d.ellipse((bcx - R2 * 1.04, bcy - R2 * 1.04, bcx + R2 * 1.04, bcy + R2 * 1.04), fill=(236, 236, 228))
    d.ellipse((bcx - R2, bcy - R2, bcx + R2, bcy + R2), fill=(34, 112, 52))
    cr = R2 * fs.CIRCLE_R
    for i in range(0, 72, 2):
        d.arc((bcx - cr, bcy - cr, bcx + cr, bcy + cr), 5 * i, 5 * i + 5, fill=(255, 255, 255), width=2 * s)
    for z, a in fs.ZONES.items():
        b = math.radians(a + 22.5)
        d.line((bcx, bcy, bcx + math.cos(b) * R2, bcy - math.sin(b) * R2), fill=(95, 150, 108), width=s)
    pw, ph = R2 * 0.07, R2 * 0.34
    d.rectangle((bcx - pw / 2, bcy - R2 * 0.05, bcx + pw / 2, bcy - R2 * 0.05 + ph), fill=(204, 178, 122))
    # shots: smaller first so the boundaries sit on top
    for runs, zone in sorted(shots, key=lambda t: t[0]):
        a = math.radians(fs.ZONES.get(zone, 270) + rng.uniform(-19, 19))
        L = R2 * _WW_LEN.get(runs, 0.5) * rng.uniform(0.9, 1.0)
        d.line((bcx, bcy, bcx + math.cos(a) * L, bcy - math.sin(a) * L), fill=_WW_COLORS.get(runs, (255, 255, 255)),
               width=_WW_WIDTH.get(runs, 2) * s)
    d.ellipse((bcx - 6 * s, bcy - 6 * s, bcx + 6 * s, bcy + 6 * s), fill=(255, 64, 64))
    small = big.resize((big.width // s, big.height // s), Image.LANCZOS)
    img.alpha_composite(small, (int(cx - small.width / 2), int(cy - small.height / 2)))
    d2 = ImageDraw.Draw(img)
    # runs per zone on the rope
    per = {z: 0 for z in fs.ZONES}
    for runs, zone in shots:
        if zone in per:
            per[zone] += runs
    f = _font(20)
    for z, a in fs.ZONES.items():
        x = cx + math.cos(math.radians(a)) * r * 1.2
        y = cy - math.sin(math.radians(a)) * r * 1.2
        _text(d2, (x, y - 10), z.upper(), _font(15), _GOLD, stroke=2)
        _text(d2, (x, y + 10), str(per[z]), f, _WHITE, stroke=2)
    _text(d2, (cx, cy - r * 1.72), title, _font(32), _GOLD, stroke=2)
    _text(d2, (cx, cy - r * 1.72 + 34), sub, _font(20), (225, 235, 228), stroke=2)
    # totals by type
    cnt = {k: sum(1 for rr, _ in shots if rr == k) for k in (1, 2, 3, 4, 6)}
    labels = [(1, "1s"), (2, "2s"), (3, "3s"), (4, "4s"), (6, "6s")]
    x0 = cx - 2 * 70
    for i, (k, lab) in enumerate(labels):
        x = x0 + i * 70
        y = cy + r * 1.42
        d2.line((x - 26, y, x - 8, y), fill=_WW_COLORS[k], width=_WW_WIDTH[k] + 1)
        _text(d2, (x + 14, y), f"{cnt[k]} {lab}", _font(18), _WHITE, stroke=2)


def render_wagon(innings: list[dict]) -> bytes:
    """innings = [{"title": "A XI", "sub": "145/6 (20 ov)", "shots": [(runs, zone), ...]}, ...] (1 or 2)."""
    import random as _r
    n = max(1, len(innings))
    PW, PH = 620, 760
    img = Image.new("RGBA", (PW * n, PH + 110), (12, 20, 15, 255))
    d = ImageDraw.Draw(img)
    for y in range(0, img.height, 4):
        t = y / img.height
        d.rectangle((0, y, img.width, y + 4), fill=(int(14 - 6 * t), int(26 - 12 * t), int(19 - 8 * t), 255))
    _text(d, (img.width / 2, 42), "WAGON WHEEL", _font(48), _GOLD, stroke=2)
    rng = _r.Random(7)
    for i, inn in enumerate(innings):
        _ww_panel(img, PW * i + PW / 2, 120 + PH / 2, 205, inn.get("shots", []), inn.get("title", ""), inn.get("sub", ""), rng)
    out = io.BytesIO()
    img.convert("RGB").save(out, format="PNG")
    return out.getvalue()
