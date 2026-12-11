"""Achievements: rcachievements [@user] (image), rcshowcase (pick 3 for the profile),
and the "achievement unlocked" note after a real match (views.py calls announce())."""
from __future__ import annotations

import asyncio
import io
from typing import Optional

import discord
from discord.ext import commands

import achievement_image
import achievements as ach
import economy

MAX_LINES = 6     # unlock note: more than this -> "and N more"


def _unit(unit: str, n: int) -> str:
    """'1 century', '1 five-fer' (thresholds of 1 read naturally)."""
    if n != 1:
        return unit
    return {"centuries": "century"}.get(unit, unit[:-1] if unit.endswith("s") else unit)


def _esc(text: str) -> str:
    return discord.utils.escape_markdown(text or "")


async def announce(channel, user_ids) -> None:
    """Post newly reached achievements for these users. Never raises."""
    for uid in {u for u in user_ids if u}:
        try:
            if not await asyncio.to_thread(economy.user_exists, uid):
                continue                                  # bot opponents etc.
            _, fresh = await asyncio.to_thread(ach.sync, uid)
            if not fresh:
                continue
            member = channel.guild.get_member(int(uid)) if getattr(channel, "guild", None) else None
            who = f"**{_esc(member.display_name)}**" if member else f"<@{int(uid)}>"
            parts = [f"{ach.emoji_of(a, lvl)} {ach.label_of(a, lvl)}" for a, lvl in fresh]
            more = len(parts) - MAX_LINES
            text = f"🏅 {who} unlocked: " + " · ".join(parts[:MAX_LINES])
            if more > 0:
                text += f" and {more} more"
            text += "\n-# See all with `rcachievements`"
            await channel.send(text, allowed_mentions=discord.AllowedMentions.none())
        except Exception as e:
            print(f"[achievements] announce failed for {uid}: {type(e).__name__}: {e}")


class ShowcaseView(discord.ui.View):
    def __init__(self, owner_id: int, options: list[discord.SelectOption]):
        super().__init__(timeout=90)
        self.owner_id = owner_id
        self.message: Optional[discord.Message] = None
        sel = discord.ui.Select(placeholder=f"Pick up to {ach.SHOWCASE_MAX} achievements",
                                min_values=0, max_values=min(ach.SHOWCASE_MAX, len(options)), options=options)
        sel.callback = self._picked
        self.add_item(sel)
        self.sel = sel

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.owner_id:
            await interaction.response.send_message("❌ This menu isn't yours. Use `rcshowcase`.", ephemeral=True)
            return False
        return True

    async def _picked(self, interaction: discord.Interaction):
        picks = list(self.sel.values)
        await asyncio.to_thread(ach.set_showcase, self.owner_id, picks)
        self.stop()
        if picks:
            line = await asyncio.to_thread(ach.showcase_line, self.owner_id)
            text = f"✅ Showcase saved. It shows on `rcprofile` and `rcachievements`.\n{line or ''}"
        else:
            text = "✅ Showcase cleared."
        await interaction.response.edit_message(content=text, view=None)

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(content="⏳ Showcase menu timed out. Use `rcshowcase` again.", view=None)
            except discord.HTTPException:
                pass


class AchievementsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    @commands.command(name="rcachievements", aliases=["rcach", "rcachievement"])
    @commands.cooldown(1, 15, commands.BucketType.user)
    async def rcachievements(self, ctx: commands.Context, member: Optional[discord.Member] = None):
        """All achievements and levels for you or another player (image)."""
        target = member or ctx.author
        if target.bot:
            await ctx.send("❌ Bots don't have achievements.")
            return
        if not await asyncio.to_thread(economy.user_exists, target.id):
            await ctx.send("❌ That player hasn't debuted yet." if member else "❌ You haven't debuted yet. Use `rcdebut`.")
            return
        async with ctx.typing():
            rows, _ = await asyncio.to_thread(ach.sync, target.id)
            showcase = await asyncio.to_thread(ach.get_showcase, target.id)
            try:
                avatar = await target.display_avatar.replace(size=128, static_format="png").read()
            except Exception:
                avatar = None
            png = await asyncio.to_thread(achievement_image.generate_achievements_card, target.display_name,
                                          avatar, rows, ach.score(rows), ach.MAX_SCORE, showcase)
        note = None if member or showcase else "-# Pick 3 to show on your profile with `rcshowcase`"
        await ctx.send(content=note, file=discord.File(io.BytesIO(png), filename="achievements.png"))

    @commands.command(name="rcshowcase")
    @commands.cooldown(1, 10, commands.BucketType.user)
    async def rcshowcase(self, ctx: commands.Context):
        """Choose up to 3 unlocked achievements to show on your profile."""
        if not await asyncio.to_thread(economy.user_exists, ctx.author.id):
            await ctx.send("❌ You haven't debuted yet. Use `rcdebut`.")
            return
        rows, _ = await asyncio.to_thread(ach.sync, ctx.author.id)
        unlocked = [r for r in rows if r["level"]]
        if not unlocked:
            await ctx.send("❌ You haven't unlocked any achievement yet. See the goals with `rcachievements`.")
            return
        current = set(await asyncio.to_thread(ach.get_showcase, ctx.author.id))
        options = []
        for r in unlocked[:25]:
            try:
                emoji = discord.PartialEmoji.from_str(ach.emoji_of(r["id"], r["level"]))
            except Exception:
                emoji = None
            options.append(discord.SelectOption(
                label=ach.label_of(r["id"], r["level"])[:100], value=r["id"], emoji=emoji,
                description=(r["desc"] if r["special"] else f"Reached {r['prev']:,} {_unit(r['unit'], r['prev'])}")[:100],
                default=r["id"] in current))
        view = ShowcaseView(ctx.author.id, options)
        view.message = await ctx.send("Pick the achievements to show on your profile:", view=view)


async def setup(bot: commands.Bot):
    await bot.add_cog(AchievementsCog(bot))
