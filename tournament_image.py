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


def _footer(d, y, text="Match time 7:15 PM IST  |  Check-in till 7:30 PM  |  No-show = loss"):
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
