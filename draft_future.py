"""Future Stars look of the draft screen (themes with style="future").

Glass panels with cut corners and a cyan -> pink -> gold edge, the pool letter inside the gold star of
draft_future_bg.jpg. Pure Pillow; pieces are drawn at 2x and scaled down so edges stay smooth.
Fonts: Exo 2 Black Italic (big) and Barlow Condensed ExtraBold Italic (small), both SIL Open Font License.
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

_HERE = Path(__file__).parent
BIG, SMALL = _HERE / "draft_future_big.ttf", _HERE / "draft_future_small.ttf"
SS = 2

WHITE = [(255, 255, 255), (255, 255, 255), (222, 200, 255)]
GOLD = [(255, 250, 214), (255, 214, 96), (255, 168, 36)]
PINK = [(255, 236, 250), (255, 130, 214), (232, 40, 160)]
CYAN = [(236, 254, 255), (128, 226, 255), (40, 150, 255)]
POOL = {"A": GOLD, "B": PINK, "C": CYAN}
EDGE = [(96, 214, 255), (190, 110, 255), (255, 84, 196), (255, 204, 96)]
INK = (30, 6, 66)                                        # dark violet for outlines and text on bright plates
STAR = (948, 258)                                        # middle of the star in the picture


def font(path: Path, size: int):
    return ImageFont.truetype(str(path), size)


def fit(path: Path, text: str, max_w: int, size: int, low: int = 26) -> int:
    while size > low and font(path, size).getlength(text) > max_w:
        size -= 2
    return size


def _grad(w: int, h: int, stops: list, across: bool = False) -> Image.Image:
    n = w if across else h
    strip = Image.new("RGB", (n, 1))
    for i in range(n):
        t = i / max(1, n - 1) * (len(stops) - 1)
        k = min(len(stops) - 2, int(t))
        a, b = stops[k], stops[k + 1]
        strip.putpixel((i, 0), tuple(int(a[c] + (b[c] - a[c]) * (t - k)) for c in range(3)))
    if across:
        return strip.resize((w, h))
    return strip.transpose(Image.Transpose.ROTATE_270).resize((w, h))


def _tint(mask: Image.Image, color, gain: float = 1.0) -> Image.Image:
    im = Image.new("RGBA", mask.size, tuple(color) + (0,))
    im.putalpha(mask.point(lambda v: min(255, int(v * gain))))
    return im


def _blur(mask: Image.Image, radius: float) -> Image.Image:
    """Wide blur at quarter size (fast)."""
    q = mask.resize((max(1, mask.width // 4), max(1, mask.height // 4)), Image.BILINEAR)
    return q.filter(ImageFilter.GaussianBlur(radius / 4)).resize(mask.size, Image.BILINEAR)


def text(base, xy, s: str, path: Path, size: int, stops=WHITE, anchor="lm", glow=None, outline=0, shadow=True):
    """Gradient text. anchor: l/m/r + m (always centred on the capital letters)."""
    f = font(path, size * SS)
    cap = f.getbbox("H", anchor="ls")
    x0, y0, x1, y1 = f.getbbox(s, anchor="ls", stroke_width=outline * SS)
    pad = (26 if glow else 10) * SS
    w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    org = (pad - x0, pad - y0)
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).text(org, s, font=f, fill=255, anchor="ls")
    st = m
    if outline:
        st = Image.new("L", (w, h), 0)
        ImageDraw.Draw(st).text(org, s, font=f, fill=255, anchor="ls", stroke_width=outline * SS)
    lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    if glow:
        lay.alpha_composite(_tint(_blur(st, 11 * SS), glow, 1.25))
    if shadow:
        lay.alpha_composite(_tint(_blur(st, 4 * SS), (10, 0, 30), .9), (0, 3 * SS))
    if outline:
        lay.alpha_composite(_tint(st, INK))
    fill = Image.new("RGB", (w, h), stops[-1])
    fill.paste(_grad(w, cap[3] - cap[1], stops), (0, org[1] + cap[1]))
    fill.putalpha(m)
    lay.alpha_composite(fill)
    lay = lay.resize((w // SS, h // SS), Image.LANCZOS)
    adv = f.getlength(s) / SS
    px = xy[0] - {"l": 0, "m": .5, "r": 1}[anchor[0]] * adv - org[0] / SS
    py = xy[1] - (org[1] + (cap[1] + cap[3]) / 2) / SS
    base.paste(lay, (round(px), round(py)), lay)
    return adv


def _cut(box, cut):
    """Rectangle with the top-left and bottom-right corners cut off."""
    x0, y0, x1, y1 = box
    return [(x0 + cut, y0), (x1, y0), (x1, y1 - cut), (x1 - cut, y1), (x0, y1), (x0, y0 + cut)]


def panel(base, box, cut=16, fill=None, edge=EDGE, width=2, glow=None, dark=.74):
    """fill=None: dark glass (the picture shines through). fill=stops: solid bright plate."""
    pad = 30
    x0, y0, x1, y1 = box
    w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    pts = [(px * SS, py * SS) for px, py in _cut((pad, pad, w - pad, h - pad), cut)]
    m = Image.new("L", (w * SS, h * SS), 0)
    ImageDraw.Draw(m).polygon(pts, fill=255)
    lay = Image.new("RGBA", m.size, (0, 0, 0, 0))
    if glow:
        lay.alpha_composite(_tint(_blur(m, 13 * SS), glow, .85))
    lay.alpha_composite(_tint(_blur(m, 6 * SS), (8, 0, 26), .7), (0, 4 * SS))
    if fill:
        body = Image.new("RGB", m.size, fill[-1])
        body.paste(_grad(m.width, (h - 2 * pad) * SS, fill), (0, pad * SS))
        body.putalpha(m)
    else:                                                # keep nothing of glow / shadow under the glass
        lay.paste((0, 0, 0, 0), (0, 0), m)
        body = _grad(m.width, m.height, [(46, 14, 104), (18, 4, 52)])
        body.putalpha(m.point(lambda v: int(v * dark)))
    lay.alpha_composite(body)
    # light on the upper half
    g = Image.new("L", m.size, 0)
    ImageDraw.Draw(g).rectangle((0, 0, m.width, (pad + (y1 - y0) * .46) * SS), fill=58 if fill else 26)
    lay.alpha_composite(_tint(ImageChops.multiply(g, m), (255, 255, 255)))
    ln = Image.new("L", m.size, 0)
    ImageDraw.Draw(ln).line(pts + pts[:2], fill=255, width=width * SS, joint="curve")
    e = _grad(m.width, m.height, edge, across=True)
    e.putalpha(ln)
    lay.alpha_composite(e)
    lay = lay.resize((w, h), Image.LANCZOS)
    base.paste(lay, (x0 - pad, y0 - pad), lay)


def ticket(base, x, y, h, stops, hole):
    w = int(h * 1.55)
    m = Image.new("L", (w * 4, h * 4), 0)
    d = ImageDraw.Draw(m)
    d.rounded_rectangle((0, 0, w * 4 - 1, h * 4 - 1), radius=h * .7, fill=255)
    r = h * .72
    for cx in (0, w * 4):
        d.ellipse((cx - r, h * 2 - r, cx + r, h * 2 + r), fill=0)
    for k in range(4):                                   # dotted tear line
        cy = h * (.75 + k * .84)
        d.rectangle((w * 2.75, cy, w * 2.75 + h * .22, cy + h * .4), fill=0)
    im = _grad(w, h, stops)
    base.paste(im, (int(x), int(y)), m.resize((w, h), Image.LANCZOS))
    return w


def card_back(base, box, color, big):
    """Mystery card of Pool C."""
    x0, y0, x1, y1 = box
    panel(base, box, cut=20, dark=.86, glow=color)
    text(base, ((x0 + x1) // 2, (y0 + y1) // 2), "?", BIG, big, stops=CYAN, anchor="mm", glow=color)


def card_glow(base, box):
    x0, y0, x1, y1 = box
    pad = 26
    m = Image.new("L", (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), 0)
    ImageDraw.Draw(m).rounded_rectangle((pad, pad, m.width - pad, m.height - pad), radius=16, fill=190)
    base.paste(Image.new("RGB", m.size, (196, 70, 255)), (x0 - pad, y0 - pad), _blur(m, 12))


def card_frame(base, box):
    x0, y0, x1, y1 = box
    w, h = x1 - x0 + 8, y1 - y0 + 8
    m = Image.new("L", (w * 3, h * 3), 0)
    ImageDraw.Draw(m).rounded_rectangle((3, 3, w * 3 - 4, h * 3 - 4), radius=45, outline=255, width=8)
    base.paste(_grad(w, h, [(255, 224, 140), (255, 110, 206), (150, 110, 255), (96, 214, 255)]), (x0 - 4, y0 - 4),
               m.resize((w, h), Image.LANCZOS))


def header(base, title: str, pool: str, info: str):
    """Everything that is the same for every user (cached with the cards)."""
    text(base, (58, 62), title, BIG, fit(BIG, title, 700, 64), glow=(196, 60, 255), outline=2)
    stops = POOL[pool]
    panel(base, (58, 110, 222, 150), cut=12, fill=stops, edge=[(255, 255, 255)] * 2)
    text(base, (140, 130), f"POOL {pool}", SMALL, 30, stops=[INK, INK], anchor="mm", shadow=False)
    glow = tuple(stops[-1])
    text(base, (STAR[0], STAR[1]), pool, BIG, 206, stops=stops, anchor="mm", glow=glow, outline=5)
    panel(base, (676, 392, 1220, 446), cut=16, glow=(150, 40, 230))
    info = f"POOL {pool}  |  {info}"
    text(base, (948, 419), info, SMALL, fit(SMALL, info, 500, 36), anchor="mm")


def ends_in(base, left: str):
    text(base, (242, 130), f"ENDS IN {left.upper()}", SMALL, 30, stops=GOLD)


def dynamic(base, vouchers: int, left: int, pity_at: int, cost_one: int, cost_multi: int, multi: int):
    """Vouchers, guarantee bar and the two buttons (per user)."""
    s = f"{vouchers:,}"
    tw = int(font(BIG, 38).getlength(s))
    panel(base, (1220 - tw - 104, 28, 1220, 88), cut=14, dark=.88)
    ticket(base, 1220 - tw - 86, 45, 27, GOLD, INK)
    text(base, (1200, 58), s, BIG, 38, anchor="rm")

    # guaranteed Pool A card + how far the counter is
    panel(base, (640, 466, 1220, 538), cut=16, dark=.88)
    text(base, (662, 492), "POOL A GUARANTEED IN", SMALL, 31)
    text(base, (1198, 492), f"{left} DRAFT{'S' if left != 1 else ''}", BIG, 29, stops=GOLD, anchor="rm")
    x0, x1, y = 662, 1198, 519
    done = min(1.0, max(0.0, 1 - left / max(1, pity_at)))
    bar = Image.new("L", ((x1 - x0) * 3, 24), 0)
    ImageDraw.Draw(bar).rounded_rectangle((0, 0, bar.width - 1, 23), radius=12, fill=255)
    small = bar.resize((x1 - x0, 8), Image.LANCZOS)
    base.paste(Image.new("RGB", small.size, (70, 36, 130)), (x0, y), small)
    fw = max(8, int((x1 - x0) * done))
    bar = Image.new("L", (fw * 3, 24), 0)
    ImageDraw.Draw(bar).rounded_rectangle((0, 0, bar.width - 1, 23), radius=12, fill=255)
    base.paste(_grad(x1 - x0, 8, EDGE, across=True).crop((0, 0, fw, 8)), (x0, y), bar.resize((fw, 8), Image.LANCZOS))

    for bx, label, cost, fill, glow in ((640, "1 DRAFT", cost_one, [(255, 255, 255), (232, 214, 255), (196, 160, 255)], None),
                                        (940, f"{multi} DRAFTS", cost_multi, GOLD, (255, 170, 60))):
        ok = vouchers >= cost
        if not ok:                                       # not enough vouchers: dark button, red price
            fill, glow = [(104, 84, 140), (76, 58, 112)], None
        panel(base, (bx, 574, bx + 280, 652), cut=18, fill=fill, edge=[(255, 255, 255)] * 2 if ok else [(150, 130, 190)] * 2, glow=glow)
        ink = [INK, INK] if ok else [(214, 200, 236)] * 2
        price = [(196, 16, 120), (150, 0, 96)] if ok else [(255, 120, 140)] * 2
        cw = text(base, (bx + 260, 613), str(cost), BIG, 32, stops=price, anchor="rm", shadow=False)
        tx = bx + 260 - cw - 44
        ticket(base, tx, 602, 23, price, fill[0])
        text(base, (bx + 22, 613), label, BIG, fit(BIG, label, int(tx - bx - 34), 31, 18), stops=ink, shadow=False)


def result_title(base, s: str):
    text(base, (base.width // 2, 42), s, BIG, fit(BIG, s, 1000, 46), anchor="mm", glow=(196, 60, 255), outline=2)
