"""The "searching for an opponent" GIF of rcmp ranked, and the "opponent found" picture.

    file = await search_file(member, "Gold", 42, 8)          # discord.File or None (never blocks a search)
    file = await found_file(member, opponent, "Gold", 8)     # discord.File or None

960x540, 2.9 s seamless loop. The moving part is ready-made for every tier (rank_search/<Tier>.bin = GIF frames
that only hold the pixels that change). Here only the first frame is drawn, with the player's own picture, name,
stars and the overs, and put in front of them. That takes about 0.1 s, so nothing has to be built when the bot starts.
"""
from __future__ import annotations

import asyncio
import io
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

import match_cards as mc
from tv_cards import clean

ART = Path(__file__).with_name("rank_search")
W, H, DELAY = 960, 540, 8                        # DELAY in 1/100 s, the same as in the .bin files
LEFT, RIGHT, MID, CY, RAD = 212, 748, 480, 214, 96
WHITE, SOFT = (255, 255, 255), (222, 226, 236)
COL = {"Bronze": (236, 150, 84), "Silver": (196, 212, 240), "Gold": (255, 200, 72),
       "Platinum": (92, 204, 255), "Legendary": (255, 122, 40), "Ruby": (255, 70, 116)}


@lru_cache(maxsize=16)
def _tail(tier: str) -> bytes:
    return (ART / f"{tier}.bin").read_bytes()


def _page(tier: str, found: bool = False) -> mc.Page:
    p = mc.Page.__new__(mc.Page)
    p.img = Image.open(ART / f"{tier}{'_found' if found else ''}.jpg").convert("RGB")
    p.d = ImageDraw.Draw(p.img)
    return p


def _face(p, x, avatar: bytes | None, name: str, col):
    """The player's Discord picture in the ring; without one the first letter of the name."""
    n = RAD * 2
    im = None
    if avatar:
        try:
            im = ImageOps.fit(Image.open(io.BytesIO(avatar)).convert("RGBA"), (n, n), Image.LANCZOS)
            flat = Image.new("RGBA", im.size, (24, 26, 34, 255))
            flat.alpha_composite(im)
            im = flat.convert("RGB")
        except Exception:
            im = None
    if im is None:
        im = Image.new("RGB", (n, n), tuple(int(v * 0.30) for v in col))
        d = ImageDraw.Draw(im)
        d.text((RAD, RAD), (name or "?")[0].upper(), font=mc._f("big", 110), fill=WHITE, anchor="mm")
    m = Image.new("L", (n * 3, n * 3), 0)
    ImageDraw.Draw(m).ellipse((0, 0, n * 3 - 1, n * 3 - 1), fill=255)
    m = m.resize((n, n), Image.LANCZOS)
    dark = Image.new("L", (n, n), 150)                       # the ring throws a shadow on the picture
    ImageDraw.Draw(dark).ellipse((9, 9, n - 10, n - 10), fill=0)
    im.paste((0, 0, 0), (0, 0), dark.filter(ImageFilter.GaussianBlur(6)))
    p.img.paste(im, (x - RAD, CY - RAD), m)
    p.d = ImageDraw.Draw(p.img)


def _top(p, season: str):
    p.label(MID, 52, "Ranked match" + (f"  |  {season}" if season else ""), WHITE, 27, "ms")


def _length(p, overs):
    p.text(MID, 392, f"{overs} overs", "head", 38, WHITE, "ms")


def make_search_gif(tier="Bronze", overs=8, name="", stars=0, avatar: bytes | None = None, season: str = "") -> bytes:
    tier = tier if tier in COL else "Bronze"
    col, name = COL[tier], clean(name, "Player")
    p = _page(tier)
    _face(p, LEFT, avatar, name, col)
    _top(p, clean(season))
    p.text(LEFT, 392, name, "head", 38, WHITE, "ms", max_w=310)
    p.text(LEFT, 428, f"{tier}, {stars} star{'' if abs(stars) == 1 else 's'}", "text", 27, col, "ms", max_w=300)
    _length(p, overs)
    p.text(MID, 427, "Win +1  |  Loss -1", "text", 25, SOFT, "ms")
    return _gif(p.img, _tail(tier))


def make_found_image(tier="Bronze", overs=8, a=("", None), b=("", None), season: str = "") -> bytes:
    """a, b = (name, avatar bytes): the player this message belongs to, and the opponent."""
    tier = tier if tier in COL else "Bronze"
    p = _page(tier, found=True)
    for x, (name, avatar) in ((LEFT, a), (RIGHT, b)):
        name = clean(name, "Player")
        _face(p, x, avatar, name, COL[tier])
        p.text(x, 392, name, "head", 38, WHITE, "ms", max_w=310)
        p.text(x, 428, tier, "text", 27, COL[tier], "ms")
    _top(p, clean(season))
    _length(p, overs)
    p.text(MID, 498, "Opponent found", "big", 50, COL[tier], "ms")
    out = io.BytesIO()
    p.img.save(out, "JPEG", quality=93, subsampling=0)
    return out.getvalue()


def _gif(first: Image.Image, tail: bytes) -> bytes:
    """A GIF from the first picture (with its own 256 colours) and the ready-made frames after it."""
    pic = first.quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pic = first.quantize(palette=pic, dither=Image.Dither.FLOYDSTEINBERG)
    buf = io.BytesIO()
    pic.save(buf, "GIF", optimize=False, interlace=0)
    raw = buf.getvalue()
    pal, data = _block(raw)
    pal = (pal + bytes(768))[:768]
    return b"".join((
        b"GIF89a", W.to_bytes(2, "little"), H.to_bytes(2, "little"), b"\x70\x00\x00",
        b"\x21\xff\x0bNETSCAPE2.0\x03\x01\x00\x00\x00",
        b"\x21\xf9\x04\x04", DELAY.to_bytes(2, "little"), b"\x00\x00",
        b"\x2c\x00\x00\x00\x00", W.to_bytes(2, "little"), H.to_bytes(2, "little"), b"\x87", pal, data,
        tail, b"\x3b"))


def _block(gif: bytes):
    """(palette, picture data) of a GIF with one frame."""
    pal, i = b"", 13
    if gif[10] & 128:
        n = 3 * (2 << (gif[10] & 7))
        pal, i = gif[i:i + n], i + n
    while gif[i] == 0x21:                                    # skip the extensions
        i += 2
        while gif[i]:
            i += gif[i] + 1
        i += 1
    flags = gif[i + 9]
    i += 10
    if flags & 128:
        n = 3 * (2 << (flags & 7))
        pal, i = gif[i:i + n], i + n
    j = i + 1
    while gif[j]:
        j += gif[j] + 1
    return pal, gif[i:j + 1]


# ── Discord side ─────────────────────────────────────────────────────────────

async def _avatar(member) -> bytes | None:
    try:
        a = member.display_avatar.replace(size=256, format="png", static_format="png")
        return await asyncio.wait_for(a.read(), 2.5)
    except Exception:
        return None                                          # a bot opponent, or Discord is slow


def _season() -> str:
    try:
        import ranked
        name = str(ranked.season_info().get("name") or "")
        return name if name.lower().startswith("season") else ""
    except Exception:
        return ""


async def search_file(member, tier: str, stars: int, overs: int):
    try:
        import discord
        av, season = await asyncio.gather(_avatar(member), asyncio.to_thread(_season))
        data = await asyncio.to_thread(make_search_gif, tier, overs, member.display_name, int(stars), av, season)
        return discord.File(io.BytesIO(data), filename="ranked_search.gif")
    except Exception as e:
        print(f"[ranked_search_gif] skipped ({type(e).__name__}: {e})")
        return None


async def found_file(member, opponent, tier: str, overs: int):
    try:
        import discord
        a, b, season = await asyncio.gather(_avatar(member), _avatar(opponent), asyncio.to_thread(_season))
        data = await asyncio.to_thread(make_found_image, tier, overs, (member.display_name, a),
                                       (opponent.display_name, b), season)
        return discord.File(io.BytesIO(data), filename="ranked_found.jpg")
    except Exception as e:
        print(f"[ranked_search_gif] found picture skipped ({type(e).__name__}: {e})")
        return None
