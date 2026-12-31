"""Picture of a card bet (1280x720 JPEG): both players, their cards, and the winner."""
from __future__ import annotations

import io

from PIL import Image, ImageDraw, ImageFilter

import captains_ui as ui
import starpass_s3 as s3

W, H = 1280, 720
FILENAME = "bet.jpg"
GOLD, WHITE, DIM, GREEN = (246, 200, 108), (244, 247, 252), (150, 166, 192), (92, 214, 140)
SIDE = ((58, 128, 232), (226, 74, 84))                     # blue left, red right
PLAIN = dict(sewn=False, shadow=0)


def _base() -> Image.Image:
    def make():
        img = ui._grad(W, H, (13, 20, 38), (6, 9, 19))
        for cx, col in ((0, SIDE[0]), (W, SIDE[1])):        # a soft light from each corner
            m = Image.new("L", (W, H), 0)
            ImageDraw.Draw(m).ellipse((cx - 560, -260, cx + 560, 520), fill=88)
            img.paste(col, (0, 0), m.filter(ImageFilter.GaussianBlur(150)))
        return img
    return ui._keep(("betbg",), make).copy()


def _name(s: str) -> str:
    return "".join(c for c in s if 32 <= ord(c) < 0x250).strip() or "Player"


def _face(data, size, name, dim):
    def make():
        im = None
        if data:
            try:
                im = Image.open(io.BytesIO(data)).convert("RGB").resize((size, size), Image.LANCZOS)
            except Exception:
                im = None
        if im is None:
            im = ui._grad(size, size, (70, 90, 130), (34, 46, 74))
            ui.text(im, (size / 2, size / 2), name[:1].upper(), ui.BIG, size // 2, anchor="mm", **PLAIN)
        m = Image.new("L", (size * 4, size * 4), 0)
        ImageDraw.Draw(m).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
        im.putalpha(m.resize((size, size), Image.LANCZOS))
        return im
    im = make()
    return Image.blend(im, Image.new("RGBA", im.size, (8, 12, 24, 0)), .45) if dim else im


def build(sides: list[dict], phase: str = "choose") -> bytes:
    """sides = two of {"name", "avatar": bytes | None, "state": text, "cards": [card rows], "won": None | bool}.
    phase: choose / confirm / draw / done."""
    img = _base()
    for i, s in enumerate(sides):
        x0 = 28 if i == 0 else 676
        x1, col = x0 + 576, SIDE[i]
        won, lost = s.get("won") is True, s.get("won") is False
        if won:
            s3._glow(img, (x0, 26, x1, 694), GOLD, blur=18, a=190, r=22)
        panel = Image.new("L", (W, H), 0)
        ImageDraw.Draw(panel).rounded_rectangle((x0, 26, x1, 694), 22, fill=205)
        img.paste((16, 24, 44) if not won else (22, 34, 62), (0, 0), panel)
        name = _name(s["name"])
        av = _face(s.get("avatar"), 84, name, lost)
        d = ImageDraw.Draw(img)
        d.ellipse((x0 + 22, 46, x0 + 114, 138), fill=GOLD if won else col)
        img.paste(av, (x0 + 26, 50), av)
        ink = [DIM, DIM] if lost else [WHITE, WHITE]
        ui.text(img, (x0 + 134, 76), name, ui.BIG, ui.fit(ui.BIG, name, 290, 36, 18), stops=ink, **PLAIN)
        st = "WINNER" if won else s["state"]
        ui.text(img, (x0 + 134, 116), st, ui.SMALL, 21, **PLAIN,
                stops=[GOLD, GOLD] if won else [GREEN, GREEN] if st in ("LOCKED", "CONFIRMED") else [DIM, DIM])
        cards = s["cards"][:10]
        total = sum(int(c["ovr"]) for c in cards)
        ui.text(img, (x1 - 24, 76), str(total), ui.BIG, 40, anchor="rm", **PLAIN,
                stops=[DIM, DIM] if lost else [GOLD, GOLD])
        ui.text(img, (x1 - 24, 116), "TOTAL OVR", ui.SMALL, 17, stops=[DIM, DIM], anchor="rm", **PLAIN)
        # 1-3 in one row, 4 = 2x2, 5-6 = two rows of three, 7-8 = of four, 9-10 = of five; always inside the panel
        n = len(cards)
        per = n if n <= 3 else 2 if n == 4 else 3 if n <= 6 else 4 if n <= 8 else 5
        rows = [cards[k:k + per] for k in range(0, n, per or 1)]
        gap = 14
        h = min(340, (516 - (len(rows) - 1) * gap) // max(1, len(rows)), int((528 - (per - 1) * gap) / max(1, per) * 907 / 620))
        w = round(h * 620 / 907)
        y = 156 + (524 - len(rows) * h - (len(rows) - 1) * gap) // 2
        for row in rows:
            x = (x0 + x1) // 2 - (len(row) * w + (len(row) - 1) * gap) // 2
            for c in row:
                pic = s3._card_image(c, h)
                if pic is None:
                    ui.patch(img, (x, y, x + w, y + h), "teal", r=10)
                    nm = str(c["playername"])
                    ui.text(img, (x + w / 2, y + h * .42), str(c["ovr"]), ui.BIG, h // 4, anchor="mm", **PLAIN)
                    ui.text(img, (x + w / 2, y + h * .7), nm, ui.SMALL, ui.fit(ui.SMALL, nm, w - 14, 18, 8), anchor="mm", **PLAIN)
                else:
                    if lost:
                        pic = Image.merge("RGBA", [*(b.point(lambda v: int(v * .42)) for b in pic.convert("L").convert("RGB").split()),
                                                   pic.getchannel("A")])
                    s3._shadowed(img, pic, x + (w - pic.width) // 2, y, 9, 8, .7)
                x += w + gap
            y += h + gap
        if not n:
            ui.text(img, ((x0 + x1) / 2, 410), "No cards yet", ui.SMALL, 28, stops=[DIM, DIM], anchor="mm", **PLAIN)
    m = Image.new("L", (92 * 4, 92 * 4), 0)
    ImageDraw.Draw(m).ellipse((0, 0, 367, 367), fill=255)
    if phase in ("draw", "confirm"):
        s3._glow(img, (594, 319, 686, 411), GOLD, blur=16, a=210, r=46)
    img.paste(GOLD, (594, 319), m.resize((92, 92), Image.LANCZOS))
    m = m.resize((82, 82), Image.LANCZOS)
    img.paste((10, 15, 30), (599, 324), m)
    ui.text(img, (640, 365), "VS" if phase != "done" else "GG", ui.BIG, 38, stops=[GOLD, GOLD], anchor="mm", **PLAIN)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()
