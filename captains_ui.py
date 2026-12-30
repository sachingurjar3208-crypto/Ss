"""Captains event look: sewn cloth patches, embroidered letters, teal paint, cream paper and the captain's armband.

Used by draft_image.py (themes with style="captains", same functions as draft_future.py) and by
starpass_captains.py. Pictures and fonts are in captains_art/. Font: Archivo (SIL Open Font License).
"""
from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont, ImageOps

ART = Path(__file__).parent / "captains_art"
BIG, SMALL = ART / "big.ttf", ART / "small.ttf"
SS = 2

CREAM, GOLD, TEAL, DEEP = (255, 240, 208), (246, 200, 108), (14, 92, 104), (6, 46, 56)
SOFT, RED = (190, 214, 206), (255, 150, 120)
CREAM_G = [(255, 250, 232), (250, 226, 176)]
GOLD_G = [(255, 232, 170), (240, 178, 74)]
DEEP_G = [(6, 54, 66), (2, 30, 40)]
FALLBACK = {"teal": (15, 98, 112), "gold": (214, 164, 84), "cream": (232, 210, 168)}

_cache: dict = {}


def _keep(key, make, size=160):
    hit = _cache.get(key)
    if hit is None:
        hit = make()
        while len(_cache) >= size:
            _cache.pop(next(iter(_cache)), None)
        _cache[key] = hit
    return hit


def picture(name: str, size: tuple[int, int]) -> Image.Image:
    def make():
        try:
            return ImageOps.fit(Image.open(ART / name).convert("RGB"), size, method=Image.LANCZOS)
        except Exception as e:
            print(f"[captains] picture {name} missing: {type(e).__name__}: {e}")
            return Image.new("RGB", size, (10, 66, 78))
    return _keep(("pic", name, size), make).copy()


def font(path: Path, size: int):
    def make():
        try:
            return ImageFont.truetype(str(path), size)
        except Exception:
            return ImageFont.load_default(size=size)
    return _keep(("font", path.name, size), make)


def _wide(path: Path, s: str) -> str:
    """The big font has a very narrow space: use two."""
    return s.replace(" ", "  ") if path == BIG else s


def fit(path: Path, s: str, max_w: float, size: int, low: int = 14) -> int:
    s = _wide(path, s)
    while size > low and font(path, size).getlength(s) > max_w:
        size -= 1
    return size


def _tint(mask, color, gain=1.0):
    im = Image.new("RGBA", mask.size, tuple(color) + (0,))
    im.putalpha(mask.point(lambda v: min(255, int(v * gain))))
    return im


def _grad(w, h, a, b):
    m = Image.linear_gradient("L").resize((w, h))
    return Image.composite(Image.new("RGB", (w, h), b), Image.new("RGB", (w, h), a), m)


def _threads(w, h, step):
    """Slanted embroidery threads as a grey picture."""
    def make():
        im = Image.new("L", (w, h), 128)
        d = ImageDraw.Draw(im)
        for x in range(-h, w + h, step):
            d.line((x, 0, x + h * .6, h), fill=168, width=max(1, step // 2))
            d.line((x + step // 2, 0, x + step // 2 + h * .6, h), fill=92, width=1)
        return im.filter(ImageFilter.GaussianBlur(.6))
    return _keep(("thr", w, h, step), make)


def text(base, xy, s: str, path: Path, size: int, stops=CREAM_G, anchor="lm", sewn=True, shadow=.7, angle=0):
    """Embroidered (sewn=True) or plain text, always centred on the capital letters. Returns its width."""
    s = _wide(path, s)
    f = font(path, size * SS)
    cap = f.getbbox("H", anchor="ls")
    x0, y0, x1, y1 = f.getbbox(s or " ", anchor="ls")
    pad = 12 * SS
    w, h = max(1, x1 - x0 + 2 * pad), max(1, y1 - y0 + 2 * pad)
    org = (pad - x0, pad - y0)

    def make():
        m = Image.new("L", (w, h), 0)
        ImageDraw.Draw(m).text(org, s, font=f, fill=255, anchor="ls")
        lay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        if shadow:
            lay.alpha_composite(_tint(m.filter(ImageFilter.GaussianBlur(3 * SS)), (2, 20, 26), shadow), (0, 2 * SS))
        fill = Image.new("RGB", (w, h), stops[-1])
        fill.paste(_grad(w, cap[3] - cap[1], *stops), (0, org[1] + cap[1]))
        if sewn:
            fill = ImageChops.overlay(fill, Image.merge("RGB", [_threads(w, h, max(4, size // 7))] * 3))
            soft = m.filter(ImageFilter.GaussianBlur(max(1, size / 16)))      # raised thread: light and dark edge
            k = max(1, size // 20)
            lo = ImageChops.subtract(ImageChops.offset(soft, -k, -k), ImageChops.offset(soft, k, k))
            hi = ImageChops.subtract(ImageChops.offset(soft, k, k), ImageChops.offset(soft, -k, -k))
            fill.paste((70, 40, 12), (0, 0), lo.point(lambda v: int(v * .5)))
            fill.paste((255, 255, 246), (0, 0), hi.point(lambda v: int(v * .6)))
        fill.putalpha(m)
        lay.alpha_composite(fill)
        return lay.rotate(angle, expand=True, resample=Image.BICUBIC) if angle else lay.resize((w // SS, h // SS), Image.LANCZOS)

    adv = f.getlength(s) / SS
    if angle:                                               # turned text is placed by its middle
        lay = _keep(("rt", s, path.name, size, tuple(stops), sewn, shadow, angle), make)
        lay = lay.resize((lay.width // SS, lay.height // SS), Image.LANCZOS)
        base.paste(lay, (round(xy[0] - lay.width / 2), round(xy[1] - lay.height / 2)), lay)
        return adv
    lay = make()
    px = xy[0] - {"l": 0, "m": .5, "r": 1}[anchor[0]] * adv - org[0] / SS
    py = xy[1] - (org[1] + (cap[1] + cap[3]) / 2) / SS
    base.paste(lay, (round(px), round(py)), lay)
    return adv


def _dashes(d, w, h, inset, r, color, k, on=9, off=6, width=2, dy=0):
    """Dashed rounded rectangle = the stitches of a patch (k = scale)."""
    import math
    i, r = inset, max(2, r - inset * .6)
    path = []
    for (cx, cy, a0) in ((w - i - r, i + r, -90), (w - i - r, h - i - r, 0), (i + r, h - i - r, 90), (i + r, i + r, 180)):
        for t in range(0, 91, 15):
            a = math.radians(a0 + t)
            path.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    path.append(path[0])
    total = sum(math.dist(a, b) for a, b in zip(path, path[1:]))
    n = max(4, round(total / (on + off)))
    step = total / n
    on = step * on / (on + off)
    seg, start = 0, 0.0

    def at(q):
        nonlocal seg, start
        while seg < len(path) - 2 and start + math.dist(path[seg], path[seg + 1]) < q:
            start += math.dist(path[seg], path[seg + 1])
            seg += 1
        a, b = path[seg], path[seg + 1]
        t = min(1.0, (q - start) / max(1e-6, math.dist(a, b)))
        return (a[0] + (b[0] - a[0]) * t) * k, (a[1] + (b[1] - a[1]) * t + dy) * k
    for j in range(n):
        d.line((at(j * step), at(j * step + on)), fill=color, width=int(width * k))


def _patch(w, h, cloth, r, stitch, light, band):
    def make():
        k = 2
        try:
            tex = _keep(("cloth", cloth), lambda: Image.open(ART / f"cloth_{cloth}.jpg").convert("RGB"))
        except Exception:
            tex = Image.new("RGB", (640, 420), FALLBACK[cloth])
        body = Image.new("RGB", (w, h))
        for x in range(0, w, tex.width):
            for y in range(0, h, tex.height):
                body.paste(tex, (x, y))
        shade = _grad(w, h, (255, 255, 255), (150, 150, 150) if cloth == "teal" else (214, 210, 202))
        body = ImageChops.multiply(body, shade)
        if light != 1:
            body = body.point(lambda v: min(255, int(v * light)))
        if band:                                            # calmer strip at the bottom for the text
            body.paste(DEEP if cloth == "teal" else (250, 234, 200), (0, h - band),
                       Image.new("L", (w, band), 150 if cloth == "teal" else 130))
        body = body.resize((w * k, h * k), Image.LANCZOS)
        m = Image.new("L", body.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w * k - 1, h * k - 1), r * k, fill=255)
        rim = ImageChops.subtract(m, ImageChops.offset(m, 0, 2 * k))      # folded edge: light top, dark bottom
        rim2 = ImageChops.subtract(m, ImageChops.offset(m, 0, -2 * k))
        body.paste((255, 255, 255), (0, 0), rim.point(lambda v: int(v * .28)))
        body.paste((0, 0, 0), (0, 0), rim2.point(lambda v: int(v * .38)))
        if stitch:
            d = ImageDraw.Draw(body)
            _dashes(d, w, h, 7, r, tuple(int(c * .25) for c in FALLBACK[cloth]), k, dy=1.4)
            _dashes(d, w, h, 7, r, stitch, k)
        body.putalpha(m)
        return body.resize((w, h), Image.LANCZOS)
    return _keep(("patch", w, h, cloth, r, stitch, light, band), make)


def patch(base, box, cloth="teal", r=12, stitch=GOLD, light=1.0, glow=None, band=0, lift=.6):
    """A sewn piece of cloth with a soft shadow. cloth: teal / gold / cream."""
    x0, y0, x1, y1 = (int(v) for v in box)
    w, h = x1 - x0, y1 - y0
    p = 34
    m = _keep(("sh", w, h, r), lambda: _soft(w, h, r, p))
    if glow:
        base.paste(glow, (x0 - p, y0 - p), m.point(lambda v: min(255, int(v * 1.3))))
    if lift:
        base.paste((0, 14, 20), (x0 - p, y0 - p + 7), m.point(lambda v: int(v * lift)))
    pic = _patch(w, h, cloth, r, stitch, light, band)
    base.paste(pic, (x0, y0), pic)


def _soft(w, h, r, p):
    m = Image.new("L", (w + 2 * p, h + 2 * p), 0)
    ImageDraw.Draw(m).rounded_rectangle((p, p, p + w, p + h), r, fill=235)
    return m.filter(ImageFilter.GaussianBlur(11))


def ticket(base, x, y, h, color):
    """Small voucher shape."""
    w = int(h * 1.55)

    def make():
        m = Image.new("L", (w * 4, h * 4), 0)
        d = ImageDraw.Draw(m)
        d.rounded_rectangle((0, 0, w * 4 - 1, h * 4 - 1), radius=h * .7, fill=255)
        q = h * .72
        for cx in (0, w * 4):
            d.ellipse((cx - q, h * 2 - q, cx + q, h * 2 + q), fill=0)
        for k in range(4):
            cy = h * (.75 + k * .84)
            d.rectangle((w * 2.75, cy, w * 2.75 + h * .22, cy + h * .4), fill=0)
        return m.resize((w, h), Image.LANCZOS)
    base.paste(tuple(color), (int(x), int(y)), _keep(("tick", h), make))
    return w


def bar(base, box, frac, back, fill):
    x0, y0, x1, y1 = box
    for w, col in ((x1 - x0, back), (int((x1 - x0) * frac), fill)):
        if w < 2:
            continue
        w = max(w, y1 - y0)
        m = Image.new("L", (w * 3, (y1 - y0) * 3), 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, m.width - 1, m.height - 1), m.height // 2, fill=255)
        base.paste(col, (x0, y0), m.resize((w, y1 - y0), Image.LANCZOS))


# ── Draft screen (1280 x 720): the same functions as draft_future.py ─────────

CLOTH = {"A": "gold", "B": "cream", "C": "teal"}


def header(base, title: str, pool: str, info: str):
    title = title.upper()
    text(base, (58, 62), title, BIG, fit(BIG, title, 540, 62, 26))
    patch(base, (58, 108, 194, 152), CLOTH[pool], r=8, stitch=GOLD if pool == "C" else TEAL)
    text(base, (126, 130), f"POOL {pool}", BIG, 25, stops=CREAM_G if pool == "C" else DEEP_G, anchor="mm", sewn=False, shadow=0)
    text(base, (212, 130), info, SMALL, fit(SMALL, info, 390, 25), stops=[SOFT, SOFT], sewn=False)
    text(base, (926, 256), pool, BIG, 176, stops=GOLD_G if pool == "A" else CREAM_G, shadow=.9, angle=21)   # on the armband


def ends_in(base, left: str):
    s = f"ENDS IN {left.upper()}"
    text(base, (690, 60), s, BIG, 29, stops=DEEP_G, sewn=False, shadow=0)


def dynamic(base, vouchers: int, left: int, pity_at: int, cost_one: int, cost_multi: int, multi: int):
    s = f"{vouchers:,}"
    tw = int(font(BIG, 34).getlength(s))
    patch(base, (1220 - tw - 100, 30, 1220, 88), "teal", r=12)
    ticket(base, 1220 - tw - 80, 46, 26, GOLD)
    text(base, (1198, 59), s, BIG, 34, anchor="rm", sewn=False)

    patch(base, (640, 466, 1220, 548), "teal", r=12)
    text(base, (664, 494), "POOL A GUARANTEED IN", SMALL, 25, sewn=False)
    text(base, (1196, 494), f"{left} DRAFT{'S' if left != 1 else ''}", BIG, 28, stops=GOLD_G, anchor="rm", sewn=False)
    bar(base, (664, 519, 1196, 529), min(1.0, max(0.0, 1 - left / max(1, pity_at))), (4, 44, 54), GOLD)

    for bx, label, cost, cloth, glow in ((640, "1 DRAFT", cost_one, "cream", None),
                                         (940, f"{multi} DRAFTS", cost_multi, "gold", (255, 214, 130))):
        ok = vouchers >= cost
        patch(base, (bx, 576, bx + 280, 654), cloth, r=14, stitch=TEAL if ok else None, light=1.08 if ok else .5,
              glow=glow if ok else None)
        ink = DEEP_G if ok else [(226, 214, 190)] * 2
        price = [(170, 48, 14), (140, 34, 8)] if ok else [RED, RED]
        cw = text(base, (bx + 256, 615), str(cost), BIG, 32, stops=price, anchor="rm", sewn=False, shadow=0)
        tx = bx + 256 - cw - 44
        ticket(base, tx, 603, 23, price[0])
        text(base, (bx + 24, 615), label, BIG, fit(BIG, label, int(tx - bx - 36), 31, 18), stops=ink, sewn=False, shadow=0)


def card_back(base, box, color, big):
    """Mystery card of Pool C."""
    x0, y0, x1, y1 = box
    patch(base, box, "teal", r=16, light=1.12)
    text(base, ((x0 + x1) // 2, (y0 + y1) // 2), "?", BIG, big, stops=GOLD_G, anchor="mm")


def card_glow(base, box):
    x0, y0, x1, y1 = box
    p = 34
    m = _keep(("sh", x1 - x0, y1 - y0, 14), lambda: _soft(x1 - x0, y1 - y0, 14, p))
    base.paste((0, 14, 20), (x0 - p, y0 - p + 8), m.point(lambda v: int(v * .8)))


def card_frame(base, box):
    """Nothing: the cards lie on the paint without a line around them."""


def result_title(base, s: str):
    s = s.upper()
    text(base, (base.width // 2, 42), s, BIG, fit(BIG, s, 1000, 44), anchor="mm")
