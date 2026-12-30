"""Captains Star Pass screen (theme "captains"): the best reward card lies on the captain's armband on the
left, the levels run on the right as sewn patches: PREMIUM on teal cloth, FREE on canvas.

starpass_image.build_starpass_image() hands over to build() when the pass uses this theme.
Look: captains_ui.py + captains_art/. Pack pictures: starpass_icons/.
"""
from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFilter, ImageOps

import captains_ui as ui
import starpass
import starpass_image as si
import starpass_s3 as s3

W, H = 1600, 900
GRID_X, GRID_W, GAP = 448, 1116, 14
PY, FY, TH, FOOT = 128, 512, 304, 74              # premium row, free row, tile height, text strip of a tile
NODE_Y = (PY + TH + FY) // 2
PLAIN = dict(sewn=False, shadow=0)
SOFT_G, GREEN_G = [ui.SOFT] * 2, [(150, 240, 176)] * 2


def _background(season: dict) -> Image.Image:
    own = si._custom_background(season.get("pass_key", starpass.DEFAULT_PASS))
    if own is None:
        return ui.picture("pass_bg.jpg", (W, H))
    im = ImageOps.fit(own.convert("RGB"), (W, H), method=Image.LANCZOS)      # an admin picture wins, a bit darker
    return Image.blend(im, Image.new("RGB", (W, H), ui.DEEP), 0.45)


def _icon(kind: str, size: int, extra=None) -> Image.Image:
    if kind == "voucher":
        try:
            return ui._keep(("voucher", size), lambda: Image.open(ui.ART / "voucher.png").convert("RGBA").resize((size, size), Image.LANCZOS))
        except Exception:
            pass
    return s3._icon(kind, size, extra)


def _button(img, cx, cy, r, s, open_, now):
    """Round sewn level badge."""
    if now:
        m = Image.new("L", (r * 6, r * 6), 0)
        ImageDraw.Draw(m).ellipse((r * 1.7, r * 1.7, r * 4.3, r * 4.3), fill=255)
        img.paste((255, 226, 150), (cx - r * 3, cy - r * 3), m.filter(ImageFilter.GaussianBlur(9)))
    ui.patch(img, (cx - r, cy - r, cx + r, cy + r), "gold" if open_ else "teal", r=r,
             stitch=ui.TEAL if open_ else (120, 170, 170), light=1.1 if now else (1.0 if open_ else .62))
    ui.text(img, (cx, cy), s, ui.BIG, 25 if len(s) < 3 else 18, stops=ui.DEEP_G if open_ else SOFT_G, anchor="mm", **PLAIN)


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

    # ── left: title, the best card on the armband, my progress ───────────────
    main = season.get("pass_key", starpass.DEFAULT_PASS) == starpass.DEFAULT_PASS
    title, sub = ("STAR PASS", season["name"].upper()) if main else (season["name"].upper(), "STAR PASS EVENT")
    ui.text(img, (36, 56), title, ui.BIG, ui.fit(ui.BIG, title, 350, 56, 24), stops=ui.DEEP_G, shadow=0)
    ui.text(img, (37, 98), sub, ui.SMALL, ui.fit(ui.SMALL, sub, 345, 25), stops=[(150, 70, 20)] * 2, **PLAIN)

    fe, frow, frw, fcard = s3.featured(board, cards)
    ch, cx, cy0 = 480, 212, 122
    pic = s3._card_image(fcard, ch)
    if pic is None:
        pic = _icon(frw.kind if fcard is None else "legendary", 340, frw.player_key)
    x, y = cx - pic.width // 2, cy0 + (ch - pic.height) // 2
    s3._shadowed(img, pic, x, y, 20, 18, .8)
    tag = "COLLECTED" if fe[frow]["state"] == "claimed" else f"LEVEL {fe['level']} REWARD"
    ui.patch(img, (74, 614, 350, 660), "gold", r=9, stitch=ui.TEAL, light=1.08)
    ui.text(img, (212, 637), tag, ui.BIG, 24, stops=ui.DEEP_G, anchor="mm", **PLAIN)

    ui.patch(img, (32, 680, 392, 868), "teal", r=16)
    _button(img, 86, 736, 34, str(unlocked), True, False)
    ui.text(img, (136, 720), "MAX LEVEL" if prog["maxed"] else "NEXT LEVEL", ui.SMALL, 21, stops=SOFT_G, **PLAIN)
    if not prog["maxed"]:
        ui.text(img, (370, 720), f"{prog['into']} / {prog['need']}", ui.BIG, 23, anchor="rm", **PLAIN)
    frac = 1.0 if prog["maxed"] else (prog["into"] / prog["need"] if prog["need"] else 1.0)
    ui.bar(img, (136, 742, 370, 756), frac, (4, 44, 54), ui.GOLD)
    num, unit = si._time_left(season)
    ui.text(img, (56, 802), "CREDITS", ui.SMALL, 19, stops=SOFT_G, **PLAIN)
    ui.text(img, (56, 835), f"{board['credits']:,}", ui.BIG, 31, **PLAIN)
    ui.text(img, (368, 802), "ENDS IN", ui.SMALL, 19, stops=SOFT_G, anchor="rm", **PLAIN)
    ui.text(img, (368, 835), f"{num} {unit}", ui.BIG, 31, stops=ui.GOLD_G, anchor="rm", **PLAIN)

    # ── right: header line ───────────────────────────────────────────────────
    ui.text(img, (GRID_X + 4, 78), "PREMIUM", ui.BIG, 42, stops=ui.GOLD_G)
    note, col = ("ACTIVE", GREEN_G) if premium else ("LOCKED  |  rcstore", SOFT_G)
    ui.text(img, (GRID_X + 222, 79), note, ui.SMALL, 25, stops=col, **PLAIN)
    ui.text(img, (GRID_X + GRID_W, 79), f"LEVEL {first} - {last}  OF {season['levels']}", ui.BIG, 27, anchor="rm", **PLAIN)

    # ── right: the track (dashed like a captain's field plan, the finished part is ribbon) ──
    n = len(shown)
    cw = (GRID_W - 5 * GAP) // 6
    xs = [GRID_X + i * (cw + GAP) for i in range(n)]
    mids = [v + cw // 2 for v in xs]
    x_end = GRID_X + GRID_W if last < season["levels"] else mids[-1]
    x_beg = GRID_X if first > 1 else mids[0]
    d = ImageDraw.Draw(img)
    for q in range(x_beg, x_end - 8, 24):
        d.line((q, NODE_Y, q + 13, NODE_Y), fill=(214, 226, 214), width=4)
    done = x_beg
    if unlocked >= last:
        done = x_end if unlocked > last else mids[-1] + int((x_end - mids[-1]) * min(1.0, frac * 2))
    elif unlocked >= first:
        done = mids[unlocked - first] + int((cw + GAP) * frac)
    if done > x_beg:
        ui.bar(img, (x_beg, NODE_Y - 6, done, NODE_Y + 6), 1.0, ui.GOLD, ui.GOLD)

    def tile(x, y, entry, row):
        rw, st = entry[row]["reward"], entry[row]["state"]
        prem, ready, got = row == starpass.PREMIUM, st == "ready", st == "claimed"
        ui.patch(img, (x, y, x + cw, y + TH), "teal" if prem else "cream", r=14,
                 stitch=ui.GOLD if prem else ui.TEAL, band=FOOT, glow=(255, 214, 120) if ready else None,
                 light=(1.18 if ready else 1.06) if prem else 1.0)
        card = cards.get((rw.player_key or "").lower()) if rw.kind == "player" else None
        area = TH - FOOT
        pic = s3._card_image(card, area - 28) if rw.kind == "player" else None
        if pic is None:
            pic = (si._make_icon("player", 150, card) if rw.kind == "player"
                   else _icon(rw.kind, 150 if rw.kind != "coins" else 156, rw.player_key if rw.kind == "theme" else None))
        s3._shadowed(img, pic, x + (cw - pic.width) // 2, y + (area - pic.height) // 2 + 4, 8, 7, 0.6)
        if got:                                             # collected: the whole tile steps back
            m = ui._patch(cw, TH, "teal" if prem else "cream", 14, ui.GOLD if prem else ui.TEAL, 1.06 if prem else 1.0, FOOT)
            img.paste(ui.DEEP, (x, y), m.getchannel("A").point(lambda v: v * 135 // 255))
        big, small = s3._reward_text(rw, card)
        if ready and rw.kind not in ("player", "theme"):    # "COLLECT" takes the small line, so name it here
            big = rw.label().upper()
        ink = ui.CREAM_G if prem or got else ui.DEEP_G
        ui.text(img, (x + cw / 2, y + TH - 51), big, ui.BIG, ui.fit(ui.BIG, big, cw - 26, 27, 13), stops=ink, anchor="mm", **PLAIN)
        if ready:
            ui.text(img, (x + cw / 2, y + TH - 24), "COLLECT", ui.BIG, 20,
                    stops=ui.GOLD_G if prem else [(160, 44, 8)] * 2, anchor="mm", **PLAIN)
        else:
            low = GREEN_G if got else SOFT_G if prem else [(84, 56, 20)] * 2
            ui.text(img, (x + cw / 2, y + TH - 24), small, ui.SMALL, ui.fit(ui.SMALL, small, cw - 26, 17, 11), stops=low, anchor="mm", **PLAIN)
        if got:
            s3._badge(img, x + cw // 2, y + area // 2 + 2, 32, st)
        elif not ready:
            _lock(img, x + cw - 24, y + 24)

    for e, x, mx in zip(shown, xs, mids):
        tile(x, PY, e, starpass.PREMIUM)
        tile(x, FY, e, starpass.FREE)
        _button(img, mx, NODE_Y, 29, str(e["level"]), e["level"] <= unlocked, e["level"] == unlocked)

    ui.text(img, (GRID_X + 4, 851), "FREE", ui.BIG, 34)
    ui.text(img, (GRID_X + GRID_W, 851), f"Every daily quest gives {starpass.STARPASS_QUEST_CREDITS} credits",
            ui.SMALL, 22, stops=SOFT_G, anchor="rm", **PLAIN)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92, subsampling=0)
    buf.seek(0)
    return buf


def _lock(img, cx, cy):
    def make():
        s, r = 4, 16
        b = Image.new("RGBA", (r * 2 * s, r * 2 * s), (0, 0, 0, 0))
        d = ImageDraw.Draw(b)
        d.ellipse((0, 0, b.width - 1, b.height - 1), fill=ui.DEEP)
        si._lock(d, r * s, r * s + s, r * s * .42, ui.CREAM, ui.DEEP)
        return b.resize((r * 2, r * 2), Image.LANCZOS)
    b = ui._keep(("lock",), make)
    img.paste(b, (cx - 16, cy - 16), b)
