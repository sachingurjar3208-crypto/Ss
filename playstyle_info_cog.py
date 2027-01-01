"""Playstyle info for `rcview <playstyle>` (squad_cog.py): what it does + its badge in Silver / Gold / Golden Pink.
Hidden playstyles (hidden_playstyles.py) are never shown."""
from __future__ import annotations

import asyncio
import io

import discord
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont

import hidden_playstyles
import playstyle_badges as pb

BG = (24, 25, 31)
PANEL = (34, 36, 44)
TEXT = (236, 236, 242)
MUTED = (150, 154, 168)
GOLD = (232, 190, 92)
LEVEL_WORDS = {1: "SILVER", 2: "GOLD", 3: "GOLDEN PINK"}

_CACHE: dict = {}


def _font(name: str, size: int):
    try:
        return ImageFont.truetype(str(pb.Path(__file__).with_name(name)), size)
    except Exception:
        return ImageFont.load_default()


def _fit(draw, text, fname, size, max_w):
    f = _font(fname, size)
    while size > 12 and draw.textlength(text, font=f) > max_w:
        size -= 1
        f = _font(fname, size)
    return f


def _one_image(name: str) -> bytes:
    W, H, badge = 1020, 520, 260
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    title = name.upper()
    d.text((W / 2, 64), title, font=_fit(d, title, "display_bold.ttf", 64, W - 80), fill=GOLD, anchor="mm")
    for k, lvl in enumerate((1, 2, 3)):
        x0 = 40 + k * 320
        d.rounded_rectangle((x0, 130, x0 + 300, 480), radius=24, fill=PANEL)
        b = pb.get_badge(name, lvl)
        if b is not None:
            b = b.resize((badge, badge), Image.LANCZOS)
            img.paste(b, (x0 + 20, 150), b)
        d.text((x0 + 150, 445), LEVEL_WORDS[lvl], font=_font("label.ttf", 32), fill=TEXT, anchor="mm")
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def _image(name: str) -> bytes:
    if name not in _CACHE:
        _CACHE[name] = _one_image(name)
    return _CACHE[name]


def exact_playstyle(query: str) -> str | None:
    """Exact playstyle name for this text (spaces / dashes / case don't matter), else None."""
    def norm(t):
        return "".join(ch for ch in str(t).lower() if ch.isalnum())
    q = norm(query)
    if not q:
        return None
    return next((n for n in hidden_playstyles.visible(pb.ICONS) if norm(n) == q), None)


async def send_playstyle_info(ctx: commands.Context, name: str) -> None:
    """Embed: what the playstyle does + its badge in Silver / Gold / Golden Pink."""
    from card_narratives import NARRATIVES
    about = NARRATIVES.get(name, "Special playstyle.")
    embed = discord.Embed(title=f"🏏 {name}", color=discord.Color.gold())
    embed.add_field(name="What it does", value=about, inline=False)
    embed.add_field(
        name="Levels",
        value=("🥈 **Silver**: half of the boost\n"
               "🥇 **Gold**: the full boost\n"
               "🌸 **Golden Pink**: 1.5x the boost"),
        inline=False,
    )
    embed.set_footer(text="Only the boost grows with the level, never the drawback. Some cards also carry a hidden playstyle.")
    data = await asyncio.to_thread(_image, name)
    fname = f"{name.lower().replace(' ', '_')}.png"
    embed.set_image(url=f"attachment://{fname}")
    await ctx.send(embed=embed, file=discord.File(io.BytesIO(data), filename=fname))


async def setup(bot: commands.Bot):
    """No command of its own any more (rcplaystyles was removed): `rcview <playstyle>` uses this file."""
