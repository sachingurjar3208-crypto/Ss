"""Christmas Token store. See xmas_event.py for the rules.

Players:  rcxmas            tokens, how to earn, today's progress, the store (buttons)
Owner:    rcxmasgive @user <n>   add (or remove, with a minus number) tokens
Hooks:    economy_cog calls award(ctx, "claim" | "daily" | "weekly") after a successful claim.
"""
from __future__ import annotations

import asyncio
import io
from datetime import datetime

import discord
from discord import ui
from discord.ext import commands

import xmas_event as X
from security import OwnedView, esc

OWNER_ID = 1317288099075850243
RED = discord.Color.from_rgb(200, 30, 45)
T = X.TOKEN_EMOJI


async def award(ctx: commands.Context, kind: str) -> None:
    """Called after a successful rcclaim / rcdaily / rcweekly. Never breaks the claim."""
    try:
        given, bal = await asyncio.to_thread(X.earn, ctx.author.id, kind)
        if given:
            await ctx.send(f"{T} **+{given} {X.TOKEN_NAME}s** (you have **{bal}**). Spend them in `rcxmas`!")
    except Exception as e:
        print(f"[xmas] award failed: {type(e).__name__}: {e}")


def _store_embed(uid: int, name: str, premium: bool) -> discord.Embed:
    bal = X.balance(uid)
    done = X.today_status(uid)
    tick = lambda k: "✅" if k in done else "⬜"
    end = int(X.EARN_END)
    e = discord.Embed(title=f"{T} Christmas Store", color=RED,
                      description=f"**{esc(name)}**, you have **{bal} {X.TOKEN_NAME}s**.")
    if X.earning_open():
        earn = (f"{tick('claim')} First `rcclaim` of the day: **+{X.EARN['claim']}**\n"
                f"{tick('daily')} `rcdaily`: **+{X.EARN['daily']}**\n"
                + (f"{tick('weekly')} `rcweekly` (Premium): **+{X.EARN['weekly']}**\n" if premium else
                   f"💎 `rcweekly` (Premium only): **+{X.EARN['weekly']}**\n")
                + f"Tokens can be earned till <t:{end}:D> (<t:{end}:R>).")
    else:
        earn = "Earning has ended. You can still spend your tokens."
    e.add_field(name="Earn tokens (every day)", value=earn, inline=False)
    cards = X.christmas_cards()
    lines = []
    for key, (label, price, kind, _v) in X.ITEMS.items():
        if kind == "card" and not cards:
            lines.append(f"🎄 **{label}**: {price} {T}  *(cards coming soon)*")
        else:
            icon = {"card": "🎄", "pack": "🎁", "vouchers": "🎟️", "coins": "💰"}[kind]
            lines.append(f"{icon} **{label}**: {price} {T}")
    e.add_field(name="Store", value="\n".join(lines), inline=False)
    e.set_footer(text=f"Store open till {datetime.fromtimestamp(X.STORE_END, X.IST).strftime('%d %b')} · tap a button to buy")
    return e


XMAS_IMAGE = True   # rcxmas as a picture (xmas_image.py); False = the old embed


def _store_png(uid: int, name: str, premium: bool) -> bytes:
    import time
    import xmas_image as XI
    bal = X.balance(uid)
    done = X.today_status(uid)
    rows = []
    if X.earning_open():
        rows = [("First rcclaim of the day", X.EARN["claim"], "claim" in done, False),
                ("rcdaily", X.EARN["daily"], "daily" in done, False),
                ("rcweekly" if premium else "rcweekly  (Premium only)", X.EARN["weekly"], "weekly" in done, not premium)]
        left = max(0, int((X.EARN_END - time.time()) // 86400))
        end = datetime.fromtimestamp(X.EARN_END, X.IST).strftime("%d %b")
        note = f"Earn tokens till {end}  |  " + ("last day" if left == 0 else f"{left} day{'s' if left != 1 else ''} left")
    else:
        note = "Earning has ended. You can still spend your tokens."
    items = [(label, price, kind) for _k, (label, price, kind, _v) in X.ITEMS.items()]
    cards = [(str(c["playername"]), int(c["ovr"]), c["image_path"]) for c in X.christmas_cards()]
    store_end = datetime.fromtimestamp(X.STORE_END, X.IST).strftime("%d %b")
    return XI.store_image(name, bal, rows, note, items, cards, f"Store open till {store_end}  |  Tap a button below to buy")


async def _store_message(uid: int, name: str, premium: bool) -> dict:
    """kwargs for send / edit: the picture, or the embed if the picture fails."""
    if XMAS_IMAGE:
        try:
            png = await asyncio.to_thread(_store_png, uid, name, premium)
            return {"file": discord.File(io.BytesIO(png), filename="christmas_store.png")}
        except Exception as e:
            print(f"[xmas] store image failed, sending the embed: {type(e).__name__}: {e}")
    return {"embed": await asyncio.to_thread(_store_embed, uid, name, premium)}


class CardPick(ui.Select):
    def __init__(self, view: "StoreView", cards: list):
        self.sv = view
        super().__init__(placeholder="Pick your Christmas card", min_values=1, max_values=1,
                         options=[discord.SelectOption(label=str(c["playername"])[:100], value=c["playername_key"],
                                                       description=f"{c['ovr']} OVR") for c in cards[:25]])

    async def callback(self, interaction: discord.Interaction):
        await self.sv.do_buy(interaction, "card", self.values[0])


class StoreView(OwnedView):
    def __init__(self, uid: int, name: str, premium: bool):
        super().__init__(uid, timeout=120)
        self.uid, self.name, self.premium = uid, name, premium
        self._busy = False
        for key, (label, price, kind, _v) in X.ITEMS.items():
            icon = {"card": "🎄", "pack": "🎁", "vouchers": "🎟️", "coins": "💰"}[kind]
            b = ui.Button(label=f"{label.split(' (')[0]} · {price}", emoji=icon,
                          style=discord.ButtonStyle.success if kind == "card" else discord.ButtonStyle.secondary)
            b.callback = self._make(key)
            self.add_item(b)

    def _make(self, key):
        async def cb(interaction: discord.Interaction):
            if key == "card":
                cards = X.christmas_cards()
                if not cards:
                    await interaction.response.send_message("Christmas cards are coming soon!", ephemeral=True)
                    return
                v = OwnedView(self.uid, timeout=60)
                v.add_item(CardPick(self, cards))
                await interaction.response.send_message("Which Christmas card do you want? (100 tokens)", view=v, ephemeral=True)
                return
            await self.do_buy(interaction, key, None)
        return cb

    async def do_buy(self, interaction: discord.Interaction, item: str, card_key: str | None):
        if self._busy:
            await interaction.response.send_message("One moment...", ephemeral=True)
            return
        self._busy = True
        try:
            res = await asyncio.to_thread(X.buy, self.uid, item, card_key)
        finally:
            self._busy = False
        if not res["ok"]:
            await interaction.response.send_message(f"❌ {res['why']}", ephemeral=True)
            return
        extra = ""
        if res.get("status") == "pending":
            extra = "\nIt's waiting for you: use `rcpending` to keep it."
        await interaction.response.send_message(
            f"✅ You bought **{res['detail']}**! {T} **{res['left']}** tokens left.{extra}", ephemeral=False)
        try:
            if self.message is not None:
                kw = await _store_message(self.uid, self.name, self.premium)
                if "file" in kw:
                    await self.message.edit(attachments=[kw["file"]], embed=None)
                else:
                    await self.message.edit(embed=kw["embed"])
        except discord.HTTPException:
            pass


class XmasCog(commands.Cog, name="Christmas"):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="rcxmas", aliases=["rcchristmas", "rcxmasstore"])
    @commands.cooldown(1, 5, commands.BucketType.user)
    async def rcxmas(self, ctx: commands.Context):
        """Christmas Tokens: how to earn them and the store."""
        from squad_cog import _need_debut, _is_premium
        if not await _need_debut(ctx):
            return
        if not X.store_open():
            await ctx.send(f"{T} The Christmas event is not running right now.")
            return
        premium = _is_premium(ctx.author)
        kw = await _store_message(ctx.author.id, ctx.author.display_name, premium)
        view = StoreView(ctx.author.id, ctx.author.display_name, premium)
        view.message = await ctx.send(view=view, **kw)

    @commands.command(name="rcxmasgive", hidden=True)
    async def rcxmasgive(self, ctx: commands.Context, member: discord.User, amount: int):
        if ctx.author.id != OWNER_ID:
            return
        bal = await asyncio.to_thread(X.owner_give, member.id, amount)
        await ctx.send(f"{T} {member.mention} now has **{bal}** {X.TOKEN_NAME}s.",
                       allowed_mentions=discord.AllowedMentions.none())


async def setup(bot: commands.Bot):
    await bot.add_cog(XmasCog(bot))
