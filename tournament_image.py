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

from PIL import Image, ImageDraw, ImageFont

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


def _footer(d, y, text="Matches 7:00 - 7:30 PM IST  |  Not here = the bot plays for you"):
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

def _trophy(d, cx, top, h, col):
    """Simple gold cup drawn with shapes (no image files needed)."""
    w = h * 0.62
    ring = h * 0.055
    for sgn in (-1, 1):   # handles: rings half hidden behind the cup
        hx = cx + sgn * (w / 2 - h * 0.02)
        d.ellipse([_p(hx - h * 0.17), _p(top + h * 0.02), _p(hx + h * 0.17), _p(top + h * 0.36)],
                  outline=col, width=_p(ring))
    d.chord([_p(cx - w / 2), _p(top - h * 0.45), _p(cx + w / 2), _p(top + h * 0.55)], 0, 180, fill=col)
    d.rectangle([_p(cx - w / 2), _p(top), _p(cx + w / 2), _p(top + h * 0.06)], fill=col)
    d.rectangle([_p(cx - h * 0.05), _p(top + h * 0.55), _p(cx + h * 0.05), _p(top + h * 0.75)], fill=col)
    d.rounded_rectangle([_p(cx - h * 0.24), _p(top + h * 0.75), _p(cx + h * 0.24), _p(top + h * 0.88)], radius=_p(4), fill=col)
    d.rounded_rectangle([_p(cx - h * 0.32), _p(top + h * 0.88), _p(cx + h * 0.32), _p(top + h * 1.0)], radius=_p(4), fill=col)
    d.ellipse([_p(cx - w * 0.16), _p(top + h * 0.1), _p(cx + w * 0.16), _p(top + h * 0.3)], fill=(255, 232, 150))


def reg_poster(info: dict) -> bytes:
    """info: title, test, overs, k, joined, max, closes (text), time (text), prizes [(place, text)], note (or '')."""
    H = 700
    img, d = _canvas(H)
    test = info.get("test")
    accent = (120, 200, 255) if test else GOLD
    # soft glow behind the trophy
    glow = Image.new("RGB", img.size, (0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse([_p(W - 400), _p(-40), _p(W + 20), _p(380)], fill=(70, 55, 10) if not test else (10, 45, 80))
    from PIL import ImageFilter
    glow = glow.filter(ImageFilter.GaussianBlur(_p(60)))
    img = Image.composite(img, img, Image.new("L", img.size, 255))
    img = Image.blend(img, Image.eval(glow, lambda v: v), 0.0) if False else Image.fromarray(
        __import__("numpy").clip(__import__("numpy").asarray(img, dtype="int16") + __import__("numpy").asarray(glow, dtype="int16"), 0, 255).astype("uint8"))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, _p(W), _p(10)], fill=accent)
    d.rectangle([0, _p(H - 10), _p(W), _p(H)], fill=accent)
    _trophy(d, W - 190, 70, 210, accent)

    d.text((_p(70), _p(40)), "RUSH CRICKET", font=_f(_LAB, 30), fill=accent)
    title = (info.get("title") or "TOURNAMENT").upper()
    d.text((_p(66), _p(78)), title, font=_fit(d, title, _NUM, 84, W - 470), fill=WHITE)
    sub = "TEST RUN  -  NO PRIZES" if test else "REGISTRATION OPEN"
    if info.get("note"):
        sub = info["note"].upper()
    d.text((_p(70), _p(182)), sub, font=_fit(d, sub, _LAB, 30, W - 470), fill=accent if not info.get("note") else (255, 120, 120))

    # stat tiles
    tiles = [("OVERS", str(info["overs"]), ""), ("GROUP GAMES", str(info["k"]), ""),
             ("PLAYERS", str(info["joined"]), f" of {info['max']}")]
    tx, ty, tw, th = 70, 250, 195, 120
    for i, (lab, val, small) in enumerate(tiles):
        x = tx + i * (tw + 20)
        d.rounded_rectangle([_p(x), _p(ty), _p(x + tw), _p(ty + th)], radius=_p(18), fill=CARD, outline=CARD_EDGE, width=_p(2))
        _center(d, _p(x + tw / 2), _p(ty + 16), lab, _f(_LAB, 22), DIM)
        fb, fs = _f(_NUM, 56), _f(_LAB, 26)
        wb, ws = d.textlength(val, font=fb), (d.textlength(small, font=fs) if small else 0)
        x0 = _p(x + tw / 2) - (wb + ws) / 2
        d.text((x0, _p(ty + 44)), val, font=fb, fill=WHITE)
        if small:
            d.text((x0 + wb + _p(4), _p(ty + 70)), small, font=fs, fill=DIM)
    # join progress bar
    bx, by, bw = 70, 392, 3 * tw + 40
    frac = 0 if not info["max"] else min(1, info["joined"] / info["max"])
    d.rounded_rectangle([_p(bx), _p(by), _p(bx + bw), _p(by + 16)], radius=_p(8), fill=(32, 40, 78))
    if frac > 0:
        d.rounded_rectangle([_p(bx), _p(by), _p(bx + max(16, bw * frac)), _p(by + 16)], radius=_p(8), fill=accent)

    # time + closes
    d.text((_p(70), _p(428)), "MATCH TIME", font=_f(_LAB, 22), fill=DIM)
    d.text((_p(70), _p(454)), info.get("time", ""), font=_fit(d, info.get("time", ""), _NAME, 34, bw), fill=WHITE)
    d.text((_p(70), _p(508)), "REGISTRATION CLOSES", font=_f(_LAB, 22), fill=DIM)
    d.text((_p(70), _p(534)), info.get("closes", ""), font=_fit(d, info.get("closes", ""), _NAME, 34, bw), fill=WHITE)

    # prizes card
    px, py, pw, ph = W - 455, 330, 395, 270
    d.rounded_rectangle([_p(px), _p(py), _p(px + pw), _p(py + ph)], radius=_p(20), fill=CARD, outline=accent, width=_p(3))
    _center(d, _p(px + pw / 2), _p(py + 16), "PRIZES", _f(_LAB, 26), accent)
    cols = {1: GOLD, 2: SILVER, 3: BRONZE}
    prizes = info.get("prizes") or []
    if not prizes:
        _center(d, _p(px + pw / 2), _p(py + 120), "No prizes (test)", _f(_LAB, 26), DIM)
    for i, (place, text) in enumerate(prizes[:3]):
        y = py + 60 + i * 68
        col = cols.get(place, WHITE)
        d.ellipse([_p(px + 22), _p(y), _p(px + 74), _p(y + 52)], fill=col)
        _center(d, _p(px + 48), _p(y + 6), str(place), _f(_NUM, 34), (20, 20, 30))
        d.text((_p(px + 90), _p(y + 10)), text, font=_fit(d, text, _LAB, 26, pw - 110), fill=WHITE)

    foot = ("Good luck to every player!" if info.get("note") else
            "Press JOIN below  |  Not here at match time = the bot plays for you")
    _center(d, _p(W / 2), _p(H - 62), foot, _f(_LAB, 24), DIM)
    return _png(img)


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
            if i < take and not row.get("disq"):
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
    _footer(d, height - 56, "Green bar = qualifying spot  |  W 2 pts, Tie 1, Loss 0, then NRR")
    return _png(img)
