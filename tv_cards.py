"""The big match images in one TV style: batting card, bowling card, match summary, batter / bowler banner.

    batting_card(data) / bowling_card(data)      see scorecard_image.py for the data
    summary_card(data, style)                    see summary_image.py
    stat_banner(kind, name, status, cells, style)

Every image takes its colours and its 3D scene from ONE theme (tv_art/<theme>.jpg + match_theme.PALETTES):
normal, winter, halloween, diwali, christmas. Images uploaded by hand are not used any more.
No players here: they are only on the pictures after an over (match_cards.py). The bot logo stands in a 3D frame of
the theme instead (tv_art/emblem_<theme>.webp). Font: Archivo (match_art/, OFL).
"""
from __future__ import annotations

import io
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

import match_cards as mc
import match_theme

ART = Path(__file__).with_name("tv_art")
W, H = 1536, 1024
L, R = 56, 1068                      # the table; the logo stands to the right of it
WHITE = (255, 255, 255)

# two colours for every theme, each (light, dark): the first side / batting and the second side / bowling
SIDES = {
    "normal": (((30, 74, 178), (10, 24, 74)), ((158, 40, 38), (62, 12, 20))),
    "winter": (((14, 104, 172), (5, 34, 86)), ((74, 72, 176), (26, 22, 86))),
    "halloween": (((112, 36, 152), (40, 10, 66)), ((176, 76, 10), (72, 24, 6))),
    "diwali": (((184, 62, 10), (86, 20, 8)), ((150, 22, 74), (66, 8, 38))),
    "christmas": (((172, 20, 32), (76, 6, 16)), ((18, 108, 60), (6, 44, 26))),
}


# ── text that every font can draw ────────────────────────────────────────────

_LOOKS_LIKE = dict(zip("₳฿₵ĐɆ₣₲ⱧłɈ₭Ⱡ₥₦Ø₱QɌ₴₮ɄV₩ӾɎⱫΛΞΣΩ€£¥$¢§ЖАВЕКМНОРСТУХИЯГ", "ABCDEFGHIJKLMNOPQRSTUVWXYZAESOELYSCSXABEKMHOPCTYXNRR"))


@lru_cache(maxsize=1)
def _glyphs() -> frozenset:
    return frozenset(chr(c) for c in range(32, 384) if c < 127 or c > 160)


@lru_cache(maxsize=2048)
def clean(text, other: str = "") -> str:
    """Names in fancy letters -> normal letters; what the font cannot draw is left out. Empty -> `other`."""
    out = []
    for ch in str(text or ""):
        if ch in _LOOKS_LIKE:
            out.append(_LOOKS_LIKE[ch])
            continue
        if 32 <= ord(ch) < 127 or (ch.isalpha() and 192 <= ord(ch) < 256):
            out.append(ch)
            continue
        out += [c for c in unicodedata.normalize("NFKD", ch) if 32 <= ord(c) < 127]
    t = " ".join("".join(out).split())
    return t if re.search(r"[A-Za-z0-9]", t) else other


# ── the page ─────────────────────────────────────────────────────────────────

@lru_cache(maxsize=12)
def _scene(style: str, w: int, h: int, cy: float) -> Image.Image:
    try:
        return ImageOps.fit(Image.open(ART / f"{style}.jpg").convert("RGB"), (w, h), Image.LANCZOS, centering=(0.5, cy))
    except Exception as e:
        print(f"[tv cards] scene {style} missing: {type(e).__name__}: {e}")
        return Image.new("RGB", (w, h), match_theme.PALETTES[style]["tint"])


@lru_cache(maxsize=12)
def _base(style: str, w: int, h: int, x0: int, x1: int, ink: tuple, cy: float = 0.5, left: int = 208) -> Image.Image:
    """Scene, dark where the text is (left of x0) and open to the right (from x1)."""
    im = _scene(style, w, h, cy).copy()
    g = Image.new("L", (w, 1))
    for x in range(w):
        t = 1 if x <= x0 else max(0.0, 1 - (x - x0) / (x1 - x0))
        g.putpixel((x, 0), int(left * (t * t * (3 - 2 * t)) + 24))
    soft = im.filter(ImageFilter.GaussianBlur(10))          # calm the picture behind the text
    im.paste(soft, (0, 0), g.resize((w, h)))
    im.paste(ink, (0, 0), g.resize((w, h)))
    v = Image.new("L", (1, h))
    for y in range(h):
        v.putpixel((0, y), int(max(0, 120 * (1 - y / (h * 0.16)))))
    im.paste(ink, (0, 0), v.resize((w, h)))
    return im


class TV(mc.Page):
    """match_cards.Page (text, boxes, lines) on a page of any size, in the colours of one theme."""

    def __init__(self, style, w, h, x0, x1, side=0, **k):
        self.style = style if style in match_theme.PALETTES else "normal"
        self.pal = match_theme.PALETTES[self.style]
        self.w, self.h, self.scene, self.themed = w, h, "tv", False
        self.sides, self.side = SIDES[self.style], side
        self.ink = tuple(int(v * 0.72) for v in self.sides[side][1])
        self.text_c, self.hi = self.pal["text"], self.pal["hi"]
        self.sub = tuple(int(255 * 0.80 + v * 0.20) for v in self.sides[side][0])      # a soft white with a touch of the side's colour
        self.faint = tuple(int(a * 0.76 + b * 0.24) for a, b in zip(self.sub, self.ink))
        self.rule = tuple(int(a * 0.30 + b * 0.70) for a, b in zip(self.sub, self.ink))
        self.acc = self.pal["bat"]
        self.img = _base(self.style, w, h, x0, x1, self.ink, **k).copy()
        self.d = ImageDraw.Draw(self.img)

    def tint(self, x0, y0, x1, y1, col, alpha, fade=True):
        """A bar of colour that fades out to the right."""
        n = int(x1 - x0)
        g = Image.new("L", (n, 1))
        for x in range(n):
            g.putpixel((x, 0), int(alpha * ((1 - x / n) if fade else 1)))
        self.img.paste(col, (int(x0), int(y0)), g.resize((n, int(y1 - y0))))
        self.d = ImageDraw.Draw(self.img)

    def emblem(self, cx, cy, size):
        """The bot logo in the 3D frame of the theme, with a soft shadow."""
        em, sh = _emblem(self.style, size)
        if em is None:
            return
        x, y = int(cx - size / 2), int(cy - size / 2)
        self.img.paste((0, 0, 0), (x - 60, y - 60 + size // 40), sh)
        self.img.paste(em, (x, y), em)
        self.d = ImageDraw.Draw(self.img)

    def panel(self, x0, y0, x1, y1, col, r=20, alpha=242):
        """A panel in one of the theme's colours: light on the left, darker to the right."""
        w, h = int(x1 - x0), int(y1 - y0)
        self.img.paste(_fade(col, w, h), (int(x0), int(y0)), _round(w, h, r, alpha))
        self.d = ImageDraw.Draw(self.img)

    def out(self, q=93) -> bytes:
        b = io.BytesIO()
        self.img.save(b, "JPEG", quality=q, subsampling=0)
        return b.getvalue()


@lru_cache(maxsize=16)
def _emblem(style: str, size: int):
    for name in (f"emblem_{style}.webp", "logo.png"):
        try:
            im = Image.open(ART / name).convert("RGBA").resize((size, size), Image.LANCZOS)
            sh = Image.new("L", (size + 120, size + 120), 0)
            sh.paste(im.getchannel("A"), (60, 60))
            return im, sh.filter(ImageFilter.GaussianBlur(16)).point(lambda v: int(v * 0.62))
        except Exception as e:
            print(f"[tv cards] {name} missing: {type(e).__name__}: {e}")
    return None, None


@lru_cache(maxsize=32)
def _fade(col, w, h):
    a, b = col
    g = Image.new("L", (64, 16))
    for y in range(16):
        for x in range(64):
            t = min(1.0, x / 63 * 0.86 + y / 15 * 0.20)
            g.putpixel((x, y), int(255 * t))
    g = g.resize((w, h), Image.BICUBIC)
    return Image.composite(Image.new("RGB", (w, h), b), Image.new("RGB", (w, h), a), g)


@lru_cache(maxsize=32)
def _round(w, h, r, alpha):
    m = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), r * 2, fill=alpha)
    return m.resize((w, h), Image.LANCZOS)


def _style(data):
    th = data.get("theme")
    return th[0] if th and th[0] in match_theme.PALETTES else "normal"


def _nm(name, other="Player"):
    return clean(mc.short(str(name or "")), other)


def _team(name):
    return clean(name, "Team")


# ── batting + bowling card ───────────────────────────────────────────────────

def _top(p, team, line, score, overs):
    w = mc._len(score, "big", 76)
    p.text(L, 84, team, "head", 50, p.text_c, max_w=R - L - w - 40)
    p.text(L, 122, line, "text", 27, p.sub, max_w=R - L - 250)
    p.text(R, 94, score, "big", 76, p.text_c, "rs")
    p.text(R, 126, overs, "text", 27, p.sub, "rs")


def _bottom(p, items, line):
    p.d.line((L, 944, R, 944), fill=p.rule, width=2)
    x = R
    for lab, v in reversed(items):
        w = max(mc._len(v, "head", 32), sum(mc._len(c, "label", 19) + 1.6 for c in lab.upper()) - 1)
        p.text(x - w, 982, v, "head", 32, p.text_c)
        p.label(x - w, 1006, lab, p.sub, 19)
        x -= w + 40
    if line:
        size = mc._fit(line, "head", 32, x - L - 10, 21)
        words, a = line.split(), line
        if mc._len(line, "head", size) > x - L - 10:         # two short lines
            size = 26
            k = next((i for i in range(len(words), 0, -1) if mc._len(" ".join(words[:i]), "head", size) <= x - L - 10), 1)
            a, b = " ".join(words[:k]), " ".join(words[k:])
            p.text(L, 978, a, "head", size, p.acc)
            p.text(L, 1007, b, "head", size, p.acc, max_w=x - L - 10)
        else:
            p.text(L, 994, a, "head", size, p.acc)


def _corner(p, kicker, name, value, unit):
    """Who stands on the right and why."""
    x = 1480
    p.panel(1112, 806, 1500, 1000, p.sides[p.side])
    p.label(x, 852, kicker, p.acc, 23, "rs")
    p.text(x, 902, _nm(name), "head", 42, p.text_c, "rs", max_w=348)
    w = p.text(x, 974, unit, "text", 34, p.sub, "rs")
    p.text(x - w - 14, 976, value, "big", 66, p.hi, "rs")


def _how(how):
    if how in ("not out", "yet to bat", "", None):
        return how or ""
    return clean(how)


def _rate(a, b, k):
    return a * k / b if b else 0.0


def _innings(data):
    return "2nd innings" if int(data.get("innings", 1) or 1) == 2 else "1st innings"


def batting_card(data: dict) -> bytes:
    p = TV(_style(data), W, H, 1000, 1330)
    p.acc = p.hi
    p.emblem(1306, 420, 430)
    rows = [b for b in (data.get("batters") or [])[:11] if b.get("how") != "yet to bat"]
    yet = [b["name"] for b in (data.get("batters") or [])[:11] if b.get("how") == "yet to bat"]
    star = max(rows, key=lambda b: (b.get("runs", 0), -b.get("balls", 0)), default=None)
    if star:
        _corner(p, "Top scorer", star["name"], f"{star['runs']}{'*' if star.get('how') == 'not out' else ''}", f"off {star.get('balls', 0)}")
    venue = clean(data.get("venue"))
    _top(p, _team(data.get("team")), "Batting  |  " + _innings(data) + (f"  |  {venue}" if venue else ""),
         f"{data.get('runs', 0)}/{data.get('wickets', 0)}", f"{data.get('overs', '0')} of {data.get('max_overs', 20)} overs")
    cols = (("Runs", 740), ("Balls", 838), ("4s", 906), ("6s", 966), ("SR", R - 10))
    y = 176
    p.label(L + 20, y, "Batter", p.faint, 20)
    for lab, x in cols:
        p.label(x, y, lab, p.faint, 20, "rs")
    grid = len(rows) + (len(yet) + 1) // 2 <= 9 and len(yet) > 2         # room for a list in two columns
    lines = _wrap([_nm(n) for n in yet], "text", 27, R - L - 190) if yet and not grid else []
    room = 934 - 190 - (len(lines) * 38 + 34 if lines else 0) - (((len(yet) + 1) // 2) * 54 + 66 if grid else 0)
    rh = min(92 if grid else 74, room / max(1, len(rows)))
    k = min(1.0, rh / 66)
    y = 190
    for i, b in enumerate(rows):
        mid, best, live = y + rh / 2, b is star and b.get("runs", 0) > 0, b.get("how") == "not out"
        if best:
            p.tint(L, y + 2, R, y + rh - 2, p.hi, 62)
            p.box(L, y + 2, L + 6, y + rh - 2, 3, p.hi)
        base = mid + 11 * k
        nm = p.text(L + 20, base, _nm(b["name"]), "head", int(31 * k), p.hi if best else p.text_c, max_w=310)
        if b.get("impact"):
            p.label(L + 30 + nm, base, "Impact", p.acc, 17)
        p.text(L + 350, base, _how(b.get("how")), "text", int(26 * k), p.acc if live else p.sub, max_w=236)
        p.text(cols[0][1], base + 1, f"{b['runs']}{'*' if live else ''}", "head", int(37 * k), p.hi if best else p.text_c, "rs")
        for (lab, x), v in zip(cols[1:], (b.get("balls", 0), b.get("fours", 0), b.get("sixes", 0),
                                          f"{_rate(b['runs'], b.get('balls', 0), 100):.0f}" if b.get("balls") else "-")):
            p.text(x, base, v, "tab", int(30 * k), p.text_c if lab != "SR" else p.sub, "rs")
        y += rh
        if i < len(rows) - 1:
            p.d.line((L + 20, y, R, y), fill=p.rule, width=1)
    if grid:
        p.d.line((L + 20, y, R, y), fill=p.rule, width=1)
        y += 44
        p.label(L + 20, y, "Yet to bat", p.faint, 20)
        half = (len(yet) + 1) // 2
        for i, n in enumerate(yet):
            p.text(L + 20 + (i // half) * 500, y + 50 + (i % half) * 54, _nm(n), "text", 31, p.sub, max_w=460)
    if lines:
        y += 40
        p.label(L + 20, y - 2, "Yet to bat", p.faint, 20)
        for t in lines:
            p.text(L + 180, y, t, "text", 27, p.sub)
            y += 38
    balls = _balls(data.get("overs"))
    fs = (sum(b.get("fours", 0) for b in rows), sum(b.get("sixes", 0) for b in rows))
    _bottom(p, [("Run rate", f"{_rate(data.get('runs', 0), balls, 6):.2f}"), ("Extras", str(data.get("extras", 0))),
                ("4s / 6s", f"{fs[0]} / {fs[1]}")], clean(data.get("target_line")))
    return p.out()


def _wrap(names, font, size, max_w):
    out, cur = [], ""
    for i, n in enumerate(names):
        t = n + ("," if i < len(names) - 1 else "")
        if cur and mc._len(cur + " " + t, font, size) > max_w:
            out.append(cur)
            cur = t
        else:
            cur = (cur + " " + t).strip()
    return out + [cur] if cur else out


def _balls(overs) -> int:
    try:
        o, _, b = str(overs).partition(".")
        return int(o) * 6 + int(b or 0)
    except ValueError:
        return 0


def bowling_card(data: dict) -> bytes:
    p = TV(_style(data), W, H, 1000, 1330, side=1)
    p.acc = p.hi
    p.emblem(1306, 420, 430)
    rows = (data.get("bowlers") or [])[:8]
    star = max(rows, key=lambda b: (b.get("wickets", 0), -_rate(b.get("runs", 0), b.get("balls", 0), 6)), default=None)
    if star:
        _corner(p, "Best bowling", star["name"], f"{star['wickets']}/{star['runs']}", f"in {star['balls'] // 6}.{star['balls'] % 6}")
    venue = clean(data.get("venue"))
    _top(p, _team(data.get("bowling_team")), "Bowling  |  " + _innings(data) + (f"  |  {venue}" if venue else ""),
         f"{data.get('runs', 0)}/{data.get('wickets', 0)}", f"{data.get('overs', '0')} of {data.get('max_overs', 20)} overs")
    cols = (("Overs", 542), ("Maidens", 672), ("Dots", 758), ("Runs", 844), ("Wkts", 944), ("Econ", R - 10))
    p.label(L + 20, 176, "Bowler", p.faint, 20)
    for lab, x in cols:
        p.label(x, 176, lab, p.faint, 20, "rs")
    fow = (data.get("fow") or [])[:10]
    y, end = 190, 690 if fow else 934
    rh = min(74, (end - y) / max(1, len(rows)))
    k = min(1.0, rh / 66)
    for i, b in enumerate(rows):
        best, balls = b is star and b.get("wickets", 0) > 0, b.get("balls", 0)
        if best:
            p.tint(L, y + 2, R, y + rh - 2, p.hi, 62)
            p.box(L, y + 2, L + 6, y + rh - 2, 3, p.hi)
        base = y + rh / 2 + 11 * k
        p.text(L + 20, base, _nm(b["name"]), "head", int(31 * k), p.hi if best else p.text_c, max_w=400)
        vals = (f"{balls // 6}.{balls % 6}" if balls % 6 else balls // 6, b.get("maidens", 0), b.get("dots", 0), b.get("runs", 0),
                b.get("wickets", 0), f"{_rate(b.get('runs', 0), balls, 6):.1f}" if balls else "-")
        for (lab, x), v in zip(cols, vals):
            w = lab == "Wkts"
            p.text(x, base + w, v, "head" if w else "tab", int((37 if w else 30) * k), (p.hi if best else p.text_c) if w else (p.sub if lab == "Econ" else p.text_c), "rs")
        y += rh
        if i < len(rows) - 1:
            p.d.line((L + 20, y, R, y), fill=p.rule, width=1)
    if fow:
        _fall(p, fow, max(1, int(data.get("runs", 0))), max(y + 30, 700))
    _bottom(p, [("Run rate", f"{_rate(data.get('runs', 0), _balls(data.get('overs')), 6):.2f}"), ("Extras", str(data.get("extras", 0))),
                ("Dots", str(sum(b.get("dots", 0) for b in rows)))], clean(data.get("target_line")))
    return p.out()


def _fall(p, fow, total, y):
    """Fall of wickets: score, batter and over, in two rows of five."""
    p.label(L + 20, y + 6, "Fall of wickets", p.faint, 20)
    n = 5
    cw = (R - L - 20) / n
    gap = min(92, (930 - y - 20) / (1 if len(fow) <= n else 2))
    for i, w in enumerate(fow):
        x, yy = L + 20 + (i % n) * cw, y + 58 + (i // n) * gap
        sw = p.text(x, yy, w["score"], "head", 34, p.text_c)
        p.text(x + sw + 8, yy, w.get("over", ""), "text", 22, p.acc)
        p.text(x, yy + 28, clean(mc.short(str(w.get("name") or "")).split(" ")[-1]), "text", 24, p.sub, max_w=cw - 16)
        if i % n:
            p.d.line((x - 14, yy - 26, x - 14, yy + 28), fill=p.rule, width=2)


# ── match summary ────────────────────────────────────────────────────────────

def summary_card(data: dict, style: str | None = None) -> bytes:
    p = TV(style or "normal", W, H, W, W + 1, cy=0.35, left=96)
    t1, t2 = data["team1"], data["team2"]
    p.emblem(136, 102, 180)
    title = {"halloween": "Halloween match summary", "diwali": "Diwali match summary", "christmas": "Christmas match summary",
             "winter": "Winter match summary"}.get(p.style, "Match summary")
    p.text(262, 96, title, "big", 62, p.text_c, max_w=1230)
    mo = str(t1.get("max_overs", 20))
    bits = [clean(data.get("venue")), f"{mo} over{'' if mo == '1' else 's'}", f"Match {data['match_id']}" if data.get("match_id") else ""]
    p.text(264, 144, "  |  ".join(b for b in bits if b), "text", 32, p.text_c, max_w=1228)
    for i, (a, b) in enumerate(((t1, t2), (t2, t1))):
        _side(p, 200 + i * 348, a, b, p.sides[i])
    # result, dark on the theme's bright colour
    potm, x1 = data.get("potm"), 1496
    dark = tuple(int(v * 0.42) for v in p.sides[0][1])
    lo = tuple(int(v * 0.86) for v in p.hi)
    if potm:
        x1 = 846
        p.panel(866, 896, 1496, 996, p.sides[0])
        fig = data.get("potm_line") or _figures(potm, t1, t2)
        p.label(892, 932, "Player of the match", p.hi, 23)
        w = p.text(1470, 978, fig, "head", 36, p.hi, "rs", max_w=290) if fig else 0
        p.text(892, 978, _nm(potm), "head", 36, p.text_c, max_w=556 - min(w, 290))
    p.panel(40, 896, x1, 996, (p.hi, lo), alpha=255)
    p.text(68, 962, clean(data.get("result"), "Match over"), "head", 46, dark, max_w=x1 - 96)
    return p.out()


def _figures(name, *teams):
    bat = next((b for t in teams for b in t.get("batters", []) if b[0] == name), None)
    bowl = next((b for t in teams for b in t.get("bowlers", []) if b[0] == name), None)
    out = []
    if bat and (bat[1] or not bowl):
        out.append(f"{bat[1]}{'*' if len(bat) > 3 and bat[3] else ''} ({bat[2]})")
    if bowl and (bowl[1] or not out):
        out.append(f"{bowl[1]}/{bowl[2]}")
    return " and ".join(out)


def _side(p, y, team, other, col):
    """One team: name and score, its best batters on the left, the best bowlers against it on the right."""
    x0, x1, mid = 40, 1496, 768
    p.panel(x0, y, x1, y + 332, (col[1], tuple(int(v * 0.70) for v in col[1])), alpha=238)
    p.panel(x0, y, x1, y + 84, col, alpha=255)
    score, ov = f"{team.get('runs', 0)}/{team.get('wickets', 0)}", f"{team.get('overs', '0')} overs"
    w, sw = mc._len(ov, "text", 32), mc._len(score, "big", 68)
    p.text(x1 - 28, y + 58, ov, "text", 32, p.text_c, "rs")
    p.text(x1 - 28 - w - 20, y + 66, score, "big", 68, p.text_c, "rs")
    p.text(x0 + 28, y + 59, _team(team.get("name")), "head", 48, p.text_c, max_w=x1 - x0 - w - sw - 110)
    rule = tuple(int(a * 0.80 + b * 0.20) for a, b in zip(col[1], p.sub))
    p.d.line((mid, y + 104, mid, y + 312), fill=rule, width=2)
    for i in range(4):
        base = y + 131 + i * 60
        if i < len(team.get("batters", [])):
            b = team["batters"][i]
            p.text(x0 + 28, base, _nm(b[0]), "text", 36, p.text_c, max_w=430)
            p.text(mid - 112, base + 1, f"{b[1]}{'*' if len(b) > 3 and b[3] else ''}", "head", 42, p.hi, "rs")
            p.text(mid - 32, base, b[2], "tab", 32, p.text_c, "rs")
        if i < len(other.get("bowlers", [])):
            b = other["bowlers"][i]
            p.text(mid + 32, base, _nm(b[0]), "text", 36, p.text_c, max_w=430)
            p.text(x1 - 112, base + 1, f"{b[1]}/{b[2]}", "head", 42, p.hi, "rs")
            p.text(x1 - 28, base, b[3], "tab", 32, p.text_c, "rs")
        for n, a, b in ((len(team.get("batters", [])), x0 + 28, mid - 32), (len(other.get("bowlers", [])), mid + 32, x1 - 28)):
            if i + 1 < min(4, n):
                p.d.line((a, base + 18, b, base + 18), fill=rule, width=1)


# ── batter / bowler banner ───────────────────────────────────────────────────

def stat_banner(kind: str, name: str, status: str, cells, style: str | None = None) -> bytes:
    """kind "BATTER" / "BOWLER"; cells = 7 x (label, value, highlight). 1600x480."""
    w, h = 1600, 480
    side = 0 if kind == "BATTER" else 1
    p = TV(style or "normal", w, h, w, w + 1, side=side, cy=0.42, left=30)
    a, b = p.sides[side]
    # the scene stays open behind the logo; from there on the theme's colour, brightest next to the logo
    p.img.paste(_fade((a, b), w, h), (0, 0), _open_left(w, h))
    p.d = ImageDraw.Draw(p.img)
    x0, x1 = 500, 1556
    p.tint(240, 250, w, 440, tuple(int(v * 0.45) for v in b), 175, fade=False)
    p.d.rectangle((240, 247, w, 250), fill=p.hi)
    p.d.rectangle((240, 440, w, 443), fill=p.hi)
    p.emblem(238, 240, 462)
    t = {"BATTER": "Batter", "BOWLER": "Bowler"}.get(kind, kind)
    s = clean(status).capitalize()
    tag = s if s and t.lower() in s.lower() else (f"{t}  |  {s}" if s else t)
    tw = sum(mc._len(c, "label", 28) + 1.6 for c in tag.upper())
    p.box(x0, 40, x0 + tw + 38, 88, 10, p.hi)
    p.label(x0 + 20, 74, tag, tuple(int(v * 0.42) for v in b), 28)
    p.label(x1, 74, "All time stats", p.text_c, 27, "rs")
    p.text(x0 - 3, 200, _nm(name), "big", 104, p.text_c, max_w=x1 - x0)
    names = {"INN": "Innings", "WKTS": "Wickets", "AVG": "Average", "ECON": "Economy", "S/R": "SR", "H/S": "Best", "5W": "5 wkts", "BEST": "Best", "RUNS": "Runs"}
    ws = []
    for lab, v, hi in cells:
        ws.append(max(mc._len(str(v), "head", 68), sum(mc._len(c, "label", 26) + 1.6 for c in names.get(lab, lab).upper())))
    k = min(1.0, (x1 - x0 - 30 * (len(cells) - 1)) / max(1, sum(ws)))
    gap = (x1 - x0 - sum(ws) * k) / max(1, len(cells) - 1)
    rule = tuple(int(c * 0.55 + d * 0.45) for c, d in zip(b, p.sub))
    x = x0
    for i, ((lab, v, hi), cw) in enumerate(zip(cells, ws)):
        cx = x + cw * k / 2
        p.text(cx, 352, v, "head", int(68 * k), p.hi if hi else p.text_c, "ms")
        p.label(cx, 408, names.get(lab, lab), p.text_c, int(26 * k), "ms")
        x += cw * k + gap
        if i < len(cells) - 1:
            p.d.line((x - gap / 2, 288, x - gap / 2, 412), fill=rule, width=2)
    return p.out()


@lru_cache(maxsize=2)
def _open_left(w, h):
    g = Image.new("L", (w, 1))
    for x in range(w):
        t = max(0.0, min(1.0, (x - 60) / 440))
        g.putpixel((x, 0), int(30 + 212 * t * t * (3 - 2 * t)))
    return g.resize((w, h))
