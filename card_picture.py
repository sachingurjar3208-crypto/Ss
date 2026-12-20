"""PICTURE card (s2_theme = "picture"): a 750 x 996 card, nothing drawn by the bot.

  - background: the card's Style 2 background (/cardmaker background:), fitted to 750 x 996
  - on top: the card's foreground image, as it is
      * a finished card (opaque image) fills the whole card
      * a player cut-out (transparent PNG) stands at the bottom, centred;
        /foregroundfix size / offset move and zoom it like on other cards
No name, stats or frame are added.
"""
from __future__ import annotations

import io
from pathlib import Path

from PIL import Image, ImageOps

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


def build(card_row, fg_image, role: str = "") -> io.BytesIO:
    out = _background(card_row) or Image.new("RGBA", (PIC_W, PIC_H), (12, 16, 32, 255))
    if fg_image is not None:
        art = fg_image.convert("RGBA")
        zoom = max(0.3, int(ci._col(card_row, "scale_pct", 100) or 100) / 100.0)
        dx = int(ci._col(card_row, "offset_x", 0) or 0)
        dy = int(ci._col(card_row, "offset_y", 0) or 0)
        if _is_cutout(art):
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
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    buf.seek(0)
    return buf
