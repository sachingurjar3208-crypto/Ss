"""Signature Gold theme (s2_theme "sig_gold"): a full-art Signature card on YOUR OWN background.

Made for backgrounds added with /bgadder that already have their own frame (e.g. a gold border):
  * the background fills the whole card (card bg / event bg / Style 2 bg / the /cardmaker background)
  * player, Rush logo, a gold "SIGNATURE" tag and a gold hexagon with the OVR
  * the player's signature (/signatureadd) glowing in gold above a silver italic name
  * ROLE | TYPE between gold bars, the 6 stats in gold, "SIGNATURE EDITION" with laurels
  * no border line by default (the background's frame shows); /editcard border can add one
"""
from __future__ import annotations

import io
import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

import card_image as ci
import card_signature as sg
from card_stats import card_stat_rows

W, H = ci.CANVAS_W, ci.CANVAS_H          # 1037 x 1517
SIG_BOX = (190, 790, 870, 1000)          # where the glowing signature is fitted
NAME_Y = 1052
ROLE_WORDS = {"BAT": "BATTER", "BOWL": "BOWLER", "AR": "ALL-ROUNDER", "WK": "KEEPER"}
BORDER = {"gold": (236, 196, 100), "yellow": (255, 214, 40), "green": (60, 200, 110), "blue": (70, 150, 255)}


def _background(card_row) -> Image.Image:
    import card_full
    img = card_full._card_bg(card_row)
    if img is None:
        name = ci._col(card_row, "background")
        if name:
            img = card_full._bg_image(name)
    if img is None:
        img = card_full._sig_icon_bg()
    img = img.convert("RGB")
    k = max(card_full.W / img.width, card_full.H / img.height)
    img = img.resize((int(img.width * k + 0.5), int(img.height * k + 0.5)), Image.LANCZOS)
    x0, y0 = (img.width - card_full.W) // 2, (img.height - card_full.H) // 2
    return img.crop((x0, y0, x0 + card_full.W, y0 + card_full.H))


def _second_word(card_row, role: str) -> str:
    if role in ("BOWL", "AR"):
        bt = str(ci._col(card_row, "bowling_type", "") or "Fast").strip()
        return bt.upper()
    hand = str(ci._col(card_row, "batting_hand", "") or "").lower()
    return "LEFT HAND" if hand.startswith("l") else "RIGHT HAND"


def _gold_box_signature(card, sig):
    x1, y1, x2, y2 = SIG_BOX
    old = sg.SIG_BOX
    sg.SIG_BOX = SIG_BOX
    try:
        sg._gold_signature(card, sig)
    finally:
        sg.SIG_BOX = old


def _silver_name(card, text):
    d = ImageDraw.Draw(card)
    path = ci.FONT_NAME if Path(ci.FONT_NAME).exists() else ci.FONT_DISPLAY_BOLD
    f = sg._fit(d, text, path, 104, 760)
    m = Image.new("L", (W + 200, 220), 0)
    ImageDraw.Draw(m).text(((W + 200) / 2, 110), text, font=f, fill=255, anchor="mm")
    m = m.transform(m.size, Image.AFFINE, (1, 0.22, -0.22 * 110, 0, 1, 0), resample=Image.BICUBIC)   # italic
    m = m.crop((100, 0, W + 100, 220))
    full = Image.new("L", (W, H), 0)
    full.paste(m, (0, NAME_Y - 110))
    card.paste((0, 0, 0, 255), (3, 5), full.filter(ImageFilter.GaussianBlur(6)).point(lambda v: int(v * 0.75)))
    bb = full.getbbox()
    if not bb:
        return
    g = Image.linear_gradient("L").resize((bb[2] - bb[0], bb[3] - bb[1]))
    silver = Image.composite(Image.new("RGB", g.size, (170, 176, 188)), Image.new("RGB", g.size, (255, 255, 255)), g)
    card.paste(silver, bb[:2], full.crop(bb))


def _glow_line(card, x1, x2, y, width=3):
    line = Image.new("L", (W, H), 0)
    ImageDraw.Draw(line).line((x1, y, x2, y), fill=255, width=width)
    card.paste((255, 196, 90, 255), (0, 0), line.filter(ImageFilter.GaussianBlur(7)).point(lambda v: min(255, v * 2)))
    card.paste((255, 236, 190, 255), (0, 0), line.point(lambda v: int(v * 0.8)))


def _tag(card, text):
    d = ImageDraw.Draw(card)
    f = sg._font(ci.FONT_LABEL, 34)
    tw = d.textlength(text, font=f)
    x1, y1, x2, y2 = 58, 176, 58 + tw + 52, 218
    d.rounded_rectangle((x1, y1, x2, y2), radius=21, fill=(10, 8, 4, 150), outline=(230, 186, 90), width=3)
    sg._gold_text(card, ((x1 + x2) / 2, (y1 + y2) / 2 + 1), text, f)


def _hex_ovr(card, ovr):
    cx, cy, r = 107, 302, 56
    pts = [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in range(-90, 270, 60)]
    m = Image.new("L", (W, H), 0)
    ImageDraw.Draw(m).polygon(pts, fill=255)
    card.paste((0, 0, 0, 255), (3, 5), m.filter(ImageFilter.GaussianBlur(6)).point(lambda v: int(v * 0.6)))
    bb = m.getbbox()
    card.paste(sg._gold_fill((bb[2] - bb[0], bb[3] - bb[1])), bb[:2], m.crop(bb))
    inner = [(cx + (r - 8) * math.cos(math.radians(a)), cy + (r - 8) * math.sin(math.radians(a)))
             for a in range(-90, 270, 60)]
    d = ImageDraw.Draw(card)
    d.line(inner + [inner[0]], fill=(150, 104, 30), width=2)
    txt = str(ovr)
    f = sg._fit(d, txt, ci.FONT_DISPLAY_BOLD, 50, 76)
    d.text((cx, cy + 2), txt, font=f, fill=(40, 26, 6), anchor="mm")


def build(card_row, fg_image, role: str) -> io.BytesIO:
    import card_full
    big = _background(card_row).convert("RGBA")
    # player on its own layer, faded out above the stats so its cut-off bottom edge never shows
    pl = Image.new("RGBA", big.size, (0, 0, 0, 0))
    card_full._draw_player(pl, card_row, fg_image)
    s = card_full.S
    ramp = Image.new("L", big.size, 255)
    rd = ImageDraw.Draw(ramp)
    for y in range(960 * s, big.size[1]):
        rd.line((0, y, big.size[0], y), fill=max(0, int(255 * (1 - (y - 960 * s) / (200 * s)))))
    from PIL import ImageChops
    pl.putalpha(ImageChops.multiply(pl.getchannel("A"), ramp))
    big.alpha_composite(pl)
    del pl
    card_full._v2_brand(big)
    card = big.resize((W, H), Image.LANCZOS)

    # dark fade at the bottom so the name, stats and edition line read well on any background
    fade = Image.new("L", (W, H), 0)
    fd = ImageDraw.Draw(fade)
    for y in range(760, H):
        fd.line((0, y, W, y), fill=int(225 * min(1.0, (y - 760) / 380) ** 1.3))
    card.paste((4, 8, 6, 255), (0, 0), fade)

    _tag(card, "SIGNATURE")
    _hex_ovr(card, ci._col(card_row, "ovr", ""))

    playername = str(ci._col(card_row, "playername", "") or ci._col(card_row, "displayname", ""))
    display = str(ci._col(card_row, "displayname", playername) or playername).strip().upper()
    sig = sg._load_signature(playername)
    if sig is not None:
        _gold_box_signature(card, sig)
    _silver_name(card, display)
    _glow_line(card, 200, 837, 1114)

    d = ImageDraw.Draw(card)
    left, right = ROLE_WORDS.get(role, role), _second_word(card_row, role)
    f = sg._font(ci.FONT_LABEL, 38)
    lw, rw = d.textlength(left, font=f), d.textlength(right, font=f)
    sg._gold_bar(card, 52, W / 2 - 36 - lw - 18, 1153, 14, fade_left=True)
    sg._gold_bar(card, W / 2 + 36 + rw + 18, W - 52, 1153, 14, fade_left=False)
    d.text((W / 2 - 36, 1153), left, font=f, fill=(255, 255, 255), anchor="rm")
    d.line((W / 2, 1133, W / 2, 1173), fill=sg.GOLD_BOT, width=4)
    d.text((W / 2 + 36, 1153), right, font=f, fill=(255, 255, 255), anchor="lm")

    try:
        rows = card_stat_rows(card_row)[:6]
    except Exception:
        rows = []
    f_num, f_lab = sg._font(ci.FONT_DISPLAY_BOLD, 66), sg._font(ci.FONT_LABEL, 40)
    for i, (label, value) in enumerate(rows):
        x, y = (250, 518, 786)[i % 3], 1222 + (i // 3) * 72
        sg._gold_text(card, (x - 6, y), str(value), f_num, anchor="rm")
        d.text((x + 6, y), str(label), font=f_lab, fill=(255, 255, 255), anchor="lm")

    _glow_line(card, 340, 697, 1340, width=2)
    sg._gold_text(card, (W / 2, 1390), sg.EDITION_TEXT, sg._font(ci.FONT_LABEL, 32))
    sg._laurel_sprig(card, 268, 1392, flip=True)
    sg._laurel_sprig(card, W - 268, 1392)

    style = str(ci._col(card_row, "border_style", "") or "").lower()
    if style in BORDER and not ci._col(card_row, "card_shape", None):
        ImageDraw.Draw(card).rounded_rectangle((10, 10, W - 11, H - 11), radius=24, outline=BORDER[style], width=5)

    m = Image.new("L", (W * 2, H * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, W * 2 - 1, H * 2 - 1), radius=card_full.RADIUS * 2, fill=255)
    card.putalpha(m.resize((W, H), Image.LANCZOS))
    buf = io.BytesIO()
    card.save(buf, format="PNG")
    buf.seek(0)
    return buf
