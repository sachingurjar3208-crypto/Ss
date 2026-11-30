"""Per-card outline shapes (/cardshape playername:...).

The card is drawn as a full rectangle first, then cut to the chosen shape and a border line is drawn
along the shape (colour from /editcard border: white default, gold, yellow, green, blue or none).
Every shape is a polygon in output pixels (1037 x 1517); `inset` moves it inward (used for the border).
"""
from __future__ import annotations

import io
import math

from PIL import Image, ImageDraw

W, H = 1037, 1517
SS = 2                                  # supersampling for smooth edges
BORDER_INSET = 18
BORDER_W = 5
BORDER_COLOURS = {"white": (246, 248, 252), "gold": (236, 192, 96), "yellow": (255, 214, 40),
                  "green": (60, 200, 110), "blue": (70, 150, 255)}


def _arc(cx, cy, rx, ry, a0, a1, n=24):
    return [(cx + rx * math.cos(math.radians(a0 + (a1 - a0) * k / n)),
             cy + ry * math.sin(math.radians(a0 + (a1 - a0) * k / n))) for k in range(n + 1)]


def _rr(i, r):
    """Rounded rectangle."""
    x0, y0, x1, y1 = i, i, W - i, H - i
    r = max(1, r)
    return (_arc(x1 - r, y0 + r, r, r, -90, 0) + _arc(x1 - r, y1 - r, r, r, 0, 90)
            + _arc(x0 + r, y1 - r, r, r, 90, 180) + _arc(x0 + r, y0 + r, r, r, 180, 270))


def _cut(i, c, corners=(1, 1, 1, 1)):
    """Rectangle with straight cut corners (TL, TR, BR, BL flags)."""
    x0, y0, x1, y1 = i, i, W - i, H - i
    tl, tr, br, bl = (c if f else 0 for f in corners)
    pts = [(x0 + tl, y0), (x1 - tr, y0), (x1, y0 + tr), (x1, y1 - br), (x1 - br, y1), (x0 + bl, y1), (x0, y1 - bl),
           (x0, y0 + tl)]
    return pts


def _shield(i):
    x0, y0, x1, y1 = i, i, W - i, H - i
    r = 34
    side_end = y1 - 130
    pts = _arc(x1 - r, y0 + r, r, r, -90, 0, 10)
    pts += [(x1, side_end)] + [(W / 2 + (x1 - W / 2) * math.cos(t * math.pi / 2),
                                side_end + (y1 - side_end) * math.sin(t * math.pi / 2)) for t in
                               [k / 20 for k in range(1, 21)]]
    pts += [(W / 2 - (W / 2 - x0) * math.cos(t * math.pi / 2),
             side_end + (y1 - side_end) * math.sin(t * math.pi / 2)) for t in [k / 20 for k in range(20, 0, -1)]]
    pts += [(x0, side_end)] + _arc(x0 + r, y0 + r, r, r, 180, 270, 10)
    return pts


def _crest(i):
    """Flat sides, a peaked top with two small shoulders (trading-card crest)."""
    x0, y0, x1, y1 = i, i, W - i, H - i
    top = y0 + 70
    return [(x0, top), (W / 2 - 150, top), (W / 2 - 95, y0 + 38), (W / 2, y0), (W / 2 + 95, y0 + 38),
            (W / 2 + 150, top), (x1, top), (x1, y1 - 36), (x1 - 36, y1), (x0 + 36, y1), (x0, y1 - 36)]


def _hexagon(i):
    x0, y0, x1, y1 = i, i, W - i, H - i
    h = 95
    return [(W / 2, y0), (x1, y0 + h), (x1, y1 - h), (W / 2, y1), (x0, y1 - h), (x0, y0 + h)]


def _arch(i):
    x0, y0, x1, y1 = i, i, W - i, H - i
    r = 36
    return (_arc(W / 2, y0 + 170, (x1 - x0) / 2, 170, 180, 360, 40) + _arc(x1 - r, y1 - r, r, r, 0, 90, 10)
            + _arc(x0 + r, y1 - r, r, r, 90, 180, 10))


def _ticket(i):
    x0, y0, x1, y1 = i, i, W - i, H - i
    r, n, ny = 30, 38, 1080
    pts = _arc(x1 - r, y0 + r, r, r, -90, 0, 10) + _arc(x1, ny, n, n, -90, -270, 20)
    pts += _arc(x1 - r, y1 - r, r, r, 0, 90, 10) + _arc(x0 + r, y1 - r, r, r, 90, 180, 10)
    pts += _arc(x0, ny, n, n, 90, -90, 20) + _arc(x0 + r, y0 + r, r, r, 180, 270, 10)
    return pts


def _scallop(i):
    """Inverted round corners."""
    x0, y0, x1, y1 = i, i, W - i, H - i
    r = 64
    return (_arc(x1, y0, r, r, 180, 90, 14) + _arc(x1, y1, r, r, 270, 180, 14)
            + _arc(x0, y1, r, r, 0, -90, 14) + _arc(x0, y0, r, r, 90, 0, 14))


def _diamond_top(i):
    x0, y0, x1, y1 = i, i, W - i, H - i
    r = 34
    return ([(W / 2, y0), (x1, y0 + 85)] + _arc(x1 - r, y1 - r, r, r, 0, 90, 10)
            + _arc(x0 + r, y1 - r, r, r, 90, 180, 10) + [(x0, y0 + 85)])


def _wave(i):
    x0, y0, x1, y1 = i, i, W - i, H - i
    r, amp = 34, 22
    pts = _arc(x1 - r, y0 + r, r, r, -90, 0, 10)
    pts += [(x, y1 - amp - amp * math.sin((x - x0) / (x1 - x0) * math.pi * 3)) for x in
            [x1 - k * (x1 - x0) / 60 for k in range(61)]]
    pts += _arc(x0 + r, y0 + r, r, r, 180, 270, 10)
    return pts


def _tab(i):
    """Folder tab on the top left."""
    x0, y0, x1, y1 = i, i, W - i, H - i
    r, t = 30, 60
    return ([(x0 + r, y0), (x0 + 420, y0), (x0 + 480, y0 + t)] + _arc(x1 - r, y0 + t + r, r, r, -90, 0, 10)
            + _arc(x1 - r, y1 - r, r, r, 0, 90, 10) + _arc(x0 + r, y1 - r, r, r, 90, 180, 10)
            + _arc(x0 + r, y0 + r, r, r, 180, 270, 10))


def _stamp(i):
    """Postage stamp: small round bites all around."""
    x0, y0, x1, y1 = i, i, W - i, H - i
    b, step = 12, 42
    pts = []

    def edge(ax, ay, bx, by, inward):
        L = math.hypot(bx - ax, by - ay)
        n = max(1, int(L // step))
        for k in range(n):
            cx = ax + (bx - ax) * (k + 0.5) / n
            cy = ay + (by - ay) * (k + 0.5) / n
            ang = math.degrees(math.atan2(by - ay, bx - ax))
            pts.extend(_arc(cx, cy, b, b, ang + 180, ang + 180 - 180 * inward, 8))
    edge(x0, y0, x1, y0, 1)
    edge(x1, y0, x1, y1, 1)
    edge(x1, y1, x0, y1, 1)
    edge(x0, y1, x0, y0, 1)
    return pts


def _slant(i):
    x0, y0, x1, y1 = i, i, W - i, H - i
    s = 46
    return [(x0 + s, y0), (x1, y0), (x1 - s, y1), (x0, y1)]


def _ribbon(i):
    """Flat top, bottom with a V notch (ribbon end)."""
    x0, y0, x1, y1 = i, i, W - i, H - i
    r = 34
    return (_arc(x1 - r, y0 + r, r, r, -90, 0, 10) + [(x1, y1), (W / 2, y1 - 70), (x0, y1)]
            + _arc(x0 + r, y0 + r, r, r, 180, 270, 10))


SHAPES = {
    "rounded":  ("Rounded rectangle", lambda i: _rr(i, 40)),
    "sharp":    ("Sharp rectangle", lambda i: _rr(i, 4)),
    "pill":     ("Pill (very round)", lambda i: _rr(i, 150)),
    "cut2":     ("Cut corners (2)", lambda i: _cut(i, 70, (0, 1, 0, 1))),
    "cut4":     ("Cut corners (4)", lambda i: _cut(i, 60)),
    "bevel":    ("Bevel (small cuts)", lambda i: _cut(i, 26)),
    "octagon":  ("Octagon", lambda i: _cut(i, 150)),
    "shield":   ("Shield (pointed bottom)", _shield),
    "crest":    ("Crest (peaked top)", _crest),
    "hexagon":  ("Hexagon", _hexagon),
    "arch":     ("Arch (round top)", _arch),
    "ticket":   ("Ticket (side notches)", _ticket),
    "scallop":  ("Scallop corners", _scallop),
    "diamond":  ("Diamond top", _diamond_top),
    "wave":     ("Wave bottom", _wave),
    "tab":      ("Folder tab", _tab),
    "stamp":    ("Stamp (perforated)", _stamp),
    "slant":    ("Slanted", _slant),
    "ribbon":   ("Ribbon (V bottom)", _ribbon),
}


def shape_of(card_row) -> str | None:
    try:
        v = card_row["card_shape"]
    except (KeyError, IndexError, TypeError):
        return None
    v = str(v or "").strip().lower()
    return v if v in SHAPES else None


def apply(png: io.BytesIO, shape: str, border_style: str | None) -> io.BytesIO:
    """Cut the rendered card to `shape` and draw the border line along it."""
    fn = SHAPES[shape][1]
    img = Image.open(png).convert("RGBA")
    if img.size != (W, H):
        img = img.resize((W, H), Image.LANCZOS)
    m = Image.new("L", (W * SS, H * SS), 0)
    ImageDraw.Draw(m).polygon([(x * SS, y * SS) for x, y in fn(0)], fill=255)
    img.putalpha(m.resize((W, H), Image.LANCZOS))
    style = str(border_style or "white").strip().lower()
    if style != "none":
        col = BORDER_COLOURS.get(style, BORDER_COLOURS["white"])
        lay = Image.new("L", (W * SS, H * SS), 0)
        pts = [(x * SS, y * SS) for x, y in fn(BORDER_INSET)]
        ImageDraw.Draw(lay).line(pts + [pts[0]], fill=255, width=BORDER_W * SS, joint="curve")
        lay = lay.resize((W, H), Image.LANCZOS)
        img.paste(col + (255,), (0, 0), Image.composite(lay, Image.new("L", (W, H), 0), img.getchannel("A")))
    out = io.BytesIO()
    img.save(out, format="PNG")
    out.seek(0)
    return out
