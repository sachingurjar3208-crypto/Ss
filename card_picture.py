"""PICTURE card (s2_theme = "picture"): a 750 x 996 card, nothing drawn by the bot.

  - background: the card's Style 2 background (/cardmaker background:), fitted to 750 x 996
  - on top: the card's foreground image, as it is
      * a finished card (opaque image) fills the whole card
      * a player cut-out (transparent PNG) stands at the bottom, centred;
        /foregroundfix size / offset move and zoom it like on other cards
With a cut-out the bot adds the 750 x 996 layout: glowing border, role (top right), name
(first name small, surname big) and the stats panel (BATTING | role icon, OVR, flag | BOWLING).
A finished card is shown as it is (nothing added).
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

import card_image as ci

PIC_W, PIC_H = 750, 996


def _background(card_row) -> Image.Image | None:
    name = ci._col(card_row, "s2_bg")
    if not name:
        return None
    try:
        from card_db import get_background
        row = get_background(name)
        if row is None or not Path(row["local_path"]).exists():
            return None
        img = Image.open(row["local_path"]).convert("RGBA")
        return ImageOps.fit(img, (PIC_W, PIC_H), Image.LANCZOS, centering=(0.5, 0.5))
    except Exception:
        return None


def _is_cutout(img: Image.Image) -> bool:
    """True when a real share of the picture is transparent (a player cut-out, not a finished card)."""
    a = img.getchannel("A").resize((64, 64))
    clear = sum(1 for v in a.getdata() if v < 20)
    return clear > 64 * 64 * 0.08


S = 2                                  # the layout is drawn at 2x, then scaled down
ROLE_WORD = {"BAT": "BATTER", "BOWL": "BOWLER", "AR": "ALL ROUNDER", "WK": "WICKETKEEPER"}
CREAM = (250, 238, 214)


def _font(path, size):
    try:
        return ImageFont.truetype(str(path), int(size * S))
    except Exception:
        return ImageFont.load_default()


def _accent(bg: Image.Image) -> tuple:
    """The background's own glow colour: the average of its brightest, most colourful pixels."""
    small = bg.convert("RGB").resize((60, 80))
    px = sorted(small.getdata(), key=lambda c: (max(c) - min(c)) + max(c), reverse=True)[:120]
    r, g, b = (sum(c[i] for c in px) / len(px) for i in range(3))
    m = max(r, g, b, 1)
    return tuple(int(min(255, v / m * 255)) for v in (r, g, b))


def _spaced(d, xy, text, font, fill, gap, anchor="l"):
    w = sum(d.textlength(ch, font=font) for ch in text) + gap * S * (len(text) - 1)
    x = xy[0] - (w if anchor == "r" else w / 2 if anchor == "m" else 0)
    for ch in text:
        d.text((x, xy[1]), ch, font=font, fill=fill, anchor="lm")
        x += d.textlength(ch, font=font) + gap * S


def _layout(canvas: Image.Image, card_row, role: str, acc: tuple) -> Image.Image:
    W, H = PIC_W * S, PIC_H * S
    big = canvas.resize((W, H), Image.LANCZOS)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    q = lambda *v: tuple(int(x * S) for x in v)
    # dark fade at the bottom so the name + panel read on any background
    fade = Image.new("L", (1, H), 0)
    for y in range(int(H * 0.55), H):
        fade.putpixel((0, y), int(215 * max(0.0, (y - H * 0.55) / (H * 0.45)) ** 1.3))
    dark = Image.new("RGBA", (W, H), (0, 0, 0, 255)); dark.putalpha(fade.resize((W, H)))
    big.alpha_composite(dark)
    # glowing outer border
    border = Image.new("L", (W, H), 0)
    ImageDraw.Draw(border).rounded_rectangle(q(10, 10, PIC_W - 10, PIC_H - 10), radius=30 * S, outline=255, width=3 * S)
    for blur, k in ((14 * S, 0.9), (4 * S, 1.0)):
        g = Image.new("RGBA", (W, H), acc + (0,)); g.putalpha(border.filter(ImageFilter.GaussianBlur(blur)).point(lambda v, k=k: int(min(255, v * k))))
        lay.alpha_composite(g)
    line = Image.new("RGBA", (W, H), (255, 255, 255, 0)); line.putalpha(border.point(lambda v: int(v * 0.85)))
    lay.alpha_composite(line)
    # role, top right
    lab = _font(ci.FONT_LABEL, 26)
    word = ROLE_WORD.get(str(role).upper(), str(role).upper() or "PLAYER")
    _spaced(d, q(PIC_W - 70, 62), word, lab, CREAM + (255,), 4, anchor="r")
    rw = sum(d.textlength(ch, font=lab) for ch in word) / S + 4 * (len(word) - 1)
    d.line(q(PIC_W - 70 - rw + 10, 86, PIC_W - 80, 86), fill=CREAM + (200,), width=2 * S)
    # name: first name small (spaced), surname big
    name = str(ci._col(card_row, "displayname", "") or ci._col(card_row, "playername", "")).strip()
    if "(" in name:
        name = name.split("(")[0].strip()
    parts = name.upper().split()
    first, last = (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else ("", (parts or [""])[0])
    namef = _font(ci.FONT_DISPLAY_BOLD, 92)
    while d.textlength(last, font=namef) > (PIC_W - 110) * S and namef.size > 40 * S:
        namef = _font(ci.FONT_DISPLAY_BOLD, namef.size / S - 4)
    sh = Image.new("RGBA", (W, H), (0, 0, 0, 0)); sd = ImageDraw.Draw(sh)
    sd.text(q(58, 718), last, font=namef, fill=(0, 0, 0, 200), anchor="ls")
    lay.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6 * S)))
    if first:
        _spaced(d, q(60, 612), first, lab, CREAM + (255,), 6)
    d.text(q(55, 714), last, font=namef, fill=CREAM + (255,), anchor="ls")
    # accent swoosh under the name
    sw = Image.new("L", (W, H), 0)
    ImageDraw.Draw(sw).arc(q(40, 700, 700, 800), 200, 300, fill=255, width=4 * S)
    g = Image.new("RGBA", (W, H), acc + (0,)); g.putalpha(sw.filter(ImageFilter.GaussianBlur(3 * S))); lay.alpha_composite(g)
    # stats panel
    px0, py0, px1, py1 = 18, 800, PIC_W - 18, 938
    panel = Image.new("L", (W, H), 0); pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle(q(px0, py0, px1, py1), radius=26 * S, fill=255)
    pd.polygon([q(PIC_W / 2 - 22, py1 - 2), q(PIC_W / 2 + 22, py1 - 2), q(PIC_W / 2, py1 + 22)], fill=255)
    body = Image.new("RGBA", (W, H), (6, 10, 8, 0)); body.putalpha(panel.point(lambda v: int(v * 0.86)))
    lay.alpha_composite(body)
    edge = Image.eval(panel.filter(ImageFilter.MaxFilter(5)), lambda v: v)
    edge = Image.composite(edge, Image.new("L", (W, H), 0), Image.eval(panel, lambda v: 255 - v))
    for blur, k in ((10 * S, 0.9), (2 * S, 1.0)):
        g = Image.new("RGBA", (W, H), acc + (0,)); g.putalpha(edge.filter(ImageFilter.GaussianBlur(blur)).point(lambda v, k=k: int(min(255, v * k)))); lay.alpha_composite(g)
    d = ImageDraw.Draw(lay)
    for x in (220, PIC_W - 220):
        d.line(q(x, py0 + 22, x, py1 - 22), fill=CREAM + (120,), width=2 * S)
    numf = _font(ci.FONT_DISPLAY_BOLD, 70)
    small = _font(ci.FONT_LABEL, 22)
    for cx, val, labl in ((118, card_row["bat"], "BATTING"), (PIC_W - 118, card_row["bowl"], "BOWLING")):
        d.text(q(cx, py0 + 66), str(val), font=numf, fill=CREAM + (255,), anchor="mm")
        _spaced(d, q(cx, py0 + 112), labl, small, CREAM + (230,), 3, anchor="m")
    d.text(q(PIC_W / 2, py0 + 70), str(card_row["ovr"]), font=_font(ci.FONT_DISPLAY_BOLD, 82),
           fill=CREAM + (255,), anchor="mm")
    big.alpha_composite(lay)
    try:
        import role_icons
        icon = role_icons.get_icon(ci._col(card_row, "role") or role, ci._col(card_row, "bowling_type"))
        if icon is not None:
            ci._draw_logo(big, icon.convert("RGBA"), q(PIC_W / 2 - 112, py0 + 70), 0, 0, 100, box=60 * S)
    except Exception:
        pass
    try:
        flag = ci._load_country_logo(ci._col(card_row, "country"))
        if flag is not None:
            ci._draw_logo(big, flag.convert("RGBA"), q(PIC_W / 2 + 112, py0 + 70), 0, 0, 100, box=60 * S)
    except Exception:
        pass
    return big.resize((PIC_W, PIC_H), Image.LANCZOS)


def build(card_row, fg_image, role: str = "") -> io.BytesIO:
    out = _background(card_row) or Image.new("RGBA", (PIC_W, PIC_H), (12, 16, 32, 255))
    if fg_image is not None:
        art = fg_image.convert("RGBA")
        size = int(ci._col(card_row, "scale_pct", 100) or 100)
        dx = int(ci._col(card_row, "offset_x", 0) or 0)
        dy = int(ci._col(card_row, "offset_y", 0) or 0)
        import card_style2
        if card_style2.CARD_SHAPE == "full":         # /foregroundfix saves here while the shape is Full Size
            size = size * int(ci._col(card_row, "full_scale", 100) or 100) / 100
            dx += int(ci._col(card_row, "full_dx", 0) or 0)
            dy += int(ci._col(card_row, "full_dy", 0) or 0)
        zoom = max(0.3, size / 100.0)
        cutout = _is_cutout(art)
        if cutout:
            art = art.crop(art.getbbox() or (0, 0, art.width, art.height))
            k = min(PIC_W * 0.98 / art.width, PIC_H * 0.86 / art.height) * zoom     # fit, leave room on top
            art = art.resize((max(1, round(art.width * k)), max(1, round(art.height * k))), Image.LANCZOS)
            x = (PIC_W - art.width) // 2 + dx
            y = PIC_H - art.height + dy                                         # feet on the bottom edge
        else:
            k = max(PIC_W / art.width, PIC_H / art.height) * zoom                # finished card: cover
            art = art.resize((max(1, round(art.width * k)), max(1, round(art.height * k))), Image.LANCZOS)
            x = (PIC_W - art.width) // 2 + dx
            y = (PIC_H - art.height) // 2 + dy
        out.paste(art, (x, y), art)
        if cutout:
            try:
                out = _layout(out, card_row, role or ci._col(card_row, "role", ""), _accent(_background(card_row) or out))
            except Exception as e:
                print(f"[card_picture] layout failed: {e}")
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    buf.seek(0)
    return buf
