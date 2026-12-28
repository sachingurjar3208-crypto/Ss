"""The price picture of `rcprem`: the RCP packs and the Signature card. 1536x1434 JPEG, drawn once."""
from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

import match_cards as mc

ART = Path(__file__).with_name("premium_art")
W, H = 1536, 1434
GOLD, PALE, WHITE, SOFT, DARK = (255, 204, 92), (255, 232, 176), (255, 255, 255), (214, 232, 224), (8, 40, 28)


def _back() -> Image.Image:
    g = Image.new("RGB", (48, 32))
    for y in range(32):
        for x in range(48):
            t = max(0.0, 1 - (((x - 24) / 27) ** 2 + ((y - 11) / 21) ** 2) ** 0.5)
            g.putpixel((x, y), (int(3 + 8 * t), int(16 + 74 * t), int(13 + 50 * t)))
    im = g.resize((W, H), Image.BICUBIC)
    rays = Image.new("L", (W // 2, H // 2), 0)                  # soft light from above
    d = ImageDraw.Draw(rays)
    for a, b, v in ((-60, 120, 26), (190, 330, 34), (420, 520, 30), (620, 850, 24)):
        d.polygon([(384, -120), (a, 500), (b, 500)], fill=v)
    im.paste((120, 255, 190), (0, 0), rays.filter(ImageFilter.GaussianBlur(14)).resize((W, H)))
    return im


def _panel(im, box, best):
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    sh = Image.new("L", (w + 120, h + 120), 0)
    ImageDraw.Draw(sh).rounded_rectangle((60, 60, w + 60, h + 60), 34, fill=150)
    im.paste((0, 0, 0), (x0 - 60, y0 - 42), sh.filter(ImageFilter.GaussianBlur(24)))
    fade = Image.linear_gradient("L").resize((w, h))
    a, b = ((22, 104, 70), (6, 40, 28)) if best else ((14, 74, 54), (5, 32, 24))
    face = Image.composite(Image.new("RGB", (w, h), b), Image.new("RGB", (w, h), a), fade)
    m = Image.new("L", (w * 2, h * 2), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), 60, fill=255)
    edge = m.resize((w, h), Image.LANCZOS)
    t = 5 if best else 2
    im.paste(GOLD if best else (52, 128, 96), (x0, y0), edge)
    im.paste(face.resize((w - 2 * t, h - 2 * t)), (x0 + t, y0 + t), m.resize((w - 2 * t, h - 2 * t), Image.LANCZOS))


@lru_cache(maxsize=2)
def price_image(packs: tuple, signature_usd: str, upi: str, paypal: str) -> bytes:
    """packs: ((RCP, rupees, "10.77"), ...) the two packs, the best one first. The QR (premium_art/upi_qr.png) holds the same UPI ID."""
    im = _back()
    p = mc.Page.__new__(mc.Page)
    p.img, p.d = im, ImageDraw.Draw(im)
    p.text(W / 2, 112, "Premium store", "big", 92, WHITE, "ms")
    p.text(W / 2, 168, "RCP packs and Signature cards", "head", 36, PALE, "ms")
    boxes = [(40 + i * 492, 222, 40 + i * 492 + 472, 900) for i in range(3)]
    cols = [(f"{rcp:,}", "RCP", f"₹{inr:,}", f"${usd}", art) for (rcp, inr, usd), art in zip(packs, ("big", "small"))]
    cols.append(("Signature", "card", f"${signature_usd}", "for one card", "sig"))
    for i, (box, (top, unit, price, small, art)) in enumerate(zip(boxes, cols)):
        _panel(im, box, i == 0)
        p.d = ImageDraw.Draw(im)
        cx = (box[0] + box[2]) / 2
        pic = Image.open(ART / f"{art}.webp").convert("RGBA")
        bx = pic.getchannel("A").point(lambda v: 255 * (v > 200)).getbbox()        # the object without its soft shadow
        k = min(410 / (bx[2] - bx[0]), 290 / (bx[3] - bx[1]))
        pic = pic.resize((int(pic.width * k), int(pic.height * k)), Image.LANCZOS)
        layer = Image.new("RGBA", (box[2] - box[0] - 12, box[3] - box[1] - 12), (0, 0, 0, 0))
        layer.paste(pic, (int(cx - (bx[0] + bx[2]) / 2 * k) - box[0] - 6, int(544 - bx[3] * k) - box[1] - 6))
        im.paste(layer, (box[0] + 6, box[1] + 6), layer)
        p.d = ImageDraw.Draw(im)
        p.text(cx, 648, top, "big", 92 if i < 2 else 70, GOLD, "ms", max_w=430)
        p.text(cx, 700, unit, "head", 42, WHITE, "ms")
        p.d.rounded_rectangle((box[0] + 30, 732, box[2] - 30, 826), 20, fill=GOLD)
        if price[0] == "₹":                                      # the match fonts have no rupee sign
            sign, num = ImageFont.truetype(str(ART / "rupee.ttf"), 70), price[1:]
            sw, nw = sign.getlength("₹") + 6, mc._len(num, "big", 70)
            p.d.text((cx - (sw + nw) / 2, 803), "₹", font=sign, fill=DARK, anchor="ls")
            p.text(cx - (sw + nw) / 2 + sw, 803, num, "big", 70, DARK)
        else:
            p.text(cx, 803, price, "big", 70, DARK, "ms")
        p.text(cx, 873, small, "head", 38, WHITE, "ms")
    if len(packs) > 1:
        extra = packs[0][0] - round(packs[1][0] * packs[0][1] / packs[1][1])
        if extra > 0:                                            # what the same money gives in small packs
            x0, _, x1, _ = boxes[0]
            p.d.rounded_rectangle((x0 + 28, 194, x1 - 28, 252), 27, fill=GOLD)
            p.text((x0 + x1) / 2, 235, f"Best value: +{extra:,} RCP", "head", 32, DARK, "ms")
    _panel(im, (40, 930, 1496, 1194), False)
    p.d = ImageDraw.Draw(im)
    p.d.rounded_rectangle((64, 954, 280, 1170), 14, fill=WHITE)
    qr = Image.open(ART / "upi_qr.png").convert("RGB").resize((188, 188), Image.LANCZOS)
    im.paste(qr, (78, 968))
    p.text(316, 994, "India: pay with UPI", "head", 36, PALE)
    p.text(316, 1062, upi, "big", 60, GOLD, max_w=1150)
    p.text(316, 1130, "Scan the code or pay to this ID, in rupees.", "text", 34, SOFT, max_w=1150)
    _panel(im, (40, 1216, 1496, 1346), False)
    p.d = ImageDraw.Draw(im)
    p.text(78, 1262, "Outside India: pay with PayPal, in dollars", "head", 36, PALE)
    p.text(78, 1322, paypal, "big", 54, GOLD, max_w=1380)
    p.text(W / 2, 1400, "Then open a ticket: send the payment screenshot and your Discord ID.", "head", 36, WHITE, "ms", max_w=1440)
    out = io.BytesIO()
    im.save(out, "JPEG", quality=92, subsampling=0)
    return out.getvalue()
