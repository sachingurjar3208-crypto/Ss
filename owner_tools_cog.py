"""Text commands for the owner and the admin role. For everybody else they stay silent, and they are not in the help menu.

  rcclutch @user | id | off   help one side win its running match (this match only, not ranked, not tournament), see comeback.py
  rcbetallow @user <card>     a giveaway card may be used in rcbet (never for a card that was sold), see bet.py
  rcblazer ...                in-form boost for a batter's card for some days (OWNER only, answer by DM), see blazer.py
  rcautolimit ...             daily limit of rcautoplay in ranked matches, see autoplay_limit.py
"""
from __future__ import annotations

import asyncio
import re

import discord
from discord.ext import commands

import autoplay_limit
import bet
import blazer
import comeback
import security
import squad_logic as sl
from bot_guard import ADMIN_GUILD_ID, OWNER_ID, is_staff
from security import esc


def _uid(text: str | None) -> int | None:
    m = re.search(r"\d{15,21}", text or "")
    return int(m.group()) if m else None


class OwnerToolsCog(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

    def _may_use(self, user) -> bool:
        """Owner or a member with the admin role of the main server, wherever the command is typed (also in a DM)."""
        if is_staff(user):
            return True
        guild = self.bot.get_guild(ADMIN_GUILD_ID)
        return is_staff(guild.get_member(user.id)) if guild is not None else False

    @commands.command(name="rcclutch", hidden=True)
    async def rcclutch(self, ctx: commands.Context, *, who: str = ""):
        """The message is deleted and the answer comes by DM. Works from a DM too."""
        if not self._may_use(ctx.author):
            return
        if ctx.guild is not None:
            try:
                await ctx.message.delete()
            except discord.HTTPException:
                pass
        from views import active_games
        games = list({id(g): g for g in active_games.values()}.values())
        uid, off = _uid(who), "off" in who.lower()

        def ids(g):
            return {getattr(p, "id", None) for p in (g.challenger, g.opponent)}
        if uid:
            game = next((g for g in games if uid in ids(g)), None)
        else:
            game = active_games.get(ctx.channel.id)
        if game is None:
            text = "No running match found. Use `rcclutch <user id>` or `rcclutch off <user id>`."
        elif off:
            game.__dict__.pop("comeback_uid", None)
            text = "Off. The match is normal again."
        elif not uid and ctx.author.id not in ids(game):
            text = "Write whose side should get the push: `rcclutch <user id>`."
        elif not comeback.allowed(game):
            text = ("Not possible in ranked and tournament matches: they pay stars, RCP and season rewards to real "
                    "players. It works in normal matches.")
        else:
            uid = uid or ctx.author.id               # no id while the owner plays = the owner's side
            game.comeback_uid = uid
            print(f"[rcclutch] {ctx.author.id} supports {uid} in {ctx.channel.id}")
            name = next(p.display_name for p in (game.challenger, game.opponent) if p.id == uid)
            text = f"On: **{discord.utils.escape_markdown(name)}** gets the push in this match only. `rcclutch off {uid}` stops it."
        try:
            await ctx.author.send(text)
        except discord.HTTPException:
            print(f"[rcclutch] DM to {ctx.author.id} failed: {text}")

    @commands.command(name="rcblazer", hidden=True)
    async def rcblazer(self, ctx: commands.Context, *, args: str = ""):
        """`rcblazer Virat Kohli 7`, `rcblazer off Virat Kohli`, `rcblazer list`. The message is deleted, the answer comes by DM."""
        if ctx.author.id != OWNER_ID:
            return
        if ctx.guild is not None:
            try:
                await ctx.message.delete()
            except discord.HTTPException:
                pass
        text = security.clean_input(args, 80).strip()
        off = text.lower().startswith("off ")
        text = text[4:].strip() if off else text
        m = None if off else re.fullmatch(r"(.+?)\s+(\d{1,3})", text)
        name, days = (m.group(1), int(m.group(2))) if m else (text, blazer.DAYS)
        if not text or text.lower() == "list":
            rows = await asyncio.to_thread(blazer.active)
            out = "\n".join(f"**{esc(k.title())}** until <t:{int(u)}:f>" for k, u in sorted(rows.items())[:40]) or "No card has the boost."
            out += "\n`rcblazer <card> <days>` | `rcblazer off <card>` | `rcblazer list`"
        elif not 1 <= days <= blazer.MAX_DAYS:
            out = f"Days must be 1 to {blazer.MAX_DAYS}."
        else:
            card, err = await asyncio.to_thread(sl.resolve_any, name)
            if card is None:
                out = err
            elif off:
                done = await asyncio.to_thread(blazer.take, card["playername_key"])
                out = f"**{esc(card['playername'])}**: " + ("boost removed." if done else "had no boost.")
            else:
                until = await asyncio.to_thread(blazer.give, card["playername_key"], days)
                out = (f"**{esc(card['playername'])}** has the boost until <t:{int(until)}:f>, for every user who owns the card. "
                       f"Not used in tournaments before #{blazer.FIRST_TOURNAMENT}.")
        try:
            await ctx.author.send(out)
        except discord.HTTPException:
            print(f"[rcblazer] DM failed: {out}")

    @commands.command(name="rcbetallow", hidden=True)
    async def rcbetallow(self, ctx: commands.Context, member: discord.User = None, *, card: str = ""):
        """`rcbetallow @user Shane Warne` after a giveaway; `rcbetallow @user off Shane Warne` takes it back."""
        if not self._may_use(ctx.author):
            return
        text = security.clean_input(card)
        on = not text.lower().startswith("off ")
        text = text if on else text[4:].strip()
        if member is None or not text:
            await ctx.send("Use `rcbetallow @user <card>`, or `rcbetallow @user off <card>` to take it back.")
            return
        found, err = await asyncio.to_thread(sl.resolve_owned, member.id, text)
        if found is None:
            await ctx.send(f"❌ {err}")
            return
        res = await asyncio.to_thread(bet.allow, member.id, found["playername_key"], on)
        name = f"**{esc(found['playername'])}** of {esc(member.display_name)}"
        await ctx.send({"ok": f"{name} can {'now' if on else 'no longer'} be used in `rcbet`.",
                        "same": f"{name} was already {'allowed' if on else 'not allowed'}.",
                        "missing": f"{esc(member.display_name)} doesn't own that card."}[res])
        if res == "ok":
            print(f"[rcbetallow] {ctx.author.id}: {member.id} {found['playername_key']} {'on' if on else 'off'}")

    @commands.command(name="rcautolimit", hidden=True)
    async def rcautolimit(self, ctx: commands.Context, *, args: str = ""):
        if not self._may_use(ctx.author):
            return
        uid = _uid(args)
        rest = re.sub(r"<@!?\d+>|\d{15,21}", " ", args).split()
        word = rest[0].lower() if rest else ""
        whom = f"<@{uid}>" if uid else "everyone"

        def show(n):
            return "no limit" if n <= 0 else f"{n} ranked matches a day"
        if word in ("off", "0", "unlimited"):
            await asyncio.to_thread(autoplay_limit.set_limit, 0, uid or 0)
        elif word in ("on", "reset"):
            await asyncio.to_thread(autoplay_limit.set_limit, None, uid or 0)
        elif word.isdigit() and int(word) <= 1000:
            await asyncio.to_thread(autoplay_limit.set_limit, int(word), uid or 0)
        elif word:
            await ctx.send("Use `rcautolimit off`, `rcautolimit on` or `rcautolimit 10`. Add a user to change only that player.")
            return
        if word:
            print(f"[rcautolimit] {ctx.author.id}: {args}")
        now = await asyncio.to_thread(autoplay_limit.limit_for, uid or 0)
        text = f"Ranked autoplay for {whom}: **{show(now)}**"
        if not args.strip():
            own = await asyncio.to_thread(autoplay_limit.own_limits)
            if own:
                text += "\n" + "\n".join(f"<@{u}>: **{show(n)}**" for u, n in list(own.items())[:25])
            text += "\n`rcautolimit off` | `rcautolimit on` | `rcautolimit 10` | `rcautolimit @user off`"
        await ctx.send(text, allowed_mentions=discord.AllowedMentions.none())


async def setup(bot: commands.Bot):
    await bot.add_cog(OwnerToolsCog(bot))
