"""TOTY card design (theme "toty"): royal blue + polished gold, straight rectangle.

Entry point: build(card_row, fg_image, role) -> io.BytesIO (PNG, 1037 x 1517).
Called from card_style2 / card_full for every card whose s2_theme is "toty".

Look: the card's own background full-bleed (set with /cardstats background:..., /cardbg or the event
background; a card with none uses the classic template background, and a built-in blue + gold
backdrop if even that is missing), the player cutout fading into a dark navy foot, a dark glass
stats panel with a gold edge (it blurs and darkens what is behind it, so any text baked into the
background never shows through the numbers), gold name / numbers, OVR in a gold hexagon, a gold
double border. Static layers are built once per process; only the player and the text change.
"""
from __future__ import annotations

import io
import math
import random
import threading

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

import card_image as ci
import card_winter as cw
from card_narratives import ROLE_CARD_WORD

W, H = ci.CANVAS_W, ci.CANVAS_H            # 1037 x 1517
NAVY = (5, 12, 40)
GOLD = (236, 190, 86)
GOLD_HI = (255, 236, 168)
GOLD_MID = (240, 198, 96)
GOLD_DK = (168, 118, 36)
PALE = (214, 226, 250)                     # small labels
PANEL = (52, 1112, W - 52, H - 52)
PANEL_R = 26
FOOT_FROM = 960                            # the dark foot starts here and gets darker towards the bottom
FOOT_ALPHA = 175
HEX_R = 78                                 # OVR hexagon radius

TAG_TEXT = "TOTY"
TAG_SUB = "TEAM OF THE YEAR"

_LOCK = threading.Lock()
_STATIC: dict = {}


# ── small helpers ────────────────────────────────────────────────────────────
def _gold_gradient(size, top=(255, 242, 190), mid=(250, 214, 112), bot=(226, 172, 66)):
    w, h = size
    col = Image.new("RGB", (1, max(2, h)))
    for y in range(col.height):
        t = y / (col.height - 1)
        if t < 0.45:
            a, b, k = top, mid, t / 0.45
        else:
            a, b, k = mid, bot, (t - 0.45) / 0.55
        col.putpixel((0, y), tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3)))
    return col.resize((max(1, w), max(2, h)), Image.BILINEAR).convert("RGBA")


def _gold_text(comp, xy, text, fnt, anchor="mm", stroke=3, glow=9, glow_alpha=0.65):
    """Text filled with a gold gradient, a dark outline and a soft gold glow."""
    d0 = ImageDraw.Draw(comp)
    x0, y0, x1, y1 = (int(v) for v in d0.textbbox(xy, text, font=fnt, anchor=anchor, stroke_width=stroke))
    pad = glow * 3 + 6
    ox, oy = x0 - pad, y0 - pad
    w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text((xy[0] - ox, xy[1] - oy), text, font=fnt, fill=255, anchor=anchor)
    halo = Image.new("RGBA", (w, h), GOLD + (0,))
    halo.putalpha(mask.filter(ImageFilter.GaussianBlur(glow)).point(lambda v: int(v * glow_alpha)))
    cw._paste(comp, halo, (ox, oy))
    if stroke:
        edge = mask.filter(ImageFilter.MaxFilter(2 * stroke + 1))
        dark = Image.new("RGBA", (w, h), NAVY + (0,))
        dark.putalpha(edge.point(lambda v: int(v * 0.95)))
        cw._paste(comp, dark, (ox, oy))
    fill = _gold_gradient((w, h))
    fill.putalpha(mask)
    cw._paste(comp, fill, (ox, oy))


def _hex_points(cx, cy, r):
    return [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a)))
            for a in (-90, -30, 30, 90, 150, 210)]


def _radial(size, center, radius, color, power=2.0):
    return cw._radial(size, center, radius, color, power)


# ── static layers ────────────────────────────────────────────────────────────
def _fallback_bg() -> Image.Image:
    """Built-in blue + gold backdrop (only when the card has no background at all)."""
    g = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / (H - 1)
        if t < 0.55:
            a, b, k = (6, 16, 62), (14, 52, 140), t / 0.55
        else:
            a, b, k = (14, 52, 140), (4, 10, 36), (t - 0.55) / 0.45
        g.putpixel((0, y), tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3)))
    bg = g.resize((W, H)).convert("RGBA")
    rnd = random.Random(21)
    bg.alpha_composite(_radial((W, H), (360, 470), 640, (70, 130, 255), 1.7))
    bg.alpha_composite(_radial((W, H), (360, 470), 280, (170, 210, 255), 2.2))
    arcs = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ad = ImageDraw.Draw(arcs)
    for i in range(9):                                       # gold orbit rings around the glow
        r = 190 + i * 62
        ad.ellipse((360 - r, 470 - r * 0.78, 360 + r, 470 + r * 0.78), outline=GOLD + (rnd.randint(90, 190),),
                   width=rnd.choice([2, 3, 5]))
    arcs = arcs.rotate(-18, center=(360, 470), resample=Image.BICUBIC)
    bg.alpha_composite(arcs.filter(ImageFilter.GaussianBlur(5)))
    bg.alpha_composite(arcs)
    dust = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dust)
    for _ in range(170):
        x, y = rnd.uniform(0, W), rnd.uniform(0, H * 0.78)
        r = rnd.choice([1.2, 1.8, 2.6, 3.4])
        dd.ellipse((x - r, y - r, x + r, y + r), fill=GOLD_HI + (rnd.randint(110, 230),))
    bg.alpha_composite(dust.filter(ImageFilter.GaussianBlur(0.8)))
    return bg


def _build_static() -> dict:
    x0, y0, x1, y1 = PANEL
    pw, ph = x1 - x0, y1 - y0

    foot = Image.new("L", (1, H - FOOT_FROM))
    for y in range(foot.height):
        t = y / (foot.height - 1)
        foot.putpixel((0, y), int(FOOT_ALPHA * t ** 1.3))
    foot_l = Image.new("RGBA", (W, H), NAVY + (0,))
    foot_a = Image.new("L", (W, H), 0)
    foot_a.paste(foot.resize((W, foot.height)), (0, FOOT_FROM))
    foot_l.putalpha(foot_a)

    vig = _radial((W, H), (W // 2, H // 2), 1050, (0, 0, 0), 1.0).getchannel("A")
    vig_l = Image.new("RGBA", (W, H), NAVY + (0,))
    vig_l.putalpha(vig.point(lambda v: int((255 - v) * 0.40)))

    pmask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(pmask).rounded_rectangle((0, 0, pw - 1, ph - 1), PANEL_R, fill=255)
    shine = Image.new("L", (pw, ph), 0)
    sd = ImageDraw.Draw(shine)
    for y in range(ph):
        sd.line([(0, y), (pw, y)], fill=int(46 * (1 - y / ph) ** 2.2))
    shine_l = Image.new("RGBA", (pw, ph), (255, 244, 214, 0))
    shine_l.putalpha(shine)

    edge = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ed = ImageDraw.Draw(edge)
    ed.rounded_rectangle(PANEL, PANEL_R, outline=GOLD + (235,), width=3)
    ed.rounded_rectangle((x0 + 9, y0 + 9, x1 - 9, y1 - 9), PANEL_R - 8, outline=GOLD + (80,), width=1)
    ed.line([(x0 + 70, y0 + 1), (x1 - 70, y0 + 1)], fill=GOLD_HI + (255,), width=4)
    edge_glow = edge.filter(ImageFilter.GaussianBlur(7))

    frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rectangle((13, 13, W - 14, H - 14), outline=GOLD + (255,), width=4)
    fd.rectangle((26, 26, W - 27, H - 27), outline=GOLD + (130,), width=1)
    for cx, cy, sx, sy in ((13, 13, 1, 1), (W - 14, 13, -1, 1), (13, H - 14, 1, -1), (W - 14, H - 14, -1, -1)):
        fd.line([(cx, cy + sy * 46), (cx, cy), (cx + sx * 46, cy)], fill=GOLD_HI + (255,), width=6)
    frame_glow = frame.filter(ImageFilter.GaussianBlur(5))

    noise = Image.effect_noise((W, H), 26).convert("RGBA")
    noise.putalpha(14)

    return {"foot": foot_l, "vig": vig_l, "pmask": pmask, "shine": shine_l, "edge": edge,
            "edge_glow": edge_glow, "frame": frame, "frame_glow": frame_glow, "noise": noise}


def _static() -> dict:
    if not _STATIC:
        with _LOCK:
            if not _STATIC:
                _STATIC.update(_build_static())
    return _STATIC


_FALLBACK: list = []


def _background(card_row) -> Image.Image:
    """The card's own background; else the classic template background; else the built-in backdrop."""
    try:
        import card_full as cf
        img = cf._card_bg(card_row)
        if img is None:
            name = ci._col(card_row, "background")
            img = cf._bg_image(name) if name else None
        if img is not None:
            return img.convert("RGBA").copy()
    except Exception as e:
        print(f"[card_toty] background skipped ({type(e).__name__}: {e})")
    if not _FALLBACK:
        _FALLBACK.append(_fallback_bg())
    return _FALLBACK[0].copy()


def _player_look(player):
    x = ImageEnhance.Color(player.convert("RGB")).enhance(1.10)
    return ImageEnhance.Contrast(x).enhance(1.06)


# ── the card ─────────────────────────────────────────────────────────────────
def build(card_row, fg_image, role) -> io.BytesIO:
    st = _static()
    comp = _background(card_row)
    if comp.size != (W, H):
        comp = cw._cover(comp, W, H).convert("RGBA")
    ovr = str(int(card_row["ovr"] or 0))
    bat, bowl = int(card_row["bat"] or 0), int(card_row["bowl"] or 0)

    # player: natural colours, fading into the dark foot (his legs end up behind the glass panel)
    if fg_image is not None:
        try:
            player, pos = cw._place_player(card_row, fg_image)
            pad = 40
            padded = Image.new("RGBA", (player.width + 2 * pad, player.height + 2 * pad), (0, 0, 0, 0))
            padded.paste(player, (pad, pad))
            player, pos = padded, (pos[0] - pad, pos[1] - pad)
            a = player.getchannel("A")
            fade = Image.new("L", player.size, 255)
            fd = ImageDraw.Draw(fade)
            f0 = cw.PLAYER_BOTTOM - 330 - pos[1]
            f1 = cw.PLAYER_BOTTOM - 50 - pos[1]
            for y in range(max(0, f0), player.height):
                t = min(1.0, (y - f0) / max(1, f1 - f0))
                fd.line([(0, y), (player.width, y)], fill=int(255 * (1 - t) ** 1.4))
            graded = _player_look(player).convert("RGBA")
            graded.putalpha(ImageChops.multiply(a, fade))
            cw._paste(comp, graded, pos)
        except Exception as e:
            print(f"[card_toty] player skipped ({type(e).__name__}: {e})")

    comp.alpha_composite(st["foot"])
    comp.alpha_composite(st["vig"])

    # dark glass panel: blur + darken what is behind it (hides any text baked into the background)
    x0, y0, x1, y1 = PANEL
    region = comp.crop(PANEL).filter(ImageFilter.GaussianBlur(24))
    region.alpha_composite(Image.new("RGBA", region.size, (5, 12, 46, 185)))
    region.alpha_composite(st["shine"])
    comp.paste(region, (x0, y0), st["pmask"])
    comp.alpha_composite(st["edge_glow"])
    comp.alpha_composite(st["edge"])

    # name + role line
    d = ImageDraw.Draw(comp)
    cx = W // 2
    name = str(card_row["displayname"] or "").strip().upper()
    if name:
        _gold_text(comp, (cx, y0 + 64), name, cw._fit(d, name, "cinzel.ttf", 66, x1 - x0 - 100), stroke=2, glow=8)
    role_word = ROLE_CARD_WORD.get(str(role or "").upper(), str(role or "").upper())
    country = str(ci._col(card_row, "country", "") or "").strip().upper()
    sub = "  ·  ".join(x for x in (role_word, country) if x)
    d = ImageDraw.Draw(comp)
    if sub:
        d.text((cx, y0 + 120), sub, font=cw._fit(d, sub, ci.FONT_LABEL, 28, x1 - x0 - 120),
               fill=PALE + (255,), anchor="mm")
    d.line([(x0 + 90, y0 + 152), (cx - 40, y0 + 152)], fill=GOLD + (170,), width=2)
    d.line([(cx + 40, y0 + 152), (x1 - 90, y0 + 152)], fill=GOLD + (170,), width=2)
    d.polygon(_hex_points(cx, y0 + 152, 7), fill=GOLD + (255,))

    # stats: the higher side first (batter: BATTING left), OVR in a gold hexagon in the middle
    role_u = str(role or "").upper()
    if role_u in ("BOWL", "LBOWL", "RBOWL"):
        is_batter = False
    elif role_u in ("BAT", "WK"):
        is_batter = True
    else:
        is_batter = bat >= bowl
    left = ("BATTING", str(bat)) if is_batter else ("BOWLING", str(bowl))
    right = ("BOWLING", str(bowl)) if is_batter else ("BATTING", str(bat))
    sy = y0 + 250
    cols = [x0 + (x1 - x0) * f for f in (1 / 6, 3 / 6, 5 / 6)]
    num_f, lab_f = cw._font(ci.FONT_DISPLAY_BOLD, 100), cw._font(ci.FONT_LABEL, 29)
    for (lab, val), c in ((left, cols[0]), (right, cols[2])):
        _gold_text(comp, (c, sy), val, num_f, stroke=3, glow=10)
        ImageDraw.Draw(comp).text((c, sy + 82), lab, font=lab_f, fill=PALE + (255,), anchor="mm")

    # OVR hexagon
    hx, hy = cols[1], sy - 14
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(glow).polygon(_hex_points(hx, hy, HEX_R + 6), fill=GOLD + (170,))
    comp.alpha_composite(glow.filter(ImageFilter.GaussianBlur(12)))
    del glow
    d = ImageDraw.Draw(comp)
    d.polygon(_hex_points(hx, hy, HEX_R), fill=(8, 18, 58, 255), outline=GOLD + (255,), width=5)
    d.polygon(_hex_points(hx, hy, HEX_R - 13), outline=GOLD + (120,), width=2)
    ovr_f = cw._font(ci.FONT_DISPLAY_BOLD, 92 if len(ovr) < 3 else 74)
    ImageDraw.Draw(comp).text((hx, hy + 2), ovr, font=ovr_f, fill=(255, 255, 255, 255), anchor="mm")
    ImageDraw.Draw(comp).text((hx, sy + 82), "OVR", font=lab_f, fill=PALE + (255,), anchor="mm")

    # flag, right of the hexagon
    try:
        flag = ci._load_country_logo(ci._col(card_row, "country"))
        if flag is not None:
            ci._draw_logo(comp, flag, (int(hx + HEX_R + 62), int(hy)), 0, 0, 100, box=64)
    except Exception as e:
        print(f"[card_toty] flag skipped ({type(e).__name__}: {e})")

    # top: brand (left), TOTY tag (right), playstyle badges
    _top(comp, card_row)

    comp.alpha_composite(st["frame_glow"])
    comp.alpha_composite(st["frame"])
    comp.alpha_composite(st["noise"])

    buf = io.BytesIO()
    comp.convert("RGB").save(buf, format="PNG")
    buf.seek(0)
    return buf


def _top(comp, card_row):
    import card_full as cf
    x, y, size = 56, 52, 96
    try:
        lg = cf._brand_logo()
        if lg is not None:
            halo = Image.new("RGBA", comp.size, (0, 0, 0, 0))
            ImageDraw.Draw(halo).ellipse((x - 8, y - 8, x + size + 8, y + size + 8), fill=GOLD + (150,))
            comp.alpha_composite(halo.filter(ImageFilter.GaussianBlur(10)))
            del halo
            ImageDraw.Draw(comp).ellipse((x - 4, y - 4, x + size + 4, y + size + 4), outline=GOLD_HI + (255,), width=3)
            comp.alpha_composite(lg.resize((size, size), Image.LANCZOS), (x, y))
        d = ImageDraw.Draw(comp)
        tx = x + size + 16
        d.text((tx, y + 36), "RUSH", font=cw._font(ci.FONT_DISPLAY_BOLD, 40), fill=(255, 255, 255, 255), anchor="lm")
        d.text((tx, y + 72), "CRICKET", font=cw._font(ci.FONT_LABEL, 26), fill=GOLD_HI + (255,), anchor="lm")
    except Exception as e:
        print(f"[card_toty] brand skipped ({type(e).__name__}: {e})")

    _gold_text(comp, (W - 62, 84), TAG_TEXT, cw._font("cinzel.ttf", 58), anchor="rm", stroke=2, glow=8)
    ImageDraw.Draw(comp).text((W - 62, 128), TAG_SUB, font=cw._font(ci.FONT_LABEL, 22),
                              fill=GOLD_HI + (255,), anchor="rm")

    for slot, cxy in ((1, (x + size // 2, y + size + 80)), (2, (W - 62 - 52, 232))):
        try:
            badge = ci._load_playstyle_badge(card_row, slot)
            if badge is None:
                continue
            glow = Image.new("RGBA", comp.size, (0, 0, 0, 0))
            ImageDraw.Draw(glow).ellipse((cxy[0] - 52, cxy[1] - 52, cxy[0] + 52, cxy[1] + 52), fill=GOLD + (95,))
            comp.alpha_composite(glow.filter(ImageFilter.GaussianBlur(16)))
            del glow
            ci._draw_logo(comp, badge, cxy, 0, 0, 100, box=104)
        except Exception as e:
            print(f"[card_toty] badge {slot} skipped ({type(e).__name__}: {e})")
