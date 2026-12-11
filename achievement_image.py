"""rcachievements image: one tile per achievement, the badge is the frame.

    png = generate_achievements_card("Rahul", avatar_bytes, rows, score, max_score, showcase)

Ladders use the rank badge of the level reached (Bronze ... Legendary), specials the
Ruby badge (Golden Duck: Gold). Locked tiles show a grey, faded badge plus the
progress to the first level. Badge files: achievement_badges/<name>.png (256 px).
Fonts: the bot's own name_font.ttf, display_bold.ttf, label.ttf.
"""
from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

_HERE = Path(__file__).resolve().parent
_BADGES = _HERE / "achievement_badges"
_NAME, _NUM, _LAB = _HERE / "name_font.ttf", _HERE / "display_bold.ttf", _HERE / "label.ttf"

W = 2 * 30 + 5 * 214 + 4 * 18
COLS = 5
TILE_W, TILE_H, GAP, PAD = 214, 300, 18, 30
HEAD_H = 170

BG_TOP, BG_BOT = (14, 17, 30), (24, 28, 48)
PANEL = (28, 32, 50)
TEXT, MUTED = (240, 242, 248), (140, 146, 165)
LEVEL_COLOR = {
    "bronze": (214, 137, 74), "silver": (196, 204, 216), "gold": (245, 197, 66),
    "platinum": (90, 180, 255), "legendary": (176, 108, 255), "ruby": (255, 70, 95),
    "locked": (95, 100, 118),
}
LEVEL_WORD = ["LOCKED", "BRONZE", "SILVER", "GOLD", "PLATINUM", "LEGENDARY"]


@lru_cache(maxsize=16)
def _font(path: str, size: int):
    try:
        return ImageFont.truetype(path, size)
    except Exception:
        return ImageFont.load_default()


@lru_cache(maxsize=16)
def _badge(name: str, size: int, locked: bool) -> Image.Image:
    try:
        im = Image.open(_BADGES / f"{name}.png").convert("RGBA")
    except Exception:
        im = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    im = im.resize((size, size), Image.LANCZOS)
    if locked:
        alpha = im.getchannel("A").point(lambda a: int(a * 0.35))
        im = ImageOps.grayscale(im.convert("RGB")).convert("RGBA")
        im.putalpha(alpha)
    return im


def _clean(text: str, limit: int = 26) -> str:
    out = "".join(ch for ch in (text or "") if 32 <= ord(ch) < 0x250).strip()
    return (out[:limit - 1] + "…") if len(out) > limit else out


def _center(d: ImageDraw.ImageDraw, cx: int, y: int, text: str, font, fill) -> None:
    w = d.textlength(text, font=font)
    d.text((cx - w / 2, y), text, font=font, fill=fill)


def _fit(d, text: str, font_path: str, size: int, max_w: int):
    while size > 12:
        f = _font(font_path, size)
        if d.textlength(text, font=f) <= max_w:
            return f
        size -= 1
    return _font(font_path, 12)


def _wrap(d, text: str, font, max_w: int, lines: int = 2) -> list[str]:
    words, out, cur = text.split(), [], ""
    for w in words:
        t = f"{cur} {w}".strip()
        if d.textlength(t, font=font) <= max_w:
            cur = t
        else:
            out.append(cur)
            cur = w
    out.append(cur)
    return out[:lines]


def _bar(d, x: int, y: int, w: int, h: int, frac: float, color) -> None:
    d.rounded_rectangle((x, y, x + w, y + h), radius=h // 2, fill=(45, 50, 72))
    if frac > 0:
        d.rounded_rectangle((x, y, x + max(h, int(w * min(1.0, frac))), y + h), radius=h // 2, fill=color)


def _tile(img: Image.Image, x: int, y: int, row: dict, pinned: bool) -> None:
    d = ImageDraw.Draw(img)
    lvl, special = row["level"], row["special"]
    key = row["badge"] if lvl else "locked"
    color = LEVEL_COLOR[key]
    d.rounded_rectangle((x, y, x + TILE_W, y + TILE_H), radius=18, fill=PANEL,
                        outline=color if lvl else (52, 57, 80), width=3 if lvl else 2)
    if pinned:
        d.rounded_rectangle((x + TILE_W - 64, y + 10, x + TILE_W - 10, y + 32), radius=10, fill=color)
        _center(d, x + TILE_W - 37, y + 13, "SHOWN", _font(str(_LAB), 13), (20, 22, 34))
    cx = x + TILE_W // 2
    badge = _badge(row["badge"], 132, not lvl)
    img.alpha_composite(badge, (cx - 66, y + 16))
    d = ImageDraw.Draw(img)

    _center(d, cx, y + 156, _clean(row["name"]), _fit(d, row["name"], str(_NAME), 24, TILE_W - 20), TEXT if lvl else MUTED)
    word = ("UNLOCKED" if lvl else "LOCKED") if special else LEVEL_WORD[lvl]
    _center(d, cx, y + 188, word, _font(str(_NUM), 20), color if lvl else MUTED)

    small = _font(str(_LAB), 15)
    if special:
        for i, line in enumerate(_wrap(d, row["desc"], small, TILE_W - 26)):
            _center(d, cx, y + 222 + i * 20, line, small, MUTED)
        return
    val = row["value"]
    if row["next"] is None:
        _bar(d, x + 18, y + 228, TILE_W - 36, 10, 1.0, color)
        _center(d, cx, y + 248, f"MAX · {val:,} {row['unit']}", small, color)
        return
    span = max(1, row["next"] - row["prev"])
    frac = (val - row["prev"]) / span
    _bar(d, x + 18, y + 228, TILE_W - 36, 10, frac, color if lvl else LEVEL_COLOR["bronze"])
    _center(d, cx, y + 248, f"{val:,} / {row['next']:,}", small, TEXT)
    _center(d, cx, y + 268, row["unit"], small, MUTED)


def generate_achievements_card(name: str, avatar: bytes | None, rows: list[dict],
                               score: int, max_score: int, showcase: list[str] | None = None) -> bytes:
    showcase = showcase or []
    n_rows = (len(rows) + COLS - 1) // COLS
    H = HEAD_H + n_rows * TILE_H + (n_rows - 1) * GAP + PAD
    img = Image.new("RGBA", (W, H))
    top, bot = BG_TOP, BG_BOT
    grad = Image.new("RGBA", (1, H))
    for yy in range(H):
        t = yy / max(1, H - 1)
        grad.putpixel((0, yy), tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)) + (255,))
    img.paste(grad.resize((W, H)))
    d = ImageDraw.Draw(img)

    # header: avatar, name, score bar
    ax = PAD
    if avatar:
        try:
            av = Image.open(io.BytesIO(avatar)).convert("RGBA").resize((104, 104), Image.LANCZOS)
            mask = Image.new("L", (104, 104), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, 103, 103), fill=255)
            img.paste(av, (ax, 32), mask)
            d.ellipse((ax - 3, 29, ax + 107, 139), outline=LEVEL_COLOR["gold"], width=3)
            ax += 128
        except Exception:
            pass
    d.text((ax, 34), "ACHIEVEMENTS", font=_font(str(_NUM), 22), fill=LEVEL_COLOR["gold"])
    d.text((ax, 62), _clean(name, 24), font=_font(str(_NAME), 44), fill=TEXT)
    unlocked = sum(1 for r in rows if r["level"])
    d.text((ax, 118), f"{unlocked}/{len(rows)} unlocked", font=_font(str(_LAB), 18), fill=MUTED)

    sx, sw = W - PAD - 330, 330
    d.text((sx, 40), "ACHIEVEMENT SCORE", font=_font(str(_LAB), 16), fill=MUTED)
    sf = _font(str(_NUM), 52)
    d.text((sx, 62), f"{score}", font=sf, fill=TEXT)
    d.text((sx + d.textlength(f"{score}", font=sf) + 8, 88), f"/ {max_score}", font=_font(str(_LAB), 26), fill=MUTED)
    _bar(d, sx, 130, sw, 12, score / max(1, max_score), LEVEL_COLOR["gold"])

    for i, row in enumerate(rows):
        r, c = divmod(i, COLS)
        _tile(img, PAD + c * (TILE_W + GAP), HEAD_H + r * (TILE_H + GAP), row, row["id"] in showcase)

    out = io.BytesIO()
    img.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()
