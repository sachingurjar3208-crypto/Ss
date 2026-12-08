"""TOTY 2 card design (theme "toty2"): the swirl-and-gold "Team of the Year" look, on the normal straight rectangle.

Entry point: build(card_row, fg_image, role) -> io.BytesIO (PNG, 1037 x 1517).
Called from card_style2 / card_full for every card whose s2_theme is "toty2".

Look (modelled on the FC TOTY card):
  * YOUR background (/cardmaker background, /cardbg, event bg) is the base of the card. Only a card that has
    no background at all gets the built-in navy / blue swirl with gold orbit rings
  * big gold OVR + role in the top-left corner (NO playstyle badges anywhere)
  * the player is large; ONLY the player's lower part blurs and fades out (the background is never blurred)
  * name in bold gold, a thin gold line, then ONE row of the card's 6 stats (label above the number)
  * small icon row at the bottom: country flag, role icon, Rush Cricket logo
  * the same gold rectangle border every other card uses

Bottom panel (behind name + stats) follows the card's panel look (/editcard panelstyle, /cardbg glass):
  Normal / Auto  soft dark navy foot            Clear        no foot at all, the background shows as it is
  Transparent    light dark tint, photo shows   Glass        the background behind the stats is frosted

Switches at the top:
  USE_CARD_BG (True)  False = always the built-in swirl, even when the card has a background
  SHOW_ICON_ROW       False = no icon row at the bottom
  BLUR_FROM / BLUR_TO / BLUR_RADIUS   where and how strongly the bottom of the player blurs
Static layers (background, frame, foot) are built once per process; only the player and the text change.
"""
from __future__ import annotations

import io
import math
import random
import threading

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

import card_image as ci
import card_winter as cw
from card_stats import card_stat_rows

W, H = ci.CANVAS_W, ci.CANVAS_H            # 1037 x 1517
NAVY = (4, 10, 38)
GOLD = (236, 190, 86)
GOLD_HI = (255, 236, 168)
GOLD_DK = (168, 118, 36)
PALE = (255, 244, 214)                     # stat numbers
FONT_NAME = ci.FONT_NAME                   # Montserrat-style bold (name)
FONT_NUM = ci.FONT_LABEL                   # condensed bold (OVR, role, stats)

USE_CARD_BG = True                         # the card's own background first; the swirl only when it has none
SHOW_ICON_ROW = True                       # flag + role icon + logo row at the bottom

# player placement (canvas px)
PLAYER_HEAD_Y = 205                        # top of the head
PLAYER_BOTTOM = 1150                       # feet / cut-off line before the fade
PLAYER_MAX_W = 1040
PLAYER_X_SHIFT = 18                        # nudge to the right, like the reference

# the bottom of the PLAYER gets blurred and fades out (the background is never blurred)
BLUR_FROM, BLUR_TO, BLUR_RADIUS = 760, 1110, 20
FADE_FROM, FADE_TO = 800, 1130             # player alpha goes 100% -> 0%
FOOT_FROM = 880                            # the dark foot gradient starts here
FOOT_ALPHA = {"normal": 150, "tint": 95, "glass": 70, "clear": 0}      # darkness of the foot per panel look
GLASS_FROM, GLASS_BLUR = 1010, 18          # "glass": the background below this line is frosted

# text layout (canvas px)
OVR_XY, OVR_SIZE = (150, 205), 214
ROLE_XY, ROLE_SIZE = (150, 318), 62
NAME_Y, NAME_SIZE, NAME_MAX_W = 1078, 108, 900
LINE_Y = 1146
STAT_LAB_Y, STAT_NUM_Y = 1206, 1272
STAT_LAB_SIZE, STAT_NUM_SIZE = 34, 92
ICON_Y, ICON_BOX = 1395, 86

_LOCK = threading.Lock()
_STATIC: dict = {}


# ── helpers ──────────────────────────────────────────────────────────────────
def _gold_gradient(size, top=(255, 244, 196), mid=(246, 204, 104), bot=(204, 150, 54)):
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


def _gold_text(comp, xy, text, fnt, anchor="mm", stroke=3, glow=8, glow_alpha=0.55, fill=None):
    """Text with a gold-gradient fill (or a flat `fill`), a dark outline and a soft gold glow."""
    d0 = ImageDraw.Draw(comp)
    x0, y0, x1, y1 = (int(v) for v in d0.textbbox(xy, text, font=fnt, anchor=anchor, stroke_width=stroke))
    pad = glow * 3 + 6
    ox, oy = x0 - pad, y0 - pad
    w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text((xy[0] - ox, xy[1] - oy), text, font=fnt, fill=255, anchor=anchor)
    if glow:
        halo = Image.new("RGBA", (w, h), GOLD + (0,))
        halo.putalpha(mask.filter(ImageFilter.GaussianBlur(glow)).point(lambda v: int(v * glow_alpha)))
        cw._paste(comp, halo, (ox, oy))
    if stroke:
        edge = mask.filter(ImageFilter.MaxFilter(2 * stroke + 1))
        dark = Image.new("RGBA", (w, h), NAVY + (0,))
        dark.putalpha(edge.point(lambda v: int(v * 0.9)))
        cw._paste(comp, dark, (ox, oy))
    body = Image.new("RGBA", (w, h), tuple(fill) + (255,)) if fill else _gold_gradient((w, h))
    body.putalpha(mask)
    cw._paste(comp, body, (ox, oy))


def _lerp3(stops, t):
    """Piece-wise colour ramp: stops = [(pos, (r, g, b)), ...] (pos ascending); t is a numpy array."""
    out = np.zeros(t.shape + (3,), dtype=np.float32)
    for c in range(3):
        out[..., c] = np.interp(t, [p for p, _ in stops], [col[c] for _, col in stops])
    return out


# ── static layers ────────────────────────────────────────────────────────────
def _swirl_bg() -> Image.Image:
    """Navy -> royal blue vortex with gold orbit rings and a bright core behind the player's head."""
    cx, cy = 560, 500
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    dx, dy = xx - cx, yy - cy

    # base glow
    r = np.hypot(dx, dy * 0.92) / 760.0
    col = _lerp3([(0.0, (160, 205, 255)), (0.14, (64, 120, 232)), (0.40, (16, 46, 140)),
                  (0.78, (7, 18, 70)), (1.20, (3, 6, 26))], r)

    # tilted elliptical coordinates -> spiral light bands
    a = math.radians(-24)
    u = dx * math.cos(a) - dy * math.sin(a)
    v = dx * math.sin(a) + dy * math.cos(a)
    rho = np.hypot(u, v / 0.62)
    phi = np.arctan2(v / 0.62, u)
    s = rho / 118.0 + phi / (2 * math.pi) * 1.0
    frac = s - np.floor(s)
    fall = np.clip(1.0 - rho / 1250.0, 0, 1) ** 0.9
    soft = np.exp(-((frac - 0.5) / 0.20) ** 2) * fall                 # wide soft blue-white bands
    col += soft[..., None] * np.array([30, 66, 124], np.float32) * 0.95
    thin = np.exp(-((frac - 0.5) / 0.022) ** 2) * fall                # thin bright rim of each band
    col += thin[..., None] * np.array([150, 190, 255], np.float32) * 0.34

    # gold orbit rings (a second, slightly different spiral so they do not line up with the blue bands)
    s2 = rho / 96.0 + phi / (2 * math.pi) * 1.5 + 0.18
    f2 = s2 - np.floor(s2)
    gold_line = np.exp(-((f2 - 0.5) / 0.026) ** 2) * np.clip(1.25 - rho / 1000.0, 0, 1)
    rnd = np.random.RandomState(5)
    gold_line *= (0.45 + 0.55 * (np.sin(phi * 3 + rho / 140.0) * 0.5 + 0.5))     # rings fade in and out
    gold = np.array(GOLD, np.float32)
    gold = gold * 0.78 + np.array(GOLD_HI, np.float32) * 0.22
    col = col * (1 - gold_line[..., None] * 0.95) + gold * gold_line[..., None] * 0.95
    gold_halo = np.array(Image.fromarray(np.uint8(np.clip(gold_line * 255, 0, 255))).filter(
        ImageFilter.GaussianBlur(7)), np.float32) / 255.0
    col += gold_halo[..., None] * np.array([110, 76, 18], np.float32)

    bg = Image.fromarray(np.uint8(np.clip(col, 0, 255)), "RGB").convert("RGBA")

    # dust / stars
    dust = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dust)
    rr = random.Random(11)
    for _ in range(230):
        x, y = rr.uniform(0, W), rr.uniform(0, H * 0.82)
        rad = rr.choice([1.0, 1.4, 1.9, 2.6])
        c = GOLD_HI if rr.random() < 0.65 else (190, 220, 255)
        dd.ellipse((x - rad, y - rad, x + rad, y + rad), fill=c + (rr.randint(90, 220),))
    bg.alpha_composite(dust.filter(ImageFilter.GaussianBlur(0.7)))

    # dark corners
    vig = Image.fromarray(np.uint8(np.clip((np.hypot((xx - W / 2) / (W / 2), (yy - H * 0.45) / (H * 0.62)) - 0.55)
                                           * 150, 0, 150)), "L")
    vl = Image.new("RGBA", (W, H), NAVY + (0,))
    vl.putalpha(vig.filter(ImageFilter.GaussianBlur(40)))
    bg.alpha_composite(vl)
    return bg


def _build_static() -> dict:
    foot_h = H - FOOT_FROM
    ramp = Image.new("L", (1, foot_h))
    for y in range(foot_h):
        t = y / (foot_h - 1)
        ramp.putpixel((0, y), int(255 * min(1.0, t * 1.5) ** 1.2))
    foot_mask = Image.new("L", (W, H), 0)
    foot_mask.paste(ramp.resize((W, foot_h)), (0, FOOT_FROM))

    # the same rectangle border as TOTY / every other rectangle card
    frame = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    fd = ImageDraw.Draw(frame)
    fd.rectangle((13, 13, W - 14, H - 14), outline=GOLD + (255,), width=4)
    fd.rectangle((26, 26, W - 27, H - 27), outline=GOLD + (130,), width=1)
    for cx, cy, sx, sy in ((13, 13, 1, 1), (W - 14, 13, -1, 1), (13, H - 14, 1, -1), (W - 14, H - 14, -1, -1)):
        fd.line([(cx, cy + sy * 46), (cx, cy), (cx + sx * 46, cy)], fill=GOLD_HI + (255,), width=6)
    frame_glow = frame.filter(ImageFilter.GaussianBlur(5))

    # blur strength ramp for the bottom of the PLAYER
    bm = Image.new("L", (1, H), 0)
    for y in range(BLUR_FROM, H):
        t = min(1.0, (y - BLUR_FROM) / max(1, BLUR_TO - BLUR_FROM))
        bm.putpixel((0, y), int(255 * t * t * (3 - 2 * t)))
    blur_mask = bm.resize((W, H))

    # soft top edge of the frosted-glass area
    gm = Image.new("L", (1, H), 0)
    for y in range(GLASS_FROM - 60, H):
        gm.putpixel((0, y), int(255 * min(1.0, (y - (GLASS_FROM - 60)) / 60.0)))
    glass_mask = gm.resize((W, H))

    noise = Image.effect_noise((W, H), 24).convert("RGBA")
    noise.putalpha(12)
    return {"foot_mask": foot_mask, "foot": {}, "frame": frame, "frame_glow": frame_glow,
            "blur_mask": blur_mask, "glass_mask": glass_mask, "noise": noise}


def _foot(st, look):
    """Navy gradient over the bottom of the card, as dark as the panel look wants (cached per look)."""
    if look not in st["foot"]:
        k = FOOT_ALPHA.get(look, FOOT_ALPHA["normal"])
        layer = Image.new("RGBA", (W, H), NAVY + (0,))
        layer.putalpha(st["foot_mask"].point(lambda v, k=k: v * k // 255))
        st["foot"][look] = layer
    return st["foot"][look]


def _static() -> dict:
    if not _STATIC:
        with _LOCK:
            if not _STATIC:
                _STATIC.update(_build_static())
    return _STATIC


# ── background / player ──────────────────────────────────────────────────────
def _background(card_row, st) -> Image.Image:
    """The card's own background (own_bg / event bg / s2_bg / template); the swirl only when it has none."""
    if USE_CARD_BG:
        try:
            import card_full as cf
            img = cf._card_bg(card_row)
            if img is None:
                name = ci._col(card_row, "background")
                img = cf._bg_image(name) if name else None
            if img is not None:
                img = img.convert("RGBA").copy()
                return img if img.size == (W, H) else cw._cover(img, W, H).convert("RGBA")
        except Exception as e:
            print(f"[card_toty2] background skipped ({type(e).__name__}: {e})")
    if "bg" not in st:
        st["bg"] = _swirl_bg()
    return st["bg"].copy()


def _panel_look(card_row) -> str:
    """normal / tint / glass / clear, from /editcard panelstyle, else /cardbg glass or the event's glass flag."""
    mode = str(ci._col(card_row, "panel_mode", "") or "").strip().lower()
    if mode in ("normal", "tint", "glass", "clear"):
        return mode
    try:
        import card_full as cf
        if ci._col(card_row, "own_bg"):
            return "glass" if ci._col(card_row, "own_glass", 0) else "normal"
        if (cf._event(card_row) or {}).get("panel_glass"):
            return "glass"
    except Exception:
        pass
    return "normal"


def _blur_player(layer, st, radius):
    """Gaussian blur of an RGBA layer that does not darken the edges (colour is blurred premultiplied)."""
    a = np.asarray(layer, np.float32)
    al = a[..., 3:4] / 255.0
    pm = Image.fromarray(np.uint8(np.clip(np.dstack([a[..., :3] * al, a[..., 3:4]]), 0, 255)), "RGBA")
    b = np.asarray(pm.filter(ImageFilter.GaussianBlur(radius)), np.float32)
    ba = b[..., 3:4] / 255.0
    rgb = np.where(ba > 0.002, b[..., :3] / np.maximum(ba, 0.002), 0)
    return Image.fromarray(np.uint8(np.clip(np.dstack([rgb, b[..., 3:4]]), 0, 255)), "RGBA")


def _place_player(card_row, fg):
    """Trim, scale and position the cutout (same logic as the other themes; /foregroundfix still applies)."""
    import card_full as cf
    try:
        import card_style2 as c2
        fg = c2._trim_foreground(fg.convert("RGBA"))
    except Exception:
        fg = fg.convert("RGBA")
    fdx = int(ci._col(card_row, "full_dx", 0) or 0)
    fdy = int(ci._col(card_row, "full_dy", 0) or 0)
    fsc = int(ci._col(card_row, "full_scale", 100) or 100)
    info = None
    try:
        info = cf._head_info(fg)
    except Exception:
        pass
    head_top = info[0] if info and fg.height - info[0] > fg.height * 0.3 else 0
    k = (PLAYER_BOTTOM - PLAYER_HEAD_Y) / max(1, fg.height - head_top)
    k = min(k, PLAYER_MAX_W / fg.width) * fsc / 100
    p = fg.resize((max(1, int(fg.width * k)), max(1, int(fg.height * k))), Image.LANCZOS)
    hx = None
    try:
        hx = cf._player_center_x(p)
    except Exception:
        pass
    if hx is None:
        hx = p.width / 2
    return p, (int(W / 2 - hx) + PLAYER_X_SHIFT + fdx, PLAYER_BOTTOM - p.height + fdy)


def _player_look(player):
    x = ImageEnhance.Color(player.convert("RGB")).enhance(1.08)
    return ImageEnhance.Contrast(x).enhance(1.05)


# ── the card ─────────────────────────────────────────────────────────────────
def _display_name(card_row) -> str:
    n = str(card_row["displayname"] or "").strip()
    return n.title() if n and n == n.lower() else n          # "mbappe" -> "Mbappe"; "MS DHONI" stays as typed


def build(card_row, fg_image, role) -> io.BytesIO:
    st = _static()
    comp = _background(card_row, st)
    ovr = str(int(card_row["ovr"] or 0))

    look = _panel_look(card_row)
    if look == "glass":                      # frosted glass: only the background behind the stats is blurred
        comp = Image.composite(comp.filter(ImageFilter.GaussianBlur(GLASS_BLUR)), comp, st["glass_mask"])

    # player: natural colours; his lower part fades out and is blurred (on its own layer, never the background)
    if fg_image is not None:
        try:
            player, pos = _place_player(card_row, fg_image)
            pad = 40
            padded = Image.new("RGBA", (player.width + 2 * pad, player.height + 2 * pad), (0, 0, 0, 0))
            padded.paste(player, (pad, pad))
            player, pos = padded, (pos[0] - pad, pos[1] - pad)
            a = player.getchannel("A")
            fade = Image.new("L", player.size, 255)
            fd = ImageDraw.Draw(fade)
            f0, f1 = FADE_FROM - pos[1], FADE_TO - pos[1]
            for y in range(max(0, f0), player.height):
                t = min(1.0, (y - f0) / max(1, f1 - f0))
                fd.line([(0, y), (player.width, y)], fill=int(255 * (1 - t) ** 1.35))
            graded = _player_look(player).convert("RGBA")
            graded.putalpha(ImageChops.multiply(a, fade))
            layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            cw._paste(layer, graded, pos)
            layer = Image.composite(_blur_player(layer, st, BLUR_RADIUS), layer, st["blur_mask"])
            comp.alpha_composite(layer)
        except Exception as e:
            print(f"[card_toty2] player skipped ({type(e).__name__}: {e})")

    comp.alpha_composite(_foot(st, look))

    d = ImageDraw.Draw(comp)
    cx = W // 2

    # top-left: big OVR + role word (no playstyle badges)
    role_u = str(role or ci._col(card_row, "role") or "").upper()
    role_txt = {"LBOWL": "BOWL", "RBOWL": "BOWL"}.get(role_u, role_u)
    ovr_f = cw._font(FONT_NUM, OVR_SIZE if len(ovr) < 3 else OVR_SIZE - 40)
    _gold_text(comp, OVR_XY, ovr, ovr_f, stroke=4, glow=12, glow_alpha=0.6)
    if role_txt:
        _gold_text(comp, ROLE_XY, role_txt, cw._font(FONT_NUM, ROLE_SIZE), stroke=3, glow=6, glow_alpha=0.5)
        ImageDraw.Draw(comp).line([(ROLE_XY[0] - 44, ROLE_XY[1] + 52), (ROLE_XY[0] + 44, ROLE_XY[1] + 52)],
                                  fill=GOLD + (210,), width=2)

    # name + thin gold line
    name = _display_name(card_row)
    if name:
        nf = cw._fit(d, name, FONT_NAME, NAME_SIZE, NAME_MAX_W)
        _gold_text(comp, (cx, NAME_Y), name, nf, stroke=3, glow=10, glow_alpha=0.5)
    d = ImageDraw.Draw(comp)
    for a_, b_ in ((150, cx - 22), (cx + 22, W - 150)):
        d.line([(a_, LINE_Y), (b_, LINE_Y)], fill=GOLD + (170,), width=2)
    d.polygon([(cx, LINE_Y - 8), (cx + 8, LINE_Y), (cx, LINE_Y + 8), (cx - 8, LINE_Y)], fill=GOLD_HI + (255,))

    # the card's 6 stats in one row: label above, number below
    rows = card_stat_rows(card_row)[:6]
    n = max(1, len(rows))
    x_a, x_b = 118, W - 118
    lab_f, num_f = cw._font(FONT_NUM, STAT_LAB_SIZE), cw._font(FONT_NUM, STAT_NUM_SIZE)
    for i, (label, value) in enumerate(rows):
        x = x_a + (x_b - x_a) * (i + 0.5) / n
        d = ImageDraw.Draw(comp)
        d.text((x, STAT_LAB_Y), str(label), font=lab_f, fill=GOLD + (255,), anchor="mm")
        _gold_text(comp, (x, STAT_NUM_Y), str(value), num_f, stroke=3, glow=7, glow_alpha=0.35, fill=PALE)

    if SHOW_ICON_ROW:
        _icon_row(comp, card_row, role)

    comp.alpha_composite(st["frame_glow"])
    comp.alpha_composite(st["frame"])
    comp.alpha_composite(st["noise"])

    buf = io.BytesIO()
    comp.convert("RGB").save(buf, format="PNG")
    buf.seek(0)
    return buf


def _icon_row(comp, card_row, role):
    """Country flag, role icon (bat / ball / gloves) and the Rush Cricket logo, centred under the stats."""
    icons = []
    try:
        flag = ci._load_country_logo(ci._col(card_row, "country"))
        if flag is not None:
            icons.append(flag)
    except Exception as e:
        print(f"[card_toty2] flag skipped ({type(e).__name__}: {e})")
    try:
        import role_icons
        ri = role_icons.get_icon(ci._col(card_row, "role") or role, ci._col(card_row, "bowling_type"))
        if ri is not None:
            icons.append(ri)
    except Exception as e:
        print(f"[card_toty2] role icon skipped ({type(e).__name__}: {e})")
    try:
        import card_full as cf
        lg = cf._brand_logo()
        if lg is not None:
            icons.append(lg)
    except Exception as e:
        print(f"[card_toty2] logo skipped ({type(e).__name__}: {e})")
    gap = 150
    x0 = W / 2 - gap * (len(icons) - 1) / 2
    for i, ic in enumerate(icons):
        ci._draw_logo(comp, ic, (int(x0 + i * gap), ICON_Y), 0, 0, 100, box=ICON_BOX)
