"""The big match images in one TV style: batting card, bowling card, match summary, batter / bowler banner.

    batting_card(data) / bowling_card(data)      see scorecard_image.py for the data
    summary_card(data, style)                    see summary_image.py
    stat_banner(kind, name, status, cells, style)

Every image takes its colours and its 3D scene from ONE theme (tv_art/<theme>.jpg + match_theme.PALETTES):
normal, winter, halloween, diwali, christmas. Images uploaded by hand are not used any more.
Players come from match_show (photo without background, else the card). Font: Archivo (match_art/, OFL).
"""
from __future__ import annotations

import io
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

import match_cards as mc
import match_theme

ART = Path(__file__).with_name("tv_art")
W, H = 1536, 1024
L, R = 56, 1068                      # the table; the player stands to the right of it
WHITE = (255, 255, 255)
INK = 0.66                           # how dark the text side is (share of the theme's tint)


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
def _base(style: str, w: int, h: int, x0: int, x1: int, cy: float = 0.5, left: int = 208) -> Image.Image:
    """Scene, dark where the text is (left of x0) and open to the right (from x1)."""
    pal = match_theme.PALETTES[style]
    im = _scene(style, w, h, cy).copy()
    ink = tuple(int(v * INK) for v in pal["tint"])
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

    def __init__(self, style, w, h, x0, x1, **k):
        self.style = style if style in match_theme.PALETTES else "normal"
        self.pal = match_theme.PALETTES[self.style]
        self.w, self.h, self.scene, self.themed = w, h, "tv", False
        self.ink = tuple(int(v * INK) for v in self.pal["tint"])
        self.text_c, self.sub, self.hi = self.pal["text"], self.pal["sub"], self.pal["hi"]
        self.faint = tuple(int(a * 0.62 + b * 0.38) for a, b in zip(self.sub, self.ink))
        self.rule = tuple(int(a * 0.30 + b * 0.70) for a, b in zip(self.sub, self.ink))
        self.acc = self.pal["bat"]
        self.img = _base(self.style, w, h, x0, x1, **k).copy()
        self.d = ImageDraw.Draw(self.img)

    def tint(self, x0, y0, x1, y1, col, alpha, fade=True):
        """A bar of colour that fades out to the right."""
        n = int(x1 - x0)
        g = Image.new("L", (n, 1))
        for x in range(n):
            g.putpixel((x, 0), int(alpha * ((1 - x / n) if fade else 1)))
        self.img.paste(col, (int(x0), int(y0)), g.resize((n, int(y1 - y0))))
        self.d = ImageDraw.Draw(self.img)

    def logo(self, x, y, size):
        lg = _logo(size)
        if lg is not None:
            self.img.paste(lg, (x, y), lg)
            self.d = ImageDraw.Draw(self.img)

    def player(self, name, cx, h, max_w, mist=300):
        """The player in the scene, with the theme's light on his edges, sinking into dark mist for the text."""
        kind, pic = _who(name)
        if kind != "cut":
            ch = int(min(h * 0.70, max_w * 1.30))
            self.card(pic, cx, self.h - mist * 0.62 - ch / 2, ch, 4, clean(name))
        else:
            k = min(h / pic.height, max_w * 1.12 / pic.width)
            if pic.height > pic.width * 1.55:                # full body: come closer
                k = min(h / pic.height * 1.5, max_w * 0.80 / pic.width)
            w, hh = max(1, round(pic.width * k)), max(1, round(pic.height * k))
            im = pic.resize((w, hh), Image.LANCZOS)
            top = int(max(self.h - mist * 0.42 - hh, self.h - h))
            im = im.crop((0, 0, w, min(hh, self.h - top)))
            hh = im.height
            rgb, a = im.convert("RGB").filter(ImageFilter.UnsharpMask(1.6, 55, 2)), im.getchannel("A")
            x, pad, light = int(min(cx - w / 2, self.w - w * 0.97)), 100, self.pal["line"]
            big = Image.new("L", (w + 2 * pad, hh + 2 * pad), 0)
            big.paste(a, (pad, pad))
            small = big.resize((big.width // 4, big.height // 4), Image.BILINEAR)
            glow = small.filter(ImageFilter.GaussianBlur(9)).resize(big.size, Image.BILINEAR)
            dark = small.filter(ImageFilter.GaussianBlur(3)).resize(big.size, Image.BILINEAR)
            self.img.paste(light, (x - pad, top - pad), glow.point(lambda v: int(v * 0.42)))
            self.img.paste((0, 0, 0), (x - pad - 10, top - pad + 14), dark.point(lambda v: int(v * 0.45)))
            inner = a.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.BoxBlur(6))
            edge = ImageChops.multiply(ImageChops.subtract(a, inner).point(lambda v: min(255, int(v * 0.8))), a)
            rgb = Image.composite(ImageChops.screen(rgb, Image.new("RGB", rgb.size, light)), rgb, edge)
            self.img.paste(rgb, (x, top), a)
        if mist:
            f = _mist(self.w, mist, int(cx - max_w * 0.80), self.w)
            self.img.paste(self.ink, (0, self.h - mist), f)
        self.d = ImageDraw.Draw(self.img)

    def out(self, q=93) -> bytes:
        b = io.BytesIO()
        self.img.save(b, "JPEG", quality=q, subsampling=0)
        return b.getvalue()


@lru_cache(maxsize=4)
def _logo(size: int):
    try:
        return Image.open(ART / "logo.png").convert("RGBA").resize((size, size), Image.LANCZOS)
    except Exception:
        return None


@lru_cache(maxsize=12)
def _mist(w, h, x0, x1):
    up, side = Image.new("L", (1, h)), Image.new("L", (w, 1))
    for y in range(h):
        t = y / h
        up.putpixel((0, y), int(238 * min(1, t * 1.5) ** 1.6))
    for x in range(w):
        side.putpixel((x, 0), int(255 * max(0, min(1, (x - x0) / 150))))
    return ImageChops.multiply(up.resize((w, h)), side.resize((w, h)))


def _who(name):
    if not name:
        return None, None
    try:
        import match_show
        return match_show._pics([name]).get(name) or (None, None)
    except Exception as e:
        print(f"[tv cards] photo skipped: {type(e).__name__}: {e}")
        return None, None


def _style(data):
    th = data.get("theme")
    return th[0] if th and th[0] in match_theme.PALETTES else "normal"


def _nm(name, other="Player"):
    return clean(mc.short(str(name or "")), other)


def _team(name):
    return clean(name, "Team")


# ── batting + bowling card ───────────────────────────────────────────────────

def _top(p, team, line, score, overs):
    p.logo(L, 40, 84)
    w = mc._len(score, "big", 76)
    p.text(L + 106, 84, team, "head", 46, p.text_c, max_w=R - L - 106 - w - 40)
    p.text(L + 106, 120, line, "text", 27, p.sub, max_w=R - L - 106 - 250)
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
    p.label(x, 868, kicker, p.acc, 23, "rs")
    p.text(x, 914, _nm(name), "head", 42, p.text_c, "rs", max_w=400)
    w = p.text(x, 982, unit, "text", 34, p.sub, "rs")
    p.text(x - w - 14, 984, value, "big", 66, p.hi, "rs")


def _how(how):
    if how in ("not out", "yet to bat", "", None):
        return how or ""
    return clean(how)


def _rate(a, b, k):
    return a * k / b if b else 0.0


def _innings(data):
    return "2nd innings" if int(data.get("innings", 1) or 1) == 2 else "1st innings"


def batting_card(data: dict) -> bytes:
    p = TV(_style(data), W, H, 900, 1330)
    p.acc = p.pal["line"]
    rows = [b for b in (data.get("batters") or [])[:11] if b.get("how") != "yet to bat"]
    yet = [b["name"] for b in (data.get("batters") or [])[:11] if b.get("how") == "yet to bat"]
    star = max(rows, key=lambda b: (b.get("runs", 0), -b.get("balls", 0)), default=None)
    if star:
        p.player(star["name"], 1306, 850, 440)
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
    p = TV(_style(data), W, H, 900, 1330)
    p.acc = p.pal["bowl"]
    rows = (data.get("bowlers") or [])[:8]
    star = max(rows, key=lambda b: (b.get("wickets", 0), -_rate(b.get("runs", 0), b.get("balls", 0), 6)), default=None)
    if star:
        p.player(star["name"], 1306, 850, 440)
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
    p = TV(style or "normal", W, H, 900, 1330)
    t1, t2 = data["team1"], data["team2"]
    potm = data.get("potm")
    if potm:
        p.player(potm, 1306, 850, 440)
        x = 1480
        p.label(x, 868, "Player of the match", p.hi, 23, "rs")
        p.text(x, 914, _nm(potm), "head", 42, p.text_c, "rs", max_w=400)
        p.text(x, 972, data.get("potm_line") or _figures(potm, t1, t2), "head", 38, p.hi, "rs", max_w=400)
    p.logo(L, 40, 84)
    title = {"halloween": "Halloween match summary", "diwali": "Diwali match summary", "christmas": "Christmas match summary",
             "winter": "Winter match summary"}.get(p.style, "Match summary")
    p.text(L + 106, 84, title, "head", 46, p.text_c, max_w=R - L - 110)
    mo = str(t1.get("max_overs", 20))
    bits = [clean(data.get("venue")), f"{mo} over{'' if mo == '1' else 's'}", f"Match {data['match_id']}" if data.get("match_id") else ""]
    p.text(L + 106, 120, "  |  ".join(b for b in bits if b), "text", 27, p.sub, max_w=R - L - 110)
    for i, (a, b) in enumerate(((t1, t2), (t2, t1))):
        _side(p, 156 + i * 366, a, b, p.pal["bat"] if i == 0 else p.pal["bowl"])
    res = clean(data.get("result"), "Match over")
    p.tint(L, 896, R, 984, p.hi, 70)
    p.box(L, 896, L + 6, 984, 3, p.hi)
    p.text(L + 28, 954, res, "head", 42, p.hi, max_w=R - L - 50)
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
    p.box(L, y, L + 6, y + 66, 3, col)
    score = f"{team.get('runs', 0)}/{team.get('wickets', 0)}"
    ov = f"{team.get('overs', '0')} overs"
    w = mc._len(ov, "text", 28)
    sw = mc._len(score, "big", 66)
    p.text(R, y + 54, ov, "text", 28, p.sub, "rs")
    p.text(R - w - 18, y + 58, score, "big", 66, p.text_c, "rs")
    p.text(L + 28, y + 50, _team(team.get("name")), "head", 42, p.text_c, max_w=R - L - w - sw - 80)
    mid = 604
    yy = y + 88
    p.d.line((L, yy, R, yy), fill=p.rule, width=2)
    for i in range(4):
        base = yy + 47 + i * 59
        if i < len(team.get("batters", [])):
            b = team["batters"][i]
            r = f"{b[1]}{'*' if len(b) > 3 and b[3] else ''}"
            p.text(L + 28, base, _nm(b[0]), "text", 31, p.text_c, max_w=320)
            p.text(mid - 104, base + 1, r, "head", 35, col, "rs")
            p.text(mid - 40, base, b[2], "tab", 27, p.sub, "rs")
        if i < len(other.get("bowlers", [])):
            b = other["bowlers"][i]
            p.text(mid, base, _nm(b[0]), "text", 31, p.text_c, max_w=290)
            p.text(R - 68, base + 1, f"{b[1]}/{b[2]}", "head", 35, col, "rs")
            p.text(R, base, b[3], "tab", 27, p.sub, "rs")
        if i + 1 < min(4, len(team.get("batters", []))):
            p.d.line((L + 28, base + 18, mid - 40, base + 18), fill=p.rule, width=1)
        if i + 1 < min(4, len(other.get("bowlers", []))):
            p.d.line((mid, base + 18, R, base + 18), fill=p.rule, width=1)


# ── batter / bowler banner ───────────────────────────────────────────────────

def stat_banner(kind: str, name: str, status: str, cells, style: str | None = None) -> bytes:
    """kind "BATTER" / "BOWLER"; cells = 7 x (label, value, highlight). 1600x480."""
    w, h = 1600, 480
    p = TV(style or "normal", w, h, 1600, 1601, cy=0.42, left=70)
    p.acc = p.pal["bat"] if kind == "BATTER" else p.pal["bowl"]
    p.img = _side_light(p)
    p.d = ImageDraw.Draw(p.img)
    p.player(name, 236, 462, 400, mist=0)
    x0, x1 = 500, 1548
    p.box(x0, 52, x0 + 6, 84, 3, p.acc)
    t = {"BATTER": "Batter", "BOWLER": "Bowler"}.get(kind, kind)
    s = clean(status).capitalize()
    p.label(x0 + 22, 78, s if s and t.lower() in s.lower() else (f"{t}  |  {s}" if s else t), p.acc, 28)
    p.label(x1, 78, "All time stats", p.sub, 25, "rs")
    p.text(x0 - 3, 186, _nm(name), "big", 92, p.text_c, max_w=x1 - x0)
    y = 330
    p.d.line((x0, 230, x1, 230), fill=p.rule, width=2)
    names = {"INN": "Innings", "WKTS": "Wickets", "AVG": "Average", "ECON": "Economy", "S/R": "SR", "H/S": "Best", "5W": "5 wkts", "BEST": "Best", "RUNS": "Runs"}
    ws = []
    for lab, v, hi in cells:
        ws.append(max(mc._len(str(v), "head", 62), sum(mc._len(c, "label", 25) + 1.6 for c in names.get(lab, lab).upper())))
    k = min(1.0, (x1 - x0 - 26 * (len(cells) - 1)) / max(1, sum(ws)))
    gap = (x1 - x0 - sum(ws) * k) / (len(cells) - 1)
    x = x0
    for i, ((lab, v, hi), cw) in enumerate(zip(cells, ws)):
        p.text(x, y, v, "head", int(62 * k), p.hi if hi else p.text_c)
        p.label(x, y + 48, names.get(lab, lab), p.sub, int(25 * k))
        x += cw * k + gap
        if i < len(cells) - 1:
            p.d.line((x - gap / 2, y - 48, x - gap / 2, y + 48), fill=p.rule, width=2)
    return p.out()


def _side_light(p):
    """Darker to the right, where the text is; the scene stays open behind the player."""
    im = p.img
    g = Image.new("L", (p.w, 1))
    for x in range(p.w):
        g.putpixel((x, 0), int(205 * max(0, min(1, (x - 220) / 330))))
    im.paste(p.ink, (0, 0), g.resize((p.w, p.h)))
    return im
