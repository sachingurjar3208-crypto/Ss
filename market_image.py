"""Market pictures (JPEG bytes), pure Pillow.

    home(risers, fallers, coins)   rcmarket: top 5 up / top 5 down
    card_page(...)                            rcmarket <player>: price, best orders, 7 day graph

risers / fallers: [{"name", "ovr", "price", "pct", "history": [..], "art": PIL image or None}, ...]
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

from coinfmt import short_coins

_HERE = Path(__file__).parent
BIG, MID, NAME = _HERE / "draft_future_big.ttf", _HERE / "label.ttf", _HERE / "name_font.ttf"
W, S = 1080, 2
BASE = (5, 11, 24)
WHITE, DIM = (244, 248, 255), (150, 170, 198)
UP, DOWN, GOLD = (52, 226, 132), (255, 86, 92), (255, 200, 84)
_bg: Image.Image | None = None


def _f(path, size):
    return ImageFont.truetype(str(path), int(size * S))


def _fit(path, text, size, max_w, low=18):
    while size > low and _f(path, size).getlength(text) > max_w * S:
        size -= 1
    return _f(path, size)


def _box(*v):
    return tuple(int(round(x * S)) for x in v)


def _text(d, x, y, s, font, fill=WHITE, anchor="ls"):
    d.text((x * S, y * S), s, font=font, fill=fill, anchor=anchor)


def _glow(im, mask, color, radius, gain=1.0):
    q = mask.resize((max(1, mask.width // 8), max(1, mask.height // 8)), Image.BILINEAR)
    q = q.filter(ImageFilter.GaussianBlur(radius * S / 8)).resize(mask.size, Image.BILINEAR)
    im.paste(Image.new("RGB", im.size, color), (0, 0), q.point(lambda v: min(255, int(v * gain))))


def _scene(h: int, height: int, blur: int = 0, shade: float = 1.0) -> Image.Image:
    """Dark page with the 3D market scene across the top `h` px, fading into the page colour."""
    global _bg
    if _bg is None:
        _bg = Image.open(_HERE / "market_bg.jpg").convert("RGB")
    im = Image.new("RGB", (W * S, height * S), BASE)
    k = max(W / _bg.width, h / _bg.height)
    pic = _bg.resize((round(_bg.width * k * S), round(_bg.height * k * S)), Image.LANCZOS)
    pic = pic.crop((pic.width - W * S, 0, pic.width, h * S))
    if blur:
        s = pic.resize((pic.width // 8, pic.height // 8)).filter(ImageFilter.GaussianBlur(blur * S / 8))
        pic = s.resize(pic.size, Image.BICUBIC)
    m = Image.new("L", (1, h))
    for y in range(h):
        t = y / h
        m.putpixel((0, y), int(255 * shade * (1 if t < .55 else max(0.0, 1 - (t - .55) / .45) ** 1.5)))
    im.paste(pic, (0, 0), m.resize(pic.size))
    return im


def _glass(im, box, radius=18, edge=(120, 160, 210), tint=(10, 22, 44), alpha=205, accent=None):
    """Smoked glass: picture shines through softly, lit top edge, optional colour bar on the left."""
    x0, y0, x1, y1 = _box(*box)
    w, h = x1 - x0, y1 - y0
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w - 1, h - 1), radius * S, fill=255)
    reg = im.crop((x0, y0, x1, y1))
    reg = reg.resize((max(1, w // 8), max(1, h // 8))).filter(ImageFilter.GaussianBlur(5)).resize((w, h), Image.BICUBIC)
    reg = Image.composite(Image.new("RGB", (w, h), tint), reg, Image.new("L", (w, h), alpha))
    lit = Image.linear_gradient("L").rotate(180).resize((w, h)).point(lambda v: v * 26 // 255)
    reg.paste(Image.new("RGB", (w, h), (150, 195, 255)), (0, 0), lit)
    if accent:
        side = Image.linear_gradient("L").rotate(90).resize((w, h)).point(lambda v: int(max(0, v - 120) * .42))
        reg.paste(Image.new("RGB", (w, h), accent), (0, 0), side)
        ImageDraw.Draw(reg).rectangle((0, 0, 5 * S, h), fill=accent)
    ln = Image.new("L", (w, h), 0)
    ImageDraw.Draw(ln).rounded_rectangle((0, 0, w - 1, h - 1), radius * S, outline=255, width=S)
    fade = Image.linear_gradient("L").rotate(180).resize((w, h)).point(lambda v: 40 + v * 110 // 255)
    reg.paste(Image.new("RGB", (w, h), edge), (0, 0), ImageChops.multiply(ln, fade))
    im.paste(reg, (x0, y0), m)


def _arrow(d, x, y, size, up, color):
    """Filled triangle, (x, y) = its middle."""
    a, b = size / 2, size * .42
    pts = [(x - a, y + b), (x + a, y + b), (x, y - b)] if up else [(x - a, y - b), (x + a, y - b), (x, y + b)]
    d.polygon([(px * S, py * S) for px, py in pts], fill=color)


def _pct(p):
    return f"{abs(p):.1f}%"


def _points(vals, box, lo=None, hi=None):
    x0, y0, x1, y1 = box
    lo = min(vals) if lo is None else lo
    hi = max(vals) if hi is None else hi
    span = (hi - lo) or 1
    n = max(1, len(vals) - 1)
    return [((x0 + (x1 - x0) * i / n) * S, (y1 - (y1 - y0) * (v - lo) / span) * S) for i, v in enumerate(vals)]


def _art(im, art, x, y, w, glow=None):
    h = round(w * 1517 / 1037)
    if glow:
        m = Image.new("L", im.size, 0)
        ImageDraw.Draw(m).rounded_rectangle(_box(x - 4, y - 4, x + w + 4, y + h + 4), 16 * S, fill=200)
        _glow(im, m, glow, 34, .62)
    if art is None:                                      # picture missing: an empty glass card
        _glass(im, (x, y, x + w, y + h), 8)
        return h
    a = art.convert("RGBA").resize((round(w * S), h * S), Image.LANCZOS)
    im.paste(a, (round(x * S), round(y * S)), a)
    return h


def _out(im) -> bytes:
    buf = io.BytesIO()
    im.resize((im.width // S, im.height // S), Image.LANCZOS).save(buf, "JPEG", quality=92, subsampling=0)
    return buf.getvalue()


def _row(im, x, y, w, h, c, up):
    sale = "no" in c
    color = (GOLD if c["player"] else (96, 150, 235)) if sale else UP if up else DOWN
    _glass(im, (x, y, x + w, y + h), 16, accent=color)
    tw = 72
    _art(im, c.get("art"), x + 20, y + (h - round(tw * 1517 / 1037)) / 2, tw)
    d = ImageDraw.Draw(im)
    tx, rx = x + 110, x + w - 20
    name = c["name"].upper()
    if sale:                                             # number of the menu, on the corner of the card
        d.ellipse(_box(x + 6, y + 6, x + 46, y + 46), fill=color)
        _text(d, x + 26, y + 36, str(c["no"]), _f(BIG, 26 if c["no"] < 10 else 23), BASE, "ms")
    _text(d, tx, y + 42, name, _fit(MID, name, 36, rx - tx - 100, 22))
    hist = [] if sale and abs(c["pct"]) < .05 else c.get("history") or []
    if len(hist) > 1:
        d.line(_points(hist, (rx - 82, y + 18, rx, y + 42)), fill=UP if c["pct"] >= 0 else DOWN, width=3 * S, joint="curve")
    _text(d, tx, y + 72, f"{c['ovr']} OVR", _f(MID, 25), DIM)
    f, sx = _f(MID, 25), rx
    if sale:
        _text(d, rx, y + 72, "PLAYER" if c["player"] else "SHOP", f, color, "rs")
    for s, col in () if sale else ((f"{c.get('sellers', 0)} SELL", DOWN), ("  |  ", DIM), (f"{c.get('buyers', 0)} BUY", UP)):
        _text(d, sx, y + 72, s, f, col, "rs")
        sx -= f.getlength(s) / S
    _text(d, tx, y + 109, short_coins(c["price"]), _f(BIG, 34))
    up = c["pct"] >= 0                                   # the most bought card can still be falling
    color = UP if up else DOWN
    if sale and abs(c["pct"]) < .05:
        return
    p = _pct(c["pct"])
    f = _f(BIG, 30)
    _text(d, rx, y + 108, p, f, color, "rs")
    _arrow(d, rx - f.getlength(p) / S - 20, y + 97, 20, up, color)


def shelf(rows, coins: int, page: int, pages: int, first: int = 1) -> bytes:
    """rcmarket: cards for sale, numbered like the menu under the picture. rows: as home(), plus "player"."""
    rows = [{**r, "no": first + i} for i, r in enumerate(rows)]
    return home(rows[::2], rows[1::2], coins, ("FOR SALE", ""), f"PAGE {page}/{pages}", "Pick a card from the menu below")


def home(risers, fallers, coins: int, titles=("RISING", "FALLING"), period="24 HOURS",
         tagline="Prices move with demand") -> bytes:
    n = max(3, len(risers), len(fallers))
    rh, gap, top = 124, 14, 506
    height = top + n * (rh + gap) + 104
    im = _scene(648, height)
    # calm area behind the title
    sh = Image.new("L", im.size, 0)
    ImageDraw.Draw(sh).ellipse(_box(-260, -190, 760, 330), fill=235)
    _glow(im, sh, BASE, 70, .55)
    # and behind the two headings
    sh = Image.new("L", im.size, 0)
    ImageDraw.Draw(sh).rectangle(_box(-40, 446, W + 40, 640), fill=255)
    _glow(im, sh, BASE, 26, .9)
    d = ImageDraw.Draw(im)
    _text(d, 46, 66, "RUSH CRICKET", _f(MID, 32), GOLD)
    _text(d, 42, 154, "TRANSFER", _f(BIG, 92))
    _text(d, 42, 240, "MARKET", _f(BIG, 92))
    s = tagline
    f = _f(MID, 32)
    _glass(im, (44, 268, 44 + f.getlength(s) / S + 44, 320), 26)
    d = ImageDraw.Draw(im)
    _text(d, 66, 305, s, f)
    cw = 484
    for x, title, rows, up in ((40, titles[0], risers, True), (W - 40 - cw, titles[1], fallers, False)):
        col = UP if up else DOWN
        if titles[1]:
            _arrow(d, x + 16, top - 33, 30, up, col)
            _text(d, x + 44, top - 18, title, _f(BIG, 42), col)
        elif title:
            _text(d, x, top - 18, title, _f(BIG, 42), GOLD)
        if titles[1] or not title:
            _text(d, x + cw, top - 20, period, _f(MID, 25), DIM, "rs")
        for i, c in enumerate(rows):
            _row(im, x, top + i * (rh + gap), cw, rh, c, up)
        if not rows and title:
            _glass(im, (x, top, x + cw, top + n * (rh + gap) - gap), 16, accent=col)
            _text(ImageDraw.Draw(im), x + cw / 2, top + (n * (rh + gap) - gap) / 2 + 10, "No cards yet", _f(MID, 34), DIM, "ms")
        d = ImageDraw.Draw(im)
    y = height - 38
    _text(d, 42, y, "YOUR COINS", _f(MID, 30), DIM)
    _text(d, 42 + _f(MID, 30).getlength("YOUR COINS ") / S + 8, y, short_coins(coins), _f(BIG, 38), GOLD)
    _text(d, W - 42, y, "rcmarket <player>", _f(MID, 32), WHITE, "rs")
    return _out(im)


def card_page(art, name, ovr, role, price, pct, low, high, best_sell, best_buy, sellers, buyers, history, sold) -> bytes:
    """history: prices of the last 7 days, oldest first. low / high: prices allowed for an order.
    sellers / buyers: how many people bought / sold or have an open order, last 24 hours."""
    up = pct >= 0
    flat = abs(pct) < .05
    color = UP if up else DOWN
    height = 1200
    im = _scene(720, height, blur=22, shade=.5)
    _art(im, art, 44, 48, 412, glow=color)
    d = ImageDraw.Draw(im)
    x, r = 500, W - 44
    _text(d, x, 78, "TRANSFER MARKET", _f(MID, 28), GOLD)
    _text(d, x, 140, name.upper(), _fit(NAME, name.upper(), 56, r - x, 28))
    _text(d, x, 182, f"{ovr} OVR  |  {role}", _f(MID, 32), DIM)
    _text(d, x, 232, "MARKET PRICE", _f(MID, 28), DIM)
    ps = short_coins(price)
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).text((x * S, 320 * S), ps, font=_f(BIG, 104), fill=255, anchor="ls")
    _glow(im, m, color, 20, .7)
    d = ImageDraw.Draw(im)
    _text(d, x - 3, 320, ps, _f(BIG, 104))
    if flat:
        _text(d, x, 368, "No change in 24 hours", _f(MID, 32), DIM)
    else:
        _arrow(d, x + 16, 355, 28, up, color)
        _text(d, x + 42, 370, _pct(pct), _f(BIG, 42), color)
        _text(d, x + 54 + _f(BIG, 42).getlength(_pct(pct)) / S, 368, "in 24 hours", _f(MID, 30), DIM)
    bw = (r - x - 16) / 2
    for k, (lab, n, word, v, col) in enumerate((("BUYERS", buyers, "Highest", best_buy, UP),
                                                ("SELLERS", sellers, "Lowest", best_sell, DOWN))):
        bx = x + k * (bw + 16)
        _glass(im, (bx, 396, bx + bw, 552), 16, accent=col)
        d = ImageDraw.Draw(im)
        _text(d, bx + 24, 434, lab, _f(MID, 28), DIM)
        f = _f(BIG, 58)
        _text(d, bx + 24, 494, f"{n:,}", f, col)
        _text(d, bx + 36 + f.getlength(f"{n:,}") / S, 492, "player" if n == 1 else "players", _f(MID, 28), WHITE)
        _text(d, bx + 24, 534, f"{word} {short_coins(v)}" if v else "No orders", _f(MID, 30), WHITE)
    # where the price stands between the lowest and the highest of the week
    wlo, whi = min(history), max(history)
    t = min(1.0, max(0.0, (price - wlo) / (whi - wlo))) if whi > wlo else .5
    by, bx0, bx1 = 592, x + 2, r - 2
    d.rounded_rectangle(_box(bx0, by, bx1, by + 12), 6 * S, fill=(34, 52, 84))
    d.rounded_rectangle(_box(bx0, by, bx0 + max(12, (bx1 - bx0) * t), by + 12), 6 * S, fill=color)
    kx = bx0 + (bx1 - bx0) * t
    d.ellipse(_box(kx - 14, by - 8, kx + 14, by + 20), fill=WHITE)
    d.ellipse(_box(kx - 7, by - 1, kx + 7, by + 13), fill=color)
    _text(d, bx0, 644, f"Week low {short_coins(wlo)}", _f(MID, 28), DIM)
    _text(d, bx1, 644, f"Week high {short_coins(whi)}", _f(MID, 28), DIM, "rs")

    # 7 day graph
    gx0, gy0, gx1, gy1 = 40, 688, W - 40, height - 82
    _glass(im, (gx0, gy0, gx1, gy1), 22, alpha=225)
    d = ImageDraw.Draw(im)
    _text(d, gx0 + 28, gy0 + 50, "LAST 7 DAYS", _f(BIG, 34))
    _text(d, gx1 - 28, gy0 + 48, f"{sold} sold this week", _f(MID, 30), DIM, "rs")
    hi, lo = max(history), min(history)
    pad = (hi - lo) * .12 or hi * .02
    px = (gx0 + 34, gy0 + 88, gx1 - 142, gy1 - 58)
    for v in (hi, (hi + lo) / 2, lo):
        yy = px[3] - (px[3] - px[1]) * (v - lo + pad) / (hi - lo + 2 * pad)
        d.line(_box(px[0], yy, px[2], yy), fill=(36, 56, 90), width=S)
        _text(d, gx1 - 28, yy + 9, short_coins(int(v)), _f(MID, 28), DIM, "rs")
    pts = _points(history, px, lo - pad, hi + pad)
    area = Image.new("L", im.size, 0)
    ImageDraw.Draw(area).polygon(pts + [(pts[-1][0], px[3] * S), (pts[0][0], px[3] * S)], fill=255)
    fall = Image.new("L", (1, im.height), 0)
    for yy in range(int(px[1] * S), int(px[3] * S)):
        fall.putpixel((0, yy), int(120 * (1 - (yy / S - px[1]) / (px[3] - px[1]))))
    im.paste(Image.new("RGB", im.size, color), (0, 0), ImageChops.multiply(area, fall.resize(im.size)))
    ln = Image.new("L", im.size, 0)
    ImageDraw.Draw(ln).line(pts, fill=255, width=6 * S, joint="curve")
    _glow(im, ln, color, 10, 1.3)
    im.paste(Image.new("RGB", im.size, color), (0, 0), ln)
    d = ImageDraw.Draw(im)
    ex, ey = pts[-1][0] / S, pts[-1][1] / S
    d.ellipse(_box(ex - 12, ey - 12, ex + 12, ey + 12), fill=WHITE)
    d.ellipse(_box(ex - 6, ey - 6, ex + 6, ey + 6), fill=color)
    for k, lab in enumerate(("7 days ago", "3 days ago", "Now")):
        fx = px[0] + (px[2] - px[0]) * (0, 4 / 7, 1)[k]
        _text(d, fx, gy1 - 20, lab, _f(MID, 27), DIM, ("ls", "ms", "rs")[k])
    _text(d, 42, height - 32, f"Orders from {short_coins(low)} to {short_coins(high)}", _f(MID, 30), WHITE)
    _text(d, W - 42, height - 32, "10% tax on player sales", _f(MID, 30), DIM, "rs")
    return _out(im)
