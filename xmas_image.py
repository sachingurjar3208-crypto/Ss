"""rcxmas as one picture: token balance, progress to a Christmas card, today's earning
checklist, the store (what you can afford) and the Christmas cards on offer.

Fonts and helpers come from tournament_image (same look as the tournament posters).
"""
from __future__ import annotations

import io
import math
import random

from PIL import Image, ImageDraw, ImageFilter

from tournament_image import _f, _p, _fit, _center, clean_name, _NAME, _NUM, _LAB, _HERE, S

W = 1100
CINZEL = _HERE / "cinzel.ttf"
GREEN_TOP, GREEN_BOT = (14, 46, 32), (5, 18, 13)
PANEL, PANEL_EDGE = (8, 18, 52, 205), (110, 140, 215)
TILE_ON, TILE_OFF, ROW = (24, 44, 112, 225), (6, 14, 42, 215), (4, 10, 32, 225)
BG_FILE = _HERE / "xmas_store_bg.jpg"
GOLD, GOLD_DIM = (246, 200, 92), (170, 135, 60)
WHITE, DIM = (245, 245, 240), (178, 192, 228)
RED, RED_DARK = (214, 44, 56), (140, 20, 32)
OK = (96, 214, 128)


def _bg(height: int) -> Image.Image:
    size = (_p(W), _p(height))
    try:
        pic = Image.open(BG_FILE).convert("RGB")
        sc = max(size[0] / pic.width, size[1] / pic.height)
        pic = pic.resize((int(pic.width * sc + 1), int(pic.height * sc + 1)), Image.LANCZOS)
        x, y = (pic.width - size[0]) // 2, (pic.height - size[1]) // 2
        return pic.crop((x, y, x + size[0], y + size[1])).convert("RGBA")
    except Exception:
        img = Image.new("RGBA", size, (10, 22, 70, 255))
        d = ImageDraw.Draw(img)
        for yy in range(size[1]):
            t = yy / max(1, size[1] - 1)
            d.line([(0, yy), (size[0], yy)], fill=(int(14 - 8 * t), int(30 - 20 * t), int(95 - 60 * t), 255))
        return img


def _panel(d, x0, y0, x1, y1, title=None):
    d.rounded_rectangle([_p(x0), _p(y0), _p(x1), _p(y1)], radius=_p(20), fill=PANEL, outline=PANEL_EDGE, width=_p(2))
    if title:
        d.text((_p(x0 + 26), _p(y0 + 18)), title, font=_f(_LAB, 20), fill=GOLD)


# ── little drawn icons (no emoji fonts needed) ───────────────────────────────
def _tree(d, cx, cy, s):
    for i, (w, h, oy) in enumerate([(0.62, 0.42, -0.30), (0.80, 0.46, -0.08), (1.0, 0.50, 0.16)]):
        top, base = cy + oy * s - h * s * 0.5, cy + oy * s + h * s * 0.5
        d.polygon([(_p(cx), _p(top)), (_p(cx - w * s / 2), _p(base)), (_p(cx + w * s / 2), _p(base))], fill=(40, 160, 80))
    d.rectangle([_p(cx - s * 0.08), _p(cy + s * 0.41), _p(cx + s * 0.08), _p(cy + s * 0.55)], fill=(120, 75, 40))
    _star(d, cx, cy - s * 0.55, s * 0.16, GOLD)
    for bx, by, col in [(-0.16, -0.12, RED), (0.18, 0.08, GOLD), (-0.22, 0.30, (90, 170, 255)), (0.12, 0.33, RED)]:
        r = s * 0.05
        d.ellipse([_p(cx + bx * s - r), _p(cy + by * s - r), _p(cx + bx * s + r), _p(cy + by * s + r)], fill=col)


def _star(d, cx, cy, r, col):
    pts = []
    for i in range(10):
        ang = -math.pi / 2 + i * math.pi / 5
        rr = r if i % 2 == 0 else r * 0.45
        pts.append((_p(cx + rr * math.cos(ang)), _p(cy + rr * math.sin(ang))))
    d.polygon(pts, fill=col)


def _ticket(d, cx, cy, s, n=1):
    for k in range(min(n, 3) - 1, -1, -1):
        ox, oy = -k * s * 0.09, -k * s * 0.11
        x0, y0, x1, y1 = cx - s * 0.5 + ox, cy - s * 0.3 + oy, cx + s * 0.5 + ox, cy + s * 0.3 + oy
        d.rounded_rectangle([_p(x0), _p(y0), _p(x1), _p(y1)], radius=_p(s * 0.08), fill=GOLD if k == 0 else GOLD_DIM)
        r = s * 0.09
        for ex in (x0, x1):
            d.ellipse([_p(ex - r), _p((y0 + y1) / 2 - r), _p(ex + r), _p((y0 + y1) / 2 + r)], fill=(0, 0, 0, 0))
        if k == 0:
            for yy in range(4):
                d.rectangle([_p(x0 + s * 0.30), _p(y0 + s * 0.08 + yy * s * 0.12), _p(x0 + s * 0.33),
                             _p(y0 + s * 0.13 + yy * s * 0.12)], fill=RED_DARK)


def _coins(d, cx, cy, s):
    for k, (ox, oy) in enumerate([(-0.18, 0.12), (0.16, 0.14), (0.0, -0.10)]):
        r = s * 0.30
        x, y = cx + ox * s, cy + oy * s
        d.ellipse([_p(x - r), _p(y - r), _p(x + r), _p(y + r)], fill=(205, 150, 40))
        d.ellipse([_p(x - r * 0.78), _p(y - r * 0.78), _p(x + r * 0.78), _p(y + r * 0.78)], fill=GOLD)
        if k == 2:
            _center(d, _p(x), _p(y - r * 0.62), "C", _f(_NUM, s * 0.32), (170, 115, 25))


def _check(d, x, y, done: bool, locked: bool = False):
    r = 17
    if done:
        d.ellipse([_p(x - r), _p(y - r), _p(x + r), _p(y + r)], fill=OK)
        d.line([(_p(x - 8), _p(y + 1)), (_p(x - 2), _p(y + 7)), (_p(x + 9), _p(y - 7))], fill=(10, 40, 20), width=_p(4))
    elif locked:
        d.ellipse([_p(x - r), _p(y - r), _p(x + r), _p(y + r)], outline=(110, 120, 115), width=_p(3))
        d.rectangle([_p(x - 7), _p(y - 2), _p(x + 7), _p(y + 8)], fill=(110, 120, 115))
        d.arc([_p(x - 5), _p(y - 10), _p(x + 5), _p(y + 2)], 180, 360, fill=(110, 120, 115), width=_p(3))
    else:
        d.ellipse([_p(x - r), _p(y - r), _p(x + r), _p(y + r)], outline=DIM, width=_p(3))


def _card_pic(path, w, h):
    """The card's picture (transparent corners kept), w x h in 1x pixels, or None."""
    if not path:
        return None
    try:
        import card_cache
        pic = card_cache.load_rgba(path)
        if pic is None:
            return None
        return pic.resize((_p(w), _p(h)), Image.LANCZOS)
    except Exception:
        return None


def store_image(name: str, balance: int, earn_rows: list[tuple[str, int, bool, bool]], earn_note: str,
                items: list[tuple[str, int, str]], cards: list[tuple], footer: str) -> bytes:
    """earn_rows = [(label, tokens, done, locked)]   items = [(label, price, kind)]
    cards = [(name, ovr, image_path or None)]"""
    cards = cards[:8]
    per_row = max(1, min(4, len(cards)))
    card_rows = -(-len(cards) // per_row) if cards else 0
    cw_ = 222
    ch_ = cw_ * 1517 / 1037
    h_head, h_bal, h_earn = 150, 190, 92 + len(earn_rows) * 58 + 46
    h_store = 70 + 2 * 150 + 20
    h_cards = int(70 + card_rows * (ch_ + 50) + 6) if cards else 120
    height = h_head + h_bal + 24 + h_earn + 24 + h_store + 24 + h_cards + 70
    bg = _bg(height)
    img = Image.new("RGBA", bg.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    # darker band behind the title so it reads on the lights
    shade = Image.new("RGBA", bg.size, (0, 0, 0, 0))
    ImageDraw.Draw(shade).rectangle([0, 0, _p(W), _p(h_head)], fill=(0, 0, 0, 90))
    bg = Image.alpha_composite(bg, shade.filter(ImageFilter.GaussianBlur(_p(18))))

    # header
    _center(d, _p(W / 2), _p(34), "CHRISTMAS STORE", _f(CINZEL, 58), GOLD)
    _center(d, _p(W / 2), _p(104), "RUSH CRICKET  |  CHRISTMAS TOKEN EVENT", _f(_LAB, 19), DIM)
    y = h_head

    # balance + progress to a card
    m = 40
    _panel(d, m, y, W - m, y + h_bal)
    nm = clean_name(name, 22)
    d.text((_p(m + 30), _p(y + 22)), nm.upper(), font=_fit(d, nm.upper(), _NAME, 30, 420), fill=WHITE)
    d.text((_p(m + 30), _p(y + 64)), str(balance), font=_f(_NUM, 72), fill=GOLD)
    tw = d.textlength(str(balance), font=_f(_NUM, 72)) / S
    d.text((_p(m + 44 + tw), _p(y + 98)), "TOKENS", font=_f(_LAB, 24), fill=GOLD_DIM)
    card_price = next((p for _, p, k in items if k == "card"), 100)
    bx0, bx1, by = m + 460, W - m - 34, y + 92
    d.text((_p(bx0), _p(y + 46)), "CHRISTMAS CARD", font=_f(_LAB, 18), fill=DIM)
    prog = min(1.0, balance / card_price) if card_price else 1.0
    d.rounded_rectangle([_p(bx0), _p(by), _p(bx1), _p(by + 28)], radius=_p(14), fill=ROW, outline=PANEL_EDGE, width=_p(2))
    if prog > 0:
        d.rounded_rectangle([_p(bx0 + 3), _p(by + 3), _p(bx0 + 3 + (bx1 - bx0 - 6) * prog), _p(by + 25)], radius=_p(12),
                            fill=OK if prog >= 1 else RED)
    pt = f"{min(balance, card_price)} / {card_price}"
    d.text((_p(bx1) - d.textlength(pt, font=_f(_LAB, 18)), _p(y + 46)), pt, font=_f(_LAB, 18), fill=WHITE)
    msg = "You can buy a Christmas card now!" if balance >= card_price else f"{card_price - balance} more tokens for a Christmas card"
    d.text((_p(bx0), _p(by + 42)), msg, font=_f(_LAB, 20), fill=OK if balance >= card_price else WHITE)
    y += h_bal + 24

    # earn today
    _panel(d, m, y, W - m, y + h_earn, "EARN TOKENS TODAY")
    ry = y + 74
    for label, n, done, locked in earn_rows:
        _check(d, m + 50, ry + 20, done, locked)
        d.text((_p(m + 84), _p(ry + 6)), label, font=_f(_LAB, 25), fill=DIM if locked else WHITE)
        val = f"+{n}"
        fv = _f(_LAB, 32)
        d.text((_p(W - m - 34) - d.textlength(val, font=fv), _p(ry + 2)), val, font=fv,
               fill=OK if done else (110, 120, 115) if locked else GOLD)
        ry += 58
    d.text((_p(m + 30), _p(ry + 6)), earn_note, font=_f(_LAB, 19), fill=DIM)
    y += h_earn + 24

    # store tiles (2 x 2)
    _panel(d, m, y, W - m, y + h_store, "STORE")
    gx, gy, tw_, th = m + 24, y + 66, (W - 2 * m - 48 - 20) / 2, 140
    for i, (label, price, kind) in enumerate(items[:4]):
        c, r = i % 2, i // 2
        x0, y0 = gx + c * (tw_ + 20), gy + r * (th + 10)
        can = balance >= price
        d.rounded_rectangle([_p(x0), _p(y0), _p(x0 + tw_), _p(y0 + th)], radius=_p(16),
                            fill=TILE_ON if can else TILE_OFF, outline=GOLD if can else PANEL_EDGE, width=_p(3 if can else 2))
        icx, icy = x0 + 70, y0 + th / 2
        if kind == "card":
            _tree(d, icx, icy, 86)
        elif kind == "vouchers":
            _ticket(d, icx, icy + 4, 84, 3 if "6" in label else 1)
        else:
            _coins(d, icx, icy, 84)
        lab = label.split(" (")[0].upper()
        d.text((_p(x0 + 130), _p(y0 + 26)), lab, font=_fit(d, lab, _LAB, 26, tw_ - 150), fill=WHITE)
        d.text((_p(x0 + 130), _p(y0 + 62)), f"{price}", font=_f(_NUM, 36), fill=GOLD)
        pw = d.textlength(f"{price}", font=_f(_NUM, 36)) / S
        d.text((_p(x0 + 138 + pw), _p(y0 + 76)), "TOKENS", font=_f(_LAB, 16), fill=GOLD_DIM)
        tag = "CAN BUY" if can else f"NEED {price - balance} MORE"
        d.text((_p(x0 + 130), _p(y0 + 108)), tag, font=_f(_LAB, 16), fill=OK if can else DIM)
    y += h_store + 24

    # christmas cards on offer (the real card pictures)
    _panel(d, m, y, W - m, y + h_cards, "CHRISTMAS CARDS YOU CAN PICK")
    if cards:
        gap = 24
        for i, cd in enumerate(cards):
            cname, ovr = cd[0], cd[1]
            path = cd[2] if len(cd) > 2 else None
            r, c = divmod(i, per_row)
            in_row = min(per_row, len(cards) - r * per_row)
            row_w = in_row * cw_ + (in_row - 1) * gap
            x0 = W / 2 - row_w / 2 + c * (cw_ + gap)
            y0 = y + 66 + r * (ch_ + 50)
            pic = _card_pic(path, cw_, ch_)
            if pic is not None:
                glow = Image.new("RGBA", img.size, (0, 0, 0, 0))
                ImageDraw.Draw(glow).rounded_rectangle([_p(x0 - 6), _p(y0 - 6), _p(x0 + cw_ + 6), _p(y0 + ch_ + 6)],
                                                      radius=_p(22), fill=GOLD + (150,))
                img.alpha_composite(glow.filter(ImageFilter.GaussianBlur(_p(9))))
                img.alpha_composite(pic, (_p(x0), _p(y0)))
            else:
                d.rounded_rectangle([_p(x0), _p(y0), _p(x0 + cw_), _p(y0 + ch_)], radius=_p(18), fill=ROW,
                                    outline=GOLD, width=_p(2))
                _tree(d, x0 + cw_ / 2, y0 + ch_ * 0.38, 110)
                _center(d, _p(x0 + cw_ / 2), _p(y0 + ch_ * 0.62), str(ovr), _f(_NUM, 46), GOLD)
            nm = clean_name(cname.split(" (")[0], 22).upper()
            _center(d, _p(x0 + cw_ / 2), _p(y0 + ch_ + 12), nm, _fit(d, nm, _LAB, 20, cw_ + 10), WHITE)
    else:
        d.text((_p(m + 30), _p(y + 70)), "Coming soon", font=_f(_LAB, 22), fill=DIM)
    y += h_cards

    _center(d, _p(W / 2), _p(height - 52), footer, _fit(d, footer, _LAB, 20, W - 80), DIM)
    out = Image.alpha_composite(bg, img).convert("RGB")
    if S != 1:
        out = out.resize((W, height), Image.LANCZOS)
    buf = io.BytesIO()
    out.save(buf, "PNG")
    return buf.getvalue()
