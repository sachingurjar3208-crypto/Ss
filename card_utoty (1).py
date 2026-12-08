"""UTOTY card design (theme "utoty"): Ultimate Team of the Year. Obsidian black + gold + platinum.

Entry point: build(card_row, fg_image, role) -> io.BytesIO (PNG, 1037 x 1517).
Called from card_style2 / card_full for every card whose s2_theme is "utoty".

How it differs from TOTY (card_toty.py, blue + gold):
  * the card's own background is used as it is (set BG_DARKEN below 1.0 to darken it)
  * the name sits on a PLATINUM ribbon (TOTY: gold ribbon), the role pill and numbers stay gold
  * prismatic "foil" outline (all gold, light to deep) on the panel and the card frame
  * "UTOTY" wordmark is drawn as text (no PNG needed), OVR sits in a gold hexagon
  * soft diagonal foil sheen over the whole card

Same inputs as TOTY: background from /cardstats background:..., /cardbg or the event background (a card
with none gets the classic template background, then a built-in black + gold backdrop). Static layers are
built once per process; only the player and the text change.
"""
from __future__ import annotations

import io
import math
import random
import threading
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter

import card_image as ci
import card_toty as ct
import card_winter as cw
from card_narratives import ROLE_CARD_WORD

W, H = ci.CANVAS_W, ci.CANVAS_H            # 1037 x 1517
INK = (5, 5, 12)
GOLD = (255, 198, 70)
GOLD_HI = (255, 240, 178)
PLAT_HI = (255, 255, 255)
PLAT_MID = (224, 231, 245)
PLAT_DK = (148, 160, 188)
PALE = (210, 214, 232)                     # small labels
PRISM = [(214, 150, 40), (255, 214, 96), (255, 240, 178), (255, 214, 96), (214, 150, 40)]     # all gold

FOOT_FROM = 940
FOOT_ALPHA = 200
USE_FOOT = False                           # dark gradient over the bottom of the card
USE_VIGNETTE = False                       # soft dark edges around the card
USE_SHEEN = False                          # soft diagonal light band over the card
BG_DARKEN = 1.0                           # brightness of the card background (1.0 = untouched)
CLEAN_FADE = 230                          # Transparency OFF: the player's cut bottom edge fades out over this many px (0 = hard cut)

TAG_TEXT = "UTOTY"
TAG_SUB = "ULTIMATE TEAM OF THE YEAR"

# panel geometry (measured from the panel's own top edge; the panel always ends at H - 52)
PANEL_BOTTOM = H - 52
P_TOP, P_MX = 1044, 52
P_BODY_TOP = 106                           # the glass body starts here, the ribbon sits above it
P_RIBBON = (0, 72)
P_NAME_Y = 36
P_MARK_Y = 158                            # UTOTY wordmark + gold rules
P_STATS_Y = 270
P_LABEL_DY = 80
OVR_FRAME = 196                            # size of the OVR shield (utoty_assets/ovr_frame.png)
OVR_FRAME_DY = 6                           # shield centre, relative to the stats row
P_TINT = (4, 4, 10, 105)                   # dark glass over the stats panel (alpha 0-255, lower = more bg visible)
P_BLUR = 0                                 # 0 = no blur behind the stats panel (only the dark tint)

ASSET_DIR = Path(__file__).with_name("utoty_assets")    # ribbon.png, pill.png, divider.png, ovr_frame.png (transparent PNGs)
USE_ASSETS = True                          # False = use the drawn look for every element
_ASSETS: dict = {}

_LOCK = threading.Lock()
_STATIC: dict = {}
_PANEL: dict = {}
_FALLBACK: list = []


# ── small helpers ────────────────────────────────────────────────────────────
def _asset(name):
    """A designed element from utoty_assets/ (RGBA), or None (then the drawn look is used)."""
    if not USE_ASSETS:
        return None
    if name not in _ASSETS:
        try:
            _ASSETS[name] = Image.open(ASSET_DIR / f"{name}.png").convert("RGBA")
        except Exception as e:
            print(f"[card_utoty] asset {name} not used ({type(e).__name__}: {e})")
            _ASSETS[name] = None
    return _ASSETS[name]


def _slice3(img, w, h, cap):
    """Scale to height h, then stretch only the middle so both end caps keep their shape -> w x h RGBA."""
    sw = max(2, round(img.width * h / img.height))
    sm = img.resize((sw, h), Image.LANCZOS)
    c = min(cap, sw // 2 - 2)
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(sm.crop((0, 0, c, h)), (0, 0))
    out.alpha_composite(sm.crop((sw - c, 0, sw, h)), (w - c, 0))
    out.alpha_composite(sm.crop((c, 0, sw - c, h)).resize((max(1, w - 2 * c), h), Image.LANCZOS), (c, 0))
    return out


def _fit_box(img, w, h):
    k = min(w / img.width, h / img.height)
    return img.resize((max(1, round(img.width * k)), max(1, round(img.height * k))), Image.LANCZOS)


def _hgrad(size, stops):
    """Horizontal multi-stop colour gradient (RGBA)."""
    w, h = size
    row = Image.new("RGB", (max(1, w), 1))
    n = len(stops) - 1
    for x in range(row.width):
        t = x / max(1, row.width - 1) * n
        i = min(int(t), n - 1)
        k = t - i
        a, b = stops[i], stops[i + 1]
        row.putpixel((x, 0), tuple(int(a[j] + (b[j] - a[j]) * k) for j in range(3)))
    return row.resize((max(1, w), max(1, h)), Image.BILINEAR).convert("RGBA")


def _grad_text(comp, xy, text, fnt, anchor="mm", stroke=3, glow=9, glow_alpha=0.65,
               top=(255, 250, 214), mid=(255, 214, 104), bot=(232, 168, 50), halo=GOLD):
    """Text filled with a vertical gradient, a dark outline and a soft glow."""
    d0 = ImageDraw.Draw(comp)
    x0, y0, x1, y1 = (int(v) for v in d0.textbbox(xy, text, font=fnt, anchor=anchor, stroke_width=stroke))
    pad = glow * 3 + 6
    ox, oy = x0 - pad, y0 - pad
    w, h = x1 - x0 + 2 * pad, y1 - y0 + 2 * pad
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).text((xy[0] - ox, xy[1] - oy), text, font=fnt, fill=255, anchor=anchor)
    hl = Image.new("RGBA", (w, h), halo + (0,))
    hl.putalpha(mask.filter(ImageFilter.GaussianBlur(glow)).point(lambda v: int(v * glow_alpha)))
    cw._paste(comp, hl, (ox, oy))
    if stroke:
        edge = mask.filter(ImageFilter.MaxFilter(2 * stroke + 1))
        dark = Image.new("RGBA", (w, h), INK + (0,))
        dark.putalpha(edge.point(lambda v: int(v * 0.95)))
        cw._paste(comp, dark, (ox, oy))
    fill = ct._gold_gradient((w, h), top=top, mid=mid, bot=bot)
    fill.putalpha(mask)
    cw._paste(comp, fill, (ox, oy))


def _radial(size, center, radius, color, power=2.0):
    return cw._radial(size, center, radius, color, power)


def _prism_edges(mask, thick=3, glow=8, inner=True):
    """Prismatic outline along the inside of a mask, a faint gold inner line and a soft glow."""
    pw, ph = mask.size
    foil = _hgrad((pw, ph), PRISM)
    lay = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    out = ImageChops.subtract(mask, ct._erode(mask, thick))
    g = foil.copy()
    g.putalpha(out)
    lay.alpha_composite(g.filter(ImageFilter.GaussianBlur(glow)))
    lay.alpha_composite(g)
    if inner:
        line = ImageChops.subtract(ct._erode(mask, thick + 6), ct._erode(mask, thick + 7))
        g2 = ct._gold_gradient((pw, ph))
        g2.putalpha(line.point(lambda v: int(v * 0.5)))
        lay.alpha_composite(g2)
    return lay


def _platinum_ribbon(pw, ph, y0, y1):
    """Brushed-platinum ribbon with swallow-tail ends and a gold hairline; -> (RGBA art incl. shadow, mask)."""
    n, mid = 30, (y0 + y1) // 2

    def rib(d, s):
        d.polygon([(0, y0 * s), (pw * s - 1, y0 * s), ((pw - n) * s, mid * s), (pw * s - 1, y1 * s),
                   (0, y1 * s), (n * s, mid * s)], fill=255)
    rm = ct._mask((pw, ph), rib)
    band = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    band.paste(ct._gold_gradient((pw, y1 - y0), top=PLAT_HI, mid=PLAT_MID, bot=PLAT_DK), (0, y0))
    band.putalpha(rm)
    inner = ImageChops.subtract(ct._erode(rm, 6), ct._erode(rm, 7))
    il = Image.new("RGBA", (pw, ph), (176, 130, 40, 0))             # gold hairline just inside the edge
    il.putalpha(inner.point(lambda v: int(v * 0.85)))
    edge = ImageChops.subtract(rm, ct._erode(rm, 2))
    el = Image.new("RGBA", (pw, ph), (255, 255, 255, 0))
    el.putalpha(edge)
    sh = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    sh.putalpha(rm.filter(ImageFilter.GaussianBlur(7)).point(lambda v: int(v * 0.6)))
    art = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    for layer in (sh, band, il, el):
        art.alpha_composite(layer)
    return art, rm


def _fallback_bg() -> Image.Image:
    """Built-in black + gold backdrop (only when the card has no background at all)."""
    g = Image.new("RGB", (1, H))
    for y in range(H):
        t = y / (H - 1)
        a, b = ((12, 10, 18), (30, 22, 10)) if t < 0.5 else ((30, 22, 10), (3, 3, 8))
        k = t / 0.5 if t < 0.5 else (t - 0.5) / 0.5
        g.putpixel((0, y), tuple(int(a[i] + (b[i] - a[i]) * k) for i in range(3)))
    bg = g.resize((W, H)).convert("RGBA")
    return bg


# ── static layers (built once) ───────────────────────────────────────────────
def _build_static() -> dict:
    foot = Image.new("L", (1, H - FOOT_FROM))
    for y in range(foot.height):
        foot.putpixel((0, y), int(FOOT_ALPHA * (y / (foot.height - 1)) ** 1.25))
    foot_a = Image.new("L", (W, H), 0)
    foot_a.paste(foot.resize((W, foot.height)), (0, FOOT_FROM))
    foot_l = Image.new("RGBA", (W, H), INK + (0,))
    foot_l.putalpha(foot_a)

    vig = _radial((W, H), (W // 2, H // 2), 1000, (0, 0, 0), 1.0).getchannel("A")
    vig_l = Image.new("RGBA", (W, H), INK + (0,))
    vig_l.putalpha(vig.point(lambda v: int((255 - v) * 0.55)))

    # frame: prismatic outer line + gold inner hairline + bright corner brackets with diamonds
    outer = Image.new("L", (W, H), 0)
    ImageDraw.Draw(outer).rectangle((13, 13, W - 14, H - 14), outline=255, width=4)
    frame = _hgrad((W, H), PRISM)
    frame.putalpha(outer)
    fd = ImageDraw.Draw(frame)
    fd.rectangle((26, 26, W - 27, H - 27), outline=GOLD + (140,), width=1)
    for cx, cy, sx, sy in ((13, 13, 1, 1), (W - 14, 13, -1, 1), (13, H - 14, 1, -1), (W - 14, H - 14, -1, -1)):
        fd.line([(cx, cy + sy * 54), (cx, cy), (cx + sx * 54, cy)], fill=GOLD_HI + (255,), width=6)
        dx, dy = cx + sx * 26, cy + sy * 26
        fd.polygon([(dx, dy - 8), (dx + 8, dy), (dx, dy + 8), (dx - 8, dy)], fill=PLAT_HI + (255,))
    frame_glow = frame.filter(ImageFilter.GaussianBlur(5))

    # soft diagonal foil sheen across the whole card
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    s = (xx + yy * 0.55) / (W + H * 0.55)
    band = np.exp(-(((s - 0.34) / 0.075) ** 2)) * 30 + np.exp(-(((s - 0.62) / 0.03) ** 2)) * 16
    sheen = Image.new("RGBA", (W, H), (255, 244, 220, 0))
    sheen.putalpha(Image.fromarray(np.clip(band, 0, 255).astype(np.uint8), "L"))

    noise = Image.effect_noise((W, H), 26).convert("RGBA")
    noise.putalpha(14)
    return {"foot": foot_l, "vig": vig_l, "frame": frame, "frame_glow": frame_glow, "sheen": sheen, "noise": noise}


def _static() -> dict:
    if not _STATIC:
        with _LOCK:
            if not _STATIC:
                _STATIC.update(_build_static())
    return _STATIC


# ── stats panel backdrop: crystals, bokeh, light streaks ─────────────────────
USE_PANEL_CRYSTALS = True                  # gold crystals + bokeh behind the stats (blurred ones give depth)
_FACETS = [(255, 238, 160), (240, 190, 70), (196, 134, 30), (120, 78, 12)]    # light -> dark gold


def _crystal(h, aspect=0.58, ss=3):
    """One faceted gold crystal (kite / diamond cut), pointing up; -> RGBA about h tall."""
    w = int(h * aspect)
    im = Image.new("RGBA", (w * ss + 8, h * ss + 8), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, top, bot = im.width / 2, 4, im.height - 4
    ux, uy = w * ss * 0.5, top + (bot - top) * 0.30                 # shoulder points
    T, B, C = (cx, top), (cx, bot), (cx, uy + (bot - top) * 0.10)
    UL, UR = (cx - ux, uy), (cx + ux, uy)
    ML, MR = (cx - ux * 0.38, top + (bot - top) * 0.20), (cx + ux * 0.38, top + (bot - top) * 0.20)
    tris = [((T, ML, MR), _FACETS[0]), ((T, ML, UL), _FACETS[1]), ((T, MR, UR), _FACETS[0]),
            ((ML, MR, C), _FACETS[2]), ((ML, UL, C), _FACETS[1]), ((MR, UR, C), _FACETS[2]),
            ((UL, B, C), _FACETS[2]), ((UR, B, C), _FACETS[3])]
    for pts, col in tris:
        d.polygon(pts, fill=col + (255,))
    for pts, _ in tris:
        d.line(list(pts) + [pts[0]], fill=(255, 244, 196, 200), width=max(1, ss))
    return im.resize((im.width // ss, im.height // ss), Image.LANCZOS)


_GEMS = ["crystal_1", "crystal_2", "crystal_3", "crystal_4", "crystal_5", "crystal_6", "cluster"]


def _gem(k, h, flip=False):
    """Crystal number k (designed PNG from utoty_assets/) scaled to height h; the drawn crystal if the file is missing."""
    img = _asset(_GEMS[k % len(_GEMS)])
    if img is None:
        return _crystal(h)
    g = img.resize((max(1, round(img.width * h / img.height)), h), Image.LANCZOS)
    return g.transpose(Image.FLIP_LEFT_RIGHT) if flip else g


def _panel_backdrop(pw, ph, bt, clip):
    """Gold crystals / bokeh / streaks for behind the stats; clipped to the panel shape."""
    rnd = random.Random(5)
    out = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))

    # diagonal light streaks (soft)
    st = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    sd = ImageDraw.Draw(st)
    for x0, a in ((120, 60), (330, 36), (610, 46), (820, 64)):
        sd.polygon([(x0, ph), (x0 + 26, ph), (x0 + 150, bt), (x0 + 124, bt)], fill=GOLD_HI + (a,))
    out.alpha_composite(st.filter(ImageFilter.GaussianBlur(9)))

    # bokeh: designed glow sheet if present, else drawn orbs
    bsheet = _asset("bokeh")
    if bsheet is not None:
        bb = cw._cover(bsheet, pw, ph).convert("RGBA")
        bb.putalpha(bb.getchannel("A").point(lambda v: int(v * 0.85)))
        out.alpha_composite(bb)
    bk = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bk)
    for _ in range(0 if bsheet is not None else 26):
        r = rnd.choice([6, 9, 13, 18, 24])
        x, y = rnd.uniform(20, pw - 20), rnd.uniform(bt + 10, ph - 10)
        bd.ellipse((x - r, y - r, x + r, y + r), fill=rnd.choice([GOLD, GOLD_HI, (230, 160, 50)]) + (rnd.randint(28, 70),))
    out.alpha_composite(bk.filter(ImageFilter.GaussianBlur(5)))

    def put(layer, im, cx, cy, ang, alpha=255, blur=0):
        im = im.rotate(ang, resample=Image.BICUBIC, expand=True)
        if blur:
            pad = blur * 3
            big = Image.new("RGBA", (im.width + 2 * pad, im.height + 2 * pad), (0, 0, 0, 0))
            big.alpha_composite(im, (pad, pad))
            im = big.filter(ImageFilter.GaussianBlur(blur))
        if alpha < 255:
            im.putalpha(im.getchannel("A").point(lambda v: v * alpha // 255))
        cw._paste(layer, im, (int(cx - im.width / 2), int(cy - im.height / 2)))

    # big blurred crystals far back (depth)
    far = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    for k, (cx, cy, h, ang) in enumerate(((70, 250, 230, -24), (870, 240, 250, 22), (300, 345, 150, 14), (640, 350, 160, -16))):
        put(far, _gem(k, h, flip=k % 2 == 1), cx, cy, ang, alpha=120, blur=7)
    out.alpha_composite(far)

    # sharp crystals on the sides / corners, never behind the numbers
    spots = ((36, 232, 74, -14, 240), (30, 335, 100, -22, 245), (96, 392, 60, 16, 235),
             (898, 230, 76, 14, 240), (905, 335, 104, 22, 245), (842, 394, 62, -16, 235),
             (232, 392, 44, -10, 200), (702, 392, 46, 12, 200))
    for k, (cx, cy, h, ang, al) in enumerate(spots):
        sh = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        put(sh, _gem(k + 2, h, flip=cx > pw / 2), cx, cy, ang, alpha=al)
        glow = sh.filter(ImageFilter.GaussianBlur(9))
        glow.putalpha(glow.getchannel("A").point(lambda v: int(v * 0.5)))
        out.alpha_composite(glow)
        out.alpha_composite(sh)

    out.putalpha(ImageChops.multiply(out.getchannel("A"), clip))
    return out


def _build_panel(clean: bool = False) -> dict:
    """clean=True (card has Transparency OFF): no glass, crystals, prism edges, sparkles or wordmark;
    only the ribbon (name), the role pill and the OVR shield stay, so the background shows as it is."""
    pw, ph = W - 2 * P_MX, PANEL_BOTTOM - P_TOP
    bt = P_BODY_TOP
    gm = ct._mask((pw, ph), lambda d, s: d.rounded_rectangle((0, bt * s, pw * s - 1, ph * s - 1), 30 * s, fill=255))
    art = Image.new("RGBA", (pw, ph), (0, 0, 0, 0)) if clean else _prism_edges(gm, 3)
    rib_img, pill_img = _asset("ribbon"), _asset("pill")
    if rib_img is not None:
        rh = P_RIBBON[1] - P_RIBBON[0]
        rb = _slice3(rib_img, pw, rh, 110)
        rart = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        rart.alpha_composite(rb, (0, P_RIBBON[0]))
        rm = rart.getchannel("A")
        sh = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        sh.putalpha(rm.filter(ImageFilter.GaussianBlur(7)).point(lambda v: int(v * 0.55)))
        rart = Image.alpha_composite(sh, rart)
    else:
        rart, rm = _platinum_ribbon(pw, ph, *P_RIBBON)
    art.alpha_composite(rart)
    if pill_img is not None:
        pb = _fit_box(pill_img, 204, 44)
        pillart = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        pillart.alpha_composite(pb, (pw // 2 - pb.width // 2, bt - pb.height // 2))
        pm = pillart.getchannel("A")
        sh = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        sh.putalpha(pm.filter(ImageFilter.GaussianBlur(6)).point(lambda v: int(v * 0.5)))
        pillart = Image.alpha_composite(sh, pillart)
    else:
        pillart, pm = ct._pill_art(pw, ph, pw // 2, bt, 196, 40)
    art.alpha_composite(pillart)
    clip = ImageChops.lighter(ImageChops.lighter(gm, rm), pm)
    if clean:
        clip = None

    mx, ly = pw // 2, P_MARK_Y
    emb = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    d = ImageDraw.Draw(emb)

    if not clean:
        # wordmark between two gold rules
        mark_f = cw._font("cinzel.ttf", 58)
        lw = int(d.textlength(TAG_TEXT, font=mark_f))
        half = lw // 2 + 30
        ry, e = ly, 90
        div = _asset("divider")
        if div is not None:
            dh = 56
            sm = div.resize((round(div.width * dh / div.height), dh), Image.LANCZOS)
            cap = 44
            L = (mx - half + 6) - 34                                       # left piece spans x = 34 .. mx - half + 6
            piece = Image.new("RGBA", (L, dh), (0, 0, 0, 0))
            piece.alpha_composite(sm.crop((0, 0, cap, dh)), (0, 0))
            piece.alpha_composite(sm.crop((cap + 40, 0, cap + 120, dh)).resize((L - cap, dh), Image.LANCZOS), (cap, 0))
            emb.alpha_composite(piece, (34, ry - dh // 2))
            emb.alpha_composite(piece.transpose(Image.FLIP_LEFT_RIGHT), (pw - 34 - L, ry - dh // 2))
        else:
            for a, b in ((e, mx - half), (mx + half, pw - e)):
                d.line([(a, ry), (b, ry)], fill=GOLD + (185,), width=2)
            for x in (e, pw - e):
                d.polygon([(x, ry - 6), (x + 6, ry), (x, ry + 6), (x - 6, ry)], fill=GOLD + (255,))
            for x in (mx - half, mx + half):
                d.polygon([(x, ry - 5), (x + 5, ry), (x, ry + 5), (x - 5, ry)], fill=PLAT_HI + (255,))
        _grad_text(emb, (mx, ly), TAG_TEXT, mark_f, stroke=2, glow=10, glow_alpha=0.7,
                   top=PLAT_HI, mid=(255, 226, 140), bot=(236, 170, 52))

    # OVR frame: the designed shield (utoty_assets/ovr_frame.png) or a drawn gold hexagon
    frame_img = _asset("ovr_frame")
    if frame_img is not None:
        fb = _fit_box(frame_img, OVR_FRAME, OVR_FRAME)
        gl = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        gl.alpha_composite(fb, (mx - fb.width // 2, P_STATS_Y + OVR_FRAME_DY - fb.height // 2))
        emb.alpha_composite(gl)
    else:
        hc = (mx, P_STATS_Y - 4)
        hex_pts = [(hc[0] + 80 * math.cos(math.radians(a)), hc[1] + 80 * math.sin(math.radians(a)))
                   for a in (0, 60, 120, 180, 240, 300)]
        hl = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
        hd = ImageDraw.Draw(hl)
        hd.polygon(hex_pts, fill=(255, 190, 60, 26))
        hd.line(hex_pts + [hex_pts[0]], fill=GOLD + (230,), width=3, joint="curve")
        emb.alpha_composite(hl.filter(ImageFilter.GaussianBlur(6)))
        emb.alpha_composite(hl)

    if not clean:
        # a few sparkles, never behind the name / wordmark / stats
        rnd = random.Random(11)
        for _ in range(24):
            x, y = rnd.uniform(40, pw - 40), rnd.uniform(bt + 24, ph - 24)
            if abs(y - ly) < 44 or (y < bt + 50 and abs(x - mx) < 330):
                continue
            if y > P_STATS_Y - 110 and (abs(x - mx) < 160 or abs(x - pw / 6) < 100 or abs(x - pw * 5 / 6) < 100):
                continue
            if rnd.random() < 0.35:
                ct._sparkle(d, x, y, rnd.choice([6, 8, 11]), rnd.randint(120, 220))
            else:
                r = rnd.choice([1.2, 1.8, 2.4])
                d.ellipse((x - r, y - r, x + r, y + r), fill=GOLD_HI + (rnd.randint(90, 200),))
    if clip is not None:
        emb.putalpha(ImageChops.multiply(emb.getchannel("A"), clip))

    if clean:
        deco = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
    else:
        deco = _radial((pw, ph), (mx, ly), 320, (255, 170, 40), 2.4)         # warm glow under the wordmark
        deco.putalpha(ImageChops.multiply(deco.getchannel("A").point(lambda v: int(v * 0.55)), clip))
        if USE_PANEL_CRYSTALS:
            deco.alpha_composite(_panel_backdrop(pw, ph, bt, gm))
    deco.alpha_composite(art)
    deco.alpha_composite(emb)

    sh = Image.new("L", (pw, ph), 0)
    sd = ImageDraw.Draw(sh)
    for y in range(ph):
        sd.line([(0, y), (pw, y)], fill=int(40 * (1 - y / ph) ** 2.2))
    shine = Image.new("RGBA", (pw, ph), (255, 244, 214, 0))
    shine.putalpha(sh)
    return {"glass": gm, "deco": deco, "shine": shine, "pw": pw, "ph": ph}


_PANEL_CLEAN: dict = {}


def _panel(clean: bool = False) -> dict:
    store = _PANEL_CLEAN if clean else _PANEL
    if not store:
        with _LOCK:
            if not store:
                store.update(_build_panel(clean))
    return store


def _is_clean(card_row) -> bool:
    """Transparency OFF was set on purpose (/cardstats transparency:Off -> s2_fade_legs = 0).
    A card where it was never set (NULL) or is ON keeps the normal crystal panel."""
    try:
        v = card_row["s2_fade_legs"]
    except (IndexError, KeyError):
        return False
    return v is not None and str(v).strip().lower() in ("0", "false")


def _background(card_row) -> Image.Image:
    """The card's own background (darkened); else the classic template background; else the built-in backdrop."""
    img = None
    try:
        import card_full as cf
        img = cf._card_bg(card_row)
        if img is None:
            name = ci._col(card_row, "background")
            img = cf._bg_image(name) if name else None
    except Exception as e:
        print(f"[card_utoty] background skipped ({type(e).__name__}: {e})")
    if img is None:
        if not _FALLBACK:
            _FALLBACK.append(_fallback_bg())
        return _FALLBACK[0].copy()
    img = img.convert("RGB")
    if img.size != (W, H):
        img = cw._cover(img, W, H).convert("RGB")
    if BG_DARKEN != 1.0:
        img = ImageEnhance.Brightness(img).enhance(BG_DARKEN)
    return img.convert("RGBA")


def _soft_bottom(alpha: Image.Image) -> Image.Image:
    """Fades the lowest CLEAN_FADE px of the cutout (measured from where the player really ends) to nothing,
    so a cutout that is cut flat at the bottom melts into the background instead of showing a straight edge."""
    if CLEAN_FADE <= 0:
        return alpha
    box = alpha.getbbox()
    if not box:
        return alpha
    bot = box[3]
    top = max(box[1], bot - CLEAN_FADE)
    fade = Image.new("L", alpha.size, 255)
    fd = ImageDraw.Draw(fade)
    span = max(1, bot - top)
    for y in range(top, min(alpha.height, bot + 1)):
        t = (y - top) / span                       # 0 -> 1 down the fade zone
        t = t * t * (3 - 2 * t)                    # smoothstep: no visible start / end of the fade
        fd.line([(0, y), (alpha.width, y)], fill=int(255 * (1 - t)))
    return ImageChops.multiply(alpha, fade)


def _player_look(player):
    x = ImageEnhance.Color(player.convert("RGB")).enhance(1.08)
    return ImageEnhance.Contrast(x).enhance(1.08)


# ── the card ─────────────────────────────────────────────────────────────────
def build(card_row, fg_image, role) -> io.BytesIO:
    st = _static()
    clean = _is_clean(card_row)
    pn = _panel(clean)
    comp = _background(card_row)
    ovr = str(int(card_row["ovr"] or 0))
    bat, bowl = int(card_row["bat"] or 0), int(card_row["bowl"] or 0)

    # player: natural colours, fading into the dark foot (legs end up behind the glass panel)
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
            if clean:       # full player, only the hard cut at the bottom is faded away into the background
                graded.putalpha(_soft_bottom(a))
            else:
                graded.putalpha(ImageChops.multiply(a, fade))
            cw._paste(comp, graded, pos)
        except Exception as e:
            print(f"[card_utoty] player skipped ({type(e).__name__}: {e})")

    if USE_FOOT:
        comp.alpha_composite(st["foot"])
    if USE_VIGNETTE:
        comp.alpha_composite(st["vig"])

    # glass panel: blur + darken what is behind it (hides any text baked into the background)
    x0, y0, pw, ph = P_MX, P_TOP, pn["pw"], pn["ph"]
    if not clean:
        region = comp.crop((x0, y0, x0 + pw, y0 + ph))
        if P_BLUR:
            region = region.filter(ImageFilter.GaussianBlur(P_BLUR))
        region.alpha_composite(Image.new("RGBA", region.size, P_TINT))
        region.alpha_composite(pn["shine"])
        comp.paste(region, (x0, y0), pn["glass"])
    comp.alpha_composite(pn["deco"], (x0, y0))             # prism edges, ribbon, pill, wordmark, hexagon

    # name on the platinum ribbon, role in the gold pill
    d = ImageDraw.Draw(comp)
    cx = W // 2
    name = str(card_row["displayname"] or "").strip().upper()
    if name:
        nf = cw._fit(d, name, "cinzel.ttf", 66, 800)
        d.text((cx + 1, y0 + P_NAME_Y + 2), name, font=nf, fill=(255, 255, 255, 190), anchor="mm")
        d.text((cx, y0 + P_NAME_Y), name, font=nf, fill=(14, 14, 30, 255), anchor="mm")
    role_word = ROLE_CARD_WORD.get(str(role or "").upper(), str(role or "").upper())
    if role_word:
        d.text((cx, y0 + P_BODY_TOP + 1), role_word, font=cw._fit(d, role_word, ci.FONT_LABEL, 26, 160),
               fill=(14, 14, 30, 255), anchor="mm")

    # stats: the higher side first (batter: BATTING left), OVR in the middle
    role_u = str(role or "").upper()
    if role_u in ("BOWL", "LBOWL", "RBOWL"):
        is_batter = False
    elif role_u in ("BAT", "WK"):
        is_batter = True
    else:
        is_batter = bat >= bowl
    left = ("BATTING", str(bat)) if is_batter else ("BOWLING", str(bowl))
    right = ("BOWLING", str(bowl)) if is_batter else ("BATTING", str(bat))
    sy = y0 + P_STATS_Y
    cols = [x0 + pw * f for f in (1 / 6, 3 / 6, 5 / 6)]
    num_f, lab_f = cw._font(ci.FONT_DISPLAY_BOLD, 100), cw._font(ci.FONT_LABEL, 29)
    shield = _asset("ovr_frame") is not None
    ovr_f = cw._font(ci.FONT_DISPLAY_BOLD, (84 if len(ovr) < 3 else 74) if shield else (112 if len(ovr) < 3 else 92))
    if clean:       # the background is bare: a soft dark shadow keeps the numbers readable
        shd = Image.new("RGBA", comp.size, (0, 0, 0, 0))
        sd = ImageDraw.Draw(shd)
        for (lab, val), c in ((left, cols[0]), (right, cols[2])):
            sd.text((c, sy), val, font=num_f, fill=(0, 0, 0, 200), anchor="mm")
            sd.text((c, sy + P_LABEL_DY), lab, font=lab_f, fill=(0, 0, 0, 255), anchor="mm")
        sd.text((cols[1], sy - 4), ovr, font=ovr_f, fill=(0, 0, 0, 170), anchor="mm")
        shd = shd.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(7))
        comp.alpha_composite(shd)
        comp.alpha_composite(shd)
        del shd
    for (lab, val), c in ((left, cols[0]), (right, cols[2])):
        _grad_text(comp, (c, sy), val, num_f, stroke=3, glow=10)
        ImageDraw.Draw(comp).text((c, sy + P_LABEL_DY), lab, font=lab_f, fill=PALE + (255,), anchor="mm")
    _grad_text(comp, (cols[1], sy - 4), ovr, ovr_f, stroke=3, glow=12, glow_alpha=0.8,
               top=PLAT_HI, mid=(255, 230, 150), bot=(244, 180, 56))
    if not shield:
        ImageDraw.Draw(comp).text((cols[1], sy + P_LABEL_DY), "OVR", font=lab_f, fill=PALE + (255,), anchor="mm")

    # role icon left of the OVR, flag right of it
    try:
        import role_icons
        icon = role_icons.get_icon(ci._col(card_row, "role") or role, ci._col(card_row, "bowling_type"))
        if icon is not None:
            ci._draw_logo(comp, icon, (int(cols[1] - 148), int(sy - 4)), 0, 0, 100, box=88)
    except Exception as e:
        print(f"[card_utoty] role icon skipped ({type(e).__name__}: {e})")
    try:
        flag = ci._load_country_logo(ci._col(card_row, "country"))
        if flag is not None:
            ci._draw_logo(comp, flag, (int(cols[1] + 148), int(sy - 4)), 0, 0, 100, box=68)
    except Exception as e:
        print(f"[card_utoty] flag skipped ({type(e).__name__}: {e})")

    _top(comp, card_row)

    if USE_SHEEN:
        comp.alpha_composite(st["sheen"])
    comp.alpha_composite(st["frame_glow"])
    comp.alpha_composite(st["frame"])
    comp.alpha_composite(st["noise"])

    buf = io.BytesIO()
    comp.convert("RGB").save(buf, format="PNG")
    buf.seek(0)
    return buf


def _top(comp, card_row):
    """Brand (left), UTOTY tag (right), playstyle badges."""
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
        d.text((tx, y + 36), "RUSH", font=cw._font(ci.FONT_DISPLAY_BOLD, 40), fill=(255, 255, 255, 255), anchor="lm",
               stroke_width=3, stroke_fill=INK + (255,))
        d.text((tx, y + 72), "CRICKET", font=cw._font(ci.FONT_LABEL, 26), fill=GOLD_HI + (255,), anchor="lm",
               stroke_width=3, stroke_fill=INK + (255,))
    except Exception as e:
        print(f"[card_utoty] brand skipped ({type(e).__name__}: {e})")

    _grad_text(comp, (W - 62, 84), TAG_TEXT, cw._font("cinzel.ttf", 58), anchor="rm", stroke=4, glow=6, glow_alpha=0.3,
               top=PLAT_HI, mid=(255, 226, 140), bot=(236, 170, 52))
    ImageDraw.Draw(comp).text((W - 62, 128), TAG_SUB, font=cw._font(ci.FONT_LABEL, 20),
                              fill=GOLD_HI + (255,), anchor="rm", stroke_width=3, stroke_fill=INK + (255,))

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
            print(f"[card_utoty] badge {slot} skipped ({type(e).__name__}: {e})")
