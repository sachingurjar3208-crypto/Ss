"""Tournament posters (PNG bytes). Same look as the other bot images: navy background, gold accents,
the bot's own fonts (name_font.ttf, display_bold.ttf, label.ttf).

    groups_poster(title, subtitle, {"Thor": ["Rahul", ...], ...})        -> PNG bytes
    matchday_poster(title, subtitle, [("Thor", "Rahul", "Aman"), ...])   -> PNG bytes
    podium_poster(title, [(1, "Rahul"), (2, "Aman"), (3, "Sam")])        -> PNG bytes
"""
from __future__ import annotations

import io
import unicodedata
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import draft_future as df

_HERE = Path(__file__).parent
_NAME, _NUM, _LAB = _HERE / "name_font.ttf", _HERE / "display_bold.ttf", _HERE / "label.ttf"

W, S = 1200, 2
GOLD, SILVER, BRONZE = (255, 200, 60), (206, 214, 228), (205, 127, 50)
WHITE, DIM = (240, 244, 255), (150, 163, 198)
BG_TOP, BG_BOT = (9, 13, 30), (22, 28, 60)
CARD, CARD_EDGE = (17, 23, 48), (46, 58, 104)
GROUP_COLORS = {
    "Thor": (90, 170, 255), "Loki": (120, 220, 150), "Odin": (255, 150, 90), "Freya": (230, 120, 220),
}


def _f(path: Path, size: float):
    try:
        return ImageFont.truetype(str(path), int(size * S))
    except Exception:
        try:
            return ImageFont.load_default(size=int(size * S))
        except TypeError:
            return ImageFont.load_default()


def _p(v):
    return int(round(v * S))


def clean_name(text: str, limit: int = 18) -> str:
    """Keep only characters the fonts can draw (no emoji / odd symbols)."""
    out = []
    for ch in unicodedata.normalize("NFKC", text or ""):
        cat = unicodedata.category(ch)
        if cat[0] in "LNM" or ch in " .'&-_":
            out.append(ch)
    s = " ".join("".join(out).split())
    return (s[:limit].rstrip() or "Player")


def _canvas(height: float) -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (_p(W), _p(height)), BG_TOP)
    d = ImageDraw.Draw(img)
    for y in range(_p(height)):
        t = y / max(1, _p(height) - 1)
        d.line([(0, y), (_p(W), y)], fill=tuple(int(BG_TOP[i] + (BG_BOT[i] - BG_TOP[i]) * t) for i in range(3)))
    return img, d


def _center(d, cx, y, text, font, fill):
    w = d.textlength(text, font=font)
    d.text((cx - w / 2, y), text, font=font, fill=fill)


def _fit(d, text, font_path, size, max_w):
    """Largest font (<= size) so the text fits max_w (in 1x pixels)."""
    s = size
    while s > 12:
        f = _f(font_path, s)
        if d.textlength(text, font=f) <= _p(max_w):
            return f
        s -= 1
    return _f(font_path, 12)


def _header(d, title: str, subtitle: str) -> float:
    d.rectangle([0, 0, _p(W), _p(10)], fill=GOLD)
    _center(d, _p(W / 2), _p(28), "RUSH CRICKET", _f(_LAB, 26), GOLD)
    f = _fit(d, title.upper(), _NUM, 64, W - 120)
    _center(d, _p(W / 2), _p(60), title.upper(), f, WHITE)
    _center(d, _p(W / 2), _p(138), subtitle, _fit(d, subtitle, _LAB, 28, W - 120), DIM)
    d.line([_p(80), _p(190), _p(W - 80), _p(190)], fill=CARD_EDGE, width=_p(2))
    return 215


def _png(img: Image.Image) -> bytes:
    img = img.resize((W, img.height // S), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()


def _footer(d, y, text="Matches 10:00 AM and 7:00 PM IST  |  Not here in 30 minutes = the bot plays for you"):
    _center(d, _p(W / 2), _p(y), text, _f(_LAB, 22), DIM)


# ── matchday / fixtures ──────────────────────────────────────────────────────

def matchday_poster(title: str, subtitle: str, matches: list[tuple[str, str, str]]) -> bytes:
    """matches = [(group tag or '', player 1, player 2), ...]"""
    cols = 1 if len(matches) <= 6 else 2
    rows = -(-len(matches) // cols)
    card_h, gap = 92, 16
    height = 215 + rows * (card_h + gap) + 90
    img, d = _canvas(height)
    y0 = _header(d, title, subtitle)
    margin = 60
    col_w = (W - 2 * margin - (cols - 1) * 24) / cols
    for i, (grp, a, b) in enumerate(matches):
        r, c = divmod(i, cols)
        x0 = margin + c * (col_w + 24)
        y = y0 + r * (card_h + gap)
        d.rounded_rectangle([_p(x0), _p(y), _p(x0 + col_w), _p(y + card_h)], radius=_p(16), fill=CARD, outline=CARD_EDGE, width=_p(2))
        tag = GROUP_COLORS.get(grp, GOLD)
        d.rounded_rectangle([_p(x0), _p(y), _p(x0 + 10), _p(y + card_h)], radius=_p(5), fill=tag)
        name_w = col_w / 2 - 70
        fa = _fit(d, clean_name(a, 22), _NAME, 30, name_w)
        fb = _fit(d, clean_name(b, 22), _NAME, 30, name_w)
        cy = y + card_h / 2 - 17
        _center(d, _p(x0 + 40 + name_w / 2), _p(cy), clean_name(a, 22), fa, WHITE)
        _center(d, _p(x0 + col_w - 20 - name_w / 2), _p(cy), clean_name(b, 22), fb, WHITE)
        _center(d, _p(x0 + col_w / 2 + 8), _p(y + card_h / 2 - 18), "VS", _f(_NUM, 30), GOLD)
        if grp:
            _center(d, _p(x0 + col_w / 2 + 8), _p(y + 8), grp.upper(), _f(_LAB, 16), tag)
    _footer(d, height - 56)
    return _png(img)


# ── groups ───────────────────────────────────────────────────────────────────

def groups_poster(title: str, subtitle: str, groups: dict[str, list[str]]) -> bytes:
    n = len(groups)
    cols = 2 if n > 1 else 1
    rows = -(-n // cols)
    biggest = max(len(v) for v in groups.values())
    box_h = 90 + biggest * 46 + 20
    height = 215 + rows * (box_h + 20) + 90
    img, d = _canvas(height)
    y0 = _header(d, title, subtitle)
    margin = 60
    col_w = (W - 2 * margin - (cols - 1) * 30) / cols
    for gi, (name, members) in enumerate(groups.items()):
        r, c = divmod(gi, cols)
        x0 = margin + c * (col_w + 30)
        y = y0 + r * (box_h + 20)
        tag = GROUP_COLORS.get(name, GOLD)
        d.rounded_rectangle([_p(x0), _p(y), _p(x0 + col_w), _p(y + box_h)], radius=_p(18), fill=CARD, outline=tag, width=_p(3))
        _center(d, _p(x0 + col_w / 2), _p(y + 14), f"GROUP {name.upper()}", _f(_NUM, 38), tag)
        for i, m in enumerate(members):
            ty = y + 78 + i * 46
            d.text((_p(x0 + 34), _p(ty)), f"{i + 1}", font=_f(_NUM, 26), fill=DIM)
            f = _fit(d, clean_name(m, 24), _NAME, 28, col_w - 110)
            d.text((_p(x0 + 78), _p(ty)), clean_name(m, 24), font=f, fill=WHITE)
    _footer(d, height - 56)
    return _png(img)


# ── podium ───────────────────────────────────────────────────────────────────

def podium_poster(title: str, podium: list[tuple[int, str]]) -> bytes:
    height = 215 + len(podium) * 130 + 80
    img, d = _canvas(height)
    y0 = _header(d, title, "TOURNAMENT RESULT")
    colors = {1: GOLD, 2: SILVER, 3: BRONZE}
    labels = {1: "CHAMPION", 2: "RUNNER-UP", 3: "THIRD PLACE"}
    for i, (place, name) in enumerate(podium):
        y = y0 + i * 130
        col = colors.get(place, WHITE)
        d.rounded_rectangle([_p(120), _p(y), _p(W - 120), _p(y + 108)], radius=_p(20), fill=CARD, outline=col, width=_p(4))
        d.text((_p(160), _p(y + 22)), str(place), font=_f(_NUM, 64), fill=col)
        d.text((_p(260), _p(y + 14)), labels.get(place, ""), font=_f(_LAB, 22), fill=col)
        f = _fit(d, clean_name(name, 24), _NAME, 46, W - 520)
        d.text((_p(260), _p(y + 46)), clean_name(name, 24), font=f, fill=WHITE)
    _center(d, _p(W / 2), _p(height - 56), "Congratulations!", _f(_LAB, 24), GOLD)
    return _png(img)


# ── registration card (the "join" poster) ────────────────────────────────────

ART, ICONS = _HERE / "tournament_art", _HERE / "starpass_icons"
PACK_ICONS = {"bronze": ICONS / "bronze.png", "silver": ICONS / "silver.png", "gold": ICONS / "gold.png",
              "legendary": ICONS / "legendary.png", "eoae": ICONS / "eoae.png", "toty": ART / "toty.png"}
_W2 = [(255, 255, 255), (255, 255, 255), (206, 220, 255)]
_G2 = [(255, 246, 206), (255, 212, 92), (255, 172, 40)]
_S2 = [(255, 255, 255), (222, 230, 244), (164, 178, 204)]
_B2 = [(255, 226, 196), (240, 160, 96), (206, 112, 52)]
_D2 = [(176, 192, 232)] * 2
_BLUE2 = [(226, 246, 255), (140, 212, 255), (70, 160, 255)]
_icon_cache: dict = {}


def _icon(path: Path, size: int, high: int) -> Image.Image | None:
    key = (str(path), size, high)
    if key not in _icon_cache:
        try:
            im = Image.open(path).convert("RGBA")
            box = im.getchannel("A").point(lambda v: 255 if v > 24 else 0).getbbox()   # cut the empty border
            im = im.crop(box) if box else im
            im.thumbnail((size, high), Image.LANCZOS)
            _icon_cache[key] = im
        except Exception as e:
            print(f"[tournament] icon missing {path.name}: {type(e).__name__}")
            _icon_cache[key] = None
    return _icon_cache[key]


def _put_icon(img, path: Path, cx: float, cy: float, size: int, high: int = 0):
    im = _icon(path, size, high or size)
    if im is not None:
        img.paste(im, (round(cx - im.width / 2), round(cy - im.height / 2)), im)


def _glass(img, box, edge=(70, 96, 170), fill=(14, 22, 58), alpha=215, radius=22, width=2, glow=None):
    """Rounded see-through panel with a smooth edge (drawn at 2x)."""
    x0, y0, x1, y1 = box
    pad = 26 if glow else 2
    w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    m = Image.new("L", (w * 2, h * 2), 0)
    bx = (pad * 2, pad * 2, (w - pad) * 2 - 1, (h - pad) * 2 - 1)
    ImageDraw.Draw(m).rounded_rectangle(bx, radius=radius * 2, fill=255)
    lay = Image.new("RGBA", m.size, (0, 0, 0, 0))
    if glow:
        g = m.resize((w // 2, h // 2)).filter(ImageFilter.GaussianBlur(5)).resize(m.size, Image.BILINEAR)
        gl = Image.new("RGBA", m.size, glow + (0,))
        gl.putalpha(g.point(lambda v: int(v * .55)))
        lay.alpha_composite(gl)
        lay.paste((0, 0, 0, 0), (0, 0), m)
    body = Image.new("RGBA", m.size, fill + (0,))
    body.putalpha(m.point(lambda v: v * alpha // 255))
    lay.alpha_composite(body)
    ImageDraw.Draw(lay).rounded_rectangle(bx, radius=radius * 2, outline=edge + (255,), width=width * 2)
    lay = lay.resize((w, h), Image.LANCZOS)
    img.paste(lay, (x0 - pad, y0 - pad), lay)


def _prize_panel(img, box, place: int, items: list[dict], big: bool):
    """One place: medal on the left, then one icon + number + name per reward."""
    x0, y0, x1, y1 = box
    stops, edge = {1: (_G2, GOLD), 2: (_S2, SILVER), 3: (_B2, (222, 140, 78))}[place]
    _glass(img, box, edge=edge, width=4 if big else 3, glow=edge if big else None,
           fill=(40, 30, 14) if big else (14, 22, 58), alpha=200)
    cy, left = (y0 + y1) // 2, 178 if big else 118
    msize = 132 if big else 84
    mx, my = x0 + left // 2 + 6, cy - (22 if big else 16)
    _put_icon(img, ART / f"medal_{place}.png", mx, my, msize)
    df.text(img, (mx - (2 if big else 1), my), str(place), df.BIG, 70 if big else 44, stops=[(48, 26, 4), (30, 16, 2)] if place != 2
            else [(40, 46, 62), (24, 28, 40)], anchor="mm", shadow=False)
    df.text(img, (mx, my + msize // 2 + (26 if big else 20)), {1: "WINNER", 2: "2ND", 3: "3RD"}[place], df.BIG,
            26 if big else 22, stops=stops, anchor="mm")
    n = max(1, len(items))
    cell = (x1 - x0 - left - 16) / n
    for i, it in enumerate(items):
        cx = x0 + left + cell * (i + .5)
        if i:
            ImageDraw.Draw(img).line([(cx - cell / 2, y0 + 34), (cx - cell / 2, y1 - 34)], fill=tuple(c // 2 for c in edge), width=2)
        path = {"coins": ICONS / "coins.png", "voucher": ICONS / "voucher.png", "card": ART / "card.png"}.get(
            it["kind"]) or PACK_ICONS.get(it.get("pack"), ICONS / "legendary.png")
        _put_icon(img, path, cx, y0 + (68 if big else 54), int(min(cell - 24, 124 if big else 92)), 102 if big else 78)
        room = int(cell - 22)
        df.text(img, (cx, y1 - (72 if big else 58)), it["value"], df.BIG, df.fit(df.BIG, it["value"], room, 54 if big else 40, 18),
                stops=_W2, anchor="mm")
        df.text(img, (cx, y1 - (30 if big else 25)), it["label"].upper(), df.SMALL,
                df.fit(df.SMALL, it["label"].upper(), room, 30 if big else 25, 14), stops=stops, anchor="mm")


def reg_poster(info: dict) -> bytes:
    """Join picture (JPEG). info: title, test, overs, k, joined, max, closes (text), time (text), note (or ''),
    prizes {place: [{"kind": coins / voucher / pack / card, "value", "label", "pack"}]}."""
    test, prizes = info.get("test"), info.get("prizes") or {}
    img = Image.open(ART / "join_bg.jpg").convert("RGB")
    main = _BLUE2 if test else _G2

    df.text(img, (56, 66), "RUSH CRICKET", df.SMALL, 40, stops=main)
    title = (info.get("title") or "TOURNAMENT").upper()
    df.text(img, (54, 138), title, df.BIG, df.fit(df.BIG, title, 660, 88, 40), stops=_W2)
    sub = info["note"].upper() if info.get("note") else "TEST RUN, NO PRIZES" if test else "REGISTRATION OPEN"
    size = df.fit(df.SMALL, sub, 580, 38, 22)
    wide = int(df.font(df.SMALL, size).getlength(sub)) + 48
    closed = bool(info.get("note"))
    _glass(img, (56, 196, 56 + wide, 254), radius=29, width=1, alpha=255, edge=(255, 140, 140) if closed else (255, 236, 170),
           fill=(150, 24, 40) if closed else (24, 96, 190) if test else (255, 196, 60))
    df.text(img, (56 + wide // 2, 225), sub, df.SMALL, size, anchor="mm", shadow=False,
            stops=[(255, 255, 255)] * 2 if closed or test else [(48, 26, 4)] * 2)

    # facts
    for x0, lab, val in ((56, "OVERS", str(info["overs"])), (232, "GROUP GAMES", str(info["k"])),
                         (408, "PLAYERS JOINED", f"{info['joined']} / {info['max']}")):
        x1 = x0 + (160 if x0 < 400 else 272)
        _glass(img, (x0, 284, x1, 402), alpha=190)
        df.text(img, ((x0 + x1) // 2, 312), lab, df.SMALL, 25, stops=_D2, anchor="mm")
        df.text(img, ((x0 + x1) // 2, 356 if x0 < 400 else 350), val, df.BIG, 52 if x0 < 400 else 46, stops=_W2, anchor="mm")
    ImageDraw.Draw(img).rounded_rectangle((432, 382, 656, 390), radius=4, fill=(44, 58, 112))
    if info["joined"] and info["max"]:
        ImageDraw.Draw(img).rounded_rectangle((432, 382, 432 + max(8, int(224 * min(1, info["joined"] / info["max"]))), 390),
                                              radius=4, fill=GOLD)

    # prizes
    df.text(img, (600, 452), "PRIZES", df.BIG, 46, stops=main, anchor="mm")
    for sx in (-1, 1):
        ImageDraw.Draw(img).line([(600 + sx * 122, 453), (600 + sx * 542, 453)], fill=(120, 96, 44) if not test else (50, 90, 150), width=3)
    if prizes:
        _prize_panel(img, (56, 494, 1144, 712), 1, prizes.get(1, []), True)
        _prize_panel(img, (56, 738, 590, 912), 2, prizes.get(2, []), False)
        _prize_panel(img, (610, 738, 1144, 912), 3, prizes.get(3, []), False)
    else:
        _glass(img, (56, 494, 1144, 912))
        df.text(img, (600, 680), "PRACTICE RUN", df.BIG, 70, anchor="mm")
        df.text(img, (600, 750), "This tournament gives no prizes", df.SMALL, 38, stops=_BLUE2, anchor="mm")

    # times
    for x0, lab, val in ((56, "MATCH TIME", info.get("time", "")), (610, "REGISTRATION CLOSES", info.get("closes", ""))):
        _glass(img, (x0, 938, x0 + 534, 1056), alpha=190)
        df.text(img, (x0 + 28, 970), lab, df.SMALL, 28, stops=main)
        df.text(img, (x0 + 28, 1018), val, df.SMALL, df.fit(df.SMALL, val, 480, 44, 22), stops=_W2)

    foot = "Good luck to every player!" if closed else "Press JOIN below. Not here at match time? The bot plays for you."
    df.text(img, (600, 1116), foot, df.SMALL, df.fit(df.SMALL, foot, 1060, 38, 20), anchor="mm", stops=[(226, 234, 255)] * 2)
    out = io.BytesIO()
    img.save(out, "JPEG", quality=92, subsampling=0)
    return out.getvalue()


# ── points table + next matches (rctournament) ───────────────────────────────

GREEN, RED = (90, 210, 130), (235, 95, 95)
LIVE_COL = {"live": RED, "ready": GREEN}


def _countdown(secs: float) -> str:
    secs = int(secs)
    if secs <= 0:
        return "now"
    d, rem = divmod(secs, 86400)
    h, rem = divmod(rem, 3600)
    m = rem // 60
    if d:
        return f"in {d}d {h}h"
    if h:
        return f"in {h}h {m}m"
    return f"in {m} min"


def table_poster(title: str, subtitle: str, groups: list[tuple[str, list[dict]]], take: int,
                 when_text: str = "", countdown: str = "", matches: list[tuple[str, str, str, str]] | None = None,
                 note: str = "") -> bytes:
    """groups  = [(group name, [{"name", "p", "w", "l", "pts", "nrr", "disq"}, ...]), ...]
    take    = how many per group qualify (their rows get a green bar)
    matches = [(label, player 1, player 2, status 'live'/'ready'/'pending'), ...] for the next match day"""
    matches = matches or []
    cols = 2 if len(groups) >= 2 else 1
    grid_rows = -(-len(groups) // cols) if groups else 0
    row_h, head_h = 46, 96
    max_n = max((len(r) for _, r in groups), default=0)
    card_h = head_h + max_n * row_h + 18
    mcols = 2 if len(matches) > 4 else 1
    mrows = -(-len(matches) // mcols)
    m_h, m_gap = 84, 14
    next_h = 0
    if matches:
        next_h = 70 + 92 + mrows * (m_h + m_gap)
    elif note:
        next_h = 70 + 70
    height = 215 + grid_rows * (card_h + 24) + next_h + 80
    img, d = _canvas(height)
    y = _header(d, title, subtitle)

    margin, gap = 50, 24
    cw = (W - 2 * margin - (cols - 1) * gap) / cols
    for gi, (gname, rows) in enumerate(groups):
        r, c = divmod(gi, cols)
        x0 = margin + c * (cw + gap)
        y0 = y + r * (card_h + 24)
        col = GROUP_COLORS.get(gname, GOLD)
        d.rounded_rectangle([_p(x0), _p(y0), _p(x0 + cw), _p(y0 + card_h)], radius=_p(18), fill=CARD, outline=CARD_EDGE, width=_p(2))
        d.rounded_rectangle([_p(x0 + 22), _p(y0 + 54), _p(x0 + 90), _p(y0 + 58)], radius=_p(2), fill=col)
        d.text((_p(x0 + 22), _p(y0 + 14)), f"GROUP {gname.upper()}", font=_f(_NUM, 28), fill=col)
        # column positions (right edges for numbers)
        xs = {"P": x0 + cw - 250, "W": x0 + cw - 205, "L": x0 + cw - 160, "Pts": x0 + cw - 105, "NRR": x0 + cw - 22}
        hy = y0 + 66
        fh = _f(_LAB, 17)
        d.text((_p(x0 + 22), _p(hy)), "#", font=fh, fill=DIM)
        d.text((_p(x0 + 56), _p(hy)), "PLAYER", font=fh, fill=DIM)
        for k, xr in xs.items():
            d.text((_p(xr) - d.textlength(k.upper(), font=fh), _p(hy)), k.upper(), font=fh, fill=DIM)
        fnum = _f(_NUM, 22)
        for i, row in enumerate(rows):
            ry = y0 + head_h + i * row_h
            if i % 2 == 0:
                d.rectangle([_p(x0 + 12), _p(ry), _p(x0 + cw - 12), _p(ry + row_h)], fill=(22, 30, 62))
            if row.get("q", i < take) and not row.get("disq"):
                d.rectangle([_p(x0 + 12), _p(ry), _p(x0 + 17), _p(ry + row_h)], fill=GREEN)
            ty = ry + 10
            d.text((_p(x0 + 24), _p(ty)), str(i + 1), font=fnum, fill=GOLD if i == 0 else WHITE)
            nm = clean_name(row["name"], 16) + (" *" if row.get("disq") else "")
            fn = _fit(d, nm, _NAME, 24, xs["P"] - (x0 + 56) - 40)
            d.text((_p(x0 + 56), _p(ty - 1)), nm, font=fn, fill=DIM if row.get("disq") else WHITE)
            vals = {"P": str(row["p"]), "W": str(row["w"]), "L": str(row["l"]), "Pts": str(row["pts"]),
                    "NRR": f"{row['nrr']:+.3f}"}
            for k, xr in xs.items():
                v = vals[k]
                f = _f(_NUM, 24) if k == "Pts" else (_f(_LAB, 19) if k == "NRR" else fnum)
                fill = GOLD if k == "Pts" else (GREEN if k == "NRR" and row["nrr"] > 0 else RED if k == "NRR" and row["nrr"] < 0 else WHITE)
                d.text((_p(xr) - d.textlength(v, font=f), _p(ty + (2 if k == "NRR" else 0))), v, font=f, fill=fill)
    y = y + grid_rows * (card_h + 24) + 6

    if matches or note:
        _center(d, _p(W / 2), _p(y), "NEXT MATCHES", _f(_LAB, 26), GOLD)
        d.line([_p(80), _p(y + 52), _p(W / 2 - 150), _p(y + 52)], fill=CARD_EDGE, width=_p(2))
        d.line([_p(W / 2 + 150), _p(y + 52), _p(W - 80), _p(y + 52)], fill=CARD_EDGE, width=_p(2))
        y += 70
    if matches:
        _center(d, _p(W / 2), _p(y), when_text, _fit(d, when_text, _LAB, 42, W - 160), WHITE)
        if countdown:
            _center(d, _p(W / 2), _p(y + 52), countdown, _f(_LAB, 22), GREEN)
        y += 92
        mw = (W - 2 * margin - (mcols - 1) * gap) / mcols
        for i, (lab, a, b, st) in enumerate(matches):
            r, c = divmod(i, mcols)
            x0 = margin + c * (mw + gap)
            yy = y + r * (m_h + m_gap)
            d.rounded_rectangle([_p(x0), _p(yy), _p(x0 + mw), _p(yy + m_h)], radius=_p(14), fill=CARD, outline=CARD_EDGE, width=_p(2))
            acc = LIVE_COL.get(st, GOLD)
            d.rounded_rectangle([_p(x0), _p(yy), _p(x0 + 9), _p(yy + m_h)], radius=_p(4), fill=acc)
            tag = lab.upper() + ("  |  LIVE" if st == "live" else "  |  CHECK-IN OPEN" if st == "ready" else "")
            _center(d, _p(x0 + mw / 2), _p(yy + 7), tag, _f(_LAB, 15), acc if st in LIVE_COL else DIM)
            nw = mw / 2 - 60
            a2, b2 = clean_name(a, 20), clean_name(b, 20)
            _center(d, _p(x0 + 30 + nw / 2), _p(yy + 36), a2, _fit(d, a2, _NAME, 26, nw), WHITE)
            _center(d, _p(x0 + mw - 20 - nw / 2), _p(yy + 36), b2, _fit(d, b2, _NAME, 26, nw), WHITE)
            _center(d, _p(x0 + mw / 2 + 5), _p(yy + 36), "VS", _f(_NUM, 26), GOLD)
        y += mrows * (m_h + m_gap)
    elif note:
        _center(d, _p(W / 2), _p(y + 6), note, _fit(d, note, _LAB, 24, W - 160), DIM)
        y += 70
    _footer(d, height - 56, ("Green bar = top 8 of all groups" if len(groups) == 3 else "Green bar = qualifying spot")
            + "  |  W 2 pts, Tie 1, Loss 0, then NRR")
    return _png(img)
