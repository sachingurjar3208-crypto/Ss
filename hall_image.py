"""Honours board image for `rchall` (1080x1350): the champion's photo in the gold frame, his name engraved on
the brass plate and every season's champion in gold letters on the green board.

generate_hall(champ, rows, running) -> JPEG bytes
  champ   = {"season": "Season 2", "name": str, "tier": "Ruby", "stars": 210, "wins": 80 | None, "losses": 20 | None, "avatar": bytes | None}
  rows    = [{"season", "name", "tier", "stars", "on": bool}] (newest first, at most ROWS)
  running = {"season": "Season 3", "ends": "26 Jan 2027"} | None
"""
from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

_HERE = Path(__file__).parent
_WALL = _HERE / "tournament_art" / "hall.jpg"
_CIN, _LAB = _HERE / "cinzel.ttf", _HERE / "label.ttf"
FILENAME = "hall_of_fame.jpg"
W, H = 1080, 1350
ROWS = 5
CX, CY, R = 540, 507, 178                 # hole of the gold frame
GOLD, PALE, SOFT = (240, 196, 104), (255, 236, 190), (186, 190, 158)


@lru_cache(maxsize=96)
def _f(path: Path, size: int, weight: int = 700):
    f = ImageFont.truetype(str(path), size)
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass
    return f


def _fit(text, path, size, max_w, weight=700, space=0):
    while size > 16 and _f(path, size, weight).getlength(text) + space * len(text) > max_w:
        size -= 1
    return _f(path, size, weight)


def _mask(text, xy, font, anchor="mm", space=0):
    """Letter mask on the whole page; `space` = extra pixels between letters."""
    m = Image.new("L", (W, H), 0)
    d = ImageDraw.Draw(m)
    if not space:
        d.text(xy, text, font=font, fill=255, anchor=anchor)
        return m
    w = sum(font.getlength(c) for c in text) + space * (len(text) - 1)
    x = xy[0] - {"l": 0, "m": w / 2, "r": w}[anchor[0]]
    for c in text:
        d.text((x, xy[1]), c, font=font, fill=255, anchor="l" + anchor[1])
        x += font.getlength(c) + space
    return m


def _gradient(y0, y1, stops):
    g = Image.new("RGB", (1, H), stops[-1][1])
    for y in range(H):
        t = min(1, max(0, (y - y0) / max(1, y1 - y0)))
        for (a, ca), (b, cb) in zip(stops, stops[1:]):
            if a <= t <= b:
                k = (t - a) / max(1e-6, b - a)
                g.putpixel((0, y), tuple(int(p + (q - p) * k) for p, q in zip(ca, cb)))
                break
        else:
            g.putpixel((0, y), stops[0][1] if t <= stops[0][0] else stops[-1][1])
    return g.resize((W, H))


def _gilt(img, m, y0, y1):
    """Raised gold-leaf letters."""
    img.paste((0, 0, 0), (0, 0), ImageChops.offset(m, 2, 4).filter(ImageFilter.GaussianBlur(4)).point(lambda v: int(v * .85)))
    img.paste((70, 38, 10), (0, 0), ImageChops.offset(m, 1, 2))
    img.paste(_gradient(y0, y1, [(0, (255, 244, 206)), (.45, (244, 198, 104)), (.55, (206, 146, 58)), (1, (255, 222, 146))]), (0, 0), m)


def _engrave(img, m):
    """Letters cut into the brass plate."""
    img.paste((255, 240, 200), (0, 0), ImageChops.offset(m, 1, 2).point(lambda v: int(v * .75)))
    img.paste((44, 26, 10), (0, 0), m)


def _photo(raw):
    s = R * 2
    im = None
    if raw:
        try:
            im = ImageOps.fit(Image.open(io.BytesIO(raw)).convert("RGBA"), (s, s), Image.LANCZOS)
        except Exception:
            im = None
    base = Image.new("RGBA", (s, s), (20, 58, 42, 255))
    if im is None:
        d = ImageDraw.Draw(base)
        d.ellipse((s * .33, s * .20, s * .67, s * .54), fill=(188, 148, 78, 255))
        d.ellipse((s * .14, s * .62, s * .86, s * 1.35), fill=(188, 148, 78, 255))
    else:
        base.alpha_composite(im)
    return base.convert("RGB")


def _plain(name):
    return "".join(c for c in (name or "") if 32 <= ord(c) < 0x250).strip() or "Player"


def generate_hall(champ: dict, rows: list, running: dict | None = None) -> bytes:
    img = Image.open(_WALL).convert("RGB")
    # photo behind the frame, with a soft inner shadow
    big = Image.new("L", (R * 8, R * 8), 0)
    ImageDraw.Draw(big).ellipse((0, 0, R * 8 - 1, R * 8 - 1), fill=255)
    hole = big.resize((R * 2, R * 2), Image.LANCZOS)
    ph = _photo(champ.get("avatar"))
    edge = Image.new("L", (R * 2, R * 2), 255)
    ImageDraw.Draw(edge).ellipse((9, 14, R * 2 - 9, R * 2 - 4), fill=0)
    ph.paste((0, 0, 0), (0, 0), edge.filter(ImageFilter.GaussianBlur(9)).point(lambda v: int(v * .75)))
    img.paste(ph, (CX - R, CY - R), hole)

    _gilt(img, _mask("HALL OF FAME", (540, 117), _f(_CIN, 66, 900), space=9), 88, 146)

    name = _plain(champ["name"])
    _engrave(img, _mask(name.upper(), (540, 829), _fit(name.upper(), _CIN, 46, 500, 900)))
    _engrave(img, _mask(f"{champ['season'].upper()} CHAMPION", (540, 868), _f(_LAB, 21), space=4))

    # the two small plaques of the wall: record on the left, stars on the right of the frame
    d = ImageDraw.Draw(img)

    def fact(x, big_t, small):
        _gilt(img, _mask(big_t, (x, 455), _fit(big_t, _CIN, 50, 142, 900)), 432, 478)
        ImageDraw.Draw(img).text((x, 496), small, font=_f(_LAB, 20), fill=(226, 204, 164), anchor="mm")
    fact(190, str(champ["stars"]), "STARS")
    if champ.get("wins") is not None:
        fact(890, f"{champ['wins']}-{champ['losses']}", "WON-LOST")
    else:
        fact(890, champ["tier"], "TIER")

    # green board
    cols = (126, 372, 740, 954)
    d = ImageDraw.Draw(img)
    for x, t, a in ((cols[0], "SEASON", "lm"), (cols[1], "CHAMPION", "lm"), (cols[2], "TIER", "lm"), (cols[3], "STARS", "rm")):
        d.text((x, 996), t, font=_f(_LAB, 20), fill=SOFT, anchor=a)
    y, step = 1040, 48
    lines = [dict(r) for r in rows[:ROWS - 1 if running else ROWS]]
    if running:
        d.text((cols[0], y), running["season"], font=_f(_CIN, 27, 700), fill=SOFT, anchor="lm")
        d.text((cols[1], y), "To be decided", font=_f(_CIN, 27, 600), fill=SOFT, anchor="lm")
        if running.get("ends"):
            d.text((cols[3], y), f"Ends {running['ends']}", font=_f(_LAB, 24), fill=SOFT, anchor="rm")
        y += step
    for r in lines:
        c, w = (PALE, 900) if r.get("on") else (GOLD, 700)
        nm = _plain(r["name"])
        d.text((cols[0], y), r["season"], font=_fit(r["season"], _CIN, 27, 230, w), fill=c, anchor="lm")
        d.text((cols[1], y), nm, font=_fit(nm, _CIN, 29, 350, w), fill=c, anchor="lm")
        d.text((cols[2], y), r["tier"], font=_f(_CIN, 25, w), fill=c, anchor="lm")
        d.text((cols[3], y), str(r["stars"]), font=_f(_CIN, 29, w), fill=c, anchor="rm")
        y += step
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=92, subsampling=0)
    return buf.getvalue()
