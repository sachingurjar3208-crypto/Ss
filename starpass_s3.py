"""Season 3 Star Pass screen (theme "season3"): the best reward card stands big on the left, the
levels run on the right with the PREMIUM row on top and the FREE row below.

starpass_image.build_starpass_image() hands over to build() when the pass uses this theme.
Pictures: starpass_season3_bg.jpg and starpass_icons/*.png (3D packs, coins, voucher). A missing
picture never breaks the pass: the old drawn icons / a plain gradient are used instead.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

import draft_gold as dg
import starpass
import starpass_image as si

_HERE = Path(__file__).parent
_NUM, _LAB = si._NUM, si._LAB
W, H = 1600, 900
BG_FILE = _HERE / "starpass_season3_bg.jpg"
ICON_DIR = _HERE / "starpass_icons"

GOLD, WHITE, SOFT = (255, 208, 104), (255, 248, 242), (236, 196, 186)
INK, GREEN = (40, 2, 6), (120, 226, 150)
GRID_X, GRID_W, GAP = 432, 1132, 14
PY, FY, TH = 136, 520, 300                       # premium row, free row, tile height
NODE_Y = (PY + TH + FY) // 2

_cache: dict = {}


def _keep(key, make):
    hit = _cache.get(key)
    if hit is None:
        hit = make()
        if len(_cache) >= 80:
            _cache.pop(next(iter(_cache)))
        _cache[key] = hit
    return hit


def _background(season: dict) -> Image.Image:
    own = si._custom_background(season.get("pass_key", starpass.DEFAULT_PASS))
    if own is not None:                                     # an admin picture wins, a bit darker
        im = ImageOps.fit(own.convert("RGB"), (W, H), method=Image.LANCZOS)
        return Image.blend(im, Image.new("RGB", (W, H), (24, 2, 5)), 0.45)

    def make():
        try:
            return ImageOps.fit(Image.open(BG_FILE).convert("RGB"), (W, H), method=Image.LANCZOS)
        except Exception as e:
            print(f"[starpass] season 3 picture missing: {type(e).__name__}: {e}")
            return si._grad((W, H), (110, 8, 12), (30, 2, 6))
    return _keep(("bg",), make).copy()


def _icon(kind: str, size: int, extra=None) -> Image.Image:
    def make():
        try:
            return Image.open(ICON_DIR / f"{kind}.png").convert("RGBA").resize((size, size), Image.LANCZOS)
        except Exception:
            return si._make_icon(kind, size, None, extra)
    return _keep(("icon", kind, size, extra), make)


def _card_image(card, h: int) -> Image.Image | None:
    path = card["image_path"] if card is not None and "image_path" in card.keys() else None
    if not path:
        return None
    try:
        import card_cache
        src = card_cache.load_rgba(path)
        return src.resize((max(1, round(src.width * h / src.height)), h), Image.LANCZOS) if src is not None else None
    except Exception:
        return None


def featured(board: dict, cards: dict):
    """(level entry, row, reward, card) of the reward to show off: the player card with the highest
    OVR (Premium row first on a tie), without any player card the Premium reward of the last level."""
    best = None
    for e in board["levels"]:
        for row in (starpass.PREMIUM, starpass.FREE):
            rw = e[row]["reward"]
            card = cards.get((rw.player_key or "").lower()) if rw.kind == "player" else None
            if card is None:
                continue
            rank = (int(card["ovr"] or 0), row == starpass.PREMIUM, e["level"])
            if best is None or rank > best[0]:
                best = (rank, e, row, rw, card)
    if best:
        return best[1:]
    e = board["levels"][-1]
    return e, starpass.PREMIUM, e[starpass.PREMIUM]["reward"], None


def _shadowed(img, pic, x, y, blur=14, dy=12, a=0.75):
    m = Image.new("L", (pic.width + 80, pic.height + 80), 0)
    m.paste(pic.getchannel("A").point(lambda v: int(v * a)), (40, 40))
    img.paste((0, 0, 0), (x - 40, y - 40 + dy), m.filter(ImageFilter.GaussianBlur(blur)))
    img.paste(pic, (x, y), pic)


def _glow(img, box, col, blur=16, a=170, r=18):
    x0, y0, x1, y1 = box
    p = blur * 3
    m = Image.new("L", (x1 - x0 + 2 * p, y1 - y0 + 2 * p), 0)
    ImageDraw.Draw(m).rounded_rectangle((p, p, p + x1 - x0, p + y1 - y0), r, fill=a)
    img.paste(col, (x0 - p, y0 - p), m.filter(ImageFilter.GaussianBlur(blur)))


def _tile(w: int, h: int, prem: bool, ready: bool) -> Image.Image:
    """Tile body: soft gradient, light top edge, thin border (drawn at 2x for clean corners)."""
    def make():
        s = 2
        a, b = ((150, 26, 26), (58, 6, 12)) if prem else ((70, 34, 44), (30, 10, 18))
        g = si._grad((w * s, h * s), a, b).convert("RGBA")
        m = Image.new("L", g.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, w * s - 1, h * s - 1), 16 * s, fill=255)
        sheen = Image.new("L", g.size, 0)
        ImageDraw.Draw(sheen).polygon([(w * s * .15, 0), (w * s * .75, 0), (w * s * .25, h * s), (-w * s * .35, h * s)], fill=16)
        g.paste((255, 255, 255, 255), (0, 0), sheen.filter(ImageFilter.GaussianBlur(3)))
        d = ImageDraw.Draw(g)
        d.rectangle((0, (h - 74) * s, w * s, h * s), fill=(24, 2, 7, 255) if prem else (16, 5, 11, 255))
        line = GOLD if ready or prem else (150, 104, 112)
        d.line((0, (h - 74) * s, w * s, (h - 74) * s), fill=line, width=s * (3 if ready else 1))
        d.rounded_rectangle((s, s, w * s - s - 1, h * s - s - 1), 15 * s, outline=line, width=s * (4 if ready else 2))
        g.putalpha(ImageChops.multiply(m, Image.new("L", m.size, 238)))
        return g.resize((w, h), Image.LANCZOS)
    return _keep(("tile", w, h, prem, ready), make)


def _badge(img, cx, cy, r, state):
    """Round state badge on a tile corner: green tick (collected) or lock."""
    s = 4
    b = Image.new("RGBA", (r * 2 * s + 8, r * 2 * s + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(b)
    c = r * s + 4
    if state == "claimed":
        d.ellipse((4, 4, 2 * c - 4, 2 * c - 4), fill=(22, 120, 66), outline=(170, 250, 200), width=2 * s)
        si._tick(d, c, c, r * s * 0.45, (255, 255, 255), w=4 * s)
    else:
        d.ellipse((4, 4, 2 * c - 4, 2 * c - 4), fill=(20, 4, 8), outline=(200, 150, 130), width=int(1.5 * s))
        si._lock(d, c, c + s, r * s * 0.42, (255, 226, 205), (20, 4, 8))
    b = b.resize((r * 2 + 2, r * 2 + 2), Image.LANCZOS)
    img.paste(b, (cx - r - 1, cy - r - 1), b)


def _diamond(img, cx, cy, r, text, open_, now):
    s = 4
    n = (r + 8) * 2
    b = Image.new("RGBA", (n * s, n * s), (0, 0, 0, 0))
    c = n * s // 2
    pts = lambda q: [(c, c - q * s), (c + q * s, c), (c, c + q * s), (c - q * s, c)]
    d = ImageDraw.Draw(b)
    if now:
        d.polygon(pts(r + 6), fill=(255, 255, 255, 255))
    d.polygon(pts(r), fill=GOLD if open_ else (112, 62, 66))
    d.polygon(pts(r - 4), fill=(150, 14, 18) if open_ else (34, 10, 16))
    b = b.resize((n, n), Image.LANCZOS)
    img.paste(b, (cx - n // 2, cy - n // 2), b)
    ImageDraw.Draw(img).text((cx, cy + 1), text, font=si._f(_NUM, 28 if len(text) < 3 else 20),
                             fill=WHITE if open_ else SOFT, anchor="mm")


def _reward_text(rw, card) -> tuple[str, str]:
    """(big line, small line) under a reward."""
    if rw.kind == "coins":
        return rw.label().rsplit(" ", 1)[0].upper(), "COINS"
    if rw.kind == "player":
        name = (card["playername"] if card is not None else rw.label()).upper()
        return name, f"{card['ovr']} OVR CARD" if card is not None else "PLAYER CARD"
    if rw.kind == "theme":
        return rw.label().rsplit(" ", 1)[0].upper(), "SUMMARY THEME"
    return f"x{rw.qty}", starpass.KIND_LABEL.get(rw.kind, rw.kind).upper()


def build(board: dict, page: int = 0) -> io.BytesIO:
    import card_db

    season, premium, unlocked, prog = board["season"], board["premium"], board["unlocked"], board["progress"]
    pages = starpass.page_ranges(season["levels"])
    page = max(0, min(int(page), len(pages) - 1))
    first, last = pages[page]
    shown = [e for e in board["levels"] if first <= e["level"] <= last]
    keys = {e[r]["reward"].player_key for e in board["levels"] for r in starpass.ROWS
            if e[r]["reward"].kind == "player" and e[r]["reward"].player_key}
    cards = card_db.get_cards(list(keys)) if keys else {}

    img = _background(season)
    d = ImageDraw.Draw(img)

    # ── left: title, the star reward, my progress ────────────────────────────
    main = season.get("pass_key", starpass.DEFAULT_PASS) == starpass.DEFAULT_PASS
    title, sub = ("STAR PASS", season["name"].upper()) if main else (season["name"].upper(), "STAR PASS EVENT")
    size = 66
    while size > 30 and d.textlength(title, font=si._f(_NUM, size)) > 330:
        size -= 2
    dg.fancy_text(img, (40, 58), title, _NUM, size, stops=dg.SILVER, anchor="lm", outline=INK, glow=(255, 70, 30))
    d = ImageDraw.Draw(img)
    d.text((42, 104), sub, font=si._fit_font(_LAB, sub, 340, 30, 18), fill=GOLD, anchor="lm")

    fe, frow, frw, fcard = featured(board, cards)
    ch, cx, cy0 = 462, 218, 134
    pic = _card_image(fcard, ch)
    if pic is None:
        pic = _icon(frw.kind if fcard is None else "legendary", 330, frw.player_key)
    x, y = cx - pic.width // 2, cy0 + (ch - pic.height) // 2
    _glow(img, (x + 6, y + 6, x + pic.width - 6, y + pic.height - 6), (255, 168, 70), 26, 210)
    _shadowed(img, pic, x, y, 18, 14)
    tag = "COLLECTED" if fe[frow]["state"] == "claimed" else f"LEVEL {fe['level']} REWARD"
    dg.plate(img, (54, 610, 382, 660), stops=dg.GOLD, border=(255, 240, 190), slant=16, glow=(255, 120, 40))
    dg.fancy_text(img, (218, 635), tag, _NUM, 31, stops=[(70, 8, 4)] * 2, outline_w=0, shadow=False, italic=0.12)

    def panel(box, r=18):
        nonlocal d
        m = Image.new("L", (W, H), 0)
        ImageDraw.Draw(m).rounded_rectangle(box, r, fill=205)
        img.paste((20, 3, 7), (0, 0), m)
        d = ImageDraw.Draw(img)
        d.rounded_rectangle(box, r, outline=(176, 96, 70), width=2)

    panel((36, 680, 400, 866))
    _diamond(img, 86, 734, 38, str(unlocked), True, False)
    d = ImageDraw.Draw(img)
    d.text((140, 716), "MAX LEVEL" if prog["maxed"] else "NEXT LEVEL", font=si._f(_LAB, 25), fill=SOFT, anchor="lm")
    if not prog["maxed"]:
        d.text((382, 716), f"{prog['into']} / {prog['need']}", font=si._f(_LAB, 28), fill=WHITE, anchor="rm")
    frac = 1.0 if prog["maxed"] else (prog["into"] / prog["need"] if prog["need"] else 1.0)
    d.rounded_rectangle((140, 738, 382, 756), 9, fill=(74, 28, 30))
    if frac > 0:
        d.rounded_rectangle((140, 738, 140 + max(18, int(242 * frac)), 756), 9, fill=GOLD)
    d.line((56, 786, 380, 786), fill=(110, 48, 44), width=2)
    num, unit = si._time_left(season)
    d.text((58, 807), "CREDITS", font=si._f(_LAB, 22), fill=SOFT, anchor="lm")
    d.text((58, 838), f"{board['credits']:,}", font=si._f(_LAB, 36), fill=WHITE, anchor="lm")
    d.text((378, 807), "ENDS IN", font=si._f(_LAB, 22), fill=SOFT, anchor="rm")
    d.text((378, 838), f"{num} {unit}", font=si._f(_LAB, 36), fill=WHITE, anchor="rm")

    # ── right: header line ───────────────────────────────────────────────────
    dg.plate(img, (GRID_X, 50, GRID_X + 226, 102), stops=dg.GOLD, border=(255, 240, 190), slant=16)
    dg.fancy_text(img, (GRID_X + 113, 76), "PREMIUM", _NUM, 34, stops=[(70, 8, 4)] * 2, outline_w=0, shadow=False, italic=0.12)
    d = ImageDraw.Draw(img)
    note, col = ("ACTIVE", GREEN) if premium else ("LOCKED  |  rcstore", SOFT)
    d.text((GRID_X + 250, 77), note, font=si._f(_LAB, 30), fill=col, anchor="lm")
    d.text((GRID_X + GRID_W, 77), f"LEVEL {first} - {last}  OF {season['levels']}", font=si._f(_LAB, 32), fill=WHITE, anchor="rm")

    # ── right: the track ─────────────────────────────────────────────────────
    n = len(shown)
    cw = (GRID_W - 5 * GAP) // 6
    xs = [GRID_X + i * (cw + GAP) for i in range(n)]
    mids = [x + cw // 2 for x in xs]
    x_end = GRID_X + GRID_W if last < season["levels"] else mids[-1]
    x_beg = GRID_X if first > 1 else mids[0]
    d.line((x_beg, NODE_Y, x_end, NODE_Y), fill=(92, 40, 42), width=8)
    done = x_beg
    if unlocked >= last:
        done = x_end if unlocked > last else mids[-1] + int((x_end - mids[-1]) * min(1.0, frac * 2))
    elif unlocked >= first:
        done = mids[unlocked - first] + int((cw + GAP) * frac)
    if done > x_beg:
        d.line((x_beg, NODE_Y, done, NODE_Y), fill=GOLD, width=8)

    def tile(x, y, entry, row):
        nonlocal d
        rw, st = entry[row]["reward"], entry[row]["state"]
        prem, ready = row == starpass.PREMIUM, st == "ready"
        if ready:
            _glow(img, (x, y, x + cw, y + TH), (255, 180, 70), 12, 200)
        t = _tile(cw, TH, prem, ready)
        img.paste(t, (x, y), t)
        card = cards.get((rw.player_key or "").lower()) if rw.kind == "player" else None
        area_h = TH - 74
        pic = _card_image(card, area_h - 22) if rw.kind == "player" else None
        if pic is None:
            pic = (si._make_icon("player", 150, card) if rw.kind == "player"
                   else _icon(rw.kind, 150 if rw.kind != "coins" else 158, rw.player_key if rw.kind == "theme" else None))
        _shadowed(img, pic, x + (cw - pic.width) // 2, y + (area_h - pic.height) // 2 + 2, 8, 7, 0.7)
        if st == "claimed":                                 # collected: the whole tile steps back
            m = t.getchannel("A").point(lambda v: 128 if v > 100 else v // 2)
            img.paste((14, 2, 5), (x, y), m)
        d = ImageDraw.Draw(img)
        big, small = _reward_text(rw, card)
        if ready and rw.kind not in ("player", "theme"):    # "COLLECT" takes the small line, so name it here
            big = rw.label().upper()
        c1 = WHITE if st != "claimed" else SOFT
        d.text((x + cw / 2, y + TH - 49), big, font=si._fit_font(_LAB, big, cw - 16, 34, 17), fill=c1, anchor="mm")
        if ready:
            d.text((x + cw / 2, y + TH - 19), "COLLECT", font=si._f(_LAB, 24), fill=GOLD, anchor="mm")
        else:
            d.text((x + cw / 2, y + TH - 19), small, font=si._fit_font(_LAB, small, cw - 16, 21, 14),
                   fill=GREEN if st == "claimed" else SOFT, anchor="mm")
        if st == "claimed":
            _badge(img, x + cw // 2, y + area_h // 2, 32, st)
        elif not ready:
            _badge(img, x + cw - 24, y + 24, 17, st)

    for e, x, mx in zip(shown, xs, mids):
        tile(x, PY, e, starpass.PREMIUM)
        tile(x, FY, e, starpass.FREE)
        _diamond(img, mx, NODE_Y, 32, str(e["level"]), e["level"] <= unlocked, e["level"] == unlocked)

    d = ImageDraw.Draw(img)
    d.text((GRID_X + 4, 848), "FREE", font=si._f(_LAB, 32), fill=WHITE, anchor="lm")
    d.text((GRID_X + GRID_W, 848), f"Every daily quest gives {starpass.STARPASS_QUEST_CREDITS} credits",
           font=si._f(_LAB, 27), fill=SOFT, anchor="rm")

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92, subsampling=0)
    buf.seek(0)
    return buf
