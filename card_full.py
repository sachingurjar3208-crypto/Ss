"""Full Size card design (used by every normal Style 2 card when /cardshape = Full Size).

Entry point: build(card_row, fg_image, role) -> io.BytesIO (PNG, 1037 x 1517).

Layout (no 6-stat grid):
  * name top-left: first name thin, surname big and bold
  * big player cutout in the middle (auto-trimmed, same size for every player)
  * bottom panel (straight top line): role word in a pill on the line, BATTING and BOWLING numbers
    left / right (main skill on the left), OVR inside a hexagon in the centre
    with the flag and the first playstyle badge on either side
  * accent colour follows the OVR: bronze < 70, silver 70-79, gold 80-89, ice 90+

Background: the card's own Style 2 background (s2_bg via /bgadder) if it has one (shield frame
images are skipped), otherwise a built-in glow in the card's theme colours (navy for normal cards).
Theme cards (Diwali, Halloween, EOAE, Rangoli, Prestige, Crest, Arena, Showcase) get their own
colours and a small tag top-right.
"""

from __future__ import annotations

import io
import math
import threading
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

import card_image as ci
from card_narratives import ROLE_CARD_WORD

S = 2                                   # supersampling
OUT_W, OUT_H = ci.CANVAS_W, ci.CANVAS_H  # 1037 x 1517
W, H = OUT_W * S, OUT_H * S

RADIUS = 28                              # outer corner radius (output px)
INNER_INSET = 22                         # white border line distance from the edge
BORDER_W = 6                             # white border line thickness
BORDER_RADIUS = 18                       # white border corner radius
WHITE = (245, 246, 250, 255)

# Player box (output px). Bottom sits just under the top of the bottom panel.
FG_BOX = {"x": 133, "y": 175, "w": 770, "h": 955}   # centred on the card (518)
# Player is moved sideways so its HEAD sits exactly on the card's centre line (a bat or a
# stretched arm doesn't pull it off-centre). False = centre the whole cutout instead.
HEAD_BODY_MAX_GAP = 0.15        # head guess further than this (x image width) from the body middle is ignored
CENTER_ON_BODY = True            # middle of the body (bat / trophy / raised arm ignored) on the OVR line
CENTER_ON_HEAD = False           # False: the whole image is centred on the OVR line (no head guessing)
HEAD_MAX_WIDTH = 0.62     # a row wider than this (x body width) is shoulders, not head
HEAD_MIN_WIDTH = 0.3      # head = first part from the top at least 30% as wide as the body (skips raised arms)
CARD_CX = OUT_W / 2
# Same size for every player: the cutout is scaled so the HEAD is this wide (output px),
# whatever the photo is (head-and-shoulders, half body, full body). False = old box fit.
AUTO_HEAD_SIZE = False           # old "measure the head" rule (off: results changed from photo to photo)
# FIXED rule (default): the top of the player is always at PLAYER_TOP and the photo is scaled so it
# reaches down to the stats panel. Same result every time a card is drawn or edited.
FILL_HEIGHT = True
HEAD_TO_TARGET = True            # size every player so the TOP OF THE HEAD sits on HEAD_TARGET_Y
HEAD_TARGET_Y = 100              # output px from the top of the card
PLAYER_TOP = 205                 # output px from the top of the card where the head starts
PLAYER_MAX_W = 1700              # a very wide photo (arms out) is not made wider than this
HEAD_W = 240                     # face width on the card (output px); bigger = bigger players
HEAD_PCT = 0.3                   # which row width counts as the face (0.5 = median, lower ignores caps / hands more)
HEAD_TOP_MIN = 150               # the head never goes higher than this (keeps clear of the top edge)
HEAD_TOP_MAX = 420               # ...and never lower: a head-and-shoulders photo is enlarged up to here
HEAD_SCALE_LIMITS = (0.45, 1.8)  # how much the head-size rule may shrink / grow the box-fit size

# Bottom panel (output px): straight top edge, rounded bottom corners
# "v2" = Rush Cricket layout: chamfered corners, OVR gem top-left, name above the panel,
# BAT / BOWL bars, flag + playstyle footer. "v1" = the older layout (name top-left, 3 numbers).
LAYOUT = "v2"
CUT = 70                                  # v2: size of the cut corners (top-right, bottom-left)
PANEL_TOP = 1150
PANEL_BOTTOM = OUT_H - 40
PANEL_SIDE = 38
PANEL_RADIUS = 30

ACCENTS = [                               # (min ovr, colour)
    (90, (130, 225, 255)),                # ice
    (80, (236, 196, 96)),                 # gold
    (70, (205, 212, 224)),                # silver
    (0, (214, 138, 80)),                  # bronze
]


# Theme cards (s2_theme) in Full Size: own glow colours, accent colour and a small tag top-right.
# bg = (glow centre colour, edge colour), panel = (panel top colour, panel bottom colour).
THEMES = {
    # bg = (glow centre, edge) when the card has no background image,
    # panel = (panel top, panel bottom) of the stats panel, accent = numbers / line / hexagon.
    None:              {"bg": ((28, 44, 92), (5, 8, 20)),   "panel": ((22, 34, 72), (5, 8, 20)),    "accent": None,            "tag": None},
    "icon":            {"bg": ((78, 58, 18), (7, 6, 3)),    "panel": ((92, 70, 22), (16, 12, 4)),   "accent": (250, 210, 105), "tag": "ICON"},
    "bronze":          {"bg": ((92, 52, 28), (14, 8, 5)),   "panel": ((84, 46, 24), (16, 9, 5)),    "accent": (222, 146, 88),  "tag": None},
    "season1":         {"bg": ((22, 122, 86), (3, 16, 14)), "panel": ((14, 84, 56), (3, 16, 12)),   "accent": (120, 235, 160), "tag": None},
    # Season 2: royal-blue crystal backdrop -> ice-blue numbers / pills / hexagon line, dark blue panel
    "season2":         {"bg": ((30, 80, 180), (4, 10, 32)), "panel": ((16, 36, 92), (4, 10, 32)),   "accent": (150, 215, 255), "tag": None,
                        "side_tag": "SEASON 2"},
    # Birthday special: navy splash backdrop, gold numbers / pills, dark navy panel
    "birthday":        {"bg": ((18, 30, 70), (4, 6, 16)), "panel": ((14, 30, 80), (4, 8, 22)), "accent": (255, 196, 90),
                        "tag": "BIRTHDAY SPECIAL"},
    "diwali":          {"bg": ((122, 44, 18), (28, 6, 10)), "panel": ((110, 36, 16), (26, 6, 8)),   "accent": (255, 196, 70),  "tag": "DIWALI"},
    "rangoli":         {"bg": ((132, 30, 72), (26, 5, 18)), "panel": ((104, 22, 60), (22, 4, 14)),  "accent": (255, 186, 60),  "tag": "RANGOLI"},
    "prestige_diwali": {"bg": ((110, 70, 24), (24, 12, 6)), "panel": ((96, 60, 20), (20, 11, 5)),   "accent": (255, 214, 120), "tag": "PRESTIGE DIWALI"},
    "halloween":       {"bg": ((74, 26, 96), (12, 4, 20)),  "panel": ((72, 22, 98), (14, 4, 22)),   "accent": (255, 146, 28),  "tag": "HALLOWEEN"},
    "eoae":            {"bg": ((64, 56, 42), (10, 9, 8)),   "panel": ((96, 50, 18), (18, 10, 6)),   "accent": (255, 184, 92),  "tag": "END OF AN ERA"},
    "prestige":        {"bg": ((74, 76, 88), (12, 12, 16)), "panel": ((62, 64, 76), (12, 12, 16)),  "accent": (236, 226, 200), "tag": "PRESTIGE"},
    "crest":           {"bg": ((18, 70, 70), (3, 14, 16)),  "panel": ((14, 70, 72), (3, 14, 16)),   "accent": (90, 224, 204),  "tag": "CREST"},
    "arena":           {"bg": ((96, 22, 22), (14, 4, 6)),   "panel": ((96, 18, 20), (16, 4, 6)),    "accent": (255, 96, 74),   "tag": "ARENA"},
    "showcase":        {"bg": ((28, 44, 92), (5, 8, 20)),   "panel": ((22, 34, 72), (5, 8, 20)),    "accent": None,            "tag": "SHOWCASE"},
    "retro":           {"bg": ((96, 24, 140), (14, 4, 30)), "panel": ((58, 14, 92), (12, 3, 26)),   "accent": (255, 92, 214),  "tag": "RETRO STAR", "style": "neon"},
    # Black & Gold: dark card with gold light rays, gold frame and gold numbers (premium look)
    "gold":            {"bg": ((60, 46, 20), (6, 5, 3)),    "panel": ((26, 20, 10), (8, 7, 5)),     "accent": (232, 182, 80),  "tag": "PRESTIGE", "style": "gold"},
    # Premium "My Player" custom cards: the Black & Gold look with their own tag.
    # Signature Edition top half (card_signature draws the ivory paper below): charcoal + gold
    # spotlight, light rays, a soft gold ball and bokeh, gold diagonal lines.
    "sig_base":        {"bg": ((70, 58, 38), (10, 9, 8)),   "panel": ((40, 34, 24), (10, 9, 8)),    "accent": (232, 192, 104), "tag": None, "style_bg": "sig_icon"},
    # Winter Wonder: snowy frozen-lake backdrop (winter_bg.jpg), ice-glass stats panel, full rectangle.
    "winter":          {"bg": ((40, 70, 130), (6, 10, 28)), "panel": ((20, 40, 80), (6, 10, 28)),   "accent": (130, 210, 255), "tag": "WINTER WONDER"},
    # Player of the Month: dark ember backdrop (potm_bg), orange-gold numbers.
    "potm":            {"bg": ((96, 34, 10), (12, 5, 4)),   "panel": ((70, 26, 10), (14, 6, 4)),    "accent": (255, 172, 72),  "tag": None,
                        "side_tag": "PLAYER OF THE MONTH", "side_tag_box": (995, 600, 600)},
    "myplayer":        {"bg": ((60, 46, 20), (6, 5, 3)),    "panel": ((26, 20, 10), (8, 7, 5)),     "accent": (232, 182, 80),  "tag": "MY PLAYER", "style": "gold"},
}

# Cards with no theme get a look from their EVENT name first, then their background's name
# (background or s2_bg): a name containing the word on the left uses the theme on the right.
BG_NAME_THEMES = [("icon", "icon"), ("bronze", "bronze"),
                  ("season 2", "season2"), ("season2", "season2"), ("season-2", "season2"), ("season_2", "season2"),
                  ("season", "season1"), ("s1", "season1"),
                  ("player of the month", "potm"), ("potm", "potm"), ("birthday", "birthday"), ("bday", "birthday"),
                  ("diwali", "diwali"), ("halloween", "halloween"), ("end of an era", "eoae"), ("eoae", "eoae"), ("retro", "retro")]


# Automatic corner pills with these texts are never drawn (add more words here to hide them too).
# A text typed by hand with the `tag` option is always shown.
HIDDEN_TAGS = {"PRESTIGE"}


def _event(card_row) -> dict | None:
    """The card's event row (eventname, bg ...) or None."""
    key = ci._col(card_row, "event_key")
    if not key:
        return None
    try:
        from card_db import get_event
        return get_event(key)
    except Exception:
        return None


def _theme(card_row) -> dict:
    """Theme colours. Event cards show the EVENT NAME as their tag (Diwali 2026, Icon ...)."""
    key = str(ci._col(card_row, "s2_theme", "") or "").strip().lower() or None
    ev = _event(card_row)
    ev_tag = str(ev["eventname"]).upper() if ev else None
    if key and key in THEMES:
        th = THEMES[key]
    else:
        th = THEMES[None]
        sources = [str(ev["eventname"]).lower() if ev else "",
                   " ".join(str(ci._col(card_row, c, "") or "") for c in ("own_bg", "background", "s2_bg")).lower()]
        found = next((t for src in sources for w, t in BG_NAME_THEMES if src and w in src), None)
        if found:
            th = THEMES[found]
    if ev_tag:
        th = dict(th, tag=ev_tag)
    # Automatic pills in HIDDEN_TAGS are not drawn at all (PRESTIGE is switched off).
    if str(th.get("tag") or "").strip().upper() in HIDDEN_TAGS:
        th = dict(th, tag=None)
    # Text typed with the `tag` option of /cardmaker /editcard /cardstats wins over everything above.
    custom = str(ci._col(card_row, "card_tag", "") or "").strip()
    if custom.lower() == "off":
        th = dict(th, tag=None, side_tag=None)
    elif custom:
        th = dict(th, tag=custom, side_tag=None)
    return th


def _accent(ovr) -> tuple:
    try:
        o = int(ovr)
    except Exception:
        o = 0
    for low, col in ACCENTS:
        if o >= low:
            return col
    return ACCENTS[-1][1]


def _q(x: float, y: float) -> tuple[int, int]:
    return int(round(x * S)), int(round(y * S))


def _font(path, size):
    return ci._font(path, int(size * S))


def _fit(draw, text, path, size, max_w):
    """Largest font <= size (output px) whose text is at most max_w wide."""
    f = _font(path, size)
    while size > 20 and draw.textlength(text, font=f) > max_w * S:
        size -= 3
        f = _font(path, size)
    return f


# ── static pieces (built once) ───────────────────────────────────────────
_STATIC: dict = {}
_LOCK = threading.Lock()
_BG_CACHE: dict = {}


def _build_static() -> dict:
    # outer rounded mask
    mask = Image.new("L", (W, H), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, W - 1, H - 1), radius=RADIUS * S, fill=255)

    # bottom panel: straight top, rounded bottom corners, vertical gradient
    panel = Image.new("L", (W, H), 0)
    pd = ImageDraw.Draw(panel)
    pd.rounded_rectangle((_q(PANEL_SIDE, PANEL_TOP), _q(OUT_W - PANEL_SIDE, PANEL_BOTTOM)),
                         radius=PANEL_RADIUS * S, fill=255)
    pd.rectangle((_q(PANEL_SIDE, PANEL_TOP), _q(OUT_W - PANEL_SIDE, PANEL_TOP + PANEL_RADIUS)), fill=255)

    # soft dark fade above the panel so the player's legs melt into it
    fade = Image.new("L", (W, H), 0)
    fd = ImageDraw.Draw(fade)
    y0, y1 = 930, PANEL_TOP
    for y in range(y0, OUT_H):
        a = 200 if y >= y1 else int(200 * ((y - y0) / (y1 - y0)) ** 1.4)
        fd.line([_q(0, y), _q(OUT_W, y)], fill=a, width=S)

    if LAYOUT == "v2":
        mask = Image.new("L", (W, H), 0)
        ImageDraw.Draw(mask).polygon(_v2_outline(0), fill=255)
        panel = Image.new("L", (W, H), 0)
        ImageDraw.Draw(panel).polygon(
            [_q(30, PANEL_TOP), _q(OUT_W - 30, PANEL_TOP), _q(OUT_W - 30, OUT_H - 30),
             _q(30 + CUT * 0.75, OUT_H - 30), _q(30, OUT_H - 30 - CUT * 0.75)], fill=255)
        fade = Image.new("L", (W, H), 0)
        fd = ImageDraw.Draw(fade)
        y0 = 950
        for y in range(y0, OUT_H):
            a = 235 if y >= PANEL_TOP else int(235 * ((y - y0) / (PANEL_TOP - y0)) ** 1.3)
            fd.line([_q(0, y), _q(OUT_W, y)], fill=a, width=S)
    return {"mask": mask, "panel": panel, "fade": fade}


def _v2_outline(inset):
    """Card outline with the top-right and bottom-left corners cut (output px inset)."""
    i, c = inset, CUT - inset * 0.4
    return [_q(i, i), _q(OUT_W - i - c, i), _q(OUT_W - i, i + c), _q(OUT_W - i, OUT_H - i),
            _q(i + c, OUT_H - i), _q(i, OUT_H - i - c)]


def _static() -> dict:
    with _LOCK:
        if not _STATIC:
            _STATIC.update(_build_static())
        return _STATIC


_THEMED: dict = {}


def _themed(th: dict) -> dict:
    """Background glow + panel gradient for one theme's colours, built once."""
    key = (th["bg"], th["panel"])
    with _LOCK:
        hit = _THEMED.get(key)
        if hit is not None:
            return hit
        small = Image.new("RGB", (OUT_W // 4, OUT_H // 4))
        cx, cy = small.width * 0.55, small.height * 0.38
        maxd = math.hypot(small.width, small.height) * 0.62
        inner, outer = th["bg"]
        px = small.load()
        for y in range(small.height):
            for x in range(small.width):
                t = min(1.0, math.hypot(x - cx, y - cy) / maxd) ** 1.15
                px[x, y] = tuple(int(inner[i] + (outer[i] - inner[i]) * t) for i in range(3))
        bg = small.resize((W, H), Image.BICUBIC)
        grad = Image.new("RGB", (1, H))
        top_c, bot_c = th["panel"]
        for y in range(H):
            t = min(1.0, max(0.0, (y / S - PANEL_TOP) / (PANEL_BOTTOM - PANEL_TOP)))
            grad.putpixel((0, y), tuple(int(top_c[k] + (bot_c[k] - top_c[k]) * t) for k in range(3)))
        hit = {"bg": bg, "panel_fill": grad.resize((W, H), Image.NEAREST), "hex": top_c + (255,)}
        if len(_THEMED) >= 4:
            _THEMED.pop(next(iter(_THEMED)))
        _THEMED[key] = hit
        return hit


WINTER_BG_FILE = Path(__file__).with_name("winter_bg.jpg")


def _is_winter(card_row) -> bool:
    return str(ci._col(card_row, "s2_theme", "") or "").strip().lower() == "winter"


def _winter_bg() -> Image.Image | None:
    hit = _PREMIUM.get("winter_bg")
    if hit is None and WINTER_BG_FILE.is_file():
        src = Image.open(WINTER_BG_FILE).convert("RGB")
        k = max(W / src.width, H / src.height)
        src = src.resize((int(src.width * k + .5), int(src.height * k + .5)), Image.LANCZOS)
        x0 = (src.width - W) // 2
        hit = _PREMIUM["winter_bg"] = src.crop((x0, 0, x0 + W, H))
    return hit


def _card_bg(card_row) -> Image.Image | None:
    """Card-only background (/cardbg) first, then the event background (/eventbg), then the Winter theme
    backdrop, then the card's own template background."""
    own = ci._col(card_row, "own_bg")
    if own:
        img = _bg_image(own)
        if img is not None:
            return img
    ev = _event(card_row)
    if (ev or {}).get("bg"):
        img = _bg_image(ev["bg"])
        if img is not None:
            return img
    if _is_winter(card_row):
        img = _winter_bg()
        if img is not None:
            return img
    name = ci._col(card_row, "s2_bg")
    if name:
        img = _bg_image(name)
        if img is not None:
            return img
    return None


def _bg_image(name) -> Image.Image | None:
    try:
        from pathlib import Path
        from card_db import get_background
        row = get_background(name)
        if row is None:
            return None
        path = row["local_path"]
        key = (path, Path(path).stat().st_mtime)
        hit = _BG_CACHE.get(key)
        if hit is None:
            src = Image.open(path)
            if src.mode in ("RGBA", "LA", "P") or "transparency" in src.info:
                rgba = src.convert("RGBA")
                w0, h0 = rgba.size
                if rgba.getpixel((0, 0))[3] < 128:
                    # see-through corner: a shield FRAME (Diwali / Halloween) has a see-through middle,
                    # a shield-SHAPED picture (Signature) has big see-through edges -> both skipped.
                    # Only a background with small rounded corners (solid middle, < 2% see-through) is used.
                    if rgba.getpixel((w0 // 2, h0 // 2))[3] < 128:
                        return None
                    small = rgba.getchannel("A").resize((max(1, w0 // 8), max(1, h0 // 8)))
                    hist = small.histogram()
                    if sum(hist[:128]) / max(1, small.width * small.height) > 0.02:
                        return None
                flat = Image.new("RGBA", rgba.size, (12, 12, 18, 255))
                flat.alpha_composite(rgba)
                src = flat
            hit = ImageOps.fit(src.convert("RGB"), (W, H), Image.LANCZOS)
            if len(_BG_CACHE) >= 3:
                _BG_CACHE.pop(next(iter(_BG_CACHE)))
            _BG_CACHE[key] = hit
        return hit
    except Exception:
        return None


# ── Rush Cricket logo watermark ──────────────────────────────────────────
# A clean logo can be dropped next to this file as rush_logo.png (square, transparent
# corners); otherwise the round logo is cut out of starter_bg.png (same as squad_image.py).
SHOW_LOGO = False                          # True = faint Rush Cricket logo behind the player
LOGO_FILE = Path(__file__).with_name("rush_logo.png")
LOGO_SRC = Path(__file__).with_name("starter_bg.png")
LOGO_SRC_CIRCLE = (627, 117, 111)          # centre x, centre y, radius in starter_bg scaled to 1254 wide
# Fixed spot, same on every card: centred, ~38% down, diameter ~86% of the width inside the white border.
LOGO_CENTER = (518, 585)                   # output px
# False = logo always at LOGO_CENTER (same place on every card).
# True  = logo follows the player (centred on the head, LOGO_FOLLOW_Y down the cutout).
LOGO_FOLLOW_PLAYER = False
LOGO_FOLLOW_Y = 0.36
LOGO_SIZE = 830                            # diameter, output px
LOGO_OPACITY = 0.22                        # 0 = invisible, 1 = solid
_LOGO: list = []


def _logo_layer():
    """RGBA logo at working size, built once. None if no logo file."""
    if _LOGO:
        return _LOGO[0]
    out = None
    try:
        if LOGO_FILE.exists():
            lg = Image.open(LOGO_FILE).convert("RGBA")
        else:
            src = Image.open(LOGO_SRC).convert("RGB")
            k = src.width / 1254
            cx, cy, r = (v * k for v in LOGO_SRC_CIRCLE)
            r *= 0.97                                  # stay inside the logo's own edge
            lg = src.crop((int(cx - r), int(cy - r), int(cx + r), int(cy + r))).convert("RGBA")
            m = Image.new("L", (lg.width * 4, lg.height * 4), 0)
            ImageDraw.Draw(m).ellipse((0, 0, m.width - 1, m.height - 1), fill=255)
            lg.putalpha(m.resize(lg.size, Image.LANCZOS))
        size = LOGO_SIZE * S
        lg = lg.resize((size, size), Image.LANCZOS).filter(ImageFilter.GaussianBlur(S * 0.8))
        lg.putalpha(lg.getchannel("A").point(lambda v: int(v * LOGO_OPACITY)))
        out = lg
    except Exception as e:
        print(f"[card_full] logo unavailable ({type(e).__name__}: {e})")
    _LOGO.append(out)
    return out


# ── drawing helpers ──────────────────────────────────────────────────────

def _shadow_text(canvas, xy, text, font, fill, anchor="ls", blur=6, alpha=170):
    try:
        d = ImageDraw.Draw(canvas)
        x0, y0, x1, y1 = d.textbbox(xy, text, font=font, anchor=anchor)
        pad = blur * S * 3
        box = (int(x0) - pad, int(y0) - pad, int(x1) + pad, int(y1) + pad)
        layer = Image.new("L", (box[2] - box[0], box[3] - box[1]), 0)
        ImageDraw.Draw(layer).text((xy[0] - box[0], xy[1] - box[1] + 3 * S), text, font=font,
                                   fill=alpha, anchor=anchor)
        layer = layer.filter(ImageFilter.GaussianBlur(blur * S))
        canvas.paste((0, 0, 0, 255), (box[0], box[1]), layer)
    except Exception:
        pass
    ImageDraw.Draw(canvas).text(xy, text, font=font, fill=fill, anchor=anchor)


def _hexagon(cx, cy, r):
    return [_q(cx + r * math.cos(math.radians(90 + 60 * k)), cy + r * math.sin(math.radians(90 + 60 * k)))
            for k in range(6)]


def _draw_player(canvas, card_row, fg, style=None):
    try:
        import card_style2 as c2
        fg = c2._trim_foreground(fg.convert("RGBA"))
        manual = c2.FULL_USE_MANUAL_FIX
        box = {k: v * S for k, v in FG_BOX.items()}
        # /foregroundfix in Full Size saves full_dx / full_dy / full_scale (own values, not the shield ones)
        fdx = int(ci._col(card_row, "full_dx", 0) or 0)
        fdy = int(ci._col(card_row, "full_dy", 0) or 0)
        fsc = int(ci._col(card_row, "full_scale", 100) or 100)
        resized, pos = ci._fit_foreground(
            fg, box,
            int(ci._col(card_row, "offset_x", 0)) * S if manual else 0,
            int(ci._col(card_row, "offset_y", 0)) * S if manual else 0,
            int(ci._col(card_row, "scale_pct", 100)) * fsc // 100 if manual else fsc,
        )
        if FILL_HEIGHT and not manual:
            bottom = (PANEL_TOP + 25) * S                 # a little under the panel's top line
            info = _head_info(resized) if HEAD_TO_TARGET else None
            if info and resized.height - info[0] > resized.height * 0.3:
                # every card: the top of the head lands on the same line (a raised bat may go above)
                k = (bottom - HEAD_TARGET_Y * S) / (resized.height - info[0])
            else:
                k = (bottom - PLAYER_TOP * S) / resized.height
            k = min(k, PLAYER_MAX_W * S / resized.width)
            k *= fsc / 100                                # /foregroundfix size on top (bottom stays put)
            resized = resized.resize((max(1, int(resized.width * k)), max(1, int(resized.height * k))),
                                     Image.LANCZOS)
            pos = (box["x"] + (box["w"] - resized.width) // 2, bottom - resized.height)
        elif AUTO_HEAD_SIZE and not manual:
            hw = _head_width(resized)
            if hw:
                k = max(HEAD_SCALE_LIMITS[0], min(HEAD_SCALE_LIMITS[1], HEAD_W * S * fsc / 100 / hw))
                if abs(k - 1) > 0.02:
                    resized = resized.resize((max(1, int(resized.width * k)), max(1, int(resized.height * k))),
                                             Image.LANCZOS)
                # short photo (head and shoulders): grow it until the head reaches HEAD_TOP_MAX
                bottom = box["y"] + box["h"]
                if bottom - resized.height > HEAD_TOP_MAX * S:
                    k2 = (bottom - HEAD_TOP_MAX * S) / resized.height
                    resized = resized.resize((max(1, int(resized.width * k2)), max(1, int(resized.height * k2))),
                                             Image.LANCZOS)
                # bottom stays on the panel; a big player slides down behind the panel
                # instead of poking out of the top of the card
                y = bottom - resized.height
                y = max(y, HEAD_TOP_MIN * S)
                pos = (box["x"] + (box["w"] - resized.width) // 2, y)
        if not manual:
            hx = _player_center_x(resized) if CENTER_ON_BODY else None
            if hx is None:
                hx = resized.width / 2                    # middle of the image on the card's centre line
            pos = (int(CARD_CX * S - hx), pos[1])
        pos = (pos[0] + fdx * S, pos[1] + fdy * S)
        _draw_logo_behind(canvas, resized, pos)
        if style:
            _premium_player_fx(canvas, resized, pos, style)
        else:
            # soft glow behind the player
            glow = Image.new("L", canvas.size, 0)
            glow.paste(resized.getchannel("A"), pos)
            glow = glow.resize((W // 8, H // 8)).filter(ImageFilter.GaussianBlur(6)).resize((W, H))
            canvas.paste((255, 255, 255, 255), (0, 0), glow.point(lambda v: int(v * 0.16)))
        canvas.alpha_composite(resized, pos)
    except Exception as e:
        print(f"[card_full] player skipped ({type(e).__name__}: {e})")


def _head_width(player):
    """Width of the head in the cutout (px). Each row's widest solid run is read from the top down
    (bats / sticks are separate runs). The head is about 1.25 head-widths tall, so reading stops
    there. The MEDIAN row width is used, not the widest row, so a hand on the cap or a raised arm
    touching the head (only a few rows) does not count as a huge head."""
    try:
        k = max(1, player.width // 300)
        a = player.getchannel("A").resize((max(1, player.width // k), max(1, player.height // k)))
        w, h = a.size
        px = a.load()
        top = next((y for y in range(h) if any(px[x, y] >= 40 for x in range(w))), None)
        if top is None:
            return None
        widths = []
        for y in range(top, h):
            best, start = 0, None
            for x in range(w + 1):
                solid = x < w and px[x, y] >= 40
                if solid and start is None:
                    start = x
                elif not solid and start is not None:
                    best = max(best, x - start)
                    start = None
            widths.append(best)
            if len(widths) >= 8:
                est = sorted(widths)[len(widths) // 2]
                if len(widths) > 1.25 * est:
                    break
        core = widths[len(widths) // 5: max(len(widths) // 5 + 1, len(widths) * 4 // 5)]
        # lower part of the widths (the face), so a cap brim or a hand on the cap doesn't inflate it
        hw = sorted(core)[int(len(core) * HEAD_PCT)] if core else 0
        return hw * k if hw > 4 else None
    except Exception:
        return None


def _body_center_x(player):
    """x of the middle of the BODY: half of the player's solid pixels (shoulders to waist) lie left
    of it and half right. A bat, trophy, helmet or raised arm is a small part of that, so it
    hardly moves the centre (the plain middle of the image would move a lot)."""
    try:
        k = max(1, player.width // 300)
        a = player.getchannel("A").resize((max(1, player.width // k), max(1, player.height // k)))
        a = a.point(lambda v: 255 if v >= 60 else 0)
        bb = a.getbbox()
        if not bb:
            return None
        fig_h = bb[3] - bb[1]
        band = a.crop((0, bb[1] + int(fig_h * 0.18), a.width, bb[1] + int(fig_h * 0.62)))
        px = band.load()
        centres = []                                  # middle of the widest solid run on each row
        for y in range(band.height):
            best, start, best_c = 0, None, None
            for x in range(band.width + 1):
                solid = x < band.width and px[x, y]
                if solid and start is None:
                    start = x
                elif not solid and start is not None:
                    if x - start > best:
                        best, best_c = x - start, (start + x) / 2
                    start = None
            if best_c is not None:
                centres.append(best_c)
        if not centres:
            return None
        centres.sort()
        return centres[len(centres) // 2] * k
    except Exception:
        return None


def _player_center_x(player):
    """Where the player's middle is. The head is the best guide (a bat, helmet, trophy or raised
    arm never changes where the head is); the middle of the body is the check and the fallback,
    in case the head guess lands somewhere odd."""
    body = _body_center_x(player)
    head = _head_center_x(player)
    if head is None:
        return body
    if body is None or abs(head - body) <= player.width * HEAD_BODY_MAX_GAP:
        return head
    return body


def _head_center_x(player):
    info = _head_info(player)
    return info[1] if info else None


def _head_info(player):
    """(top y, centre x) of the head inside the cutout.

    1. The lower body (60-95% down) is measured first: its middle and width are the anchor.
    2. From the top, the head is the first solid part that is wide enough (a raised arm, finger or
       bat is thin), stays wide for a while, and sits above the body (not off to one side, like a
       trophy or helmet held high).
    3. The middle of the head rows is used, stopping where the shoulders begin."""
    try:
        k = max(1, player.width // 240)                       # work small, it's only a measurement
        a = player.getchannel("A").resize((max(1, player.width // k), max(1, player.height // k)))
        w, h = a.size
        px = a.load()
        runs = []                                             # every solid run on each row: (width, centre)
        for y in range(h):
            row, start = [], None
            for x in range(w + 1):
                solid = x < w and px[x, y] >= 40
                if solid and start is None:
                    start = x
                elif not solid and start is not None:
                    row.append((x - start, (start + x) / 2))
                    start = None
            runs.append(row)
        filled = [y for y, r in enumerate(runs) if r]
        if not filled:
            return None
        top, bottom = filled[0], filled[-1]
        fig_h = bottom - top + 1
        # lower body: the full solid span of each row (two legs count as one body)
        lower = []
        for r in runs[top + int(fig_h * 0.6): top + int(fig_h * 0.95)]:
            if r:
                left = min(bc - bw / 2 for bw, bc in r)
                right = max(bc + bw / 2 for bw, bc in r)
                lower.append((right - left, (left + right) / 2))
        if not lower:
            return None
        body_w = sorted(bw for bw, _ in lower)[len(lower) // 2]
        body_c = sorted(bc for _, bc in lower)[len(lower) // 2]
        need = max(3, body_w * HEAD_MIN_WIDTH)                # a head is at least this wide
        reach = body_w * 0.45                                 # ... and sits above the body
        hold = max(3, int(fig_h * 0.06))                      # ... for at least this many rows

        def head_run(y):
            ok = [(bw, bc) for bw, bc in runs[y] if bw >= need and abs(bc - body_c) <= reach]
            return min(ok, key=lambda r: abs(r[1] - body_c)) if ok else None

        for y in range(top, top + int(fig_h * 0.6)):
            if all(head_run(yy) for yy in range(y, min(h, y + hold))):
                band = []                                     # head rows only, stop at the shoulders
                for yy in range(y, min(h, y + int(fig_h * 0.12))):
                    r = head_run(yy)
                    if r is None or r[0] > body_w * HEAD_MAX_WIDTH:
                        break
                    band.append(r[1])
                if len(band) < 3:
                    band = [head_run(yy)[1] for yy in range(y, min(h, y + 3)) if head_run(yy)]
                band.sort()
                if not band:
                    return None
                hc = band[len(band) // 2]
                head_top = y                                  # climb to the real top of the head (hair)
                while head_top - 1 >= top and any(abs(bc - hc) <= bw / 2 + 1 for bw, bc in runs[head_top - 1]):
                    head_top -= 1
                return (head_top * k, hc * k)
        return None
    except Exception:
        return None


def _draw_logo_behind(canvas, player, pos):
    """Faint Rush Cricket logo behind the player: fixed in the middle (default) or following the player."""
    if not SHOW_LOGO:
        return
    logo = _logo_layer()
    if logo is None:
        return
    size = logo.width
    cx, cy = LOGO_CENTER[0] * S, LOGO_CENTER[1] * S
    if LOGO_FOLLOW_PLAYER:
        try:
            a = player.getchannel("A").point(lambda v: 255 if v >= 40 else 0)
            head = a.crop((0, 0, a.width, max(1, int(a.height * 0.20))))   # arms / bats don't pull it sideways
            bb = head.getbbox() or a.getbbox()
            if bb:
                cx = pos[0] + (bb[0] + bb[2]) / 2
                cy = min(pos[1] + player.height * LOGO_FOLLOW_Y, PANEL_TOP * S - size / 2 + 90 * S)
        except Exception:
            pass
    canvas.alpha_composite(logo, (int(cx - size / 2), int(cy - size / 2)))


def _draw_name(canvas, card_row):
    name = str(card_row["displayname"] or "").strip().upper()
    if not name:
        return
    d = ImageDraw.Draw(canvas)
    parts = name.split()
    first, last = (" ".join(parts[:-1]), parts[-1]) if len(parts) > 1 else ("", parts[0])
    bold = ci.FONT_NAME if ci.FONT_NAME.is_file() else ci.FONT_DISPLAY_BOLD
    x, max_w = 68, 430          # stays left of the (centred) head; long names shrink
    last_font = _fit(d, last, bold, 92, max_w)
    if first:
        first_font = _fit(d, first, ci.FONT_LABEL, 70, max_w)
        _shadow_text(canvas, _q(x, 150), first, first_font, WHITE)
        _shadow_text(canvas, _q(x, 248), last, last_font, WHITE)
    else:
        _shadow_text(canvas, _q(x, 200), last, last_font, WHITE)


def _spaced(draw, xy, text, font, fill, spacing):
    """Centre-anchored text with extra letter spacing (output px)."""
    widths = [draw.textlength(ch, font=font) for ch in text]
    total = sum(widths) + spacing * S * (len(text) - 1)
    x = xy[0] - total / 2
    for ch, w in zip(text, widths):
        draw.text((x, xy[1]), ch, font=font, fill=fill, anchor="lm")
        x += w + spacing * S


BADGE_POS = (112, 305)   # playstyle badge: top-left, under the brand and event tag
BADGE_BOX = 116
ROLE_ICON_BOX = 104      # role icon left of the OVR hexagon
PANEL_SHOW_BG = True     # stats panel shows the card background (texture / photo) under a theme tint
PANEL_BG_MIX = 0.42      # how much of the background shows in the panel (0 = flat colour)
PANEL_BG_THEMES = ("icon",)   # only these themes get the textured panel; the rest stay plain


def _fade_for(card_row, st):
    """Dark fade above the stats panel. Clear panel: only a light fade, so the area above stays bright too."""
    if str(ci._col(card_row, "panel_mode", "") or "").lower() == "clear":
        return st["fade"].point(lambda v: int(v * 0.22))
    return st["fade"]


def _is_full(card_row) -> bool:
    """Cards of an event with its own background use the full rectangle (no cut corners)."""
    return (bool(ci._col(card_row, "own_bg")) or bool((_event(card_row) or {}).get("bg")) or _is_winter(card_row)) \
        and _card_bg(card_row) is not None


def _full_panel() -> Image.Image:
    hit = _PREMIUM.get("full_panel")
    if hit is None:
        hit = Image.new("L", (W, H), 0)
        d = ImageDraw.Draw(hit)
        d.rounded_rectangle((_q(30, PANEL_TOP), _q(OUT_W - 30, OUT_H - 30)), radius=22 * S, fill=255)
        d.rectangle((_q(30, PANEL_TOP), _q(OUT_W - 30, PANEL_TOP + 30)), fill=255)
        _PREMIUM["full_panel"] = hit
    return hit


def _full_mask() -> Image.Image:
    """Rounded rectangle mask, no cut corners (built once)."""
    hit = _PREMIUM.get("full_mask")
    if hit is None:
        hit = Image.new("L", (W, H), 0)
        ImageDraw.Draw(hit).rounded_rectangle((0, 0, W - 1, H - 1), radius=RADIUS * S, fill=255)
        _PREMIUM["full_mask"] = hit
    return hit


def _snowflake(d, cx, cy, r, col):
    for k in range(6):
        a = math.radians(90 + k * 60)
        ex, ey = cx + math.cos(a) * r, cy - math.sin(a) * r
        d.line([_q(cx, cy), _q(ex, ey)], fill=col, width=3 * S)
        for f in (0.45, 0.72):
            bx, by = cx + math.cos(a) * r * f, cy - math.sin(a) * r * f
            for side in (-1, 1):
                b = a + side * math.radians(42)
                d.line([_q(bx, by), _q(bx + math.cos(b) * r * 0.32, by - math.sin(b) * r * 0.32)], fill=col, width=2 * S)
    d.ellipse((_q(cx - 3, cy - 3), _q(cx + 3, cy + 3)), fill=col)


def _frost_branch(d, x, y, ang, length, depth, rnd, alpha):
    if depth == 0 or length < 6:
        return
    ex, ey = x + math.cos(ang) * length, y + math.sin(ang) * length
    d.line([_q(x, y), _q(ex, ey)], fill=(230, 244, 255, alpha), width=max(1, depth) * S // 2 + 1)
    for t in (0.35, 0.6, 0.85):
        bx, by = x + (ex - x) * t, y + (ey - y) * t
        for side in (-1, 1):
            _frost_branch(d, bx, by, ang + side * math.radians(55 + rnd.uniform(-10, 10)),
                          length * 0.38, depth - 1, rnd, int(alpha * 0.85))


def _glass_panel(canvas, st, accent, raw_bg=None, icy=True):
    """Frosted ice-glass stats panel: the background shows through (blurred, darkened), frost in the
    top corners, a glowing icy border and a snowflake."""
    import random
    m = st["panel"]
    box = m.getbbox()
    if not box:
        return
    src = raw_bg if raw_bg is not None else canvas
    if src.size != canvas.size:
        src = src.resize(canvas.size, Image.LANCZOS)
    region = src.crop(box).convert("RGB")
    small = region.resize((max(1, region.width // 3), max(1, region.height // 3)), Image.BILINEAR)
    blur = small.filter(ImageFilter.GaussianBlur(1.5)).resize(region.size, Image.BICUBIC)
    tint = (8, 20, 48) if icy else tuple(max(0, int(c * 0.12)) for c in accent)
    dark = Image.blend(blur, Image.new("RGB", region.size, tint), 0.45 if icy else 0.5)
    glass = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    glass.paste(dark, box[:2])
    canvas.paste(glass, (0, 0), m)
    top = box[1]
    # soft icy light from the top of the glass
    shine = Image.new("L", canvas.size, 0)
    sd = ImageDraw.Draw(shine)
    for k in range(0, int(150 * S)):
        sd.line((0, top + k, W, top + k), fill=int(40 * (1 - k / (150 * S)) ** 1.5))
    canvas.paste((150, 210, 255, 255) if icy else accent + (255,), (0, 0), ImageChops.multiply(shine, m))
    if not icy:                                   # warm glass (event themes): accent border, no frost / snowflake
        edge = ImageChops.subtract(m, m.filter(ImageFilter.MinFilter(5)))
        glow = edge.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(9 * S))
        canvas.paste(accent + (255,), (0, 0), glow.point(lambda v: min(255, v * 2)))
        canvas.paste(tuple(min(255, c + 60) for c in accent) + (255,), (0, 0), edge)
        return

    deco = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    dd = ImageDraw.Draw(deco)
    rnd = random.Random(7)
    x0, y0 = box[0] / S, box[1] / S
    x1, y1 = box[2] / S, box[3] / S
    # frost creeping in from the two top corners
    for k in range(3):
        _frost_branch(dd, x0 + 6, y0 + 8, math.radians(18 + k * 26), 64 + rnd.uniform(0, 20), 3, rnd, 85)
        _frost_branch(dd, x1 - 6, y0 + 8, math.radians(162 - k * 26), 64 + rnd.uniform(0, 20), 3, rnd, 85)
    deco = deco.filter(ImageFilter.GaussianBlur(0.6 * S))
    canvas.alpha_composite(deco)

    # glowing icy border around the glass
    edge = ImageChops.subtract(m, m.filter(ImageFilter.MinFilter(5)))
    glow = edge.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.GaussianBlur(9 * S))
    canvas.paste((80, 190, 255, 255), (0, 0), glow.point(lambda v: min(255, v * 3)))
    canvas.paste((210, 240, 255, 255), (0, 0), edge)

    # snowflake at the bottom centre
    sf = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sfd = ImageDraw.Draw(sf)
    cx, cy = OUT_W / 2, y1 - 30
    _snowflake(sfd, cx, cy, 22, (235, 248, 255, 255))
    for side in (-1, 1):
        sfd.line([_q(cx + side * 34, cy), _q(cx + side * 230, cy)], fill=(170, 225, 255, 200), width=2 * S)
        sfd.line([_q(cx + side * 230, cy), _q(cx + side * 250, cy - 10)], fill=(170, 225, 255, 200), width=2 * S)
    canvas.paste((120, 210, 255, 255), (0, 0), sf.getchannel("A").filter(ImageFilter.GaussianBlur(6 * S)))
    canvas.alpha_composite(sf)


def _clear_panel(canvas, st, accent, raw_bg):
    """Panel with the card background exactly as it is (no blur, no colour tint), thin accent border."""
    m = st["panel"]
    src = raw_bg if raw_bg.size == canvas.size else raw_bg.resize(canvas.size, Image.LANCZOS)
    canvas.paste(src.convert("RGBA"), (0, 0), m)
    edge = ImageChops.subtract(m, m.filter(ImageFilter.MinFilter(5)))
    canvas.paste(accent + (255,), (0, 0), edge)


def _panel_fill(themed):
    """Theme gradient, or the card background mirrored into the panel and tinted in the theme colour."""
    grad = themed["panel_fill"]
    raw = themed.get("raw_bg")
    if not PANEL_SHOW_BG or raw is None:
        return grad
    top = int(PANEL_TOP * S)
    h = H - top
    # mirror the brighter middle of the background (sky / stadium) down into the panel
    src = raw.crop((0, top - h - int(260 * S), W, top - int(260 * S))).transpose(Image.FLIP_TOP_BOTTOM)
    src = ImageOps.autocontrast(src.convert("L"), cutoff=1)
    tinted = Image.new("RGB", (W, h))
    g = grad.crop((0, top, W, H))
    # multiply-style tint: theme colour keeps the panel readable, the photo adds grain and detail
    lit = ImageChops.multiply(g, Image.merge("RGB", (src, src, src)).point(lambda v: int(80 + v * 0.95)))
    lit = ImageChops.add(lit, g.point(lambda v: v // 3))
    tinted.paste(Image.blend(g, lit, PANEL_BG_MIX * 2 if PANEL_BG_MIX < 0.5 else 1.0), (0, 0))
    out = grad.copy()
    out.paste(tinted, (0, top))
    return out


def _draw_panel(canvas, card_row, role, accent, themed, num_grad=None):
    st = _static()
    if _is_full(card_row):
        st = dict(st, panel=_full_panel())
    acc = accent + (255,)
    dim = accent + (150,)

    # panel body: the card's own background shows through, tinted in the theme colour
    ev = _event(card_row) or {}
    own_glass = bool(ci._col(card_row, "own_glass", 0)) if ci._col(card_row, "own_bg") else None
    glass_on = own_glass if own_glass is not None else (ev.get("panel_glass") or _is_winter(card_row))
    mode = str(ci._col(card_row, "panel_mode", "") or "").lower()
    if mode == "normal":
        glass_on = False
    elif mode == "glass":
        glass_on = True
    if mode == "tint":                           # transparent: dark theme panel, photo shows through a little
        canvas.paste((0, 0, 0, 255), (0, 0), st["panel"].point(lambda v: int(v * 0.42)))   # neutral, no theme colour
    elif mode == "clear" and themed.get("raw_bg") is not None:
        _clear_panel(canvas, st, accent, themed["raw_bg"])
    elif glass_on and themed.get("raw_bg") is not None:
        _glass_panel(canvas, st, accent, themed["raw_bg"], icy=_is_winter(card_row))
    else:
        canvas.paste(_panel_fill(themed), (0, 0), st["panel"].point(lambda v: int(v * 0.93)))

    fx = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(fx)
    y = PANEL_TOP
    # neon glow above the straight top line
    fd.rectangle((_q(PANEL_SIDE + 20, y - 6), _q(OUT_W - PANEL_SIDE - 20, y + 2)), fill=accent + (170,))
    fx = fx.filter(ImageFilter.GaussianBlur(14 * S))
    fd = ImageDraw.Draw(fx)
    # dividers (fade in from the top)
    for x in (305, 732):
        for k in range(0, 200, 2):
            a = int(60 * min(1.0, k / 60) * min(1.0, (200 - k) / 60))
            fd.line([_q(x, 1215 + k), _q(x, 1217 + k)], fill=(255, 255, 255, a), width=2 * S)
    canvas.alpha_composite(fx)
    del fx

    d = ImageDraw.Draw(canvas)
    # straight accent line + thin light line under it
    d.line([_q(PANEL_SIDE, y), _q(OUT_W - PANEL_SIDE, y)], fill=acc, width=5 * S)
    d.line([_q(PANEL_SIDE + 30, y + 9), _q(OUT_W - PANEL_SIDE - 30, y + 9)], fill=(255, 255, 255, 40), width=1 * S)

    # role word in an accent pill sitting on the line
    word = ROLE_CARD_WORD.get(ci._col(card_row, "role")) or ROLE_CARD_WORD.get(role, role)
    pf = _fit(d, word, ci.FONT_LABEL, 34, 330)
    tw = d.textlength(word, font=pf) / S + 3 * (len(word) - 1)
    pw, ph = tw + 64, 54
    d.rounded_rectangle((_q(518 - pw / 2, y - ph / 2), _q(518 + pw / 2, y + ph / 2)),
                        radius=int(ph / 2 * S), fill=acc)
    _spaced(d, _q(518, y + 1), word, pf, (8, 11, 24, 255), 3)

    # batting / bowling (main skill on the left)
    bat, bowl = card_row["bat"], card_row["bowl"]
    is_batter = role in ("BAT", "WK") or (role == "AR" and bat >= bowl)
    left = (bat, "BATTING") if is_batter else (bowl, "BOWLING")
    right = (bowl, "BOWLING") if is_batter else (bat, "BATTING")
    num_f = _font(ci.FONT_DISPLAY_BOLD, 175)
    lab_f = _font(ci.FONT_LABEL, 30)
    if mode in ("clear", "tint"):                # clear / transparent panel: dark soft shadow behind every label / number
        sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        sd_ = ImageDraw.Draw(sh)
        for cx, (val, lab) in ((172, left), (865, right)):
            sd_.text(_q(cx, 1300), str(val), font=num_f, fill=(0, 0, 0, 200), anchor="mm")
            _spaced(sd_, _q(cx, 1410), lab, lab_f, (0, 0, 0, 255), 4)
        _spaced(sd_, _q(518, 1410), "OVR", lab_f, (0, 0, 0, 255), 4)
        sh = sh.filter(ImageFilter.MaxFilter(5)).filter(ImageFilter.GaussianBlur(7 * S))
        canvas.alpha_composite(sh)
        canvas.alpha_composite(sh)
    for cx, (val, lab) in ((172, left), (865, right)):
        if num_grad:
            _shadow_text(canvas, _q(cx, 1300), str(val), num_f, (0, 0, 0, 0), anchor="mm", blur=5, alpha=200)
            _grad_text(canvas, _q(cx, 1300), str(val), num_f, num_grad[0], num_grad[1], anchor="mm")
        else:
            _shadow_text(canvas, _q(cx, 1300), str(val), num_f, acc, anchor="mm", blur=5, alpha=200)
        d = ImageDraw.Draw(canvas)
        _spaced(d, _q(cx, 1410), lab, lab_f, (225, 230, 240, 255), 4)

    # OVR: double-ring hexagon in the centre
    cx, cy, r = 518, 1300, 96
    hexa = _hexagon(cx, cy, r)
    d.polygon(hexa, fill=themed["hex"])
    d.line(hexa + [hexa[0]], fill=acc, width=6 * S, joint="curve")
    inner = _hexagon(cx, cy, r - 14)
    d.line(inner + [inner[0]], fill=dim, width=2 * S, joint="curve")
    _shadow_text(canvas, _q(cx, cy - 2), str(card_row["ovr"]), _font(ci.FONT_DISPLAY_BOLD, 118), WHITE,
                 anchor="mm", blur=4, alpha=200)
    d = ImageDraw.Draw(canvas)
    _spaced(d, _q(cx, 1410), "OVR", lab_f, (225, 230, 240, 255), 4)

    # role icon (left of the hexagon), flag (right); playstyle badge sits top-right of the card
    try:
        import role_icons
        icon = role_icons.get_icon(ci._col(card_row, "role") or role, ci._col(card_row, "bowling_type"))
        if icon is not None:
            ci._draw_logo(canvas, icon, _q(378, 1300), 0, 0, 100, box=ROLE_ICON_BOX * S)
    except Exception:
        pass
    try:
        flag = ci._load_country_logo(ci._col(card_row, "country"))
        if flag is not None:
            ci._draw_logo(canvas, flag, _q(656, 1300), 0, 0, 100, box=76 * S)
        else:
            country = str(ci._col(card_row, "country", "") or "").upper().strip()
            if country:
                words = country.split()
                # long names go on two lines (PAPUA NEW / GUINEA) instead of being cut off
                lines = [country] if len(words) == 1 or len(country) <= 10 else \
                    [" ".join(words[:(len(words) + 1) // 2]), " ".join(words[(len(words) + 1) // 2:])]
                f = min((_fit(d, ln, ci.FONT_LABEL, 24, 110) for ln in lines), key=lambda x: x.size)
                step = f.size / S + 4
                y0 = 1300 - step * (len(lines) - 1) / 2
                for k, ln in enumerate(lines):
                    d.text(_q(656, y0 + k * step), ln, font=f, fill=WHITE, anchor="mm")
    except Exception:
        pass
    try:
        badge = ci._load_playstyle_badge(card_row, 1)
        if badge is not None:
            ci._draw_logo(canvas, badge, _q(*BADGE_POS), 0, 0, 100, box=BADGE_BOX * S)
    except Exception:
        pass


def _draw_tag(canvas, text, accent):
    """Small event tag top-right (DIWALI, END OF AN ERA ...)."""
    d = ImageDraw.Draw(canvas)
    f = _fit(d, text, ci.FONT_LABEL, 26, 330)
    tw = d.textlength(text, font=f) / S + 2.5 * (len(text) - 1)
    x1, y = OUT_W - 60, 92
    d.rounded_rectangle((_q(x1 - tw - 36, y - 22), _q(x1, y + 22)), radius=22 * S,
                        outline=accent + (255,), width=3 * S, fill=(0, 0, 0, 255))
    _spaced(d, _q(x1 - tw / 2 - 18, y + 1), text, f, accent + (255,), 2.5)


# ── v2 layout ────────────────────────────────────────────────────────────
ROLE_SHORT = {"BAT": "BAT", "WK": "WK", "AR": "AR", "BOWL": "BOWL"}


def _v2_diagonals(canvas, accent):
    fx = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    fd = ImageDraw.Draw(fx)
    for off, a in ((0, 200), (34, 90)):
        fd.polygon([_q(OUT_W + 40 - off, 300 + off), _q(OUT_W - 300 - off, -40 + off),
                    _q(OUT_W - 312 - off, -40 + off), _q(OUT_W + 40 - off, 312 + off)], fill=accent + (a,))
    canvas.alpha_composite(fx)


def _v2_gem(canvas, card_row, role, accent, themed, tag):
    gx, gy, r = 150, 175, 98
    gem = [_q(gx, gy - r * 1.18), _q(gx + r, gy - r * 0.45), _q(gx + r, gy + r * 0.55), _q(gx, gy + r * 1.22),
           _q(gx - r, gy + r * 0.55), _q(gx - r, gy - r * 0.45)]
    sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ImageDraw.Draw(sh).polygon(gem, fill=(0, 0, 0, 170))
    canvas.alpha_composite(sh.filter(ImageFilter.GaussianBlur(14 * S)))
    del sh
    d = ImageDraw.Draw(canvas)
    d.polygon(gem, fill=themed["hex"])
    d.line(gem + [gem[0]], fill=accent + (255,), width=6 * S, joint="curve")
    d.text(_q(gx, gy - 14), str(card_row["ovr"]), font=_font(ci.FONT_DISPLAY_BOLD, 124), fill=WHITE, anchor="mm")
    d.line([_q(gx - r * 0.55, gy + r * 0.52), _q(gx + r * 0.55, gy + r * 0.52)], fill=accent + (150,), width=2 * S)
    word = ROLE_SHORT.get(role, str(role)[:4])
    _spaced(d, _q(gx, gy + r * 0.84), word, _font(ci.FONT_LABEL, 24), accent + (255,), 3)
    if tag:
        f = _fit(d, tag, ci.FONT_LABEL, 24, 260)
        tw = d.textlength(tag, font=f) / S + 2.5 * (len(tag) - 1)
        y = gy + r * 1.42
        d.rounded_rectangle((_q(gx - tw / 2 - 18, y), _q(gx + tw / 2 + 18, y + 40)), radius=20 * S,
                            outline=accent + (255,), width=3 * S, fill=(0, 0, 0, 255))
        _spaced(d, _q(gx, y + 21), tag, f, accent + (255,), 2.5)


def _v2_name(canvas, card_row):
    name = str(card_row["displayname"] or "").strip().upper()
    if not name:
        return
    d = ImageDraw.Draw(canvas)
    bold = ci.FONT_NAME if ci.FONT_NAME.is_file() else ci.FONT_DISPLAY_BOLD
    f = _fit(d, name, bold, 84, 880)
    gap = 40 if V2_STATS == "bars" else 62          # numbers panel: leave room for the role pill
    _shadow_text(canvas, (W / 2, (PANEL_TOP - gap) * S), name, f, WHITE, anchor="ms", blur=7, alpha=210)


def _v2_panel(canvas, card_row, role, accent, themed):
    st = _static()
    canvas.paste(themed["panel_fill"], (0, 0), st["panel"].point(lambda v: int(v * 0.93)))
    d = ImageDraw.Draw(canvas)
    d.line([_q(30, PANEL_TOP), _q(OUT_W - 30, PANEL_TOP)], fill=accent + (255,), width=4 * S)

    bat, bowl = int(card_row["bat"] or 0), int(card_row["bowl"] or 0)
    lf, nf = _font(ci.FONT_LABEL, 32), _font(ci.FONT_DISPLAY_BOLD, 66)
    track = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    td = ImageDraw.Draw(track)
    rows = [("BAT", bat), ("BOWL", bowl)]
    for i, (_, val) in enumerate(rows):
        y = PANEL_TOP + 52 + i * 74
        td.rounded_rectangle((_q(215, y - 12), _q(790, y + 12)), radius=12 * S, fill=(255, 255, 255, 30))
    canvas.alpha_composite(track)
    del track
    d = ImageDraw.Draw(canvas)
    top = max(bat, bowl)
    for i, (lab, val) in enumerate(rows):
        y = PANEL_TOP + 52 + i * 74
        ws = [d.textlength(c, font=lf) for c in lab]
        x = 80 * S
        for c, w in zip(lab, ws):
            d.text((x, y * S), c, font=lf, fill=(215, 222, 235, 255), anchor="lm")
            x += w + 3 * S
        fill_x = 215 + (790 - 215) * max(0.05, min(1.0, val / 100))
        d.rounded_rectangle((_q(215, y - 12), _q(fill_x, y + 12)), radius=12 * S, fill=accent + (255,))
        d.text(_q(890, y + 2), str(val), font=nf, fill=(accent + (255,)) if val >= top else WHITE, anchor="mm")

    # footer: flag + country (left), playstyle badge + name (right)
    fy = OUT_H - 82
    country = str(ci._col(card_row, "country", "") or "").strip()
    tx = 100
    try:
        flag = ci._load_country_logo(country)
        if flag is not None:
            ci._draw_logo(canvas, flag, _q(142, fy), 0, 0, 100, box=84 * S)
            tx = 200
    except Exception:
        pass
    d = ImageDraw.Draw(canvas)
    if country:
        d.text(_q(tx, fy), country.upper(), font=_fit(d, country.upper(), ci.FONT_LABEL, 34, 330),
               fill=(215, 222, 235, 255), anchor="lm")
    style = ci._col(card_row, "playstyle1")
    try:
        badge = ci._load_playstyle_badge(card_row, 1)
        if badge is not None:
            ci._draw_logo(canvas, badge, _q(OUT_W - 122, fy), 0, 0, 100, box=104 * S)
            d = ImageDraw.Draw(canvas)
            if style:
                txt = str(style).upper()
                d.text(_q(OUT_W - 192, fy), txt, font=_fit(d, txt, ci.FONT_LABEL, 32, 330),
                       fill=accent + (255,), anchor="rm")
    except Exception:
        pass


V2_STATS = "numbers"     # "numbers" = big BATTING / OVR / BOWLING panel, "bars" = gem + progress bars


SHOW_BRAND = True        # Rush Cricket logo + name in the top-left corner
_BRAND: list = []


def _brand_logo():
    """Round Rush Cricket logo (rush_logo.png if present, else cut from starter_bg.png), built once."""
    if _BRAND:
        return _BRAND[0]
    lg = None
    try:
        if LOGO_FILE.exists():
            lg = Image.open(LOGO_FILE).convert("RGBA")
        else:
            src = Image.open(LOGO_SRC).convert("RGB")
            k = src.width / 1254
            cx, cy, r = (v * k for v in LOGO_SRC_CIRCLE)
            r *= 0.97
            lg = src.crop((int(cx - r), int(cy - r), int(cx + r), int(cy + r))).convert("RGBA")
        m = Image.new("L", (lg.width * 4, lg.height * 4), 0)
        ImageDraw.Draw(m).ellipse((0, 0, m.width - 1, m.height - 1), fill=255)
        lg.putalpha(ImageChops.multiply(lg.getchannel("A"), m.resize(lg.size, Image.LANCZOS)))
    except Exception as e:
        print(f"[card_full] brand logo unavailable ({type(e).__name__}: {e})")
        lg = None
    _BRAND.append(lg)
    return lg


def _v2_brand(canvas):
    """Logo + RUSH / CRICKET in the top-left corner."""
    lg = _brand_logo()
    x, y, size = 58, 50, 104
    if lg is not None:
        L = lg.resize((size * S, size * S), Image.LANCZOS)
        sh = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(sh).ellipse((_q(x - 3, y - 1), _q(x + size + 3, y + size + 5)), fill=(0, 0, 0, 150))
        canvas.alpha_composite(sh.filter(ImageFilter.GaussianBlur(8 * S)))
        del sh
        ImageDraw.Draw(canvas).ellipse((_q(x - 4, y - 4), _q(x + size + 4, y + size + 4)),
                                       outline=(246, 248, 252, 255), width=3 * S)
        canvas.alpha_composite(L, _q(x, y))
    tx = x + size + 20
    d = ImageDraw.Draw(canvas)
    d.text(_q(tx, y + 40), "RUSH", font=_font(ci.FONT_DISPLAY_BOLD, 44), fill=WHITE, anchor="lm")
    d.text(_q(tx, y + 80), "CRICKET", font=_font(ci.FONT_LABEL, 28), fill=(215, 222, 235, 255), anchor="lm")


def _v2_tag(canvas, text, accent):
    """Small event tag in the top-left corner (ICON, HALLOWEEN ...), under the brand if shown."""
    d = ImageDraw.Draw(canvas)
    f = _fit(d, text, ci.FONT_LABEL, 28, 380)
    tw = d.textlength(text, font=f) / S + 2.5 * (len(text) - 1)
    x0, y = 62, (200 if SHOW_BRAND else 72)
    d.rounded_rectangle((_q(x0, y - 24), _q(x0 + tw + 40, y + 24)), radius=24 * S,
                        outline=accent + (255,), width=3 * S, fill=(0, 0, 0, 255))
    _spaced(d, _q(x0 + 20 + tw / 2, y + 1), text, f, accent + (255,), 2.5)


SIDE_TAG_BOX = (995, 757, 161)   # centre x, centre y, length: same spot as the text printed on the S2 background


def _v2_side_tag(canvas, text, box=None):
    """Spaced text standing on the right edge, read bottom to top (Season 2), instead of the corner pill.
    Drawn exactly where the Season 2 card background prints it, so it never shows twice."""
    cx, cy, length = box or SIDE_TAG_BOX
    size = 34
    for _ in range(12):                                   # fit the spaced text to the target length
        f = _font(ci.FONT_LABEL, size)
        sp = size * 0.3 * S
        widths = [f.getlength(c) for c in text]
        tw = sum(widths) + sp * (len(text) - 1)
        if abs(tw / S - length) < 3:
            break
        size *= length / (tw / S)
    th_ = int(size * 1.6 * S)
    strip = Image.new("RGBA", (int(tw) + 8, th_), (0, 0, 0, 0))
    shadow = strip.copy()
    d, sd = ImageDraw.Draw(strip), ImageDraw.Draw(shadow)
    x = 4
    for c, w in zip(text, widths):
        sd.text((x + 2 * S, th_ / 2 + 2 * S), c, font=f, fill=(0, 0, 30, 190), anchor="lm")
        d.text((x, th_ / 2), c, font=f, fill=(255, 255, 255, 250), anchor="lm")
        x += w + sp
    strip = Image.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(2 * S)), strip).rotate(90, expand=True)
    canvas.alpha_composite(strip, (int(cx * S - strip.width / 2), int(cy * S - strip.height / 2)))


def _build_v2(card_row, fg_image, role, st, th, themed, accent, canvas):
    if not th.get("style_bg"):              # the Signature backdrop has its own light lines
        _v2_diagonals(canvas, accent)
    _draw_player(canvas, card_row, fg_image)
    canvas.paste((4, 6, 14, 255), (0, 0), _fade_for(card_row, st))
    _v2_name(canvas, card_row)
    if V2_STATS == "bars":
        _v2_gem(canvas, card_row, role, accent, themed, th["tag"])
        _v2_panel(canvas, card_row, role, accent, themed)
    else:
        if SHOW_BRAND:
            _v2_brand(canvas)
        if th.get("side_tag"):
            _v2_side_tag(canvas, th["side_tag"], th.get("side_tag_box"))
        elif th["tag"]:
            _v2_tag(canvas, th["tag"], accent)
        _draw_panel(canvas, card_row, role, accent, themed)
    _draw_border(canvas, card_row)


# Border line of a card (/cardmaker or /editcard border). Default white; "none" = no line.
BORDER_COLOURS = {"white": (246, 248, 252), "yellow": (255, 214, 40), "green": (60, 200, 110),
                  "blue": (70, 150, 255)}


def _draw_border(canvas, card_row) -> None:
    style = str(ci._col(card_row, "border_style", "") or "white").strip().lower()
    if style == "none" or ci._col(card_row, "card_shape", None):     # a /cardshape outline draws its own line
        return
    m = Image.new("L", canvas.size, 0)
    dm = ImageDraw.Draw(m)
    if _is_full(card_row):
        dm.rounded_rectangle((_q(20, 20), _q(OUT_W - 20, OUT_H - 20)), radius=26 * S, outline=255, width=5 * S)
    else:
        dm.line(_v2_outline(20) + [_v2_outline(20)[0]], fill=255, width=5 * S, joint="curve")
    if style == "gold":                       # shiny gold: light-to-dark gold across the card + soft glow
        g = Image.linear_gradient("L").resize(canvas.size).rotate(35, expand=False)
        fill = Image.merge("RGB", (g.point(lambda v: 205 + v // 5), g.point(lambda v: 150 + v // 3),
                                   g.point(lambda v: 60 + v // 3)))
        glow = m.resize((W // 4, H // 4)).filter(ImageFilter.GaussianBlur(3)).resize((W, H))
        canvas.paste((236, 186, 80), (0, 0), glow.point(lambda v: int(v * 0.6)))
    else:
        fill = BORDER_COLOURS.get(style, BORDER_COLOURS["white"])
    canvas.paste(fill, (0, 0), m)


# ── premium styles: "neon" (Retro Star) and "gold" (Black & Gold) ─────────────────────────
# Same layout as v2 (brand, tag, name, BATTING / OVR / BOWLING panel), with extras:
# coloured rim light + aura around the player, gradient numbers, a glowing name,
# a holographic (neon) or gold double frame, and a soft foil sheen.
NEON_RIM = ((255, 70, 210), (70, 220, 255))          # left light, right light
NEON_GRAD = ((255, 120, 225), (120, 225, 255))       # numbers: top -> bottom
GOLD_RIM = ((255, 214, 120), (255, 214, 120))
GOLD_GRAD = ((255, 240, 190), (205, 150, 55))
CINZEL = Path(__file__).with_name("cinzel.ttf")
_PREMIUM: dict = {}


def _grad_text(canvas, xy, text, font, top, bottom, anchor="mm"):
    """Text filled with a vertical gradient (top colour -> bottom colour)."""
    mask = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(mask).text(xy, text, font=font, fill=255, anchor=anchor)
    bb = mask.getbbox()
    if not bb:
        return
    h = bb[3] - bb[1]
    col = Image.new("RGB", (1, max(1, h)))
    for y in range(h):
        t = y / max(1, h - 1)
        col.putpixel((0, y), tuple(int(top[k] + (bottom[k] - top[k]) * t) for k in range(3)))
    fill = col.resize((bb[2] - bb[0], h), Image.NEAREST).convert("RGBA")
    fill.putalpha(mask.crop(bb))
    canvas.alpha_composite(fill, bb[:2])


def _premium_player_fx(canvas, player, pos, style):
    """Aura behind the player + coloured edge light (pink / cyan for neon, gold for gold)."""
    a = player.getchannel("A")
    rim = NEON_RIM if style == "neon" else GOLD_RIM
    aura_col = rim[0] if style == "neon" else (255, 190, 80)
    aura_a = 0.75 if style == "neon" else 0.4
    # aura: blurred silhouette, done small (fast) and scaled up
    big = Image.new("L", canvas.size, 0)
    big.paste(a, pos)
    small = big.resize((W // 8, H // 8)).filter(ImageFilter.GaussianBlur(8))
    halo = small.resize((W, H)).point(lambda v: int(v * aura_a))
    canvas.paste(aura_col + (255,), (0, 0), halo)
    del big, small, halo
    # rim light, only around the player (cropped region keeps it quick)
    spread, blur, alpha = (9, 7, 0.85) if style == "neon" else (5, 5, 0.6)
    pad = (spread + blur * 3) * S
    x0, y0 = max(0, pos[0] - pad), max(0, pos[1] - pad)
    x1, y1 = min(W, pos[0] + player.width + pad), min(H, pos[1] + player.height + pad)
    if x1 <= x0 or y1 <= y0:
        return
    for dx, col in ((-spread * S, rim[0]), (spread * S, rim[1])):
        m = Image.new("L", (x1 - x0, y1 - y0), 0)
        m.paste(a, (pos[0] - x0 + dx, pos[1] - y0))
        m = m.filter(ImageFilter.GaussianBlur(blur * S)).point(lambda v: int(v * alpha))
        region = canvas.crop((x0, y0, x1, y1))
        region.paste(col + (255,), (0, 0), m)
        canvas.paste(region, (x0, y0))


def _gold_bg() -> Image.Image:
    """Black card with soft gold spotlight, light rays and gold dust (built once)."""
    hit = _PREMIUM.get("gold_bg")
    if hit is not None:
        return hit
    w, h = OUT_W // 2, OUT_H // 2
    img = Image.new("RGB", (w, h))
    px = img.load()
    cx, cy = w / 2, 430 / 2
    for y in range(h):
        for x in range(w):
            ang = math.atan2(y - cy, x - cx)
            dist = math.hypot(x - cx, y - cy)
            base = 14 - 12 * y / h
            rays = (0.5 + 0.5 * math.cos(ang * 18)) ** 6 * max(0.0, 1 - dist / 450)
            spot = max(0.0, 1 - dist / 260) ** 2
            k = rays * 0.35 + spot * 0.55
            px[x, y] = (int(min(255, base + 255 * k)), int(min(255, base * 0.9 + 196 * k)),
                        int(min(255, base * 1.4 + 92 * k)))
    img = img.resize((W, H), Image.BICUBIC).convert("RGBA")
    d = ImageDraw.Draw(img)
    import random
    rnd = random.Random(7)
    for _ in range(140):
        x, y, r = rnd.randint(30, OUT_W - 30), rnd.randint(30, 1100), rnd.uniform(0.8, 2.6)
        d.ellipse((_q(x - r, y - r), _q(x + r, y + r)), fill=(255, 215, 130, rnd.randint(60, 200)))
    _PREMIUM["gold_bg"] = img.convert("RGB")
    return _PREMIUM["gold_bg"]


SIG_BG_FILE = Path(__file__).with_name("signature_bg.jpg")


def _sig_icon_bg() -> Image.Image:
    """Signature Edition backdrop: dark charcoal with a warm gold spotlight behind the player,
    soft light rays, a faint gold cricket ball and gold bokeh (built once)."""
    hit = _PREMIUM.get("sig_icon")
    if hit is not None:
        return hit
    if SIG_BG_FILE.is_file():          # the designed backdrop (gold ball), cover-fitted to the card
        src = Image.open(SIG_BG_FILE).convert("RGB")
        k = max(W / src.width, H / src.height)
        src = src.resize((int(src.width * k + 0.5), int(src.height * k + 0.5)), Image.LANCZOS)
        x0, y0 = (src.width - W) // 2, 0
        _PREMIUM["sig_icon"] = src.crop((x0, y0, x0 + W, y0 + H))
        return _PREMIUM["sig_icon"]
    import numpy as np
    w, h = OUT_W // 2, OUT_H // 2
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    cx, cy = w * 0.5, h * 0.27
    d = np.hypot(xx - cx, yy - cy)
    ang = np.arctan2(yy - cy, xx - cx)
    img = (np.array([30, 27, 30], np.float32) * (1 - yy / h * 0.6)[..., None])
    img += (np.clip(1 - d / (w * 0.80), 0, 1) ** 2)[..., None] * np.array([170, 132, 66])
    rays = (0.5 + 0.5 * np.cos(ang * 16)) ** 10 * np.clip(1 - d / (w * 0.95), 0, 1)
    img += rays[..., None] * np.array([120, 98, 56]) * 0.55
    # faint gold ball with a seam, behind the head
    br = w * 0.30
    bd = np.hypot(xx - cx, yy - cy) / br
    inside = bd < 1
    z = np.sqrt(np.clip(1 - bd ** 2, 0, 1))
    shade = np.clip(0.25 + 0.75 * (z * 0.7 + (-(xx - cx) / br) * 0.25 + (-(yy - cy) / br) * 0.35), 0, 1.1)
    seam = np.exp(-((((xx - cx) * 0.5 + (yy - cy) * 0.87) / br) / 0.03) ** 2)
    spec = np.exp(-(((xx - (cx - br * 0.35)) ** 2 + (yy - (cy - br * 0.40)) ** 2) / (br * 0.22) ** 2))
    stitch = seam * (0.5 + 0.5 * np.cos(np.arctan2(yy - cy, xx - cx) * 70)) ** 4
    ball = (np.array([225, 168, 70]) * shade[..., None] ** 1.4) * (1 - 0.5 * seam[..., None])
    ball += stitch[..., None] * np.array([255, 236, 190]) * 0.6 + spec[..., None] * np.array([255, 245, 215]) * 0.55
    a = (np.clip((1 - bd) * br / 2, 0, 1) * inside * 0.62)[..., None]
    img = img * (1 - a) + ball * a
    out = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB").resize((W, H), Image.BICUBIC)
    lay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dl = ImageDraw.Draw(lay)
    import random
    rnd = random.Random(5)
    for _ in range(46):
        x, y, r = rnd.uniform(20, OUT_W - 20), rnd.uniform(20, 820), rnd.uniform(4, 16)
        dl.ellipse((_q(x - r, y - r), _q(x + r, y + r)), fill=(255, 226, 160, rnd.randint(16, 50)))
    out = out.convert("RGBA")
    out.alpha_composite(lay.filter(ImageFilter.GaussianBlur(2 * S)))
    _PREMIUM["sig_icon"] = out.convert("RGB")
    return _PREMIUM["sig_icon"]


def _sheen_mask() -> Image.Image:
    hit = _PREMIUM.get("sheen")
    if hit is None:
        w, h = OUT_W // 4, OUT_H // 4
        m = Image.new("L", (w, h), 0)
        px = m.load()
        for y in range(h):
            for x in range(w):
                t = (x * 4 * 0.8 + y * 4 * 0.6)
                v = math.exp(-((t - 820) / 120) ** 2) + 0.6 * math.exp(-((t - 1050) / 50) ** 2)
                px[x, y] = int(min(255, v * 255))
        hit = _PREMIUM["sheen"] = m.resize((W, H), Image.BICUBIC)
    return hit


def _holo_fill() -> Image.Image:
    """Rainbow foil gradient for the neon frame (built once)."""
    hit = _PREMIUM.get("holo")
    if hit is None:
        stops = [(0, (255, 80, 200)), (0.25, (120, 220, 255)), (0.5, (190, 120, 255)),
                 (0.75, (255, 220, 120)), (1, (255, 80, 200))]
        w, h = OUT_W // 4, OUT_H // 4
        img = Image.new("RGB", (w, h))
        px = img.load()
        a = math.radians(35)
        tmax = w * math.cos(a) + h * math.sin(a)
        for y in range(h):
            for x in range(w):
                t = (x * math.cos(a) + y * math.sin(a)) / tmax
                for i in range(len(stops) - 1):
                    if stops[i][0] <= t <= stops[i + 1][0]:
                        u = (t - stops[i][0]) / (stops[i + 1][0] - stops[i][0])
                        c0, c1 = stops[i][1], stops[i + 1][1]
                        px[x, y] = tuple(int(c0[k] + (c1[k] - c0[k]) * u) for k in range(3))
                        break
        hit = _PREMIUM["holo"] = img.resize((W, H), Image.BICUBIC)
    return hit


def _premium_frame(canvas, style):
    m = Image.new("L", canvas.size, 0)
    dm = ImageDraw.Draw(m)
    if style == "neon":
        o = _v2_outline(18)
        dm.line(o + [o[0]], fill=255, width=12 * S, joint="curve")
        fill = _holo_fill()
    else:
        for inset, wdt in ((16, 9), (34, 3)):
            o = _v2_outline(inset)
            dm.line(o + [o[0]], fill=255, width=wdt * S, joint="curve")
        fill = Image.new("RGB", canvas.size, (236, 190, 92))
    glow = m.resize((W // 4, H // 4)).filter(ImageFilter.GaussianBlur(4)).resize((W, H))
    canvas.paste(fill, (0, 0), glow.point(lambda v: int(v * 0.9)))
    canvas.paste(fill, (0, 0), m)
    if style == "neon":
        o = _v2_outline(26)
        ImageDraw.Draw(canvas).line(o + [o[0]], fill=(255, 255, 255, 200), width=2 * S, joint="curve")


def _premium_name(canvas, card_row, style, accent):
    name = str(card_row["displayname"] or "").strip().upper()
    if not name:
        return
    d = ImageDraw.Draw(canvas)
    xy = (W / 2, (PANEL_TOP - 62) * S)
    if style == "gold" and CINZEL.is_file():
        f = _fit(d, name, CINZEL, 92, 880)
        _shadow_text(canvas, xy, name, f, (0, 0, 0, 0), anchor="ms", blur=9, alpha=235)
        _grad_text(canvas, xy, name, f, GOLD_GRAD[0], GOLD_GRAD[1], anchor="ms")
        return
    bold = ci.FONT_NAME if ci.FONT_NAME.is_file() else ci.FONT_DISPLAY_BOLD
    f = _fit(d, name, bold, 90, 880)
    lay = Image.new("L", canvas.size, 0)
    ImageDraw.Draw(lay).text(xy, name, font=f, fill=255, anchor="ms", stroke_width=3 * S)
    lay = lay.resize((W // 4, H // 4)).filter(ImageFilter.GaussianBlur(4)).resize((W, H))
    canvas.paste(accent + (255,), (0, 0), lay.point(lambda v: min(255, int(v * 1.6))))
    _shadow_text(canvas, xy, name, f, WHITE, anchor="ms", blur=5, alpha=160)


def _build_premium(card_row, fg_image, role, st, th, themed, accent, canvas):
    style = th["style"]
    if style == "gold":
        wm = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ImageDraw.Draw(wm).text(_q(OUT_W / 2, 520), str(card_row["ovr"]), font=_font(ci.FONT_DISPLAY_BOLD, 620),
                                fill=(255, 200, 100, 30), anchor="mm")
        canvas.alpha_composite(wm)
        del wm
    _draw_player(canvas, card_row, fg_image, style=style)
    canvas.paste((4, 6, 14, 255), (0, 0), _fade_for(card_row, st))
    _premium_name(canvas, card_row, style, accent)
    if SHOW_BRAND:
        _v2_brand(canvas)
    if th["tag"]:
        _v2_tag(canvas, th["tag"], accent)
    _draw_panel(canvas, card_row, role, accent, themed, num_grad=NEON_GRAD if style == "neon" else GOLD_GRAD)
    canvas.paste((255, 255, 255, 255), (0, 0), _sheen_mask().point(lambda v: int(v * 0.12)))
    _premium_frame(canvas, style)


USE_WINTER_V2 = True     # Winter Wonder cards use card_winter.py (frosted panel design); False = old look


def build(card_row, fg_image, role) -> io.BytesIO:
    if str(ci._col(card_row, "s2_theme", "") or "").strip().lower() == "toty":     # TOTY: card_toty.py
        try:
            import card_toty
            return card_toty.build(card_row, fg_image, role)
        except Exception as e:
            print(f"[card_full] TOTY design failed, using the normal look ({type(e).__name__}: {e})")
    if str(ci._col(card_row, "s2_theme", "") or "").strip().lower() == "utoty":    # UTOTY: card_utoty.py
        try:
            import card_utoty
            return card_utoty.build(card_row, fg_image, role)
        except Exception as e:
            print(f"[card_full] UTOTY design failed, using the normal look ({type(e).__name__}: {e})")
    if str(ci._col(card_row, "s2_theme", "") or "").strip().lower() == "toty2":    # TOTY 2: card_toty2.py
        try:
            import card_toty2
            return card_toty2.build(card_row, fg_image, role)
        except Exception as e:
            print(f"[card_full] TOTY 2 design failed, using the normal look ({type(e).__name__}: {e})")
    if USE_WINTER_V2 and _is_winter(card_row):
        try:
            import card_winter
            return card_winter.build(card_row, fg_image, role)
        except Exception as e:
            print(f"[card_full] winter v2 failed, using old look ({type(e).__name__}: {e})")
    st = _static()
    th = _theme(card_row)
    themed = _themed(th)
    accent = th["accent"] or _accent(card_row["ovr"])
    raw_bg = _card_bg(card_row)
    if raw_bg is not None and (any(th["bg"] == THEMES[k]["bg"] for k in PANEL_BG_THEMES)
                               or (_event(card_row) or {}).get("panel_glass") or _is_winter(card_row)
                               or (ci._col(card_row, "own_bg") and ci._col(card_row, "own_glass", 0))
                               or str(ci._col(card_row, "panel_mode", "") or "").lower() in ("glass", "clear")):
        themed = dict(themed, raw_bg=raw_bg)
    canvas = (raw_bg or themed["bg"]).convert("RGBA")
    if th.get("style") == "gold" and raw_bg is None:
        canvas = _gold_bg().convert("RGBA")
    elif th.get("style_bg") == "sig_icon" and raw_bg is None:
        canvas = _sig_icon_bg().convert("RGBA")

    if LAYOUT == "v2" and th.get("style"):
        _build_premium(card_row, fg_image, role, st, th, themed, accent, canvas)
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        out.paste(canvas, (0, 0), st["mask"])
        del canvas
        out = out.resize((OUT_W, OUT_H), Image.LANCZOS)
        buf = io.BytesIO()
        out.save(buf, format="PNG")
        buf.seek(0)
        return buf

    if LAYOUT == "v2":
        _build_v2(card_row, fg_image, role, st, th, themed, accent, canvas)
        out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        # cards of an event with its own background: full rectangle (no see-through cut corners,
        # they looked white in Discord); the background fills the corners
        out.paste(canvas, (0, 0), _full_mask() if _is_full(card_row) else st["mask"])
        del canvas
        out = out.resize((OUT_W, OUT_H), Image.LANCZOS)
        buf = io.BytesIO()
        out.save(buf, format="PNG")
        buf.seek(0)
        return buf

    _draw_player(canvas, card_row, fg_image)
    # Clear panel: keep the area above it bright too (only a light fade; the name has its own shadow)
    canvas.paste((4, 6, 16, 255), (0, 0), _fade_for(card_row, st))
    _draw_name(canvas, card_row)
    if th["tag"]:
        _draw_tag(canvas, th["tag"], accent)
    _draw_panel(canvas, card_row, role, accent, themed)

    # thin inner border line + accent outer edge
    # clean white border line (inset), dark navy outside it
    d = ImageDraw.Draw(canvas)
    i = INNER_INSET
    d.rounded_rectangle((0, 0, W - 1, H - 1), radius=RADIUS * S, outline=(6, 10, 24, 255), width=i * S)
    d.rounded_rectangle((_q(i, i), _q(OUT_W - i, OUT_H - i)), radius=BORDER_RADIUS * S,
                        outline=(246, 248, 252, 255), width=BORDER_W * S)

    solid = Image.new("RGB", (W, H), (5, 8, 20))
    solid.paste(canvas.convert("RGB"), (0, 0), st["mask"])
    del canvas
    out = solid.resize((OUT_W, OUT_H), Image.LANCZOS).convert("RGBA")
    out.putalpha(st["mask"].resize((OUT_W, OUT_H), Image.LANCZOS))
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    buf.seek(0)
    return buf
