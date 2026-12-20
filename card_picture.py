"""PICTURE card (s2_theme = "picture"): your own finished card image, shown as it is at 750 x 996.

Upload the whole card (name, stats, frame, everything) as the card's foreground in /cardmaker.
The bot draws NOTHING on top: the picture is only fitted to 750 x 996 (3:4), transparency kept.
A picture of another shape is scaled to cover 750 x 996 and centre-cropped.
"""
from __future__ import annotations

import io

from PIL import Image

PIC_W, PIC_H = 750, 996


def build(card_row, fg_image, role: str = "") -> io.BytesIO:
    if fg_image is None:
        out = Image.new("RGBA", (PIC_W, PIC_H), (12, 16, 32, 255))
    else:
        art = fg_image.convert("RGBA")
        if art.size == (PIC_W, PIC_H):
            out = art
        else:
            k = max(PIC_W / art.width, PIC_H / art.height)
            art = art.resize((max(PIC_W, round(art.width * k)), max(PIC_H, round(art.height * k))), Image.LANCZOS)
            x = (art.width - PIC_W) // 2
            y = (art.height - PIC_H) // 2
            out = art.crop((x, y, x + PIC_W, y + PIC_H))
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    buf.seek(0)
    return buf
